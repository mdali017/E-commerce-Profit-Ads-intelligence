/** Number & date helpers shared by the dashboard charts. */

export function taka(value: number, signed = false): string {
  const n = Number(value) || 0;
  const text = Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 });
  const sign = n < 0 ? "-" : signed && n > 0 ? "+" : "";
  return `${sign}৳${text}`;
}

/** Axis tick label: full number under 1 lakh, "1.5 লাখ" above. */
export function axisMoney(value: number): string {
  const n = Number(value) || 0;
  const abs = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (abs >= 1e7) return `${sign}${+(abs / 1e7).toFixed(1)} কোটি`;
  if (abs >= 1e5) return `${sign}${+(abs / 1e5).toFixed(1)} লাখ`;
  return `${sign}${abs.toLocaleString("en-IN")}`;
}

function niceStep(rough: number): number {
  if (rough <= 0) return 1;
  const pow = Math.pow(10, Math.floor(Math.log10(rough)));
  const f = rough / pow;
  const nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
  return nice * pow;
}

/** Clean axis ticks that cover [min, max] and always include 0. */
export function niceTicks(min: number, max: number, target = 4): number[] {
  const lo = Math.min(0, min);
  const hi = Math.max(0, max);
  if (hi === 0 && lo === 0) return [0, 1];
  const step = niceStep((hi - lo) / target);
  const start = Math.floor(lo / step) * step;
  const end = Math.ceil(hi / step) * step;
  const ticks: number[] = [];
  for (let v = start; v <= end + step / 2; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  return ticks;
}

export function parseDay(value: string): Date {
  return new Date(`${String(value).slice(0, 10)}T00:00:00`);
}

export function shortDay(value: string): string {
  return parseDay(value).toLocaleDateString("bn-BD", { day: "numeric", month: "short" });
}

export function longDay(value: string): string {
  return parseDay(value).toLocaleDateString("bn-BD", { weekday: "short", day: "numeric", month: "long" });
}

export function bn(n: number): string {
  return Number(n).toLocaleString("bn-BD", { maximumFractionDigits: 0 });
}
