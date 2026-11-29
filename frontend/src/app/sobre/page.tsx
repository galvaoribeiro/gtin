import type { Metadata } from "next";

// Página ainda sem conteúdo: fica fora do sitemap e da indexação até ter texto.
export const metadata: Metadata = {
  title: "Sobre",
  robots: { index: false, follow: true },
};

export default function SobrePage() {
  return (
    <div className="flex min-h-screen items-center justify-center">
      <h1 className="text-4xl font-bold text-zinc-900 dark:text-white">
        Sobre
      </h1>
    </div>
  );
}
