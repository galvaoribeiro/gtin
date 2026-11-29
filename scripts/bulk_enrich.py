"""
Entrega do Bulk pelo terminal: CSV de GTINs do cliente -> CSV enriquecido + orçamento.
=====================================================================================

Uso (lê o banco apontado por DATABASE_URL, só em modo leitura):

    python scripts/bulk_enrich.py pedido.csv saida.csv

Mesma lógica da tela /admin/bulk (app/services/bulk_enrich.py).

Entrada: CSV com uma coluna "gtin" (ou, sem cabeçalho, os GTINs na primeira
coluna). Aceita vírgula, ponto e vírgula ou tabulação. GTINs repetidos ou
inválidos são contados e ignorados.

Saída: CSV separado por ponto e vírgula, UTF-8 com BOM (abre direto no Excel),
uma linha por GTIN único na ordem do arquivo. No terminal: resumo e orçamento
(só os encontrados são cobrados). O script não envia nada a ninguém.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.bulk_enrich import EnrichResult, enrich_content  # noqa: E402
from app.services.bulk_pricing import format_brl  # noqa: E402


def enrich(engine, input_path: Path, output_path: Path) -> EnrichResult:
    result = enrich_content(engine, input_path.read_text(encoding="utf-8-sig", errors="replace"))
    output_path.write_text("﻿" + result.csv_text, encoding="utf-8", newline="")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("entrada", type=Path, help="CSV do cliente")
    parser.add_argument("saida", type=Path, help="CSV enriquecido a gerar")
    args = parser.parse_args()

    from app.db.session import engine

    r = enrich(engine, args.entrada, args.saida)
    print(f"[BULK] Linhas no arquivo: {r.total_rows}")
    print(f"[BULK] GTINs únicos válidos: {r.unique_valid} (duplicados: {r.duplicates}, inválidos: {r.invalid})")
    if r.invalid_examples:
        print(f"[BULK] Exemplos inválidos: {', '.join(r.invalid_examples)}")
    print(f"[BULK] Encontrados: {r.found}. Não encontrados: {r.not_found}.")
    for qty, unit, subtotal in r.quote.lines:
        print(f"[BULK]   {qty:>7} x {format_brl(unit)} = {format_brl(subtotal)}")
    suffix = " (acima do limite: negociar sob consulta)" if r.quote.custom_quote else ""
    print(f"[BULK] Orçamento: {r.quote.total_brl}{suffix}")
    print(f"[BULK] Arquivo gerado: {args.saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
