"""
Consentimento OAuth do conector MCP (tela /oauth/autorizar do site).
====================================================================
Quando um assistente de IA (Claude, ChatGPT...) pede acesso, o /authorize manda
o navegador do usuário para o site com ?req=<id>. A página, já com o login do
painel (JWT), usa estes endpoints para mostrar quem está pedindo acesso e para
registrar a resposta. A resposta traz a URL de retorno do assistente, para
onde o site redireciona o navegador.

O servidor de autorização em si (/authorize, /token...) fica em
app/services/oauth_provider.py e app/mcp_server.py.
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, oauth2_scheme
from app.core.rate_limit import get_stored_client_ip
from app.core.security import decode_access_token
from app.db.models import User
from app.db.session import get_db
from app.services.oauth_provider import (
    OAuthRequestError,
    approve_request,
    client_display_name,
    deny_request,
    get_pending_request,
    redirect_display,
)

router = APIRouter(prefix="/v1/oauth", tags=["OAuth - Conector MCP"])


class AuthorizationRequestInfo(BaseModel):
    """O que a tela de consentimento mostra ao usuário."""
    request_id: str
    client_name: str
    redirect_host: str
    scopes: list[str]
    user_email: str
    organization_name: str
    expires_at: datetime


class AuthorizationDecision(BaseModel):
    """Para onde o site deve mandar o navegador depois da resposta."""
    redirect_url: str


def _reject_impersonation(token: Optional[str]) -> None:
    """Admin em impersonação não autoriza conectores em nome do cliente."""
    payload = (decode_access_token(token) or {}) if token else {}
    if payload.get("impersonated"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Não é possível autorizar um assistente de IA durante a impersonação.",
        )


def _not_found(exc: OAuthRequestError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get(
    "/requests/{request_id}",
    response_model=AuthorizationRequestInfo,
    summary="Detalhes de um pedido de autorização",
)
def get_authorization_request(
    request_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        request, client = get_pending_request(db, request_id)
    except OAuthRequestError as exc:
        raise _not_found(exc)

    return AuthorizationRequestInfo(
        request_id=request.id,
        client_name=client_display_name(client),
        redirect_host=redirect_display(request.redirect_uri),
        scopes=request.scopes.split(),
        user_email=current_user.email,
        organization_name=current_user.organization.name,
        expires_at=request.expires_at,
    )


@router.post(
    "/requests/{request_id}/approve",
    response_model=AuthorizationDecision,
    summary="Permitir o acesso do assistente",
)
def approve_authorization_request(
    request_id: str,
    http_request: Request,
    current_user: User = Depends(get_current_user),
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    _reject_impersonation(token)
    try:
        redirect_url = approve_request(
            db,
            request_id,
            current_user,
            created_ip=get_stored_client_ip(http_request),
        )
    except OAuthRequestError as exc:
        db.rollback()
        raise _not_found(exc)
    db.commit()
    return AuthorizationDecision(redirect_url=redirect_url)


@router.post(
    "/requests/{request_id}/deny",
    response_model=AuthorizationDecision,
    summary="Recusar o acesso do assistente",
)
def deny_authorization_request(
    request_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        redirect_url = deny_request(db, request_id)
    except OAuthRequestError as exc:
        db.rollback()
        raise _not_found(exc)
    db.commit()
    return AuthorizationDecision(redirect_url=redirect_url)
