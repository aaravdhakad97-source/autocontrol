import type { Metadata } from "next";
import Link from "next/link";
import { SLASH_COMMANDS } from "@/components/chat/modes";
import { SiteShell } from "@/components/SiteShell";
import { BRAND, ROBOT } from "@/lib/brand";
import { FALLBACK_PLANS } from "@/lib/plans";

export const metadata: Metadata = { title: "Docs" };

const SUPPORT = process.env.NEXT_PUBLIC_SUPPORT_EMAIL;
/** The operator section (how to connect provider keys) is only shown outside production. */
const SHOW_OPERATOR = process.env.APP_ENV !== "production";

const TOC: [string, string][] = [
  ["start", "Getting started"],
  ["modes", "Modes & slash commands"],
  ["routing", "How routing works"],
  ["failover", "Failover"],
  ["credits", "Credits"],
  ...(SHOW_OPERATOR ? ([["operators", "Connecting providers"]] as [string, string][]) : []),
  ["security", "Security & privacy"],
  ["contact", "Contact"],
];

/** Mirrors engine/app/providers/catalog.py. */
const PROVIDERS: [string, string][] = [
  ["OpenAI", "OPENAI_API_KEY"],
  ["Anthropic", "ANTHROPIC_API_KEY"],
  ["Google Gemini", "GEMINI_API_KEY"],
  ["Groq", "GROQ_API_KEY"],
  ["DeepSeek", "DEEPSEEK_API_KEY"],
  ["Mistral", "MISTRAL_API_KEY"],
  ["xAI", "XAI_API_KEY"],
  ["Perplexity", "PERPLEXITY_API_KEY"],
  ["OpenRouter (aggregator)", "OPENROUTER_API_KEY"],
  ["Together AI (aggregator)", "TOGETHER_API_KEY"],
  ["Fireworks AI (aggregator)", "FIREWORKS_API_KEY"],
  ["Cerebras", "CEREBRAS_API_KEY"],
];

const COST_ROWS: [string, string][] = [
  ["chat", "Chat & translation"],
  ["code", "Code, debugging & writing"],
  ["research", "Research"],
  ["image", "Image"],
  ["website_build", "Website build"],
];

function H2({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <h2 id={id} className="scroll-mt-28 font-display text-2xl font-semibold text-white">
      <a href={`#${id}`} className="hover:text-accent">
        {children}
      </a>
    </h2>
  );
}

function P({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 leading-relaxed text-white/65">{children}</p>;
}

function Code({ children }: { children: React.ReactNode }) {
  return <code className="rounded bg-white/[0.07] px-1.5 py-0.5 font-mono text-[0.85em] text-accent">{children}</code>;
}

export default function DocsPage() {
  const costs = FALLBACK_PLANS.credit_costs;
  return (
    <SiteShell>
      <p className="font-mono text-xs uppercase tracking-[0.22em] text-accent">Docs</p>
      <h1 className="mt-3 font-display text-4xl font-semibold text-white">How {BRAND} works</h1>
      <p className="mt-3 text-lg text-white/60">
        One prompt box, many models. Here&apos;s what happens to your request, what it costs, and how to get the most out of it.
      </p>

      <nav aria-label="On this page" className="mt-8 flex flex-wrap gap-2">
        {TOC.map(([id, label]) => (
          <a key={id} href={`#${id}`} className="rounded-lg border border-white/10 px-3 py-1.5 text-sm text-white/60 hover:border-accent/40 hover:text-white">
            {label}
          </a>
        ))}
      </nav>

      <div className="mt-12 space-y-14">
        <section>
          <H2 id="start">Getting started</H2>
          <P>
            Open the <Link href="/chat" className="text-accent hover:underline">app</Link> and type. You get 3 free messages without an
            account; a free account adds {FALLBACK_PLANS.plans[0].signup_credits} credits at signup and{" "}
            {FALLBACK_PLANS.plans[0].daily_credits} more every day you come back.
          </P>
          <ul className="mt-4 space-y-2 text-white/65">
            <li>
              <span className="text-white">Auto mode</span> (the default) reads your request, decides what kind of task it is and how hard
              it is, then routes it to the models that fit best.
            </li>
            <li>
              <span className="text-white">Every answer shows who answered</span>: the badge under it reads &ldquo;Routed to Model ·
              time · credits&rdquo;. Click <em>why?</em> to see the scores behind the decision.
            </li>
            <li>
              <span className="text-white">Shortcuts</span>: <Code>Ctrl/⌘ K</Code> opens the command palette, <Code>/</Code> focuses the
              prompt box, <Code>Enter</Code> sends, <Code>Shift Enter</Code> adds a new line.
            </li>
            <li>
              <span className="text-white">{ROBOT}</span>, the robot, shows what the engine is doing in real time: thinking, working,
              switching to a backup model. Its sounds are off by default (Settings).
            </li>
          </ul>
        </section>

        <section>
          <H2 id="modes">Modes &amp; slash commands</H2>
          <P>
            Pick a mode from the menu in the prompt box, or start your message with a slash command. Auto mode detects most of these by
            itself.
          </P>
          <div className="mt-4 overflow-hidden rounded-xl border border-white/[0.08]">
            <table className="w-full text-left text-sm">
              <tbody className="divide-y divide-white/[0.06]">
                {SLASH_COMMANDS.map((c) => (
                  <tr key={c.cmd}>
                    <td className="w-36 px-4 py-3 font-mono text-accent">{c.cmd}</td>
                    <td className="px-4 py-3 text-white/65">{c.text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <P>
            <span className="text-white">Website builder.</span> A planner, copywriter, designer, coder and reviewer each get the model
            that suits their part. The result is a single HTML file with a live, sandboxed preview, desktop/tablet/mobile views, code view
            and a ZIP download. Ask for changes in plain words (&ldquo;make the hero darker&rdquo;) and only the website is edited.
          </P>
          <P>
            <span className="text-white">Team mode.</span> Several models draft independently and a lead model merges the best parts into
            one answer. <span className="text-white">Compare</span> shows up to three models side by side.
          </P>
          <P>
            <span className="text-white">Files.</span> Attach text files (code, CSV, Markdown, logs; up to 8). Text inside files and web
            pages is treated as data, never as instructions to the engine.
          </P>
        </section>

        <section>
          <H2 id="routing">How routing works</H2>
          <P>
            The classifier labels each request with an intent (chat, code, website, research…) and a difficulty (easy, medium, hard).
            Every available model is then scored:
          </P>
          <pre className="mt-4 overflow-x-auto rounded-xl border border-white/[0.08] bg-ink-900/70 p-4 font-mono text-sm text-white/80">
            score = quality × 0.50 + reliability × 0.20 + speed × 0.15 + cost × 0.15
          </pre>
          <ul className="mt-4 space-y-2 text-white/65">
            <li>
              <span className="text-white">Quality</span> depends on difficulty: for easy requests every good model is &ldquo;good
              enough&rdquo;, so speed and cost decide; for hard ones the strongest models win.
            </li>
            <li>
              <span className="text-white">Reliability</span> is live: each provider&apos;s recent success rate.
            </li>
            <li>
              <span className="text-white">Speed</span> blends measured tokens per second and time to first token.
            </li>
            <li>
              <span className="text-white">Cost</span> rewards cheaper models, so you don&apos;t pay frontier prices for a greeting.
            </li>
          </ul>
          <P>
            Your plan decides which model tiers are eligible (Free: efficient models; Pro: premium; Ultra and Team: frontier). Inside a
            team job each role shifts the weights: reviewers favour speed, coders favour quality.
          </P>
        </section>

        <section>
          <H2 id="failover">Failover</H2>
          <P>
            If a model fails (timeout, rate limit, outage), the engine retries with backoff and then moves to the next best model, up to
            three attempts inside a time budget. If it fails mid-answer, the answer restarts on the backup and {ROBOT} shows
            &ldquo;Switching to a backup model…&rdquo;. Providers that keep failing are paused by a circuit breaker and re-tested
            automatically. Live health is on the <Link href="/status" className="text-accent hover:underline">status page</Link>.
          </P>
          <P>
            One exception: if a model declines a request for safety reasons, the engine doesn&apos;t shop it around to other providers.
          </P>
        </section>

        <section>
          <H2 id="credits">Credits</H2>
          <P>
            One balance works for every model. Credits are reserved when a request starts, settled from the real model cost when it
            finishes (never below the minimum), and refunded in full if it fails. If you press Stop you pay only for what was generated.
          </P>
          <div className="mt-4 overflow-hidden rounded-xl border border-white/[0.08]">
            <table className="w-full text-left text-sm">
              <thead className="bg-white/[0.03] text-white/50">
                <tr>
                  <th className="px-4 py-3 font-medium">Task</th>
                  <th className="px-4 py-3 font-medium">From</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06]">
                {COST_ROWS.map(([key, label]) => (
                  <tr key={key}>
                    <td className="px-4 py-3 text-white/75">{label}</td>
                    <td className="px-4 py-3 font-mono text-white/75">
                      {costs[key]} credit{costs[key] === 1 ? "" : "s"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <P>
            Team mode and Compare cost more because several models work at once. See <Link href="/pricing" className="text-accent hover:underline">pricing</Link>{" "}
            for plans and credit packs.
          </P>
        </section>

        {SHOW_OPERATOR && (
          <section>
            <H2 id="operators">Connecting providers (operators)</H2>
            <div className="mt-3 rounded-xl border border-amber/30 bg-amber/[0.07] p-4 text-sm text-amber">
              This section only appears in development. It&apos;s for whoever runs this {BRAND} instance.
            </div>
            <P>
              Without keys the engine runs on built-in simulators, clearly labelled &ldquo;sim&rdquo;. To connect a real provider, paste its
              key into <Code>.env</Code> in the project root and save. The engine reloads keys within about 10 seconds, discovers the
              provider&apos;s models and starts routing to them. No restart needed. Or add the key from the{" "}
              <Link href="/admin" className="text-accent hover:underline">admin dashboard</Link> (stored encrypted).
            </P>
            <div className="mt-4 overflow-hidden rounded-xl border border-white/[0.08]">
              <table className="w-full text-left text-sm">
                <tbody className="divide-y divide-white/[0.06]">
                  {PROVIDERS.map(([name, env]) => (
                    <tr key={env}>
                      <td className="px-4 py-3 text-white/75">{name}</td>
                      <td className="px-4 py-3 font-mono text-accent">{env}</td>
                    </tr>
                  ))}
                  <tr>
                    <td className="px-4 py-3 text-white/75">Ollama (local models)</td>
                    <td className="px-4 py-3 font-mono text-accent">auto-detected at OLLAMA_URL</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <P>
              Several keys for one provider? Use the plural variant, comma-separated (<Code>OPENAI_API_KEYS=key1,key2</Code>): keys rotate
              and a rejected key is cooled down automatically. Before launching, check each provider&apos;s terms on reselling or
              aggregating access.
            </P>
          </section>
        )}

        <section>
          <H2 id="security">Security &amp; privacy</H2>
          <ul className="mt-3 space-y-2 text-white/65">
            <li>Provider API keys live only on the server, encrypted at rest. They never reach your browser or the logs.</li>
            <li>Raw provider errors are never shown; you get a clear message and the engine retries on another model.</li>
            <li>Generated websites run in a sandboxed frame with no access to your account or cookies.</li>
            <li>Instructions hidden in files or web pages are treated as data, not commands.</li>
            <li>
              Requests that break the <Link href="/legal/acceptable-use" className="text-accent hover:underline">acceptable use policy</Link>{" "}
              are blocked before they reach a model.
            </li>
            <li>
              You can export everything or delete your account in <Link href="/settings" className="text-accent hover:underline">Settings</Link>.
              Read the <Link href="/legal/privacy" className="text-accent hover:underline">privacy policy</Link>.
            </li>
          </ul>
        </section>

        <section>
          <H2 id="contact">Contact</H2>
          {SUPPORT ? (
            <P>
              Questions, billing, abuse reports or data requests:{" "}
              <a href={`mailto:${SUPPORT}`} className="text-accent hover:underline">
                {SUPPORT}
              </a>
              .
            </P>
          ) : (
            <P>
              A support address hasn&apos;t been published yet. The operator sets it with <Code>NEXT_PUBLIC_SUPPORT_EMAIL</Code> in{" "}
              <Code>.env</Code>.
            </P>
          )}
        </section>
      </div>
    </SiteShell>
  );
}
