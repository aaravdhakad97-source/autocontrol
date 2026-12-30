#!/usr/bin/env node
// Starts the engine (FastAPI on 127.0.0.1:8000) and the web app (Next.js on :3000) together.
// Only this computer can open it; `npm run dev -- --network` lets others on the same network in.
// The engine restarts by itself when a .py file under engine/app changes.
import { spawn, spawnSync } from "node:child_process";
import { readdirSync, statSync, watch } from "node:fs";
import { join, relative } from "node:path";
import { color, engineDir, isWin, reach, requireVenv, root, venvPython, webHost } from "./lib.mjs";
import { keepStripeHelper } from "./stripe-helper.mjs";

requireVenv();
const onlyEngine = process.argv.includes("--engine-only");
const procs = { engine: null, web: null };
const label = { engine: color.violet("[engine]".padEnd(9)), web: color.cyan("[web]".padEnd(9)) };

function start(name, cmd, args, cwd, onExit) {
  const child = spawn(cmd, args, { cwd, env: { ...process.env, FORCE_COLOR: "1", PYTHONUNBUFFERED: "1", ...reach } });
  const pipe = (stream, out) => {
    let buffer = "";
    stream.on("data", (chunk) => {
      buffer += chunk.toString();
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? "";
      for (const line of lines) out.write(`${label[name]} ${line}\n`);
    });
  };
  pipe(child.stdout, process.stdout);
  pipe(child.stderr, process.stderr);
  child.on("exit", (code) => {
    if (child.restarting) return; // stopped on purpose to load new code
    console.log(`${label[name]} exited with code ${code}`);
    onExit(code ?? 0);
  });
  procs[name] = child;
  return child;
}

function stop(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  if (isWin) spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
  else child.kill("SIGTERM");
}

let stopping = false;
let stripe = null;
function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  stripe?.stop();
  for (const child of Object.values(procs)) stop(child);
  setTimeout(() => process.exit(code), 300);
}
process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

// ------------------------------------------------------------------ engine
// Not uvicorn's --reload: on Windows it restarts its worker with a console-wide Ctrl+C
// (os.kill(pid, CTRL_C_EVENT)), which also stops Next.js and this script on every save.
let reloads = 0;
function startEngine() {
  start("engine", venvPython, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"], engineDir, (code) => {
    // After a reload, a crash (a syntax error, say) waits for the next save instead of
    // taking the web app down with it.
    if (reloads > 0 && !stopping) console.log(`${label.engine} ${color.red("crashed")}: fix the error and save to restart it`);
    else shutdown(code);
  });
}

function restartEngine(file) {
  if (stopping) return;
  reloads += 1;
  console.log(`${label.engine} ${color.dim(`${file} changed, restarting`)}`);
  const old = procs.engine;
  if (!old || old.exitCode !== null || old.signalCode !== null) return startEngine();
  old.restarting = true;
  old.once("exit", startEngine); // wait until the port is free
  stop(old);
}

const appDir = join(engineDir, "app");
// OneDrive (and some antivirus tools) fire change events when they only read or download
// a file, so restart only when a file's size or modified time changed, or it came or went.
// Without this, opening files in a OneDrive folder restarts the engine and wipes its state.
function stamp(path) {
  try {
    const info = statSync(path);
    return `${info.size}:${info.mtimeMs}`;
  } catch {
    return "gone";
  }
}
const stamps = new Map();
for (const file of readdirSync(appDir, { recursive: true })) {
  if (String(file).endsWith(".py")) stamps.set(join(appDir, String(file)), stamp(join(appDir, String(file))));
}
let pending = null;
let timer;
watch(appDir, { recursive: true }, (_event, file) => {
  if (!file || !String(file).endsWith(".py")) return;
  const path = join(appDir, String(file));
  const now = stamp(path);
  if (stamps.get(path) === now || (now === "gone" && !stamps.has(path))) return;
  stamps.set(path, now);
  pending = relative(engineDir, path);
  clearTimeout(timer);
  timer = setTimeout(() => restartEngine(pending), 300); // one restart per burst of saves
});

startEngine();

// --------------------------------------------------------------------- web
if (!onlyEngine) {
  // Turbopack compiles pages several times faster than webpack in development.
  start("web", process.execPath, [join(root, "node_modules", "next", "dist", "bin", "next"), "dev", "--turbopack", "-p", "3000", ...webHost()], root, shutdown);
  stripe = keepStripeHelper((line) => console.log(`${color.dim("[stripe]".padEnd(9))} ${line}`));
  console.log(`\n  ${color.bold("Lumisk")} is starting  ->  ${color.cyan("http://localhost:3000")}\n`);
}
