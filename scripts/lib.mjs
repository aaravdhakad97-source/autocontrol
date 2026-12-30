// Shared helpers for the setup/dev/test scripts (no dependencies).
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const root = join(dirname(fileURLToPath(import.meta.url)), "..");
export const isWin = process.platform === "win32";
export const engineDir = join(root, "engine");
export const venvPython = join(engineDir, ".venv", isWin ? "Scripts/python.exe" : "bin/python");

/** Lumisk answers this computer only. `-- --network` opens it to everyone on the same network (a phone on your Wi-Fi). */
export const openToNetwork = process.argv.includes("--network");
export const webHost = () => (openToNetwork ? [] : ["-H", "localhost"]);
/** The website and the engine both have to know: sign-in links are only shown when nobody else can ask for them. */
export const reach = { LUMISK_ONLY_HERE: openToNetwork ? "" : "1" };

export const color = {
  cyan: (s) => `\x1b[36m${s}\x1b[0m`,
  violet: (s) => `\x1b[35m${s}\x1b[0m`,
  green: (s) => `\x1b[32m${s}\x1b[0m`,
  red: (s) => `\x1b[31m${s}\x1b[0m`,
  dim: (s) => `\x1b[2m${s}\x1b[0m`,
  bold: (s) => `\x1b[1m${s}\x1b[0m`,
};

/** Run a command and exit the script if it fails. */
export function run(cmd, args, options = {}) {
  console.log(color.dim(`\n> ${cmd} ${args.join(" ")}`));
  const result = spawnSync(cmd, args, { stdio: "inherit", cwd: root, ...options });
  if (result.status !== 0) {
    console.error(color.red(`\nCommand failed: ${cmd} ${args.join(" ")}`));
    process.exit(result.status ?? 1);
  }
}

/** A Python 3.10+ interpreter to create the engine's virtual environment with. */
export function findPython() {
  const candidates = isWin ? [["py", ["-3"]], ["python", []], ["python3", []]] : [["python3", []], ["python", []]];
  for (const [cmd, pre] of candidates) {
    const probe = spawnSync(cmd, [...pre, "-c", "import sys; print(sys.version_info >= (3, 10))"], { encoding: "utf8" });
    if (probe.status === 0 && probe.stdout.trim() === "True") return { cmd, pre };
  }
  console.error(color.red("Python 3.10+ is required for the engine. Install it from https://www.python.org/downloads/"));
  process.exit(1);
}

export function requireVenv() {
  if (!existsSync(venvPython)) {
    console.error(color.red("The engine isn't set up yet. Run: npm run setup"));
    process.exit(1);
  }
}
