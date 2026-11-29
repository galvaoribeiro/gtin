import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Criar conta grátis",
  description:
    "Crie sua conta no Pesquisa GTIN e consulte NCM, CEST, marca e descrição de produtos pelo GTIN. 100 consultas por mês grátis, chave de API pronta no cadastro.",
  alternates: {
    canonical: "https://pesquisagtin.com.br/register",
  },
};

export default function RegisterLayout({ children }: { children: React.ReactNode }) {
  return children;
}
