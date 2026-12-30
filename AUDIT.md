# AUDIT.md

Private: this lists Lumisk's weak points. Don't publish it, and delete it once everything is fixed.

Source: "Pre-Launch Security Audit" v2.0 (PDF). Checked on 2026-12-24, fixed on 2026-12-25 (see the fix round). The findings below describe Lumisk before the fixes.

**Scope:** Next.js website, FastAPI engine, SQLite on the laptop (Postgres online), own login (password, email link, Google),
Stripe, AI calls, file uploads, Lumisk Link and the Windows app. Skipped: 3.5 (no shared workspaces), 4.5 (no Supabase or
Firebase), area 13 (no Expo phone app).

**Summary:** 58 checks apply. 38 passed, 19 failed, 1 can't be verified. The failures come down to 20 fixes, numbered below.

"Proven" = shown by a test in a throwaway copy or seen in the real setup. "Seen in code" = read in the code, not attacked.

## Fix round, 2026-12-25

| # | Problem | Now | Where |
|---|---|---|---|
| 1 | Sign-in link shown to anyone | Fixed. Lumisk opens on this computer only, unless started with `--network`; links are shown only in the first case | `signin.py`, `verification.py`, `scripts/lib.mjs` |
| 2 | Demo admin with a known password | Fixed in the code (random password, this computer only). Real data: see "Your data" | `seed.py`, `auth.py` |
| 3 | Account prepared by a stranger | Fixed. Password, sign-ins, computers and connected apps are removed when the owner first proves the address | `signin.py` |
| 4 | A web page steering the computer | Fixed for commands, deleting, replacing files, programs and password files: they ask first after outside text. Pressing and typing in windows still run by themselves | `agent/pc.py`, `agent/loop.py`, `lumisk-link.mjs` |
| 5 | Deleting accounts, made pictures | Fixed | `auth.py`, `filestore.py` |
| 6 | `sharp` package | Fixed: 0.34.5 is now 0.35.6 | `package-lock.json` |
| 7 | Limits dodged with a header | Fixed. Behind your own proxy set `TRUST_PROXY=1` | `src/lib/server/request.ts` |
| 8 | No record of important events | Fixed: failed logins, admin changes, computers, deleted accounts, ended plans | `observability.py` |
| 9 | Online copy in test mode | Fixed | `config.py` |
| 10 | Refunded or disputed plans | Fixed; tested with pretend Stripe messages, not with Stripe itself | `billing.py` |
| 11 | No fixed versions | Fixed | `engine/constraints.txt` |
| 12 | Robot check at sign-up | **Open**: needs your Turnstile keys | |
| 13 | Legal contact address | **Open**: needs your address and a lawyer | |
| 14 | Sign-in ending on another site | Fixed | `safeNext.ts`, `signin.py` |
| 15 | Another site pressing buttons | Fixed | `src/lib/server/request.ts` |
| 16 | Made pictures open by link | Fixed: only for their owner, or in a chat the owner shared | `media.py` |
| 17 | Hidden tabs keep asking | Fixed | `useWhileVisible.ts` |
| 18 | No rule for scripts (CSP) | **Open**: report only, as the PDF says | |
| 19 | Sign-up tells who has an account | **Partly**: logging in no longer tells by its speed. The sign-up message stays until email works | `security.py` |
| 20 | Unused files | Removed | |

Still true: someone who signs up with your address and gets you to click "Confirm your email" keeps their password. The email says to ignore it if you didn't sign up.

**Tests:** `engine/tests/test_security.py`, `tests/web-security.test.mjs`. All 711 engine tests and 4 website tests pass, the type check and secret scan are clean, and the attacks were tried on a separate running copy (all blocked). Live since the restart on 2026-12-25; the main checks were repeated on the running site. 6 package warnings remain (`postcss` through `next`, and `katex`).

**Your data:** on 2026-12-25 the demo admin lost its admin rights and its 18 saved sessions. Backup: `before-demo-lock-20261225-112204.db` in the data folder's `backups`. Nothing else was changed. Two admins are left; one of them never confirmed its address.

## Findings

### Critical
**1. Anyone who can reach Lumisk can sign in as you** · 2.3 FAIL · Proven
- Evidence: `engine/app/routes/signin.py` (`email_link` returns `dev_url`), `scripts/fast.mjs:117`, `scripts/dev.mjs:110`
- While no email service is set, the sign-in link is shown on the page of whoever asks, for any address. A second browser on
  another address got the owner's link and was signed in as the owner.
- Now: safe, because the copy started by the Lumisk app only answers this computer. `npm run dev` and `npm run fast` in a
  terminal open it to the whole Wi-Fi. A signed-in stranger could also reach the connected computer.
- Fix: only open Lumisk to this computer unless asked, and never show the link to anyone else or on a hosted copy.

**2. Demo admin account with a password written in the code** · 2.2 FAIL · Proven
- Evidence: `engine/app/seed.py`; `admin@demo.test` exists in the real data, is an admin, and has 18 saved sessions.
- Anyone who has the code and can reach Lumisk becomes admin.
- Fix: remove its admin rights and sessions; make a random password for new demo accounts; refuse demo sign-ins from outside.

### High
**3. An account can be prepared in advance by a stranger** · 2.3 FAIL · Proven
- Evidence: `engine/app/routes/signin.py` (`member_for_email`)
- A stranger signs up with someone's address and a password. When the real owner later signs in by Google or email link, the
  stranger's password and session keep working.
- Fix: when an address is proven for the first time that way, remove the old password and end the old sessions.

**4. A bad web page could steer your computer** · 8.2 FAIL · Seen in code
- Evidence: `engine/app/agent/pc.py` (`must_ask`)
- With full access, a typed request runs commands, deletes and writes files without asking, even right after Lumisk read a web
  page. The models are told to ignore instructions in pages, but that is not a guarantee. (By voice, commands and deleting ask.)
- Fix: after outside text was read in a task, running commands, deleting, overwriting and reading secret files ask first.

**5. Some people can't delete their account, and made pictures stay** · 12.3 FAIL · Proven / seen in code
- Evidence: `engine/app/routes/auth.py` (`delete_account`), `engine/app/uploads.py` (`remove_user_files`)
- Accounts made with Google or an email link have no password, and deletion asks for one (401). Pictures made by Lumisk are
  never deleted with the account. Uploaded files are deleted.
- Fix: let them confirm with a fresh email link or by typing their address; delete made pictures too.

**6. Picture package with known holes** · 9.1 FAIL · Proven (npm audit)
- `sharp` 0.34.5 (high). Also `postcss` inside Next.js (high, only used while building) and `katex` (low); those two need major
  upgrades. Python: `pillow` 13.0.0 (no fix out, affected part unused) and `wcmatch` 11.2 (moderate).
- Lumisk only opens its own pictures with `sharp`, so the real risk is small. Fix: update `sharp`. This is a download.

### Medium
**7. Limits can be dodged on your own server** · 6.1 FAIL · Seen in code
- `src/app/api/engine/[...path]/route.ts` (`clientIp`) believes the visitor's own `x-real-ip` header. Vercel should replace that header;
  a copy run any other way doesn't. Fix: believe it only on Vercel or behind a proxy that you name.

**8. No record of important events** · 10.5 FAIL · Seen in code
- Failed logins, admin changes, new computers and deleted accounts are not logged. Fix: log them without personal details.

**9. An online copy can start in test mode** · 10.2 FAIL · Seen in code
- `engine/app/config.py`: if `APP_ENV` is forgotten online, test shortcuts stay on (see 1). Fix: online always means production.

**10. Refunded or disputed plans keep their benefits** · 7.3 FAIL · Seen in code
- `engine/app/routes/billing.py`: you only get an alert. Credit packs are handled. Fix: a full refund or dispute ends the plan
  and takes back unused credits.

**11. Engine packages have no fixed versions** · 9.2 FAIL · Seen in code
- `engine/requirements.txt` says "this or newer". Fix: write down today's exact versions.

**12. Robot check at sign-up is off** · 6.3 FAIL · Needs you
- Built, but needs two free Cloudflare Turnstile keys.

**13. Legal pages have no contact address** · 12.1 FAIL · Needs you
- `NEXT_PUBLIC_SUPPORT_EMAIL` is empty and the pages still say "template".

### Low
**14. Sign-in can end on another website** · 2.7 and 5.5 FAIL · Proven. A `next` address with a hidden tab or backslash passes the check.
**15. Another local site can press some buttons** · 6.5 FAIL · Proven for the pairing code (it can't read the answer). Fix: check where requests come from.
**16. Made pictures open for anyone with the exact link** · 4.3 FAIL · Seen in code. Names are random (128 bits). Uploads are private.
**17. Settings, Status and Scheduled keep asking in hidden tabs** · 11.1 FAIL · Seen in code.
**18. Page rules don't limit scripts** · 10.1 FAIL · Report only, as the PDF says. The other headers are set.
**19. Sign-up tells whether an address has an account** · 2.3 FAIL · Proven. Limited to 5 tries an hour.
**20. Two unused files** · 11.3 FAIL · `src/components/fx/CursorGlow.tsx`, `src/components/fx/Particles.tsx`.

## Can't verify
- 4.4 Is the online database closed to the internet? Neon manages that; look in its dashboard before launch.

## Passed
1.1, 1.2 (no Git history yet; `.env` is ignored but syncs to OneDrive), 1.3, 1.4 · 2.1, 2.4, 2.5, 2.6 · 3.1, 3.2, 3.3, 3.4, 3.6 ·
4.1, 4.2 · 5.1, 5.2, 5.3, 5.4, 5.6 · 6.2, 6.4, 6.6 · 7.1, 7.2, 7.4 (test key only), 7.5, 7.6 · 8.1, 8.3, 8.4, 8.5 · 9.3, 9.4 ·
10.3, 10.4 · 11.2 · 12.2

**Routes checked for 2.1, 3.1 and 3.3:** every route in addons, admin, agent, auth, billing, chat, conversations, devices, engine_info,
files, launch, media, plugins, projects, routines, signin, telemetry and voice. Open without sign-in on purpose: health, status,
models, stats, plans, route-preview, shared chats, made pictures, sign-in routes, Stripe's webhook (signed), pairing (one-time code),
the Link script and browser error reports.

## Do this on your live app
Nothing is live yet. Before launch: `APP_ENV=production`, no demo accounts, your own address in `ADMIN_EMAILS`.
