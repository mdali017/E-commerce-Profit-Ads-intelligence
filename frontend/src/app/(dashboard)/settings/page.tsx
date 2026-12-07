"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Globe,
  KeyRound,
  Layers,
  Loader2,
  Megaphone,
  MessageSquare,
  PlugZap,
  RefreshCw,
  ShieldCheck,
  Truck,
  Unplug,
  UserCog,
  Wallet,
} from "lucide-react";
import { authStorage } from "@/lib/auth";
import {
  ConnectedIntegrationItem,
  workspacesApi,
} from "@/lib/workspaces";

function clearOverviewSessionCache() {
  if (typeof window === "undefined") return;
  try {
    for (let i = sessionStorage.length - 1; i >= 0; i--) {
      const k = sessionStorage.key(i);
      if (k && k.startsWith("profitpulse_overview_cache_")) {
        sessionStorage.removeItem(k);
      }
    }
  } catch {
    // ignore storage errors
  }
}

export default function SettingsPage() {
  const [tenantId, setTenantId] = useState<string | null>(null);
  const [integrations, setIntegrations] = useState<ConnectedIntegrationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [impersonating, setImpersonating] = useState(false);
  const [confirmKey, setConfirmKey] = useState<string | null>(null);
  const [disconnectingKey, setDisconnectingKey] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const loadIntegrations = async (explicitTenantId?: string) => {
    setLoading(true);
    try {
      let tid = explicitTenantId || authStorage.getActiveTenantId();
      if (!tid) {
        const list = await workspacesApi.listMine();
        if (list.length > 0) {
          tid = list[0].tenant_id;
          authStorage.setActiveTenantId(tid);
        }
      }
      if (!tid) {
        setIntegrations([]);
        return;
      }
      setTenantId(tid);
      const res = await workspacesApi.listIntegrations(tid);
      setIntegrations(res.items || []);
    } catch (err: any) {
      setFeedback({
        type: "error",
        text: err.message || "Failed to load connected workspace integrations.",
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setImpersonating(authStorage.isImpersonating());
    loadIntegrations();
  }, []);

  const handleDisconnect = async (item: ConnectedIntegrationItem) => {
    if (!tenantId || impersonating) return;
    const key = `${item.category}:${item.id}`;
    setDisconnectingKey(key);
    setFeedback(null);
    try {
      const res = await workspacesApi.disconnectIntegration(
        tenantId,
        item.category,
        item.id
      );
      clearOverviewSessionCache();
      setConfirmKey(null);
      setFeedback({
        type: "success",
        text: res.message || `Disconnected ${item.name}.`,
      });
      await loadIntegrations(tenantId);
    } catch (err: any) {
      setFeedback({
        type: "error",
        text: err.message || `Failed to disconnect ${item.name}.`,
      });
    } finally {
      setDisconnectingKey(null);
    }
  };

  const categoryMeta: Record<
    string,
    { label: string; icon: typeof Globe; badgeClass: string; iconBg: string }
  > = {
    store: {
      label: "Website / Store",
      icon: Globe,
      badgeClass:
        "bg-purple-50 text-purple-700 dark:bg-purple-500/15 dark:text-purple-300",
      iconBg: "bg-purple-50 text-purple-600 dark:bg-purple-500/15 dark:text-purple-300",
    },
    meta_ads: {
      label: "Meta Ads",
      icon: Megaphone,
      badgeClass: "bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300",
      iconBg: "bg-blue-50 text-blue-600 dark:bg-blue-500/15 dark:text-blue-300",
    },
    courier: {
      label: "Courier API",
      icon: Truck,
      badgeClass:
        "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300",
      iconBg: "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300",
    },
    sms: {
      label: "SMS Gateway",
      icon: MessageSquare,
      badgeClass: "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300",
      iconBg: "bg-amber-50 text-amber-600 dark:bg-amber-500/15 dark:text-amber-300",
    },
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Workspace Settings &amp; Integrations
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
          Manage connected stores, Meta Ads, courier integrations (Steadfast, Pathao, eCourier), COD payout controls, and workspace access.
        </p>
      </div>

      {/* Connected Integrations & Channels Manager */}
      <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-emerald-50 dark:bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
              <PlugZap className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                  Connected Integrations
                </h2>
                <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                  {integrations.length} Active
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                All connected stores, ad accounts, couriers, and SMS gateways in this workspace. Disconnect any channel anytime without deleting historical P&amp;L records.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => loadIntegrations(tenantId || undefined)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors cursor-pointer disabled:opacity-50 self-start sm:self-auto"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        </div>

        {feedback && (
          <div
            className={`mx-5 mt-4 p-3.5 rounded-xl border text-xs flex items-center gap-2.5 ${
              feedback.type === "success"
                ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-900 text-emerald-700 dark:text-emerald-300"
                : "bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-900 text-rose-600 dark:text-rose-400"
            }`}
          >
            {feedback.type === "success" ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : (
              <AlertCircle className="w-4 h-4 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
        )}

        <div className="p-5">
          {loading ? (
            <div className="py-8 flex items-center justify-center gap-2 text-xs text-slate-500 dark:text-slate-400">
              <Loader2 className="w-4 h-4 animate-spin text-emerald-500" />
              <span>Loading connected services...</span>
            </div>
          ) : integrations.length === 0 ? (
            <div className="py-8 px-4 rounded-xl border border-dashed border-slate-200 dark:border-slate-800 text-center space-y-2.5">
              <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
                No connected integrations in this workspace yet
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400 max-w-md mx-auto">
                Connect your WooCommerce/Shopify website, Meta Ads account, or Steadfast/Pathao courier API to see and manage them here.
              </p>
              <div className="pt-1 flex flex-wrap items-center justify-center gap-2">
                <Link
                  href="/overview"
                  className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors"
                >
                  Open Setup Hub
                </Link>
                <Link
                  href="/settings/couriers"
                  className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-semibold transition-colors"
                >
                  Configure Couriers
                </Link>
              </div>
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800 rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
              {integrations.map((item) => {
                const key = `${item.category}:${item.id}`;
                const meta = categoryMeta[item.category] || categoryMeta.store;
                const Icon = meta.icon;
                const isConfirming = confirmKey === key;
                const isBusy = disconnectingKey === key;

                return (
                  <div
                    key={key}
                    className="px-4 py-3.5 bg-white dark:bg-slate-900/60 hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                  >
                    <div className="flex items-start sm:items-center gap-3 min-w-0">
                      <div
                        className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${meta.iconBg}`}
                      >
                        <Icon className="w-4 h-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
                            {item.name}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${meta.badgeClass}`}
                          >
                            {meta.label}
                          </span>
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                            Connected
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                          {item.detail && (
                            <span className="font-mono text-[11px] truncate max-w-md">
                              {item.detail}
                            </span>
                          )}
                          {item.connected_at && (
                            <span className="text-[11px]">
                              Connected {new Date(item.connected_at).toLocaleDateString()}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
                      <Link
                        href={item.manage_href}
                        className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                      >
                        Manage
                      </Link>

                      {!impersonating && (
                        isConfirming ? (
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleDisconnect(item)}
                              className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-60"
                            >
                              {isBusy ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <Unplug className="w-3.5 h-3.5" />
                              )}
                              <span>{isBusy ? "Disconnecting..." : "Confirm"}</span>
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => setConfirmKey(null)}
                              className="px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmKey(key)}
                            className="px-3 py-1.5 rounded-lg border border-rose-200 dark:border-rose-900/60 bg-rose-50/70 dark:bg-rose-950/30 text-rose-600 dark:text-rose-400 hover:bg-rose-100 dark:hover:bg-rose-950/60 text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer"
                          >
                            <Unplug className="w-3.5 h-3.5" />
                            <span>Disconnect</span>
                          </button>
                        )
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* Integration Hub Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
        <Link
          href="/settings/couriers"
          className="group p-5 rounded-2xl bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-500/30 hover:border-indigo-400 dark:hover:border-indigo-400 transition-all shadow-xs flex flex-col justify-between"
        >
          <div>
            <div className="flex items-center justify-between mb-3">
              <div className="w-10 h-10 rounded-xl bg-indigo-50 dark:bg-indigo-500/10 flex items-center justify-center text-indigo-600 dark:text-indigo-400">
                <Truck className="w-5 h-5" />
              </div>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300">
                Active Integration
              </span>
            </div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition-colors">
              Courier APIs &amp; Webhooks
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1.5 leading-relaxed">
              Configure Steadfast, Pathao OAuth 2.0, and eCourier credentials, test connections,
              copy webhook URLs, and trigger polling sync.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs font-semibold text-indigo-600 dark:text-indigo-400">
            <span>Manage Courier Connections</span>
            <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
          </div>
        </Link>

        <Link
          href="/couriers/settlements"
          className="group p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 hover:border-emerald-300 dark:hover:border-emerald-500/40 transition-all shadow-xs flex flex-col justify-between"
        >
          <div>
            <div className="flex items-center justify-between mb-3">
              <div className="w-10 h-10 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
                <Wallet className="w-5 h-5" />
              </div>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                Reconciliation
              </span>
            </div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white group-hover:text-emerald-600 dark:group-hover:text-emerald-400 transition-colors">
              COD Settlements &amp; Payouts
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1.5 leading-relaxed">
              Match delivered COD parcels against bank deposits, courier fees, and net cash
              payouts across all couriers.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs font-semibold text-emerald-600 dark:text-emerald-400">
            <span>Open Settlement Ledger</span>
            <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
          </div>
        </Link>

        <Link
          href="/couriers/analytics"
          className="group p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 hover:border-violet-300 dark:hover:border-violet-500/40 transition-all shadow-xs flex flex-col justify-between"
        >
          <div>
            <div className="flex items-center justify-between mb-3">
              <div className="w-10 h-10 rounded-xl bg-violet-50 dark:bg-violet-500/10 flex items-center justify-center text-violet-600 dark:text-violet-400">
                <BarChart3 className="w-5 h-5" />
              </div>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                Intelligence
              </span>
            </div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white group-hover:text-violet-600 dark:group-hover:text-violet-400 transition-colors">
              Courier Delivery &amp; Cost Analytics
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1.5 leading-relaxed">
              Compare Steadfast vs Pathao vs eCourier delivery success rate, return ratios, and
              city-level SLA speed.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs font-semibold text-violet-600 dark:text-violet-400">
            <span>View Performance Reports</span>
            <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
          </div>
        </Link>
      </div>

      {/* Existing Workspace Modules */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Link
          href="/settings/workspace"
          className="group p-5 border border-emerald-200 dark:border-emerald-500/30 hover:border-emerald-400 dark:hover:border-emerald-400 rounded-2xl bg-white dark:bg-slate-900/50 space-y-2 transition-all flex flex-col justify-between"
        >
          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-800 dark:text-slate-100 group-hover:text-emerald-600 dark:group-hover:text-emerald-400">
                <ShieldCheck className="w-4 h-4 text-emerald-500" />
                Workspace, Team &amp; Plan
              </div>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                RBAC &amp; Quotas
              </span>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Manage team members, assign RBAC roles, edit currency/date basis, and track plan limits.
            </p>
          </div>
          <div className="pt-2 text-xs font-semibold text-emerald-600 dark:text-emerald-400 flex items-center justify-between">
            <span>Manage Workspace &amp; Team</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
          </div>
        </Link>

        <Link
          href="/settings/account"
          className="group p-5 border border-indigo-200 dark:border-indigo-500/30 hover:border-indigo-400 dark:hover:border-indigo-400 rounded-2xl bg-white dark:bg-slate-900/50 space-y-2 transition-all flex flex-col justify-between"
        >
          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-800 dark:text-slate-100 group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                <UserCog className="w-4 h-4 text-indigo-500" />
                Profile &amp; Account Security
              </div>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                Security
              </span>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Update your name, contact phone number, and rotate your account login password.
            </p>
          </div>
          <div className="pt-2 text-xs font-semibold text-indigo-600 dark:text-indigo-400 flex items-center justify-between">
            <span>Manage Profile &amp; Password</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
          </div>
        </Link>

        <Link
          href="/ads"
          className="p-5 border border-slate-200 dark:border-slate-800 rounded-2xl bg-white dark:bg-slate-900/50 space-y-2 hover:border-slate-300 dark:hover:border-slate-700 transition-colors"
        >
          <div className="flex items-center gap-2 text-sm font-bold text-slate-800 dark:text-slate-100">
            <Layers className="w-4 h-4 text-blue-500" />
            Meta Ads Attribution
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Manage Meta ad accounts, daily spend sync, and UTM order matching.
          </p>
        </Link>

        <Link
          href="/orders"
          className="p-5 border border-slate-200 dark:border-slate-800 rounded-2xl bg-white dark:bg-slate-900/50 space-y-2 hover:border-slate-300 dark:hover:border-slate-700 transition-colors"
        >
          <div className="flex items-center gap-2 text-sm font-bold text-slate-800 dark:text-slate-100">
            <KeyRound className="w-4 h-4 text-amber-500" />
            Order Dispatch Pipeline
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Inspect fraud risk scores and dispatch confirmed orders individually or in bulk.
          </p>
        </Link>
      </div>
    </div>
  );
}
