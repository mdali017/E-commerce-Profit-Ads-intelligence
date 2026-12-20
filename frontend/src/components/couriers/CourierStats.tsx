"use client";

import Link from "next/link";
import { CourierKPIStats } from "@/types";
import { MetricValueLoader } from "@/components/shared/MetricValueLoader";
import { outcomeRate } from "@/lib/rates";
import {
  Truck,
  DollarSign,
  TrendingUp,
  Percent,
  Clock,
  ArrowUpRight,
} from "lucide-react";

interface CourierStatsProps {
  stats: CourierKPIStats | null;
  selectedStatus: string;
  onSelectStatus: (status: string) => void;
}

export function CourierStats({
  stats,
  selectedStatus,
  onSelectStatus,
}: CourierStatsProps) {
  const isBusy = !stats;

  const formatCurrency = (amount: number) => {
    return `৳${Number(amount || 0).toLocaleString("en-BD", {
      minimumFractionDigits: 0,
      maximumFractionDigits: 0,
    })}`;
  };

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      {/* 1. In-Transit & Dispatched */}
      <div
        onClick={() => onSelectStatus("in_transit")}
        className={`cursor-pointer transition-all bg-white dark:bg-slate-900 border rounded-2xl p-5 shadow-xs hover:border-indigo-500/50 ${
          selectedStatus === "in_transit"
            ? "border-indigo-500 ring-2 ring-indigo-500/20"
            : "border-slate-200 dark:border-slate-800"
        }`}
      >
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            In Transit / Active
          </span>
          <div className="w-9 h-9 rounded-xl bg-indigo-50 dark:bg-indigo-950/50 flex items-center justify-center text-indigo-600 dark:text-indigo-400">
            <Truck className="w-5 h-5" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline gap-2 min-h-8">
          {isBusy ? (
            <>
              <MetricValueLoader width="w-12" height="h-7" />
              <MetricValueLoader width="w-20" height="h-3.5" />
            </>
          ) : (
            <>
              <span className="text-2xl font-bold text-slate-900 dark:text-white">
                {stats.in_transit_count}
              </span>
              <span className="text-xs text-slate-500 dark:text-slate-400">
                of {stats.total_shipments} total parcels
              </span>
            </>
          )}
        </div>
        <div className="mt-2 text-xs text-slate-500 dark:text-slate-400 flex justify-between">
          <span className="flex items-center gap-1">
            Booked: {isBusy ? <MetricValueLoader width="w-6" height="h-3" /> : stats.booked_count}
          </span>
          <span className="text-indigo-600 dark:text-indigo-400 font-medium">
            View active
          </span>
        </div>
      </div>

      {/* 2. Delivery Success Rate & Speed */}
      <div
        onClick={() => onSelectStatus("delivered")}
        className={`cursor-pointer transition-all bg-white dark:bg-slate-900 border rounded-2xl p-5 shadow-xs hover:border-emerald-500/50 ${
          selectedStatus === "delivered"
            ? "border-emerald-500 ring-2 ring-emerald-500/20"
            : "border-slate-200 dark:border-slate-800"
        }`}
      >
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Delivery Success Rate
          </span>
          <div className="w-9 h-9 rounded-xl bg-emerald-50 dark:bg-emerald-950/50 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
            <Percent className="w-5 h-5" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline justify-between min-h-8">
          {isBusy ? (
            <>
              <MetricValueLoader width="w-16" height="h-7" tone="emerald" />
              <MetricValueLoader width="w-16" height="h-4" tone="emerald" />
            </>
          ) : (
            <>
              <span className="text-2xl font-bold text-emerald-600 dark:text-emerald-400">
                {outcomeRate(stats.delivery_success_rate, stats.delivered_count, stats.returned_count)}
              </span>
              <span className="text-xs font-semibold px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                {stats.delivered_count} delivered
              </span>
            </>
          )}
        </div>
        <div className="mt-2 text-xs text-slate-500 dark:text-slate-400 flex items-center justify-between">
          <span className="flex items-center gap-1">
            Return: {isBusy ? <MetricValueLoader width="w-14" height="h-3" /> : `${outcomeRate(stats.return_rate, stats.delivered_count, stats.returned_count)} (${stats.returned_count})`}
          </span>
          {!isBusy && stats.avg_delivery_hours !== null && stats.avg_delivery_hours !== undefined && (
            <span className="flex items-center gap-0.5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
              <Clock className="w-3 h-3" />
              {stats.avg_delivery_hours}h avg
            </span>
          )}
        </div>
      </div>

      {/* 3. Collected Cash & Courier Charges */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 shadow-xs">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Collected Cash (COD)
          </span>
          <div className="w-9 h-9 rounded-xl bg-blue-50 dark:bg-blue-950/50 flex items-center justify-center text-blue-600 dark:text-blue-400">
            <DollarSign className="w-5 h-5" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline justify-between min-h-8">
          {isBusy ? (
            <>
              <MetricValueLoader width="w-24" height="h-7" />
              <MetricValueLoader width="w-14" height="h-3.5" />
            </>
          ) : (
            <>
              <span className="text-2xl font-bold text-slate-900 dark:text-white">
                {formatCurrency(stats.total_collected_amount)}
              </span>
              <span className="text-xs text-slate-500 dark:text-slate-400">
                of {formatCurrency(stats.total_cod_amount)}
              </span>
            </>
          )}
        </div>
        <div
          title="ডেলিভারি হওয়া আর ফেরত আসা পার্সেলের চার্জ, P&L-এর মতোই। কুরিয়ার চার্জ না জানালে সেটিংসের অঙ্ক ধরা হয়। পথে থাকা পার্সেল শেষ হলে যোগ হবে।"
          className="mt-2 text-xs text-slate-500 dark:text-slate-400 flex items-center gap-1"
        >
          <span>Courier Charges:</span>
          {isBusy ? <MetricValueLoader width="w-14" height="h-3" /> : <span>{formatCurrency(stats.total_courier_charges)}</span>}
        </div>
      </div>

      {/* 4. Unsettled Payout Balance */}
      <Link
        href="/couriers/settlements"
        className="block bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 hover:border-amber-500/50 rounded-2xl p-5 shadow-xs transition-all group"
      >
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Unsettled Courier Cash
          </span>
          <div className="w-9 h-9 rounded-xl bg-amber-50 dark:bg-amber-950/50 flex items-center justify-center text-amber-600 dark:text-amber-400">
            <TrendingUp className="w-5 h-5" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline justify-between min-h-8">
          {isBusy ? (
            <MetricValueLoader width="w-24" height="h-7" tone="amber" />
          ) : (
            <span className="text-2xl font-bold text-amber-600 dark:text-amber-400">
              {formatCurrency(stats.unsettled_balance)}
            </span>
          )}
          <span className="text-xs font-semibold text-amber-700 dark:text-amber-400 flex items-center gap-0.5 group-hover:underline">
            Reconcile <ArrowUpRight className="w-3.5 h-3.5" />
          </span>
        </div>
        <div className="mt-2 text-xs text-slate-500 dark:text-slate-400">
          Delivered COD cash awaiting settlement
        </div>
      </Link>
    </div>
  );
}
