-- Fase 2 do conector MCP: OAuth 2.1 para assistentes de IA (Claude, ChatGPT).
-- Uma coluna nova em api_keys (origem da chave) e quatro tabelas novas.
-- O boot da API aplica o mesmo DDL (ensure_oauth_schema em app/db/models.py).
-- Teste a seco: rodar dentro de BEGIN; ... ROLLBACK; antes de aplicar.

ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'manual';

CREATE TABLE IF NOT EXISTS oauth_clients (
    id SERIAL PRIMARY KEY,
    client_id VARCHAR(64) NOT NULL UNIQUE,
    client_name VARCHAR(255),
    client_info TEXT NOT NULL,
    created_ip VARCHAR(45),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_oauth_clients_client_id ON oauth_clients (client_id);

CREATE TABLE IF NOT EXISTS oauth_authorization_requests (
    id VARCHAR(64) PRIMARY KEY,
    client_id VARCHAR(64) NOT NULL,
    redirect_uri TEXT NOT NULL,
    redirect_uri_provided_explicitly BOOLEAN NOT NULL DEFAULT TRUE,
    code_challenge VARCHAR(128) NOT NULL,
    state TEXT,
    scopes VARCHAR(255) NOT NULL DEFAULT '',
    resource TEXT,
    expires_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_oauth_authorization_requests_client_id ON oauth_authorization_requests (client_id);
CREATE INDEX IF NOT EXISTS ix_oauth_authorization_requests_expires_at ON oauth_authorization_requests (expires_at);

CREATE TABLE IF NOT EXISTS oauth_authorization_codes (
    code_hash VARCHAR(64) PRIMARY KEY,
    client_id VARCHAR(64) NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    api_key_id INTEGER NOT NULL REFERENCES api_keys(id) ON DELETE CASCADE,
    redirect_uri TEXT NOT NULL,
    redirect_uri_provided_explicitly BOOLEAN NOT NULL DEFAULT TRUE,
    code_challenge VARCHAR(128) NOT NULL,
    scopes VARCHAR(255) NOT NULL DEFAULT '',
    resource TEXT,
    expires_at TIMESTAMP NOT NULL,
    used_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_oauth_authorization_codes_client_id ON oauth_authorization_codes (client_id);
CREATE INDEX IF NOT EXISTS ix_oauth_authorization_codes_expires_at ON oauth_authorization_codes (expires_at);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    id SERIAL PRIMARY KEY,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    token_type VARCHAR(10) NOT NULL,
    grant_id VARCHAR(32) NOT NULL,
    client_id VARCHAR(64) NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    api_key_id INTEGER NOT NULL REFERENCES api_keys(id) ON DELETE CASCADE,
    scopes VARCHAR(255) NOT NULL DEFAULT '',
    resource TEXT,
    expires_at TIMESTAMP NOT NULL,
    revoked_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_token_hash ON oauth_tokens (token_hash);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_grant_id ON oauth_tokens (grant_id);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_client_id ON oauth_tokens (client_id);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_user_id ON oauth_tokens (user_id);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_organization_id ON oauth_tokens (organization_id);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_api_key_id ON oauth_tokens (api_key_id);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_expires_at ON oauth_tokens (expires_at);
