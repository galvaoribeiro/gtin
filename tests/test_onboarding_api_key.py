"""Ação 1: chave criada no cadastro e passo 'consulte seu primeiro GTIN'."""

from datetime import date, datetime

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.v1.api_keys import router as api_keys_router
from app.api.v1.auth import router as auth_router
from app.api.v1.dashboard import NO_ACTIVE_KEY_DETAIL, get_user_api_key, router as dashboard_router
from app.db.models import ApiKey, Organization, OrganizationUsageMonthly, User
from app.db.session import get_db
from app.services.api_key_service import (
    DEFAULT_API_KEY_NAME,
    ONBOARDING_SAMPLE_GTIN,
    get_or_create_dashboard_api_key,
)


def _request(client_host="203.0.113.7"):
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [],
        "client": (client_host, 123),
        "server": ("test", 80),
    }
    return Request(scope)


@pytest.fixture
def onboarding_client(db_engine, db_session):
    OrganizationUsageMonthly.__table__.create(bind=db_engine)
    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(api_keys_router)
    app.include_router(dashboard_router)

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client


def _register(client, email):
    response = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "senha-forte-123", "organization_name": "Loja Teste"},
        headers={"X-Forwarded-For": "198.51.100.30"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def _org(db_session, name="Org"):
    org = Organization(name=name, plan="free")
    db_session.add(org)
    db_session.flush()
    user = User(
        email=f"{name.lower()}@example.com",
        hashed_password="x",
        organization_id=org.id,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    return org, user


def test_register_creates_one_active_key_with_signup_ip(onboarding_client, db_session):
    _register(onboarding_client, "novo@example.com")
    user = db_session.query(User).filter(User.email == "novo@example.com").one()
    keys = db_session.query(ApiKey).filter(ApiKey.organization_id == user.organization_id).all()
    assert len(keys) == 1
    assert keys[0].is_active is True
    assert keys[0].name == DEFAULT_API_KEY_NAME
    assert keys[0].created_ip == "198.51.100.30"
    assert keys[0].key.startswith("sk_live_")


def test_onboarding_shows_unused_signup_key_and_sample_gtin(onboarding_client, db_session):
    token = _register(onboarding_client, "passos@example.com")
    response = onboarding_client.get(
        "/v1/dashboard/onboarding", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    body = response.json()
    user = db_session.query(User).filter(User.email == "passos@example.com").one()
    key = db_session.query(ApiKey).filter(ApiKey.organization_id == user.organization_id).one()
    assert body["first_query_done"] is False
    assert body["has_active_key"] is True
    assert body["sample_gtin"] == ONBOARDING_SAMPLE_GTIN
    assert body["api_key"] == key.key
    assert body["api_key_masked"] == key.get_masked_key()


def test_onboarding_hides_full_key_after_api_use(onboarding_client, db_session):
    token = _register(onboarding_client, "usada@example.com")
    user = db_session.query(User).filter(User.email == "usada@example.com").one()
    key = db_session.query(ApiKey).filter(ApiKey.organization_id == user.organization_id).one()
    key.last_used_at = datetime.utcnow()
    db_session.commit()

    body = onboarding_client.get(
        "/v1/dashboard/onboarding", headers={"Authorization": f"Bearer {token}"}
    ).json()
    assert body["api_key"] is None
    assert body["api_key_masked"] == key.get_masked_key()


def test_onboarding_marks_first_query_done(onboarding_client, db_session):
    token = _register(onboarding_client, "consultou@example.com")
    user = db_session.query(User).filter(User.email == "consultou@example.com").one()
    db_session.add(
        OrganizationUsageMonthly(
            organization_id=user.organization_id,
            usage_month=date(2026, 11, 1),
            success_count=1,
            error_count=0,
        )
    )
    db_session.commit()

    body = onboarding_client.get(
        "/v1/dashboard/onboarding", headers={"Authorization": f"Bearer {token}"}
    ).json()
    assert body["first_query_done"] is True


def test_dashboard_creates_key_for_org_that_never_had_one(db_session):
    org, user = _org(db_session, "SemChave")
    key = get_user_api_key(db_session, user, _request())
    assert key.is_active is True
    assert key.name == DEFAULT_API_KEY_NAME
    assert key.created_ip == "203.0.113.7"
    assert db_session.query(ApiKey).filter(ApiKey.organization_id == org.id).count() == 1


def test_dashboard_reuses_existing_active_key(db_session):
    org, user = _org(db_session, "ComChave")
    existing = ApiKey(organization_id=org.id, name="Minha", key="sk_live_existente", is_active=True)
    db_session.add(existing)
    db_session.commit()

    key = get_or_create_dashboard_api_key(db_session, org)
    assert key.id == existing.id
    assert db_session.query(ApiKey).filter(ApiKey.organization_id == org.id).count() == 1


def test_dashboard_does_not_recreate_revoked_keys(db_session):
    org, user = _org(db_session, "Revogada")
    db_session.add(ApiKey(organization_id=org.id, name="Antiga", key="sk_live_revogada", is_active=False))
    db_session.commit()

    assert get_or_create_dashboard_api_key(db_session, org) is None
    with pytest.raises(HTTPException) as exc:
        get_user_api_key(db_session, user, _request())
    assert exc.value.status_code == 403
    assert exc.value.detail == NO_ACTIVE_KEY_DETAIL
    assert db_session.query(ApiKey).filter(ApiKey.organization_id == org.id).count() == 1
