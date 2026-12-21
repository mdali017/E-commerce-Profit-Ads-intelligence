"use client";

import { KeyboardEvent, ReactNode, useState } from "react";
import { DailyProfitTrendPoint } from "@/types";
import { ChartCard } from "@/components/charts/ChartCard";
import { useChartWidth } from "@/components/charts/useChartWidth";
import { axisMoney, longDay, niceTicks, shortDay, taka } from "@/components/charts/format";

interface ChartProps {
  points?: DailyProfitTrendPoint[] | null;
  loading?: boolean;
}

const H = 230;
const M = { top: 14, right: 22, bottom: 30, left: 56 };

function num(v: unknown): number {
  return Number(v) || 0;
}

/** Generate a 7-day baseline series at 0 when the backend returns no daily rows yet. */
function buildZeroSeries(days = 7): DailyProfitTrendPoint[] {
  const out: DailyProfitTrendPoint[] = [];
  const today = new Date();
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(today.getDate() - i);
    const iso = d.toISOString().slice(0, 10);
    out.push({
      date: iso,
      report_date: iso,
      delivered_revenue: 0,
      ad_spend: 0,
      net_profit: 0,
      delivered_orders: 0,
    } as DailyProfitTrendPoint);
  }
  return out;
}

/** Pick roughly one date label per ~70px so labels never collide. */
function labelIndexes(count: number, plotWidth: number): number[] {
  if (count <= 1) return [0];
  const maxLabels = Math.max(2, Math.floor(plotWidth / 70));
  const step = Math.max(1, Math.ceil((count - 1) / (maxLabels - 1)));
  const idx: number[] = [];
  for (let i = 0; i < count; i += step) idx.push(i);
  if (idx[idx.length - 1] !== count - 1 && count - 1 - idx[idx.length - 1] >= step / 2) idx.push(count - 1);
  return idx;
}

function barPath(x: number, w: number, yBase: number, yEnd: number, r: number): string {
  const h = Math.abs(yEnd - yBase);
  const rr = Math.min(r, h, w / 2);
  if (yEnd <= yBase) {
    return `M${x},${yBase} L${x},${yEnd + rr} Q${x},${yEnd} ${x + rr},${yEnd} L${x + w - rr},${yEnd} Q${x + w},${yEnd} ${x + w},${yEnd + rr} L${x + w},${yBase} Z`;
  }
  return `M${x},${yBase} L${x},${yEnd - rr} Q${x},${yEnd} ${x + rr},${yEnd} L${x + w - rr},${yEnd} Q${x + w},${yEnd} ${x + w},${yEnd - rr} L${x + w},${yBase} Z`;
}

function Tooltip({ x, plotWidth, children }: { x: number; plotWidth: number; children: ReactNode }) {
  const flip = x > M.left + plotWidth * 0.6;
  return (
    <div
      className="absolute z-10 pointer-events-none rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 shadow-lg px-3 py-2 text-xs"
      style={{ top: 8, left: x, transform: `translateX(${flip ? "calc(-100% - 12px)" : "12px"})` }}
    >
      {children}
    </div>
  );
}

function Legend({ items, shape = "line" }: { items: { label: string; color: string }[]; shape?: "line" | "square" }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300 mb-2">
      {items.map((it) => (
        <li key={it.label} className="flex items-center gap-1.5">
          <span
            className={shape === "line" ? "inline-block w-4 h-[2px] rounded" : "inline-block w-3 h-3 rounded-[3px]"}
            style={{ background: it.color }}
            aria-hidden
          />
          {it.label}
        </li>
      ))}
    </ul>
  );
}

function useActiveIndex(count: number) {
  const [active, setActive] = useState<number | null>(null);
  const onKeyDown = (e: KeyboardEvent) => {
    if (count === 0) return;
    if (e.key === "ArrowRight") setActive((a) => Math.min((a ?? -1) + 1, count - 1));
    else if (e.key === "ArrowLeft") setActive((a) => Math.max((a ?? count) - 1, 0));
    else if (e.key === "Escape") setActive(null);
    else return;
    e.preventDefault();
  };
  return { active, setActive, onKeyDown };
}

/* ------------------------------------------------------------------ */
/* 1. Sales vs ad spend (two lines, one money axis)                    */
/* ------------------------------------------------------------------ */
export function SalesVsAdSpendChart({ points, loading = false }: ChartProps) {
  const title = "বিক্রি বনাম বিজ্ঞাপন খরচ (প্রতিদিন)";
  const help = "নীল লাইন যত ওপরে, তত বেশি বিক্রি। কমলা লাইন বিজ্ঞাপনে কত খরচ হলো। কমলা নীলের কাছাকাছি গেলে বিজ্ঞাপন লাভ খেয়ে ফেলছে।";
  const rawData = points ?? [];
  const data = rawData.length > 0 ? rawData : buildZeroSeries(7);
  const { ref, width } = useChartWidth<HTMLDivElement>();
  const { active, setActive, onKeyDown } = useActiveIndex(data.length);

  if (loading) {
    return (
      <ChartCard title={title} help={help}>
        <div className="h-[230px] rounded-xl bg-slate-100 dark:bg-slate-800 animate-pulse" aria-busy="true" />
      </ChartCard>
    );
  }

  const sales = data.map((p) => num(p.delivered_revenue));
  const ads = data.map((p) => num(p.ad_spend));
  const totalSales = sales.reduce((a, b) => a + b, 0);
  const totalAds = ads.reduce((a, b) => a + b, 0);

  const adPct = totalSales > 0 ? Math.round((totalAds / totalSales) * 100) : null;
  const insight =
    totalSales === 0 && totalAds === 0
      ? `মোট বিক্রি ${taka(0)}, বিজ্ঞাপনে খরচ ${taka(0)}।`
      : totalSales === 0
        ? `বিজ্ঞাপনে ${taka(totalAds)} খরচ হয়েছে কিন্তু এই সময়ে ডেলিভারি হওয়া বিক্রি নেই।`
        : totalAds > totalSales
          ? `বিজ্ঞাপনে ${taka(totalAds)} খরচ হয়েছে, যা বিক্রি ${taka(totalSales)} এর চেয়েও বেশি। বিজ্ঞাপন চেক করুন।`
          : `মোট বিক্রি ${taka(totalSales)}, বিজ্ঞাপনে খরচ ${taka(totalAds)} (বিক্রির ${adPct}%)।`;

  const plotW = Math.max(width - M.left - M.right, 80);
  const plotH = H - M.top - M.bottom;
  const maxVal = Math.max(...sales, ...ads);
  const ticks = maxVal === 0 ? [0, 500, 1000] : niceTicks(0, maxVal);
  const yMax = ticks[ticks.length - 1];
  const x = (i: number) => M.left + (data.length === 1 ? plotW / 2 : (i / (data.length - 1)) * plotW);
  const y = (v: number) => M.top + plotH - (v / yMax) * plotH;
  const line = (vals: number[]) => vals.map((v, i) => `${i === 0 ? "M" : "L"}${x(i)},${y(v)}`).join(" ");
  const last = data.length - 1;

  const onMove = (clientX: number, rect: DOMRect) => {
    const rel = clientX - rect.left - M.left;
    const i = data.length === 1 ? 0 : Math.round((rel / plotW) * (data.length - 1));
    setActive(Math.max(0, Math.min(data.length - 1, i)));
  };

  return (
    <ChartCard title={title} help={help} insight={insight}>
      <Legend
        items={[
          { label: "বিক্রি (ডেলিভারি হওয়া)", color: "var(--viz-1)" },
          { label: "বিজ্ঞাপন খরচ", color: "var(--viz-2)" },
        ]}
      />
      <div ref={ref} className="relative">
        <svg
          width={width}
          height={H}
          role="img"
          aria-label={title}
          tabIndex={0}
          onKeyDown={onKeyDown}
          onBlur={() => setActive(null)}
          onMouseMove={(e) => onMove(e.clientX, e.currentTarget.getBoundingClientRect())}
          onMouseLeave={() => setActive(null)}
          className="block outline-none focus-visible:ring-2 focus-visible:ring-purple-500 rounded"
        >
          {ticks.map((t) => (
            <g key={t}>
              <line x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} stroke={t === 0 ? "var(--viz-axis)" : "var(--viz-grid)"} strokeWidth={1} />
              <text x={M.left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--viz-ink-2)">
                {axisMoney(t)}
              </text>
            </g>
          ))}
          {labelIndexes(data.length, plotW).map((i) => (
            <text key={i} x={x(i)} y={H - 8} textAnchor={i === data.length - 1 && data.length > 1 ? "end" : "middle"} fontSize="11" fill="var(--viz-ink-2)">
              {shortDay(data[i].report_date || data[i].date)}
            </text>
          ))}

          {active !== null && (
            <line x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + plotH} stroke="var(--viz-axis)" strokeWidth={1} />
          )}

          <path d={line(sales)} fill="none" stroke="var(--viz-1)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          <path d={line(ads)} fill="none" stroke="var(--viz-2)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />

          {[
            { vals: sales, color: "var(--viz-1)" },
            { vals: ads, color: "var(--viz-2)" },
          ].map((s) => {
            const i = active ?? last;
            return (
              <circle key={s.color} cx={x(i)} cy={y(s.vals[i])} r={4.5} fill={s.color} stroke="var(--viz-surface)" strokeWidth={2} />
            );
          })}
        </svg>

        {active !== null && (
          <Tooltip x={x(active)} plotWidth={plotW}>
            <div className="font-semibold text-slate-900 dark:text-white mb-1">{longDay(data[active].report_date || data[active].date)}</div>
            <div className="flex items-center gap-2 text-slate-700 dark:text-slate-200">
              <span className="w-2.5 h-2.5 rounded-full" style={{ background: "var(--viz-1)" }} />
              বিক্রি <b className="ml-auto pl-4 tabular-nums">{taka(sales[active])}</b>
            </div>
            <div className="flex items-center gap-2 text-slate-700 dark:text-slate-200">
              <span className="w-2.5 h-2.5 rounded-full" style={{ background: "var(--viz-2)" }} />
              বিজ্ঞাপন <b className="ml-auto pl-4 tabular-nums">{taka(ads[active])}</b>
            </div>
          </Tooltip>
        )}
      </div>
    </ChartCard>
  );
}

/* ------------------------------------------------------------------ */
/* 2. Daily profit / loss (columns around a zero line)                 */
/* ------------------------------------------------------------------ */
export function DailyProfitChart({ points, loading = false }: ChartProps) {
  const title = "প্রতিদিনের লাভ-ক্ষতি";
  const help = "সবুজ স্তম্ভ মানে ওই দিন লাভ হয়েছে, লাল স্তম্ভ মানে ক্ষতি। স্তম্ভ যত লম্বা, অঙ্ক তত বড়।";
  const rawData = points ?? [];
  const data = rawData.length > 0 ? rawData : buildZeroSeries(7);
  const { ref, width } = useChartWidth<HTMLDivElement>();
  const { active, setActive, onKeyDown } = useActiveIndex(data.length);

  if (loading) {
    return (
      <ChartCard title={title} help={help}>
        <div className="h-[230px] rounded-xl bg-slate-100 dark:bg-slate-800 animate-pulse" aria-busy="true" />
      </ChartCard>
    );
  }

  const profits = data.map((p) => num(p.net_profit));
  const allZero = profits.every((v) => v === 0);

  const profitDays = profits.filter((v) => v > 0).length;
  const lossDays = profits.filter((v) => v < 0).length;
  const bestIdx = profits.indexOf(Math.max(...profits));
  const total = profits.reduce((a, b) => a + b, 0);
  const insight = allZero
    ? `মোট লাভ-ক্ষতি ${taka(0)}। ডেলিভারি ও খরচের হিসাব এলে প্রতিদিন এখানে স্তম্ভ দেখা যাবে।`
    : `${profitDays}টি দিন লাভে, ${lossDays}টি দিন ক্ষতিতে। মোট ${total >= 0 ? "লাভ" : "ক্ষতি"} ${taka(Math.abs(total))}।${
        profits[bestIdx] > 0 ? ` সেরা দিন ${shortDay(data[bestIdx].report_date || data[bestIdx].date)} (${taka(profits[bestIdx])})।` : ""
      }`;

  const plotW = Math.max(width - M.left - M.right, 80);
  const plotH = H - M.top - M.bottom;
  const ticks = allZero ? [-500, 0, 500] : niceTicks(Math.min(...profits), Math.max(...profits));
  const yMin = ticks[0];
  const yMax = ticks[ticks.length - 1];
  const y = (v: number) => M.top + plotH - ((v - yMin) / (yMax - yMin)) * plotH;
  const band = plotW / data.length;
  const barW = Math.max(3, Math.min(24, band * 0.62));
  const y0 = y(0);

  return (
    <ChartCard title={title} help={help} insight={insight}>
      <Legend
        shape="square"
        items={[
          { label: "লাভের দিন", color: "var(--viz-good)" },
          { label: "ক্ষতির দিন", color: "var(--viz-critical)" },
        ]}
      />
      <div ref={ref} className="relative">
        <svg
          width={width}
          height={H}
          role="img"
          aria-label={title}
          tabIndex={0}
          onKeyDown={onKeyDown}
          onBlur={() => setActive(null)}
          onMouseLeave={() => setActive(null)}
          className="block outline-none focus-visible:ring-2 focus-visible:ring-purple-500 rounded"
        >
          {ticks.map((t) => (
            <g key={t}>
              <line x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} stroke={t === 0 ? "var(--viz-axis)" : "var(--viz-grid)"} strokeWidth={1} />
              <text x={M.left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--viz-ink-2)">
                {axisMoney(t)}
              </text>
            </g>
          ))}
          {labelIndexes(data.length, plotW).map((i) => (
            <text key={i} x={M.left + band * i + band / 2} y={H - 8} textAnchor={i === data.length - 1 && data.length > 1 ? "end" : "middle"} fontSize="11" fill="var(--viz-ink-2)">
              {shortDay(data[i].report_date || data[i].date)}
            </text>
          ))}

          {data.map((p, i) => {
            const v = profits[i];
            const cx = M.left + band * i + band / 2;
            return (
              <g key={i}>
                {v !== 0 ? (
                  <path
                    d={barPath(cx - barW / 2, barW, y0, y(v), 4)}
                    fill={v > 0 ? "var(--viz-good)" : "var(--viz-critical)"}
                    opacity={active !== null && active !== i ? 0.45 : 1}
                    style={{ transition: "opacity 120ms" }}
                  />
                ) : (
                  <rect
                    x={cx - barW / 2}
                    y={y0 - 2}
                    width={barW}
                    height={4}
                    rx={2}
                    fill="var(--viz-neutral)"
                    opacity={active === i ? 0.9 : 0.45}
                  />
                )}
                {/* wide invisible target so thin bars are easy to hover */}
                <rect
                  x={M.left + band * i}
                  y={M.top}
                  width={band}
                  height={plotH}
                  fill="transparent"
                  onMouseEnter={() => setActive(i)}
                />
              </g>
            );
          })}
        </svg>

        {active !== null && (
          <Tooltip x={M.left + band * active + band / 2} plotWidth={plotW}>
            <div className="font-semibold text-slate-900 dark:text-white mb-1">{longDay(data[active].report_date || data[active].date)}</div>
            <div className="flex items-center gap-2 text-slate-700 dark:text-slate-200">
              <span
                className="w-2.5 h-2.5 rounded-[3px]"
                style={{ background: profits[active] >= 0 ? "var(--viz-good)" : "var(--viz-critical)" }}
              />
              {profits[active] >= 0 ? "লাভ" : "ক্ষতি"}
              <b className="ml-auto pl-4 tabular-nums">{taka(Math.abs(profits[active]))}</b>
            </div>
            <div className="text-slate-500 dark:text-slate-400 mt-0.5">{num(data[active].delivered_orders)}টি অর্ডার ডেলিভারি</div>
          </Tooltip>
        )}
      </div>
    </ChartCard>
  );
}

/* ------------------------------------------------------------------ */
/* Same numbers as a table, for anyone who prefers reading digits      */
/* ------------------------------------------------------------------ */
export function DailyDataTable({ points }: { points?: DailyProfitTrendPoint[] | null }) {
  const data = points ?? [];
  if (data.length === 0) return null;
  return (
    <details className="viz group rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
      <summary className="cursor-pointer select-none px-5 py-3 text-xs font-semibold text-slate-700 dark:text-slate-300">
        ছবির সংখ্যাগুলো টেবিল আকারে দেখুন
      </summary>
      <div className="overflow-x-auto px-5 pb-4">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-slate-500 dark:text-slate-400 border-b border-slate-100 dark:border-slate-800">
              <th className="py-2 pr-4 font-semibold">তারিখ</th>
              <th className="py-2 pr-4 font-semibold text-right">বিক্রি</th>
              <th className="py-2 pr-4 font-semibold text-right">বিজ্ঞাপন খরচ</th>
              <th className="py-2 pr-4 font-semibold text-right">লাভ / ক্ষতি</th>
              <th className="py-2 font-semibold text-right">ডেলিভারি</th>
            </tr>
          </thead>
          <tbody>
            {data.map((p, i) => {
              const net = num(p.net_profit);
              return (
                <tr key={i} className="border-b border-slate-50 dark:border-slate-800/60 text-slate-800 dark:text-slate-200">
                  <td className="py-1.5 pr-4">{longDay(p.report_date || p.date)}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{taka(num(p.delivered_revenue))}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{taka(num(p.ad_spend))}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums font-semibold">
                    {net < 0 ? "ক্ষতি " : net > 0 ? "লাভ " : ""}
                    {taka(Math.abs(net))}
                  </td>
                  <td className="py-1.5 text-right tabular-nums">{num(p.delivered_orders)}টি</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}
