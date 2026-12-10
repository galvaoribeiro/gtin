import type React from "react"
import type { Metadata } from "next"
import { Geist, Geist_Mono } from "next/font/google"
//import { Analytics } from "@vercel/analytics/next"
import "./globals.css"
import { Providers } from "./providers"

const _geist = Geist({ subsets: ["latin"] })
const _geistMono = Geist_Mono({ subsets: ["latin"] })

export const metadata: Metadata = {
  title: {
    default: "Pesquisa GTIN",
    template: "%s | Pesquisa GTIN",
  },
  description: "Plataforma de consulta GTIN e dados fiscais de produtos",
  metadataBase: new URL("https://pesquisagtin.com.br"),
  // Ícones vêm das convenções de arquivo do Next em src/app:
  // favicon.ico, icon.png e apple-icon.png.
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="pt-BR">
      <body className={`font-sans antialiased`}>
        <Providers>{children}</Providers>
      {/*   <Analytics />  */}
      </body>
    </html>
  )
}
