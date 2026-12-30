/** KaTeX and its styles. Loaded only when an answer contains a formula (see Markdown.tsx). */
import "katex/dist/katex.min.css";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import type { PluggableList } from "unified";

// Prices like "$5 and $10" must stay text, so a single dollar sign never starts a formula.
export const remarkMathPlugins: PluggableList = [[remarkMath, { singleDollarTextMath: false }]];

// trust: false blocks links, images and raw HTML inside a formula; the limits stop a formula that expands forever.
export const rehypeMathPlugins: PluggableList = [
  [rehypeKatex, { trust: false, strict: "ignore", maxSize: 30, maxExpand: 500, errorColor: "currentColor" }],
];
