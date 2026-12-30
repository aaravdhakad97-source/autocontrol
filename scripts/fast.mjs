#!/usr/bin/env node
// Fast mode:   npm run fast
//
// Runs Lumisk the way it runs for real users: the web app as an optimised production build
// (pages load instantly instead of compiling on first visit) and the engine without file
// watching. It builds first, and builds again only when the code changed since the last build.
// For editing code with instant reloads, use `npm run dev` instead.
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { color, engineDir, isWin, reach, requireVenv, root, venvPython, webHost } from "./lib.mjs";
import { keepStripeHelper } from "./stripe-helper.mjs";

requireVenv();
// The Lumisk app keeps it running in the background: two copies can't share the ports.
if (!process.argv.includes("--fingerprint") && await fetch("http://localhost:3000/api/engine/health", { signal: AbortSignal.timeout(4000) }).then((r) => r.ok, () => false)) {
  console.log(`\nLumisk is already running  ->  ${color.cyan("http://localhost:3000")}\n(To run it here instead, quit the Lumisk app first: right-click its icon by the clock, Quit.)\n`);
  process.exit(0);
}
const next = join(root, "node_modules", "next", "dist", "bin", "next");
const SOURCES = ["src", "public", "next.config.ts", "package.json", "postcss.config.mjs", "tsconfig.json"];
// Its own build folder: `npm run dev` writes development files into .next, which would break this build.
const DIST = ".next-prod";
const nextEnv = { ...process.env, NEXT_DIST_DIR: DIST, NODE_ENV: "production" };

// What the files say, not when they were touched: OneDrive changes folder dates by itself, and a needless
// build takes minutes on a small laptop.
function fingerprint() {
  const hash = createHash("sha256");
  const add = (path) => {
    if (!existsSync(join(root, path))) return;
    if (statSync(join(root, path)).isDirectory()) for (const name of readdirSync(join(root, path)).sort()) add(`${path}/${name}`);
    else hash.update(`${path}\0`).update(readFileSync(join(root, path))).update("\0");
  };
  SOURCES.forEach(add);
  return hash.digest("hex");
}

// OneDrive can turn old build files into online placeholders, and Next.js then fails while tidying them up
// ("EINVAL: readlink"). Everything in this folder is made by the build, so it's cleared here first.
function clearOldBuild(keep = []) {
  if (!existsSync(join(root, DIST))) return;
  for (const name of readdirSync(join(root, DIST))) {
    if (keep.includes(name)) continue;
    try {
      rmSync(join(root, DIST, name), { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
    } catch (err) {
      console.log(color.dim(`Couldn't clear ${DIST}/${name} (${err.code ?? err.message}).`));
    }
  }
}

const built = existsSync(join(root, DIST, "BUILD_ID"));
const stamp = join(root, DIST, "lumisk-sources.txt");
const now = fingerprint();
if (process.argv.includes("--fingerprint")) {
  console.log(now);
  process.exit(0);
}
if (process.argv.includes("--rebuild") || !built || !existsSync(stamp) || readFileSync(stamp, "utf8").trim() !== now) {
  console.log(color.bold(built ? "\nThe code changed since the last build: building again…" : "\nBuilding the web app (once)…"));
  const run = () => spawnSync(process.execPath, [next, "build"], { cwd: root, stdio: "inherit", env: nextEnv });
  clearOldBuild(["cache"]); // the cache makes the next build faster
  let build = run();
  if (build.status !== 0 && existsSync(join(root, DIST, "cache"))) {
    console.log(color.dim("\nTrying once more from a clean start…"));
    clearOldBuild();
    build = run();
  }
  if (build.status !== 0) {
    console.error(color.red("\nThe build failed (see above). `npm run dev` still works while you fix it."));
    process.exit(build.status ?? 1);
  }
  writeFileSync(stamp, now);
} else {
  console.log(color.dim("\nNo code changes since the last build: starting right away."));
}

const procs = [];
const label = { engine: color.violet("[engine]".padEnd(9)), web: color.cyan("[web]".padEnd(9)) };
let stopping = false;
let stripe = null;

function start(name, cmd, args, cwd, env = {}) {
  const child = spawn(cmd, args, { cwd, env: { ...process.env, FORCE_COLOR: "1", PYTHONUNBUFFERED: "1", ...reach, ...env } });
  for (const [stream, out] of [[child.stdout, process.stdout], [child.stderr, process.stderr]]) {
    let buffer = "";
    stream.on("data", (chunk) => {
      buffer += chunk.toString();
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? "";
      for (const line of lines) out.write(`${label[name]} ${line}\n`);
    });
  }
  child.on("exit", (code) => {
    if (stopping) return;
    console.log(`${label[name]} exited with code ${code}`);
    shutdown(code ?? 0);
  });
  procs.push(child);
}

function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  stripe?.stop();
  for (const child of procs) {
    if (child.exitCode !== null || child.signalCode !== null) continue;
    if (isWin) spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    else child.kill("SIGTERM");
  }
  setTimeout(() => process.exit(code), 300);
}
process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

start("engine", venvPython, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--no-access-log"], engineDir);
// Only this computer may open it, not everyone on the same Wi-Fi. `npm run fast -- --network` opens it to them.
start("web", process.execPath, [next, "start", "-p", "3000", ...webHost()], root, { NEXT_DIST_DIR: DIST, NODE_ENV: "production" });
stripe = keepStripeHelper((line) => console.log(`${color.dim("[stripe]".padEnd(9))} ${line}`));
console.log(`\n  ${color.bold("Lumisk")} (fast mode) is starting  ->  ${color.cyan("http://localhost:3000")}\n`);
