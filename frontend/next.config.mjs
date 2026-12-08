import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  outputFileTracingRoot: __dirname,
  reactStrictMode: true,
  poweredByHeader: false,
  // Skip type checks during production builds
  typescript: {
    ignoreBuildErrors: true,
  },
  eslint: {
    ignoreDuringBuilds: true,
  },
  // Image optimization
  images: {
    formats: ["image/avif", "image/webp"],
    minimumCacheTTL: 60,
  },

  // ── API Proxy ──────────────────────────────────────────────────────────────
  // When NEXT_PUBLIC_API_URL is set (production), the frontend makes direct
  // cross-origin requests to the Render backend — rewrites are not used.
  // When NEXT_PUBLIC_API_URL is NOT set (local dev), /api/v1/* requests are
  // proxied to the local backend at http://localhost:8000 so there are no
  // CORS issues during development.
  async rewrites() {
    const backendUrl = process.env.NEXT_PUBLIC_API_URL
      ? null // direct cross-origin in prod — no rewrite needed
      : "http://localhost:8000";

    if (!backendUrl) return [];

    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendUrl}/api/v1/:path*`,
      },
    ];
  },

  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
          { key: "X-DNS-Prefetch-Control", value: "on" },
          { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
          { key: "Cross-Origin-Opener-Policy", value: "same-origin-allow-popups" },
          { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
          { key: "X-Permitted-Cross-Domain-Policies", value: "none" },
          {
            key: "Content-Security-Policy",
            value: [
              "default-src 'self' https:;",
              "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://unpkg.com https://*.clerk.accounts.dev https://clerk.mayankiitj.in https://*.clerk.mayankiitj.in https://*.clerk.com https://*.clerk.dev;",
              "style-src 'self' 'unsafe-inline' https://unpkg.com;",
              "img-src 'self' data: blob: https:;",
              "connect-src 'self' http://localhost:* ws://localhost:* https://*.clerk.accounts.dev https://sentinelnexus-backend.onrender.com https://final-sentinelnexus-clerkoauth.onrender.com https://clerk.mayankiitj.in https://*.clerk.mayankiitj.in https://*.clerk.com https://*.clerk.dev https://unpkg.com https://openrouter.ai https://clerk-telemetry.com;",
              "worker-src 'self' blob:;",
              "object-src 'none';",
              "base-uri 'self';",
              "frame-ancestors 'none';",
              "form-action 'self' https://test.payu.in https://secure.payu.in;",
            ].join(" "),
          },
        ],
      },
    ];
  },
};

export default nextConfig;
