"use client";
import { motion } from "framer-motion";
import { cn } from "@/lib/format";

/** Fades content up when it scrolls into view (once). Respects reduced motion via globals.css. */
export function Reveal({
  children,
  delay = 0,
  className,
  y = 24,
}: {
  children: React.ReactNode;
  delay?: number;
  className?: string;
  y?: number;
}) {
  return (
    <motion.div
      className={cn(className)}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-80px" }}
      transition={{ duration: 0.6, delay, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.div>
  );
}

export function SectionHeading({
  eyebrow,
  title,
  sub,
  className,
}: {
  eyebrow: string;
  title: React.ReactNode;
  sub?: React.ReactNode;
  className?: string;
}) {
  return (
    <Reveal className={cn("max-w-2xl", className)}>
      <p className="mb-3 text-sm font-medium text-accent">{eyebrow}</p>
      <h2 className="text-balance font-display text-3xl font-medium tracking-tight text-white sm:text-4xl md:text-[2.75rem] md:leading-[1.1]">{title}</h2>
      {sub && <p className="mt-4 text-base leading-relaxed text-white/65 sm:text-lg">{sub}</p>}
    </Reveal>
  );
}
