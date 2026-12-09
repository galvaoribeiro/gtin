/**
 * Retorno depois do login/cadastro (?next=).
 *
 * Usado pela tela de autorização de assistentes de IA (/oauth/autorizar): quem
 * chega sem login vai para /login?next=/oauth/autorizar?req=... e volta para lá.
 * Só aceita caminhos deste site, para o parâmetro não virar redirecionamento
 * aberto para outro domínio.
 */
export function safeNextPath(value: string | null | undefined): string | null {
  if (!value) return null;
  if (!value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return null;
  return value;
}

/** Monta /login ou /register mantendo o plano escolhido e o ?next=. */
export function authPageHref(
  page: "/login" | "/register",
  options: { plan?: string | null; next?: string | null }
): string {
  const params = new URLSearchParams();
  if (options.plan) params.set("plan", options.plan);
  const next = safeNextPath(options.next);
  if (next) params.set("next", next);
  const query = params.toString();
  return query ? `${page}?${query}` : page;
}
