"use client";

import { Minus, Equal, TrendingDown, TrendingUp, Truck } from "lucide-react";
import { DataQuality, ExecutiveKPIs } from "@/types";
import { MetricValueLoader } from "@/components/shared/MetricValueLoader";

interface ProfitAtAGlanceProps {
  kpis?: ExecutiveKPIs | null;
  quality?: DataQuality | null;
  loading?: boolean;
  currency?: string;
}

/** Sales - total expenses = net profit, with every expense listed so the sum can be checked by eye. */
export function ProfitAtAGlance({ kpis, quality, loading = false, currency = "৳" }: ProfitAtAGlanceProps) {
  const isBusy = loading || !kpis;
  const net = Number(kpis?.net_profit ?? 0);
  const isLoss = net < 0;

  const money = (value: number | undefined) => {
    const amount = Number(value ?? 0);
    const text = Math.abs(amount).toLocaleString("en-IN", {
      minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
      maximumFractionDigits: 2,
    });
    return `${amount < 0 ? "-" : ""}${currency}${text}`;
  };

  const costs = [
    { label: "পণ্যের কেনা দাম", value: kpis?.product_cost },
    { label: "বিজ্ঞাপন", value: kpis?.total_ad_spend },
    { label: "কুরিয়ার ও ফেরত", value: kpis?.courier_cost },
    { label: "প্যাকেজিং", value: kpis?.packaging_cost },
    { label: "পেমেন্ট চার্জ", value: kpis?.gateway_fees },
    { label: "ভাড়া, বেতন ও অন্যান্য", value: kpis?.total_opex },
  ];

  return (
    <section
      aria-label="বিক্রি, খরচ ও লাভ"
      className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs p-5"
    >
      <div className="grid grid-cols-1 md:grid-cols-[1fr_auto_1fr_auto_1.2fr] items-center gap-3 md:gap-5">
        <div>
          <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">বিক্রি (ডেলিভারি হওয়া)</div>
          <div className="mt-1 min-h-9 text-2xl font-bold text-slate-900 dark:text-white">
            {isBusy ? <MetricValueLoader width="w-28" height="h-7" /> : money(kpis.delivered_revenue)}
          </div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400">
            {isBusy ? <MetricValueLoader width="w-20" height="h-3" /> : `${kpis.delivered_orders}টি অর্ডার`}
          </div>
        </div>

        <Minus aria-label="বিয়োগ" className="hidden md:block w-5 h-5 text-slate-400" />

        <div>
          <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">মোট খরচ</div>
          <div className="mt-1 min-h-9 text-2xl font-bold text-slate-900 dark:text-white">
            {isBusy ? <MetricValueLoader width="w-28" height="h-7" /> : money(kpis.total_expenses)}
          </div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400">সব খরচ নিচে আলাদা করে দেওয়া আছে</div>
        </div>

        <Equal aria-label="সমান" className="hidden md:block w-5 h-5 text-slate-400" />

        <div
          className={`rounded-xl p-3.5 ${
            isLoss ? "bg-rose-50 dark:bg-rose-950/30" : "bg-emerald-50 dark:bg-emerald-950/30"
          }`}
        >
          <div
            className={`text-xs font-bold flex items-center gap-1.5 ${
              isLoss ? "text-rose-800 dark:text-rose-300" : "text-emerald-800 dark:text-emerald-300"
            }`}
          >
            {isLoss ? <TrendingDown className="w-4 h-4" /> : <TrendingUp className="w-4 h-4" />}
            {isLoss ? "নিট ক্ষতি" : "নিট লাভ"}
          </div>
          <div className="mt-1 min-h-10 text-3xl font-black text-slate-900 dark:text-white">
            {isBusy ? <MetricValueLoader width="w-32" height="h-8" /> : money(net)}
          </div>
          <div className="text-[11px] text-slate-600 dark:text-slate-400">
            {isBusy ? (
              <MetricValueLoader width="w-24" height="h-3" />
            ) : quality && !quality.is_complete ? (
              "হিসাব অসম্পূর্ণ, নিচের সতর্কতা দেখুন"
            ) : (
              `বিক্রির ${kpis.net_margin_percent}%`
            )}
          </div>
        </div>
      </div>

      <dl className="mt-4 pt-4 border-t border-slate-100 dark:border-slate-800 grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-x-5 gap-y-3">
        {costs.map((cost) => (
          <div key={cost.label}>
            <dt className="text-[11px] text-slate-500 dark:text-slate-400">{cost.label}</dt>
            <dd className="text-sm font-semibold text-slate-900 dark:text-white mt-0.5">
              {isBusy ? <MetricValueLoader width="w-16" height="h-4" /> : money(cost.value)}
            </dd>
          </div>
        ))}
      </dl>

      {quality && quality.in_transit_orders > 0 && (
        <p className="mt-4 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
          <Truck className="w-4 h-4 shrink-0 text-slate-400" />
          আরও {quality.in_transit_orders}টি পার্সেল ({money(quality.in_transit_value)}) এখন কুরিয়ারে আছে। ডেলিভারি বা
          ফেরতের পর এগুলো হিসাবে আসবে।
        </p>
      )}
    </section>
  );
}
