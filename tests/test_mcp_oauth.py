"""OAuth 2.1 do conector MCP: registro, consentimento, tokens, /mcp e revogação."""

import base64
import hashlib
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.core.rate_limit as rate_limit
import app.db.session as db_session
from app.api.deps import resolve_api_key
from app.api.v1.api_keys import router as api_keys_router
from app.api.v1.oauth import router as oauth_router
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import (
    OAUTH_TABLES,
    ApiKey,
    ApiKeyUsageDaily,
    OAuthAuthorizationRequest,
    Organization,
    OrganizationUsageMonthly,
    User,
    ensure_oauth_schema,
)
from app.mcp_server import MCP_PATH, build_mcp_endpoint, build_oauth_routes

PROTOCOL_VERSION = "2025-06-18"
REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
MANUAL_KEY = "sk_live_oauth_manual"
GTIN = "7894900011517"


@pytest.fixture
def engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for model in (Organization, User, ApiKey, ApiKeyUsageDaily, OrganizationUsageMonthly):
        model.__table__.create(bind=engine)
    for table in OAUTH_TABLES:
        table.create(bind=engine)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE products (gtin TEXT PRIMARY KEY, gtin_type INTEGER, brand TEXT, product_name TEXT,"
            " origin_country TEXT, ncm TEXT, cest TEXT, gross_weight_value NUMERIC, gross_weight_unit TEXT)"
        ))
        conn.execute(text(
            f"INSERT INTO products VALUES ('{GTIN}', 13, 'COCA COLA', 'REFRIGERANTE COCA COLA 2L',"
            " 'BR', '22021000', NULL, 2.05, 'KGM')"
        ))
    yield engine
    engine.dispose()


@pytest.fixture
def users(engine):
    Session = sessionmaker(bind=engine)
    db = Session()
    org = Organization(name="Mercado Teste", plan="free")
    other = Organization(name="Outra", plan="free")
    db.add_all([org, other])
    db.flush()
    user = User(email="dono@teste.com", hashed_password="x", organization_id=org.id)
    stranger = User(email="outro@teste.com", hashed_password="x", organization_id=other.id)
    db.add_all([user, stranger])
    db.add(ApiKey(key=MANUAL_KEY, organization_id=org.id, is_active=True, name="Chave principal"))
    db.commit()
    ids = {"org": org.id, "user": user.id, "stranger": stranger.id}
    db.close()
    return ids


@pytest.fixture
def client(engine, users, monkeypatch):
    monkeypatch.setattr(db_session, "SessionLocal", sessionmaker(autocommit=False, autoflush=False, bind=engine))
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: None)

    endpoint, manager = build_mcp_endpoint()

    @asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(oauth_router)
    app.include_router(api_keys_router)
    app.add_route(MCP_PATH, endpoint, include_in_schema=False)
    app.router.routes.extend(build_oauth_routes())
    with TestClient(app) as test_client:
        yield test_client


def jwt_for(user_id, **extra):
    return {"Authorization": f"Bearer {create_access_token({'sub': str(user_id), **extra})}"}


def pkce_pair():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def register(client, redirect_uris=(REDIRECT_URI,), client_name="Claude"):
    return client.post("/register", json={
        "redirect_uris": list(redirect_uris),
        "client_name": client_name,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_post",
    })


def start_authorization(client, registered, challenge, state="estado-123"):
    response = client.get("/authorize", params={
        "response_type": "code",
        "client_id": registered["client_id"],
        "redirect_uri": REDIRECT_URI,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "scope": "gtin",
        "resource": f"{settings.API_PUBLIC_URL}{MCP_PATH}",
    }, follow_redirects=False)
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{settings.FRONTEND_BASE_URL}/oauth/autorizar?req=")
    return parse_qs(urlparse(location).query)["req"][0]


def exchange_code(client, registered, code, verifier):
    return client.post("/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": registered["client_id"],
        "client_secret": registered["client_secret"],
        "code_verifier": verifier,
    })


def connect(client, users):
    """Fluxo completo até ter tokens; devolve (registro, tokens)."""
    registered = register(client).json()
    verifier, challenge = pkce_pair()
    request_id = start_authorization(client, registered, challenge)
    approved = client.post(f"/v1/oauth/requests/{request_id}/approve", headers=jwt_for(users["user"]))
    assert approved.status_code == 200, approved.text
    code = parse_qs(urlparse(approved.json()["redirect_url"]).query)["code"][0]
    tokens = exchange_code(client, registered, code, verifier)
    assert tokens.status_code == 200, tokens.text
    return registered, tokens.json()


def call_tool(client, token, name="consultar_gtin", arguments=None):
    return client.post(MCP_PATH, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {"gtin": GTIN}},
    }, headers={
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
        "Authorization": f"Bearer {token}",
    })


# ---------------------------------------------------------------- descoberta

def test_mcp_401_points_to_resource_metadata(client):
    response = client.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401
    header = response.headers["www-authenticate"]
    assert header.startswith('Bearer error="invalid_token"')
    assert f'resource_metadata="{settings.API_PUBLIC_URL}/.well-known/oauth-protected-resource/mcp"' in header


@pytest.mark.parametrize("path", ["/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"])
def test_protected_resource_metadata(client, path):
    body = client.get(path).json()
    assert body["resource"] == f"{settings.API_PUBLIC_URL}{MCP_PATH}"
    assert body["authorization_servers"] == [settings.API_PUBLIC_URL]
    assert body["scopes_supported"] == ["gtin"]


def test_authorization_server_metadata(client):
    body = client.get("/.well-known/oauth-authorization-server").json()
    assert body["issuer"] == settings.API_PUBLIC_URL
    assert body["authorization_endpoint"] == f"{settings.API_PUBLIC_URL}/authorize"
    assert body["token_endpoint"] == f"{settings.API_PUBLIC_URL}/token"
    assert body["registration_endpoint"] == f"{settings.API_PUBLIC_URL}/register"
    assert body["code_challenge_methods_supported"] == ["S256"]


# ---------------------------------------------------------------- registro

@pytest.mark.parametrize("uri", [
    "javascript:alert(1)",
    "http://evil.example.com/callback",
    "data:text/html,oi",
])
def test_register_rejects_dangerous_redirect_uris(client, uri):
    response = register(client, redirect_uris=(uri,))
    assert response.status_code == 400
    assert response.json()["error"] in ("invalid_redirect_uri", "invalid_client_metadata")


@pytest.mark.parametrize("uri", ["http://localhost:33418/callback", "http://127.0.0.1:5000/cb", "cursor://anysphere.cursor/oauth"])
def test_register_accepts_loopback_and_app_schemes(client, uri):
    assert register(client, redirect_uris=(uri,)).status_code == 201


# ---------------------------------------------------------------- fluxo completo

def test_full_flow_tool_call_counts_usage_on_connector_key(client, engine, users):
    _registered, tokens = connect(client, users)
    assert tokens["access_token"].startswith("pgat_")
    assert tokens["refresh_token"].startswith("pgrt_")
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] == 3600

    response = call_tool(client, tokens["access_token"])
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["found"] is True

    with engine.connect() as conn:
        key = conn.execute(text(
            "SELECT id, name, source, is_active FROM api_keys WHERE source = 'oauth'"
        )).fetchone()
        usage = conn.execute(text("SELECT success_count FROM api_key_usage_daily WHERE api_key_id = :id"),
                             {"id": key.id}).scalar()
        org_usage = conn.execute(text("SELECT success_count FROM organization_usage_monthly WHERE organization_id = :id"),
                                 {"id": users["org"]}).scalar()
    assert key.name == "Conector: Claude"
    assert key.is_active
    assert usage == 1
    assert org_usage == 1


def test_consent_info_shows_client_and_account(client, users):
    registered = register(client).json()
    _verifier, challenge = pkce_pair()
    request_id = start_authorization(client, registered, challenge)

    assert client.get(f"/v1/oauth/requests/{request_id}").status_code == 401
    info = client.get(f"/v1/oauth/requests/{request_id}", headers=jwt_for(users["user"])).json()
    assert info["client_name"] == "Claude"
    assert info["redirect_host"] == "claude.ai"
    assert info["scopes"] == ["gtin"]
    assert info["user_email"] == "dono@teste.com"
    assert info["organization_name"] == "Mercado Teste"


def test_code_is_single_use_and_needs_pkce(client, users):
    registered = register(client).json()
    verifier, challenge = pkce_pair()
    request_id = start_authorization(client, registered, challenge)
    approved = client.post(f"/v1/oauth/requests/{request_id}/approve", headers=jwt_for(users["user"])).json()
    query = parse_qs(urlparse(approved["redirect_url"]).query)
    assert query["state"] == ["estado-123"]
    code = query["code"][0]

    wrong = exchange_code(client, registered, code, "verificador-errado-" + "x" * 30)
    assert wrong.status_code == 400
    assert exchange_code(client, registered, code, verifier).status_code == 200
    reused = exchange_code(client, registered, code, verifier)
    assert reused.status_code == 400
    assert reused.json()["error"] == "invalid_grant"

    # A aprovação também é de uso único.
    again = client.post(f"/v1/oauth/requests/{request_id}/approve", headers=jwt_for(users["user"]))
    assert again.status_code == 404


def test_refresh_rotates_tokens(client, users):
    registered, tokens = connect(client, users)
    refresh = lambda token: client.post("/token", data={  # noqa: E731
        "grant_type": "refresh_token",
        "refresh_token": token,
        "client_id": registered["client_id"],
        "client_secret": registered["client_secret"],
    })

    renewed = refresh(tokens["refresh_token"])
    assert renewed.status_code == 200, renewed.text
    new_tokens = renewed.json()
    assert new_tokens["access_token"] != tokens["access_token"]
    assert call_tool(client, new_tokens["access_token"]).status_code == 200

    reused = refresh(tokens["refresh_token"])
    assert reused.status_code == 400
    assert reused.json()["error"] == "invalid_grant"
    assert refresh(new_tokens["refresh_token"]).status_code == 200


def test_revoke_endpoint_disconnects_whole_grant(client, users):
    registered, tokens = connect(client, users)
    response = client.post("/revoke", data={
        "token": tokens["access_token"],
        "client_id": registered["client_id"],
        "client_secret": registered["client_secret"],
    })
    assert response.status_code == 200

    denied = call_tool(client, tokens["access_token"])
    assert denied.status_code == 401
    assert 'error_description="Invalid or expired credential"' in denied.headers["www-authenticate"]
    refreshed = client.post("/token", data={
        "grant_type": "refresh_token",
        "refresh_token": tokens["refresh_token"],
        "client_id": registered["client_id"],
        "client_secret": registered["client_secret"],
    })
    assert refreshed.status_code == 400


def test_revoking_connector_key_in_panel_disconnects(client, engine, users):
    registered, tokens = connect(client, users)
    listing = client.get("/v1/dashboard/api-keys", headers=jwt_for(users["user"])).json()
    connector = next(item for item in listing["items"] if item["source"] == "oauth")
    # A chave do conector não conta no limite de chaves do plano.
    assert listing["active_count"] == 1

    revoked = client.post(f"/v1/dashboard/api-keys/{connector['id']}/revoke", headers=jwt_for(users["user"]))
    assert revoked.status_code == 200
    assert call_tool(client, tokens["access_token"]).status_code == 401

    with engine.connect() as conn:
        pending = conn.execute(text("SELECT COUNT(*) FROM oauth_tokens WHERE revoked_at IS NULL")).scalar()
    assert pending == 0


def test_reconnecting_reuses_connector_key(client, engine, users):
    connect(client, users)
    connect(client, users)
    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM api_keys WHERE source = 'oauth'")).scalar()
    assert count == 1


def test_connector_key_is_not_a_rest_api_key(client, engine, users):
    connect(client, users)
    with engine.connect() as conn:
        internal_key = conn.execute(text("SELECT key FROM api_keys WHERE source = 'oauth'")).scalar()
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        assert resolve_api_key(db, internal_key) is None
        assert resolve_api_key(db, MANUAL_KEY) is not None
    finally:
        db.close()
    assert call_tool(client, internal_key).status_code == 401


def test_api_key_still_works_on_mcp(client):
    response = call_tool(client, MANUAL_KEY)
    assert response.status_code == 200
    assert response.json()["result"]["structuredContent"]["found"] is True


# ---------------------------------------------------------------- recusas

def test_deny_redirects_with_access_denied(client, users):
    registered = register(client).json()
    _verifier, challenge = pkce_pair()
    request_id = start_authorization(client, registered, challenge)
    denied = client.post(f"/v1/oauth/requests/{request_id}/deny", headers=jwt_for(users["user"]))
    assert denied.status_code == 200
    query = parse_qs(urlparse(denied.json()["redirect_url"]).query)
    assert query["error"] == ["access_denied"]
    assert query["state"] == ["estado-123"]
    assert "code" not in query


def test_impersonation_cannot_approve(client, users):
    registered = register(client).json()
    _verifier, challenge = pkce_pair()
    request_id = start_authorization(client, registered, challenge)
    response = client.post(
        f"/v1/oauth/requests/{request_id}/approve",
        headers=jwt_for(users["user"], impersonated=True, actor_sub="1"),
    )
    assert response.status_code == 403


def test_expired_request_is_not_found(client, engine, users):
    registered = register(client).json()
    _verifier, challenge = pkce_pair()
    request_id = start_authorization(client, registered, challenge)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.query(OAuthAuthorizationRequest).filter_by(id=request_id).update(
        {"expires_at": datetime.utcnow() - timedelta(seconds=1)}
    )
    db.commit()
    db.close()
    response = client.get(f"/v1/oauth/requests/{request_id}", headers=jwt_for(users["user"]))
    assert response.status_code == 404


def test_unknown_resource_is_rejected(client):
    registered = register(client).json()
    _verifier, challenge = pkce_pair()
    response = client.get("/authorize", params={
        "response_type": "code",
        "client_id": registered["client_id"],
        "redirect_uri": REDIRECT_URI,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "s",
        "resource": "https://outro-servidor.example.com/api",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "error=invalid_target" in response.headers["location"]
    assert response.headers["location"].startswith(REDIRECT_URI)


def _authorize(client, registered, redirect_uri, challenge):
    return client.get("/authorize", params={
        "response_type": "code",
        "client_id": registered["client_id"],
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "s",
        "scope": "gtin",
        "resource": f"{settings.API_PUBLIC_URL}{MCP_PATH}",
    }, follow_redirects=False)


@pytest.mark.parametrize("registered_uri,requested_uri", [
    ("http://localhost/callback", "http://localhost:54321/callback"),
    ("http://localhost:33418/callback", "http://localhost:40001/callback"),
    ("http://127.0.0.1/callback", "http://127.0.0.1:61000/callback"),
])
def test_loopback_redirect_accepts_any_port(client, users, registered_uri, requested_uri):
    """Claude Code e IDEs abrem uma porta nova a cada login (RFC 8252 §7.3)."""
    registered = register(client, redirect_uris=(registered_uri,), client_name="Claude Code").json()
    verifier, challenge = pkce_pair()
    response = _authorize(client, registered, requested_uri, challenge)
    assert response.status_code == 302, response.text
    request_id = parse_qs(urlparse(response.headers["location"]).query)["req"][0]

    approved = client.post(f"/v1/oauth/requests/{request_id}/approve", headers=jwt_for(users["user"]))
    redirect_url = approved.json()["redirect_url"]
    assert redirect_url.startswith(f"{requested_uri}?")
    code = parse_qs(urlparse(redirect_url).query)["code"][0]

    tokens = client.post("/token", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": requested_uri,
        "client_id": registered["client_id"],
        "client_secret": registered["client_secret"],
        "code_verifier": verifier,
    })
    assert tokens.status_code == 200, tokens.text


@pytest.mark.parametrize("registered_uri,requested_uri", [
    ("http://localhost/callback", "http://localhost:54321/outro"),
    ("http://localhost/callback", "http://127.0.0.1:54321/callback"),
    ("http://localhost/callback", "http://localhost.evil.com:54321/callback"),
    (REDIRECT_URI, "https://claude.ai:8443/api/mcp/auth_callback"),
])
def test_redirect_mismatch_still_rejected(client, registered_uri, requested_uri):
    registered = register(client, redirect_uris=(registered_uri,)).json()
    _verifier, challenge = pkce_pair()
    response = _authorize(client, registered, requested_uri, challenge)
    assert response.status_code == 400
    assert "invalid_request" in response.text


def test_ensure_oauth_schema_adds_source_column(engine):
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE legacy_check (id INTEGER)"))
    # api_keys já tem a coluna (criada pelo modelo): chamar de novo não quebra.
    ensure_oauth_schema(engine)
    ensure_oauth_schema(engine)

    legacy = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with legacy.begin() as conn:
        conn.execute(text("CREATE TABLE api_keys (id INTEGER PRIMARY KEY, key VARCHAR(64))"))
        conn.execute(text("INSERT INTO api_keys (id, key) VALUES (1, 'sk_live_antiga')"))
    Organization.__table__.create(bind=legacy)
    User.__table__.create(bind=legacy)
    ensure_oauth_schema(legacy)
    with legacy.connect() as conn:
        assert conn.execute(text("SELECT source FROM api_keys WHERE id = 1")).scalar() == "manual"
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'"))}
    assert {"oauth_clients", "oauth_authorization_requests", "oauth_authorization_codes", "oauth_tokens"} <= tables
    legacy.dispose()
