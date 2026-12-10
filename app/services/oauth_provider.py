"""
Servidor de autorização OAuth 2.1 do conector MCP (/mcp).
=========================================================

Permite que um assistente de IA (Claude, ChatGPT...) acesse a conta do
usuário sem que ele copie uma API key: o usuário cola a URL do servidor MCP no
assistente, faz login no PesquisaGTIN e clica em "Permitir".

Fluxo (as rotas HTTP vêm do SDK do MCP, ver build_oauth_routes em
app/mcp_server.py; aqui fica o armazenamento):

1. /register   — o assistente se registra sozinho (RFC 7591) → oauth_clients.
2. /authorize  — guardamos o pedido (oauth_authorization_requests) e mandamos
                 o navegador para a tela de consentimento do site
                 ({FRONTEND_BASE_URL}/oauth/autorizar?req=...).
3. A tela chama /v1/oauth/requests/{id}/approve (JWT do painel): criamos um
   código de uso único e devolvemos a URL de retorno do assistente.
4. /token      — o assistente troca o código (com PKCE) por access token (1 h)
                 e refresh token (90 dias, trocado a cada renovação).
5. /mcp        — chamadas com "Authorization: Bearer pgat_..." (ver
                 resolve_oauth_access_token).

Cada conexão usa uma linha de api_keys com source="oauth" ("Conector: Claude"):
o consumo aparece no painel junto com as chaves, conta na cota da organização,
e revogar essa linha no painel desconecta o assistente.

Tokens e códigos são guardados só como hash SHA-256.
"""

from __future__ import annotations

import contextvars
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import anyio
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken as OAuthTokenResponse
from pydantic import AnyUrl
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.deps import ApiKeyAuth
from app.core.config import settings
from app.db import session as db_session
from app.db.models import (
    API_KEY_SOURCE_OAUTH,
    ApiKey,
    OAuthAuthorizationCode,
    OAuthAuthorizationRequest,
    OAuthClient,
    OAuthToken,
    Organization,
    User,
)

MCP_PATH = "/mcp"

# Escopo único: consultar GTINs e buscar produtos (somente leitura).
OAUTH_SCOPE = "gtin"

ACCESS_TOKEN_PREFIX = "pgat_"
REFRESH_TOKEN_PREFIX = "pgrt_"

ACCESS_TOKEN_TTL = timedelta(hours=1)
REFRESH_TOKEN_TTL = timedelta(days=90)
AUTH_REQUEST_TTL = timedelta(minutes=10)
AUTH_CODE_TTL = timedelta(minutes=5)

# Página do site (Next.js) onde o usuário aprova ou recusa o acesso.
CONSENT_PATH = "/oauth/autorizar"

CONNECTOR_KEY_NAME_PREFIX = "Conector: "
DEFAULT_CLIENT_NAME = "Assistente de IA"

# Esquemas que nunca podem ser destino de redirecionamento (a tela de
# consentimento navega para a URL de retorno: "javascript:" viraria XSS).
_FORBIDDEN_REDIRECT_SCHEMES = frozenset({"javascript", "data", "file", "vbscript", "about", "blob"})
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
MAX_REDIRECT_URIS = 10
MAX_REDIRECT_URI_LENGTH = 2000

# IP de quem chamou /register (preenchido pelo limitador de taxa da rota).
registration_client_ip: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "registration_client_ip", default=None
)


class OAuthRequestError(Exception):
    """Pedido de autorização inexistente, expirado ou já respondido."""


# =============================================================================
# Utilidades
# =============================================================================

def _utcnow() -> datetime:
    return datetime.utcnow()


def _epoch(dt: datetime) -> int:
    """datetime ingênuo em UTC → segundos desde a época."""
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def mcp_resource_url() -> str:
    """Identificador do recurso protegido (RFC 8707/9728): a URL do /mcp."""
    return f"{settings.API_PUBLIC_URL}{MCP_PATH}"


def consent_url(request_id: str) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}{CONSENT_PATH}?req={request_id}"


def is_allowed_redirect_uri(uri: str) -> bool:
    """
    https em qualquer host, http só em loopback (apps locais, RFC 8252) e
    esquemas próprios de aplicativos (ex.: cursor://). Nunca javascript:, data: etc.
    """
    if not uri or len(uri) > MAX_REDIRECT_URI_LENGTH:
        return False
    parsed = urlparse(uri)
    scheme = (parsed.scheme or "").lower()
    if not scheme or scheme in _FORBIDDEN_REDIRECT_SCHEMES:
        return False
    if parsed.fragment:
        return False
    if scheme == "https":
        return bool(parsed.hostname)
    if scheme == "http":
        return (parsed.hostname or "").lower() in _LOOPBACK_HOSTS
    # Esquema próprio de aplicativo nativo.
    return True


def _is_loopback_http(parsed) -> bool:
    return (parsed.scheme or "").lower() == "http" and (parsed.hostname or "").lower() in _LOOPBACK_HOSTS


def same_loopback_redirect(requested: str, registered: str) -> bool:
    """
    URL de retorno http em loopback igual à registrada a menos da porta.

    Apps locais (Claude Code, IDEs) abrem uma porta efêmera a cada login, e o
    RFC 8252 §7.3 manda o servidor aceitar qualquer porta nesse caso. Esquema,
    host, caminho e query continuam tendo de ser idênticos.
    """
    req, reg = urlparse(requested), urlparse(registered)
    if not (_is_loopback_http(req) and _is_loopback_http(reg)):
        return False
    return (
        (req.hostname or "").lower() == (reg.hostname or "").lower()
        and (req.path or "/") == (reg.path or "/")
        and req.query == reg.query
        and not req.fragment
    )


class RegisteredClient(OAuthClientInformationFull):
    """Cliente salvo no banco; aceita qualquer porta em retorno de loopback."""

    def validate_redirect_uri(self, redirect_uri: Optional[AnyUrl]) -> AnyUrl:
        if redirect_uri is not None and self.redirect_uris and redirect_uri not in self.redirect_uris:
            if any(same_loopback_redirect(str(redirect_uri), str(uri)) for uri in self.redirect_uris):
                return redirect_uri
        return super().validate_redirect_uri(redirect_uri)


def redirect_display(uri: str) -> str:
    """Parte da URL de retorno mostrada na tela de consentimento (esquema + host)."""
    parsed = urlparse(uri)
    host = parsed.netloc or parsed.path.split("/")[0]
    return f"{parsed.scheme}://{host}" if parsed.scheme not in ("http", "https") else host


def _resource_is_mcp(resource: Optional[str]) -> bool:
    """O assistente pediu um token para o /mcp (tolera barra final e outro host)."""
    if not resource:
        return True
    parsed = urlparse(resource)
    return parsed.scheme in ("http", "https") and parsed.path.rstrip("/") == MCP_PATH


def _scopes_to_str(scopes: Optional[list[str]]) -> str:
    return " ".join(scopes) if scopes else OAUTH_SCOPE


def _scopes_from_str(value: Optional[str]) -> list[str]:
    return value.split() if value else [OAUTH_SCOPE]


def _run_in_session(fn: Callable[..., Any], *args: Any) -> Any:
    db = db_session.SessionLocal()
    try:
        result = fn(db, *args)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _in_db(fn: Callable[..., Any], *args: Any) -> Any:
    """Roda fn(db, *args) numa sessão própria, fora do event loop."""
    return await anyio.to_thread.run_sync(partial(_run_in_session, fn, *args))


def _cleanup_expired(db: Session) -> None:
    """Apaga pedidos/códigos vencidos e tokens vencidos há mais de 7 dias."""
    now = _utcnow()
    db.query(OAuthAuthorizationRequest).filter(
        OAuthAuthorizationRequest.expires_at < now - timedelta(days=1)
    ).delete(synchronize_session=False)
    db.query(OAuthAuthorizationCode).filter(
        OAuthAuthorizationCode.expires_at < now - timedelta(days=1)
    ).delete(synchronize_session=False)
    db.query(OAuthToken).filter(
        OAuthToken.expires_at < now - timedelta(days=7)
    ).delete(synchronize_session=False)


def _issue_tokens(
    db: Session,
    *,
    grant_id: str,
    client_id: str,
    user_id: int,
    organization_id: int,
    api_key_id: int,
    scopes: str,
    resource: Optional[str],
) -> OAuthTokenResponse:
    now = _utcnow()
    access = ACCESS_TOKEN_PREFIX + secrets.token_urlsafe(32)
    refresh = REFRESH_TOKEN_PREFIX + secrets.token_urlsafe(48)
    common = dict(
        grant_id=grant_id,
        client_id=client_id,
        user_id=user_id,
        organization_id=organization_id,
        api_key_id=api_key_id,
        scopes=scopes,
        resource=resource,
        created_at=now,
    )
    db.add(OAuthToken(
        token_hash=hash_token(access),
        token_type="access",
        expires_at=now + ACCESS_TOKEN_TTL,
        **common,
    ))
    db.add(OAuthToken(
        token_hash=hash_token(refresh),
        token_type="refresh",
        expires_at=now + REFRESH_TOKEN_TTL,
        **common,
    ))
    return OAuthTokenResponse(
        access_token=access,
        token_type="Bearer",
        expires_in=int(ACCESS_TOKEN_TTL.total_seconds()),
        scope=scopes,
        refresh_token=refresh,
    )


def _connector_is_usable(db: Session, api_key_id: int, user_id: int) -> bool:
    """Conexão ainda vale: chave do conector ativa e usuário ativo."""
    api_key = db.query(ApiKey).filter(ApiKey.id == api_key_id).first()
    if not api_key or not api_key.is_active or api_key.source != API_KEY_SOURCE_OAUTH:
        return False
    user = db.query(User).filter(User.id == user_id).first()
    return bool(user and user.is_active)


# =============================================================================
# Provedor usado pelas rotas OAuth do SDK
# =============================================================================

class PesquisaGtinOAuthProvider:
    """Implementa OAuthAuthorizationServerProvider do SDK do MCP sobre o Postgres."""

    # --- Clientes (Dynamic Client Registration) ---------------------------

    async def get_client(self, client_id: str) -> Optional[OAuthClientInformationFull]:
        def _get(db: Session) -> Optional[str]:
            row = db.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
            return row.client_info if row else None

        raw = await _in_db(_get)
        return RegisteredClient.model_validate_json(raw) if raw else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        redirect_uris = [str(uri) for uri in (client_info.redirect_uris or [])]
        if not redirect_uris:
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description="redirect_uris é obrigatório",
            )
        if len(redirect_uris) > MAX_REDIRECT_URIS:
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description=f"No máximo {MAX_REDIRECT_URIS} redirect_uris",
            )
        for uri in redirect_uris:
            if not is_allowed_redirect_uri(uri):
                raise RegistrationError(
                    error="invalid_redirect_uri",
                    error_description=(
                        "redirect_uri não permitida (use https, http em localhost "
                        f"ou o esquema do aplicativo): {uri[:200]}"
                    ),
                )

        client_name = (client_info.client_name or "").strip()[:255] or None
        created_ip = registration_client_ip.get()

        def _save(db: Session) -> None:
            db.add(OAuthClient(
                client_id=client_info.client_id,
                client_name=client_name,
                client_info=client_info.model_dump_json(),
                created_ip=created_ip,
            ))

        await _in_db(_save)

    # --- Autorização ---------------------------------------------------------

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if not _resource_is_mcp(params.resource):
            raise AuthorizeError(
                error="invalid_target",
                error_description=f"Recurso desconhecido. Use {mcp_resource_url()}",
            )

        request_id = secrets.token_urlsafe(24)

        def _save(db: Session) -> None:
            _cleanup_expired(db)
            now = _utcnow()
            db.add(OAuthAuthorizationRequest(
                id=request_id,
                client_id=client.client_id,
                redirect_uri=str(params.redirect_uri),
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                code_challenge=params.code_challenge,
                state=params.state,
                scopes=_scopes_to_str(params.scopes),
                resource=params.resource,
                expires_at=now + AUTH_REQUEST_TTL,
                created_at=now,
            ))

        await _in_db(_save)
        return consent_url(request_id)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> Optional[AuthorizationCode]:
        def _load(db: Session) -> Optional[AuthorizationCode]:
            row = (
                db.query(OAuthAuthorizationCode)
                .filter(
                    OAuthAuthorizationCode.code_hash == hash_token(authorization_code),
                    OAuthAuthorizationCode.client_id == client.client_id,
                    OAuthAuthorizationCode.used_at.is_(None),
                )
                .first()
            )
            if row is None:
                return None
            return AuthorizationCode(
                code=authorization_code,
                scopes=_scopes_from_str(row.scopes),
                expires_at=float(_epoch(row.expires_at)),
                client_id=row.client_id,
                code_challenge=row.code_challenge,
                redirect_uri=row.redirect_uri,
                redirect_uri_provided_explicitly=row.redirect_uri_provided_explicitly,
                resource=row.resource,
                subject=str(row.user_id),
            )

        return await _in_db(_load)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthTokenResponse:
        def _exchange(db: Session) -> OAuthTokenResponse:
            code_hash = hash_token(authorization_code.code)
            # Uso único mesmo com duas trocas simultâneas: só uma consegue marcar.
            claimed = db.execute(
                update(OAuthAuthorizationCode)
                .where(
                    OAuthAuthorizationCode.code_hash == code_hash,
                    OAuthAuthorizationCode.used_at.is_(None),
                )
                .values(used_at=_utcnow())
            ).rowcount
            if claimed != 1:
                raise TokenError(error="invalid_grant", error_description="Código já utilizado")

            row = db.query(OAuthAuthorizationCode).filter(
                OAuthAuthorizationCode.code_hash == code_hash
            ).first()
            if not _connector_is_usable(db, row.api_key_id, row.user_id):
                raise TokenError(error="invalid_grant", error_description="Conexão revogada")

            return _issue_tokens(
                db,
                grant_id=secrets.token_hex(16),
                client_id=row.client_id,
                user_id=row.user_id,
                organization_id=row.organization_id,
                api_key_id=row.api_key_id,
                scopes=row.scopes,
                resource=row.resource,
            )

        return await _in_db(_exchange)

    # --- Refresh tokens ------------------------------------------------------

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> Optional[RefreshToken]:
        def _load(db: Session) -> Optional[RefreshToken]:
            row = _find_live_token(db, refresh_token, "refresh")
            if row is None or row.client_id != client.client_id:
                return None
            if not _connector_is_usable(db, row.api_key_id, row.user_id):
                return None
            return RefreshToken(
                token=refresh_token,
                client_id=row.client_id,
                scopes=_scopes_from_str(row.scopes),
                expires_at=_epoch(row.expires_at),
                resource=row.resource,
                subject=str(row.user_id),
            )

        return await _in_db(_load)

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthTokenResponse:
        def _exchange(db: Session) -> OAuthTokenResponse:
            token_hash = hash_token(refresh_token.token)
            # Rotação: o refresh token usado deixa de valer (uma troca só).
            rotated = db.execute(
                update(OAuthToken)
                .where(
                    OAuthToken.token_hash == token_hash,
                    OAuthToken.token_type == "refresh",
                    OAuthToken.revoked_at.is_(None),
                )
                .values(revoked_at=_utcnow())
            ).rowcount
            if rotated != 1:
                raise TokenError(error="invalid_grant", error_description="Refresh token já utilizado")

            row = db.query(OAuthToken).filter(OAuthToken.token_hash == token_hash).first()
            return _issue_tokens(
                db,
                grant_id=row.grant_id,
                client_id=row.client_id,
                user_id=row.user_id,
                organization_id=row.organization_id,
                api_key_id=row.api_key_id,
                scopes=_scopes_to_str(scopes),
                resource=row.resource,
            )

        return await _in_db(_exchange)

    # --- Access tokens e revogação ------------------------------------------

    async def load_access_token(self, token: str) -> Optional[AccessToken]:
        def _load(db: Session) -> Optional[AccessToken]:
            row = _find_live_token(db, token, "access")
            if row is None:
                return None
            return AccessToken(
                token=token,
                client_id=row.client_id,
                scopes=_scopes_from_str(row.scopes),
                expires_at=_epoch(row.expires_at),
                resource=row.resource,
                subject=str(row.user_id),
            )

        return await _in_db(_load)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Revoga a autorização inteira (access e refresh tokens da mesma concessão)."""

        def _revoke(db: Session) -> None:
            row = db.query(OAuthToken).filter(OAuthToken.token_hash == hash_token(token.token)).first()
            if row is None:
                return
            db.execute(
                update(OAuthToken)
                .where(OAuthToken.grant_id == row.grant_id, OAuthToken.revoked_at.is_(None))
                .values(revoked_at=_utcnow())
            )

        await _in_db(_revoke)


def _find_live_token(db: Session, token: str, token_type: str) -> Optional[OAuthToken]:
    """Token do tipo pedido, não revogado e não vencido."""
    if not token:
        return None
    row = (
        db.query(OAuthToken)
        .filter(
            OAuthToken.token_hash == hash_token(token),
            OAuthToken.token_type == token_type,
            OAuthToken.revoked_at.is_(None),
        )
        .first()
    )
    if row is None or row.expires_at <= _utcnow():
        return None
    return row


# =============================================================================
# Uso pelo /mcp e pelo painel (síncrono, com a sessão de quem chama)
# =============================================================================

def resolve_oauth_access_token(db: Session, token: Optional[str]) -> Optional[ApiKeyAuth]:
    """
    Valida um access token OAuth e devolve organização + chave do conector.

    Inválido = desconhecido, vencido, revogado, chave do conector revogada
    no painel, usuário desativado ou organização inexistente.
    Atualiza last_used_at da chave no máx. 1x por dia (commit fica com quem chama).
    """
    if not token or not token.startswith(ACCESS_TOKEN_PREFIX):
        return None
    row = _find_live_token(db, token, "access")
    if row is None:
        return None

    api_key = db.query(ApiKey).filter(ApiKey.id == row.api_key_id).first()
    if not api_key or not api_key.is_active or api_key.source != API_KEY_SOURCE_OAUTH:
        return None
    user = db.query(User).filter(User.id == row.user_id).first()
    if not user or not user.is_active or user.organization_id != api_key.organization_id:
        return None
    organization = db.query(Organization).filter(Organization.id == api_key.organization_id).first()
    if not organization:
        return None

    now = _utcnow()
    if api_key.last_used_at is None or (now - api_key.last_used_at) >= timedelta(days=1):
        api_key.last_used_at = now

    return ApiKeyAuth(organization=organization, api_key=api_key)


def revoke_tokens_for_api_key(db: Session, api_key_id: int) -> None:
    """Invalida tokens e códigos de um conector desconectado no painel (sem commit)."""
    now = _utcnow()
    db.execute(
        update(OAuthToken)
        .where(OAuthToken.api_key_id == api_key_id, OAuthToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.execute(
        update(OAuthAuthorizationCode)
        .where(OAuthAuthorizationCode.api_key_id == api_key_id, OAuthAuthorizationCode.used_at.is_(None))
        .values(used_at=now)
    )


# --- Tela de consentimento ---------------------------------------------------

def _load_client_info(db: Session, client_id: str) -> Optional[OAuthClientInformationFull]:
    row = db.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
    return RegisteredClient.model_validate_json(row.client_info) if row else None


def client_display_name(client: Optional[OAuthClientInformationFull]) -> str:
    name = (client.client_name or "").strip() if client else ""
    return name[:80] or DEFAULT_CLIENT_NAME


def get_pending_request(
    db: Session, request_id: str
) -> tuple[OAuthAuthorizationRequest, Optional[OAuthClientInformationFull]]:
    """Pedido ainda aberto (não respondido e dentro do prazo) e o cliente que o fez."""
    request = (
        db.query(OAuthAuthorizationRequest)
        .filter(OAuthAuthorizationRequest.id == request_id)
        .first()
    )
    if request is None or request.completed_at is not None or request.expires_at <= _utcnow():
        raise OAuthRequestError("Pedido de autorização inválido ou expirado. Volte ao assistente e conecte de novo.")
    return request, _load_client_info(db, request.client_id)


def _claim_request(db: Session, request_id: str) -> OAuthAuthorizationRequest:
    """Marca o pedido como respondido; só a primeira resposta vale."""
    now = _utcnow()
    claimed = db.execute(
        update(OAuthAuthorizationRequest)
        .where(
            OAuthAuthorizationRequest.id == request_id,
            OAuthAuthorizationRequest.completed_at.is_(None),
            OAuthAuthorizationRequest.expires_at > now,
        )
        .values(completed_at=now)
    ).rowcount
    if claimed != 1:
        raise OAuthRequestError("Pedido de autorização inválido ou expirado. Volte ao assistente e conecte de novo.")
    return db.query(OAuthAuthorizationRequest).filter(OAuthAuthorizationRequest.id == request_id).first()


def _connector_api_key(db: Session, organization_id: int, client_name: str) -> ApiKey:
    """Chave do conector na organização: reaproveita a ativa de mesmo nome, ou cria."""
    name = f"{CONNECTOR_KEY_NAME_PREFIX}{client_name}"[:100]
    existing = (
        db.query(ApiKey)
        .filter(
            ApiKey.organization_id == organization_id,
            ApiKey.source == API_KEY_SOURCE_OAUTH,
            ApiKey.name == name,
            ApiKey.is_active.is_(True),
        )
        .order_by(ApiKey.id.asc())
        .first()
    )
    if existing is not None:
        return existing
    api_key = ApiKey(
        organization_id=organization_id,
        name=name,
        key=f"oauth_{secrets.token_hex(24)}",
        is_active=True,
        source=API_KEY_SOURCE_OAUTH,
    )
    db.add(api_key)
    db.flush()
    return api_key


def approve_request(db: Session, request_id: str, user: User, created_ip: Optional[str] = None) -> str:
    """
    Usuário clicou em "Permitir": emite o código e devolve a URL de retorno
    do assistente (o commit fica com quem chama).
    """
    request = _claim_request(db, request_id)
    client = _load_client_info(db, request.client_id)
    if client is None:
        raise OAuthRequestError("O assistente que pediu acesso não está mais registrado. Conecte de novo.")

    api_key = _connector_api_key(db, user.organization_id, client_display_name(client))
    if created_ip and not api_key.created_ip:
        api_key.created_ip = created_ip

    code = secrets.token_urlsafe(32)
    now = _utcnow()
    db.add(OAuthAuthorizationCode(
        code_hash=hash_token(code),
        client_id=request.client_id,
        user_id=user.id,
        organization_id=user.organization_id,
        api_key_id=api_key.id,
        redirect_uri=request.redirect_uri,
        redirect_uri_provided_explicitly=request.redirect_uri_provided_explicitly,
        code_challenge=request.code_challenge,
        scopes=request.scopes,
        resource=request.resource,
        expires_at=now + AUTH_CODE_TTL,
        created_at=now,
    ))
    return construct_redirect_uri(request.redirect_uri, code=code, state=request.state)


def deny_request(db: Session, request_id: str) -> str:
    """Usuário clicou em "Cancelar": devolve a URL de retorno com access_denied."""
    request = _claim_request(db, request_id)
    return construct_redirect_uri(
        request.redirect_uri,
        error="access_denied",
        error_description="O usuario recusou o acesso.",
        state=request.state,
    )
