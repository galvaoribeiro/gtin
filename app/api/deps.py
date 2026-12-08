"""
Dependências compartilhadas da API.
===================================
Inclui autenticação por API key, JWT e outras dependências.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.db.models import API_KEY_SOURCE_OAUTH, ApiKey, Organization, User
from app.core.config import settings
from app.core.security import decode_access_token, tokens_match


@dataclass
class ApiKeyAuth:
    """Resultado da autenticação por API key."""
    organization: Organization
    api_key: ApiKey


# =============================================================================
# API Key Authentication (para endpoints públicos de API)
# =============================================================================

# Definir header de API key
# Aceita tanto "Authorization: Bearer <KEY>" quanto "X-API-Key: <KEY>"
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
authorization_header = APIKeyHeader(name="Authorization", auto_error=False)


# =============================================================================
# JWT Authentication (para dashboard/painel)
# =============================================================================

# OAuth2 scheme para JWT
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/v1/auth/login", auto_error=False)


def extract_api_key(
    x_api_key: Optional[str] = Security(api_key_header),
    authorization: Optional[str] = Security(authorization_header),
) -> Optional[str]:
    """
    Extrai a API key do header.
    
    Aceita:
    - X-API-Key: <API_KEY>
    - Authorization: Bearer <API_KEY>
    
    Returns:
        A API key extraída ou None se não encontrada.
    """
    # Primeiro, tenta X-API-Key
    if x_api_key:
        return x_api_key
    
    # Depois, tenta Authorization: Bearer <KEY>
    if authorization:
        if authorization.lower().startswith("bearer "):
            return authorization[7:]  # Remove "Bearer "
        # Aceita também sem "Bearer " prefix
        return authorization
    
    return None


def resolve_api_key(db: Session, api_key: Optional[str]) -> Optional[ApiKeyAuth]:
    """
    Valida uma API key e retorna organização + API key, ou None se inválida.

    Inválida = ausente, inexistente, inativa, sem organização ou de origem
    OAuth (a chave interna de um conector de IA não vale como API key; o
    conector se autentica com o access token, ver app/services/oauth_provider.py).
    Atualiza last_used_at no máx. 1x por dia (o commit fica com quem chama).
    Usada pela API REST (get_api_key_auth) e pelo servidor MCP (/mcp).
    """
    if not api_key:
        return None

    api_key_record = (
        db.query(ApiKey)
        .filter(ApiKey.key == api_key)
        .first()
    )
    if not api_key_record or not api_key_record.is_active:
        return None
    if api_key_record.source == API_KEY_SOURCE_OAUTH:
        return None

    organization = (
        db.query(Organization)
        .filter(Organization.id == api_key_record.organization_id)
        .first()
    )
    if not organization:
        return None

    now = datetime.utcnow()
    should_update_last_used = (
        api_key_record.last_used_at is None
        or (now - api_key_record.last_used_at) >= timedelta(days=1)
    )
    if should_update_last_used:
        api_key_record.last_used_at = now

    return ApiKeyAuth(organization=organization, api_key=api_key_record)


def get_api_key_auth(
    request: Request,
    api_key: Optional[str] = Depends(extract_api_key),
    db: Session = Depends(get_db),
) -> ApiKeyAuth:
    """
    Dependência que valida a API key e retorna organização + API key.

    Também armazena o api_key_id no request.state para uso posterior (logging).

    Args:
        request: Objeto Request do FastAPI
        api_key: API key extraída do header
        db: Sessão do banco de dados

    Returns:
        ApiKeyAuth com Organization e ApiKey associados

    Raises:
        HTTPException 401: Se a API key não for fornecida, inválida ou inativa
    """
    auth = resolve_api_key(db, api_key)
    if auth is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Armazenar api_key_id no request.state para uso no logging
    request.state.api_key_id = auth.api_key.id

    return auth


def get_current_organization_from_api_key(
    auth: ApiKeyAuth = Depends(get_api_key_auth),
) -> Organization:
    """
    Dependência que valida a API key e retorna apenas a organização.
    
    Mantida para compatibilidade com código existente.
    
    Args:
        auth: Resultado da autenticação por API key
        
    Returns:
        Organization associada à API key válida
    """
    return auth.organization


# =============================================================================
# JWT User Authentication (para dashboard)
# =============================================================================

def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """
    Dependência que valida o JWT e retorna o usuário autenticado.
    
    Args:
        token: JWT extraído do header Authorization: Bearer <token>
        db: Sessão do banco de dados
        
    Returns:
        User autenticado com sua Organization carregada
        
    Raises:
        HTTPException 401: Se o token não for fornecido, inválido ou expirado
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Não autenticado",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    if not token:
        raise credentials_exception
    
    # Decodificar e validar token
    payload = decode_access_token(token)
    if payload is None:
        raise credentials_exception
    
    # Extrair user_id do token
    user_id_str: str = payload.get("sub")
    if user_id_str is None:
        raise credentials_exception
    
    try:
        user_id = int(user_id_str)
    except ValueError:
        raise credentials_exception
    
    # Buscar usuário no banco
    user = db.query(User).filter(User.id == user_id).first()
    
    if user is None:
        raise credentials_exception
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuário desativado",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return user


def get_current_organization_from_user(
    current_user: User = Depends(get_current_user),
) -> Organization:
    """
    Dependência que retorna a organização do usuário autenticado.
    
    Útil para endpoints de dashboard que precisam da organização.
    
    Args:
        current_user: Usuário autenticado via JWT
        
    Returns:
        Organization do usuário
    """
    return current_user.organization


def require_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Dependência que exige que o usuário autenticado seja admin (staff).
    Retorna o User se for admin; caso contrário, 403.
    """
    if getattr(current_user, "role", None) != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito (admin).",
        )
    return current_user


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    value = authorization.strip()
    if value.lower().startswith("bearer "):
        token = value[7:].strip()
        return token or None
    return value or None


def require_admin_readonly_token(
    request: Request,
    authorization: Optional[str] = Security(authorization_header),
) -> None:
    """
    Autentica GET /api/admin/signups com ADMIN_READONLY_TOKEN.

    - Env var vazia/ausente: 503 (endpoint desabilitado)
    - Token ausente ou incorreto: 401
    - Comparação em tempo constante
    """
    from app.core.rate_limit import check_admin_readonly_rate_limit

    check_admin_readonly_rate_limit(request)

    expected = (settings.ADMIN_READONLY_TOKEN or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Consulta de cadastros desabilitada.",
        )

    provided = _extract_bearer_token(authorization)
    if provided is None or not tokens_match(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Não autenticado",
            headers={"WWW-Authenticate": "Bearer"},
        )

