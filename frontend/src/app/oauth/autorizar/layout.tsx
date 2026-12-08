import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Autorizar assistente de IA",
  robots: { index: false, follow: false },
};

export default function OAuthConsentLayout({ children }: { children: React.ReactNode }) {
  return children;
}
