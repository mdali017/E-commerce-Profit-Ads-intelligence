"use client";

import { backdropClose } from "@/lib/modal";
import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import {
  Search,
  Building2,
  Eye,
  ShieldAlert,
  CheckCircle2,
  X,
  RefreshCw,
  Crown,
  Truck,
  Megaphone,
  MessageSquare,
  SlidersHorizontal,
} from "lucide-react";
import {
  superadminApi,
  AdminTenantListItem,
  AdminTenantDetail,
} from "@/lib/superadmin";
import { authStorage } from "@/lib/auth";

const PLAN_OPTIONS = ["free", "starter", "growth", "enterprise"];
const PLAN_DEFAULTS_MAP: Record<string, { max_orders_per_month: number; max_team_members: number }> = {
  free: { max_orders_per_month: 250, max_team_members: 2 },
  starter: { max_orders_per_month: 1500, max_team_members: 5 },
  growth: { max_orders_per_month: 10000, max_team_members: 15 },
  enterprise: { max_orders_per_month: 100000, max_team_members: 100 },
};

function formatBDT(n: number) {
  return `৳${Number(n || 0).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export default function AdminTenantsPage() {
  const router = useRouter();
  const [tenants, setTenants] = useState<AdminTenantListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [planFilter, setPlanFilter] = useState("all");

  // Drawer state
  const [selectedTenant, setSelectedTenant] = useState<AdminTenantDetail | null>(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Governance form state inside drawer
  const [suspendReason, setSuspendReason] = useState("");
  const [editPlan, setEditPlan] = useState("free");
  const [editMaxOrders, setEditMaxOrders] = useState(250);
  const [editMaxMembers, setEditMaxMembers] = useState(2);
  const [editAiEnabled, setEditAiEnabled] = useState(true);
  const [editSmsEnabled, setEditSmsEnabled] = useState(true);
  const [applyTierDefaults, setApplyTierDefaults] = useState(true);

  const loadTenants = useCallback(async () => {
    setLoading(true);
    try {
      const res = await superadminApi.listTenants({
        search: search || undefined,
        status: statusFilter,
        plan_tier: planFilter,
        page: 1,
        limit: 50,
      });
      setTenants(res.items);
      setTotal(res.total);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, planFilter]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadTenants();
    }, 200);
    return () => clearTimeout(timer);
  }, [loadTenants]);

  const openDrawer = async (tenantId: string) => {
    setDrawerLoading(true);
    setActionMessage(null);
    setActionError(null);
    try {
      const detail = await superadminApi.getTenantDetail(tenantId);
      setSelectedTenant(detail);
      setSuspendReason(detail.suspended_reason || "");
      setEditPlan(detail.plan_tier);
      setEditMaxOrders(Number(detail.limits?.max_orders_per_month ?? 250));
      setEditMaxMembers(Number(detail.limits?.max_team_members ?? 2));
      setEditAiEnabled(Boolean(detail.limits?.ai_briefing_enabled ?? true));
      setEditSmsEnabled(Boolean(detail.limits?.sms_enabled ?? true));
      setApplyTierDefaults(false);
    } catch (err: any) {
      setActionError(err?.message || "Failed to load tenant details.");
    } finally {
      setDrawerLoading(false);
    }
  };

  const handleStatusChange = async (newStatus: "active" | "trial" | "suspended") => {
    if (!selectedTenant) return;
    setActionBusy(true);
    setActionMessage(null);
    setActionError(null);
    try {
      const updated = await superadminApi.updateTenantStatus(
        selectedTenant.id,
        newStatus,
        newStatus === "suspended" ? suspendReason || "Suspended by administrator" : undefined
      );
      setSelectedTenant(updated);
      setActionMessage(`Workspace status updated to '${updated.status}'.`);
      loadTenants();
    } catch (err: any) {
      setActionError(err?.message || "Failed to update workspace status.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSavePlan = async () => {
    if (!selectedTenant) return;
    setActionBusy(true);
    setActionMessage(null);
    setActionError(null);
    try {
      const updated = await superadminApi.updateTenantPlan(selectedTenant.id, {
        plan_tier: editPlan,
        apply_tier_defaults: applyTierDefaults,
        limits: applyTierDefaults
          ? undefined
          : {
              max_orders_per_month: editMaxOrders,
              max_team_members: editMaxMembers,
              ai_briefing_enabled: editAiEnabled,
              sms_enabled: editSmsEnabled,
            },
      });
      setSelectedTenant(updated);
      setEditMaxOrders(Number(updated.limits?.max_orders_per_month ?? 250));
      setEditMaxMembers(Number(updated.limits?.max_team_members ?? 2));
      setEditAiEnabled(Boolean(updated.limits?.ai_briefing_enabled ?? true));
      setEditSmsEnabled(Boolean(updated.limits?.sms_enabled ?? true));
      setActionMessage(`Plan updated to '${updated.plan_tier.toUpperCase()}'.`);
      loadTenants();
    } catch (err: any) {
      setActionError(err?.message || "Failed to update plan.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleImpersonate = async (tenantId: string) => {
    setActionBusy(true);
    setActionError(null);
    try {
      const imp = await superadminApi.impersonateTenant(tenantId);
      authStorage.startImpersonation(imp.access_token, {
        active: true,
        tenant_id: imp.tenant_id,
        tenant_name: imp.tenant_name,
        plan_tier: imp.plan_tier,
        read_only: imp.read_only,
        expires_in_minutes: imp.expires_in_minutes,
      });
      window.location.href = "/overview";
    } catch (err: any) {
      setActionError(err?.message || "Failed to start read-only impersonation.");
      setActionBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Tenants & Plan Governance
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Manage {total} workspaces, plan tiers, quotas, suspensions, and read-only support access.
          </p>
        </div>
        <button
          type="button"
          onClick={loadTenants}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {/* Filters */}
      <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 flex flex-col md:flex-row gap-3 items-stretch md:items-center justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search workspace name, slug, or owner email..."
            className="w-full pl-10 pr-3.5 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {["all", "active", "trial", "suspended"].map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold capitalize cursor-pointer transition-colors ${
                statusFilter === st
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700"
              }`}
            >
              {st}
            </button>
          ))}

          <select
            aria-label="Filter by plan tier"
            value={planFilter}
            onChange={(e) => setPlanFilter(e.target.value)}
            className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700"
          >
            <option value="all">All Plans</option>
            {PLAN_OPTIONS.map((p) => (
              <option key={p} value={p}>
                {p.toUpperCase()}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Tenants Table */}
      <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 dark:bg-slate-950/60 text-slate-500 uppercase tracking-wider font-semibold">
              <tr>
                <th className="px-5 py-3.5">Workspace</th>
                <th className="px-5 py-3.5">Owner</th>
                <th className="px-5 py-3.5">Plan Tier</th>
                <th className="px-5 py-3.5">Status</th>
                <th className="px-5 py-3.5">Monthly Usage</th>
                <th className="px-5 py-3.5">Integrations</th>
                <th className="px-5 py-3.5 text-right">GMV</th>
                <th className="px-5 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {tenants.map((t) => {
                const maxOrders = Number(t.limits?.max_orders_per_month ?? 250);
                return (
                  <tr
                    key={t.id}
                    className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
                  >
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-2.5">
                        <div className="w-8 h-8 rounded-lg bg-indigo-50 dark:bg-indigo-500/10 flex items-center justify-center text-indigo-600 dark:text-indigo-400 shrink-0">
                          <Building2 className="w-4 h-4" />
                        </div>
                        <div>
                          <div className="font-bold text-slate-900 dark:text-white">{t.name}</div>
                          <div className="text-[11px] text-slate-400 font-mono">{t.slug}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-slate-800 dark:text-slate-200">
                        {t.owner_name || "—"}
                      </div>
                      <div className="text-[11px] text-slate-400">{t.owner_email || "No owner"}</div>
                    </td>
                    <td className="px-5 py-3.5">
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                        {t.plan_tier}
                      </span>
                    </td>
                    <td className="px-5 py-3.5">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold capitalize ${
                          t.status === "active"
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                            : t.status === "suspended"
                            ? "bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300"
                            : "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300"
                        }`}
                      >
                        {t.status}
                      </span>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-slate-700 dark:text-slate-300">
                        {t.orders_this_month} / {maxOrders.toLocaleString()} orders
                      </div>
                      <div className="text-[11px] text-slate-400">
                        {t.members_count} team member(s)
                      </div>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-1.5">
                        <span
                          title="Meta Ads"
                          className={`p-1 rounded ${
                            t.integrations.has_meta_ads
                              ? "bg-sky-100 text-sky-700 dark:bg-sky-500/20 dark:text-sky-300"
                              : "bg-slate-100 text-slate-400 dark:bg-slate-800"
                          }`}
                        >
                          <Megaphone className="w-3 h-3" />
                        </span>
                        <span
                          title={`Couriers: ${t.integrations.courier_providers.join(", ") || "None"}`}
                          className={`p-1 rounded ${
                            t.integrations.has_courier
                              ? "bg-indigo-100 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300"
                              : "bg-slate-100 text-slate-400 dark:bg-slate-800"
                          }`}
                        >
                          <Truck className="w-3 h-3" />
                        </span>
                        <span
                          title="SMS Gateway"
                          className={`p-1 rounded ${
                            t.integrations.has_sms_gateway
                              ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300"
                              : "bg-slate-100 text-slate-400 dark:bg-slate-800"
                          }`}
                        >
                          <MessageSquare className="w-3 h-3" />
                        </span>
                      </div>
                    </td>
                    <td className="px-5 py-3.5 text-right font-bold text-slate-900 dark:text-white">
                      {formatBDT(t.total_gmv)}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleImpersonate(t.id)}
                          title="Inspect Workspace (Read-Only)"
                          className="px-2.5 py-1.5 rounded-lg bg-amber-50 hover:bg-amber-100 dark:bg-amber-500/15 dark:hover:bg-amber-500/25 text-amber-800 dark:text-amber-300 font-semibold inline-flex items-center gap-1 cursor-pointer"
                        >
                          <Eye className="w-3 h-3" />
                          <span>Inspect</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => openDrawer(t.id)}
                          className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 font-semibold inline-flex items-center gap-1 cursor-pointer"
                        >
                          <SlidersHorizontal className="w-3 h-3" />
                          <span>Manage</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}

              {!loading && tenants.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-6 py-10 text-center text-slate-400">
                    No matching workspaces found.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Tenant Management Slide-Over Drawer */}
      {(selectedTenant || drawerLoading) && (
        <div {...backdropClose(() => setSelectedTenant(null))} className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-xs">
          <div className="w-full max-w-2xl bg-white dark:bg-slate-900 h-full overflow-y-auto shadow-2xl border-l border-slate-200 dark:border-slate-800 p-6 space-y-6">
            {drawerLoading && !selectedTenant ? (
              <div className="py-12 text-center text-xs text-slate-400">
                Loading workspace telemetry...
              </div>
            ) : (
              selectedTenant && (
                <>
                  {/* Drawer Header */}
                  <div className="flex items-start justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <h2 className="text-xl font-bold text-slate-900 dark:text-white">
                          {selectedTenant.name}
                        </h2>
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-bold uppercase bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                          {selectedTenant.plan_tier}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[11px] font-semibold capitalize ${
                            selectedTenant.status === "active"
                              ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                              : selectedTenant.status === "suspended"
                              ? "bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300"
                              : "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300"
                          }`}
                        >
                          {selectedTenant.status}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 font-mono mt-1">
                        {selectedTenant.slug} • {selectedTenant.currency} • {selectedTenant.timezone}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedTenant(null)}
                      className="p-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>

                  {actionMessage && (
                    <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
                      <CheckCircle2 className="w-4 h-4 shrink-0" />
                      <span>{actionMessage}</span>
                    </div>
                  )}
                  {actionError && (
                    <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-300 flex items-center gap-2">
                      <ShieldAlert className="w-4 h-4 shrink-0" />
                      <span>{actionError}</span>
                    </div>
                  )}

                  {/* Read-only Impersonation Bar */}
                  <div className="p-4 rounded-xl bg-amber-50 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/30 flex items-center justify-between gap-4">
                    <div>
                      <div className="text-xs font-bold text-amber-900 dark:text-amber-200">
                        Support Impersonation (Read-Only)
                      </div>
                      <div className="text-[11px] text-amber-700 dark:text-amber-300/80 mt-0.5">
                        Inspect this store&apos;s live dashboard with zero mutation permissions. All
                        sessions are audit-logged.
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => handleImpersonate(selectedTenant.id)}
                      className="px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold inline-flex items-center gap-1.5 shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>Inspect Store</span>
                    </button>
                  </div>

                  {/* Usage Metrics */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
                      <div className="text-slate-400">Total GMV</div>
                      <div className="text-sm font-bold mt-0.5">
                        {formatBDT(selectedTenant.total_gmv)}
                      </div>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
                      <div className="text-slate-400">Orders (Month)</div>
                      <div className="text-sm font-bold mt-0.5">
                        {selectedTenant.orders_this_month} / {selectedTenant.orders_count}
                      </div>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
                      <div className="text-slate-400">Products / Customers</div>
                      <div className="text-sm font-bold mt-0.5">
                        {selectedTenant.products_count} / {selectedTenant.customers_count}
                      </div>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
                      <div className="text-slate-400">Ad Spend / SMS</div>
                      <div className="text-sm font-bold mt-0.5">
                        {formatBDT(selectedTenant.total_ad_spend)} • {selectedTenant.total_sms_sent}
                      </div>
                    </div>
                  </div>

                  {/* Plan & Quota Editor */}
                  <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-4">
                    <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                      <Crown className="w-4 h-4" />
                      <span>Plan Tier & Feature Limits</span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                      <div>
                        <label className="block text-slate-500 font-semibold mb-1">
                          Plan Tier
                        </label>
                        <select
                          aria-label="Select plan tier"
                          value={editPlan}
                          onChange={(e) => {
                            const nextPlan = e.target.value;
                            setEditPlan(nextPlan);
                            const defs = PLAN_DEFAULTS_MAP[nextPlan];
                            if (defs) {
                              setEditMaxOrders(defs.max_orders_per_month);
                              setEditMaxMembers(defs.max_team_members);
                            }
                            setApplyTierDefaults(true);
                          }}
                          className="w-full px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                        >
                          {PLAN_OPTIONS.map((p) => (
                            <option key={p} value={p}>
                              {p.toUpperCase()}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="flex items-end pb-2">
                        <label className="inline-flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={applyTierDefaults}
                            onChange={(e) => setApplyTierDefaults(e.target.checked)}
                            className="rounded"
                          />
                          <span className="font-medium text-slate-700 dark:text-slate-300">
                            Reset limits to tier defaults
                          </span>
                        </label>
                      </div>

                      {!applyTierDefaults && (
                        <>
                          <div>
                            <label className="block text-slate-500 font-semibold mb-1">
                              Max Orders / Month
                            </label>
                            <input
                              type="number"
                              value={editMaxOrders}
                              onChange={(e) => setEditMaxOrders(Number(e.target.value))}
                              className="w-full px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                            />
                          </div>
                          <div>
                            <label className="block text-slate-500 font-semibold mb-1">
                              Max Team Members
                            </label>
                            <input
                              type="number"
                              value={editMaxMembers}
                              onChange={(e) => setEditMaxMembers(Number(e.target.value))}
                              className="w-full px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                            />
                          </div>
                          <label className="inline-flex items-center gap-2 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={editAiEnabled}
                              onChange={(e) => setEditAiEnabled(e.target.checked)}
                            />
                            <span>AI Business Analyst Enabled</span>
                          </label>
                          <label className="inline-flex items-center gap-2 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={editSmsEnabled}
                              onChange={(e) => setEditSmsEnabled(e.target.checked)}
                            />
                            <span>SMS Automation Enabled</span>
                          </label>
                        </>
                      )}
                    </div>

                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={handleSavePlan}
                      className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                    >
                      Save Plan & Limits
                    </button>
                  </div>

                  {/* Status / Suspension Controls */}
                  <div className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 space-y-3 text-xs">
                    <div className="font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                      Workspace Status Controls
                    </div>
                    <input
                      type="text"
                      value={suspendReason}
                      onChange={(e) => setSuspendReason(e.target.value)}
                      placeholder="Reason (used when suspending workspace)..."
                      className="w-full px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                    />
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={actionBusy || selectedTenant.status === "active"}
                        onClick={() => handleStatusChange("active")}
                        className="px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold disabled:opacity-40 cursor-pointer"
                      >
                        Activate
                      </button>
                      <button
                        type="button"
                        disabled={actionBusy || selectedTenant.status === "trial"}
                        onClick={() => handleStatusChange("trial")}
                        className="px-3.5 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold disabled:opacity-40 cursor-pointer"
                      >
                        Mark Trial
                      </button>
                      <button
                        type="button"
                        disabled={actionBusy || selectedTenant.status === "suspended"}
                        onClick={() => handleStatusChange("suspended")}
                        className="px-3.5 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-semibold disabled:opacity-40 cursor-pointer"
                      >
                        Suspend Workspace
                      </button>
                    </div>
                  </div>

                  {/* Masked Integration Health */}
                  <div className="space-y-2 text-xs">
                    <div className="font-bold uppercase tracking-wider text-slate-500">
                      Integrations Health (Secrets Masked)
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 space-y-2">
                      <div>
                        <span className="font-semibold">Couriers: </span>
                        {selectedTenant.courier_integrations.length === 0
                          ? "None configured"
                          : selectedTenant.courier_integrations
                              .map(
                                (c) =>
                                  `${c.provider.toUpperCase()} (${c.is_active ? "Active" : "Paused"}${
                                    c.is_sandbox ? ", Sandbox" : ""
                                  })`
                              )
                              .join(" • ")}
                      </div>
                      <div>
                        <span className="font-semibold">Meta Ads: </span>
                        {selectedTenant.meta_integrations.length === 0
                          ? "None connected"
                          : selectedTenant.meta_integrations
                              .map((m) => `${m.name} (${m.account_id})`)
                              .join(" • ")}
                      </div>
                      <div>
                        <span className="font-semibold">SMS Gateway: </span>
                        {selectedTenant.sms_integrations.length === 0
                          ? "None configured"
                          : selectedTenant.sms_integrations
                              .map((s) => `${s.provider} (Sender: ${s.sender_id}, Bal: ৳${s.remaining_balance})`)
                              .join(" • ")}
                      </div>
                    </div>
                  </div>

                  {/* Team Members */}
                  <div className="space-y-2 text-xs">
                    <div className="font-bold uppercase tracking-wider text-slate-500">
                      Workspace Members ({selectedTenant.members.length})
                    </div>
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800">
                      {selectedTenant.members.map((m) => (
                        <div key={m.membership_id} className="px-3.5 py-2.5 flex items-center justify-between">
                          <div>
                            <div className="font-semibold text-slate-800 dark:text-slate-200">
                              {m.full_name || m.email}
                            </div>
                            <div className="text-[11px] text-slate-400">{m.email}</div>
                          </div>
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold uppercase bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                            {m.role}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )
            )}
          </div>
        </div>
      )}
    </div>
  );
}
