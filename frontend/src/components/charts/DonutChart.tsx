"use client";

import { useState } from "react";

export interface DonutSlice {
  key: string;
  label: string;
  value: number;
  /** any CSS colour, normally a var(--viz-*) token */
  color: string;
}

interface DonutChartProps {
  slices: DonutSlice[];
  ariaLabel: string;
  /** Big text in the middle when nothing is hovered */
  centerValue: string;
  centerCaption: string;
  /** Formats the amount shown in the legend / hover (e.g. taka, or "12টি") */
  formatValue: (value: number) => string;
}

const SIZE = 200;
const R = 78;
const STROKE = 28;
const CIRC = 2 * Math.PI * R;

/** Donut with a legend that doubles as the data table. Hover or focus a row/slice to read it in the middle. */
export function DonutChart({ slices, ariaLabel, centerValue, centerCaption, formatValue }: DonutChartProps) {
  const [active, setActive] = useState<string | null>(null);
  const shown = slices.filter((s) => s.value > 0);
  const legendSlices = shown.length > 0 ? shown : slices;
  const total = shown.reduce((sum, s) => sum + s.value, 0);
  const gap = shown.length > 1 ? 3 : 0;
  const activeSlice = legendSlices.find((s) => s.key === active) ?? null;
  const pct = (v: number) => (total > 0 ? (v / total) * 100 : 0);
  const pctText = (v: number) => {
    const p = pct(v);
    return p > 0 && p < 1 ? "<1%" : `${Math.round(p)}%`;
  };

  const arcs =
    total > 0
      ? shown.map((s, i) => {
          const before = shown.slice(0, i).reduce((sum, p) => sum + (p.value / total) * CIRC, 0);
          const len = (s.value / total) * CIRC;
          return { slice: s, dash: Math.max(len - gap, 0.5), offset: before };
        })
      : [];

  return (
    <div className="flex flex-col sm:flex-row items-center gap-5">
      <div className="relative shrink-0 w-[188px] h-[188px]">
        <svg viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label={ariaLabel} className="w-full h-full">
          <circle cx="100" cy="100" r={R} fill="none" stroke="var(--viz-grid)" strokeWidth={STROKE} />
          <g transform="rotate(-90 100 100)">
            {arcs.map(({ slice, dash, offset: off }) => (
              <circle
                key={slice.key}
                cx="100"
                cy="100"
                r={R}
                fill="none"
                stroke={slice.color}
                strokeWidth={STROKE}
                strokeDasharray={`${dash} ${CIRC - dash}`}
                strokeDashoffset={-(off + gap / 2)}
                opacity={active && active !== slice.key ? 0.3 : 1}
                style={{ transition: "opacity 120ms" }}
                onMouseEnter={() => setActive(slice.key)}
                onMouseLeave={() => setActive(null)}
              />
            ))}
          </g>
          {activeSlice ? (
            <>
              <text x="100" y="94" textAnchor="middle" fontSize="26" fontWeight="800" fill="var(--viz-ink)">
                {pctText(activeSlice.value)}
              </text>
              <text x="100" y="114" textAnchor="middle" fontSize="11" fill="var(--viz-ink-2)">
                {activeSlice.label.length > 22 ? `${activeSlice.label.slice(0, 21)}…` : activeSlice.label}
              </text>
            </>
          ) : (
            <>
              <text x="100" y="98" textAnchor="middle" fontSize="26" fontWeight="800" fill="var(--viz-ink)">
                {centerValue}
              </text>
              <text x="100" y="118" textAnchor="middle" fontSize="11" fill="var(--viz-ink-2)">
                {centerCaption}
              </text>
            </>
          )}
        </svg>
      </div>

      <ul className="w-full min-w-0 space-y-1" aria-label={`${ariaLabel} — তালিকা`}>
        {legendSlices.map((s) => (
          <li
            key={s.key}
            tabIndex={0}
            onMouseEnter={() => setActive(s.key)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(s.key)}
            onBlur={() => setActive(null)}
            className={`flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-xs outline-none focus-visible:ring-2 focus-visible:ring-purple-500 transition-colors ${
              active === s.key ? "bg-slate-100 dark:bg-slate-800" : ""
            }`}
          >
            <span className="w-3 h-3 rounded-[3px] shrink-0" style={{ background: s.color }} aria-hidden />
            <span className="flex-1 min-w-0 truncate text-slate-700 dark:text-slate-300">{s.label}</span>
            <span className="font-semibold text-slate-900 dark:text-white tabular-nums">{formatValue(s.value)}</span>
            <span className="w-9 text-right text-slate-500 dark:text-slate-400 tabular-nums">{pctText(s.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
