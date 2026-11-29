"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Copy, Check } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { track } from "@/lib/analytics";
import {
  ApiError,
  fetchGtinDashboard,
  getOnboardingStatus,
  type OnboardingStatus,
  type Product,
} from "@/lib/api";

const PUBLIC_API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL || "https://api.pesquisagtin.com.br";

/** 0301001 -> 03.010.01 (formato do Convênio ICMS 142/18). */
function formatCest(cest: string): string {
  const digits = cest.replace(/\D/g, "");
  if (digits.length !== 7) return cest;
  return `${digits.slice(0, 2)}.${digits.slice(2, 5)}.${digits.slice(5)}`;
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard indisponível (ex.: http sem permissão); o texto continua visível.
    }
  };

  return (
    <Button type="button" variant="outline" size="sm" onClick={handleCopy} aria-label={label}>
      {copied ? <Check /> : <Copy />}
      {copied ? "Copiado" : "Copiar"}
    </Button>
  );
}

/**
 * Passo "consulte seu primeiro GTIN" para contas que ainda não fizeram
 * nenhuma consulta com sucesso. Some sozinho depois da primeira consulta.
 */
export function FirstQueryCard() {
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [gtin, setGtin] = useState("");
  const [product, setProduct] = useState<Product | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    let active = true;
    getOnboardingStatus()
      .then((data) => {
        if (!active) return;
        setStatus(data);
        setGtin(data.sample_gtin);
        if (!data.first_query_done) {
          track("onboarding_first_query_shown");
        }
      })
      .catch(() => {
        // Sem o estado, o cartão simplesmente não aparece.
      });
    return () => {
      active = false;
    };
  }, []);

  if (!status || (status.first_query_done && !product)) {
    return null;
  }

  const apiKeyForCurl = status.api_key || "SUA_CHAVE";
  const curl = `curl -H "X-API-Key: ${apiKeyForCurl}" \\\n  ${PUBLIC_API_BASE_URL}/v1/gtins/${gtin.trim() || status.sample_gtin}`;

  const handleQuery = async () => {
    if (!gtin.trim()) return;
    setIsLoading(true);
    setError(null);
    setProduct(null);
    try {
      const result = await fetchGtinDashboard(gtin.trim());
      setProduct(result);
      track("onboarding_first_query_success", { gtin: result.gtin });
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 404) {
          setError("Esse GTIN não está na base. Tente o exemplo 7894900011517.");
        } else {
          setError(err.detail || err.message);
        }
      } else {
        setError("Não foi possível consultar agora. Tente novamente.");
      }
      track("onboarding_first_query_error");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Card className="border-emerald-200 dark:border-emerald-900">
      <CardHeader>
        <CardTitle>Consulte seu primeiro GTIN</CardTitle>
        <CardDescription>
          Sua conta já tem uma chave de API ativa. Faça uma consulta agora para ver NCM e CEST
          do produto, sem configurar nada.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="space-y-2">
          <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
            1. Teste pelo painel
          </p>
          <div className="flex flex-col gap-3 sm:flex-row">
            <Input
              type="text"
              inputMode="numeric"
              value={gtin}
              onChange={(e) => setGtin(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleQuery();
              }}
              className="sm:max-w-xs font-mono"
              aria-label="GTIN para consultar"
            />
            <Button onClick={handleQuery} disabled={isLoading || !gtin.trim()}>
              {isLoading ? "Consultando..." : "Consultar agora"}
            </Button>
          </div>
          {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
          {product && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm dark:border-emerald-900 dark:bg-emerald-950">
              <p className="flex items-center gap-2 font-medium text-emerald-900 dark:text-emerald-100">
                <CheckCircle2 className="size-4" />
                Primeira consulta feita
              </p>
              <dl className="mt-3 grid gap-2 sm:grid-cols-3">
                <div className="sm:col-span-3">
                  <dt className="text-zinc-500">Produto</dt>
                  <dd className="break-words">{product.product_name || "—"}</dd>
                </div>
                <div>
                  <dt className="text-zinc-500">NCM</dt>
                  <dd className="font-mono">{product.ncm_formatted || product.ncm || "—"}</dd>
                </div>
                <div>
                  <dt className="text-zinc-500">CEST</dt>
                  <dd className="font-mono">
                    {product.cest.length > 0 ? product.cest.map(formatCest).join(", ") : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-500">Marca</dt>
                  <dd>{product.brand || "—"}</dd>
                </div>
              </dl>
            </div>
          )}
        </div>

        <div className="space-y-2">
          <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
            2. Chame pela API
          </p>
          {status.api_key ? (
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <code className="min-w-0 flex-1 truncate rounded-md bg-zinc-100 px-3 py-2 font-mono text-xs dark:bg-zinc-800">
                {status.api_key}
              </code>
              <CopyButton value={status.api_key} label="Copiar chave de API" />
            </div>
          ) : (
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              Use a chave {status.api_key_masked ? <code className="font-mono">{status.api_key_masked}</code> : null}{" "}
              ou crie outra em <Link href="/api-keys" className="underline">Chaves de API</Link>.
            </p>
          )}
          <div className="relative">
            <pre className="overflow-x-auto rounded-lg bg-zinc-900 p-4 pr-28 text-xs text-zinc-100">
              {curl}
            </pre>
            <div className="absolute right-2 top-2">
              <CopyButton value={curl.replace("\\\n  ", "")} label="Copiar comando curl" />
            </div>
          </div>
        </div>

        <div className="flex flex-wrap gap-3 text-sm">
          <Link href="/gtins" className="underline">
            Consultar vários GTINs de uma vez
          </Link>
          <Link href="/docs" className="underline">
            Ver a documentação da API
          </Link>
          <Link href="/bulk" className="underline">
            Enriquecer um catálogo inteiro (Bulk)
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}
