"use client";

import { useEffect, useState } from "react";
import {
  Database,
  Server,
  Truck,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  Play,
  Clock,
} from "lucide-react";
import { superadminApi, SystemHealth } from "@/lib/superadmin";

export default function AdminSystemPage() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncBusy, setSyncBusy] = useState<string | null>(null);
  const [syncResult, setSyncResult] = useState<string | null>(null);

  const loadHealth = async () => {
    setLoading(true);
    try {
      const res = await superadminApi.getSystemHealth();
      setHealth(res);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHealth();
  }, []);

  const handleSync = async (syncType: "ecourier_poll" | "pathao_refresh") => {
    setSyncBusy(syncType);
    setSyncResult(null);
    try {
      const res = await superadminApi.triggerCourierSync(syncType);
      setSyncResult(
        `Job ${res.job_id} (${res.sync_type}) completed: ${JSON.stringify(res.summary)}`
      );
      setSyncBusy(null);
      await loadHealth();
    } catch (err: any) {
      setSyncResult(`Sync failed: ${err?.message || "Unknown error"}`);
    } finally {
      setSyncBusy(null);
    }
  };

  if (loading && !health) {
    return <div className="p-8 text-xs text-slate-400">Loading infrastructure health...</div>;
  }

  if (!health) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            System Health & Background Ops
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Live database latency, cache layer, courier OAuth tokens, and background sync controls.
          </p>
        </div>
        <button
          type="button"
          onClick={loadHealth}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Re-Check Health</span>
        </button>
      </div>

      {/* Infrastructure Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase">Database Engine</span>
            <Database className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="mt-3 text-xl font-bold text-slate-900 dark:text-white capitalize">
            {health.database_status}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Dialect: <span className="font-mono">{health.database_dialect}</span> •{" "}
            {health.database_latency_ms} ms
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase">Cache & Queue</span>
            <Server className="w-4 h-4 text-indigo-500" />
          </div>
          <div className="mt-3 text-xl font-bold text-slate-900 dark:text-white capitalize">
            {health.redis_status.replace("_", " ")}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Mode: <span className="font-mono">{health.redis_mode}</span> • Env:{" "}
            {health.environment}
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase">Active Couriers</span>
            <Truck className="w-4 h-4 text-amber-500" />
          </div>
          <div className="mt-3 text-xl font-bold text-slate-900 dark:text-white">
            {health.total_active_couriers} Connections
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {Object.entries(health.courier_breakdown)
              .map(([k, v]) => `${k}: ${v}`)
              .join(" • ") || "None active"}
          </div>
        </div>
      </div>

      {/* Global Sync Triggers */}
      <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Manual Cross-Tenant Sync Controls
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Trigger platform-wide courier polling or proactive Pathao OAuth token renewal.
            </p>
          </div>
          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={syncBusy !== null}
              onClick={() => handleSync("ecourier_poll")}
              className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold inline-flex items-center gap-2 cursor-pointer disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{syncBusy === "ecourier_poll" ? "Polling..." : "Poll Active eCourier"}</span>
            </button>
            <button
              type="button"
              disabled={syncBusy !== null}
              onClick={() => handleSync("pathao_refresh")}
              className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold inline-flex items-center gap-2 cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${syncBusy === "pathao_refresh" ? "animate-spin" : ""}`} />
              <span>Refresh Expiring Pathao Tokens</span>
            </button>
          </div>
        </div>

        {syncResult && (
          <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs font-mono text-slate-700 dark:text-slate-300">
            {syncResult}
          </div>
        )}
      </div>

      {/* Alerts: Expiring Pathao & Stale Meta */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-500" />
            <h3 className="text-sm font-bold">
              Pathao OAuth Token Alerts ({health.expiring_pathao_tokens.length})
            </h3>
          </div>
          <div className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
            {health.expiring_pathao_tokens.length === 0 ? (
              <div className="p-6 text-center text-emerald-600 dark:text-emerald-400 flex items-center justify-center gap-2">
                <CheckCircle2 className="w-4 h-4" />
                <span>All active Pathao tokens are healthy.</span>
              </div>
            ) : (
              health.expiring_pathao_tokens.map((t) => (
                <div key={t.tenant_id} className="px-5 py-3 flex items-center justify-between">
                  <div>
                    <div className="font-semibold">{t.tenant_name}</div>
                    <div className="text-[11px] text-slate-400">
                      {t.is_sandbox ? "Sandbox" : "Live"} • Exp:{" "}
                      {t.token_expires_at
                        ? new Date(t.token_expires_at).toLocaleString()
                        : "Not issued"}
                    </div>
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-bold uppercase bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
                    {t.status}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center gap-2">
            <Clock className="w-4 h-4 text-sky-500" />
            <h3 className="text-sm font-bold">
              Stale Meta Ad Accounts ({health.stale_meta_accounts.length})
            </h3>
          </div>
          <div className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
            {health.stale_meta_accounts.length === 0 ? (
              <div className="p-6 text-center text-emerald-600 dark:text-emerald-400 flex items-center justify-center gap-2">
                <CheckCircle2 className="w-4 h-4" />
                <span>All active Meta Ad accounts synced within 24 hours.</span>
              </div>
            ) : (
              health.stale_meta_accounts.map((m) => (
                <div key={`${m.tenant_id}-${m.account_id}`} className="px-5 py-3 flex items-center justify-between">
                  <div>
                    <div className="font-semibold">
                      {m.tenant_name} — {m.name}
                    </div>
                    <div className="text-[11px] text-slate-400 font-mono">{m.account_id}</div>
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold uppercase bg-slate-100 dark:bg-slate-800">
                    {m.status}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Recent Jobs */}
      <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800">
          <h3 className="text-sm font-bold">Recent Background & Admin Jobs</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 dark:bg-slate-950/60 text-slate-500 uppercase font-semibold">
              <tr>
                <th className="px-5 py-3">Job ID</th>
                <th className="px-5 py-3">Type</th>
                <th className="px-5 py-3">Status</th>
                <th className="px-5 py-3">Progress</th>
                <th className="px-5 py-3">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {health.recent_jobs.map((j) => (
                <tr key={j.job_id}>
                  <td className="px-5 py-3 font-mono">{j.job_id}</td>
                  <td className="px-5 py-3 font-semibold">{j.type}</td>
                  <td className="px-5 py-3 uppercase font-bold text-emerald-600 dark:text-emerald-400">
                    {j.status}
                  </td>
                  <td className="px-5 py-3">{j.progress}%</td>
                  <td className="px-5 py-3 text-slate-400">{j.updated_at}</td>
                </tr>
              ))}
              {health.recent_jobs.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-5 py-6 text-center text-slate-400">
                    No recent in-memory background jobs recorded in this worker session.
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
