import type { NextConfig } from "next";

import { isIndexable } from "./src/lib/site";

const nextConfig: NextConfig = {
  async headers() {
    if (isIndexable()) return [];
    // Fora de produção (ex.: staging), nenhuma página deve ser indexada.
    return [
      {
        source: "/:path*",
        headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }],
      },
    ];
  },
};

export default nextConfig;
