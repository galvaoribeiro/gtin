"""Servidor MCP (/mcp): autenticação por API key, ferramentas e contagem de uso."""

from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.v1.gtins as gtins_module
import app.core.rate_limit as rate_limit
import app.db.session as db_session
from app.db.models import ApiKey, ApiKeyUsageDaily, Organization, OrganizationUsageMonthly
from app.mcp_server import MCP_PATH, build_mcp_endpoint
from app.schemas.product import ProductResponse

PROTOCOL_VERSION = "2025-06-18"
GOOD_KEY = "sk_live_mcp_starter"
FREE_KEY = "sk_live_mcp_free"
REVOKED_KEY = "sk_live_mcp_revoked"


@pytest.fixture
def engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for model in (Organization, ApiKey, ApiKeyUsageDaily, OrganizationUsageMonthly):
        model.__table__.create(bind=engine)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE products (gtin TEXT PRIMARY KEY, gtin_type INTEGER, brand TEXT, product_name TEXT,"
            " origin_country TEXT, ncm TEXT, cest TEXT, gross_weight_value NUMERIC, gross_weight_unit TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO products VALUES ('7894900011517', 13, 'COCA COLA', 'REFRIGERANTE COCA COLA 2L',"
            " 'BR', '22021000', NULL, 2.05, 'KGM')"
        ))
    yield engine
    engine.dispose()


@pytest.fixture
def orgs(engine):
    Session = sessionmaker(bind=engine)
    db = Session()
    starter = Organization(name="Starter", plan="starter", subscription_status="active")
    free = Organization(name="Free", plan="free")
    db.add_all([starter, free])
    db.flush()
    db.add_all([
        ApiKey(key=GOOD_KEY, organization_id=starter.id, is_active=True),
        ApiKey(key=FREE_KEY, organization_id=free.id, is_active=True),
        ApiKey(key=REVOKED_KEY, organization_id=starter.id, is_active=False),
    ])
    db.commit()
    ids = {"starter": starter.id, "free": free.id}
    db.close()
    return ids


@pytest.fixture
def client(engine, orgs, monkeypatch):
    monkeypatch.setattr(db_session, "SessionLocal", sessionmaker(autocommit=False, autoflush=False, bind=engine))
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: None)

    endpoint, manager = build_mcp_endpoint()

    @asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    app = FastAPI(lifespan=lifespan)
    app.add_route(MCP_PATH, endpoint, include_in_schema=False)
    with TestClient(app) as test_client:
        yield test_client


def rpc(client, method, params=None, *, key=GOOD_KEY, header="authorization"):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
    }
    if key is not None:
        headers.update({"Authorization": f"Bearer {key}"} if header == "authorization" else {"X-API-Key": key})
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    return client.post(MCP_PATH, json=body, headers=headers)


def call_tool(client, name, arguments, **kwargs):
    response = rpc(client, "tools/call", {"name": name, "arguments": arguments}, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()["result"]


def org_usage(engine, org_id):
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT success_count, error_count FROM organization_usage_monthly WHERE organization_id = :id"),
            {"id": org_id},
        ).fetchone()
    return tuple(row) if row else (0, 0)


# ---------------------------------------------------------------- autenticação

@pytest.mark.parametrize("key", [None, "sk_live_nao_existe", REVOKED_KEY])
def test_requests_without_valid_key_get_401(client, key):
    response = rpc(client, "tools/list", key=key)
    assert response.status_code == 401
    header = response.headers["www-authenticate"]
    assert header.startswith('Bearer error="invalid_token"')
    assert 'resource_metadata="' in header
    assert response.json()["error"] == "invalid_token"


def test_initialize_accepts_x_api_key_header(client):
    response = rpc(
        client,
        "initialize",
        {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "teste", "version": "1"}},
        header="x-api-key",
    )
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["serverInfo"]["name"] == "pesquisagtin"
    assert "consultar_gtin" in result["instructions"]


def test_lists_three_read_only_tools(client):
    response = rpc(client, "tools/list")
    tools = {tool["name"]: tool for tool in response.json()["result"]["tools"]}
    assert set(tools) == {"consultar_gtin", "consultar_lote", "buscar_produtos"}
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools.values())
    assert not tools["consultar_gtin"]["description"].startswith("\n")


# ---------------------------------------------------------------- consultar_gtin

def test_consultar_gtin_found_counts_usage(client, engine, orgs):
    result = call_tool(client, "consultar_gtin", {"gtin": "7894900011517"})
    assert result.get("isError") is not True
    data = result["structuredContent"]
    assert data["found"] is True
    assert data["product"]["ncm"] == "22021000"
    assert data["product"]["brand"] == "COCA COLA"
    assert org_usage(engine, orgs["starter"]) == (1, 0)


def test_consultar_gtin_not_found_is_a_normal_answer(client, engine, orgs):
    result = call_tool(client, "consultar_gtin", {"gtin": "7891910000197"})
    assert result.get("isError") is not True
    assert result["structuredContent"] == {"gtin": "7891910000197", "found": False, "product": None}
    # Mesmo registro da API REST: 404 conta como erro, não consome a cota.
    assert org_usage(engine, orgs["starter"]) == (0, 1)


def test_consultar_gtin_invalid_returns_tool_error(client):
    result = call_tool(client, "consultar_gtin", {"gtin": "abc"})
    assert result["isError"] is True
    assert "GTIN inválido" in result["content"][0]["text"]


def test_monthly_quota_exceeded_returns_tool_error(client, engine, orgs):
    with engine.begin() as conn:
        conn.execute(text("UPDATE organizations SET monthly_limit_override = 1 WHERE id = :id"), {"id": orgs["starter"]})
    assert call_tool(client, "consultar_gtin", {"gtin": "7894900011517"}).get("isError") is not True

    result = call_tool(client, "consultar_gtin", {"gtin": "7894900011517"})
    assert result["isError"] is True
    assert "Limite mensal excedido" in result["content"][0]["text"]


def test_rate_limit_per_minute_returns_tool_error(client, monkeypatch):
    monkeypatch.setattr(rate_limit.redis_rate_limiter, "check_sliding_window", lambda **kwargs: (False, 0, 42))
    result = call_tool(client, "consultar_gtin", {"gtin": "7894900011517"})
    assert result["isError"] is True
    assert "Aguarde 42s" in result["content"][0]["text"]


# ---------------------------------------------------------------- consultar_lote

def test_consultar_lote_keeps_order_and_counts_one_call(client, engine, orgs):
    result = call_tool(client, "consultar_lote", {"gtins": ["7891910000197", "7894900011517"]})
    data = result["structuredContent"]
    assert data["total_requested"] == 2
    assert data["total_found"] == 1
    assert [item["found"] for item in data["results"]] == [False, True]
    assert org_usage(engine, orgs["starter"]) == (1, 0)


def test_consultar_lote_over_plan_limit(client):
    result = call_tool(client, "consultar_lote", {"gtins": ["7894900011517"] * 6})
    assert result["isError"] is True
    assert "máximo de 5 GTINs por batch" in result["content"][0]["text"]


def test_consultar_lote_on_free_plan_points_to_single_lookup(client):
    result = call_tool(client, "consultar_lote", {"gtins": ["7894900011517"]}, key=FREE_KEY)
    assert result["isError"] is True
    assert "consultar_gtin" in result["content"][0]["text"]


# ---------------------------------------------------------------- buscar_produtos

def test_buscar_produtos_uses_shared_search(client, engine, orgs, monkeypatch):
    calls = []

    def fake_search(db, name=None, brand=None, ncm=None, offset=0):
        calls.append({"name": name, "brand": brand, "ncm": ncm, "offset": offset})
        return [ProductResponse(gtin="7894900011517", brand="COCA COLA", ncm="22021000")], True

    monkeypatch.setattr(gtins_module, "run_product_search", fake_search)
    result = call_tool(client, "buscar_produtos", {"brand": " coca cola ", "offset": 10})
    data = result["structuredContent"]
    assert calls == [{"name": None, "brand": "coca cola", "ncm": None, "offset": 10}]
    assert data["returned"] == 1
    assert data["has_more"] is True
    assert data["items"][0]["gtin"] == "7894900011517"
    assert org_usage(engine, orgs["starter"]) == (1, 0)


def test_buscar_produtos_ncm_alone_is_rejected(client):
    result = call_tool(client, "buscar_produtos", {"ncm": "22021000"})
    assert result["isError"] is True
    assert "deve ser combinado com brand ou product_name" in result["content"][0]["text"]


def test_buscar_produtos_respects_search_cooldown(client, monkeypatch):
    monkeypatch.setattr(rate_limit.redis_rate_limiter, "check_cooldown", lambda **kwargs: (False, 3))
    result = call_tool(client, "buscar_produtos", {"brand": "coca cola"})
    assert result["isError"] is True
    assert "Aguarde 3s entre pesquisas" in result["content"][0]["text"]


def test_api_serves_favicon():
    """O Claude mostra o favicon do domínio do servidor MCP."""
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/favicon.ico")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/x-icon"
    assert response.content[:4] == b"\x00\x00\x01\x00"
