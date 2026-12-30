import { Footer } from "./landing/Footer";
import { Navbar } from "./landing/Navbar";

/** Navbar + footer frame for content pages (pricing, docs, legal, status…). */
export function SiteShell({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return (
    <>
      <Navbar />
      <main id="main" className={wide ? "relative pt-28" : "relative mx-auto max-w-4xl px-5 pt-32 pb-24"}>
        {children}
      </main>
      <Footer />
    </>
  );
}
