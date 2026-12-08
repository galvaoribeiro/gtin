"""
Criação de API keys fora da tela de chaves.
===========================================
Usado no cadastro (chave criada automaticamente) e no painel, para que uma
conta nova consiga fazer a primeira consulta sem passar pela tela de chaves.

Regra de segurança: só criamos chave automaticamente para organizações que
NUNCA tiveram chave. Se a organização tem chaves, mas todas revogadas, a
revogação pode ter sido intencional (pelo cliente ou pelo admin), então o
painel continua bloqueando e pede que o usuário crie uma chave nova.
"""

from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models import API_KEY_SOURCE_MANUAL, ApiKey, Organization


DEFAULT_API_KEY_NAME = "Chave principal"

# GTIN usado no passo "consulte seu primeiro GTIN" (Coca-Cola 2 L PET).
ONBOARDING_SAMPLE_GTIN = "7894900011517"


def get_active_api_key(db: Session, organization_id: int) -> Optional[ApiKey]:
    """Primeira API key ativa da organização (a mais antiga), ou None.

    Só chaves do painel: as de conectores de IA (source="oauth") não contam.
    """
    return (
        db.query(ApiKey)
        .filter(
            ApiKey.organization_id == organization_id,
            ApiKey.is_active.is_(True),
            ApiKey.source == API_KEY_SOURCE_MANUAL,
        )
        .order_by(ApiKey.id.asc())
        .first()
    )


def org_has_any_api_key(db: Session, organization_id: int) -> bool:
    """True se a organização já teve qualquer chave do painel (ativa ou revogada)."""
    return (
        db.query(ApiKey.id)
        .filter(
            ApiKey.organization_id == organization_id,
            ApiKey.source == API_KEY_SOURCE_MANUAL,
        )
        .first()
        is not None
    )


def issue_api_key(
    db: Session,
    organization_id: int,
    name: str = DEFAULT_API_KEY_NAME,
    created_ip: Optional[str] = None,
) -> ApiKey:
    """Cria e adiciona uma API key à sessão. Não faz commit."""
    api_key = ApiKey(
        organization_id=organization_id,
        name=name,
        key=ApiKey.generate_key(),
        is_active=True,
        created_ip=created_ip,
    )
    db.add(api_key)
    db.flush()
    return api_key


def get_or_create_dashboard_api_key(
    db: Session,
    organization: Organization,
    created_ip: Optional[str] = None,
) -> Optional[ApiKey]:
    """
    Chave usada para registrar o uso das consultas feitas pelo painel.

    - Há chave ativa: devolve a mais antiga.
    - A organização nunca teve chave: cria uma e faz commit.
    - Só há chaves revogadas: devolve None (o chamador responde 403).
    """
    api_key = get_active_api_key(db, organization.id)
    if api_key is not None:
        return api_key

    if org_has_any_api_key(db, organization.id):
        return None

    if organization.api_key_active_limit <= 0:
        return None

    api_key = issue_api_key(db, organization.id, created_ip=created_ip)
    db.commit()
    db.refresh(api_key)
    return api_key


def org_has_successful_query(db: Session, organization_id: int) -> bool:
    """True se a organização já teve ao menos uma consulta com sucesso."""
    row = db.execute(
        text(
            """
            SELECT 1
            FROM organization_usage_monthly
            WHERE organization_id = :org_id AND success_count > 0
            LIMIT 1
            """
        ),
        {"org_id": organization_id},
    ).first()
    return row is not None
