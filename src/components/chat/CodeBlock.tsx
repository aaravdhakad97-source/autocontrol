"use client";
import { Check, Copy, Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import { SitePreview } from "./WebsiteArtifact";

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function CopyButton({ text, label = "Copy", className = "" }: { text: string; label?: string; className?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        if (await copyText(text)) {
          setDone(true);
          window.setTimeout(() => setDone(false), 1400);
        }
      }}
      className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-white/55 transition hover:bg-white/10 hover:text-white ${className}`}
      aria-label={done ? "Copied" : label}
    >
      {done ? <Check className="size-3.5 text-mint" /> : <Copy className="size-3.5" />}
      {done ? "Copied" : label}
    </button>
  );
}

export function CodeBlock({ language, code, children }: { language: string; code: string; children: React.ReactNode }) {
  const [preview, setPreview] = useState(false);
  const canPreview = language === "html" && /<(html|body|div|section|main)\b/i.test(code);
  return (
    <div className="theme-dark group/code my-3 overflow-hidden rounded-xl border border-white/[0.08] bg-[#1a1918]">
      <div className="flex items-center justify-between border-b border-white/[0.06] bg-white/[0.02] px-3 py-1.5">
        <span className="font-mono text-[11px] uppercase tracking-wider text-white/40">{language || "text"}</span>
        <div className="flex items-center gap-1">
          {canPreview && (
            <button
              type="button"
              onClick={() => setPreview((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-white/55 transition hover:bg-white/10 hover:text-white"
            >
              {preview ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
              {preview ? "Code" : "Preview"}
            </button>
          )}
          <CopyButton text={code} />
        </div>
      </div>
      {preview ? (
        <div className="h-[420px] bg-white">
          <SitePreview html={code} title="HTML preview" />
        </div>
      ) : (
        <pre className="scrollbar-thin overflow-x-auto p-4 font-mono text-[13px] leading-relaxed">{children}</pre>
      )}
    </div>
  );
}
