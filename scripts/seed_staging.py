"""
Prepara o banco do ambiente de staging.
=======================================

Roda como pre-deploy command do serviço da API no ambiente staging do Railway:

    python scripts/seed_staging.py

O que faz (tudo idempotente):
1. Cria as tabelas dos modelos (organizations, users, api_keys, uso...).
2. Cria a tabela products e os índices de busca, se não existirem.
3. Carrega a amostra de produtos (amostra_GTIN.csv + staging_seed/products_extra.jsonl).
4. Promove a admin as contas em STAGING_ADMIN_EMAILS (e-mails separados por vírgula).

Não roda em produção: recusa se RAILWAY_ENVIRONMENT_NAME/ENVIRONMENT for
"production" ou se products já tiver mais de 50 mil linhas.
Para rodar localmente contra um Postgres de teste: --local.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import text  # noqa: E402

SAMPLE_CSV = PROJECT_ROOT / "amostra_GTIN.csv"
EXTRA_JSONL = PROJECT_ROOT / "scripts" / "staging_seed" / "products_extra.jsonl"
MAX_EXISTING_PRODUCTS = 50_000

PRODUCTS_DDL = """
CREATE TABLE IF NOT EXISTS products (
    gtin VARCHAR(14) PRIMARY KEY,
    gtin_type SMALLINT,
    brand TEXT,
    product_name TEXT,
    origin_country TEXT,
    ncm VARCHAR(8),
    cest TEXT[],
    gross_weight_value NUMERIC(14, 3),
    gross_weight_unit VARCHAR(10)
)
"""

INDEX_DDL = [
    "CREATE INDEX IF NOT EXISTS idx_products_brand_fts "
    "ON products USING GIN(to_tsvector('simple', coalesce(brand, '')))",
    "CREATE INDEX IF NOT EXISTS idx_products_name_fts "
    "ON products USING GIN(to_tsvector('simple', coalesce(product_name, '')))",
]

INSERT_SQL = text(
    """
    INSERT INTO products (
        gtin, gtin_type, brand, product_name, origin_country,
        ncm, cest, gross_weight_value, gross_weight_unit
    ) VALUES (
        :gtin, :gtin_type, :brand, :product_name, :origin_country,
        :ncm, :cest, :gross_weight_value, :gross_weight_unit
    )
    ON CONFLICT (gtin) DO NOTHING
    """
)


def _refuse_production(local: bool) -> None:
    railway_env = (os.getenv("RAILWAY_ENVIRONMENT_NAME") or "").lower()
    app_env = (os.getenv("ENVIRONMENT") or "").lower()
    if "production" in (railway_env, app_env):
        sys.exit("[SEED] Recusado: ambiente de produção.")
    if not local and railway_env != "staging":
        sys.exit(
            "[SEED] Recusado: RAILWAY_ENVIRONMENT_NAME não é 'staging'. "
            "Use --local para um Postgres de teste."
        )


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _to_float(value: str | None) -> float | None:
    value = (value or "").strip().replace(",", ".")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def read_sample_csv(path: Path = SAMPLE_CSV) -> list[dict]:
    rows: list[dict] = []
    with open(path, "r", encoding="latin-1") as f:
        for row in csv.DictReader(f, delimiter=";"):
            gtin = _digits(row.get("GTIN"))
            if not gtin:
                continue
            gtin_type = _digits(row.get("TPGTIN"))
            ncm = _digits(row.get("NCM"))
            cest = [c.strip() for c in (row.get("CEST_1"), row.get("CEST_2"), row.get("CEST_3")) if c and c.strip()]
            rows.append(
                {
                    "gtin": gtin,
                    "gtin_type": int(gtin_type) if gtin_type else None,
                    "brand": (row.get("MARCA") or "").strip() or None,
                    "product_name": (row.get("XPROD") or "").strip() or None,
                    "origin_country": (row.get("XORIGEM") or "").strip() or None,
                    "ncm": ncm.zfill(8)[:8] if ncm else None,
                    "cest": cest or None,
                    "gross_weight_value": _to_float(row.get("PESOB")),
                    "gross_weight_unit": (row.get("UNIDPESOB") or "").strip() or None,
                }
            )
    return rows


def read_extra_jsonl(path: Path = EXTRA_JSONL) -> list[dict]:
    rows: list[dict] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        rows.append(
            {
                "gtin": _digits(item.get("gtin")),
                "gtin_type": item.get("gtin_type"),
                "brand": item.get("brand"),
                "product_name": item.get("product_name"),
                "origin_country": item.get("origin_country"),
                "ncm": item.get("ncm"),
                "cest": item.get("cest") or None,
                "gross_weight_value": _to_float(str(item.get("gross_weight_value") or "")),
                "gross_weight_unit": item.get("gross_weight_unit"),
            }
        )
    return rows


def main() -> None:
    local = "--local" in sys.argv
    _refuse_production(local)

    from app.db.session import create_tables, engine

    print("[SEED] Criando tabelas dos modelos...")
    create_tables()

    with engine.begin() as conn:
        conn.execute(text(PRODUCTS_DDL))
        for ddl in INDEX_DDL:
            conn.execute(text(ddl))

        existing = conn.execute(text("SELECT count(*) FROM products")).scalar_one()
        if existing > MAX_EXISTING_PRODUCTS:
            sys.exit(f"[SEED] Recusado: products já tem {existing} linhas (não parece staging).")

        rows = read_extra_jsonl() + read_sample_csv()
        for row in rows:
            conn.execute(INSERT_SQL, row)

        total = conn.execute(text("SELECT count(*) FROM products")).scalar_one()

    print(f"[SEED] Produtos na amostra: {len(rows)}. Total em products: {total}.")

    # Contas que viram admin no staging (para testar as telas /admin).
    admin_emails = [e.strip().lower() for e in os.getenv("STAGING_ADMIN_EMAILS", "").split(",") if e.strip()]
    if admin_emails:
        from sqlalchemy import bindparam

        with engine.begin() as conn:
            result = conn.execute(
                text("UPDATE users SET role = 'admin' WHERE lower(email) IN :emails AND role <> 'admin'")
                .bindparams(bindparam("emails", expanding=True)),
                {"emails": admin_emails},
            )
        print(f"[SEED] Contas promovidas a admin no staging: {result.rowcount}.")


if __name__ == "__main__":
    main()
