import Image from "next/image";
import made from "./made/jaipur-paws.webp";

/** The product is the picture (DESIGN.md): a real request, and the page Lumisk built from it, untouched. */
export function HeroShowcase() {
  return (
    <figure className="hero-showcase">
      <p className="ml-auto w-fit max-w-[22rem] rounded-2xl rounded-br-md border border-white/[0.08] bg-ink-850 px-4 py-3 text-[0.95rem] leading-relaxed text-white/90">
        make me a website for my dog grooming shop in jaipur, people should be able to see prices and book
      </p>
      <div className="mt-4 overflow-hidden rounded-xl border border-white/[0.12] bg-ink-900 shadow-[0_18px_50px_-24px_rgb(31_30_27/0.35)]">
        <div className="flex items-center gap-1.5 border-b border-white/[0.08] px-3.5 py-2.5" aria-hidden>
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="ml-3 text-xs text-white/50">Preview</span>
        </div>
        <Image
          src={made}
          alt="The website Lumisk built: a bold page for Jaipur Paws with the headline The Pink City's Freshest Pups, a photo of a fluffy dog, and buttons to book or see the menu"
          priority
          unoptimized
          className="h-auto w-full"
        />
      </div>
      <figcaption className="mt-3 text-xs leading-relaxed text-white/50">
        Built by Lumisk from that one message, shown as it came out. Photo: rawpixel, CC0.
      </figcaption>
    </figure>
  );
}
