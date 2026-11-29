import Link from "next/link";
import { AlertCircle } from "lucide-react";

import { Card, CardContent } from "@/components/ui/card";

export default function NotFound() {
  return (
    <div className="min-h-screen w-full flex items-center justify-center bg-gray-50">
      <Card className="w-full max-w-md mx-4">
        <CardContent className="pt-6">
          <div className="flex mb-4 gap-2">
            <AlertCircle className="h-8 w-8 text-red-500" />
            <h1 className="text-2xl font-bold text-gray-900">Página não encontrada</h1>
          </div>

          <p className="mt-4 text-sm text-gray-600">
            O endereço que você abriu não existe ou mudou de lugar.
          </p>
          <p className="mt-4 text-sm">
            <Link href="/" className="underline">Voltar para a página inicial</Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
