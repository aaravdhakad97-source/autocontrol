"use client";
/**
 * Small dependency-free SVG charts for the admin dashboard.
 *
 * Palette (dark only, the site has no light theme), validated with the dataviz
 * validator against the chart surface #080a16: lightness band, chroma floor,
 * CVD separation (worst ΔE 14.8 deutan), normal-vision ΔE 23.3, contrast ≥ 3:1.
 * Thin marks, 4px rounded data-ends square at the baseline, 2px lines, end dots with a
 * 2px surface ring, hairline solid grid, a hover/keyboard tooltip and a table view.
 */
import { useEffect, useRef, useState } from "react";

export const CHART = {
  surface: "#080a16",
  series1: "#0aa5c0",
  series2: "#8b5cf6",
  grid: "rgba(255,255,255,0.07)",
  baseline: "rgba(255,255,255,0.22)",
  crosshair: "rgba(255,255,255,0.28)",
  ink2: "rgba(238,240,248,0.58)",
};

const FONT = 11;

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(Math.round(el.getBoundingClientRect().width));
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Steps of 1, 2 or 5 × 10^k, so every tick needs no more decimals than the step itself. */
function niceStep(raw: number): number {
  if (!(raw > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(raw));
  const unit = raw / power;
  return (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10) * power;
}

function yScale(max: number, integer: boolean, ticks = 4) {
  let step = max > 0 ? niceStep(max / ticks) : integer ? 1 : 0.01;
  if (integer) step = Math.max(1, Math.ceil(step));
  const top = Math.max(step, Math.ceil(max / step - 1e-9) * step);
  const values: number[] = [];
  for (let i = 0; i * step <= top + step / 2; i++) values.push(Number((i * step).toFixed(10)));
  return { top, step, values };
}

/** Decimals that tell every tick of this step apart (0.00005 -> 5, 0.5 -> 1, 20 -> 0). */
export function decimalsFor(step: number): number {
  return Math.max(0, Math.min(8, -Math.floor(Math.log10(step) + 1e-9)));
}

/** Axis labels for US dollars at the precision the step needs ("$0", "$0.00005", "$2"). */
export function usdTick(value: number, step: number): string {
  return value === 0 ? "$0" : `$${value.toFixed(decimalsFor(step))}`;
}

export function shortDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function leftMargin(labels: string[]): number {
  return Math.max(28, Math.max(...labels.map((l) => l.length)) * 6.4 + 12);
}

/** Show every k-th x label, anchored on the latest point so "today" is always labelled. */
function xLabelStep(spacing: number): number {
  return Math.max(1, Math.ceil(48 / Math.max(spacing, 1)));
}

function columnPath(x: number, yTop: number, w: number, base: number): string {
  const h = base - yTop;
  if (h <= 0.5) return "";
  const r = Math.min(4, w / 2, h);
  return `M${x},${base}V${yTop + r}Q${x},${yTop} ${x + r},${yTop}H${x + w - r}Q${x + w},${yTop} ${x + w},${yTop + r}V${base}Z`;
}

function Tooltip({ left, top, width, children }: { left: number; top: number; width: number; children: React.ReactNode }) {
  const x = Math.min(Math.max(left, 70), Math.max(70, width - 70));
  return (
    <div
      role="status"
      className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full whitespace-nowrap rounded-xl border border-white/10 bg-ink-800/95 px-3 py-2 text-xs shadow-xl backdrop-blur"
      style={{ left: x, top: Math.max(top, 0) }}
    >
      {children}
    </div>
  );
}

function TableView({ caption, head, rows }: { caption: string; head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer text-white/45 hover:text-white/75">Show as table</summary>
      <div className="mt-2 max-h-64 overflow-auto rounded-xl border border-white/[0.06]">
        <table className="w-full text-left tabular-nums">
          <caption className="sr-only">{caption}</caption>
          <thead className="sticky top-0 bg-ink-850 text-white/50">
            <tr>
              {head.map((h) => (
                <th key={h} className="px-3 py-2 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.05] text-white/75">
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j} className="px-3 py-1.5">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export interface Point {
  label: string;
  value: number;
}

/** Single-series column chart (magnitude over discrete days). */
export function ColumnChart({
  title,
  points,
  format,
  tickFormat,
  integer = false,
  color = CHART.series1,
  height = 170,
}: {
  title: string;
  points: Point[];
  format: (value: number) => string;
  tickFormat?: (value: number, step: number) => string;
  integer?: boolean;
  color?: string;
  height?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(0, ...points.map((p) => p.value));
  const { top, step, values: ticks } = yScale(max, integer);
  const tickLabels = ticks.map((t) => (tickFormat ? tickFormat(t, step) : format(t)));
  const m = { top: 22, right: 8, bottom: 26, left: leftMargin(tickLabels) };
  const plotW = Math.max(0, width - m.left - m.right);
  const n = points.length;
  const band = n ? plotW / n : 0;
  const barW = Math.min(24, Math.max(2, band * 0.6));
  const base = m.top + height;
  const y = (v: number) => base - (v / top) * height;
  const every = xLabelStep(band);
  const maxIndex = max > 0 ? points.findIndex((p) => p.value === max) : -1;

  function indexAt(clientX: number, rect: DOMRect) {
    const i = Math.floor((clientX - rect.left - m.left) / band);
    return i >= 0 && i < n ? i : null;
  }

  const activePoint = active != null ? points[active] : null;
  return (
    <div>
      <div ref={ref} className="relative" style={{ height: base + m.bottom }}>
        {width > 0 && (
          <svg
            width={width}
            height={base + m.bottom}
            role="img"
            aria-label={`${title}. Use the arrow keys to read each day.`}
            tabIndex={0}
            className="outline-none focus-visible:ring-2 focus-visible:ring-cyan/60 rounded-lg"
            style={{ touchAction: "pan-y" }}
            onPointerMove={(e) => setActive(indexAt(e.clientX, e.currentTarget.getBoundingClientRect()))}
            onPointerLeave={() => setActive(null)}
            onFocus={() => setActive(n - 1)}
            onBlur={() => setActive(null)}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") setActive((i) => Math.max(0, (i ?? n) - 1));
              if (e.key === "ArrowRight") setActive((i) => Math.min(n - 1, (i ?? -1) + 1));
            }}
          >
            {ticks.map((t, i) => (
              <g key={t}>
                <line x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} stroke={i === 0 ? CHART.baseline : CHART.grid} strokeWidth={1} shapeRendering="crispEdges" />
                <text x={m.left - 8} y={y(t) + 4} textAnchor="end" fontSize={FONT} fill={CHART.ink2} className="tabular-nums">
                  {tickLabels[i]}
                </text>
              </g>
            ))}
            {points.map((p, i) => {
              const x = m.left + i * band + (band - barW) / 2;
              return (
                <path
                  key={p.label}
                  d={columnPath(x, y(p.value), barW, base)}
                  fill={color}
                  style={{ filter: active === i ? "brightness(1.3)" : undefined, transition: "filter 120ms" }}
                />
              );
            })}
            {maxIndex >= 0 && (
              <text x={m.left + (maxIndex + 0.5) * band} y={y(max) - 7} textAnchor="middle" fontSize={FONT} fill={CHART.ink2} className="tabular-nums">
                {format(max)}
              </text>
            )}
            {points.map((p, i) =>
              (n - 1 - i) % every === 0 ? (
                <text key={p.label} x={m.left + (i + 0.5) * band} y={base + 17} textAnchor="middle" fontSize={FONT} fill={CHART.ink2}>
                  {shortDate(p.label)}
                </text>
              ) : null,
            )}
          </svg>
        )}
        {activePoint && active != null && (
          <Tooltip left={m.left + (active + 0.5) * band} top={y(activePoint.value) - 10} width={width}>
            <p className="font-semibold text-white">{format(activePoint.value)}</p>
            <p className="text-white/55">{shortDate(activePoint.label)}</p>
          </Tooltip>
        )}
      </div>
      <TableView caption={title} head={["Day", title]} rows={points.map((p) => [shortDate(p.label), format(p.value)])} />
    </div>
  );
}

export interface Series {
  name: string;
  color: string;
  values: number[];
}

/** Multi-series line chart on one axis, with crosshair, legend and end labels. */
export function LineChart({
  title,
  labels,
  series,
  format,
  tickFormat,
  height = 170,
}: {
  title: string;
  labels: string[];
  series: Series[];
  format: (value: number) => string;
  tickFormat?: (value: number, step: number) => string;
  height?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const n = labels.length;
  const max = Math.max(0, ...series.flatMap((s) => s.values));
  const { top, step, values: ticks } = yScale(max, false);
  const tickLabels = ticks.map((t) => (tickFormat ? tickFormat(t, step) : format(t)));
  const endLabels = series.map((s) => format(s.values[n - 1] ?? 0));
  const m = { top: 14, right: Math.max(...endLabels.map((l) => l.length)) * 6.4 + 18, bottom: 26, left: leftMargin(tickLabels) };
  const plotW = Math.max(0, width - m.left - m.right);
  const base = m.top + height;
  const spacing = n > 1 ? plotW / (n - 1) : plotW;
  const x = (i: number) => m.left + (n > 1 ? i * spacing : plotW / 2);
  const y = (v: number) => base - (v / top) * height;
  const every = xLabelStep(spacing);

  // End labels only when they separate; otherwise the legend and tooltip carry them.
  const ends = series.map((s) => y(s.values[n - 1] ?? 0)).sort((a, b) => a - b);
  const showEnds = ends.every((v, i) => i === 0 || v - ends[i - 1] >= 14);

  return (
    <div>
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-white/60" aria-label="Legend">
        {series.map((s) => (
          <li key={s.name} className="flex items-center gap-2">
            <span aria-hidden className="inline-block h-0.5 w-4 rounded-full" style={{ background: s.color }} />
            {s.name}
          </li>
        ))}
      </ul>
      <div ref={ref} className="relative" style={{ height: base + m.bottom }}>
        {width > 0 && (
          <svg
            width={width}
            height={base + m.bottom}
            role="img"
            aria-label={`${title}. Use the arrow keys to read each day.`}
            tabIndex={0}
            className="outline-none focus-visible:ring-2 focus-visible:ring-cyan/60 rounded-lg"
            style={{ touchAction: "pan-y" }}
            onPointerMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const i = n > 1 ? Math.round((e.clientX - rect.left - m.left) / spacing) : 0;
              setActive(Math.min(n - 1, Math.max(0, i)));
            }}
            onPointerLeave={() => setActive(null)}
            onFocus={() => setActive(n - 1)}
            onBlur={() => setActive(null)}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") setActive((i) => Math.max(0, (i ?? n) - 1));
              if (e.key === "ArrowRight") setActive((i) => Math.min(n - 1, (i ?? -1) + 1));
            }}
          >
            {ticks.map((t, i) => (
              <g key={t}>
                <line x1={m.left} x2={m.left + plotW} y1={y(t)} y2={y(t)} stroke={i === 0 ? CHART.baseline : CHART.grid} strokeWidth={1} shapeRendering="crispEdges" />
                <text x={m.left - 8} y={y(t) + 4} textAnchor="end" fontSize={FONT} fill={CHART.ink2} className="tabular-nums">
                  {tickLabels[i]}
                </text>
              </g>
            ))}
            {labels.map((label, i) =>
              (n - 1 - i) % every === 0 ? (
                <text key={label} x={x(i)} y={base + 17} textAnchor="middle" fontSize={FONT} fill={CHART.ink2}>
                  {shortDate(label)}
                </text>
              ) : null,
            )}
            {active != null && <line x1={x(active)} x2={x(active)} y1={m.top} y2={base} stroke={CHART.crosshair} strokeWidth={1} shapeRendering="crispEdges" />}
            {series.map((s) => (
              <path
                key={s.name}
                d={s.values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join("")}
                fill="none"
                stroke={s.color}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            ))}
            {series.map((s) => {
              const i = active ?? n - 1;
              return <circle key={s.name} cx={x(i)} cy={y(s.values[i] ?? 0)} r={4} fill={s.color} stroke={CHART.surface} strokeWidth={2} />;
            })}
            {showEnds &&
              series.map((s, k) => (
                <text key={s.name} x={x(n - 1) + 9} y={y(s.values[n - 1] ?? 0) + 4} fontSize={FONT} fill={CHART.ink2} className="tabular-nums">
                  {endLabels[k]}
                </text>
              ))}
          </svg>
        )}
        {active != null && (
          <Tooltip left={x(active)} top={Math.min(...series.map((s) => y(s.values[active] ?? 0))) - 12} width={width}>
            <p className="mb-1 text-white/55">{shortDate(labels[active])}</p>
            {series.map((s) => (
              <p key={s.name} className="flex items-center gap-2">
                <span aria-hidden className="inline-block h-0.5 w-3 rounded-full" style={{ background: s.color }} />
                <span className="font-semibold text-white">{format(s.values[active] ?? 0)}</span>
                <span className="text-white/55">{s.name}</span>
              </p>
            ))}
          </Tooltip>
        )}
      </div>
      <TableView
        caption={title}
        head={["Day", ...series.map((s) => s.name)]}
        rows={labels.map((label, i) => [shortDate(label), ...series.map((s) => format(s.values[i] ?? 0))])}
      />
    </div>
  );
}
