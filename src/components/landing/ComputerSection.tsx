import { Check } from "lucide-react";
import { SectionHeading } from "../fx/Reveal";

const POINTS = [
  { title: "Nothing happens before you say yes", text: "You connect your computer once, on its own screen. Until then Lumisk can't touch it." },
  { title: "Risky steps can ask first", text: "Turn on Ask first and every delete, command or app waits for your Allow. You can pause or remove the computer at any time." },
  { title: "You watch it work", text: "Each step shows up in the chat as it happens, and Stop ends the job." },
];

const STEPS = ["Opened Downloads and read the 14 bills", "Made a folder called Bills 2026", "Moved the bills into it", "Wrote bills.csv with the shop, date and amount"];

export function ComputerSection() {
  return (
    <section id="computer" className="scroll-mt-24 border-t border-white/[0.07] py-20 sm:py-28">
      <div className="mx-auto max-w-6xl px-5">
        <SectionHeading
          eyebrow="On your computer"
          title="It doesn't just tell you how. It does it."
          sub="Connect your Windows computer and ask in your own words. Lumisk can open apps and websites, sort files, fill things in and run the boring parts for you."
        />
        <div className="mt-12 grid items-start gap-12 lg:grid-cols-[minmax(0,6fr)_minmax(0,5fr)] lg:gap-16">
          <figure>
            <div className="rounded-xl border border-white/[0.1] bg-ink-850 p-5 sm:p-6">
              <p className="text-sm text-white/50">You</p>
              <p className="mt-1 text-white/90">put all the bills from my downloads in one folder and make a list of what i spent</p>
              <ul className="mt-6 space-y-3 border-t border-white/[0.08] pt-5">
                {STEPS.map((step) => (
                  <li key={step} className="flex items-start gap-2.5 text-white/80">
                    <Check className="mt-1 size-4 shrink-0 text-mint" aria-hidden />
                    {step}
                  </li>
                ))}
              </ul>
            </div>
            <figcaption className="mt-3 text-xs text-white/50">An example of a job. Needs a free account, Windows and Node.js 18 or newer.</figcaption>
          </figure>
          <dl className="space-y-7">
            {POINTS.map((p) => (
              <div key={p.title}>
                <dt className="font-medium text-white">{p.title}</dt>
                <dd className="mt-1 leading-relaxed text-white/65">{p.text}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    </section>
  );
}
