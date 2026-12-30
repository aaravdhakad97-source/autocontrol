"use client";
/**
 * The robot mascot, drawn in SVG and animated with Framer Motion.
 *
 * States map 1:1 to real engine events (see ThinkingPanel / HeroDemo):
 *   idle, walk, listen (user typing), think (routing), work (tokens streaming, holo keyboard),
 *   switch (failover: plug swap), success, error, lowbattery / empty (credits), sleep / wake,
 *   wave, jump, spin, dance (Konami code).
 *
 * Cheap to run: eyes follow the cursor through motion values (no React re-render per move),
 * pointer tracking pauses while the tab is hidden, and every loop is skipped for
 * prefers-reduced-motion. Rive can replace this later without changing the state API.
 */
import { motion, useMotionValue, useReducedMotion, useSpring, type TargetAndTransition } from "framer-motion";
import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { cn } from "@/lib/format";

export type RobotState =
  | "idle"
  | "sleep"
  | "wake"
  | "walk"
  | "listen"
  | "think"
  | "work"
  | "switch"
  | "success"
  | "error"
  | "lowbattery"
  | "empty"
  | "wave"
  | "jump"
  | "spin"
  | "dance";

const ACCENT: Record<RobotState, string> = {
  idle: "#e9b44c",
  sleep: "#8a877e",
  wake: "#e9b44c",
  walk: "#e9b44c",
  listen: "#f2c66e",
  think: "#f2c66e",
  work: "#e9b44c",
  switch: "#e9b44c",
  success: "#5dbb8a",
  error: "#ef6461",
  lowbattery: "#f0883e",
  empty: "#ef6461",
  wave: "#e9b44c",
  jump: "#e9b44c",
  spin: "#f2c66e",
  dance: "#f2c66e",
};

const loop = (duration: number) => ({ duration, repeat: Infinity, ease: "easeInOut" as const });

const BODY: Record<RobotState, TargetAndTransition> = {
  idle: { y: [0, -3, 0], x: 0, rotate: 0, scale: 1, transition: loop(3) },
  walk: { y: [0, -2.5, 0], x: 0, rotate: 0, scale: 1, transition: loop(0.42) },
  listen: { y: [0, -2, 0], x: 0, rotate: -5, scale: 1, transition: loop(1.6) },
  think: { y: 0, x: 0, rotate: [-3, 3, -3], scale: 1, transition: loop(2.4) },
  work: { y: [0, -1.2, 0], x: 0, rotate: 0, scale: 1, transition: loop(0.28) },
  switch: { x: [-1.5, 1.5, -1.5], y: 0, rotate: 0, scale: 1, transition: loop(0.18) },
  success: { y: [0, -16, 0, -6, 0], x: 0, rotate: 0, scale: [1, 1.06, 1], transition: { duration: 0.9, ease: "easeOut" } },
  error: { x: [0, -5, 5, -4, 4, -2, 0], y: 0, rotate: 0, scale: 1, transition: { duration: 0.6 } },
  lowbattery: { y: [0, 1.5, 0], x: 0, rotate: 4, scale: 1, transition: loop(3.5) },
  empty: { y: 3, x: 0, rotate: 8, scale: 0.98, transition: { duration: 0.8 } },
  sleep: { y: [2, 3.5, 2], x: 0, rotate: 7, scale: 1, transition: loop(3.2) },
  wake: { y: [3, -8, 0], x: 0, rotate: [7, -4, 0], scale: [1, 1.05, 1], transition: { duration: 0.7, ease: "easeOut" } },
  wave: { y: [0, -2, 0], x: 0, rotate: 0, scale: 1, transition: loop(1.2) },
  jump: { y: [0, 6, -34, 0, -4, 0], x: 0, rotate: 0, scale: [1, 0.94, 1.04, 1], transition: { duration: 0.75, ease: "easeOut" } },
  spin: { rotate: [0, 360], y: [0, -10, 0], x: 0, scale: 1, transition: { duration: 0.8, ease: "easeInOut" } },
  dance: { rotate: [-10, 10, -10], y: [0, -6, 0, -6, 0], x: 0, scale: 1, transition: loop(0.6) },
};

const RIGHT_ARM: Partial<Record<RobotState, TargetAndTransition>> = {
  wave: { rotate: [-150, -110, -150], transition: loop(0.5) },
  success: { rotate: [0, -140, -140, 0], transition: { duration: 1.1 } },
  dance: { rotate: [-120, -40, -120], transition: loop(0.6) },
  work: { rotate: [-35, -25, -35], transition: loop(0.2) },
  switch: { rotate: -60, transition: { duration: 0.2 } },
  think: { rotate: -125, transition: { duration: 0.4 } },
};
const LEFT_ARM: Partial<Record<RobotState, TargetAndTransition>> = {
  dance: { rotate: [40, 120, 40], transition: loop(0.6) },
  work: { rotate: [30, 22, 30], transition: { ...loop(0.2), delay: 0.1 } },
  success: { rotate: [0, 140, 140, 0], transition: { duration: 1.1 } },
  jump: { rotate: [0, 60, 0], transition: { duration: 0.75 } },
};

function usePointerLook(ref: RefObject<SVGSVGElement | null>, enabled: boolean) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const sx = useSpring(x, { stiffness: 210, damping: 20, mass: 0.6 });
  const sy = useSpring(y, { stiffness: 210, damping: 20, mass: 0.6 });

  useEffect(() => {
    if (!enabled) {
      x.set(0);
      y.set(0);
      return;
    }
    let frame = 0;
    let last: { x: number; y: number } | null = null;
    const update = () => {
      frame = 0;
      const el = ref.current;
      if (!el || !last) return;
      const rect = el.getBoundingClientRect();
      const dx = last.x - (rect.left + rect.width / 2);
      const dy = last.y - (rect.top + rect.height * 0.36);
      const dist = Math.hypot(dx, dy) || 1;
      const reach = Math.min(1, dist / 260);
      x.set((dx / dist) * 3.4 * reach);
      y.set((dy / dist) * 2.6 * reach);
    };
    const onMove = (event: PointerEvent) => {
      last = { x: event.clientX, y: event.clientY };
      if (!frame && document.visibilityState === "visible") frame = requestAnimationFrame(update);
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [enabled, ref, x, y]);

  return { x: sx, y: sy };
}

const KEYS = (() => {
  const keys: { x: number; y: number }[] = [];
  const rows = [
    { y: 129.5, from: 26, to: 92 },
    { y: 134, from: 22, to: 96 },
    { y: 138.5, from: 18, to: 100 },
  ];
  for (const row of rows) for (let x = row.from; x <= row.to; x += 8) keys.push({ x, y: row.y });
  return keys;
})();

export interface RobotProps {
  state?: RobotState;
  size?: number;
  /** Eyes follow the cursor. */
  look?: boolean;
  /** 0..1 shows a battery on the chest (credits). */
  battery?: number;
  /** Change to replay one-shot animations (jump, spin, success…) in the same state. */
  nonce?: number;
  /** Mirror horizontally (walking left). */
  flip?: boolean;
  className?: string;
  label?: string;
  onClick?: () => void;
}

export function Robot({ state = "idle", size = 120, look = true, battery, nonce = 0, flip = false, className, label, onClick }: RobotProps) {
  const reduced = useReducedMotion() ?? false;
  const svgRef = useRef<SVGSVGElement>(null);
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const eyesOn = look && !reduced && !["sleep", "empty", "spin", "error"].includes(state);
  const eye = usePointerLook(svgRef, eyesOn);
  const [blink, setBlink] = useState(false);
  const accent = ACCENT[state];

  useEffect(() => {
    if (reduced || state === "sleep" || state === "empty") return;
    let t1 = 0;
    let t2 = 0;
    const schedule = () => {
      t1 = window.setTimeout(() => {
        setBlink(true);
        t2 = window.setTimeout(() => {
          setBlink(false);
          schedule();
        }, 120);
      }, 2200 + Math.random() * 3800);
    };
    schedule();
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [reduced, state]);

  const level = battery ?? (state === "empty" ? 0 : state === "lowbattery" ? 0.15 : undefined);
  const levelColor = level === undefined ? accent : level < 0.2 ? "#ef6461" : level < 0.5 ? "#f0883e" : "#5dbb8a";
  const happy = state === "success" || state === "dance" || state === "wave" || state === "wake";
  const sleepy = state === "sleep" || state === "empty";
  const eyeScale = blink ? 0.12 : state === "lowbattery" ? 0.5 : state === "think" ? 0.82 : state === "switch" || state === "listen" ? 1.12 : 1;
  const walking = state === "walk";
  const body = reduced ? { y: 0, x: 0, rotate: 0, scale: 1 } : BODY[state];

  return (
    <svg
      ref={svgRef}
      viewBox="0 0 120 150"
      width={size}
      height={size * 1.25}
      className={cn("overflow-visible select-none", onClick && "cursor-pointer", className)}
      role="img"
      aria-label={label ?? `Robot assistant (${state})`}
      onClick={onClick}
      style={flip ? { transform: "scaleX(-1)" } : undefined}
    >
      <defs>
        <linearGradient id={`${uid}-shell`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#2e2d2a" />
          <stop offset="1" stopColor="#1c1b19" />
        </linearGradient>
        <linearGradient id={`${uid}-rim`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#d6d3cb" />
          <stop offset="0.55" stopColor="#d6d3cb" />
          <stop offset="1" stopColor="#a9a69e" />
        </linearGradient>
        <radialGradient id={`${uid}-screen`} cx="0.5" cy="0.35" r="0.8">
          <stop offset="0" stopColor="#161615" />
          <stop offset="1" stopColor="#0b0b0a" />
        </radialGradient>
        <filter id={`${uid}-glow`} x="-50%" y="-50%" width="200%" height="200%">
          <feGaussianBlur stdDeviation="2.2" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>

      {/* ground shadow */}
      <motion.ellipse
        cx={60}
        cy={145}
        rx={26}
        ry={3.6}
        fill="#000"
        opacity={0.35}
        // squash the shadow with a transform: animating the rx attribute itself makes
        // framer-motion write rx="undefined" for a frame
        animate={reduced ? undefined : { scaleX: state === "jump" ? [1, 1.15, 0.62, 1] : 1 }}
        transition={{ duration: 0.75 }}
      />

      <motion.g key={nonce} animate={body} style={{ originX: 0.5, originY: 1 }}>
        {/* legs */}
        <motion.rect
          x={44}
          y={118}
          width={11}
          height={14}
          rx={5}
          fill="#262522"
          stroke="#5e5c56"
          strokeWidth={1}
          animate={walking && !reduced ? { y: [0, -3, 0, 0], rotate: [0, -10, 0, 0] } : { y: 0, rotate: 0 }}
          transition={walking ? { duration: 0.42, repeat: Infinity } : { duration: 0.2 }}
          style={{ originX: 0.5, originY: 0 }}
        />
        <motion.rect
          x={65}
          y={118}
          width={11}
          height={14}
          rx={5}
          fill="#262522"
          stroke="#5e5c56"
          strokeWidth={1}
          animate={walking && !reduced ? { y: [0, 0, -3, 0], rotate: [0, 0, 10, 0] } : { y: 0, rotate: 0 }}
          transition={walking ? { duration: 0.42, repeat: Infinity } : { duration: 0.2 }}
          style={{ originX: 0.5, originY: 0 }}
        />

        {/* arms */}
        <motion.rect
          x={26}
          y={89}
          width={9}
          height={25}
          rx={4.5}
          fill={`url(#${uid}-shell)`}
          stroke="#5e5c56"
          strokeWidth={1}
          animate={reduced ? { rotate: 0 } : LEFT_ARM[state] ?? { rotate: walking ? [8, -8, 8] : 0, transition: walking ? loop(0.42) : { duration: 0.3 } }}
          style={{ originX: 0.5, originY: 0.08 }}
        />
        <motion.rect
          x={85}
          y={89}
          width={9}
          height={25}
          rx={4.5}
          fill={`url(#${uid}-shell)`}
          stroke="#5e5c56"
          strokeWidth={1}
          animate={reduced ? { rotate: 0 } : RIGHT_ARM[state] ?? { rotate: walking ? [-8, 8, -8] : 0, transition: walking ? loop(0.42) : { duration: 0.3 } }}
          style={{ originX: 0.5, originY: 0.08 }}
        />

        {/* body */}
        <rect x={36} y={84} width={48} height={36} rx={15} fill={`url(#${uid}-shell)`} stroke={`url(#${uid}-rim)`} strokeWidth={1.4} />
        <rect x={52} y={79} width={16} height={7} rx={3} fill="#262522" />
        {level !== undefined ? (
          <g>
            <rect x={51} y={97} width={16} height={9} rx={2} fill="#0e0e0d" stroke="#a9a69e" strokeWidth={1.1} />
            <rect x={67.4} y={99.5} width={2.2} height={4} rx={0.8} fill="#a9a69e" />
            <motion.rect
              x={52.4}
              y={98.4}
              height={6.2}
              rx={1}
              width={Math.max(0.8, 13.2 * Math.min(1, Math.max(0, level)))}
              fill={levelColor}
              animate={level < 0.2 && !reduced ? { opacity: [1, 0.25, 1] } : { opacity: 1 }}
              transition={level < 0.2 ? { duration: 1, repeat: Infinity } : { duration: 0.2 }}
            />
          </g>
        ) : (
          <motion.circle
            cx={60}
            cy={101.5}
            r={4}
            fill={accent}
            filter={`url(#${uid}-glow)`}
            animate={reduced ? undefined : { opacity: [0.45, 1, 0.45] }}
            transition={loop(state === "think" || state === "work" ? 0.8 : 2.2)}
          />
        )}

        {/* antenna */}
        <line x1={60} y1={26} x2={60} y2={13} stroke="#5e5c56" strokeWidth={2.4} strokeLinecap="round" />
        <motion.circle
          cx={60}
          cy={10}
          r={5}
          fill={accent}
          filter={`url(#${uid}-glow)`}
          animate={reduced ? undefined : { scale: state === "think" || state === "listen" ? [1, 1.35, 1] : [1, 1.08, 1] }}
          transition={loop(state === "think" ? 0.7 : 2)}
        />

        {/* head */}
        <rect x={18} y={44} width={7} height={16} rx={3.5} fill={accent} opacity={0.75} />
        <rect x={95} y={44} width={7} height={16} rx={3.5} fill={accent} opacity={0.75} />
        <rect x={24} y={24} width={72} height={56} rx={22} fill={`url(#${uid}-shell)`} stroke={`url(#${uid}-rim)`} strokeWidth={1.6} />
        <rect x={32} y={34} width={56} height={37} rx={14} fill={`url(#${uid}-screen)`} />
        <ellipse cx={46} cy={38.5} rx={9} ry={2.2} fill="#fff" opacity={0.07} />

        {/* face */}
        <motion.g style={{ x: eye.x, y: eye.y }}>
          <g filter={`url(#${uid}-glow)`}>
            {happy ? (
              <>
                <path d="M42 55 Q48 46 54 55" stroke={accent} strokeWidth={3.4} fill="none" strokeLinecap="round" />
                <path d="M66 55 Q72 46 78 55" stroke={accent} strokeWidth={3.4} fill="none" strokeLinecap="round" />
              </>
            ) : state === "error" ? (
              <>
                <path d="M44 47 L52 56 M52 47 L44 56" stroke={accent} strokeWidth={3} strokeLinecap="round" />
                <path d="M68 47 L76 56 M76 47 L68 56" stroke={accent} strokeWidth={3} strokeLinecap="round" />
              </>
            ) : sleepy ? (
              <>
                <rect x={42} y={52} width={12} height={2.8} rx={1.4} fill={accent} />
                <rect x={66} y={52} width={12} height={2.8} rx={1.4} fill={accent} />
              </>
            ) : (
              <>
                <motion.rect
                  x={43}
                  y={45}
                  width={10}
                  height={14}
                  rx={5}
                  fill={accent}
                  animate={{ scaleY: eyeScale, y: state === "think" ? -3 : 0, x: state === "think" ? 1.5 : 0 }}
                  transition={{ duration: blink ? 0.06 : 0.2 }}
                  style={{ originX: 0.5, originY: 0.5 }}
                />
                <motion.rect
                  x={67}
                  y={45}
                  width={10}
                  height={14}
                  rx={5}
                  fill={accent}
                  animate={{ scaleY: eyeScale, y: state === "think" ? -3 : 0, x: state === "think" ? 1.5 : 0 }}
                  transition={{ duration: blink ? 0.06 : 0.2 }}
                  style={{ originX: 0.5, originY: 0.5 }}
                />
              </>
            )}
          </g>
          {/* mouth */}
          {happy ? (
            <path d="M51 62.5 Q60 70 69 62.5" stroke={accent} strokeWidth={2.4} fill="none" strokeLinecap="round" />
          ) : state === "error" || state === "lowbattery" ? (
            <path d="M53 66 Q60 61 67 66" stroke={accent} strokeWidth={2.2} fill="none" strokeLinecap="round" />
          ) : sleepy || state === "switch" ? (
            <circle cx={60} cy={64.5} r={2.4} fill="none" stroke={accent} strokeWidth={1.8} />
          ) : state === "think" || state === "work" ? (
            <path d="M55 64.5 L65 64.5" stroke={accent} strokeWidth={2.2} strokeLinecap="round" />
          ) : (
            <path d="M53 63 Q60 67.5 67 63" stroke={accent} strokeWidth={2.2} fill="none" strokeLinecap="round" />
          )}
        </motion.g>
        <circle cx={38.5} cy={63} r={3} fill="#d98b6a" opacity={happy ? 0.6 : 0.32} />
        <circle cx={81.5} cy={63} r={3} fill="#d98b6a" opacity={happy ? 0.6 : 0.32} />

        {/* failover: the plug gets swapped */}
        {state === "switch" && !reduced && (
          <g>
            <motion.g animate={{ x: [0, 9, 9, 0] }} transition={{ duration: 1, repeat: Infinity }}>
              <rect x={101} y={48} width={9} height={8} rx={2} fill="#fbbf24" />
              <path d="M110 50 h4 M110 54 h4" stroke="#fbbf24" strokeWidth={1.6} strokeLinecap="round" />
            </motion.g>
            <motion.path
              d="M116 41 l1.8 3.6 3.8 1 -3.8 1 -1.8 3.6 -1.8 -3.6 -3.8 -1 3.8 -1z"
              fill="#fde68a"
              animate={{ scale: [0, 1.3, 0], opacity: [0, 1, 0] }}
              transition={{ duration: 1, repeat: Infinity, delay: 0.45 }}
              style={{ originX: 0.5, originY: 0.5 }}
            />
          </g>
        )}

        {/* holographic keyboard while generating */}
        {state === "work" && (
          <motion.g initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
            <path d="M24 126 H96 L104 142 H16 Z" fill="rgba(233,180,76,0.08)" stroke="rgba(233,180,76,0.5)" strokeWidth={0.9} />
            {KEYS.map((k, i) => (
              <motion.rect
                key={i}
                x={k.x}
                y={k.y}
                width={6}
                height={2.6}
                rx={0.8}
                fill="#e9b44c"
                animate={reduced ? { opacity: 0.4 } : { opacity: [0.12, 0.95, 0.12] }}
                transition={{ duration: 0.5 + (i % 5) * 0.14, repeat: Infinity, delay: ((i * 7) % 11) * 0.07 }}
              />
            ))}
          </motion.g>
        )}

        {/* celebration sparkles */}
        {state === "success" &&
          !reduced &&
          [
            { x: 14, y: 22, d: 0 },
            { x: 104, y: 18, d: 0.15 },
            { x: 108, y: 70, d: 0.3 },
          ].map((s) => (
            <motion.path
              key={`${s.x}-${s.y}`}
              d={`M${s.x} ${s.y - 5} l1.6 3.4 3.4 1.6 -3.4 1.6 -1.6 3.4 -1.6 -3.4 -3.4 -1.6 3.4 -1.6z`}
              fill="#fde68a"
              initial={{ scale: 0, opacity: 0 }}
              animate={{ scale: [0, 1.2, 0], opacity: [0, 1, 0] }}
              transition={{ duration: 0.9, delay: s.d }}
              style={{ originX: 0.5, originY: 0.5 }}
            />
          ))}
      </motion.g>

      {/* zzz */}
      {state === "sleep" &&
        !reduced &&
        [0, 1, 2].map((i) => (
          <motion.text
            key={i}
            x={90 + i * 7}
            y={24 - i * 5}
            fontSize={9 + i * 3}
            fontWeight={700}
            fill="#a5b4fc"
            style={{ fontFamily: "var(--font-display)" }}
            initial={{ opacity: 0, y: 0 }}
            animate={{ opacity: [0, 1, 0], y: [0, -12] }}
            transition={{ duration: 2.6, delay: i * 0.8, repeat: Infinity }}
          >
            z
          </motion.text>
        ))}
    </svg>
  );
}
