"""
Endpoints de dashboard protegidos por JWT.
==========================================
Inclui consulta de GTIN para o painel administrativo.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.db.models import HARD_MAX_BATCH_SIZE, MAX_BATCH_SIZE, User, ApiKey
from app.api.deps import get_current_user
from app.core.rate_limit import enforce_org_search_cooldown, get_stored_client_ip
from app.services.api_key_service import (
    DEFAULT_API_KEY_NAME,
    ONBOARDING_SAMPLE_GTIN,
    get_active_api_key,
    get_or_create_dashboard_api_key,
    org_has_successful_query,
)
from app.core.product_search import (
    SEARCH_LIMIT,
    InvalidSearchError,
    SearchTooBroadError,
    search_products as run_product_search,
)
from app.schemas.product import (
    ProductResponse,
    BatchRequest,
    BatchResponse,
    BatchResponseItem,
    SearchResponse,
)
from app.core.usage import (
    record_api_usage,
    record_api_usage_batch,
    get_organization_monthly_usage,
    record_org_usage_monthly,
    record_org_usage_monthly_batch,
)


router = APIRouter(prefix="/v1/dashboard", tags=["Dashboard"])


def normalize_gtin(gtin: str) -> str:
    """Remove caracteres não numéricos do GTIN."""
    return "".join(c for c in gtin if c.isdigit())


def fetch_product_by_gtin(db: Session, gtin: str) -> dict | None:
    """
    Busca um produto pelo GTIN no banco de dados.
    
    Returns:
        Dict com os dados do produto ou None se não encontrado.
    """
    query = text("""
        SELECT 
            gtin,
            gtin_type,
            brand,
            product_name,
            origin_country,
            ncm,
            cest,
            gross_weight_value,
            gross_weight_unit
        FROM products
        WHERE gtin = :gtin
    """)
    
    result = db.execute(query, {"gtin": gtin}).fetchone()
    
    if result is None:
        return None
    
    # Converter Row para dict
    return {
        "gtin": result.gtin,
        "gtin_type": result.gtin_type,
        "brand": result.brand,
        "product_name": result.product_name,
        "origin_country": result.origin_country,
        "ncm": result.ncm,
        "cest": result.cest,
        "gross_weight_value": result.gross_weight_value,
        "gross_weight_unit": result.gross_weight_unit,
    }


NO_ACTIVE_KEY_DETAIL = (
    "Todas as chaves de acesso desta organização estão revogadas. "
    "Crie uma nova chave em Chaves de API para voltar a consultar."
)


def get_user_api_key(db: Session, user: User, request: Request) -> ApiKey:
    """
    Chave usada para registrar o uso das consultas feitas pelo painel.

    Contas que nunca tiveram chave recebem uma automaticamente. Se todas as
    chaves foram revogadas, a consulta é bloqueada (a revogação pode ter sido
    intencional).
    """
    api_key = get_or_create_dashboard_api_key(
        db,
        user.organization,
        created_ip=get_stored_client_ip(request),
    )
    if api_key is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=NO_ACTIVE_KEY_DETAIL,
        )
    return api_key


class OnboardingStatus(BaseModel):
    """Estado dos primeiros passos exibidos no dashboard."""
    first_query_done: bool
    has_active_key: bool
    sample_gtin: str
    api_key_masked: str | None = None
    # Chave completa só para a chave criada no cadastro e ainda nunca usada
    # pela API: o usuário não passou pela tela de chaves e nunca a viu.
    api_key: str | None = None


@router.get(
    "/onboarding",
    response_model=OnboardingStatus,
    summary="Primeiros passos do painel",
    description=(
        "Indica se a organização já fez a primeira consulta com sucesso e se tem chave ativa. "
        "Usado para mostrar o passo 'consulte seu primeiro GTIN'. Devolve a chave completa só "
        "quando é a chave criada no cadastro e ela ainda não foi usada pela API. Não consome cota."
    ),
)
def get_onboarding_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    org_id = current_user.organization_id
    api_key = get_active_api_key(db, org_id)
    reveal = (
        api_key is not None
        and api_key.name == DEFAULT_API_KEY_NAME
        and api_key.last_used_at is None
    )
    return OnboardingStatus(
        first_query_done=org_has_successful_query(db, org_id),
        has_active_key=api_key is not None,
        sample_gtin=ONBOARDING_SAMPLE_GTIN,
        api_key_masked=api_key.get_masked_key() if api_key else None,
        api_key=api_key.key if reveal else None,
    )


@router.get(
    "/gtins/search",
    response_model=SearchResponse,
    summary="Buscar produtos por nome (Dashboard)",
    description=(
        "Busca produtos pelo nome (palavras inteiras; a última palavra pode ser parcial, "
        "com 4+ caracteres) e, opcionalmente, pela marca. Retorna até 10 itens por página "
        "(offset máximo 40). Cada busca bem-sucedida consome 1 consulta da cota mensal. "
        "Compartilha o cooldown de pesquisa da API. Requer autenticação JWT."
    ),
    responses={
        200: {"description": "Resultados paginados"},
        400: {"description": "Busca inválida ou muito ampla"},
        401: {"description": "Não autenticado"},
        403: {"description": "Sem API key ativa"},
        429: {"description": "Cooldown ou limite mensal excedido"},
    }
)
def search_products_dashboard(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200, description="Nome do produto"),
    brand: str | None = Query(None, max_length=200, description="Marca (opcional)"),
    offset: int = Query(0, ge=0, description="Offset para paginação (múltiplos de 10, máximo 40)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    api_key = get_user_api_key(db, current_user, request)

    org = current_user.organization

    enforce_org_search_cooldown(org)

    monthly_limit = org.monthly_limit
    used_month = get_organization_monthly_usage(db, org.id)
    if monthly_limit > 0 and used_month + 1 > monthly_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Limite mensal excedido. Restam {max(monthly_limit - used_month, 0)} de {monthly_limit} chamadas para este mês.",
        )

    name_filter = q.strip()
    brand_filter = brand.strip() if brand else None

    try:
        items, has_more = run_product_search(
            db,
            name=name_filter,
            brand=brand_filter,
            offset=offset,
        )
    except (InvalidSearchError, SearchTooBroadError) as exc:
        record_org_usage_monthly(db, org.id, 400)
        record_api_usage(db, api_key.id, 400)
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_org_usage_monthly(db, org.id, 200)
    record_api_usage(db, api_key.id, 200)
    db.commit()

    return SearchResponse(
        total=None,
        offset=offset,
        limit=SEARCH_LIMIT,
        returned=len(items),
        has_more=has_more,
        items=items,
    )


@router.get(
    "/gtins/{gtin}",
    response_model=ProductResponse,
    summary="Consultar produto por GTIN (Dashboard)",
    description="Retorna os dados de um produto a partir do seu código GTIN. Requer autenticação JWT.",
    responses={
        200: {"description": "Produto encontrado"},
        401: {"description": "Não autenticado"},
        404: {"description": "Produto não encontrado"},
    }
)
def get_product_by_gtin_dashboard(
    gtin: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Consulta um produto pelo GTIN (endpoint de dashboard).
    
    Requer autenticação JWT (não usa API key).
    Registra uso na primeira API key ativa da organização.
    
    - **gtin**: Código de barras do produto (8, 12, 13 ou 14 dígitos)
    """
    # Normalizar GTIN (remover caracteres não numéricos)
    normalized_gtin = normalize_gtin(gtin)
    
    # API key da organização para registro de uso (criada se a conta nunca teve)
    api_key = get_user_api_key(db, current_user, request)

    org = current_user.organization

    monthly_limit = org.monthly_limit
    used_month = get_organization_monthly_usage(db, org.id)
    if monthly_limit > 0 and used_month + 1 > monthly_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Limite mensal excedido. Restam {max(monthly_limit - used_month, 0)} de {monthly_limit} chamadas para este mês.",
        )
    
    if not normalized_gtin:
        record_org_usage_monthly(db, org.id, 400)
        record_api_usage(db, api_key.id, 400)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GTIN inválido: deve conter apenas números"
        )
    
    product = fetch_product_by_gtin(db, normalized_gtin)
    
    if product is None:
        record_org_usage_monthly(db, org.id, 404)
        record_api_usage(db, api_key.id, 404)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produto com GTIN '{normalized_gtin}' não encontrado"
        )
    
    # Registrar sucesso
    if api_key:
        record_org_usage_monthly(db, org.id, 200)
        record_api_usage(db, api_key.id, 200)
        db.commit()
    
    return product


@router.post(
    "/gtins/batch",
    response_model=BatchResponse,
    summary="Consultar produtos em lote (Dashboard)",
    description=(
        "Consulta vários GTINs de uma vez via dashboard, respeitando o limite de batch do plano "
        f"(padrão de até {MAX_BATCH_SIZE} GTINs por requisição; maior apenas com limite customizado da organização). "
        "Apenas GTINs encontrados consomem cota mensal. "
        "Requer autenticação JWT."
    ),
    responses={
        200: {"description": "Resultados da consulta em lote"},
        400: {"description": "Requisição inválida"},
        401: {"description": "Não autenticado"},
        403: {"description": "Sem API key ativa ou plano sem batch"},
        429: {"description": "Limite mensal excedido"},
    }
)
def get_products_batch_dashboard(
    batch_request: BatchRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Consulta múltiplos produtos por GTIN via dashboard (JWT).

    - Quantidade máxima definida pelo limite de batch do plano da organização.
    - Apenas GTINs encontrados consomem a cota mensal da organização.
    - GTINs não encontrados aparecem como found=false sem consumir cota.
    """
    gtins = batch_request.gtins

    if len(gtins) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pelo menos um GTIN deve ser fornecido.",
        )

    api_key = get_user_api_key(db, current_user, request)

    org = current_user.organization

    batch_limit = min(org.batch_limit, HARD_MAX_BATCH_SIZE)
    if batch_limit <= 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seu plano não permite consultas em lote. Atualize seu plano para habilitar.",
        )
    if len(gtins) > batch_limit:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Limite do plano excedido: máximo de {batch_limit} GTINs por lote.",
        )

    # Normalizar GTINs
    normalized_map: dict[str, str] = {}
    valid_normalized: list[str] = []
    for original in gtins:
        normalized = normalize_gtin(original)
        normalized_map[original] = normalized
        if normalized:
            valid_normalized.append(normalized)

    # Buscar todos os produtos em uma query
    found_products: dict[str, dict] = {}
    if valid_normalized:
        placeholders = ", ".join([f":gtin_{i}" for i in range(len(valid_normalized))])
        query = text(f"""
            SELECT
                gtin, gtin_type, brand, product_name,
                origin_country, ncm, cest,
                gross_weight_value, gross_weight_unit
            FROM products
            WHERE gtin IN ({placeholders})
        """)
        params = {f"gtin_{i}": g for i, g in enumerate(valid_normalized)}
        rows = db.execute(query, params).fetchall()
        for row in rows:
            found_products[row.gtin] = {
                "gtin": row.gtin,
                "gtin_type": row.gtin_type,
                "brand": row.brand,
                "product_name": row.product_name,
                "origin_country": row.origin_country,
                "ncm": row.ncm,
                "cest": row.cest,
                "gross_weight_value": row.gross_weight_value,
                "gross_weight_unit": row.gross_weight_unit,
            }

    # Contar encontrados
    total_found = 0
    for original in gtins:
        normalized = normalized_map[original]
        if normalized and normalized in found_products:
            total_found += 1

    # Verificar cota mensal (apenas encontrados consomem)
    monthly_limit = org.monthly_limit
    used_month = get_organization_monthly_usage(db, org.id)
    if monthly_limit > 0 and total_found > 0 and used_month + total_found > monthly_limit:
        remaining = max(monthly_limit - used_month, 0)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Limite mensal excedido. Este lote contém {total_found} GTINs encontrados, mas restam apenas {remaining} de {monthly_limit} consultas para este mês.",
        )

    # Montar resposta mantendo a ordem original
    results: list[BatchResponseItem] = []
    for original in gtins:
        normalized = normalized_map[original]
        if not normalized:
            results.append(BatchResponseItem(gtin=original, found=False, product=None))
        elif normalized in found_products:
            results.append(BatchResponseItem(
                gtin=original,
                found=True,
                product=ProductResponse(**found_products[normalized]),
            ))
        else:
            results.append(BatchResponseItem(gtin=original, found=False, product=None))

    # Registrar uso: apenas encontrados consomem cota mensal
    total_not_found = len(gtins) - total_found
    if total_found > 0:
        record_org_usage_monthly_batch(db, org.id, success_count=total_found, error_count=0)
    if total_not_found > 0:
        record_org_usage_monthly_batch(db, org.id, success_count=0, error_count=total_not_found)
    record_api_usage_batch(db, api_key.id, success_count=total_found, error_count=total_not_found)
    db.commit()

    return BatchResponse(
        total_requested=len(gtins),
        total_found=total_found,
        results=results,
    )

