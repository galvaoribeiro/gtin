"""
Configurações da aplicação.
============================
Carrega variáveis de ambiente e define configurações padrão.
"""

import os
from dotenv import load_dotenv

# Carregar variáveis de ambiente
load_dotenv()


class Settings:
    """Configurações da aplicação."""
    
    # JWT Settings
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "your-super-secret-key-change-in-production")
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

    # Token estático para GET /api/admin/signups (assistente/automação somente leitura).
    # Vazio = endpoint recusado (desabilitado).
    ADMIN_READONLY_TOKEN: str = (os.getenv("ADMIN_READONLY_TOKEN") or "").strip()
    
    # Environment
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    
    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")
    
    # Stripe Settings
    STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY: str = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    
    # Stripe Price IDs por plano
    STRIPE_PRICE_BASIC: str = os.getenv("STRIPE_PRICE_BASIC", "")
    STRIPE_PRICE_STARTER: str = os.getenv("STRIPE_PRICE_STARTER", "")
    STRIPE_PRICE_PRO: str = os.getenv("STRIPE_PRICE_PRO", "")
    STRIPE_PRICE_ADVANCED: str = os.getenv("STRIPE_PRICE_ADVANCED", "")
    # Plano negociado, provisionado apenas por administrador
    STRIPE_PRICE_ENTERPRISE: str = os.getenv("STRIPE_PRICE_ENTERPRISE", "")
    BILLING_PLAN_CHANGES_ENABLED: bool = os.getenv(
        "BILLING_PLAN_CHANGES_ENABLED", "true"
    ).lower() in ("true", "1", "yes")
    
    # Redis Settings (para rate limiting)
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    REDIS_ENABLED: bool = os.getenv("REDIS_ENABLED", "true").lower() in ("true", "1", "yes")

    # Password Reset (e tela de consentimento OAuth do conector MCP)
    FRONTEND_BASE_URL: str = os.getenv("FRONTEND_BASE_URL", "http://localhost:3000")

    # URL pública desta API (sem barra no fim). É o "issuer" OAuth e a base do
    # recurso /mcp anunciados aos assistentes de IA. Em produção defina
    # API_PUBLIC_URL=https://api.pesquisagtin.com.br; sem ela, usa o domínio
    # público que o Railway injeta (RAILWAY_PUBLIC_DOMAIN) ou o localhost.
    API_PUBLIC_URL: str = (
        os.getenv("API_PUBLIC_URL")
        or (f"https://{os.getenv('RAILWAY_PUBLIC_DOMAIN')}" if os.getenv("RAILWAY_PUBLIC_DOMAIN") else "")
        or "http://localhost:8000"
    ).strip().rstrip("/")
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("PASSWORD_RESET_TOKEN_EXPIRE_MINUTES", "30"))

    # SMTP (e-mail)
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME: str = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM: str = os.getenv("SMTP_FROM", "Pesquisa GTIN <no-reply@pesquisagtin.com.br>")
    SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "true").lower() in ("true", "1", "yes")
    SMTP_USE_SSL: bool = os.getenv("SMTP_USE_SSL", "false").lower() in ("true", "1", "yes")

    # E-mails de ciclo de vida (ação 3). Tudo desligado por padrão.
    # Só envia de verdade com EMAIL_LIFECYCLE_ENABLED=true.
    EMAIL_LIFECYCLE_ENABLED: bool = os.getenv("EMAIL_LIFECYCLE_ENABLED", "false").lower() in ("true", "1", "yes")
    # Boas-vindas e dias 2/7 só para contas criadas a partir desta data (AAAA-MM-DD).
    # Evita disparar para toda a base antiga ao ligar o job.
    EMAIL_LIFECYCLE_START: str = os.getenv("EMAIL_LIFECYCLE_START", "").strip()
    # Organizações que nunca recebem estes e-mails (ids separados por vírgula).
    # Em produção é obrigatório: use "none" para registrar que ninguém é excluído.
    EMAIL_EXCLUDED_ORG_IDS: str = os.getenv("EMAIL_EXCLUDED_ORG_IDS", "").strip()
    # Fora de produção, só estes destinatários recebem (e-mails ou @dominio, por vírgula).
    EMAIL_ALLOWED_RECIPIENTS: str = os.getenv("EMAIL_ALLOWED_RECIPIENTS", "").strip()
    # Em produção, a allowlist acima deixa de valer nesta data (AAAA-MM-DD, meia-noite BRT):
    # serve para um teste controlado com liberação geral agendada.
    EMAIL_ALLOWED_RECIPIENTS_UNTIL: str = os.getenv("EMAIL_ALLOWED_RECIPIENTS_UNTIL", "").strip()
    EMAIL_REPLY_TO: str = os.getenv("EMAIL_REPLY_TO", "contato@pesquisagtin.com.br").strip()
    EMAIL_MAX_PER_RUN: int = int(os.getenv("EMAIL_MAX_PER_RUN", "50"))
    # Segredo dos links de descadastro (padrão: JWT_SECRET_KEY). Job e API precisam do mesmo valor.
    EMAIL_UNSUBSCRIBE_SECRET: str = os.getenv("EMAIL_UNSUBSCRIBE_SECRET", "").strip()
    # URL pública da API, usada nos links de descadastro e no curl dos e-mails.
    API_PUBLIC_BASE_URL: str = os.getenv("API_PUBLIC_BASE_URL", "https://api.pesquisagtin.com.br").rstrip("/")


settings = Settings()

