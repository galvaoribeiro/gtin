-- Ação 3: e-mails de ativação e de cota.
-- Duas tabelas novas; nenhuma tabela existente é alterada.
-- Teste a seco: rodar dentro de BEGIN; ... ROLLBACK; antes de aplicar.

CREATE TABLE IF NOT EXISTS email_log (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    kind VARCHAR(40) NOT NULL,
    period_key VARCHAR(20) NOT NULL DEFAULT '',
    status VARCHAR(20) NOT NULL,
    error VARCHAR(500),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_email_log_user_id ON email_log (user_id);
CREATE INDEX IF NOT EXISTS ix_email_log_organization_id ON email_log (organization_id);
CREATE INDEX IF NOT EXISTS ix_email_log_created_at ON email_log (created_at);
-- Um envio bem-sucedido por (usuário, tipo, período).
CREATE UNIQUE INDEX IF NOT EXISTS uq_email_log_sent
    ON email_log (user_id, kind, period_key)
    WHERE status = 'sent';

CREATE TABLE IF NOT EXISTS email_unsubscribes (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    source VARCHAR(40) NOT NULL DEFAULT 'link',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
