"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, Copy, Download, Upload } from "lucide-react";

import { useAuth } from "@/lib/auth-context";
import { adminBulkEnrich, ApiError, type AdminBulkEnrichResponse } from "@/lib/api";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

const MAX_FILE_BYTES = 10_000_000;

function fmt(n: number): string {
  return n.toLocaleString("pt-BR");
}

function quoteMessage(result: AdminBulkEnrichResponse): string {
  const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
  const lines = [
    "Olá!",
    "",
    `Processamos a sua lista: dos ${fmt(result.unique_valid)} GTINs válidos, encontramos ${fmt(result.found)} ${plural(result.found, "produto", "produtos")} na nossa base.`,
    "",
    result.custom_quote
      ? `Como o volume passa de ${fmt(result.self_service_max)} GTINs, vamos combinar um valor sob consulta.`
      : `O valor é ${result.quote_total}, cobrando só os GTINs encontrados.`,
    "",
    "Assim que o pagamento for confirmado, enviamos o CSV com descrição, marca, NCM, CEST, origem e peso de cada produto.",
    "",
    "Equipe Pesquisa GTIN",
  ];
  return lines.join("\n");
}

function downloadName(original: string): string {
  const base = original.replace(/\.[^.]+$/, "") || "pedido";
  return `${base}-enriquecido.csv`;
}

export default function AdminBulkPage() {
  const { user } = useAuth();
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);

  const [fileName, setFileName] = useState<string | null>(null);
  const [result, setResult] = useState<AdminBulkEnrichResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  if (user?.role !== "admin") return null;

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setResult(null);
    setCopied(false);
    setFileName(file.name);
    if (file.size > MAX_FILE_BYTES) {
      setError("Arquivo grande demais para o painel (mais de 10 MB). Use o script scripts/bulk_enrich.py.");
      return;
    }
    setLoading(true);
    try {
      const content = await file.text();
      setResult(await adminBulkEnrich(file.name, content));
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 403) router.push("/dashboard");
        setError(err.detail || err.message);
      } else {
        setError("Não foi possível processar o arquivo.");
      }
    } finally {
      setLoading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const handleDownload = () => {
    if (!result) return;
    const blob = new Blob(["﻿" + result.csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = downloadName(fileName || "pedido.csv");
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopy = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(quoteMessage(result));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Sem permissão de área de transferência: o texto continua visível para copiar à mão.
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-zinc-900 dark:text-white">Entrega do Bulk</h1>
        <p className="mt-1 text-zinc-600 dark:text-zinc-400">
          Envie o CSV do cliente para ver o orçamento e baixar o arquivo enriquecido. Nada é enviado
          ao cliente por aqui: você confere e manda.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>1. Arquivo do cliente</CardTitle>
          <CardDescription>
            CSV com uma coluna <code>gtin</code> (ou os GTINs na primeira coluna). Vírgula, ponto e
            vírgula ou tabulação. GTINs repetidos e inválidos são ignorados e contados.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          <input
            ref={inputRef}
            type="file"
            accept=".csv,.txt,text/csv,text/plain"
            className="hidden"
            onChange={(e) => void handleFile(e.target.files?.[0])}
          />
          <Button onClick={() => inputRef.current?.click()} disabled={loading}>
            <Upload className="mr-2 size-4" />
            {loading ? "Processando..." : "Escolher arquivo"}
          </Button>
          {fileName && <span className="text-sm text-zinc-600 dark:text-zinc-400">{fileName}</span>}
        </CardContent>
      </Card>

      {error && (
        <Card className="border-red-200 bg-red-50 dark:border-red-800 dark:bg-red-950">
          <CardContent className="pt-6 text-sm text-red-700 dark:text-red-300">{error}</CardContent>
        </Card>
      )}

      {result && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>2. Resumo</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="grid gap-4 text-sm sm:grid-cols-3 lg:grid-cols-6">
                {[
                  ["Linhas no arquivo", result.total_rows],
                  ["GTINs únicos válidos", result.unique_valid],
                  ["Repetidos", result.duplicates],
                  ["Inválidos", result.invalid],
                  ["Encontrados", result.found],
                  ["Não encontrados", result.not_found],
                ].map(([label, value]) => (
                  <div key={label as string}>
                    <dt className="text-zinc-500">{label}</dt>
                    <dd className="text-2xl font-semibold text-zinc-900 dark:text-white">{fmt(value as number)}</dd>
                  </div>
                ))}
              </dl>
              {result.invalid_examples.length > 0 && (
                <p className="mt-4 text-sm text-zinc-600 dark:text-zinc-400">
                  Exemplos de inválidos: {result.invalid_examples.join(", ")}
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>3. Orçamento</CardTitle>
              <CardDescription>Só os GTINs encontrados são cobrados, em faixas progressivas.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {result.quote_lines.length > 0 ? (
                <table className="w-full max-w-md text-sm">
                  <tbody>
                    {result.quote_lines.map((line, i) => (
                      <tr key={i} className="border-b border-zinc-100 dark:border-zinc-800">
                        <td className="py-1.5">{fmt(line.quantity)} × {line.unit_price}</td>
                        <td className="py-1.5 text-right font-mono">{line.subtotal}</td>
                      </tr>
                    ))}
                    <tr>
                      <td className="pt-2 font-semibold">Total</td>
                      <td className="pt-2 text-right font-mono text-lg font-semibold">{result.quote_total}</td>
                    </tr>
                  </tbody>
                </table>
              ) : (
                <p className="text-sm text-zinc-600 dark:text-zinc-400">Nenhum GTIN encontrado: nada a cobrar.</p>
              )}
              {result.custom_quote && (
                <p className="rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
                  Passou de {fmt(result.self_service_max)} GTINs encontrados: pela tabela do site é sob
                  consulta. O total acima usa a última faixa só como referência para negociar.
                </p>
              )}
              <div>
                <p className="mb-2 text-sm font-medium text-zinc-700 dark:text-zinc-300">
                  Texto para mandar ao cliente
                </p>
                <pre className="whitespace-pre-wrap rounded-lg bg-zinc-100 p-4 text-sm dark:bg-zinc-800">
                  {quoteMessage(result)}
                </pre>
                <Button variant="outline" className="mt-2" onClick={handleCopy}>
                  {copied ? <Check className="mr-2 size-4" /> : <Copy className="mr-2 size-4" />}
                  {copied ? "Copiado" : "Copiar texto"}
                </Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>4. Arquivo para o cliente</CardTitle>
              <CardDescription>
                Mande depois que o pagamento for confirmado. Abre direto no Excel (ponto e vírgula, acentos corretos).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Button onClick={handleDownload}>
                <Download className="mr-2 size-4" />
                Baixar {downloadName(fileName || "pedido.csv")}
              </Button>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
