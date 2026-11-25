import type { NextConfig } from "next";

const dev = process.env.NODE_ENV !== "production";

// Baseline security headers. Next.js needs inline scripts/styles (no nonces here); dev adds eval.
const securityHeaders = [
  {
    key: "Content-Security-Policy",
    value: [
      "default-src 'self'",
      `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data: blob:",
      "font-src 'self' data:",
      "connect-src 'self'",
      "object-src 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "frame-ancestors 'none'",
    ].join("; "),
  },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  ...(dev ? [] : [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }]),
];

const nextConfig: NextConfig = {
  turbopack: {
    rules: { "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" } },
  },
  poweredByHeader: false,
  devIndicators: false,
  // The /api rewrite proxy drops requests after 30 s by default; chat turns can take up to the
  // backend's 90 s turn budget, so allow 120 s.
  experimental: { proxyTimeout: 120_000 },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  // Proxy /api/* to FastAPI so the browser only sees one origin.
  async rewrites() {
    const backend = process.env.BACKEND_URL ?? "http://localhost:8000";
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
