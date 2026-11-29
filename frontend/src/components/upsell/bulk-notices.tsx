"use client";

import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { track } from "@/lib/analytics";
import { useAuth } from "@/lib/auth-context";

/** Organizações na lista de exclusão (EMAIL_EXCLUDED_ORG_IDS) não veem ofertas. */
function useCanShowOffers(): boolean {
  const { user } = useAuth();
  return user?.show_upgrade_notices !== false;
}

/** True quando a API respondeu 429 por cota mensal (não por rate limit). */
export function isMonthlyQuotaError(status: number | undefined, detail: string | undefined): boolean {
  return status === 429 && (detail || "").startsWith("Limite mensal excedido");
}

/** Mostrado na consulta quando a cota do mês acabou. */
export function QuotaExhaustedNotice({ source }: { source: string }) {
  if (!useCanShowOffers()) return null;
  return (
    <Card className="border-emerald-200 bg-emerald-50 dark:border-emerald-900 dark:bg-emerald-950">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">As consultas do mês acabaram</CardTitle>
        <CardDescription>
          Mude de plano para continuar agora, ou, se precisa enriquecer um catálogo inteiro de uma
          vez, envie a lista para o Bulk e receba um CSV pronto, pagando só os GTINs encontrados.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap gap-3">
        <Button asChild onClick={() => track("quota_exhausted_click", { target: "billing", source })}>
          <Link href="/billing">Ver planos</Link>
        </Button>
        <Button asChild variant="outline" onClick={() => track("quota_exhausted_click", { target: "bulk", source })}>
          <Link href="/bulk">Conhecer o Bulk</Link>
        </Button>
      </CardContent>
    </Card>
  );
}

/** Mostrado na cobrança quando o cancelamento está agendado. */
export function CancelExitBulkNotice() {
  if (!useCanShowOffers()) return null;
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Precisava só carregar o catálogo?</CardTitle>
        <CardDescription>
          Para atualizar a base de tempos em tempos sem manter uma assinatura, o Bulk enriquece a
          sua lista de GTINs e devolve um CSV com descrição, marca, NCM e CEST em 24 a 48 horas.
          Você paga só pelos GTINs encontrados.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Button asChild variant="outline" onClick={() => track("cancel_exit_bulk_click")}>
          <Link href="/bulk">Ver preços do Bulk</Link>
        </Button>
      </CardContent>
    </Card>
  );
}
