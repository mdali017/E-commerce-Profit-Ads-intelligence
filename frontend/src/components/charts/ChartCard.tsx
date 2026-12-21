import { ReactNode } from "react";

interface ChartCardProps {
  title: string;
  /** One plain sentence that says what the chart means right now */
  insight?: ReactNode;
  help?: string;
  children: ReactNode;
  className?: string;
}

export function ChartCard({ title, insight, help, children, className = "" }: ChartCardProps) {
  return (
    <section
      className={`viz p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs ${className}`}
    >
      <h3 className="text-sm font-bold text-slate-900 dark:text-white">{title}</h3>
      {help && <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">{help}</p>}
      {insight && (
        <p className="mt-2 text-[13px] leading-relaxed font-medium text-slate-700 dark:text-slate-200">{insight}</p>
      )}
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function ChartSkeleton({ height = 190 }: { height?: number }) {
  return (
    <div className="animate-pulse flex items-center gap-5" style={{ minHeight: height }} aria-busy="true">
      <div className="w-[188px] h-[188px] rounded-full border-[28px] border-slate-100 dark:border-slate-800 shrink-0" />
      <div className="flex-1 space-y-2.5">
        {[70, 55, 62, 40, 48].map((w, i) => (
          <div key={i} className="h-3.5 rounded bg-slate-100 dark:bg-slate-800" style={{ width: `${w}%` }} />
        ))}
      </div>
    </div>
  );
}

export function ChartEmpty({ children, height = 190 }: { children: ReactNode; height?: number }) {
  return (
    <div
      className="flex items-center justify-center text-center text-xs text-slate-500 dark:text-slate-400 rounded-xl border border-dashed border-slate-200 dark:border-slate-800 px-6"
      style={{ minHeight: height }}
    >
      {children}
    </div>
  );
}
