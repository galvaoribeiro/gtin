import type { Metadata } from "next";
import Link from "next/link";

import { CodeBlock } from "@/app/docs/_components/CodeBlock";
import { LandingNavbar } from "@/components/landing-page/LandingNavbar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";

const MCP_URL = "https://api.pesquisagtin.com.br/mcp";
const SUPPORT_EMAIL = "contato@pesquisagtin.com.br";

export const metadata: Metadata = {
  title: "Conector para Claude e assistentes de IA",
  description:
    "Conecte o PesquisaGTIN ao Claude e a outros assistentes de IA (MCP) para consultar NCM, CEST, marca e peso de produtos pelo código de barras, direto na conversa.",
  alternates: {
    canonical: "https://pesquisagtin.com.br/docs/conector-ia",
  },
};

const toc = [
  { id: "o-que-e", label: "O que é" },
  { id: "antes", label: "Antes de começar" },
  { id: "claude", label: "Conectar no Claude" },
  { id: "claude-code", label: "Claude Code" },
  { id: "outros", label: "Outros assistentes (MCP)" },
  { id: "ferramentas", label: "Ferramentas" },
  { id: "exemplos", label: "Exemplos de pedidos" },
  { id: "cota", label: "Cota e limites" },
  { id: "desconectar", label: "Desconectar" },
  { id: "privacidade", label: "Privacidade e segurança" },
  { id: "problemas", label: "Problemas comuns" },
  { id: "suporte", label: "Suporte" },
];

const tools = [
  {
    name: "consultar_gtin",
    title: "Consultar produto por GTIN",
    description:
      "Consulta um código de barras (GTIN-8, 12, 13 ou 14) e devolve descrição, marca, país de origem, NCM, CEST e peso bruto. Se o código não estiver na base, informa que não foi encontrado.",
  },
  {
    name: "consultar_lote",
    title: "Consultar vários GTINs",
    description:
      "Consulta uma lista de códigos de uma vez e devolve um resultado por código, na mesma ordem. O tamanho máximo do lote depende do plano (Starter 5, Pro 10, Advanced 20); nos planos Free e Basic o assistente consulta um código por vez.",
  },
  {
    name: "buscar_produtos",
    title: "Buscar produtos por nome ou marca",
    description:
      "Busca produtos quando o código de barras não é conhecido, por nome e/ou marca, com filtro opcional de NCM. Devolve até 10 itens por página (até 5 páginas).",
  },
];

const examples = [
  "Qual o NCM e o CEST do código de barras 7894900011517?",
  "Consulte esta lista de códigos de barras e monte uma tabela com descrição, NCM, CEST e peso: (cole os códigos).",
  "Busque produtos da marca Coca Cola e mostre o GTIN e o NCM de cada um.",
  "Encontre produtos de leite condensado e mostre marca, GTIN e NCM.",
  "O NCM 22021000 que está no meu cadastro confere com o GTIN 7894900011517?",
];

const problems = [
  {
    q: "O Claude diz que não conseguiu conectar ou que a autorização falhou.",
    a: "Remova o conector, adicione de novo e conclua o login no PesquisaGTIN até clicar em “Permitir”. A tela de autorização expira em 10 minutos.",
  },
  {
    q: "No plano Free do Claude não aparece a opção de adicionar outro conector.",
    a: "O plano Free do Claude permite um conector personalizado por vez. Remova o que estiver em uso ou instale o PesquisaGTIN pelo diretório de conectores.",
  },
  {
    q: "As consultas retornam “cota mensal excedida”.",
    a: "O conector usa a mesma cota de consultas da sua conta. Acompanhe o consumo em Uso, no painel, ou troque de plano em Cobrança.",
  },
  {
    q: "Desconectei pelo painel e o assistente parou de funcionar.",
    a: "É o comportamento esperado: a desconexão invalida o acesso na hora. Para voltar a usar, conecte de novo pelo assistente.",
  },
];

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-24 space-y-4">
      <h2 className="text-2xl font-semibold text-primary">{title}</h2>
      <div className="space-y-4 text-sm leading-7 text-muted-foreground md:text-base">{children}</div>
    </section>
  );
}

function Steps({ items }: { items: React.ReactNode[] }) {
  return (
    <ol className="list-decimal space-y-2 pl-6">
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </ol>
  );
}

function Code({ children }: { children: React.ReactNode }) {
  return <code className="rounded bg-muted px-1.5 py-0.5 text-xs text-foreground">{children}</code>;
}

export default function ConectorIaPage() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <LandingNavbar variant="simple" />

      <main className="pt-24 md:pt-28">
        <section className="border-b border-border/50 bg-primary/5 px-6 py-14 md:py-20">
          <div className="mx-auto flex max-w-6xl flex-col gap-8 lg:flex-row lg:items-start lg:justify-between">
            <div className="max-w-3xl space-y-5">
              <Badge variant="secondary" className="rounded-full px-4 py-1">
                Conector MCP
              </Badge>
              <h1 className="text-3xl font-semibold tracking-tight text-primary md:text-5xl">
                PesquisaGTIN no Claude e em outros assistentes de IA
              </h1>
              <p className="text-base leading-relaxed text-muted-foreground md:text-lg">
                Consulte NCM, CEST, marca, país de origem e peso de produtos pelo código de barras sem sair da
                conversa. O assistente usa a sua conta do PesquisaGTIN, com a mesma base e a mesma cota do painel e
                da API.
              </p>
              <div className="flex flex-wrap gap-3">
                <Button asChild className="rounded-full px-6">
                  <a href="#claude">Conectar no Claude</a>
                </Button>
                <Button asChild variant="outline" className="rounded-full px-6">
                  <Link href="/register">Criar conta grátis</Link>
                </Button>
              </div>
            </div>

            <Card className="w-full max-w-xl border-border/70 shadow-sm">
              <CardHeader>
                <CardTitle className="text-xl text-primary">Endereço do conector</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 text-sm leading-relaxed text-muted-foreground">
                <CodeBlock code={MCP_URL} />
                <p>
                  Servidor MCP remoto (Streamable HTTP) com login OAuth 2.1. Somente leitura: o conector consulta
                  dados de produtos e não altera nada na sua conta.
                </p>
              </CardContent>
            </Card>
          </div>
        </section>

        <section className="px-6 py-12 md:py-16">
          <div className="mx-auto grid max-w-6xl gap-10 lg:grid-cols-[280px_1fr]">
            <aside className="lg:sticky lg:top-24 lg:self-start">
              <Card className="border-border/60">
                <CardHeader>
                  <CardTitle className="text-base text-primary">Nesta página</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  {toc.map((item) => (
                    <a
                      key={item.id}
                      href={`#${item.id}`}
                      className="block text-muted-foreground transition-colors hover:text-primary"
                    >
                      {item.label}
                    </a>
                  ))}
                </CardContent>
              </Card>
            </aside>

            <div className="min-w-0 space-y-10">
              <Section id="o-que-e" title="O que é">
                <p>
                  O PesquisaGTIN é uma base curada de dados cadastrais e fiscais de produtos vendidos no Brasil. O
                  conector usa o Model Context Protocol (MCP) para que assistentes de IA como o Claude consultem essa
                  base quando você pede, por exemplo, o NCM de um código de barras ou a lista de CEST de um produto.
                </p>
                <p>
                  Os dados vêm da base do PesquisaGTIN e não são inferidos pelo assistente. Quando um código não está
                  na base, o conector informa que não encontrou o produto.
                </p>
              </Section>

              <Separator />

              <Section id="antes" title="Antes de começar">
                <ul className="list-disc space-y-2 pl-6">
                  <li>
                    Uma conta no PesquisaGTIN. O plano Free já funciona com o conector, com 100 consultas por mês.{" "}
                    <Link href="/register" className="text-primary underline underline-offset-4">
                      Criar conta
                    </Link>
                    .
                  </li>
                  <li>Um assistente compatível com conectores MCP remotos, como o Claude (web, desktop ou celular).</li>
                  <li>Não é preciso copiar chave de API: o login é feito na tela do PesquisaGTIN.</li>
                </ul>
              </Section>

              <Separator />

              <Section id="claude" title="Conectar no Claude">
                <p className="font-medium text-foreground">Pelo diretório de conectores</p>
                <Steps
                  items={[
                    <>No Claude, abra Customize &gt; Connectors e procure por “PesquisaGTIN”.</>,
                    <>Clique em Connect.</>,
                    <>Entre com seu e-mail e senha do PesquisaGTIN e clique em “Permitir”.</>,
                  ]}
                />
                <p className="font-medium text-foreground">Como conector personalizado</p>
                <Steps
                  items={[
                    <>No Claude, abra Customize &gt; Connectors, clique em “+” e escolha “Add custom connector”.</>,
                    <>
                      Dê o nome PesquisaGTIN e cole o endereço <Code>{MCP_URL}</Code>. Não preencha client ID nem
                      secret.
                    </>,
                    <>Clique em Connect, entre na sua conta do PesquisaGTIN e clique em “Permitir”.</>,
                  ]}
                />
                <p>
                  Nos planos Team e Enterprise do Claude, quem adiciona conectores é o administrador da organização,
                  em Organization settings &gt; Connectors. Depois disso, cada pessoa conecta a própria conta do
                  PesquisaGTIN.
                </p>
                <p>
                  Depois de conectado, peça normalmente na conversa. O Claude pode pedir sua confirmação antes da
                  primeira consulta.
                </p>
              </Section>

              <Separator />

              <Section id="claude-code" title="Claude Code">
                <p>No terminal, adicione o servidor e depois autentique pelo comando /mcp dentro do Claude Code:</p>
                <CodeBlock code={`claude mcp add --transport http pesquisagtin ${MCP_URL}`} />
                <p>
                  O Claude Code abre o navegador para você entrar no PesquisaGTIN e clicar em “Permitir”.
                </p>
              </Section>

              <Separator />

              <Section id="outros" title="Outros assistentes (MCP)">
                <p>
                  Qualquer cliente MCP com suporte a servidores remotos e OAuth (registro dinâmico de cliente e PKCE)
                  pode usar o endereço <Code>{MCP_URL}</Code>. O cliente descobre o login sozinho pela resposta 401 do
                  servidor.
                </p>
                <p>
                  Para integrações sem login interativo (scripts, automações), use uma chave de API gerada no painel,
                  em Chave de Acesso, enviada em um destes cabeçalhos:
                </p>
                <CodeBlock code={`X-API-Key: SUA_CHAVE_API\nAuthorization: Bearer SUA_CHAVE_API`} />
                <p>
                  Nunca coloque a chave na URL. Para usar a API REST diretamente, veja a{" "}
                  <Link href="/docs" className="text-primary underline underline-offset-4">
                    documentação da API
                  </Link>
                  .
                </p>
              </Section>

              <Separator />

              <Section id="ferramentas" title="Ferramentas">
                <p>As três ferramentas são somente leitura.</p>
                <div className="grid gap-4">
                  {tools.map((tool) => (
                    <Card key={tool.name} className="border-border/70">
                      <CardHeader className="pb-2">
                        <CardTitle className="text-base text-foreground">
                          {tool.title} <Code>{tool.name}</Code>
                        </CardTitle>
                      </CardHeader>
                      <CardContent className="text-sm leading-6 text-muted-foreground">{tool.description}</CardContent>
                    </Card>
                  ))}
                </div>
                <p>Cada produto pode trazer descrição, marca, país de origem, NCM (8 dígitos), até 3 CEST e peso bruto.</p>
              </Section>

              <Separator />

              <Section id="exemplos" title="Exemplos de pedidos">
                <ul className="list-disc space-y-2 pl-6">
                  {examples.map((example) => (
                    <li key={example}>“{example}”</li>
                  ))}
                </ul>
              </Section>

              <Separator />

              <Section id="cota" title="Cota e limites">
                <p>
                  Cada código de barras consultado pelo assistente conta uma consulta na cota mensal da sua conta,
                  como no painel e na API. Buscas por nome ou marca têm um intervalo mínimo de alguns segundos entre
                  uma e outra, conforme o plano. O consumo aparece em Uso, no painel.
                </p>
                <p>
                  Quando a cota acaba, o assistente recebe uma mensagem explicando o motivo e pode repassá-la a você.
                </p>
              </Section>

              <Separator />

              <Section id="desconectar" title="Desconectar">
                <ul className="list-disc space-y-2 pl-6">
                  <li>
                    No PesquisaGTIN: em Chave de Acesso, no painel, o assistente aparece como “Conector de IA”. Clique em
                    Desconectar para cortar o acesso na hora.
                  </li>
                  <li>No Claude: em Customize &gt; Connectors, desconecte ou remova o PesquisaGTIN.</li>
                </ul>
                <p>Para voltar a usar, basta conectar de novo pelo assistente.</p>
              </Section>

              <Separator />

              <Section id="privacidade" title="Privacidade e segurança">
                <ul className="list-disc space-y-2 pl-6">
                  <li>
                    O conector recebe apenas o que o assistente envia para cada ferramenta: códigos de barras, termos
                    de busca (nome, marca, NCM) e a paginação. Ele não tem acesso às suas conversas, arquivos ou
                    memória do assistente.
                  </li>
                  <li>
                    O acesso é autorizado por você na tela do PesquisaGTIN e fica limitado à consulta de produtos. O
                    assistente não vê sua senha, seus dados de cobrança nem suas chaves de API.
                  </li>
                  <li>
                    Os tokens de acesso expiram em 1 hora e são renovados automaticamente enquanto o conector estiver
                    ativo. Guardamos apenas o hash dos tokens.
                  </li>
                </ul>
                <p>
                  Detalhes sobre coleta, uso, compartilhamento e retenção de dados estão na{" "}
                  <Link
                    href="/politica-de-privacidade#conector-ia"
                    className="text-primary underline underline-offset-4"
                  >
                    Política de Privacidade
                  </Link>
                  .
                </p>
              </Section>

              <Separator />

              <Section id="problemas" title="Problemas comuns">
                <div className="space-y-4">
                  {problems.map((item) => (
                    <div key={item.q}>
                      <p className="font-medium text-foreground">{item.q}</p>
                      <p>{item.a}</p>
                    </div>
                  ))}
                </div>
              </Section>

              <Separator />

              <Section id="suporte" title="Suporte">
                <p>
                  Dúvidas, problemas ou sugestões sobre o conector: escreva para{" "}
                  <a href={`mailto:${SUPPORT_EMAIL}?subject=Conector%20de%20IA`} className="text-primary underline underline-offset-4">
                    {SUPPORT_EMAIL}
                  </a>
                  .
                </p>
              </Section>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
