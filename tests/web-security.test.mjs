// The website's own security rules (npm test runs this with node --test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { safeNext } from "../src/lib/safeNext.ts";
import { clientIp, crossSite } from "../src/lib/server/request.ts";

const ask = (headers, method = "POST") => ({ method, headers: new Headers(headers) });

test("signing in never ends on another site", () => {
  for (const bad of ["//evil.example", "/\\evil.example", "/\t/evil.example", "/\n/evil.example", "https://evil.example", "javascript:alert(1)", "", null])
    assert.equal(safeNext(bad), "/chat", JSON.stringify(bad));
  assert.equal(safeNext("/projects/a?tab=files#top"), "/projects/a?tab=files#top");
});

test("a visitor can't choose their own address", () => {
  const forged = ask({ "x-real-ip": "127.0.0.1", "x-forwarded-for": "127.0.0.1" });
  assert.equal(clientIp(forged, {}), "network");
  assert.equal(clientIp(forged, { LUMISK_ONLY_HERE: "1" }), "127.0.0.1");
  assert.equal(clientIp(ask({ "x-real-ip": "9.9.9.9", "x-forwarded-for": "1.1.1.1" }), { VERCEL: "1" }), "9.9.9.9");
  assert.equal(clientIp(ask({ "x-real-ip": "6.6.6.6", "x-forwarded-for": "6.6.6.6, 9.9.9.9" }), { TRUST_PROXY: "1" }), "9.9.9.9");
});

test("other sites can't press buttons here", () => {
  const env = { PUBLIC_URL: "https://lumisk.example" };
  const host = "localhost:3000";
  assert.equal(crossSite(ask({ host, origin: "http://localhost:5000" }), env), true);
  assert.equal(crossSite(ask({ host, origin: "https://evil.example" }), env), true);
  assert.equal(crossSite(ask({ host, origin: "null" }), env), true);
  assert.equal(crossSite(ask({ host, "sec-fetch-site": "cross-site" }), env), true);
  assert.equal(crossSite(ask({ host, "sec-fetch-site": "same-site" }), env), true);
  assert.equal(crossSite(ask({ host, origin: "http://localhost:3000" }), env), false);
  assert.equal(crossSite(ask({ host: "inner:3000", origin: "https://lumisk.example" }), env), false);
  assert.equal(crossSite(ask({ host }), env), false); // the Lumisk app, Lumisk Link and Stripe send no origin
  assert.equal(crossSite(ask({ host, origin: "https://evil.example" }, "GET"), env), false);
});

test("a site that only answers this computer refuses other names", () => {
  const env = { LUMISK_ONLY_HERE: "1" };
  assert.equal(crossSite(ask({ host: "evil.example:3000", origin: "http://evil.example:3000" }), env), true);
  assert.equal(crossSite(ask({ host: "evil.example:3000" }, "GET"), env), true);
  for (const host of ["localhost:3000", "127.0.0.1:3000", "[::1]:3000"]) assert.equal(crossSite(ask({ host }, "GET"), env), false);
});
