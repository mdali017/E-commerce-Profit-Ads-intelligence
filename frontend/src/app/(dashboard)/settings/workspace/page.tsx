"use client";

import { backdropClose } from "@/lib/modal";
import { useEffect, useState, useCallback } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Building2,
  CheckCircle2,
  Crown,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { authStorage } from "@/lib/auth";
import {
  workspacesApi,
  WorkspaceMemberDetail,
  WorkspaceUsageResponse,
} from "@/lib/workspaces";
import { Role, Workspace } from "@/types";

const CURRENCIES = ["BDT", "USD", "INR", "GBP", "EUR"];
const TIMEZONES = ["Asia/Dhaka", "UTC", "Asia/Kolkata", "Asia/Dubai", "Europe/London"];
const ROLE_DESCRIPTIONS: { role: Role; label: string; summary: string }[] = [
  {
    role: "owner",
    label: "Owner",
    summary: "Full store control, workspace settings, member management & billing.",
  },
  {
    role: "admin",
    label: "Admin",
    summary: "Manage products, orders, couriers, ads, finance & invite non-owner team.",
  },
  {
    role: "marketer",
    label: "Marketer",
    summary: "Connect Meta Ads, sync campaigns, analyze ROAS & executive insights.",
  },
  {
    role: "operator",
    label: "Operator",
    summary: "Confirm orders, dispatch parcels to couriers & handle tracking.",
  },
  {
    role: "accountant",
    label: "Accountant",
    summary: "Manage P&L expenses, COGS backfill & COD settlement reconciliation.",
  },
];

export default function WorkspaceSettingsPage() {
  const [tenantId, setTenantId] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [usage, setUsage] = useState<WorkspaceUsageResponse | null>(null);
  const [members, setMembers] = useState<WorkspaceMemberDetail[]>([]);
  const [myRole, setMyRole] = useState<Role>("owner");
  const [isImpersonating, setIsImpersonating] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Settings form state
  const [wsName, setWsName] = useState("");
  const [wsCurrency, setWsCurrency] = useState("BDT");
  const [wsTimezone, setWsTimezone] = useState("Asia/Dhaka");
  const [wsDateBasis, setWsDateBasis] = useState("order_date");
  const [usdRate, setUsdRate] = useState("");
  const [deliveryFee, setDeliveryFee] = useState("");
  const [returnFee, setReturnFee] = useState("");
  const [applyRateToPast, setApplyRateToPast] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);

  // Invite form state
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<Role>("operator");
  const [inviting, setInviting] = useState(false);
  const [busyMemberId, setBusyMemberId] = useState<string | null>(null);

  // Create new workspace modal state
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [newWsName, setNewWsName] = useState("");
  const [newWsCurrency, setNewWsCurrency] = useState("BDT");
  const [newWsTimezone, setNewWsTimezone] = useState("Asia/Dhaka");
  const [creatingWs, setCreatingWs] = useState(false);

  const currentUser = authStorage.getUser();

  const fillProfitSettings = useCallback((ws: Workspace) => {
    const asText = (value?: number | null) => (value === null || value === undefined ? "" : String(Number(value)));
    setUsdRate(asText(ws.usd_rate));
    setDeliveryFee(asText(ws.default_delivery_fee));
    setReturnFee(asText(ws.default_return_fee));
    setApplyRateToPast(false);
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const imp = authStorage.isImpersonating();
      setIsImpersonating(imp);

      const memberships = await workspacesApi.listMine();
      const storedTid = authStorage.getActiveTenantId();
      const activeMembership =
        memberships.find((m) => m.tenant_id === storedTid) || memberships[0];

      if (!activeMembership) {
        setError("No active workspace found.");
        return;
      }

      const activeId = activeMembership.tenant_id;
      authStorage.setActiveTenantId(activeId);
      setTenantId(activeId);
      setMyRole(activeMembership.role);

      const [wsRes, usageRes, memRes] = await Promise.all([
        workspacesApi.get(activeId),
        workspacesApi.getUsage(activeId),
        workspacesApi.listMembers(activeId),
      ]);

      setWorkspace(wsRes);
      setWsName(wsRes.name);
      setWsCurrency(wsRes.currency);
      setWsTimezone(wsRes.timezone);
      setWsDateBasis(wsRes.date_basis || "order_date");
      fillProfitSettings(wsRes);
      setUsage(usageRes);
      setMembers(memRes);
    } catch (err: any) {
      setError(err?.message || "Failed to load workspace details.");
    } finally {
      setLoading(false);
    }
  }, [fillProfitSettings]);

  useEffect(() => {
    loadWorkspaceData();
  }, [loadWorkspaceData]);

  const canManage = (myRole === "owner" || myRole === "admin") && !isImpersonating;

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || !canManage) return;
    setSavingSettings(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const updated = await workspacesApi.update(tenantId, {
        name: wsName.trim(),
        currency: wsCurrency,
        timezone: wsTimezone,
        date_basis: wsDateBasis,
        usd_rate: usdRate.trim() === "" ? null : Number(usdRate),
        default_delivery_fee: deliveryFee.trim() === "" ? null : Number(deliveryFee),
        default_return_fee: returnFee.trim() === "" ? null : Number(returnFee),
        apply_usd_rate_to_past: applyRateToPast,
      });
      setWorkspace(updated);
      fillProfitSettings(updated);
      setSuccessMsg("Workspace preferences saved successfully.");
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("tenantChanged", { detail: updated.id }));
      }
    } catch (err: any) {
      setError(err?.message || "Failed to update workspace settings.");
    } finally {
      setSavingSettings(false);
    }
  };

  const handleInviteMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || !canManage || !inviteEmail.trim()) return;
    setInviting(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await workspacesApi.addMember(tenantId, {
        email: inviteEmail.trim(),
        role: inviteRole,
      });
      setInviteEmail("");
      setSuccessMsg(`Added '${inviteEmail.trim()}' to this workspace as ${inviteRole}.`);
      await loadWorkspaceData();
    } catch (err: any) {
      setError(err?.message || "Failed to add workspace member.");
    } finally {
      setInviting(false);
    }
  };

  const handleRoleChange = async (membershipId: string, nextRole: Role) => {
    if (!tenantId || !canManage) return;
    setBusyMemberId(membershipId);
    setError(null);
    setSuccessMsg(null);
    try {
      await workspacesApi.updateMemberRole(tenantId, membershipId, nextRole);
      setSuccessMsg("Team member role updated.");
      await loadWorkspaceData();
    } catch (err: any) {
      setError(err?.message || "Failed to update member role.");
    } finally {
      setBusyMemberId(null);
    }
  };

  const handleRemoveMember = async (membershipId: string, email?: string | null) => {
    if (!tenantId || !canManage) return;
    setBusyMemberId(membershipId);
    setError(null);
    setSuccessMsg(null);
    try {
      await workspacesApi.removeMember(tenantId, membershipId);
      setSuccessMsg(`Removed ${email || "member"} from this workspace.`);
      await loadWorkspaceData();
    } catch (err: any) {
      setError(err?.message || "Failed to remove team member.");
    } finally {
      setBusyMemberId(null);
    }
  };

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newWsName.trim() || isImpersonating) return;
    setCreatingWs(true);
    setError(null);
    try {
      const created = await workspacesApi.create({
        name: newWsName.trim(),
        currency: newWsCurrency,
        timezone: newWsTimezone,
      });
      authStorage.setActiveTenantId(created.id);
      setIsCreateModalOpen(false);
      setNewWsName("");
      window.location.reload();
    } catch (err: any) {
      setError(err?.message || "Failed to create workspace.");
      setCreatingWs(false);
    }
  };

  if (loading && !workspace) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-8 w-72 bg-slate-200 dark:bg-slate-800 rounded-lg" />
        <div className="h-44 bg-slate-200 dark:bg-slate-800 rounded-2xl" />
        <div className="h-72 bg-slate-200 dark:bg-slate-800 rounded-2xl" />
      </div>
    );
  }

  const maxOrders = Number(usage?.limits?.max_orders_per_month ?? 250);
  const maxMembers = Number(usage?.limits?.max_team_members ?? 2);
  const ordersPct = usage?.orders_usage_percent ?? 0;
  const membersPct = usage?.members_usage_percent ?? 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <Link
            href="/settings"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 dark:hover:text-white mb-2"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Back to Settings Hub</span>
          </Link>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Workspace, Team & Plan Limits
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Configure store preferences, manage RBAC team access, and monitor your plan quotas.
          </p>
        </div>

        {!isImpersonating && (
          <button
            type="button"
            onClick={() => setIsCreateModalOpen(true)}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold shadow-sm cursor-pointer shrink-0"
          >
            <Plus className="w-4 h-4" />
            <span>New Workspace</span>
          </button>
        )}
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-300 flex items-center gap-2.5">
          <ShieldAlert className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {successMsg && (
        <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-700 dark:text-emerald-300 flex items-center gap-2.5">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{successMsg}</span>
        </div>
      )}

      {/* Plan Tier & Usage Meter */}
      {usage && (
        <div className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-indigo-50 dark:bg-indigo-500/15 flex items-center justify-center text-indigo-600 dark:text-indigo-400">
                <Crown className="w-5 h-5" />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-bold text-slate-900 dark:text-white">
                    {usage.name}
                  </h2>
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase bg-indigo-50 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300">
                    {usage.plan_tier} Plan
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold capitalize bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                    {usage.status}
                  </span>
                </div>
                <p className="text-xs text-slate-400 font-mono mt-0.5">
                  Slug: {usage.slug} • Your Role: <span className="uppercase font-semibold">{myRole}</span>
                </p>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {/* Monthly Orders Quota */}
            <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-300">
                  Monthly Orders Quota
                </span>
                <span className="font-bold text-slate-900 dark:text-white">
                  {usage.usage.orders_this_month.toLocaleString()} / {maxOrders.toLocaleString()} ({ordersPct}%)
                </span>
              </div>
              <div className="w-full h-2.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all ${
                    ordersPct >= 95
                      ? "bg-rose-500"
                      : ordersPct >= 75
                      ? "bg-amber-500"
                      : "bg-emerald-500"
                  }`}
                  style={{ width: `${Math.max(2, ordersPct)}%` }}
                />
              </div>
              <p className="text-[11px] text-slate-400">
                Total lifetime orders: {usage.usage.total_orders.toLocaleString()} • Products: {usage.usage.products_count}
              </p>
            </div>

            {/* Team Seats Quota */}
            <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-300">
                  Team Member Seats
                </span>
                <span className="font-bold text-slate-900 dark:text-white">
                  {usage.usage.team_members_count} / {maxMembers} ({membersPct}%)
                </span>
              </div>
              <div className="w-full h-2.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all ${
                    membersPct >= 100 ? "bg-rose-500" : "bg-indigo-500"
                  }`}
                  style={{ width: `${Math.max(4, membersPct)}%` }}
                />
              </div>
              <p className="text-[11px] text-slate-400">
                Active Meta Accounts: {usage.usage.active_meta_accounts} • Active Couriers: {usage.usage.active_couriers}
              </p>
            </div>
          </div>

          {/* Feature Entitlements */}
          <div className="flex flex-wrap gap-2 pt-1 text-[11px]">
            {[
              { key: "ai_briefing_enabled", label: "AI Business Analyst" },
              { key: "sms_enabled", label: "SMS Automation" },
              { key: "meta_ads_enabled", label: "Meta Ads Sync" },
              { key: "courier_sync_enabled", label: "Courier Integration" },
            ].map((feat) => {
              const enabled = usage.limits?.[feat.key] !== false;
              return (
                <span
                  key={feat.key}
                  className={`px-2.5 py-1 rounded-full font-semibold border ${
                    enabled
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:border-emerald-500/30"
                      : "bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700"
                  }`}
                >
                  {feat.label}: {enabled ? "Included" : "Disabled"}
                </span>
              );
            })}
          </div>
        </div>
      )}

      {/* Workspace General Preferences */}
      <form
        onSubmit={handleSaveSettings}
        className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs space-y-4"
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Building2 className="w-4 h-4 text-emerald-500" />
            <span>Workspace General Settings</span>
          </div>
          {!canManage && (
            <span className="text-[11px] font-semibold text-amber-600 dark:text-amber-400">
              {isImpersonating ? "Read-Only Support Mode" : "Requires Owner or Admin role to edit"}
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs">
          <div>
            <label className="block text-slate-500 font-semibold mb-1.5">Workspace Name</label>
            <input
              type="text"
              required
              disabled={!canManage}
              value={wsName}
              onChange={(e) => setWsName(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 disabled:opacity-60"
            />
          </div>

          <div>
            <label className="block text-slate-500 font-semibold mb-1.5">Base Currency</label>
            <select
              aria-label="Base Currency"
              disabled={!canManage}
              value={wsCurrency}
              onChange={(e) => setWsCurrency(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 disabled:opacity-60"
            >
              {CURRENCIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-slate-500 font-semibold mb-1.5">Timezone</label>
            <select
              aria-label="Timezone"
              disabled={!canManage}
              value={wsTimezone}
              onChange={(e) => setWsTimezone(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 disabled:opacity-60"
            >
              {TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-slate-500 font-semibold mb-1.5">P&L Date Basis</label>
            <select
              aria-label="P&L Date Basis"
              disabled={!canManage}
              value={wsDateBasis}
              onChange={(e) => setWsDateBasis(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 disabled:opacity-60"
            >
              <option value="order_date">Order Date (Campaign ROAS match)</option>
              <option value="delivery_date">Delivery Date (COD Cash match)</option>
            </select>
          </div>
        </div>

        <div className="pt-4 border-t border-slate-100 dark:border-slate-800 space-y-3 text-xs">
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">লাভের হিসাবের জন্য</h3>
            <p className="text-slate-500 dark:text-slate-400 mt-0.5">
              কুরিয়ার আসল চার্জ জানালে সেটাই ধরা হয়। না জানালে নিচের অঙ্ক ধরা হবে।
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            {[
              {
                id: "usd-rate",
                label: "1 ডলার = কত টাকা",
                hint: "ডলারে কাটা বিজ্ঞাপন খরচের জন্য। ব্যাংক যে দামে কাটে সেটাই দিন।",
                placeholder: "যেমন 122",
                value: usdRate,
                set: setUsdRate,
              },
              {
                id: "delivery-fee",
                label: "প্রতি পার্সেলে ডেলিভারি চার্জ (৳)",
                hint: "খালি রাখলে ৳80 ধরা হবে।",
                placeholder: "যেমন 80",
                value: deliveryFee,
                set: setDeliveryFee,
              },
              {
                id: "return-fee",
                label: "প্রতি ফেরতে বাড়তি চার্জ (৳)",
                hint: "কুরিয়ার ফেরতের জন্য কিছু না কাটলে 0 দিন।",
                placeholder: "যেমন 0",
                value: returnFee,
                set: setReturnFee,
              },
            ].map((field) => (
              <div key={field.id}>
                <label htmlFor={field.id} className="block text-slate-500 font-semibold mb-1.5">
                  {field.label}
                </label>
                <input
                  id={field.id}
                  type="number"
                  min="0"
                  step="any"
                  disabled={!canManage}
                  placeholder={field.placeholder}
                  value={field.value}
                  onChange={(e) => field.set(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 disabled:opacity-60"
                />
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">{field.hint}</p>
              </div>
            ))}
          </div>
          {canManage && (
            <label className="flex items-start gap-2 text-slate-600 dark:text-slate-400 cursor-pointer">
              <input
                type="checkbox"
                checked={applyRateToPast}
                onChange={(e) => setApplyRateToPast(e.target.checked)}
                className="mt-0.5 w-4 h-4 rounded border-slate-300"
              />
              <span>
                আগের বিজ্ঞাপন খরচও এই ডলারের দামে আবার হিসাব করুন। টিক না দিলে পুরোনো দিনের খরচ আগের দামেই থাকবে।
              </span>
            </label>
          )}
        </div>

        {canManage && (
          <div className="pt-1">
            <button
              type="submit"
              disabled={savingSettings}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              {savingSettings ? "Saving..." : "Save Workspace Settings"}
            </button>
          </div>
        )}
      </form>

      {/* Team Members & RBAC */}
      <div className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Users className="w-4 h-4 text-indigo-500" />
            <span>Team Members & RBAC Permissions ({members.length})</span>
          </div>
          <span className="text-[11px] text-slate-400">
            Seat Quota: {members.length} of {maxMembers} used
          </span>
        </div>

        {/* Invite Member Form */}
        {canManage && (
          <form
            onSubmit={handleInviteMember}
            className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row gap-3 items-stretch sm:items-end text-xs"
          >
            <div className="flex-1">
              <label className="block text-slate-500 font-semibold mb-1">
                Member Email (Registered ProfitPulse Account)
              </label>
              <input
                type="email"
                required
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="teammate@brand.com"
                className="w-full px-3.5 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
              />
            </div>

            <div className="sm:w-44">
              <label className="block text-slate-500 font-semibold mb-1">Assign Role</label>
              <select
                aria-label="Assign Member Role"
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as Role)}
                className="w-full px-3.5 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
              >
                {myRole === "owner" && <option value="owner">Owner</option>}
                <option value="admin">Admin</option>
                <option value="marketer">Marketer</option>
                <option value="operator">Operator</option>
                <option value="accountant">Accountant</option>
              </select>
            </div>

            <button
              type="submit"
              disabled={inviting}
              className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
            >
              <UserPlus className="w-3.5 h-3.5" />
              <span>{inviting ? "Adding..." : "Add Member"}</span>
            </button>
          </form>
        )}

        {/* Members Table */}
        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 dark:bg-slate-950/60 text-slate-500 uppercase tracking-wider font-semibold">
              <tr>
                <th className="px-4 py-3">Member</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3">Joined</th>
                {canManage && <th className="px-4 py-3 text-right">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {members.map((m) => {
                const isSelf = m.user_id === currentUser?.id;
                const lockedOwnerRow = m.role === "owner" && myRole !== "owner";
                return (
                  <tr key={m.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900 dark:text-white">
                        {m.user?.full_name || m.user?.email || "Member"}{" "}
                        {isSelf && <span className="text-[10px] text-emerald-600">(You)</span>}
                      </div>
                      <div className="text-[11px] text-slate-400">{m.user?.email}</div>
                    </td>
                    <td className="px-4 py-3">
                      {canManage && !lockedOwnerRow ? (
                        <select
                          aria-label={`Role for ${m.user?.email || m.id}`}
                          disabled={busyMemberId === m.id}
                          value={m.role}
                          onChange={(e) => handleRoleChange(m.id, e.target.value as Role)}
                          className="px-2.5 py-1 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 font-semibold capitalize"
                        >
                          {myRole === "owner" && <option value="owner">Owner</option>}
                          <option value="admin">Admin</option>
                          <option value="marketer">Marketer</option>
                          <option value="operator">Operator</option>
                          <option value="accountant">Accountant</option>
                        </select>
                      ) : (
                        <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold uppercase bg-slate-100 dark:bg-slate-800">
                          {m.role}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-slate-500">
                      {new Date(m.created_at).toLocaleDateString()}
                    </td>
                    {canManage && (
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          disabled={busyMemberId === m.id || lockedOwnerRow || (isSelf && m.role === "owner")}
                          onClick={() => handleRemoveMember(m.id, m.user?.email)}
                          className="px-2.5 py-1 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300 font-semibold inline-flex items-center gap-1 cursor-pointer disabled:opacity-40"
                        >
                          <Trash2 className="w-3 h-3" />
                          <span>Remove</span>
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Role Reference Matrix */}
        <div className="pt-2">
          <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2.5">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
            <span>RBAC Permissions Reference</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5 text-[11px]">
            {ROLE_DESCRIPTIONS.map((item) => (
              <div
                key={item.role}
                className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200/80 dark:border-slate-800"
              >
                <div className="font-bold text-slate-800 dark:text-slate-200">{item.label}</div>
                <div className="text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                  {item.summary}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Create New Workspace Modal */}
      {isCreateModalOpen && (
        <div {...backdropClose(() => setIsCreateModalOpen(false))} className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Create Additional Workspace
              </h3>
              <button
                type="button"
                onClick={() => setIsCreateModalOpen(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={handleCreateWorkspace} className="space-y-3 text-xs">
              <div>
                <label className="block text-slate-500 font-semibold mb-1">Store / Brand Name</label>
                <input
                  type="text"
                  required
                  value={newWsName}
                  onChange={(e) => setNewWsName(e.target.value)}
                  placeholder="e.g. Urban Attire BD"
                  className="w-full px-3.5 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-500 font-semibold mb-1">Currency</label>
                  <select
                    value={newWsCurrency}
                    onChange={(e) => setNewWsCurrency(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                  >
                    {CURRENCIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-500 font-semibold mb-1">Timezone</label>
                  <select
                    value={newWsTimezone}
                    onChange={(e) => setNewWsTimezone(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800"
                  >
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="pt-2 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setIsCreateModalOpen(false)}
                  className="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 font-semibold cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creatingWs}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-semibold cursor-pointer disabled:opacity-50"
                >
                  {creatingWs ? "Creating..." : "Create & Switch"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
