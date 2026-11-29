"""Ação 5: preço do Bulk e script de entrega."""

import csv
import importlib.util
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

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
    parsed = bulk_enrich.parse_input(content)
    assert parsed.gtins == ["7894900011517", "7891910000197"]
    assert parsed.total_rows == 4
    assert parsed.duplicates == 1
    assert parsed.invalid == ["123"]


def test_parse_input_without_header():
    parsed = bulk_enrich.parse_input("7894900011517\n78949000\n")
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

    summary = bulk_enrich.enrich(products_engine, entrada, saida)

    assert summary["encontrados"] == 1
    assert summary["nao_encontrados"] == 1
    assert summary["duplicados"] == 1
    assert summary["orcamento"].total_cents == 15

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
