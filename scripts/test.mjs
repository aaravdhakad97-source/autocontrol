#!/usr/bin/env node
// Engine tests (router, failover, ledger, payments, abuse limits, backups, API), the TypeScript
// check of the web app, and the secret scan.
import { join } from "node:path";
import { engineDir, requireVenv, root, run, venvPython } from "./lib.mjs";

requireVenv();
run(venvPython, ["-m", "pytest", "-q"], { cwd: engineDir });
run(process.execPath, [join(root, "node_modules", "typescript", "bin", "tsc"), "--noEmit"], { cwd: root });
run(process.execPath, ["--test", join("tests", "web-security.test.mjs"), join("tests", "stripe-helper.test.mjs")], { cwd: root });
run(process.execPath, [join(root, "scripts", "check-secrets.mjs")], { cwd: root });
