#!/usr/bin/env node
// Test payments on this computer:   npm run stripe
//
// Stripe can't reach localhost, so its own tool (the Stripe CLI) passes Stripe's messages on to Lumisk.
// This starts it with the test key from .env, so it always listens to the same sandbox as Lumisk, and saves the
// tool's signing secret as STRIPE_WEBHOOK_SECRET when that is still empty. Neither value is ever printed.
// Keep it running while you try purchases; Ctrl+C stops it.   `npm run stripe -- --setup` only saves the secret.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { color, root } from "./lib.mjs";

const EVENTS = [
  "checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid", "invoice.payment_failed",
  "customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted",
  "charge.refunded", "charge.dispute.created",
];
const TARGET = "http://localhost:3000/api/engine/billing/webhook";
const envFile = join(root, ".env");

function stop(message) {
  console.error(color.red(message));
  process.exit(1);
}

const read = (name) => readFileSync(envFile, "utf8").match(new RegExp(`^${name}=[ \\t]*([^\\r\\n]*?)[ \\t]*\\r?$`, "m"))?.[1] ?? "";
const hide = (text) => text.replace(/\b(whsec|sk_test|rk_test)_[A-Za-z0-9]+/g, "$1_[hidden]");

function findTool() {
  if (process.platform === "win32") { // winget's folder: a terminal opened before the install doesn't know the command yet
    const packages = join(process.env.LOCALAPPDATA ?? "", "Microsoft", "WinGet", "Packages");
    if (existsSync(packages)) {
      const folder = readdirSync(packages).find((name) => name.startsWith("Stripe.StripeCli_"));
      if (folder && existsSync(join(packages, folder, "stripe.exe"))) return join(packages, folder, "stripe.exe");
    }
  }
  return "stripe";
}

if (!existsSync(envFile)) stop("There is no .env file yet. Run: npm run setup");
const key = read("STRIPE_SECRET_KEY");
if (!key) stop("Add your Stripe test key to .env first: STRIPE_SECRET_KEY=sk_test_...");
if (!/^(sk|rk)_test_/.test(key)) stop("This only works with a test key (sk_test_...). Real payments use a webhook on your website: see LAUNCH.md.");

const tool = findTool();
const env = { ...process.env, STRIPE_API_KEY: key };
const asked = spawnSync(tool, ["listen", "--print-secret", "--skip-update"], { env, encoding: "utf8", timeout: 45_000 });
if (asked.error?.code === "ENOENT") stop("Stripe's tool isn't installed. Run: winget install Stripe.StripeCli");
const secret = asked.stdout?.match(/whsec_[A-Za-z0-9]+/)?.[0];
if (!secret) stop(`Stripe's tool didn't start: ${hide(asked.stderr || asked.error?.message || "no answer").trim().slice(0, 400)}`);

const saved = read("STRIPE_WEBHOOK_SECRET");
if (!saved) {
  const text = readFileSync(envFile, "utf8");
  const line = /^STRIPE_WEBHOOK_SECRET=[^\r\n]*/m;
  writeFileSync(envFile, line.test(text) ? text.replace(line, () => `STRIPE_WEBHOOK_SECRET=${secret}`) : `${text.trimEnd()}\nSTRIPE_WEBHOOK_SECRET=${secret}\n`);
  console.log(color.green("Saved STRIPE_WEBHOOK_SECRET in .env. Restart Lumisk so it uses it."));
} else if (saved === secret) {
  console.log("STRIPE_WEBHOOK_SECRET in .env is right.");
} else {
  stop("STRIPE_WEBHOOK_SECRET in .env belongs to something else. Empty it, then run this again.");
}
if (process.argv.includes("--setup")) process.exit(0);

console.log(`Passing Stripe's test messages to Lumisk. Keep this open while you try purchases.\n`);
const listener = spawn(tool, ["listen", "--skip-update", `--events=${EVENTS.join(",")}`, "--forward-to", TARGET], { env, stdio: ["ignore", "pipe", "pipe"] });
listener.stdout.on("data", (chunk) => process.stdout.write(hide(chunk.toString())));
listener.stderr.on("data", (chunk) => process.stderr.write(hide(chunk.toString())));
listener.on("exit", (code) => process.exit(code ?? 0));
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => listener.kill());
