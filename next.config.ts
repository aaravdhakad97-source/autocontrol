import type { NextConfig } from "next";

const production = process.env.NODE_ENV === "production";
const https = (process.env.PUBLIC_URL || "").startsWith("https://");

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self), payment=(), usb=(), serial=()" },
  // Keeps the page's window to itself (Stripe and other popups still work).
  { key: "Cross-Origin-Opener-Policy", value: "same-origin-allow-popups" },
  // Browsers remember to use HTTPS only (production over HTTPS; never on localhost).
  ...(production && https ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }] : []),
];

// For pages only: API responses (uploaded files, generated media) carry the engine's own, stricter policy.
const pagePolicy = [
  { key: "Content-Security-Policy", value: "frame-ancestors 'self'; base-uri 'self'; object-src 'none'" },
];

const nextConfig: NextConfig = {
  // `npm run fast` builds into its own folder, so it never mixes with the dev server's files in .next.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  reactStrictMode: true,
  poweredByHeader: false,
  // Compression buffers Server-Sent Events; streaming answers must flush token by token.
  compress: false,
  eslint: { ignoreDuringBuilds: true },
  // The image resizer only opens pictures that are part of the site, never uploaded or generated ones.
  images: { localPatterns: [{ pathname: "/_next/static/media/**" }] },
  async headers() {
    return [
      { source: "/(.*)", headers: securityHeaders },
      { source: "/:path((?!api/).*)", headers: pagePolicy },
    ];
  },
};

export default nextConfig;
