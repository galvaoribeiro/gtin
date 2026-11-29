"""
Schemas Pydantic para Users e Autenticação.
============================================
Define os modelos de entrada e saída para login e usuários.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, EmailStr


# =============================================================================
# User Schemas
# =============================================================================

class UserBase(BaseModel):
    """Schema base para User."""
    email: EmailStr = Field(..., description="Email do usuário")


class UserCreate(UserBase):
    """Schema para criar um usuário."""
    password: str = Field(..., min_length=8, description="Senha (mínimo 8 caracteres)")
    organization_id: int = Field(..., description="ID da organização")


class UserRegister(UserBase):
    """Schema para registro público de usuário (cria org automaticamente)."""
    password: str = Field(..., min_length=8, description="Senha (mínimo 8 caracteres)")
    organization_name: str = Field(..., min_length=2, max_length=255, description="Nome da organização")


class UserUpdate(BaseModel):
    """Schema para atualizar dados do usuário e organização."""
    email: Optional[EmailStr] = Field(None, description="Novo email do usuário")
    organization_name: Optional[str] = Field(None, min_length=2, max_length=255, description="Novo nome da organização")


class UserResponse(UserBase):
    """Schema de resposta para User."""
    id: int = Field(..., description="ID do usuário")
    organization_id: int = Field(..., description="ID da organização")
    organization_name: Optional[str] = Field(None, description="Nome da organização")
    plan: Optional[str] = Field(None, description="Plano atual: free, basic, starter, pro, advanced, enterprise")
    monthly_limit: Optional[int] = Field(None, description="Limite mensal do plano")
    batch_limit: Optional[int] = Field(None, description="Limite de GTINs por consulta em lote")
    role: str = Field(default="user", description="Papel do usuário: user, admin")
    is_active: bool = Field(..., description="Se o usuário está ativo")
    created_at: datetime = Field(..., description="Data de criação")

    impersonated: bool = Field(default=False, description="Sessão de impersonação ativa")
    actor_user_id: Optional[int] = Field(None, description="ID do admin que está impersonando")
    actor_email: Optional[str] = Field(None, description="Email do admin que está impersonando")
    show_upgrade_notices: bool = Field(
        default=True,
        description="Se o painel pode mostrar ofertas (planos, Bulk). False para organizações em EMAIL_EXCLUDED_ORG_IDS.",
    )
    
    class Config:
        from_attributes = True


# =============================================================================
# Auth Schemas
# =============================================================================

class UserLogin(BaseModel):
    """Schema para login."""
    email: EmailStr = Field(..., description="Email do usuário")
    password: str = Field(..., description="Senha")


class Token(BaseModel):
    """Schema de resposta do token JWT."""
    access_token: str = Field(..., description="Token JWT de acesso")
    token_type: str = Field(default="bearer", description="Tipo do token")


class TokenData(BaseModel):
    """Schema com dados extraídos do token."""
    user_id: Optional[int] = None
    email: Optional[str] = None


# =============================================================================
# Password Reset Schemas
# =============================================================================

class ForgotPasswordRequest(BaseModel):
    """Schema para solicitar recuperação de senha."""
    email: EmailStr = Field(..., description="Email da conta")


class ResetPasswordRequest(BaseModel):
    """Schema para redefinir a senha."""
    token: str = Field(..., min_length=1, description="Token de recuperação recebido por e-mail")
    new_password: str = Field(..., min_length=8, description="Nova senha (mínimo 8 caracteres)")


class MessageResponse(BaseModel):
    """Schema de resposta genérica com mensagem."""
    detail: str = Field(..., description="Mensagem de retorno")

