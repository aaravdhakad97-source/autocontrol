/** Models write formulas as \( … \), \[ … \], $$ … $$ or $…$. This turns them all into the $$ form remark-math reads,
 * and leaves code and prices ("$5 to $10") alone. */

const CODE = /(```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|`[^`\n]*`)/;
const FORMULA = /\\\(|\\\[|\$\$|\$[^$\n]*[\\^_][^$\n]*\$/;

export function hasMath(text: string): boolean {
  return FORMULA.test(text) && text.split(CODE).some((part, i) => i % 2 === 0 && FORMULA.test(part));
}

function display(indent: string, body: string): string {
  const lines = body.split("\n").map((l) => l.trim()).filter(Boolean);
  return `${indent}$$\n${lines.map((l) => indent + l).join("\n")}\n${indent}$$`;
}

function convert(part: string): string {
  return part
    // $$ … $$ alone on one line is meant as a display formula too.
    .replace(/^([ \t]*)\$\$([^$\n]+)\$\$[ \t]*$/gm, (_, indent: string, body: string) => display(indent, body))
    // \[ … \] on its own line: a display formula, kept at the same indentation so it stays inside its list item.
    .replace(/^([ \t]*)\\\[([\s\S]+?)\\\][ \t]*$/gm, (_, indent: string, body: string) => display(indent, body))
    .replace(/\\\[([\s\S]+?)\\\]/g, (_, body: string) => `$$${body.replace(/\s*\n\s*/g, " ").trim()}$$`)
    .replace(/\\\(([\s\S]+?)\\\)/g, (_, body: string) => `$$${body.replace(/\s*\n\s*/g, " ").trim()}$$`)
    // $x^2$ only when it clearly is a formula.
    .replace(/(^|[^\\$\w])\$(?=\S)([^$\n]{0,200}?[\\^_][^$\n]{0,200}?)(?<=\S)\$(?![\w$])/g, (_, before: string, body: string) => `${before}$$${body}$$`);
}

export function normalizeMath(text: string): string {
  return text
    .split(CODE)
    .map((part, i) => (i % 2 ? part : convert(part)))
    .join("");
}
