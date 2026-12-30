import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, existsSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { keepStripeHelper } from "../scripts/stripe-helper.mjs";

const dir = mkdtempSync(join(tmpdir(), "stripe-helper-"));
const until = async (ok) => { for (let i = 0; i < 150 && !ok(); i++) await new Promise((r) => setTimeout(r, 100)); assert.ok(ok()); };
function setup(name, env, code) {
  const envFile = join(dir, `${name}.env`), script = join(dir, `${name}.mjs`), log = join(dir, `${name}.log`);
  writeFileSync(envFile, env);
  writeFileSync(script, `import { appendFileSync } from "node:fs"; appendFileSync(${JSON.stringify(log)}, process.pid + "\\n"); ${code}`);
  return { options: { envFile, script, firstWait: 50, longestWait: 200 }, starts: () => (existsSync(log) ? readFileSync(log, "utf8").trim().split("\n") : []) };
}
const TEST = "STRIPE_SECRET_KEY=sk_test_x\r\nSTRIPE_WEBHOOK_SECRET=whsec_x\r\n";
const alive = (pid) => { try { process.kill(Number(pid), 0); return true; } catch { return false; } };

test("it only runs with a test key and a signing secret", () => {
  for (const env of ["", "STRIPE_SECRET_KEY=\nSTRIPE_WEBHOOK_SECRET=whsec_x", "STRIPE_SECRET_KEY=sk_test_x\nSTRIPE_WEBHOOK_SECRET=\nPUBLIC_URL=x", "STRIPE_SECRET_KEY=sk_live_x\nSTRIPE_WEBHOOK_SECRET=whsec_x"]) {
    const t = setup("off", env, "");
    const helper = keepStripeHelper(() => {}, t.options);
    helper.stop();
    assert.equal(helper.on, false);
    assert.equal(t.starts().length, 0);
  }
});

test("a helper that fails is tried again, until Lumisk stops", async () => {
  const t = setup("fails", TEST, "process.exit(1);");
  const helper = keepStripeHelper(() => {}, t.options);
  await until(() => t.starts().length >= 3);
  helper.stop();
  await new Promise((r) => setTimeout(r, 500));
  const count = t.starts().length;
  await new Promise((r) => setTimeout(r, 700));
  assert.equal(t.starts().length, count);
});

test("it stops together with Lumisk", async () => {
  const t = setup("runs", TEST, "setInterval(() => {}, 1000);");
  const helper = keepStripeHelper(() => {}, t.options);
  await until(() => t.starts().length === 1);
  assert.ok(alive(t.starts()[0]));
  helper.stop();
  await until(() => !alive(t.starts()[0]));
  assert.equal(t.starts().length, 1);
});
