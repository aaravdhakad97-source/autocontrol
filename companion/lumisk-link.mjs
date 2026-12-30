#!/usr/bin/env node
/**
 * Lumisk Link: lets Lumisk's agent work on THIS computer, with your permission.
 *
 *   node companion/lumisk-link.mjs pair ABCD-EFGH [--server http://localhost:3000] [--name "My laptop"]
 *   node companion/lumisk-link.mjs                 run (keep this open, or use autostart)
 *   node companion/lumisk-link.mjs status          what this computer allows
 *   node companion/lumisk-link.mjs allow  "D:\Projects"   |  forbid "D:\Projects"
 *   node companion/lumisk-link.mjs allow  terminal|control|files  |  forbid terminal|control|files
 *   node companion/lumisk-link.mjs confirm on|off  also ask on this computer before risky actions
 *   node companion/lumisk-link.mjs autostart on|off  start hidden when you sign in to Windows
 *   node companion/lumisk-link.mjs setup ABCD-EFGH [--full-access]  pair + start now + start at sign-in
 *   node companion/lumisk-link.mjs full-access on|off  any folder except system ones, or only the allowed folders
 *   node companion/lumisk-link.mjs unpair
 *
 * Safety: it only connects OUT to your Lumisk server (nothing can connect in). Files are touched only
 * inside the folders you allow. Risky actions wait for your Allow in the Lumisk chat (and, with
 * "confirm on", a Yes on this computer too). Every action is written to ~/.lumisk-link/activity.log.
 * The device token is encrypted with Windows DPAPI (only your Windows account can read it).
 * No dependencies: Node 18+ and, on Windows, the built-in PowerShell.
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const VERSION = "1.2.0";
const HOME = os.homedir();
// LUMISK_LINK_DIR: keep settings elsewhere (a second pairing, or tests).
const DIR = process.env.LUMISK_LINK_DIR || path.join(HOME, ".lumisk-link");
const CONFIG = path.join(DIR, "config.json");
const LOG = path.join(DIR, "activity.log");
const IS_WIN = process.platform === "win32";
const PLATFORM = IS_WIN ? "windows" : process.platform === "darwin" ? "macos" : "linux";
const MAX_READ = 1024 * 1024;
const MAX_OUTPUT = 60_000;
const RUN_TIMEOUT_MS = 120_000;
const SCREEN_MAX_W = 1280;
// Actions that change something or reveal content: with "confirm on" these also ask on this computer.
const RISKY = new Set(["read", "write", "mkdir", "move", "delete", "run", "open", "screen", "click", "type", "keys", "focus",
  "see", "page", "press", "fill"]);
const ABILITY = {
  list: "files", read: "files", write: "files", mkdir: "files", move: "files", delete: "files",
  run: "terminal", open: "control", screen: "control", click: "control", type: "control", keys: "control",
  windows: "control", focus: "control", see: "control", page: "control", press: "control", fill: "control",
  scroll: "control", wait: "control", search: "control",
};
/** Done by Hands when it's there: it stays running, so an action takes milliseconds instead of starting PowerShell. */
const BY_HAND = new Set(["see", "page", "press", "fill", "scroll", "search", "screen", "click", "type", "keys", "windows", "focus"]);

// ------------------------------------------------------------------ config
function defaults() {
  const folders = ["Desktop", "Documents", "Downloads"].map((f) => path.join(HOME, f)).filter((f) => fs.existsSync(f));
  return {
    server: "http://localhost:3000",
    name: os.hostname(),
    token: "",
    folders,
    abilities: { files: true, terminal: true, control: IS_WIN },
    confirmOnDevice: false,
  };
}

function load() {
  try {
    return { ...defaults(), ...JSON.parse(fs.readFileSync(CONFIG, "utf8")) };
  } catch {
    return defaults();
  }
}

function save(cfg) {
  fs.mkdirSync(DIR, { recursive: true });
  fs.writeFileSync(CONFIG, JSON.stringify(cfg, null, 2), { mode: 0o600 });
}

function log(line) {
  try {
    fs.mkdirSync(DIR, { recursive: true });
    fs.appendFileSync(LOG, `${new Date().toISOString()} ${line}\n`);
  } catch {
    /* logging must never stop the work */
  }
}

// ------------------------------------------------------------------ PowerShell
/**
 * Run a PowerShell script from a temporary .ps1 file (security software often blocks -EncodedCommand, and it
 * can hang). Values go in through environment variables, never spliced into the script. Output is UTF-8.
 */
async function ps(script, env = {}, timeoutMs = 60_000, cwd = undefined) {
  const file = path.join(os.tmpdir(), `lumisk-link-${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}.ps1`);
  const body = "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n$OutputEncoding = [Text.Encoding]::UTF8\n" +
    "$ProgressPreference = 'SilentlyContinue'\n" + script;
  fs.writeFileSync(file, "\uFEFF" + body, { encoding: "utf8", mode: 0o600 });
  try {
    return await run("powershell.exe", ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", file],
      { env, timeoutMs, cwd });
  } finally {
    fs.rmSync(file, { force: true });
  }
}

function run(cmd, args, { cwd, env = {}, timeoutMs = RUN_TIMEOUT_MS, input } = {}) {
  return new Promise((resolve) => {
    let out = "";
    let err = "";
    let timedOut = false;
    const child = spawn(cmd, args, { cwd, env: { ...process.env, ...env }, windowsHide: true });
    const timer = setTimeout(() => {
      timedOut = true;
      if (IS_WIN) spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true });
      else child.kill("SIGKILL");
    }, timeoutMs);
    child.stdout.on("data", (d) => { if (out.length < MAX_OUTPUT * 2) out += d; });
    child.stderr.on("data", (d) => { if (err.length < MAX_OUTPUT) err += d; });
    child.on("error", (e) => { err += String(e.message || e); });
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve({ code: timedOut ? 124 : code ?? 1, out, err, timedOut });
    });
    if (input !== undefined) child.stdin.end(input);
    else child.stdin.end();
  });
}

async function protect(secret) {
  if (!IS_WIN) return { plain: secret };
  const encrypt = () => ps(
    "Add-Type -AssemblyName System.Security; $b=[Text.Encoding]::UTF8.GetBytes($env:LL_SECRET);" +
      "[Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect($b,$null,'CurrentUser'))",
    { LL_SECRET: secret },
  );
  let r = await encrypt();
  if (r.code !== 0 || !r.out.trim()) r = await encrypt(); // a very busy computer: the person already said yes, so try again
  if (r.code !== 0 || !r.out.trim()) throw new Error("Couldn't encrypt the device token: " + r.err.trim());
  return { dpapi: r.out.trim() };
}

async function unprotect(stored) {
  if (!stored) return "";
  if (typeof stored === "string") return stored;
  if (stored.plain) return stored.plain;
  for (let tries = 1; tries <= 3; tries++) { // a very busy computer, like right after it starts, can need more than one
    const r = await ps(
      "Add-Type -AssemblyName System.Security; $b=[Convert]::FromBase64String($env:LL_SECRET);" +
        "[Text.Encoding]::UTF8.GetString([Security.Cryptography.ProtectedData]::Unprotect($b,$null,'CurrentUser'))",
      { LL_SECRET: stored.dpapi },
    );
    if (r.code === 0 && r.out.trim()) return r.out.trim();
    log(`couldn't unlock this computer's key (try ${tries}): ${r.timedOut ? "Windows took too long" : `code ${r.code}`}`);
    await new Promise((done) => setTimeout(done, 1_500));
  }
  throw new Error("Couldn't read this computer's key. If it keeps happening, connect it again in Lumisk.");
}

// ------------------------------------------------------------------ Hands (desktop/src/Hands.cs, built with the Lumisk app)
const HANDS = process.env.LUMISK_HANDS ||
  path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "desktop", "dist", "LumiskHands.exe");
const canUseHands = () => IS_WIN && fs.existsSync(HANDS);
let hands = null;

function startHands() {
  const child = spawn(HANDS, [], { windowsHide: true, stdio: ["pipe", "pipe", "ignore"] });
  const mine = { child, waiting: new Map(), buffer: "" };
  child.stdout.setEncoding("utf8");
  child.stdout.on("data", (d) => {
    mine.buffer += d;
    for (let at; (at = mine.buffer.indexOf("\n")) >= 0; ) {
      const line = mine.buffer.slice(0, at);
      mine.buffer = mine.buffer.slice(at + 1);
      try {
        const answer = JSON.parse(line);
        mine.waiting.get(answer.id)?.(answer);
      } catch { /* not a whole answer */ }
    }
  });
  const gone = () => {
    if (hands === mine) hands = null;
    for (const done of mine.waiting.values()) done(null);
    mine.waiting.clear();
  };
  child.on("error", gone);
  child.on("close", gone);
  child.stdin.on("error", () => {});
  return mine;
}

/** One request to Hands. A program that hangs can hold it up, so it is started afresh after the time limit. */
export function byHand(request, timeoutMs = 45_000) {
  hands ??= startHands();
  const mine = hands;
  const id = Math.random().toString(36).slice(2);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      mine.waiting.delete(id);
      if (hands === mine) hands = null;
      mine.child.kill();
      reject(new Error("That took too long: the window in front may be stuck."));
    }, timeoutMs);
    mine.waiting.set(id, (answer) => {
      clearTimeout(timer);
      mine.waiting.delete(id);
      if (answer) resolve(answer);
      else reject(new Error("The part of Lumisk that clicks and types stopped. Try again."));
    });
    mine.child.stdin.write(JSON.stringify({ ...request, id }) + "\n");
  });
}

export function closeHands() {
  hands?.child.kill();
  hands = null;
}

// ------------------------------------------------------------------ folders
function norm(p) {
  const full = path.resolve(p);
  return IS_WIN ? full.toLowerCase() : full;
}

/** The real path of p, which must be inside an allowed folder (symlinks can't lead outside). */
function inside(cfg, p, { mustExist = false } = {}) {
  if (!p || typeof p !== "string") throw new Error("A path is needed.");
  const expanded = p.replace(/^~(?=$|[\\/])/, HOME).replace(/%USERPROFILE%/gi, HOME);
  let full = path.resolve(expanded);
  // Resolve symlinks on the part that exists.
  let probe = full;
  const rest = [];
  while (!fs.existsSync(probe)) {
    const parent = path.dirname(probe);
    if (parent === probe) break;
    rest.unshift(path.basename(probe));
    probe = parent;
  }
  try {
    full = path.join(fs.realpathSync.native(probe), ...rest);
  } catch {
    /* keep the plain path */
  }
  const target = norm(full);
  if (cfg.fullAccess) {
    // Full access: anywhere, except Windows itself, installed programs and Lumisk Link's own settings.
    const blocked = protectedRoots().find((root) => target === root || target.startsWith(root + path.sep));
    if (blocked) throw new Error(`${full} is a protected folder (Windows, programs or Lumisk Link's own settings).`);
    if (mustExist && rest.length) throw new Error(`Not found: ${full}`);
    return full;
  }
  for (const folder of cfg.folders) {
    let root;
    try {
      root = norm(fs.realpathSync.native(folder));
    } catch {
      root = norm(folder);
    }
    if (target === root || target.startsWith(root.endsWith(path.sep) ? root : root + path.sep)) {
      if (mustExist && rest.length) throw new Error(`Not found: ${full}`);
      return full;
    }
  }
  throw new Error(`${full} is outside the folders this computer allows (${cfg.folders.join("; ") || "none"}). ` +
    `To allow it, run on this computer: node companion/lumisk-link.mjs allow "${path.dirname(full)}"`);
}

// ------------------------------------------------------------------ Windows screen, mouse and keyboard
const WIN32 = `
Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @"
using System; using System.Runtime.InteropServices;
public static class LL {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
}
"@
[LL]::SetProcessDPIAware() | Out-Null
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
`;

const SCREEN = WIN32 + `
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
# Windows refuses now and then while windows change: try three times.
for ($i = 0; ; $i++) {
  try { $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); break }
  catch { if ($i -ge 2) { throw "Windows didn't let Lumisk see the screen. It may be locked, or showing a permission window." }; Start-Sleep -Milliseconds 400 }
}
$scale = [Math]::Min(1.0, ${SCREEN_MAX_W} / $b.Width)
$w = [int]($b.Width * $scale); $h = [int]($b.Height * $scale)
$small = New-Object System.Drawing.Bitmap $bmp, $w, $h
$codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }
$p = New-Object System.Drawing.Imaging.EncoderParameters 1
$p.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality), 72L
$ms = New-Object System.IO.MemoryStream
$small.Save($ms, $codec, $p)
@{ left = $b.Left; top = $b.Top; scale = $scale; width = $w; height = $h; data = [Convert]::ToBase64String($ms.ToArray()) } | ConvertTo-Json -Compress
`;

const CLICK = WIN32 + `
$x = [int]$env:LL_X; $y = [int]$env:LL_Y
[LL]::SetCursorPos($x, $y) | Out-Null
Start-Sleep -Milliseconds 60
$down = 0x0002; $up = 0x0004
if ($env:LL_BUTTON -eq 'right') { $down = 0x0008; $up = 0x0010 }
$times = 1; if ($env:LL_DOUBLE -eq 'true') { $times = 2 }
for ($i = 0; $i -lt $times; $i++) { [LL]::mouse_event($down,0,0,0,[UIntPtr]::Zero); [LL]::mouse_event($up,0,0,0,[UIntPtr]::Zero); Start-Sleep -Milliseconds 80 }
"clicked"
`;

const TYPE = WIN32 + `
$t = $env:LL_TEXT
$escaped = [regex]::Replace($t, '[+^%~(){}\\[\\]]', { param($m) '{' + $m.Value + '}' })
$escaped = $escaped -replace "\`r?\`n", '{ENTER}'
[System.Windows.Forms.SendKeys]::SendWait($escaped)
"typed " + $t.Length + " characters"
`;

const KEYS = WIN32 + `
foreach ($combo in ($env:LL_KEYS -split ' ')) {
  if (-not $combo) { continue }
  $codes = $combo -split ',' | ForEach-Object { [byte]$_ }
  foreach ($c in $codes) { [LL]::keybd_event($c,0,0,[UIntPtr]::Zero) }
  Start-Sleep -Milliseconds 40
  [array]::Reverse($codes)
  foreach ($c in $codes) { [LL]::keybd_event($c,0,2,[UIntPtr]::Zero) }
  Start-Sleep -Milliseconds 120
}
"pressed"
`;

const VK = {
  ctrl: 0x11, control: 0x11, alt: 0x12, shift: 0x10, win: 0x5b, windows: 0x5b, cmd: 0x5b, meta: 0x5b,
  enter: 0x0d, return: 0x0d, tab: 0x09, esc: 0x1b, escape: 0x1b, space: 0x20, backspace: 0x08, delete: 0x2e, del: 0x2e,
  insert: 0x2d, up: 0x26, down: 0x28, left: 0x25, right: 0x27, home: 0x24, end: 0x23, pageup: 0x21, pagedown: 0x22,
  printscreen: 0x2c, capslock: 0x14, volumeup: 0xaf, volumedown: 0xae, mute: 0xad, volumemute: 0xad,
  playpause: 0xb3, play: 0xb3, pause: 0xb3, nexttrack: 0xb0, next: 0xb0, prevtrack: 0xb1, previous: 0xb1,
};

function keyCodes(spec) {
  const combos = String(spec).trim().toLowerCase().split(/\s+/).filter(Boolean).slice(0, 12);
  return combos
    .map((combo) =>
      combo.split("+").map((k) => {
        const key = k.trim();
        if (VK[key] !== undefined) return VK[key];
        if (/^f([1-9]|1[0-2])$/.test(key)) return 0x6f + Number(key.slice(1));
        if (/^[a-z0-9]$/.test(key)) return key.toUpperCase().charCodeAt(0);
        throw new Error(`Unknown key "${key}". Use names like ctrl, alt, shift, win, enter, tab, esc, up, f5, a-z, 0-9.`);
      }).join(","),
    )
    .join(" ");
}

let lastScreen = { left: 0, top: 0, scale: 1 };

// ------------------------------------------------------------------ actions
async function confirmHere(cfg, text) {
  if (!cfg.confirmOnDevice || !IS_WIN) return true;
  const r = await ps(
    "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show($env:LL_TEXT,'Lumisk Link'," +
      "'YesNo','Question','Button2',[System.Windows.Forms.MessageBoxOptions]::DefaultDesktopOnly)",
    { LL_TEXT: `Lumisk wants to:\n\n${text}\n\nAllow it?` }, 300_000,
  );
  return r.out.trim() === "Yes";
}

function clip(text, max = MAX_OUTPUT) {
  return text.length > max ? text.slice(0, max) + `\n… (${text.length - max} more characters)` : text;
}

async function perform(cfg, job) {
  const { action, args = {} } = job;
  const ability = ABILITY[action];
  if (!ability) throw new Error(`Unknown action ${action}.`);
  if (!cfg.abilities[ability]) throw new Error(`This computer doesn't allow ${ability}. Run: node companion/lumisk-link.mjs allow ${ability}`);
  const summary = `${action} ${args.path || args.target || args.from || args.title || (args.text || "").slice(0, 80) || ""}`.trim();
  const websiteOpen = action === "open" && /^https?:\/\//i.test(String(args.target || ""));
  if (RISKY.has(action) && !websiteOpen && !(await confirmHere(cfg, summary))) {
    log(`DENIED on this computer: ${summary}`);
    return { ok: false, output: "The person at the computer said No." };
  }
  log(summary);

  if (action === "wait") {
    const s = Math.min(20, Math.max(0.5, Number(args.seconds) || 2));
    await new Promise((r) => setTimeout(r, s * 1000));
    return canUseHands() ? byHand({ do: "see" }) : { ok: true, output: `Waited ${s} seconds.` };
  }
  if (BY_HAND.has(action) && canUseHands()) return byHand({ ...args, do: action }, action === "search" ? 78_000 : undefined);

  switch (action) {
    case "list": {
      const dir = inside(cfg, args.path || cfg.folders[0], { mustExist: true });
      const entries = fs.readdirSync(dir, { withFileTypes: true }).slice(0, 400);
      const lines = entries.map((e) => {
        if (e.isDirectory()) return `[folder] ${e.name}`;
        let size = "";
        try { size = ` (${fs.statSync(path.join(dir, e.name)).size.toLocaleString()} bytes)`; } catch { /* skip */ }
        return `${e.name}${size}`;
      });
      return { ok: true, output: `${dir}\n` + (lines.join("\n") || "(empty)") };
    }
    case "read": {
      const file = inside(cfg, args.path, { mustExist: true });
      const stat = fs.statSync(file);
      if (stat.isDirectory()) throw new Error(`${file} is a folder; use list.`);
      if (stat.size > MAX_READ) throw new Error(`${file} is ${stat.size.toLocaleString()} bytes; only files up to 1 MB are read.`);
      const buf = fs.readFileSync(file);
      if (buf.includes(0)) return { ok: true, output: `${file} is a binary file (${stat.size.toLocaleString()} bytes).` };
      return { ok: true, output: clip(buf.toString("utf8")) };
    }
    case "write": {
      const file = inside(cfg, args.path);
      if (args.careful && fs.existsSync(file)) return { ok: false, output: "Not done yet: it needs a yes.", needs_ok: `Replace the file ${file}` };
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, String(args.text ?? ""), "utf8");
      return { ok: true, output: `Wrote ${file} (${Buffer.byteLength(String(args.text ?? "")).toLocaleString()} bytes).` };
    }
    case "mkdir": {
      const dir = inside(cfg, args.path);
      fs.mkdirSync(dir, { recursive: true });
      return { ok: true, output: `Folder ready: ${dir}` };
    }
    case "move": {
      const from = inside(cfg, args.from, { mustExist: true });
      tooBig(from, "moved");
      const to = inside(cfg, args.to);
      if (fs.existsSync(to)) throw new Error(`${to} already exists.`);
      fs.mkdirSync(path.dirname(to), { recursive: true });
      fs.renameSync(from, to);
      return { ok: true, output: `Moved ${from} to ${to}` };
    }
    case "delete": {
      const target = inside(cfg, args.path, { mustExist: true });
      if (cfg.folders.some((f) => norm(f) === norm(target))) throw new Error("An allowed folder itself can't be deleted.");
      tooBig(target, "deleted");
      if (IS_WIN) {
        const r = await ps(
          "Add-Type -AssemblyName Microsoft.VisualBasic; $p=$env:LL_PATH; if (Test-Path -LiteralPath $p -PathType Container) " +
            "{ [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($p,'OnlyErrorDialogs','SendToRecycleBin') } else " +
            "{ [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($p,'OnlyErrorDialogs','SendToRecycleBin') }",
          { LL_PATH: target },
        );
        if (r.code !== 0) throw new Error(r.err.trim() || "Couldn't move it to the Recycle Bin.");
        return { ok: true, output: `Moved ${target} to the Recycle Bin.` };
      }
      const trash = path.join(HOME, ".Trash");
      fs.mkdirSync(trash, { recursive: true });
      fs.renameSync(target, path.join(trash, `${path.basename(target)}-${Date.now()}`));
      return { ok: true, output: `Moved ${target} to ${trash}.` };
    }
    case "run": {
      const cwd = args.cwd ? inside(cfg, args.cwd, { mustExist: true }) : cfg.folders[0] || HOME;
      const command = String(args.text || "");
      const r = IS_WIN
        ? await ps(command, {}, RUN_TIMEOUT_MS, cwd)
        : await run("/bin/bash", ["-lc", command], { cwd, timeoutMs: RUN_TIMEOUT_MS });
      const text = `exit code ${r.code}${r.timedOut ? " (stopped after 2 minutes)" : ""}\n${clip(r.out)}` +
        (r.err.trim() ? `\nerrors:\n${clip(r.err, 20_000)}` : "");
      return { ok: r.code === 0, output: text };
    }
    case "open": {
      let target = String(args.target || "").trim();
      if (!target) throw new Error("Nothing to open.");
      const isUrl = /^[a-z][a-z0-9+.-]*:/i.test(target) && !/^[a-z]:[\\/]/i.test(target);
      const looksPath = /[\\/]/.test(target) || /^[a-z]:/i.test(target) || target.startsWith("~");
      if (!isUrl && looksPath) target = inside(cfg, target, { mustExist: true });
      if (/^(javascript|data|vbscript|file):/i.test(target)) throw new Error("That kind of link isn't opened.");
      if (canUseHands()) {
        const r = await byHand({ do: "open", target, exact: looksPath || (isUrl && !websiteOpen) });
        if (r.ok) return r; // otherwise: a name only Windows itself knows, like "winver"
      }
      if (IS_WIN) {
        const r = await ps("Start-Process -FilePath $env:LL_TARGET", { LL_TARGET: target });
        if (r.code !== 0) throw new Error(r.err.trim().split("\n")[0] || `Couldn't open ${target}.`);
      } else {
        const r = await run(PLATFORM === "macos" ? "open" : "xdg-open", [target], { timeoutMs: 15_000 });
        if (r.code !== 0) throw new Error(r.err.trim() || `Couldn't open ${target}.`);
      }
      return { ok: true, output: `Opened ${target}.` };
    }
    case "screen": {
      if (!IS_WIN) throw new Error("Screenshots work on Windows in this version.");
      const r = await ps(SCREEN, {}, 30_000);
      if (r.code !== 0) throw new Error(r.err.trim() || "The screenshot failed.");
      const shot = JSON.parse(r.out.trim());
      lastScreen = { left: shot.left, top: shot.top, scale: shot.scale };
      return {
        ok: true,
        output: `Screenshot taken (${shot.width}x${shot.height}). Click positions refer to this image.`,
        image: { mime: "image/jpeg", data: shot.data, width: shot.width, height: shot.height },
      };
    }
    case "click": {
      if (!IS_WIN) throw new Error("Clicking works on Windows in this version.");
      const x = Math.round(lastScreen.left + Number(args.x) / lastScreen.scale);
      const y = Math.round(lastScreen.top + Number(args.y) / lastScreen.scale);
      if (!Number.isFinite(x) || !Number.isFinite(y)) throw new Error("Click needs x and y.");
      const r = await ps(CLICK, { LL_X: String(x), LL_Y: String(y), LL_BUTTON: args.button || "left", LL_DOUBLE: String(args.double || "") });
      if (r.code !== 0) throw new Error(r.err.trim() || "The click failed.");
      return { ok: true, output: `Clicked at ${args.x}, ${args.y} in the screenshot.` };
    }
    case "type": {
      if (!IS_WIN) throw new Error("Typing works on Windows in this version.");
      const r = await ps(TYPE, { LL_TEXT: String(args.text || "") });
      if (r.code !== 0) throw new Error(r.err.trim() || "Typing failed.");
      return { ok: true, output: r.out.trim() };
    }
    case "keys": {
      if (!IS_WIN) throw new Error("Key presses work on Windows in this version.");
      const r = await ps(KEYS, { LL_KEYS: keyCodes(args.text || "") });
      if (r.code !== 0) throw new Error(r.err.trim() || "The key press failed.");
      return { ok: true, output: `Pressed ${args.text}.` };
    }
    case "windows": {
      if (!IS_WIN) throw new Error("Listing windows works on Windows in this version.");
      const r = await ps("Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object { $_.ProcessName + ': ' + $_.MainWindowTitle }");
      return { ok: true, output: r.out.trim() || "No open windows." };
    }
    case "focus": {
      if (!IS_WIN) throw new Error("Switching windows works on Windows in this version.");
      const r = await ps("(New-Object -ComObject WScript.Shell).AppActivate($env:LL_TITLE)", { LL_TITLE: String(args.title || "") });
      const ok = r.out.trim() === "True";
      return { ok, output: ok ? `Brought "${args.title}" to the front.` : `No window called "${args.title}" was found.` };
    }
  }
  throw new Error(`"${action}" needs the Lumisk app for Windows on this computer (npm run app:build).`);
}

// ------------------------------------------------------------------ talking to Lumisk
/** Where new projects go: the Documents folder, which OneDrive often moves. */
function documents() {
  const places = [process.env.OneDrive && path.join(process.env.OneDrive, "Documents"), path.join(HOME, "Documents")];
  return places.find((p) => p && fs.existsSync(p)) || HOME;
}

function report(cfg) {
  return { folders: cfg.folders, abilities: cfg.abilities, confirm_on_device: cfg.confirmOnDevice,
    full_access: Boolean(cfg.fullAccess), hands: canUseHands(), projects: path.join(documents(), "Lumisk Projects"), version: VERSION };
}

/** A whole drive, the user's own folder or anything above it is never deleted or moved, even with full access. */
export function tooBig(target, verb) {
  const t = norm(target);
  const home = norm(HOME);
  if (t === norm(path.parse(target).root) || t === home || home.startsWith(t + path.sep)) {
    throw new Error(`${target} can't be ${verb}: it's a whole drive or holds your user folder.`);
  }
}

function protectedRoots() {
  const env = process.env;
  return [env.SystemRoot || env.windir, env.ProgramFiles, env["ProgramFiles(x86)"], env.ProgramData, DIR]
    .filter(Boolean)
    .map((p) => norm(p));
}

async function api(cfg, token, method, route, body) {
  const res = await fetch(`${cfg.server.replace(/\/+$/, "")}/api/engine/devices/${route}`, {
    method,
    headers: { "content-type": "application/json", "x-device-token": token, "user-agent": `LumiskLink/${VERSION}` },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data?.error?.message || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

async function serve() {
  const cfg = load();
  if (!cfg.token) {
    console.log("This computer isn't paired yet. In Lumisk open Settings, Your computers, get a code, then run:\n" +
      "  node companion/lumisk-link.mjs pair ABCD-EFGH");
    process.exit(1);
  }
  const token = await unprotect(cfg.token);
  await stopRunning(); // one copy at a time
  fs.writeFileSync(PID_FILE, String(process.pid));
  process.on("exit", (code) => log(`stopped (${code})`)); // no such line in the log: something else closed it
  // At Windows sign-in Lumisk itself may still be starting: wait for it, unless it says this computer isn't welcome.
  for (let pause = 2_000; ; pause = Math.min(pause * 2, 30_000)) {
    try {
      await api(cfg, token, "POST", "link/hello", { report: report(cfg) });
      break;
    } catch (e) {
      if (e.status === 401 || e.status === 403) {
        log(`not let in: ${e.message}`);
        throw e;
      }
      console.log(`Lumisk isn't ready yet (${e.message}); trying again in ${pause / 1000} s…`);
      await new Promise((r) => setTimeout(r, pause));
    }
  }
  console.log(`Lumisk Link ${VERSION} is on: "${cfg.name}" is connected to ${cfg.server}.`);
  console.log(`Allowed folders: ${cfg.folders.join("; ") || "none"}`);
  console.log(`Allowed: ${Object.entries(cfg.abilities).filter(([, v]) => v).map(([k]) => k).join(", ") || "nothing"}` +
    (cfg.confirmOnDevice ? " (and it also asks on this computer)" : ""));
  console.log("Keep this window open (or use autostart). Press Ctrl+C to disconnect.\n");
  log(`connected to ${cfg.server}`);
  if (cfg.abilities.control && canUseHands()) byHand({ do: "ping" }).catch(() => {}); // so the first action is quick too
  let backoff = 2_000;
  for (;;) {
    try {
      const { job } = await api(cfg, token, "GET", "link/poll?wait=25");
      backoff = 2_000;
      if (!job) continue;
      const started = Date.now();
      let result;
      try {
        result = await perform(cfg, job);
      } catch (e) {
        result = { ok: false, output: String(e?.message || e) };
        log(`failed ${job.action}: ${result.output.split("\n")[0]}`);
      }
      console.log(`${new Date().toLocaleTimeString()}  ${job.action.padEnd(7)} ${result.ok ? "done" : "not done"} (${Date.now() - started} ms)`);
      await api(cfg, token, "POST", "link/result", { job_id: job.id, ok: result.ok, output: result.output, image: result.image,
        needs_ok: result.needs_ok, results: result.results, page: result.page });
    } catch (e) {
      if (e.status === 401 || e.status === 403) {
        console.log(`Lumisk says: ${e.message}`);
        log(`not let in any more: ${e.message}`);
        process.exit(1);
      }
      console.log(`Can't reach Lumisk (${e.message}); trying again in ${Math.round(backoff / 1000)} s…`);
      await new Promise((r) => setTimeout(r, backoff));
      backoff = Math.min(backoff * 2, 60_000);
    }
  }
}

// ------------------------------------------------------------------ commands
// ------------------------------------------------------------------ the one permission, on this computer's screen
const ASK_WINDOW = `
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -TypeDefinition @"
using System; using System.Runtime.InteropServices;
public static class LLAsk {
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
"@
[System.Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object System.Windows.Forms.Form
$f.Text = "Lumisk"; $f.TopMost = $true; $f.StartPosition = "CenterScreen"; $f.FormBorderStyle = "FixedDialog"
$f.MaximizeBox = $false; $f.MinimizeBox = $false; $f.ShowInTaskbar = $true
$f.ClientSize = New-Object System.Drawing.Size(480, 300); $f.Font = New-Object System.Drawing.Font("Segoe UI", 10)
$t = New-Object System.Windows.Forms.Label; $t.Text = "Let Lumisk use this computer?"
$t.Font = New-Object System.Drawing.Font("Segoe UI", 13, [System.Drawing.FontStyle]::Bold); $t.SetBounds(20, 16, 440, 30)
$l = New-Object System.Windows.Forms.Label; $l.Text = $env:LL_TEXT; $l.SetBounds(20, 54, 440, 190)
$allow = New-Object System.Windows.Forms.Button; $allow.Text = "Allow"; $allow.SetBounds(270, 252, 95, 34)
$allow.DialogResult = [System.Windows.Forms.DialogResult]::Yes
$deny = New-Object System.Windows.Forms.Button; $deny.Text = "Deny"; $deny.SetBounds(372, 252, 95, 34)
$deny.DialogResult = [System.Windows.Forms.DialogResult]::No
$f.Controls.AddRange(@($t, $l, $allow, $deny)); $f.CancelButton = $deny
$timer = New-Object System.Windows.Forms.Timer; $timer.Interval = [int]$env:LL_TIMEOUT_MS
$timer.Add_Tick({ $timer.Stop(); $f.DialogResult = [System.Windows.Forms.DialogResult]::No; $f.Close() }); $timer.Start()
$f.Add_Shown({
  [LLAsk]::ShowWindow($f.Handle, 5) | Out-Null; $f.Activate(); [LLAsk]::SetForegroundWindow($f.Handle) | Out-Null
  $deny.Focus() | Out-Null
  if ($env:LL_REPORT) { [Console]::Out.WriteLine("VISIBLE=" + [LLAsk]::IsWindowVisible($f.Handle)) }
})
$r = $f.ShowDialog()
if ($r -eq [System.Windows.Forms.DialogResult]::Yes) { "ANSWER=ALLOW" } else { "ANSWER=DENY" }
`;

/** Show the Allow / Deny window on this computer's screen. Only someone at it can answer. */
export async function askOnScreen(askedBy, timeoutMs = 120_000, report = false) {
  if (!IS_WIN) return { allow: false, out: "not windows" };
  const text = `${askedBy} wants full access to this computer through Lumisk.\n\n` +
    "If you allow it, Lumisk can open apps and websites, work with your files and folders, run commands, and see " +
    "the screen, click and type, without asking each time. Windows and program folders stay off limits.\n\n" +
    "Allow only if this is you. Pause or remove it any time in Lumisk: Settings, Your computers.";
  const r = await ps(ASK_WINDOW, { LL_TEXT: text, LL_TIMEOUT_MS: String(timeoutMs), LL_REPORT: report ? "1" : "" },
    timeoutMs + 30_000);
  return { allow: /ANSWER=ALLOW/.test(r.out), out: r.out.trim(), err: r.err.trim() };
}

/** Started by Lumisk itself: ask on the screen first, then pair with full access (or tell Lumisk it was denied). */
async function connect(args) {
  const code = args[0];
  const server = (flag(args, "server") || "http://localhost:3000").replace(/\/+$/, "");
  const askedBy = (flag(args, "ask") || "Your Lumisk account").slice(0, 120);
  const answer = await askOnScreen(askedBy);
  log(`connect asked by ${askedBy}: ${answer.allow ? "allowed" : "denied"}`);
  if (!answer.allow) {
    await fetch(`${server}/api/engine/devices/link/declined`, {
      method: "POST",
      headers: { "content-type": "application/json", "user-agent": `LumiskLink/${VERSION}` },
      body: JSON.stringify({ code }),
    }).catch(() => {});
    console.log("Not connected: the person at this computer didn't allow it.");
    return;
  }
  try {
    await setup([code, "--server", server, "--name", flag(args, "name") || os.hostname(), "--full-access"]);
  } catch (e) {
    log(`connecting failed after Allow: ${e.message}`); // it runs hidden: this is the only place anyone can see why
    throw e;
  }
}

function flag(args, name) {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : undefined;
}

async function pair(args) {
  const code = args.find((a, i) => !a.startsWith("--") && !(i > 0 && args[i - 1].startsWith("--")));
  if (!code) throw new Error("Usage: node companion/lumisk-link.mjs pair ABCD-EFGH [--server URL] [--name NAME]");
  const cfg = load();
  cfg.server = flag(args, "server") || cfg.server;
  cfg.name = (flag(args, "name") || cfg.name).slice(0, 60);
  if (args.includes("--full-access")) {
    // The owner allowed everything in one step: every ability, the whole home folder (and beyond, see inside()).
    cfg.fullAccess = true;
    cfg.abilities = { files: true, terminal: true, control: IS_WIN };
    cfg.folders = [HOME];
  }
  const res = await fetch(`${cfg.server.replace(/\/+$/, "")}/api/engine/devices/pair`, {
    method: "POST",
    headers: { "content-type": "application/json", "user-agent": `LumiskLink/${VERSION}` },
    body: JSON.stringify({ code, name: cfg.name, platform: PLATFORM, report: report(cfg) }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.error?.message || `Pairing failed (HTTP ${res.status}).`);
  cfg.token = await protect(data.token);
  save(cfg);
  log(`paired as "${cfg.name}" with ${cfg.server}`);
  console.log(`Paired: "${cfg.name}" is linked to your Lumisk account.`);
  console.log(`It may touch these folders: ${cfg.folders.join("; ") || "none"}`);
  console.log("Change that with:  allow \"D:\\Projects\"   or   forbid \"" + (cfg.folders[0] || "C:\\folder") + "\"");
  if (!args.includes("--quiet-next")) console.log("Now start it with:  node companion/lumisk-link.mjs");
}

function status() {
  const cfg = load();
  console.log(`Lumisk Link ${VERSION}`);
  console.log(`Paired:   ${cfg.token ? `yes, as "${cfg.name}" with ${cfg.server}` : "no"}`);
  console.log(`Folders:  ${cfg.folders.join("\n          ") || "none"}`);
  for (const [k, v] of Object.entries(cfg.abilities)) console.log(`${(k + ":").padEnd(10)}${v ? "allowed" : "not allowed"}`);
  console.log(`Confirm on this computer too: ${cfg.confirmOnDevice ? "on" : "off"}`);
  console.log(`Activity log: ${LOG}`);
}

async function hello(cfg) {
  if (!cfg.token) return;
  try {
    await api(cfg, await unprotect(cfg.token), "POST", "link/hello", { report: report(cfg) });
  } catch {
    /* the running copy reports it on its next start */
  }
}

async function allow(args, on) {
  const cfg = load();
  const what = args.join(" ").trim();
  if (!what) throw new Error(`Usage: ${on ? "allow" : "forbid"} "C:\\folder"  or  ${on ? "allow" : "forbid"} terminal|control|files`);
  if (["terminal", "control", "files"].includes(what.toLowerCase())) {
    cfg.abilities[what.toLowerCase()] = on;
  } else if (on) {
    const full = path.resolve(what.replace(/^~(?=$|[\\/])/, HOME));
    if (!fs.existsSync(full) || !fs.statSync(full).isDirectory()) throw new Error(`${full} isn't a folder.`);
    if (norm(full) === norm(path.parse(full).root)) throw new Error("A whole drive can't be allowed; pick a folder.");
    if (!cfg.folders.some((f) => norm(f) === norm(full))) cfg.folders.push(full);
  } else {
    cfg.folders = cfg.folders.filter((f) => norm(f) !== norm(path.resolve(what)));
  }
  save(cfg);
  await hello(cfg);
  log(`${on ? "allowed" : "forbade"} ${what}`);
  status();
  console.log("\nRestart Lumisk Link if it's running, so it uses the new settings.");
}

function autostart(on) {
  if (!IS_WIN) throw new Error("Autostart is set up for Windows in this version.");
  // LUMISK_LINK_STARTUP: another folder (tests); normally the Windows Startup folder.
  const startup = process.env.LUMISK_LINK_STARTUP || path.join(process.env.APPDATA || path.join(HOME, "AppData", "Roaming"),
    "Microsoft", "Windows", "Start Menu", "Programs", "Startup");
  const file = path.join(startup, "Lumisk Link.vbs");
  if (!on) {
    if (fs.existsSync(file)) fs.unlinkSync(file);
    console.log("Autostart is off.");
    return;
  }
  const script = path.resolve(process.argv[1]);
  const vbs = `CreateObject("WScript.Shell").Run """${process.execPath}"" ""${script}""", 0, False\r\n`;
  fs.mkdirSync(startup, { recursive: true });
  fs.writeFileSync(file, vbs);
  console.log(`Autostart is on: Lumisk Link starts hidden when you sign in to Windows (${file}).`);
  console.log(`Turn it off with: node "${script}" autostart off`);
  return file;
}

const PID_FILE = path.join(DIR, "link.pid");

/** Stop the copy of Lumisk Link that is already running in the background (only if it really is one). */
async function stopRunning() {
  let pid = 0;
  try {
    pid = Number(fs.readFileSync(PID_FILE, "utf8").trim());
  } catch {
    return;
  }
  if (!pid || pid === process.pid) return;
  try {
    process.kill(pid, 0);
  } catch {
    return; // not running
  }
  if (IS_WIN) {
    const r = await ps("(Get-CimInstance Win32_Process -Filter \"ProcessId=$env:LL_PID\").CommandLine", { LL_PID: String(pid) });
    if (!r.out.includes("lumisk-link")) return; // that number belongs to another program now
  }
  try {
    process.kill(pid);
  } catch {
    /* already gone */
  }
}

/** One step from the downloaded "Connect Lumisk" file: pair, start at sign-in, and start now, hidden. */
async function setup(args) {
  await pair([...args, "--quiet-next"]);
  if (!IS_WIN) {
    console.log("\nStart it with:  node " + path.resolve(process.argv[1]));
    return;
  }
  await stopRunning();
  const file = autostart(true);
  spawn("wscript.exe", [file], { detached: true, stdio: "ignore", windowsHide: true }).unref();
  console.log("\nAll set. Lumisk Link is running in the background and starts by itself when you sign in.");
  console.log("Lumisk still asks you (Allow / Deny) before anything that changes your files or controls the screen.");
  console.log("To stop it: Settings > Your computers > Pause or remove, in Lumisk.");
}

async function main() {
  const [cmd = "start", ...rest] = process.argv.slice(2);
  switch (cmd) {
    case "start": return serve();
    case "pair": return pair(rest);
    case "setup": return setup(rest);
    case "connect": return connect(rest);
    case "status": return status();
    case "allow": return allow(rest, true);
    case "forbid": return allow(rest, false);
    case "confirm": {
      const cfg = load();
      cfg.confirmOnDevice = rest[0] === "on";
      save(cfg);
      await hello(cfg);
      return console.log(`Confirm on this computer: ${cfg.confirmOnDevice ? "on" : "off"}`);
    }
    case "autostart": return autostart(rest[0] !== "off");
    case "full-access": {
      // off: back to only the allowed folders (Desktop, Documents, Downloads unless you changed them).
      const cfg = load();
      cfg.fullAccess = rest[0] !== "off";
      if (!cfg.fullAccess) cfg.folders = defaults().folders;
      save(cfg);
      await hello(cfg);
      return console.log(`Full access on this computer: ${cfg.fullAccess ? "on" : "off"}. Restart Lumisk Link to apply it.`);
    }
    case "unpair": {
      const cfg = load();
      cfg.token = "";
      save(cfg);
      return console.log("Unpaired. Also remove it in Lumisk (Settings, Your computers).");
    }
    case "help": case "--help": case "-h":
      return console.log(fs.readFileSync(new URL(import.meta.url), "utf8").split("*/")[0]);
    default:
      throw new Error(`Unknown command "${cmd}". Try: help`);
  }
}

export { inside, keyCodes, perform };

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main().catch((e) => {
    console.error(e?.message || e);
    if ((process.argv[2] || "start") === "start") log(`didn't start: ${String(e?.message || e).split("\n")[0]}`);
    process.exit(1);
  });
}
