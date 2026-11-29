"""Ação 5: preço do Bulk e script de entrega."""

import csv
import importlib.util
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.services.bulk_enrich import parse_input
from app.services.bulk_pricing import BULK_BANDS, BULK_SELF_SERVICE_MAX, format_brl, quote

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "bulk_enrich.py"
spec = importlib.util.spec_from_file_location("bulk_enrich", SCRIPT)
bulk_enrich = importlib.util.module_from_spec(spec)
sys.modules["bulk_enrich"] = bulk_enrich
spec.loader.exec_module(bulk_enrich)


# ---------------------------------------------------------------- preço

@pytest.mark.parametrize(
    "gtins,total_cents",
    [
        (0, 0),
        (1, 15),
        (1_000, 15_000),
        (1_001, 15_010),
        (10_000, 105_000),
        (50_000, 305_000),
        (100_000, 405_000),
    ],
)
def test_quote_is_progressive(gtins, total_cents):
    assert quote(gtins).total_cents == total_cents


def test_more_gtins_never_cost_less():
    totals = [quote(n).total_cents for n in range(0, 12_000, 7)]
    assert totals == sorted(totals)


def test_above_self_service_limit_is_custom_quote():
    assert not quote(BULK_SELF_SERVICE_MAX).custom_quote
    assert quote(BULK_SELF_SERVICE_MAX + 1).custom_quote


def test_bands_match_frontend():
    ts = (Path(__file__).resolve().parents[1] / "frontend/src/lib/marketing/bulk-pricing.ts").read_text()
    for upper, cents in BULK_BANDS:
        assert f"upTo: {upper:_}, unitCents: {cents} }}" in ts


def test_format_brl():
    assert format_brl(460_000) == "R$ 4.600,00"
    assert format_brl(25) == "R$ 0,25"


# ---------------------------------------------------------------- leitura do CSV

def test_parse_input_with_header_semicolon_duplicates_and_invalid():
    content = "﻿id;gtin\n1;7894900011517\n2;7894900011517\n3;123\n4; 7891910000197 \n\n"
    parsed = parse_input(content)
    assert parsed.gtins == ["7894900011517", "7891910000197"]
    assert parsed.total_rows == 4
    assert parsed.duplicates == 1
    assert parsed.invalid == ["123"]


def test_parse_input_without_header():
    parsed = parse_input("7894900011517\n78949000\n")
    assert parsed.gtins == ["7894900011517", "78949000"]


# ---------------------------------------------------------------- entrega

@pytest.fixture
def products_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE products (gtin TEXT PRIMARY KEY, gtin_type INTEGER, brand TEXT, product_name TEXT,"
            " origin_country TEXT, ncm TEXT, cest TEXT, gross_weight_value NUMERIC, gross_weight_unit TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO products VALUES ('7894900011517', 13, 'Coca Cola', 'Refrigerante Coca Cola Garrafa 2l',"
            " 'Brasil', '22021000', '[\"0301001\"]', 2.05, 'KGM')"
        ))
    yield engine
    engine.dispose()


def test_enrich_writes_excel_friendly_csv_and_quote(products_engine, tmp_path):
    entrada = tmp_path / "pedido.csv"
    saida = tmp_path / "saida.csv"
    entrada.write_text("gtin\n7894900011517\n7891910000197\n7894900011517\n", encoding="utf-8")

    result = bulk_enrich.enrich(products_engine, entrada, saida)

    assert result.found == 1
    assert result.not_found == 1
    assert result.duplicates == 1
    assert result.quote.total_cents == 15

    raw = saida.read_bytes()
    assert raw.startswith("﻿".encode("utf-8"))
    rows = list(csv.DictReader(saida.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    assert [r["gtin"] for r in rows] == ["7894900011517", "7891910000197"]
    assert rows[0]["encontrado"] == "sim"
    assert rows[0]["ncm"] == "2202.10.00"
    assert rows[0]["cest"] == "0301001"
    assert rows[0]["peso_bruto"] == "2,05"
    assert rows[1]["encontrado"] == "não"
    assert rows[1]["descricao"] == ""


# ---------------------------------------------------------------- tela /admin/bulk

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.api.v1 import admin_bulk  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.db.models import AdminAuditLog, ApiKey, Organization, User  # noqa: E402
from app.db.session import get_db  # noqa: E402


@pytest.fixture
def admin_client(products_engine):
    with products_engine.begin() as conn:
        for table in (Organization.__table__, User.__table__, ApiKey.__table__):
            table.create(bind=conn)
        # payload é JSONB no Postgres; no SQLite basta texto.
        conn.execute(text(
            "CREATE TABLE admin_audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, actor_user_id INTEGER,"
            " action VARCHAR(100), target_user_id INTEGER, target_org_id INTEGER, payload JSON,"
            " ip VARCHAR(64), user_agent VARCHAR(512), created_at DATETIME)"
        ))
    Session = sessionmaker(bind=products_engine, autoflush=False)
    db = Session()
    org = Organization(name="Pesquisa GTIN", plan="enterprise")
    db.add(org)
    db.flush()
    admin = User(email="admin@example.com", hashed_password="x", organization_id=org.id, role="admin", is_active=True)
    comum = User(email="cliente@example.com", hashed_password="x", organization_id=org.id, role="user", is_active=True)
    db.add_all([admin, comum])
    db.commit()

    app = FastAPI()
    app.include_router(admin_bulk.router)

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    tokens = {
        "admin": create_access_token({"sub": str(admin.id), "email": admin.email}),
        "user": create_access_token({"sub": str(comum.id), "email": comum.email}),
    }
    with TestClient(app) as client:
        yield client, tokens, db
    db.close()


def test_admin_bulk_enrich_returns_summary_quote_and_csv(admin_client):
    client, tokens, db = admin_client
    response = client.post(
        "/v1/admin/bulk/enrich",
        json={"filename": "pedido.csv", "content": "gtin;nome\n7894900011517;x\n7891910000197;y\n123;z\n"},
        headers={"Authorization": f"Bearer {tokens['admin']}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["found"] == 1 and body["not_found"] == 1 and body["invalid"] == 1
    assert body["quote_total"] == "R$ 0,15"
    assert body["quote_lines"] == [{"quantity": 1, "unit_price": "R$ 0,15", "subtotal": "R$ 0,15"}]
    assert body["csv"].splitlines()[1].startswith("7894900011517;sim;Refrigerante Coca Cola")
    log = db.query(AdminAuditLog).filter(AdminAuditLog.action == "bulk_enrich").one()
    assert log.payload["found"] == 1


def test_admin_bulk_enrich_requires_admin(admin_client):
    client, tokens, _ = admin_client
    response = client.post(
        "/v1/admin/bulk/enrich",
        json={"content": "gtin\n7894900011517\n"},
        headers={"Authorization": f"Bearer {tokens['user']}"},
    )
    assert response.status_code == 403


def test_admin_bulk_enrich_rejects_huge_files(admin_client, monkeypatch):
    client, tokens, _ = admin_client
    monkeypatch.setattr(admin_bulk, "MAX_CONTENT_CHARS", 10)
    response = client.post(
        "/v1/admin/bulk/enrich",
        json={"content": "gtin\n7894900011517\n"},
        headers={"Authorization": f"Bearer {tokens['admin']}"},
    )
    assert response.status_code == 413
