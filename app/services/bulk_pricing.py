"""
Preço do serviço Bulk (enriquecimento de catálogo em lote).
===========================================================

Cobrança só pelos GTINs encontrados, em faixas progressivas (como no imposto
de renda): cada faixa de preço vale só para os GTINs dentro dela. Assim não há
"degrau" em que pedir mais GTINs sai mais barato.

Manter igual a frontend/src/lib/marketing/bulk-pricing.ts.
"""

from __future__ import annotations

from dataclasses import dataclass

# (até quantos GTINs, preço por GTIN em centavos)
BULK_BANDS: list[tuple[int, int]] = [
    (1_000, 15),
    (10_000, 10),
    (50_000, 5),
    (100_000, 2),
]
# Acima disso o orçamento é sob consulta (também limita cópia da base).
BULK_SELF_SERVICE_MAX = BULK_BANDS[-1][0]


@dataclass
class BulkQuote:
    gtins: int
    total_cents: int
    lines: list[tuple[int, int, int]]  # (quantidade, preço unitário em centavos, subtotal em centavos)
    custom_quote: bool  # True se passou do limite de autoatendimento

    @property
    def total_brl(self) -> str:
        return format_brl(self.total_cents)


def quote(found_gtins: int) -> BulkQuote:
    """Orçamento para uma quantidade de GTINs encontrados."""
    remaining = max(int(found_gtins), 0)
    lines: list[tuple[int, int, int]] = []
    lower = 0
    for upper, unit_cents in BULK_BANDS:
        if remaining <= 0:
            break
        qty = min(remaining, upper - lower)
        lines.append((qty, unit_cents, qty * unit_cents))
        remaining -= qty
        lower = upper
    custom = remaining > 0
    if custom:
        # Excedente no preço da última faixa só como referência; o valor final é negociado.
        unit_cents = BULK_BANDS[-1][1]
        lines.append((remaining, unit_cents, remaining * unit_cents))
    return BulkQuote(
        gtins=max(int(found_gtins), 0),
        total_cents=sum(line[2] for line in lines),
        lines=lines,
        custom_quote=custom,
    )


def format_brl(cents: int) -> str:
    reais, centavos = divmod(int(cents), 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"
