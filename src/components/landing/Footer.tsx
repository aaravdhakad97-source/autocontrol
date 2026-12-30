import Link from "next/link";
import { BRAND, TAGLINE } from "@/lib/brand";
import { Logo } from "../brand/Logo";

const SUPPORT = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || "";

const COLUMNS = [
  {
    title: "Product",
    links: [
      { href: "/chat", label: "Open the app" },
      { href: "/pricing", label: "Pricing" },
      { href: "/status", label: "Status" },
      { href: "/docs", label: "Docs" },
    ],
  },
  {
    title: "Legal",
    links: [
      { href: "/legal/terms", label: "Terms of Service" },
      { href: "/legal/privacy", label: "Privacy Policy" },
      { href: "/legal/refunds", label: "Refund Policy" },
      { href: "/legal/acceptable-use", label: "Acceptable Use" },
      { href: "/legal/cookies", label: "Cookie Policy" },
    ],
  },
];

export function Footer() {
  return (
    <footer className="border-t border-white/[0.06] bg-ink-950">
      <div className="mx-auto grid max-w-6xl gap-10 px-5 py-14 sm:grid-cols-2 lg:grid-cols-4">
        <div className="lg:col-span-2">
          <Logo />
          <p className="mt-4 max-w-sm text-sm leading-relaxed text-white/50">{TAGLINE}</p>
          <p className="mt-4 text-sm text-white/50">
            Contact:{" "}
            {SUPPORT ? (
              <a href={`mailto:${SUPPORT}`} className="text-accent hover:underline">
                {SUPPORT}
              </a>
            ) : (
              <Link href="/docs#contact" className="text-accent hover:underline">
                support
              </Link>
            )}
          </p>
        </div>
        {COLUMNS.map((col) => (
          <div key={col.title}>
            <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-white/40">{col.title}</p>
            <ul className="mt-4 space-y-2.5">
              {col.links.map((l) => (
                <li key={l.href}>
                  <Link href={l.href} className="text-sm text-white/65 transition hover:text-white">
                    {l.label}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="border-t border-white/[0.06]">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-5 py-6 text-xs text-white/35 sm:flex-row sm:items-center sm:justify-between">
          <p>
            © {new Date().getFullYear()} {BRAND}. All rights reserved.
          </p>
          <p>Model and company names are trademarks of their respective owners and are used only to describe compatibility.</p>
        </div>
      </div>
    </footer>
  );
}
