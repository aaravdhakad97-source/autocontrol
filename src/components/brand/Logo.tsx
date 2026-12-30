import Link from "next/link";
import { BRAND } from "@/lib/brand";
import { cn } from "@/lib/format";

/** The mark: a gold tile with an "L" and the point of light it turns toward (see DESIGN.md). */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-7", className)} aria-hidden>
      <rect width="32" height="32" rx="7" fill="#e9b44c" />
      <path d="M10.5 8.5v14h11" stroke="#111110" strokeWidth="3.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="21.5" cy="10.5" r="2.6" fill="#111110" />
    </svg>
  );
}

export function Logo({ href = "/", className }: { href?: string; className?: string }) {
  return (
    <Link href={href} className={cn("flex items-center gap-2.5", className)} aria-label={`${BRAND} home`}>
      <LogoMark />
      <span className="text-[1.05rem] font-semibold tracking-tight text-white">{BRAND}</span>
    </Link>
  );
}
