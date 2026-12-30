#!/usr/bin/env node
// Builds the Lumisk app for Windows:   npm run app:build    (then desktop/dist/Lumisk.exe)
// Checks it:                           npm run app:test
// Uses the C# compiler that comes with Windows, so there is nothing to install.
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { color, isWin, root } from "./lib.mjs";

if (!isWin) {
  console.log("The Lumisk app is for Windows in this version.");
  process.exit(1);
}
const net = join(process.env.SystemRoot || "C:\\Windows", "Microsoft.NET");
const gac = join(net, "assembly", "GAC_MSIL");
/** A Windows library's file, wherever this version of Windows keeps it. */
const lib = (name) => {
  const dir = join(gac, name);
  return existsSync(dir) ? join(dir, readdirSync(dir).filter((d) => d.startsWith("v4.0")).pop(), `${name}.dll`) : `${name}.dll`;
};
// The compiler adds the everyday libraries by itself; these are the others.
const refs = ["System.Speech", "UIAutomationClient", "UIAutomationTypes", "WindowsBase"].map((n) => `/r:${lib(n)}`);
// The camera is only reachable through Windows' newer interface, described by these files that come with Windows.
const winrt = join(process.env.SystemRoot || "C:\\Windows", "System32", "WinMetadata");
refs.push(...["Foundation", "Media", "Devices", "Storage", "Graphics"].map((n) => `/r:${join(winrt, `Windows.${n}.winmd`)}`));
refs.push(...["System.Runtime", "System.Runtime.InteropServices.WindowsRuntime", "System.Threading.Tasks"].map((n) => `/r:${lib(n)}`));
const src = join(root, "desktop", "src");
const dist = join(root, "desktop", "dist");
mkdirSync(dist, { recursive: true });

function compile(out, target, main, extra = []) {
  const files = readdirSync(src).filter((f) => f.endsWith(".cs")).map((f) => join(src, f));
  const r = spawnSync(join(net, "Framework64", "v4.0.30319", "csc.exe"),
    ["/nologo", "/optimize+", "/codepage:65001", "/nowarn:1701,1702", `/target:${target}`, `/main:${main}`, `/out:${join(dist, out)}`, ...refs, ...extra, ...files],
    { encoding: "utf8" });
  if (r.status !== 0) {
    console.error(color.red(`Couldn't build ${out}:\n`) + (r.stdout || "") + (r.stderr || ""));
    process.exit(1);
  }
}

const tests = join(dist, "LumiskTests.exe");
compile("LumiskTests.exe", "exe", "Lumisk.Tests");
if (process.argv.includes("--test")) {
  process.exit(spawnSync(tests, process.argv.slice(process.argv.indexOf("--test") + 1), { stdio: "inherit" }).status ?? 1);
}
// What Lumisk Link uses to see, press and type. It may be running: Windows lets a running program be renamed, not replaced.
const hands = join(dist, "LumiskHands.exe");
for (const f of readdirSync(dist).filter((f) => f.startsWith("LumiskHands.old"))) {
  try { rmSync(join(dist, f)); } catch { /* still in use: next time */ }
}
if (existsSync(hands)) renameSync(hands, join(dist, `LumiskHands.old${Date.now()}.exe`));
compile("LumiskHands.exe", "exe", "Lumisk.HandsProgram");
if (process.argv.includes("--hands")) process.exit(0);
const icon = join(dist, "lumisk.ico");
spawnSync(tests, ["icon", icon], { stdio: "inherit" });
const exe = join(dist, "Lumisk.exe");
for (const f of readdirSync(dist).filter((f) => f.startsWith("Lumisk.old"))) {
  try { rmSync(join(dist, f)); } catch { /* still running: next time */ }
}
// Built under another name first, so a build that fails leaves the working app where it was.
compile("Lumisk.new.exe", "winexe", "Lumisk.Program", [`/win32icon:${icon}`]);
const running = (spawnSync("tasklist", ["/FI", "IMAGENAME eq Lumisk.exe", "/NH"], { encoding: "utf8" }).stdout || "").includes("Lumisk.exe");
if (existsSync(exe)) renameSync(exe, join(dist, `Lumisk.old${Date.now()}.exe`));
renameSync(join(dist, "Lumisk.new.exe"), exe);
writeFileSync(join(dist, "lumisk-folder.txt"), root); // where the engine lives on this computer
if (running) console.log("Lumisk is running: quit it (right-click its icon by the clock, Quit) and open it again to get this version.");
console.log(`Built ${color.bold(exe)}\nOpen it once: it stays by the clock, starts with Windows, and answers to "hey Lumisk".`);
