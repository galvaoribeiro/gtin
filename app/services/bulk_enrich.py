"""
Entrega do Bulk: CSV de GTINs do cliente -> CSV enriquecido + orçamento.
=======================================================================

Usado pelo script scripts/bulk_enrich.py e pela tela /admin/bulk.
Lê o banco só em modo leitura (transação READ ONLY no Postgres).
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine

from app.services.bulk_pricing import BulkQuote, quote

VALID_LENGTHS = {8, 12, 13, 14}
CHUNK = 1000
OUTPUT_COLUMNS = [
    "gtin", "encontrado", "descricao", "marca", "ncm", "cest",
    "origem", "peso_bruto", "unidade_peso", "tipo_gtin",
]


@dataclass
class ParsedInput:
    gtins: list[str] = field(default_factory=list)  # únicos e válidos, na ordem do arquivo
    total_rows: int = 0
    duplicates: int = 0
    invalid: list[str] = field(default_factory=list)


@dataclass
class EnrichResult:
    total_rows: int
    unique_valid: int
    duplicates: int
    invalid: int
    invalid_examples: list[str]
    found: int
    not_found: int
    quote: BulkQuote
    csv_text: str  # sem BOM; quem grava em arquivo adiciona


def _digits(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def parse_input(content: str) -> ParsedInput:
    """Lê o CSV do cliente e devolve os GTINs únicos e válidos."""
    content = (content or "").lstrip("﻿")
    sample = content[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = ";" if ";" in sample else ","
    rows = list(csv.reader(io.StringIO(content), delimiter=delimiter))
    if not rows:
        return ParsedInput()

    header = [cell.strip().lower() for cell in rows[0]]
    column = 0
    if "gtin" in header:
        column = header.index("gtin")
        rows = rows[1:]
    elif not _digits(rows[0][0] if rows[0] else ""):
        rows = rows[1:]  # cabeçalho com outro nome: usa a primeira coluna

    parsed = ParsedInput()
    seen: set[str] = set()
    for row in rows:
        if not row or not any(cell.strip() for cell in row):
            continue
        parsed.total_rows += 1
        raw = row[column] if column < len(row) else ""
        gtin = _digits(raw)
        if len(gtin) not in VALID_LENGTHS:
            parsed.invalid.append(raw.strip() or "(vazio)")
            continue
        if gtin in seen:
            parsed.duplicates += 1
            continue
        seen.add(gtin)
        parsed.gtins.append(gtin)
    return parsed


def _format_cest(value) -> str:
    """Aceita lista (Postgres text[]), JSON ou '{a,b}' e devolve 'a, b'."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        items = value
    else:
        raw = str(value).strip()
        if raw.startswith("["):
            try:
                items = json.loads(raw)
            except ValueError:
                items = [raw]
        else:
            items = raw.strip("{}").split(",")
    return ", ".join(str(item).strip() for item in items if str(item).strip())


def _format_ncm(ncm: Optional[str]) -> str:
    digits = _digits(ncm or "")
    if len(digits) != 8:
        return ncm or ""
    return f"{digits[:4]}.{digits[4:6]}.{digits[6:]}"


def fetch_products(conn, gtins: list[str]) -> dict[str, dict]:
    query = text(
        """
        SELECT gtin, gtin_type, brand, product_name, origin_country,
               ncm, cest, gross_weight_value, gross_weight_unit
        FROM products
        WHERE gtin IN :gtins
        """
    ).bindparams(bindparam("gtins", expanding=True))
    found: dict[str, dict] = {}
    for start in range(0, len(gtins), CHUNK):
        for row in conn.execute(query, {"gtins": gtins[start:start + CHUNK]}):
            found[row.gtin] = dict(row._mapping)
    return found


def build_rows(gtins: Iterable[str], found: dict[str, dict]) -> list[dict]:
    rows = []
    for gtin in gtins:
        product = found.get(gtin)
        if product is None:
            rows.append({"gtin": gtin, "encontrado": "não"})
            continue
        weight = product.get("gross_weight_value")
        rows.append({
            "gtin": gtin,
            "encontrado": "sim",
            "descricao": product.get("product_name") or "",
            "marca": product.get("brand") or "",
            "ncm": _format_ncm(product.get("ncm")),
            "cest": _format_cest(product.get("cest")),
            "origem": product.get("origin_country") or "",
            "peso_bruto": str(weight).replace(".", ",") if weight is not None else "",
            "unidade_peso": product.get("gross_weight_unit") or "",
            "tipo_gtin": str(product.get("gtin_type") or ""),
        })
    return rows


def rows_to_csv(rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=OUTPUT_COLUMNS, delimiter=";", extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: row.get(col, "") for col in OUTPUT_COLUMNS})
    return buffer.getvalue()


def lookup_read_only(engine: Engine, gtins: list[str]) -> dict[str, dict]:
    """Consulta os GTINs numa conexão própria, só leitura."""
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET TRANSACTION READ ONLY"))
        found = fetch_products(conn, gtins)
        conn.rollback()
    return found


def enrich_content(engine: Engine, content: str) -> EnrichResult:
    parsed = parse_input(content)
    found = lookup_read_only(engine, parsed.gtins)
    rows = build_rows(parsed.gtins, found)
    found_count = sum(1 for row in rows if row["encontrado"] == "sim")
    return EnrichResult(
        total_rows=parsed.total_rows,
        unique_valid=len(parsed.gtins),
        duplicates=parsed.duplicates,
        invalid=len(parsed.invalid),
        invalid_examples=parsed.invalid[:5],
        found=found_count,
        not_found=len(parsed.gtins) - found_count,
        quote=quote(found_count),
        csv_text=rows_to_csv(rows),
    )
