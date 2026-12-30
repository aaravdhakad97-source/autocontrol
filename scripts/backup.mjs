#!/usr/bin/env node
// Database backups (see engine/app/backup.py):
//   npm run backup                     back up now
//   npm run backup:list                list backups
//   npm run backup:verify              restore drill on the newest backup
//   npm run backup:restore -- <file>   put a backup back (stop the engine first)
import { engineDir, requireVenv, run, venvPython } from "./lib.mjs";

requireVenv();
run(venvPython, ["-m", "app.backup", ...process.argv.slice(2)], { cwd: engineDir });
