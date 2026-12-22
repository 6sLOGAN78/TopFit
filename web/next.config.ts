import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

// Dev-only proxy target. In production there are no rewrites: Caddy routes
// /api/* to FastAPI on the same origin (D-04/D-06).
const target = process.env.API_PROXY_TARGET;

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    if (!target) return [];
    return [{ source: "/api/:path*", destination: `${target}/api/:path*` }];
  },
};

// No source map upload, so the build needs no auth token. The /monitoring tunnel is
// app/monitoring/route.ts, not the SDK's `tunnelRoute` option.
export const sentryBuildOptions = {
  silent: true,
  sourcemaps: { disable: true },
  telemetry: false,
};

export default withSentryConfig(nextConfig, sentryBuildOptions);
