"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Building2,
  Users,
  ShoppingBag,
  TrendingUp,
  Truck,
  Megaphone,
  MessageSquare,
  AlertTriangle,
  RefreshCw,
  ArrowRight,
  Layers,
} from "lucide-react";
import { superadminApi, PlatformOverview } from "@/lib/superadmin";

function formatBDT(n: number) {
  return `৳${Number(n || 0).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export default function AdminOverviewPage() {
  const [data, setData] = useState<PlatformOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchOverview = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await superadminApi.getOverview();
      setData(res);
    } catch (err: any) {
      setError(err?.message || "Failed to load platform overview.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOverview();
  }, []);

  if (loading && !data) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-8 w-64 bg-slate-200 dark:bg-slate-800 rounded-lg" />
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-5">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-32 bg-slate-200 dark:bg-slate-800 rounded-2xl" />
          ))}
        </div>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="p-6 rounded-2xl bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-300 text-sm">
        {error}
      </div>
    );
  }

  if (!data) return null;

  const maxTrendGmv = Math.max(...data.daily_trend.map((d) => d.gmv), 1);
  const planEntries = [
    { key: "free", label: "Free", color: "bg-slate-500" },
    { key: "starter", label: "Starter", color: "bg-sky-500" },
    { key: "growth", label: "Growth", color: "bg-indigo-500" },
    { key: "enterprise", label: "Enterprise", color: "bg-amber-500" },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Platform Executive Overview
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Cross-tenant SaaS adoption, GMV volume, and integration telemetry across ProfitPulse.
          </p>
        </div>
        <button
          type="button"
          onClick={fetchOverview}
          disabled={loading}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh Metrics</span>
        </button>
      </div>

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-5">
        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
              Workspaces (Tenants)
            </span>
            <div className="w-9 h-9 rounded-xl bg-indigo-50 dark:bg-indigo-500/10 flex items-center justify-center text-indigo-600 dark:text-indigo-400">
              <Building2 className="w-4 h-4" />
            </div>
          </div>
          <div className="text-3xl font-bold text-slate-900 dark:text-white mt-3">
            {data.total_tenants}
          </div>
          <div className="mt-2 flex flex-wrap gap-2 text-[11px] font-medium">
            <span className="text-emerald-600 dark:text-emerald-400">
              {data.active_tenants} Active
            </span>
            <span className="text-amber-600 dark:text-amber-400">
              • {data.trial_tenants} Trial
            </span>
            <span className="text-rose-600 dark:text-rose-400">
              • {data.suspended_tenants} Suspended
            </span>
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            +{data.new_tenants_last_7d} new in last 7 days
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
              Registered Users
            </span>
            <div className="w-9 h-9 rounded-xl bg-sky-50 dark:bg-sky-500/10 flex items-center justify-center text-sky-600 dark:text-sky-400">
              <Users className="w-4 h-4" />
            </div>
          </div>
          <div className="text-3xl font-bold text-slate-900 dark:text-white mt-3">
            {data.total_users}
          </div>
          <div className="mt-2 flex flex-wrap gap-2 text-[11px] font-medium">
            <span className="text-emerald-600 dark:text-emerald-400">
              {data.active_users} Active
            </span>
            <span className="text-indigo-600 dark:text-indigo-400">
              • {data.superusers_count} Super Admins
            </span>
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            +{data.new_users_last_7d} new in last 7 days
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
              Platform GMV
            </span>
            <div className="w-9 h-9 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
              <TrendingUp className="w-4 h-4" />
            </div>
          </div>
          <div className="text-3xl font-bold text-slate-900 dark:text-white mt-3">
            {formatBDT(data.total_gmv)}
          </div>
          <div className="mt-2 text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
            Delivered: {formatBDT(data.delivered_gmv)}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {data.total_orders.toLocaleString()} orders ({data.orders_today} today)
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
              Connected Channels
            </span>
            <div className="w-9 h-9 rounded-xl bg-amber-50 dark:bg-amber-500/10 flex items-center justify-center text-amber-600 dark:text-amber-400">
              <Layers className="w-4 h-4" />
            </div>
          </div>
          <div className="text-3xl font-bold text-slate-900 dark:text-white mt-3">
            {data.active_courier_integrations + data.active_meta_accounts + data.active_sms_gateways}
          </div>
          <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-600 dark:text-slate-300">
            <span className="inline-flex items-center gap-1">
              <Truck className="w-3 h-3 text-indigo-500" /> {data.active_courier_integrations} Couriers
            </span>
            <span className="inline-flex items-center gap-1">
              <Megaphone className="w-3 h-3 text-sky-500" /> {data.active_meta_accounts} Meta
            </span>
            <span className="inline-flex items-center gap-1">
              <MessageSquare className="w-3 h-3 text-emerald-500" /> {data.active_sms_gateways} SMS
            </span>
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            Tracked Ad Spend: {formatBDT(data.total_ad_spend_tracked)}
          </div>
        </div>
      </div>

      {/* Warning banner if Pathao tokens expiring */}
      {data.expiring_pathao_tokens > 0 && (
        <div className="p-4 rounded-2xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 text-xs text-amber-900 dark:text-amber-200">
            <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0" />
            <span>
              <strong>{data.expiring_pathao_tokens} Pathao OAuth token(s)</strong> are expired or
              expiring within 24 hours across tenants.
            </span>
          </div>
          <Link
            href="/admin/system"
            className="px-3 py-1.5 rounded-lg bg-amber-500 text-slate-950 text-xs font-bold hover:bg-amber-400 shrink-0"
          >
            Inspect System Ops
          </Link>
        </div>
      )}

      {/* Middle Section: 14-Day Volume Chart & Plan Distribution */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs">
          <div className="flex items-center justify-between mb-5">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                14-Day Platform GMV & Order Pulse
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Daily aggregated gross order value across all active workspaces
              </p>
            </div>
            <span className="text-xs font-semibold text-indigo-600 dark:text-indigo-400">
              {data.orders_last_7d} orders (7d)
            </span>
          </div>

          <div className="h-44 flex items-end gap-1.5 pt-4">
            {data.daily_trend.map((pt) => {
              const heightPct = Math.max(6, Math.round((pt.gmv / maxTrendGmv) * 100));
              return (
                <div
                  key={pt.date}
                  className="flex-1 flex flex-col items-center gap-1.5 group"
                  title={`${pt.date}: ${formatBDT(pt.gmv)} (${pt.orders_count} orders, +${pt.new_tenants} tenants)`}
                >
                  <div className="w-full flex items-end justify-center h-32">
                    <div
                      className="w-full max-w-[28px] rounded-t-md bg-gradient-to-t from-indigo-600 to-indigo-400 dark:from-indigo-500 dark:to-amber-400 transition-all group-hover:opacity-85"
                      style={{ height: `${pt.gmv > 0 ? heightPct : 4}%` }}
                    />
                  </div>
                  <span className="text-[10px] text-slate-400 font-mono">
                    {pt.date.slice(5)}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Plan Distribution & Couriers */}
        <div className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs flex flex-col justify-between space-y-5">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Plan Tier Distribution
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-4">
              Workspaces grouped by subscription tier
            </p>
            <div className="space-y-3">
              {planEntries.map((p) => {
                const count = data.tenants_by_plan[p.key] || 0;
                const pct = data.total_tenants > 0 ? Math.round((count / data.total_tenants) * 100) : 0;
                return (
                  <div key={p.key} className="space-y-1">
                    <div className="flex justify-between text-xs font-medium">
                      <span className="text-slate-700 dark:text-slate-300">{p.label}</span>
                      <span className="text-slate-500">
                        {count} ({pct}%)
                      </span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                      <div className={`h-full rounded-full ${p.color}`} style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="pt-4 border-t border-slate-100 dark:border-slate-800 text-xs space-y-1.5">
            <div className="font-semibold text-slate-700 dark:text-slate-300">
              Platform Activity Summary
            </div>
            <div className="flex justify-between text-slate-500">
              <span>Courier Shipments Booked</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {data.total_shipments.toLocaleString()}
              </span>
            </div>
            <div className="flex justify-between text-slate-500">
              <span>SMS Dispatched</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {data.total_sms_sent.toLocaleString()}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Top Workspaces Table */}
      <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Top Workspaces by GMV
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Highest-volume merchants currently operating on ProfitPulse
            </p>
          </div>
          <Link
            href="/admin/tenants"
            className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline inline-flex items-center gap-1"
          >
            <span>View All Tenants</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 dark:bg-slate-950/60 text-slate-500 uppercase tracking-wider font-semibold">
              <tr>
                <th className="px-6 py-3">Workspace</th>
                <th className="px-6 py-3">Plan</th>
                <th className="px-6 py-3">Status</th>
                <th className="px-6 py-3 text-right">Members</th>
                <th className="px-6 py-3 text-right">Orders</th>
                <th className="px-6 py-3 text-right">Total GMV</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.top_workspaces.map((ws) => (
                <tr key={ws.tenant_id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                  <td className="px-6 py-3.5">
                    <div className="font-semibold text-slate-900 dark:text-white">{ws.name}</div>
                    <div className="text-[11px] text-slate-400 font-mono">{ws.slug}</div>
                  </td>
                  <td className="px-6 py-3.5">
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold uppercase bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                      {ws.plan_tier}
                    </span>
                  </td>
                  <td className="px-6 py-3.5">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold capitalize ${
                        ws.status === "active"
                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                          : ws.status === "suspended"
                          ? "bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300"
                          : "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300"
                      }`}
                    >
                      {ws.status}
                    </span>
                  </td>
                  <td className="px-6 py-3.5 text-right font-medium">{ws.members_count}</td>
                  <td className="px-6 py-3.5 text-right font-medium">
                    <span className="inline-flex items-center gap-1">
                      <ShoppingBag className="w-3 h-3 text-slate-400" />
                      {ws.orders_count}
                    </span>
                  </td>
                  <td className="px-6 py-3.5 text-right font-bold text-slate-900 dark:text-white">
                    {formatBDT(ws.total_gmv)}
                  </td>
                </tr>
              ))}
              {data.top_workspaces.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-6 py-8 text-center text-slate-400">
                    No workspaces found yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
