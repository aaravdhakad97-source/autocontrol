#!/usr/bin/env node
// Engine only (FastAPI on 127.0.0.1:8000, auto-reload on code changes).
process.argv.push("--engine-only");
await import("./dev.mjs");
