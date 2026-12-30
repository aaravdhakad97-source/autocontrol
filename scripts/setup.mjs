#!/usr/bin/env node
// One-time setup: .env with fresh secrets, Python venv + engine packages, npm packages.
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { color, engineDir, findPython, isWin, root, run, venvPython } from "./lib.mjs";

const secret = () => randomBytes(32).toString("base64url");

// 1) .env
const envPath = join(root, ".env");
if (existsSync(envPath)) {
  console.log(color.dim(".env already exists - leaving it as is."));
} else {
  const text = readFileSync(join(root, ".env.example"), "utf8")
    .replace(/^ENGINE_SECRET=.*$/m, `ENGINE_SECRET=${secret()}`)
    .replace(/^INTERNAL_PROXY_SECRET=.*$/m, `INTERNAL_PROXY_SECRET=${secret()}`);
  writeFileSync(envPath, text);
  console.log(color.green("Created .env with fresh secrets."));
}

// 2) Engine: Python virtual environment + packages
if (!existsSync(venvPython)) {
  const python = findPython();
  run(python.cmd, [...python.pre, "-m", "venv", join(engineDir, ".venv")]);
}
run(venvPython, ["-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", join(engineDir, "requirements.txt")]);

// 3) Web app packages
if (!existsSync(join(root, "node_modules", "next", "package.json"))) {
  run(isWin ? "npm.cmd" : "npm", ["install"], { shell: isWin });
}

console.log(`\n${color.green("Setup complete.")} Start everything with: ${color.bold("npm run dev")}  ->  ${color.cyan("http://localhost:3000")}`);
