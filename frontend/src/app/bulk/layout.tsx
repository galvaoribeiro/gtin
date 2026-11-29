import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Enriquecimento de catálogo em lote por GTIN (Bulk): NCM e CEST em CSV",
  description:
    "Envie sua lista de GTINs e receba um CSV com descrição, marca, NCM e CEST em 24 a 48 horas. Você paga só pelos GTINs encontrados.",
  alternates: {
    canonical: "https://pesquisagtin.com.br/bulk",
  },
  openGraph: {
    type: "website",
    locale: "pt_BR",
    url: "https://pesquisagtin.com.br/bulk",
    siteName: "Pesquisa GTIN",
    title: "Enriquecimento de catálogo em lote por GTIN (Bulk)",
    description:
      "Lista de GTINs para CSV enriquecido com descrição, marca, NCM e CEST em 24 a 48 horas. Cobrança só pelos GTINs encontrados.",
  },
};

export default function BulkLayout({ children }: { children: React.ReactNode }) {
  return children;
}
