"use client";

import { Fragment, useEffect, useState } from "react";
import { parseSelfServePlan } from "@/lib/marketing/constants";
import { CancelExitBulkNotice } from "@/components/upsell/bulk-notices";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  getBillingData,
  createCheckoutSession,
  switchPlan,
  createBillingPortalSession,
  ApiError,
} from "@/lib/api";

// Planos negociados com o time comercial: não aparecem na grade de self-service.
const PRIVATE_PLANS = ["enterprise"];

const PAID_STATUSES = ["active", "trialing", "past_due"];

function hasPaidSubscriptionStatus(subscription: { status?: string | null } | null | undefined): boolean {
  const status = (subscription?.status || "").toLowerCase();
  return PAID_STATUSES.includes(status);
}

function isFreeLikePlan(subscription: { plan?: string | null; status?: string | null } | null | undefined): boolean {
  const plan = subscription?.plan;
  if (!plan || plan === "free") return true;
  // Slug legado: "basic" sem assinatura paga ainda é o plano gratuito.
  if (plan === "basic" && !hasPaidSubscriptionStatus(subscription)) return true;
  return false;
}

// Definição dos planos disponíveis para contratação direta
const PLANS = [
  {
    id: "free",
    name: "Free",
    price: 0,
    monthlyLimit: 100,
    batchSize: null,
    features: [
      "100 consultas/mês",
      "1 API Key",
      "10 req/min",
      "Sem batch",
      "Acesso ao dashboard",
    ],
  },
  {
    id: "basic",
    name: "Basic",
    price: 49.9,
    monthlyLimit: 1_000,
    batchSize: null,
    features: [
      "1.000 consultas/mês",
      "1 API Key",
      "10 req/min",
      "Sem batch",
      "Acesso ao dashboard",
    ],
  },
  {
    id: "starter",
    name: "Starter",
    price: 199.9,
    monthlyLimit: 5_000,
    batchSize: 5,
    features: [
      "5.000 consultas/mês",
      "Batch até 5 GTINs",
      "60 req/min",
      "Gestão de 1 API Key",
    ],
  },
  {
    id: "pro",
    name: "Pro",
    price: 399.9,
    monthlyLimit: 20_000,
    batchSize: 10,
    features: [
      "20.000 consultas/mês",
      "Batch até 10 GTINs",
      "90 req/min",
      "Gestão de até 10 API Keys",
    ],
  },
  {
    id: "advanced",
    name: "Advanced",
    price: 899.9,
    monthlyLimit: 100_000,
    batchSize: 20,
    features: [
      "100.000 consultas/mês",
      "Batch até 20 GTINs",
      "120 req/min",
      "Gestão de até 50 API Keys",
    ],
  },
];

export default function BillingPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [billingData, setBillingData] = useState<any>(null);
  const [processingPlan, setProcessingPlan] = useState<string | null>(null);
  // Plano escolhido na landing antes do cadastro (/billing?plan=starter).
  const [chosenPlan, setChosenPlan] = useState<string | null>(null);

  useEffect(() => {
    setChosenPlan(parseSelfServePlan(new URLSearchParams(window.location.search).get("plan")));
  }, []);

  // Carregar dados de billing
  useEffect(() => {
    loadBillingData();
  }, []);

  const loadBillingData = async () => {
    try {
      setLoading(true);
      setError(null);
      const data = await getBillingData();
      setBillingData(data);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Erro ao carregar dados de cobrança");
      }
    } finally {
      setLoading(false);
    }
  };

  const handleUpgradePlan = async (planId: string) => {
    // Plano free é grátis, não precisa checkout
    if (planId === "free") {
      alert("Para voltar ao plano Free, cancele sua assinatura no portal de cobrança.");
      return;
    }

    const subscription = billingData?.subscription;
    const hasActiveSubscription =
      hasPaidSubscriptionStatus(subscription) && !isFreeLikePlan(subscription);

    try {
      setProcessingPlan(planId);

      if (hasActiveSubscription) {
        const result = await switchPlan(planId);
        if (result.portal_url) {
          window.location.href = result.portal_url;
          return;
        }
        // Downgrade para free (sem portal_url): troca imediata
        alert(result.message);
        await loadBillingData();
        setProcessingPlan(null);
        return;
      }

      const session = await createCheckoutSession(planId);
      window.location.href = session.url;
    } catch (err) {
      if (err instanceof ApiError) {
        alert(err.message);
      } else {
        alert("Erro ao alterar plano");
      }
      setProcessingPlan(null);
    }
  };

  const handleManageBilling = async () => {
    try {
      const portal = await createBillingPortalSession();
      // Redirecionar para o portal de cobrança do Stripe
      window.location.href = portal.url;
    } catch (err) {
      if (err instanceof ApiError) {
        alert(err.message);
      } else {
        alert("Erro ao abrir portal de cobrança");
      }
    }
  };

  const formatCurrency = (value: number) => {
    return value.toLocaleString("pt-BR", {
      style: "currency",
      currency: "BRL",
    });
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-3xl font-bold text-zinc-900 dark:text-white">
            Cobrança
          </h1>
          <p className="mt-1 text-zinc-600 dark:text-zinc-400">
            Carregando dados...
          </p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-3xl font-bold text-zinc-900 dark:text-white">
            Cobrança
          </h1>
          <p className="mt-1 text-red-600 dark:text-red-400">{error}</p>
        </div>
      </div>
    );
  }

  const subscription = billingData?.subscription;
  const invoices = billingData?.invoices || [];
  const paymentMethods = billingData?.payment_methods || [];
  const hasPrivatePlan = PRIVATE_PLANS.includes(subscription?.plan);
  const chosenPlanInfo = PLANS.find((plan) => plan.id === chosenPlan);
  const showChosenPlan =
    !!chosenPlanInfo &&
    !hasPrivatePlan &&
    !(hasPaidSubscriptionStatus(subscription) && subscription?.plan === chosenPlanInfo.id);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-zinc-900 dark:text-white">
          Cobrança
        </h1>
        <p className="mt-1 text-zinc-600 dark:text-zinc-400">
          Gerencie sua assinatura e métodos de pagamento
        </p>
      </div>

      {/* Assinatura Atual */}
      <Card>
        <CardHeader>
          <div className="flex items-start justify-between">
            <div>
              <CardTitle>Assinatura Atual</CardTitle>
              <CardDescription>
                Detalhes do seu plano e próxima cobrança
              </CardDescription>
            </div>
            <div className="flex gap-2">
              {subscription?.status && (
                <Badge variant={subscription.status === "active" ? "default" : "outline"}>
                  {subscription.status === "active" ? "Ativo" : subscription.status}
                </Badge>
              )}
              {subscription?.cancel_at_period_end && (
                <Badge variant="destructive">Cancelamento agendado</Badge>
              )}
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <div className="grid gap-4 md:grid-cols-4">
            <div>
              <p className="text-sm font-medium text-zinc-500">Plano</p>
              <p className="text-2xl font-bold capitalize">
                {isFreeLikePlan(subscription) ? "Free" : subscription?.plan || "Free"}
              </p>
            </div>
            <div>
              <p className="text-sm font-medium text-zinc-500">Limite Mensal</p>
              <p className="text-2xl font-bold">
                {subscription?.monthly_limit != null
                  ? subscription.monthly_limit.toLocaleString("pt-BR")
                  : "—"}
              </p>
            </div>
            <div>
              <p className="text-sm font-medium text-zinc-500">Consulta em Lote</p>
              <p className="text-2xl font-bold">
                {subscription?.batch_limit
                  ? `${subscription.batch_limit.toLocaleString("pt-BR")} GTINs`
                  : "Não incluída"}
              </p>
            </div>
            <div>
              <p className="text-sm font-medium text-zinc-500">Próxima Cobrança</p>
              <p className="text-2xl font-bold">
                {subscription?.current_period_end
                  ? new Date(subscription.current_period_end).toLocaleDateString("pt-BR")
                  : "N/A"}
              </p>
            </div>
          </div>
          {hasPrivatePlan && (
            <p className="mt-4 rounded-md bg-zinc-100 p-3 text-sm text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
              Seu plano é negociado com nosso time comercial. Para alterá-lo, fale com seu contato
              comercial. Pagamentos e faturas continuam disponíveis no portal de cobrança.
            </p>
          )}
          {!isFreeLikePlan(subscription) && (
            <div className="mt-4">
              <Button onClick={handleManageBilling} variant="outline">
                Gerenciar Assinatura
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {subscription?.cancel_at_period_end && <CancelExitBulkNotice />}

      {showChosenPlan && chosenPlanInfo && (
        <Card className="border-emerald-300 bg-emerald-50 dark:border-emerald-800 dark:bg-emerald-950">
          <CardHeader>
            <CardTitle>Plano escolhido: {chosenPlanInfo.name}</CardTitle>
            <CardDescription>
              {formatCurrency(chosenPlanInfo.price)}/mês, {chosenPlanInfo.features[0]}. O pagamento é
              feito no Stripe; você pode cancelar quando quiser.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button
              onClick={() => handleUpgradePlan(chosenPlanInfo.id)}
              disabled={processingPlan === chosenPlanInfo.id}
            >
              {processingPlan === chosenPlanInfo.id ? "Abrindo pagamento..." : "Ir para o pagamento"}
            </Button>
            <Button variant="outline" onClick={() => setChosenPlan(null)}>
              Continuar no Free por enquanto
            </Button>
          </CardContent>
        </Card>
      )}

      {/* Planos Disponíveis */}
      <div>
        <h2 className="mb-4 text-xl font-semibold text-zinc-900 dark:text-white">
          Planos Disponíveis
        </h2>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
          {PLANS.map((plan) => {
            const isCurrent =
              plan.id === "free"
                ? isFreeLikePlan(subscription)
                : plan.id === "basic"
                  ? subscription?.plan === "basic" && hasPaidSubscriptionStatus(subscription)
                  : subscription?.plan === plan.id;
            return (
              <Card
                key={plan.id}
                className={isCurrent ? "border-zinc-900 dark:border-white" : ""}
              >
                <CardHeader>
                  <div className="flex items-center justify-between">
                    <CardTitle>{plan.name}</CardTitle>
                    {isCurrent && <Badge>Atual</Badge>}
                  </div>
                  <CardDescription>
                    {plan.price > 0 ? (
                      <span className="text-2xl font-bold text-zinc-900 dark:text-white">
                        {formatCurrency(plan.price)}
                        <span className="text-sm font-normal text-zinc-500">
                          /mês
                        </span>
                      </span>
                    ) : plan.id === "free" ? (
                      <span className="text-2xl font-bold text-zinc-900 dark:text-white">
                        Grátis
                      </span>
                    ) : (
                      <span className="text-2xl font-bold text-zinc-900 dark:text-white">
                        Sob consulta
                      </span>
                    )}
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <ul className="space-y-2">
                    {plan.features.map((feature, index) => {
                      const isHighlight = index === 0 && plan.id !== "free";
                      return (
                        <Fragment key={index}>
                          <li
                            className={
                              isHighlight
                                ? "flex items-center gap-2 text-base font-semibold text-zinc-900 dark:text-white"
                                : "flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400"
                            }
                          >
                            <span className="text-green-500">✓</span>
                            {feature}
                          </li>
                          {isHighlight && plan.batchSize != null && (
                            <li className="ml-6 text-xs text-zinc-500 dark:text-zinc-400">
                              {(plan.monthlyLimit * plan.batchSize).toLocaleString("pt-BR")}{" "}
                              GTINs com batch
                            </li>
                          )}
                          {isHighlight && (
                            <li className="ml-6 text-xs font-medium uppercase tracking-wide text-zinc-400 dark:text-zinc-500">
                              Limites de API
                            </li>
                          )}
                        </Fragment>
                      );
                    })}
                  </ul>
                  <Button
                    className="mt-4 w-full"
                    variant={isCurrent ? "outline" : "default"}
                    disabled={isCurrent || hasPrivatePlan || processingPlan === plan.id}
                    onClick={() => handleUpgradePlan(plan.id)}
                  >
                    {processingPlan === plan.id
                      ? "Processando..."
                      : isCurrent
                      ? "Plano Atual"
                      : hasPrivatePlan
                      ? "Falar com o comercial"
                      : "Alterar Plano"}
                  </Button>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </div>

      {/* Métodos de Pagamento */}
      {paymentMethods.length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex items-start justify-between">
              <div>
                <CardTitle>Métodos de Pagamento</CardTitle>
                <CardDescription>
                  Cartões cadastrados para cobrança
                </CardDescription>
              </div>
              <Button variant="outline" size="sm" onClick={handleManageBilling}>
                Gerenciar Cartões
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            <div className="space-y-3">
              {paymentMethods.map((method: any) => (
                <div
                  key={method.id}
                  className="flex items-center justify-between rounded-lg border p-4"
                >
                  <div className="flex items-center gap-3">
                    <div className="flex h-10 w-14 items-center justify-center rounded bg-zinc-100 text-xs font-medium uppercase dark:bg-zinc-800">
                      {method.brand}
                    </div>
                    <div>
                      <p className="font-medium">
                        •••• •••• •••• {method.last4}
                      </p>
                      <p className="text-sm text-zinc-500">
                        Validade: {method.exp_month}/{method.exp_year}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {method.is_default && (
                      <Badge variant="outline">Padrão</Badge>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Histórico de Faturas */}
      {invoices.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Histórico de Faturas</CardTitle>
            <CardDescription>
              Suas últimas faturas e pagamentos
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Data</TableHead>
                  <TableHead>Valor</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Ações</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {invoices.map((invoice: any) => (
                  <TableRow key={invoice.id}>
                    <TableCell>
                      {new Date(invoice.date).toLocaleDateString("pt-BR", {
                        day: "2-digit",
                        month: "short",
                        year: "numeric",
                      })}
                    </TableCell>
                    <TableCell>{formatCurrency(invoice.amount)}</TableCell>
                    <TableCell>
                      <Badge
                        variant={
                          invoice.status === "paid"
                            ? "default"
                            : invoice.status === "open"
                            ? "outline"
                            : "destructive"
                        }
                      >
                        {invoice.status === "paid"
                          ? "Pago"
                          : invoice.status === "open"
                          ? "Aberto"
                          : invoice.status === "draft"
                          ? "Rascunho"
                          : "Falhou"}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      {invoice.invoice_pdf && (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => window.open(invoice.invoice_pdf!, "_blank")}
                        >
                          Download PDF
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
