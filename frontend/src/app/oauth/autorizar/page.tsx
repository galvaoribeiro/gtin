"use client";

/**
 * Autorização de assistente de IA (OAuth do conector MCP).
 *
 * O assistente (Claude, ChatGPT...) manda o navegador do usuário para cá com
 * ?req=<id>. Sem login, vamos para /login?next=... e voltamos. Com login,
 * mostramos quem está pedindo acesso; "Permitir" ou "Cancelar" devolvem a URL
 * do assistente, para onde o navegador segue.
 */

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth-context";
import { authPageHref } from "@/lib/auth-redirect";
import {
  ApiError,
  approveOAuthAuthorizationRequest,
  denyOAuthAuthorizationRequest,
  getOAuthAuthorizationRequest,
  logout as clearSession,
  type OAuthAuthorizationRequest,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

const BLOCKED_PROTOCOLS = new Set(["javascript:", "data:", "vbscript:", "file:", "blob:", "about:"]);

/** Segue para o assistente; nunca para um esquema que executaria código aqui. */
function goToAssistant(url: string) {
  try {
    const target = new URL(url);
    if (BLOCKED_PROTOCOLS.has(target.protocol)) throw new Error("protocolo bloqueado");
    window.location.assign(target.toString());
  } catch {
    throw new ApiError("Endereço de retorno inválido", 0);
  }
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) return err.detail || err.message;
  return fallback;
}

function CardShell({ title, description, children }: {
  title: string;
  description?: string;
  children?: React.ReactNode;
}) {
  return (
    <Card className="w-full max-w-md relative bg-zinc-900/90 border-zinc-700 backdrop-blur-sm shadow-2xl">
      <CardHeader className="space-y-1 text-center">
        <div className="flex justify-center mb-4">
          <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center shadow-lg shadow-emerald-500/20">
            <svg className="w-8 h-8 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1"
              />
            </svg>
          </div>
        </div>
        <CardTitle className="text-2xl font-bold text-white">{title}</CardTitle>
        {description && <CardDescription className="text-zinc-400">{description}</CardDescription>}
      </CardHeader>
      {children && <CardContent>{children}</CardContent>}
    </Card>
  );
}

function ConsentScreen() {
  const searchParams = useSearchParams();
  const requestId = searchParams.get("req") || "";
  const router = useRouter();
  const { user, isLoading: authLoading, isImpersonating } = useAuth();

  const [info, setInfo] = useState<OAuthAuthorizationRequest | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"approve" | "deny" | null>(null);

  const returnPath = `/oauth/autorizar?req=${encodeURIComponent(requestId)}`;

  useEffect(() => {
    if (authLoading || !requestId) return;
    if (!user) {
      router.replace(authPageHref("/login", { next: returnPath }));
      return;
    }
    let cancelled = false;
    getOAuthAuthorizationRequest(requestId)
      .then((data) => {
        if (!cancelled) setInfo(data);
      })
      .catch((err) => {
        if (!cancelled) {
          setLoadError(
            errorMessage(err, "Não foi possível carregar o pedido. Volte ao assistente e conecte de novo.")
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [authLoading, user, requestId, returnPath, router]);

  const decide = async (decision: "approve" | "deny") => {
    setBusy(decision);
    setActionError(null);
    try {
      const url =
        decision === "approve"
          ? await approveOAuthAuthorizationRequest(requestId)
          : await denyOAuthAuthorizationRequest(requestId);
      goToAssistant(url);
    } catch (err) {
      setActionError(errorMessage(err, "Não foi possível concluir. Tente de novo."));
      setBusy(null);
    }
  };

  const switchAccount = () => {
    clearSession();
    window.location.assign(authPageHref("/login", { next: returnPath }));
  };

  if (!requestId) {
    return (
      <CardShell
        title="Link incompleto"
        description="Este endereço não tem um pedido de autorização. Volte ao assistente de IA e clique em conectar de novo."
      />
    );
  }

  if (loadError) {
    return <CardShell title="Pedido indisponível" description={loadError} />;
  }

  if (authLoading || !user || !info) {
    return <CardShell title="Carregando..." />;
  }

  return (
    <CardShell
      title={`Conectar ${info.client_name}`}
      description={`${info.client_name} quer acessar sua conta do PesquisaGTIN`}
    >
      <div className="space-y-5">
        <div className="rounded-lg border border-zinc-700 bg-zinc-800/60 p-4 text-sm">
          <p className="text-zinc-400">Conta</p>
          <p className="font-medium text-white break-all">{info.user_email}</p>
          <p className="text-zinc-400">{info.organization_name}</p>
          <button
            type="button"
            onClick={switchAccount}
            className="mt-2 text-xs text-emerald-400 hover:text-emerald-300 underline"
          >
            Não é você? Entrar com outra conta
          </button>
        </div>

        <div className="space-y-2 text-sm text-zinc-300">
          <p className="font-medium text-white">O assistente poderá:</p>
          <ul className="list-disc space-y-1 pl-5">
            <li>Consultar produtos pelo código de barras (GTIN/EAN): NCM, CEST, marca e descrição.</li>
            <li>Buscar produtos por nome ou marca.</li>
          </ul>
          <p className="text-zinc-400">
            Cada consulta conta na cota mensal do seu plano. O assistente não vê suas chaves,
            sua cobrança nem altera nada na sua conta.
          </p>
          <p className="text-zinc-400">
            Para desconectar depois: <span className="text-zinc-300">Chaves de API</span> no painel,
            linha &quot;Conector: {info.client_name}&quot;.
          </p>
        </div>

        {isImpersonating && (
          <div className="rounded-lg border border-amber-500/20 bg-amber-500/10 p-3">
            <p className="text-sm text-amber-400">
              Você está em impersonação. Só o próprio cliente pode autorizar um assistente.
            </p>
          </div>
        )}

        {actionError && (
          <div className="rounded-lg border border-red-500/20 bg-red-500/10 p-3">
            <p className="text-sm text-red-400">{actionError}</p>
          </div>
        )}

        <div className="flex flex-col gap-2">
          <Button
            type="button"
            onClick={() => decide("approve")}
            disabled={busy !== null || isImpersonating}
            className="w-full bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-600 hover:to-cyan-600 text-white font-medium shadow-lg shadow-emerald-500/20 transition-all duration-200"
          >
            {busy === "approve" ? "Conectando..." : "Permitir acesso"}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => decide("deny")}
            disabled={busy !== null}
            className="w-full border-zinc-700 bg-transparent text-zinc-300 hover:bg-zinc-800 hover:text-white"
          >
            {busy === "deny" ? "Cancelando..." : "Cancelar"}
          </Button>
        </div>

        <p className="text-center text-xs text-zinc-500">
          Depois você volta para <span className="text-zinc-300">{info.redirect_host}</span>.
        </p>
      </div>
    </CardShell>
  );
}

export default function OAuthConsentPage() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-zinc-900 via-zinc-800 to-zinc-900 p-4">
      <Suspense fallback={<CardShell title="Carregando..." />}>
        <ConsentScreen />
      </Suspense>
    </div>
  );
}
