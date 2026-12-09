"""
Servidor MCP do PesquisaGTIN (/mcp).
====================================
Expõe a base do PesquisaGTIN como ferramentas para assistentes de IA que falam
MCP (Model Context Protocol): Claude, ChatGPT, Cursor, VS Code e outros.

Autenticação, aceita de duas formas:

- OAuth 2.1 (conector do claude.ai, ChatGPT etc.): o usuário cola a URL do
  /mcp no assistente, faz login no site e clica em "Permitir". O assistente
  manda ``Authorization: Bearer pgat_...`` (ver app/services/oauth_provider.py).
- API key, com os mesmos headers da API REST (``Authorization: Bearer <KEY>``
  ou ``X-API-Key: <KEY>``), para clientes que aceitam headers fixos (Claude Code).

Cada ferramenta usa as mesmas regras da rota REST equivalente: limites por
plano, cota mensal e registro de uso na organização e na API key (no OAuth, a
chave "Conector: <assistente>" criada na autorização).

Transporte: Streamable HTTP sem sessão (stateless) e com respostas JSON, para
funcionar atrás do proxy do Railway e com mais de uma réplica.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Annotated, Optional, TypeVar

import anyio
from fastapi import HTTPException, status
from mcp.server.auth.routes import (
    build_resource_metadata_url,
    create_auth_routes,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import BaseRoute, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import ApiKeyAuth, extract_api_key, resolve_api_key
from app.api.v1.gtins import lookup_single_gtin, process_batch_gtins, search_products_for_org
from app.core.config import settings
from app.core.rate_limit import (
    enforce_org_lookup_rate_limit,
    enforce_org_search_cooldown,
    get_client_ip,
    get_stored_client_ip,
    redis_rate_limiter,
)
from app.db import session as db_session
from app.db.models import HARD_MAX_BATCH_SIZE
from app.schemas.product import BatchResponse, BatchResponseItem, ProductResponse, SearchResponse
from app.services.oauth_provider import (
    ACCESS_TOKEN_PREFIX,
    MCP_PATH,
    OAUTH_SCOPE,
    PesquisaGtinOAuthProvider,
    mcp_resource_url,
    registration_client_ip,
    resolve_oauth_access_token,
)

T = TypeVar("T")

INSTRUCTIONS = """\
PesquisaGTIN: base curada de dados cadastrais e fiscais de produtos vendidos no
Brasil, consultada pelo código de barras (GTIN/EAN).

Cada produto pode trazer: descrição, marca, país de origem, NCM (8 dígitos),
lista de CEST (0 a 3 códigos) e peso bruto.

Como usar:
- Um código de barras: consultar_gtin.
- Vários códigos de uma vez: consultar_lote (o tamanho máximo do lote depende do
  plano; os planos free e basic não têm lote, então use consultar_gtin um a um).
- Sem o código, só com nome ou marca: buscar_produtos (10 itens por página,
  offset 0, 10, 20, 30 ou 40). O filtro ncm só vale junto com nome ou marca.

Os dados vêm da base do PesquisaGTIN e não são inferidos. Quando um GTIN não
estiver na base, diga isso ao usuário em vez de estimar NCM ou CEST. Cada
chamada conta na cota mensal do plano do cliente; não repita consultas à toa.
"""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

mcp = MCPServer(
    name="pesquisagtin",
    title="PesquisaGTIN",
    description="Consulta de NCM, CEST, marca e descrição de produtos por código de barras (GTIN/EAN).",
    instructions=INSTRUCTIONS,
    website_url="https://pesquisagtin.com.br",
)


# =============================================================================
# Autenticação
# =============================================================================


def api_key_from_headers(headers: Optional[Mapping[str, str]]) -> Optional[str]:
    """Extrai a credencial dos headers, com as mesmas regras da API REST."""
    if not headers:
        return None
    lowered = {key.lower(): value for key, value in headers.items()}
    return extract_api_key(
        x_api_key=lowered.get("x-api-key"),
        authorization=lowered.get("authorization"),
    )


def resolve_mcp_auth(db: Session, headers: Optional[Mapping[str, str]]) -> Optional[ApiKeyAuth]:
    """Access token OAuth (pgat_...) ou API key; None se nenhum for válido."""
    credential = api_key_from_headers(headers)
    if credential and credential.startswith(ACCESS_TOKEN_PREFIX):
        return resolve_oauth_access_token(db, credential)
    return resolve_api_key(db, credential)


def _credential_is_valid(headers: Mapping[str, str]) -> bool:
    db = db_session.SessionLocal()
    try:
        return resolve_mcp_auth(db, headers) is not None
    finally:
        # Sem commit: o last_used_at é gravado pela ferramenta, junto com o uso.
        db.close()


def resource_metadata_url() -> str:
    """URL dos metadados do recurso protegido (RFC 9728), anunciada no 401."""
    return str(build_resource_metadata_url(AnyHttpUrl(mcp_resource_url())))


def unauthorized_response(has_credential: bool) -> JSONResponse:
    """
    401 no formato do SDK do MCP: o header aponta para os metadados OAuth, de
    onde o assistente descobre como pedir autorização ao usuário.
    """
    description = "Invalid or expired credential" if has_credential else "Authentication required"
    www_authenticate = (
        f'Bearer error="invalid_token", error_description="{description}", '
        f'resource_metadata="{resource_metadata_url()}"'
    )
    return JSONResponse(
        {"error": "invalid_token", "error_description": description},
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": www_authenticate},
    )


class McpAuthGate:
    """
    Recusa com 401 as requisições HTTP ao /mcp sem credencial válida (token
    OAuth ou API key), antes de qualquer mensagem MCP. Assim o cliente sabe na
    conexão que precisa autorizar ou trocar a chave.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            if not await anyio.to_thread.run_sync(_credential_is_valid, headers):
                has_credential = api_key_from_headers(headers) is not None
                await unauthorized_response(has_credential)(scope, receive, send)
                return
        await self.app(scope, receive, send)


# =============================================================================
# Execução das ferramentas
# =============================================================================


def _error_message(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, str):
        return detail
    return str(detail)


def _run_tool(ctx: Context, action: Callable[[Session, ApiKeyAuth], T]) -> T:
    """
    Abre uma sessão de banco, autentica o request (token OAuth ou API key) e
    executa a ação.
    Erros HTTP das regras compartilhadas (limites, cota, plano) viram ToolError
    com a mesma mensagem da API REST, que o assistente repassa ao usuário.
    """
    db = db_session.SessionLocal()
    try:
        auth = resolve_mcp_auth(db, ctx.headers)
        if auth is None:
            raise ToolError(
                "Credencial inválida ou revogada. Reconecte o PesquisaGTIN no assistente "
                "ou gere uma nova API key no painel."
            )
        return action(db, auth)
    except HTTPException as exc:
        raise ToolError(_error_message(exc)) from None
    finally:
        db.close()


# =============================================================================
# Ferramentas
# =============================================================================


@mcp.tool(
    name="consultar_gtin",
    title="Consultar produto por GTIN",
    annotations=READ_ONLY,
)
def consultar_gtin(
    gtin: Annotated[str, Field(description="Código de barras (GTIN/EAN) com 8, 12, 13 ou 14 dígitos.")],
    ctx: Context,
) -> BatchResponseItem:
    """Consulta um produto pelo código de barras (GTIN/EAN) e devolve descrição,
    marca, país de origem, NCM, CEST e peso bruto. Se o GTIN não estiver na
    base, devolve found=false.
    """

    def action(db: Session, auth: ApiKeyAuth) -> BatchResponseItem:
        enforce_org_lookup_rate_limit(auth.organization)
        try:
            product = lookup_single_gtin(db, gtin, auth)
        except HTTPException as exc:
            if exc.status_code == status.HTTP_404_NOT_FOUND:
                return BatchResponseItem(gtin=gtin, found=False, product=None)
            raise
        return BatchResponseItem(gtin=gtin, found=True, product=ProductResponse(**product))

    return _run_tool(ctx, action)


@mcp.tool(
    name="consultar_lote",
    title="Consultar vários GTINs",
    annotations=READ_ONLY,
)
def consultar_lote(
    gtins: Annotated[
        list[str],
        Field(
            description=(
                "Lista de códigos de barras (GTIN/EAN). O máximo por chamada depende "
                "do plano (starter 5, pro 10, advanced 20)."
            ),
            min_length=1,
            max_length=HARD_MAX_BATCH_SIZE,
        ),
    ],
    ctx: Context,
) -> BatchResponse:
    """Consulta vários produtos de uma vez pelo código de barras. Devolve um item
    por GTIN, na mesma ordem, com found=true/false e os dados quando encontrado.
    Cada chamada conta como uma consulta na cota mensal.
    """

    def action(db: Session, auth: ApiKeyAuth) -> BatchResponse:
        enforce_org_lookup_rate_limit(auth.organization)
        try:
            return process_batch_gtins(db, gtins, auth)
        except HTTPException as exc:
            if exc.status_code == status.HTTP_403_FORBIDDEN:
                raise ToolError(
                    f"{_error_message(exc)} Enquanto isso, consulte um GTIN por vez com consultar_gtin."
                ) from None
            raise

    return _run_tool(ctx, action)


@mcp.tool(
    name="buscar_produtos",
    title="Buscar produtos por nome ou marca",
    annotations=READ_ONLY,
)
def buscar_produtos(
    ctx: Context,
    product_name: Annotated[
        Optional[str],
        Field(description="Nome do produto (palavras inteiras; a última pode ser parcial, com 4+ letras)."),
    ] = None,
    brand: Annotated[Optional[str], Field(description="Marca do produto.")] = None,
    ncm: Annotated[
        Optional[str],
        Field(description="NCM com 8 dígitos (filtro exato). Só pode ser usado junto com product_name ou brand."),
    ] = None,
    offset: Annotated[
        int,
        Field(description="Paginação: 0, 10, 20, 30 ou 40 (10 itens por página).", ge=0, le=40),
    ] = 0,
) -> SearchResponse:
    """Busca produtos por nome e/ou marca, com filtro opcional de NCM, quando o
    código de barras não é conhecido. Devolve até 10 itens por página e
    has_more indica se há próxima página. Há um intervalo mínimo de alguns
    segundos entre buscas, conforme o plano.
    """

    def action(db: Session, auth: ApiKeyAuth) -> SearchResponse:
        enforce_org_search_cooldown(auth.organization)
        return search_products_for_org(
            db,
            auth,
            brand=brand,
            product_name=product_name,
            ncm=ncm,
            offset=offset,
        )

    return _run_tool(ctx, action)


# =============================================================================
# Montagem no FastAPI
# =============================================================================


def build_mcp_endpoint() -> tuple[ASGIApp, StreamableHTTPSessionManager]:
    """
    Cria o endpoint ASGI do /mcp (com o filtro de credencial) e o gerenciador de
    sessões. O gerenciador precisa rodar no lifespan do app:

        endpoint, manager = build_mcp_endpoint()
        app.add_route(MCP_PATH, endpoint, include_in_schema=False)
        async with manager.run(): ...
    """
    mcp.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        # A proteção contra DNS rebinding é para servidores locais; aqui o
        # servidor é público e exige credencial em toda requisição.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    manager = mcp.session_manager
    return McpAuthGate(StreamableHTTPASGIApp(manager)), manager


# Cadastros de assistentes (/register) por IP e hora. Folgado porque os
# conectores do claude.ai e do ChatGPT se registram a partir de poucos IPs.
REGISTRATIONS_PER_IP_PER_HOUR = 300


class RegistrationRateLimit:
    """Limita POST /register por IP e guarda o IP para o registro do cliente."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        allowed, _remaining, retry_after = await anyio.to_thread.run_sync(
            partial(
                redis_rate_limiter.check_sliding_window,
                key=f"rl:oauth:register:{get_client_ip(request)}",
                limit=REGISTRATIONS_PER_IP_PER_HOUR,
                window_seconds=3600,
            )
        )
        if not allowed:
            response = JSONResponse(
                {"error": "temporarily_unavailable", "error_description": "Too many registrations; try again later"},
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": str(retry_after)},
            )
            await response(scope, receive, send)
            return

        token = registration_client_ip.set(get_stored_client_ip(request))
        try:
            await self.app(scope, receive, send)
        finally:
            registration_client_ip.reset(token)


class _PreservedUrl(BaseModel):
    # Sem a barra final que o pydantic acrescenta a "https://host": o issuer
    # OAuth é comparado como texto exato (RFC 8414), como no AuthSettings do SDK.
    model_config = ConfigDict(url_preserve_empty_path=True)
    url: AnyHttpUrl


def _http_url(value: str) -> AnyHttpUrl:
    return _PreservedUrl(url=value).url


def build_oauth_routes() -> list[BaseRoute]:
    """
    Rotas OAuth 2.1 do conector (na raiz da API, onde os assistentes procuram):

    - /.well-known/oauth-protected-resource/mcp (e sem o /mcp): metadados do recurso
    - /.well-known/oauth-authorization-server: metadados do servidor de autorização
    - /register, /authorize, /token, /revoke

    O consentimento do usuário acontece no site (/oauth/autorizar), que chama
    /v1/oauth/requests/... (app/api/v1/oauth.py).
    """
    issuer = _http_url(settings.API_PUBLIC_URL)
    routes: list[BaseRoute] = list(
        create_auth_routes(
            provider=PesquisaGtinOAuthProvider(),
            issuer_url=issuer,
            client_registration_options=ClientRegistrationOptions(
                enabled=True,
                valid_scopes=[OAUTH_SCOPE],
                default_scopes=[OAUTH_SCOPE],
            ),
            revocation_options=RevocationOptions(enabled=True),
        )
    )
    for index, route in enumerate(routes):
        if isinstance(route, Route) and route.path == "/register":
            routes[index] = Route(
                route.path,
                endpoint=RegistrationRateLimit(route.app),
                methods=list(route.methods or []),
            )

    resource_routes = create_protected_resource_routes(
        resource_url=_http_url(mcp_resource_url()),
        authorization_servers=[issuer],
        scopes_supported=[OAUTH_SCOPE],
        resource_name="PesquisaGTIN",
    )
    routes.extend(resource_routes)
    # Alguns clientes procuram os metadados na raiz, sem o caminho do recurso.
    for route in resource_routes:
        if isinstance(route, Route):
            routes.append(
                Route(
                    "/.well-known/oauth-protected-resource",
                    endpoint=route.app,
                    methods=list(route.methods or []),
                )
            )
    return routes
