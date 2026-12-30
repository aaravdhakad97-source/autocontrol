"use client";
import { memo, useEffect, useMemo, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import type { PluggableList } from "unified";
import { hasMath, normalizeMath } from "@/lib/math";
import { CodeBlock } from "./CodeBlock";

interface HastNode {
  type?: string;
  value?: string;
  tagName?: string;
  properties?: { className?: string[] | string };
  children?: HastNode[];
}

function hastText(node?: HastNode): string {
  if (!node) return "";
  if (node.type === "text") return node.value ?? "";
  return (node.children ?? []).map(hastText).join("");
}

function languageOf(node?: HastNode): string {
  const code = node?.children?.find((child) => child.tagName === "code");
  const classes = code?.properties?.className;
  const list = Array.isArray(classes) ? classes : typeof classes === "string" ? classes.split(" ") : [];
  const lang = list.find((c) => String(c).startsWith("language-"));
  return lang ? String(lang).slice(9) : "";
}

/** Only images we generated (served by our own engine) are rendered inline. Any other image URL
 * from a model is shown as a link instead: a hidden image can leak data to a third party
 * (a common prompt-injection trick), so we never load it automatically. */
const SAFE_IMAGE = /^\/api\/engine\/media\/[a-f0-9]{32}\.(png|jpg|webp|svg|mp4)$/;

const components: Components = {
  pre({ node, children }) {
    const n = node as unknown as HastNode;
    return (
      <CodeBlock language={languageOf(n)} code={hastText(n)}>
        {children}
      </CodeBlock>
    );
  },
  a({ href, children }) {
    return (
      <a href={href} target="_blank" rel="noopener noreferrer nofollow">
        {children}
      </a>
    );
  },
  img({ src, alt }) {
    const url = typeof src === "string" ? src : "";
    if (!SAFE_IMAGE.test(url)) {
      return (
        <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="text-white/60">
          [image: {alt || "external"}]
        </a>
      );
    }
    if (url.endsWith(".mp4")) {
      return (
        <video src={url} controls playsInline preload="metadata" aria-label={alt ?? "Video"}
               className="my-2 max-h-[520px] w-auto rounded-xl border border-white/10 bg-black/30" />
      );
    }
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={url} alt={alt ?? ""} loading="lazy" className="my-2 max-h-[520px] w-auto rounded-xl border border-white/10 bg-black/30" />;
  },
  table({ children }) {
    return (
      <div className="md-table scrollbar-thin">
        <table>{children}</table>
      </div>
    );
  },
};

const plugins: PluggableList = [remarkGfm];
const highlight: PluggableList = [rehypeHighlight];
const none: PluggableList = [];

type MathPlugins = typeof import("./mathPlugins");
let mathLoaded: MathPlugins | null = null;

/** The formula renderer, fetched the first time an answer needs it. */
function useMathPlugins(needed: boolean): MathPlugins | null {
  const [math, setMath] = useState<MathPlugins | null>(mathLoaded);
  useEffect(() => {
    if (!needed || math) return;
    let live = true;
    import("./mathPlugins")
      .then((m) => {
        mathLoaded = m;
        if (live) setMath(m);
      })
      .catch(() => undefined); // offline: the formula stays readable as text
    return () => {
      live = false;
    };
  }, [needed, math]);
  return needed ? math : null;
}

/** Markdown answer. Syntax highlighting is applied once streaming has finished. */
export const Markdown = memo(function Markdown({ text, streaming = false }: { text: string; streaming?: boolean }) {
  const formulas = useMemo(() => hasMath(text), [text]);
  const math = useMathPlugins(formulas);
  const source = useMemo(() => (math ? normalizeMath(text) : text), [math, text]);
  const tail = streaming ? none : highlight;
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={math ? [...plugins, ...math.remarkMathPlugins] : plugins}
        rehypePlugins={math ? [...math.rehypeMathPlugins, ...tail] : tail}
        components={components}
      >
        {source}
      </ReactMarkdown>
    </div>
  );
});
