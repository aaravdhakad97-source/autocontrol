#!/usr/bin/env node
// Pre-launch secret check:   npm run check:secrets
//
// 1. Scans the project files (not node_modules, .venv, build output or .env itself) for
//    strings shaped like API keys, tokens and private keys.
// 2. Makes sure .env is ignored by git and no NEXT_PUBLIC_ variable looks like a secret
//    (NEXT_PUBLIC_ values are copied into the browser bundle).
// 3. If a production build exists (.next), checks that no secret value from .env ended up in it.
//
// Findings show the file, line and kind of secret, never the secret itself. Exit code 1 when
// something is found. This does not read git history: before pushing anywhere, also run
// `gitleaks git .` (https://github.com/gitleaks/gitleaks) or turn on GitHub secret scanning.
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { extname, join, relative } from "node:path";
import { color, root } from "./lib.mjs";

const SKIP_DIRS = new Set(["node_modules", ".next", ".next-prod", ".git", ".venv", "venv", "__pycache__", ".pytest_cache", "data", "dist", "out", ".turbo"]);
const SKIP_FILES = new Set([".env", "package-lock.json"]);
const TEXT_EXT = new Set([".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".html", ".css", ".example", ".sh", ".ps1", ""]);
const PATTERNS = [
  ["Anthropic key", /sk-ant-[A-Za-z0-9_-]{20,}/],
  ["OpenAI-style key", /\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}/],
  ["Stripe live key", /\b(?:sk|rk)_live_[A-Za-z0-9]{16,}/],
  ["Stripe webhook secret", /\bwhsec_[A-Za-z0-9]{24,}/],
  ["Google API key", /\bAIza[0-9A-Za-z_-]{35}\b/],
  ["Groq key", /\bgsk_[A-Za-z0-9]{40,}/],
  ["xAI key", /\bxai-[A-Za-z0-9]{40,}/],
  ["GitHub token", /\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{36}\b|github_pat_[A-Za-z0-9_]{40,}/],
  ["AWS access key", /\bAKIA[0-9A-Z]{16}\b/],
  ["Slack token", /\bxox[abprs]-[A-Za-z0-9-]{20,}/],
  ["Resend key", /\bre_[A-Za-z0-9]{8,}_[A-Za-z0-9]{16,}/],
  ["Hugging Face token", /\bhf_[A-Za-z0-9]{30,}/],
  ["Perplexity key", /\bpplx-[A-Za-z0-9]{32,}/],
  ["NVIDIA key", /\bnvapi-[A-Za-z0-9_-]{40,}/],
  ["Chutes key", /\bcpk_[A-Za-z0-9._-]{32,}/],
  ["Telegram bot token", /\b\d{8,12}:[A-Za-z0-9_-]{35}\b/],
  ["E2B key", /\be2b_[a-f0-9]{32,}/],
  ["Private key", /-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----/],
];
const ALLOW_MARKER = "allowlist-secret";
const SECRET_NAME = /(KEY|SECRET|TOKEN|PASSWORD|DSN)S?$/;
const PUBLIC_BY_DESIGN = new Set(["NEXT_PUBLIC_TURNSTILE_SITE_KEY"]);

const findings = [];
const mask = (s) => `${s.slice(0, 4)}…(${s.length} chars)`;

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    let stat;
    try {
      stat = statSync(path);
    } catch {
      continue;
    }
    if (stat.isDirectory()) {
      if (!SKIP_DIRS.has(name)) walk(path);
    } else if (!SKIP_FILES.has(name) && TEXT_EXT.has(extname(name)) && stat.size < 2_000_000) {
      scanFile(path);
    }
  }
}

function scanFile(path) {
  const lines = readFileSync(path, "utf8").split(/\r?\n/);
  lines.forEach((line, index) => {
    if (line.includes(ALLOW_MARKER)) return;
    for (const [kind, pattern] of PATTERNS) {
      const match = line.match(pattern);
      if (match) findings.push(`${relative(root, path)}:${index + 1}  ${kind}  ${mask(match[0])}`);
    }
  });
}

function parseEnv(file) {
  const values = new Map();
  if (!existsSync(file)) return values;
  for (const line of readFileSync(file, "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/);
    if (m) values.set(m[1], m[2].replace(/^["']|["']$/g, ""));
  }
  return values;
}

function scanBundle(dir, secrets) {
  if (!existsSync(dir)) return 0;
  let files = 0;
  const visit = (d) => {
    for (const name of readdirSync(d)) {
      const path = join(d, name);
      const stat = statSync(path);
      if (stat.isDirectory()) visit(path);
      else if ([".js", ".html", ".json", ".css", ".map"].includes(extname(name))) {
        files += 1;
        const text = readFileSync(path, "utf8");
        for (const [envName, value] of secrets) {
          if (text.includes(value)) findings.push(`${relative(root, path)}  contains the value of ${envName} from .env (browser bundle!)`);
        }
      }
    }
  };
  visit(dir);
  return files;
}

walk(root);

// .env must never be committed.
const gitignore = existsSync(join(root, ".gitignore")) ? readFileSync(join(root, ".gitignore"), "utf8") : "";
if (!/^\.env$/m.test(gitignore) && !/^\.env\*?$/m.test(gitignore)) findings.push(".gitignore  doesn't list .env");

// NEXT_PUBLIC_ values ship to every visitor's browser.
const env = parseEnv(join(root, ".env"));
const example = parseEnv(join(root, ".env.example"));
for (const name of new Set([...env.keys(), ...example.keys()])) {
  if (name.startsWith("NEXT_PUBLIC_") && SECRET_NAME.test(name) && !PUBLIC_BY_DESIGN.has(name)) {
    findings.push(`.env  ${name} looks like a secret but NEXT_PUBLIC_ variables are sent to the browser`);
  }
}

// .env.example is shared with the project, so it only holds names and harmless defaults.
for (const [name, value] of example) {
  if (value && (SECRET_NAME.test(name) || name.endsWith("_CHAT_ID") || /\S@\S/.test(value))) {
    findings.push(`.env.example  ${name} has a value: real values belong in .env`);
  }
}

// A production build must not contain any server secret (`npm run build` writes .next, `npm run fast` .next-prod).
const secretValues = [...env.entries()].filter(([name, value]) => !name.startsWith("NEXT_PUBLIC_") && SECRET_NAME.test(name) && value.length >= 12);
const bundleFiles = [".next", ".next-prod"].reduce((sum, dir) => sum + scanBundle(join(root, dir, "static"), secretValues), 0);

console.log(`Scanned the project${bundleFiles ? ` and ${bundleFiles} browser bundle files` : " (no production build in .next/static or .next-prod/static to check)"}.`);
if (findings.length) {
  console.log(color.red(`\n${findings.length} possible secret(s) found:\n`));
  for (const f of findings) console.log(`  ${f}`);
  console.log(`\nMove real keys into .env (server only). For a deliberate test value, add the comment "${ALLOW_MARKER}" on that line.`);
  process.exit(1);
}
console.log(color.green("No secrets found in the code or the browser bundle."));
console.log("Before pushing to GitHub, also scan the history: gitleaks git .  (or enable GitHub secret scanning + push protection)");
