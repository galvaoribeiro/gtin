"""Ação 3: e-mails de ativação e de cota."""

from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.emails import router as emails_router
from app.core.config import settings
from app.db.models import (
    ApiKey,
    EmailLog,
    EmailUnsubscribe,
    Organization,
    OrganizationUsageMonthly,
    User,
)
from app.db.session import get_db
from app.services import lifecycle_emails as le

# 29/11/2026 15:00 UTC = 12:00 em Brasília (horário comercial)
NOW = datetime(2026, 11, 29, 15, 0, 0)
NIGHT = datetime(2026, 11, 29, 3, 0, 0)  # 00:00 em Brasília


@pytest.fixture
def db(db_engine, db_session):
    OrganizationUsageMonthly.__table__.create(bind=db_engine)
    EmailLog.__table__.create(bind=db_engine)
    EmailUnsubscribe.__table__.create(bind=db_engine)
    return db_session


@pytest.fixture(autouse=True)
def email_settings(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_LIFECYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "EMAIL_LIFECYCLE_START", "2026-11-01")
    monkeypatch.setattr(settings, "EMAIL_EXCLUDED_ORG_IDS", "")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS", "@example.com")
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "EMAIL_UNSUBSCRIBE_SECRET", "segredo-de-teste")
    monkeypatch.setattr(settings, "API_PUBLIC_BASE_URL", "https://api.test")
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "https://site.test")
    monkeypatch.setattr(settings, "EMAIL_MAX_PER_RUN", 50)
    # O mês corrente dos avisos de cota fica fixo em novembro/2026.
    monkeypatch.setattr(le, "get_current_month_start_sao_paulo", lambda: date(2026, 11, 1))


def _account(db, name, created_at, plan="free", email=None, key=True, **org_fields):
    org = Organization(name=name, plan=plan, created_at=created_at, **org_fields)
    db.add(org)
    db.flush()
    user = User(
        email=email or f"{name.lower().replace(' ', '-')}@example.com",
        hashed_password="x",
        organization_id=org.id,
        is_active=True,
        created_at=created_at,
    )
    db.add(user)
    if key:
        db.add(ApiKey(organization_id=org.id, name="Chave principal", key=f"sk_live_{name.lower().replace(' ', '')}", is_active=True))
    db.commit()
    return org, user


def _usage(db, org, success, month=date(2026, 11, 1)):
    db.add(OrganizationUsageMonthly(organization_id=org.id, usage_month=month, success_count=success, error_count=0))
    db.commit()


def _kinds(candidates):
    return sorted((c.kind, c.email) for c in candidates)


class FakeSender:
    def __init__(self, fail=False):
        self.messages = []
        self.fail = fail

    def __call__(self, msg):
        if self.fail:
            raise RuntimeError("smtp fora do ar")
        self.messages.append(msg)


# ---------------------------------------------------------------- seleção

def test_welcome_only_for_accounts_created_after_start(db):
    _account(db, "Nova", NOW - timedelta(hours=1))
    _account(db, "Antiga", datetime(2026, 10, 20))
    assert _kinds(le.find_candidates(db, NOW)) == [("welcome", "nova@example.com")]


def test_welcome_has_no_full_key_or_curl(db):
    _account(db, "Nova", NOW - timedelta(hours=1))
    candidate = le.find_candidates(db, NOW)[0]
    msg = le.build_message(candidate)
    plain = msg.get_body(preferencelist=("plain",)).get_content()
    html_body = msg.get_body(preferencelist=("html",)).get_content()
    assert msg["Subject"] == "Sua conta no Pesquisa GTIN está pronta"
    for body in (plain, html_body):
        assert "sk_live_nova" not in body
        assert "curl" not in body
    assert "7894900011517" in plain
    assert "https://site.test/dashboard" in plain


def test_activation_d2_uses_placeholder_key(db):
    _account(db, "Parada", NOW - timedelta(hours=60))
    candidate = le.find_candidates(db, NOW)[0]
    assert candidate.kind == "activation_d2"
    plain = le.build_message(candidate).get_body(preferencelist=("plain",)).get_content()
    assert "sk_live_parada" not in plain
    assert 'curl -H "X-API-Key: SUA_CHAVE"' in plain
    assert "Chave de Acesso" in plain


def test_activation_d2_only_without_successful_query_and_in_business_hours(db):
    sem_consulta, _ = _account(db, "Sem Consulta", NOW - timedelta(hours=60))
    com_consulta, _ = _account(db, "Com Consulta", NOW - timedelta(hours=60))
    _usage(db, com_consulta, 3)

    assert _kinds(le.find_candidates(db, NOW)) == [("activation_d2", "sem-consulta@example.com")]
    # De madrugada em Brasília, dias 2 e 7 esperam.
    night_kinds = [c.kind for c in le.find_candidates(db, NIGHT - timedelta(hours=0))]
    assert "activation_d2" not in night_kinds


def test_no_back_to_back_lifecycle_emails(db):
    _, user = _account(db, "Atrasada", NOW - timedelta(hours=47))
    sender = FakeSender()
    le.run(db, dry_run=False, now_utc=NOW, sender=sender)  # boas-vindas atrasadas
    le.run(db, dry_run=False, now_utc=NOW + timedelta(hours=2), sender=sender)  # já seria dia 2
    assert [m["Subject"] for m in sender.messages] == ["Sua conta no Pesquisa GTIN está pronta"]
    later = le.find_candidates(db, NOW + timedelta(hours=21))
    assert [c.kind for c in later] == ["activation_d2"]


def test_tips_d7_only_for_accounts_that_queried(db):
    com_consulta, _ = _account(db, "Ativa", NOW - timedelta(days=8))
    _account(db, "Parada", NOW - timedelta(days=8))
    _usage(db, com_consulta, 5)
    assert _kinds(le.find_candidates(db, NOW)) == [("tips_d7", "ativa@example.com")]


def test_quota_alerts_at_80_and_100_percent(db):
    org80, _ = _account(db, "Oitenta", datetime(2026, 1, 1))
    org100, _ = _account(db, "Cem", datetime(2026, 1, 1))
    org50, _ = _account(db, "Metade", datetime(2026, 1, 1))
    _usage(db, org80, 85)
    _usage(db, org100, 100)
    _usage(db, org50, 50)

    candidates = le.find_candidates(db, NOW)
    assert _kinds(candidates) == [("quota_100", "cem@example.com"), ("quota_80", "oitenta@example.com")]
    assert all(c.period_key == "2026-11" for c in candidates)
    q100 = next(c for c in candidates if c.kind == "quota_100")
    subject, _ = le.render(q100)
    assert subject == "Suas consultas do mês acabaram"
    assert q100.context["reset_label"] == "1º de dezembro"


def test_quota_ignores_enterprise(db):
    org, _ = _account(db, "Grande", datetime(2026, 1, 1), plan="enterprise")
    _usage(db, org, 50_000)
    assert le.find_candidates(db, NOW) == []


def test_excluded_orgs_never_receive(db, monkeypatch):
    nova, _ = _account(db, "Nova", NOW - timedelta(hours=1))
    limite, _ = _account(db, "Limite", datetime(2026, 1, 1))
    _usage(db, limite, 100)
    monkeypatch.setattr(settings, "EMAIL_EXCLUDED_ORG_IDS", f"{nova.id}, {limite.id}")
    assert le.find_candidates(db, NOW) == []


def test_unsubscribed_users_never_receive(db):
    _, user = _account(db, "Saiu", NOW - timedelta(hours=1))
    db.add(EmailUnsubscribe(user_id=user.id, source="link"))
    db.commit()
    assert le.find_candidates(db, NOW) == []


# ---------------------------------------------------------------- envio

def test_real_send_is_blocked_when_disabled(db, monkeypatch):
    _account(db, "Nova", NOW - timedelta(hours=1))
    monkeypatch.setattr(settings, "EMAIL_LIFECYCLE_ENABLED", False)
    sender = FakeSender()
    report = le.run(db, dry_run=False, now_utc=NOW, sender=sender)
    assert "EMAIL_LIFECYCLE_ENABLED está desligado" in report.blockers
    assert sender.messages == []
    assert db.query(EmailLog).count() == 0


def test_production_requires_exclusion_list(db, monkeypatch):
    _account(db, "Nova", NOW - timedelta(hours=1))
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS", "")
    sender = FakeSender()
    report = le.run(db, dry_run=False, now_utc=NOW, sender=sender)
    assert any("EMAIL_EXCLUDED_ORG_IDS" in reason for reason in report.blockers)
    assert sender.messages == []


def test_production_accepts_explicit_none_as_no_exclusions(db, monkeypatch):
    org, _ = _account(db, "Nova", NOW - timedelta(hours=1))
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS", "")
    monkeypatch.setattr(settings, "EMAIL_EXCLUDED_ORG_IDS", "none")
    assert le.excluded_org_ids() == set()
    sender = FakeSender()
    report = le.run(db, dry_run=False, now_utc=NOW, sender=sender)
    assert report.blockers == []
    assert [m["To"] for m in sender.messages] == ["nova@example.com"]


def test_production_allowlist_limits_recipients_for_controlled_test(db, monkeypatch):
    _account(db, "Cliente", NOW - timedelta(hours=1), email="cliente@empresa.com.br")
    _account(db, "Dono", NOW - timedelta(hours=1), email="dono+teste@example.com")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "EMAIL_EXCLUDED_ORG_IDS", "none")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS", "dono+teste@example.com")
    sender = FakeSender()
    le.run(db, dry_run=False, now_utc=NOW, sender=sender)
    assert [m["To"] for m in sender.messages] == ["dono+teste@example.com"]


def test_production_allowlist_expires_on_scheduled_date(db, monkeypatch):
    _account(db, "Cliente", NOW - timedelta(hours=1), email="cliente@empresa.com.br")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "EMAIL_EXCLUDED_ORG_IDS", "none")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS", "dono+teste@example.com")
    # 30/11 em Brasília: liberação geral marcada para 01/12.
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS_UNTIL", "2026-11-30")
    before = datetime(2026, 11, 30, 2, 59)  # 29/11 23:59 BRT
    after = datetime(2026, 11, 30, 3, 0)    # 30/11 00:00 BRT
    assert not le.allowlist_expired(before)
    assert le.allowlist_expired(after)
    sender = FakeSender()
    le.run(db, dry_run=False, now_utc=before, sender=sender)
    assert sender.messages == []
    le.run(db, dry_run=False, now_utc=after, sender=sender)
    assert [m["To"] for m in sender.messages] == ["cliente@empresa.com.br"]


def test_allowlist_never_expires_outside_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS", "eu@example.com")
    monkeypatch.setattr(settings, "EMAIL_ALLOWED_RECIPIENTS_UNTIL", "2020-01-01")
    assert not le.allowlist_expired(datetime(2026, 12, 1))
    assert not le.recipient_allowed("cliente@empresa.com.br", datetime(2026, 12, 1))


def test_outside_production_only_allowlisted_recipients(db, monkeypatch):
    _account(db, "Nova", NOW - timedelta(hours=1), email="cliente@empresa.com.br")
    _account(db, "Teste", NOW - timedelta(hours=1), email="eu@example.com")
    sender = FakeSender()
    report = le.run(db, dry_run=False, now_utc=NOW, sender=sender)
    assert [m["To"] for m in sender.messages] == ["eu@example.com"]
    assert len(report.skipped_not_allowed) == 1


def test_dry_run_sends_and_writes_nothing(db):
    _account(db, "Nova", NOW - timedelta(hours=1))
    sender = FakeSender()
    report = le.run(db, dry_run=True, now_utc=NOW, sender=sender)
    assert [c.kind for c in report.planned] == ["welcome"]
    assert sender.messages == []
    assert db.query(EmailLog).count() == 0


def test_each_email_is_sent_once(db):
    _account(db, "Nova", NOW - timedelta(hours=1))
    sender = FakeSender()
    le.run(db, dry_run=False, now_utc=NOW, sender=sender)
    le.run(db, dry_run=False, now_utc=NOW + timedelta(hours=1), sender=sender)
    assert len(sender.messages) == 1
    assert db.query(EmailLog).filter(EmailLog.status == "sent").count() == 1


def test_failures_are_logged_and_retried_at_most_three_times(db):
    _account(db, "Nova", NOW - timedelta(hours=1))
    for _ in range(5):
        le.run(db, dry_run=False, now_utc=NOW, sender=FakeSender(fail=True))
    failures = db.query(EmailLog).filter(EmailLog.status == "failed").all()
    assert len(failures) == le.MAX_FAILURES_PER_EMAIL
    assert "smtp fora do ar" in failures[0].error


def test_message_has_unsubscribe_headers_and_reply_to(db):
    _, user = _account(db, "Nova", NOW - timedelta(hours=1))
    msg = le.build_message(le.find_candidates(db, NOW)[0])
    url = le.unsubscribe_url(user.id)
    assert msg["List-Unsubscribe"] == f"<{url}>"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert msg["Reply-To"] == settings.EMAIL_REPLY_TO
    assert url in msg.get_body(preferencelist=("plain",)).get_content()
    assert url.replace("&", "&amp;") in msg.get_body(preferencelist=("html",)).get_content()


# ---------------------------------------------------------------- descadastro

def test_unsubscribe_token_roundtrip_and_tampering():
    token = le.unsubscribe_token(42)
    assert le.verify_unsubscribe_token(token) == 42
    assert le.verify_unsubscribe_token(token.replace("42.", "43.")) is None
    assert le.verify_unsubscribe_token("lixo") is None
    assert le.verify_unsubscribe_token("") is None


@pytest.fixture
def emails_client(db):
    app = FastAPI()
    app.include_router(emails_router)

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        yield client


def test_unsubscribe_get_shows_form_without_unsubscribing(emails_client, db):
    _, user = _account(db, "Nova", NOW)
    response = emails_client.get(f"/v1/emails/unsubscribe?t={le.unsubscribe_token(user.id)}")
    assert response.status_code == 200
    assert "Confirmar descadastro" in response.text
    assert db.query(EmailUnsubscribe).count() == 0


def test_unsubscribe_post_registers_once(emails_client, db):
    _, user = _account(db, "Nova", NOW)
    url = f"/v1/emails/unsubscribe?t={le.unsubscribe_token(user.id)}"
    assert emails_client.post(url, data={"List-Unsubscribe": "One-Click"}).status_code == 200
    assert emails_client.post(url).status_code == 200
    assert db.query(EmailUnsubscribe).filter(EmailUnsubscribe.user_id == user.id).count() == 1


def test_unsubscribe_rejects_invalid_token(emails_client, db):
    assert emails_client.get("/v1/emails/unsubscribe?t=1.assinatura-falsa").status_code == 400
    assert emails_client.post("/v1/emails/unsubscribe?t=1.assinatura-falsa").status_code == 400
    assert db.query(EmailUnsubscribe).count() == 0
