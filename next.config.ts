import type { NextConfig } from "next";

const WORKER = process.env.OCR_WORKER_URL ?? "http://127.0.0.1:8100";

const nextConfig: NextConfig = {
  /* config options here */
  experimental: {
    agentFeedback: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // The Python worker (FastAPI) owns SQLite and the engines; the UI only talks to it.
  async rewrites() {
    return [{ source: "/api/w/:path*", destination: `${WORKER}/:path*` }];
  },
};

export default nextConfig;
