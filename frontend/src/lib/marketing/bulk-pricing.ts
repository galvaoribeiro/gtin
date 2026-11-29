/**
 * Preço do serviço Bulk: cobrança só pelos GTINs encontrados, em faixas
 * progressivas (como no imposto de renda). Cada preço vale só para os GTINs
 * dentro da sua faixa, então pedir mais nunca sai mais barato que pedir menos.
 *
 * Manter igual a app/services/bulk_pricing.py.
 */

export type BulkBand = { upTo: number; unitCents: number };

export const BULK_BANDS: BulkBand[] = [
  { upTo: 1_000, unitCents: 25 },
  { upTo: 10_000, unitCents: 15 },
  { upTo: 50_000, unitCents: 5 },
  { upTo: 100_000, unitCents: 2 },
];

/** Acima disso o orçamento é sob consulta. */
export const BULK_SELF_SERVICE_MAX = BULK_BANDS[BULK_BANDS.length - 1].upTo;

export function bulkQuoteCents(found: number): { totalCents: number; customQuote: boolean } {
  let remaining = Math.max(Math.floor(found), 0);
  let lower = 0;
  let total = 0;
  for (const band of BULK_BANDS) {
    if (remaining <= 0) break;
    const qty = Math.min(remaining, band.upTo - lower);
    total += qty * band.unitCents;
    remaining -= qty;
    lower = band.upTo;
  }
  return { totalCents: total, customQuote: remaining > 0 };
}

export function formatBrl(cents: number): string {
  return (cents / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

export function formatInt(n: number): string {
  return n.toLocaleString("pt-BR");
}

/** Rótulo da faixa: "Até 1.000", "1.001 a 10.000"... */
export function bandLabel(index: number): string {
  const band = BULK_BANDS[index];
  if (index === 0) return `Até ${formatInt(band.upTo)} GTINs`;
  const from = BULK_BANDS[index - 1].upTo + 1;
  return `${formatInt(from)} a ${formatInt(band.upTo)} GTINs`;
}
