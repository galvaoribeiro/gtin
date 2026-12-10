/**
 * Configuração de SEO compartilhada por sitemap, robots e next.config.
 */

export const SITE_URL = "https://pesquisagtin.com.br";

/**
 * Só o site de produção pode ser indexado. Staging e outros ambientes do
 * Railway (RAILWAY_ENVIRONMENT_NAME != "production") ficam com noindex, e
 * SITE_INDEXABLE=false desliga a indexação explicitamente.
 */
export function isIndexable(): boolean {
  if (process.env.SITE_INDEXABLE === "false") return false;
  const railwayEnv = process.env.RAILWAY_ENVIRONMENT_NAME;
  return !railwayEnv || railwayEnv === "production";
}

/** Páginas públicas que entram no sitemap. */
export const PUBLIC_PAGES: Array<{
  path: string;
  changeFrequency: "daily" | "weekly" | "monthly" | "yearly";
  priority: number;
}> = [
  { path: "/", changeFrequency: "weekly", priority: 1 },
  { path: "/api", changeFrequency: "monthly", priority: 0.9 },
  { path: "/solucao-para-erp", changeFrequency: "monthly", priority: 0.9 },
  { path: "/docs", changeFrequency: "monthly", priority: 0.8 },
  { path: "/docs/conector-ia", changeFrequency: "monthly", priority: 0.8 },
  { path: "/bulk", changeFrequency: "monthly", priority: 0.8 },
  { path: "/termos-de-uso", changeFrequency: "yearly", priority: 0.2 },
  { path: "/politica-de-privacidade", changeFrequency: "yearly", priority: 0.2 },
];

/** Rotas do painel e de autenticação, fora da busca. */
export const PRIVATE_PATHS = [
  "/dashboard",
  "/gtins",
  "/api-keys",
  "/usage",
  "/billing",
  "/settings",
  "/admin",
  "/login",
  "/forgot-password",
  "/reset-password",
];
