import { Check } from "lucide-react";
import { Reveal, SectionHeading } from "../fx/Reveal";

const STEPS = [
  { title: "Reads the request", text: "Chat, code, website, research or image, and how hard it is. Short questions go straight through." },
  { title: "Uses exact tools", text: "Sums, letter counts and dates are calculated, never guessed. Links are opened and read." },
  { title: "Picks the model", text: "Every connected model is scored on quality, reliability, measured speed and cost for this kind of job." },
  { title: "Keeps it moving", text: "If the model goes quiet, a second one starts in parallel. The first to answer wins." },
  { title: "Checks hard answers", text: "A different model looks for mistakes. If it finds one, the strongest model settles it and corrects the answer." },
];

/** An example of the receipt under an answer, with the same parts the chat shows. */
const RECEIPT: [string, string][] = [
  ["Understood as", "Maths, hard"],
  ["Tool used", "Calculator"],
  ["Answered by", "The best model for the job"],
  ["Checked by", "A different model"],
];

export function HowItWorks() {
  return (
    <section id="how" className="relative scroll-mt-24 py-20 sm:py-28">
      <div className="mx-auto max-w-6xl px-5">
        <SectionHeading
          eyebrow="How it works"
          title="Not one model. The right one, every time."
          sub="You write one message. This is what happens before the answer reaches you."
        />

        <div className="mt-12 grid gap-12 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] lg:gap-16">
          <ol className="border-t border-white/[0.1]">
            {STEPS.map((step, i) => (
              <li key={step.title} className="grid grid-cols-[2.5rem_1fr] gap-x-3 border-b border-white/[0.1] py-5 sm:grid-cols-[3.5rem_13rem_1fr]">
                <span className="font-display text-2xl leading-7 text-accent">{i + 1}</span>
                <h3 className="font-medium leading-7 text-white">{step.title}</h3>
                <p className="col-start-2 mt-1 leading-relaxed text-white/65 sm:col-start-3 sm:mt-0.5">{step.text}</p>
              </li>
            ))}
          </ol>

          <Reveal className="lg:pt-2">
            <figure className="lg:sticky lg:top-28">
              <div className="rounded-xl border border-white/[0.1] bg-ink-850 p-5 sm:p-6">
                <p className="text-sm text-white/50">You</p>
                <p className="mt-1 text-white/90">Price went up 20%, then 20% off. Now it&apos;s ₹480. What was it before?</p>
                <p className="mt-5 text-sm text-white/50">Lumisk</p>
                <p className="mt-1 text-white/90">
                  It was <strong className="font-semibold text-white">₹500</strong>. Up 20% and then down 20% leaves 96% of the price, and 480 ÷ 0.96 = 500.
                </p>
                <dl className="mt-5 border-t border-white/[0.08] pt-4 text-sm">
                  {RECEIPT.map(([label, value]) => (
                    <div key={label} className="flex items-baseline justify-between gap-4 py-1">
                      <dt className="text-white/55">{label}</dt>
                      <dd className="text-right text-white/85">{value}</dd>
                    </div>
                  ))}
                </dl>
                <p className="mt-3 flex items-center gap-1.5 text-sm text-mint">
                  <Check className="size-4" /> Double-checked: looks correct
                </p>
              </div>
              <figcaption className="mt-3 text-xs text-white/50">An example. In the chat, the receipt names the real models, the time and the credits.</figcaption>
            </figure>
          </Reveal>
        </div>
      </div>
    </section>
  );
}
