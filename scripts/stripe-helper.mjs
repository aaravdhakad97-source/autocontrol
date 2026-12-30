// Keeps Stripe's test message helper (scripts/stripe.mjs) running next to Lumisk, so test purchases always arrive.
// Only with a test key: real payments use a webhook on the website. If it fails (no internet yet, tool missing),
// Lumisk carries on without it and it is tried again, less and less often.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { isWin, root } from "./lib.mjs";

export function keepStripeHelper(say, { envFile = join(root, ".env"), script = join(root, "scripts", "stripe.mjs"), firstWait = 20_000, longestWait = 120_000 } = {}) {
  const text = existsSync(envFile) ? readFileSync(envFile, "utf8") : "";
  const read = (name) => text.match(new RegExp(`^${name}=[ \\t]*["']?([^\\s"']*)`, "m"))?.[1] ?? "";
  // The engine reads the signing secret when it starts, so without one the messages would be refused anyway.
  if (!/^(sk|rk)_test_/.test(read("STRIPE_SECRET_KEY")) || !read("STRIPE_WEBHOOK_SECRET")) return { on: false, stop() {} };

  let child = null, timer = null, stopped = false, wait = firstWait;
  const start = () => {
    const began = Date.now();
    child = spawn(process.execPath, [script], { cwd: root, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
    for (const stream of [child.stdout, child.stderr]) {
      stream.on("data", (chunk) => chunk.toString().split(/\r?\n/).filter((line) => line.trim()).forEach((line) => say(line)));
    }
    child.on("error", () => {});
    child.on("close", () => {
      child = null;
      if (stopped) return;
      if (Date.now() - began > longestWait) wait = firstWait; // it had been working
      say(`Stripe's helper stopped. Lumisk still works; trying again in ${Math.round(wait / 1000)} seconds.`);
      timer = setTimeout(start, wait);
      wait = Math.min(wait * 2, longestWait);
    });
  };
  start();
  return {
    on: true,
    stop() {
      stopped = true;
      clearTimeout(timer);
      if (!child) return;
      if (isWin) spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true });
      else child.kill("SIGTERM"); // stripe.mjs passes it on to the tool
    },
  };
}
