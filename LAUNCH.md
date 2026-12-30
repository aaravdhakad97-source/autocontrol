# Launching Lumisk

What to do before real people use Lumisk and pay for it. Rules and prices below were read on the
providers' own pages on 24 December 2026. Check them again before you rely on them.

## 1. Two things to settle before you charge anyone

**Your AI keys.** Lumisk runs on free keys today. They suit you and testing, not paying customers.

| Service | What its terms say | What to do |
|---|---|---|
| OpenRouter | No "reselling API access to Models or otherwise developing a competing service" ([terms](https://openrouter.ai/terms)) | Ask them in writing if Lumisk is allowed. Leave it out of the paid version until they say yes. |
| Gemini, free tier | Google may use what people type to improve its products. Apps for people in the EEA, Switzerland and the UK need the paid tier. Apps must not be aimed at under-18s ([terms](https://ai.google.dev/gemini-api/terms)) | Turn on billing for the key, and make Lumisk 18+. |
| Every other provider | Not checked yet | Read the terms for "resale", "competing" and "commercial use". |

**Your hosting.** Vercel's free plan is only for "personal or non-commercial use"
([terms](https://vercel.com/legal/terms)). To charge people you need Pro, from $20 a month
([prices](https://vercel.com/pricing)).

## 2. Choose who handles the payments

| | Stripe | Dodo Payments |
|---|---|---|
| Can you join from India? | Invite only: you have to request one ([Stripe](https://support.stripe.com/questions/india-faq)) | Yes, also without a registered company. You need a PAN. Under 18, the account goes in a parent's or guardian's name ([Dodo](https://docs.dodopayments.com/miscellaneous/faq)) |
| Will they accept Lumisk? | They decide when they invite you | "SaaS & AI products" are welcome, but chatbot and AI content tools get an extra review ([rules](https://docs.dodopayments.com/miscellaneous/merchant-acceptance)) |
| Fees | On Stripe's price page | 4% + 15¢ in India, 1.5% more for foreign cards and 0.5% more for subscriptions. No monthly fee ([prices](https://dodopayments.com/pricing)) |
| UPI | Yes, in rupees, also for monthly plans ([Stripe](https://docs.stripe.com/payments/upi)) | Yes, in rupees, also for monthly plans ([Dodo](https://docs.dodopayments.com/features/payment-methods/india)) |
| Does Lumisk support it? | **Yes, built and tested against simulated payments** | **Not yet.** It has to be added first |

**Suggestion:** if you're in India, request a Stripe invite and apply to Dodo at the same time. Tell Dodo exactly
what Lumisk does: a chat app that uses other companies' AI models and sells monthly credits. Use whichever accepts you.

## 3. Set up Stripe (when you have an account)

Do all of this in Stripe's **test mode** first. No real money moves.

1. In Stripe, open **Developers → API keys** and copy the secret key that starts with `sk_test_`.
2. Put it in `.env` as `STRIPE_SECRET_KEY=`. Never put it in `.env.example`, in a chat or in a screenshot.
3. Install the [Stripe CLI](https://docs.stripe.com/stripe-cli) and run this once, then restart Lumisk:

   ```powershell
   npm run stripe -- --setup
   ```

   It saves the signing secret in `.env`. After that Lumisk starts Stripe's helper by itself, in test mode only.
4. In Stripe's **customer portal** settings, choose what customers may do (cancel, change card) and save.
   Test mode and live mode have separate settings.
5. UPI works in test mode straight away: open `/pay` in Lumisk. Stripe shows a practice page, so no UPI app is needed.
   Before going live, turn on **UPI** in Stripe under **Settings → Payment methods**. Lumisk notices it by itself.
   Automatic UPI payments stop at ₹15,000 each, so the dearest yearly plans ask for a card.
6. Restart Lumisk. You don't need to create products in Stripe: Lumisk sends its own names and prices, from
   `engine/app/plans.py`.
7. Try everything once with Stripe's [test cards](https://docs.stripe.com/testing):
   * subscribe with `4242 4242 4242 4242`, then upgrade, then cancel
   * buy a credit pack, then refund it in Stripe
   * pay with `4000 0000 0000 0002`, which is always declined
8. Tick **Payments** in Admin → Launch.

**Going live.** Do this only after everything in section 4.

1. Use the live key (`sk_live_…`) in the online version's settings on Vercel, not on your laptop.
2. In Stripe, add a webhook to `https://YOUR-ADDRESS/api/engine/billing/webhook` with these events:

   ```text
   checkout.session.completed
   checkout.session.async_payment_succeeded
   invoice.paid
   invoice.payment_failed
   customer.subscription.created
   customer.subscription.updated
   customer.subscription.deleted
   charge.refunded
   charge.dispute.created
   ```

3. Put that webhook's own `whsec_` secret in the same settings.
4. Buy the smallest pack with your own card, check the credits arrive, and refund it.

While the online version is private, Stripe can't reach it, because it sits behind your Vercel sign-in. That's why
you test on the laptop.

## 4. What else needs work

**Must do before the public can use it**

- [ ] **Email sending** (`RESEND_API_KEY`, or your own mail server), and then `REQUIRE_EMAIL_VERIFICATION=true`. Without it
      anyone can sign up with someone else's address.
- [ ] **Password reset.** It isn't built. It needs email sending first.
- [ ] **Sign-up robot check** (Cloudflare Turnstile, two keys). It stops bots from using up your credits.
- [ ] **Your admin address** in `ADMIN_EMAILS`. Lumisk only trusts it after the address is confirmed.
- [ ] **Legal pages.** They're templates: add your name or business and a support address, and have a lawyer read them.
- [ ] **The age rule.** Lumisk's terms say "at least 13", but Google's terms don't allow Gemini in apps that under-18s are
      likely to use. Either raise Lumisk to 18+ or leave Gemini out.
- [ ] **Tax.** Ask an accountant what you must register for and charge.
- [ ] **Alerts and error reports:** check that a Telegram alert really arrives, and add `SENTRY_DSN`.
- [ ] **A database restore test:** restore the online database once, before you need it.

**Good to do soon**

- [ ] **Next.js 16.** The 6 open website package warnings are in `postcss` and `katex` (and packages that use them).
      They need bigger version jumps and a careful retest.
- [ ] **Python packages.** `wcmatch` has a fixed version. `pillow` has no fix yet, but Lumisk doesn't use the affected part.
- [ ] **A code sandbox** (`E2B_API_KEY`), so the terminal works online.
- [ ] **Scheduled tasks online.** They only run on the laptop today.
- [ ] **Computer control online: try it once.** It's built and tested with several engines side by side, but not yet on
      the real website. Lumisk Link can only reach a public site, so test it right after opening, with your own laptop.
- [ ] **An easier Lumisk Link for customers.** It needs Node.js on their computer. A signed installer would remove that step.
- [ ] **Shared team workspaces.** A Team seat only adds credits to one account today.

## 5. Changing Lumisk after it's published

Yes, you can change it at any time.

1. Change it on the laptop and check it there.
2. Upload it again. The new version replaces the old one.
3. If something breaks, you can go back to the previous version in Vercel.

Accounts, chats and credits live in the online database, so an upload doesn't erase them. A changed setting or key
on Vercel only takes effect after the next upload.
