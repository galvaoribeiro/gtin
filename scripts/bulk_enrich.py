"""
Entrega do Bulk: CSV de GTINs do cliente -> CSV enriquecido + orçamento.
=======================================================================

Uso (lê o banco apontado por DATABASE_URL, só em modo leitura):

    python scripts/bulk_enrich.py pedido.csv saida.csv

Entrada: CSV com uma coluna "gtin" (ou, sem cabeçalho, os GTINs na primeira
coluna). Aceita vírgula, ponto e vírgula ou tabulação. GTINs repetidos ou
inválidos são contados e ignorados.

Saída: CSV separado por ponto e vírgula, UTF-8 com BOM (abre direto no Excel),
uma linha por GTIN único na ordem do arquivo, com descrição, marca, NCM, CEST,
origem e peso. No terminal: resumo e orçamento (só os encontrados são cobrados).

O script não envia nada a ninguém: você confere o arquivo e manda ao cliente.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import bindparam, text  # noqa: E402

from app.services.bulk_pricing import format_brl, quote  # noqa: E402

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


def _digits(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def parse_input(content: str) -> ParsedInput:
    """Lê o CSV do cliente e devolve os GTINs únicos e válidos."""
    content = content.lstrip("﻿")
    sample = content[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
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
            parsed.invalid.append(raw.strip())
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
            items = [item for item in raw.strip("{}").split(",")]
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


def write_output(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS, delimiter=";", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in OUTPUT_COLUMNS})


def enrich(engine, input_path: Path, output_path: Path) -> dict:
    parsed = parse_input(input_path.read_text(encoding="utf-8-sig", errors="replace"))
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET TRANSACTION READ ONLY"))
        found = fetch_products(conn, parsed.gtins)
        conn.rollback()
    rows = build_rows(parsed.gtins, found)
    write_output(output_path, rows)
    found_count = sum(1 for row in rows if row["encontrado"] == "sim")
    return {
        "linhas": parsed.total_rows,
        "unicos_validos": len(parsed.gtins),
        "duplicados": parsed.duplicates,
        "invalidos": len(parsed.invalid),
        "exemplos_invalidos": parsed.invalid[:5],
        "encontrados": found_count,
        "nao_encontrados": len(parsed.gtins) - found_count,
        "orcamento": quote(found_count),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("entrada", type=Path, help="CSV do cliente")
    parser.add_argument("saida", type=Path, help="CSV enriquecido a gerar")
    args = parser.parse_args()

    from app.db.session import engine

    summary = enrich(engine, args.entrada, args.saida)
    q = summary["orcamento"]
    print(f"[BULK] Linhas no arquivo: {summary['linhas']}")
    print(f"[BULK] GTINs únicos válidos: {summary['unicos_validos']} "
          f"(duplicados: {summary['duplicados']}, inválidos: {summary['invalidos']})")
    if summary["exemplos_invalidos"]:
        print(f"[BULK] Exemplos inválidos: {', '.join(summary['exemplos_invalidos'])}")
    print(f"[BULK] Encontrados: {summary['encontrados']}. Não encontrados: {summary['nao_encontrados']}.")
    for qty, unit, subtotal in q.lines:
        print(f"[BULK]   {qty:>7} x {format_brl(unit)} = {format_brl(subtotal)}")
    print(f"[BULK] Orçamento: {q.total_brl}" + (" (acima do limite: negociar sob consulta)" if q.custom_quote else ""))
    print(f"[BULK] Arquivo gerado: {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
