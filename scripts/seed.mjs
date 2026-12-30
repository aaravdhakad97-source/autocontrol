#!/usr/bin/env node
// Demo accounts for local development (see engine/app/seed.py). Refuses to run in production.
import { engineDir, requireVenv, run, venvPython } from "./lib.mjs";

requireVenv();
run(venvPython, ["-m", "app.seed"], { cwd: engineDir });
