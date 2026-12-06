"use client";

import { useEffect, useState, useCallback } from "react";
import {
  Search,
  ShieldCheck,
  ShieldOff,
  UserCheck,
  UserX,
  RefreshCw,
  AlertCircle,
} from "lucide-react";
import { superadminApi, AdminUserListItem } from "@/lib/superadmin";
import { authStorage } from "@/lib/auth";

export default function AdminUsersPage() {
  const [users, setUsers] = useState<AdminUserListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [filterMode, setFilterMode] = useState<"all" | "superusers" | "inactive">("all");
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const currentAdminId = authStorage.getUser()?.id;

  const loadUsers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await superadminApi.listUsers({
        search: search || undefined,
        is_superuser: filterMode === "superusers" ? true : undefined,
        is_active: filterMode === "inactive" ? false : undefined,
        page: 1,
        limit: 50,
      });
      setUsers(res.items);
      setTotal(res.total);
    } catch (err: any) {
      setError(err?.message || "Failed to load users.");
    } finally {
      setLoading(false);
    }
  }, [search, filterMode]);

  useEffect(() => {
    const t = setTimeout(() => loadUsers(), 200);
    return () => clearTimeout(t);
  }, [loadUsers]);

  const handleToggleActive = async (u: AdminUserListItem) => {
    setBusyId(u.id);
    setError(null);
    try {
      await superadminApi.updateUserStatus(
        u.id,
        !u.is_active,
        !u.is_active ? "Reactivated by Super Admin" : "Suspended by Super Admin"
      );
      await loadUsers();
    } catch (err: any) {
      setError(err?.message || "Failed to update user status.");
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleSuperuser = async (u: AdminUserListItem) => {
    setBusyId(u.id);
    setError(null);
    try {
      await superadminApi.toggleUserSuperuser(
        u.id,
        !u.is_superuser,
        !u.is_superuser ? "Promoted to Super Admin" : "Revoked Super Admin privileges"
      );
      await loadUsers();
    } catch (err: any) {
      setError(err?.message || "Failed to update superuser role.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Global Users Directory
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Inspect {total} platform accounts, workspace memberships, and super admin privileges.
          </p>
        </div>
        <button
          type="button"
          onClick={loadUsers}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-300 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by name, email, or phone..."
            className="w-full pl-10 pr-3.5 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
          />
        </div>
        <div className="flex items-center gap-2">
          {(
            [
              { key: "all", label: "All Users" },
              { key: "superusers", label: "Super Admins" },
              { key: "inactive", label: "Deactivated" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => setFilterMode(tab.key)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                filterMode === tab.key
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 dark:bg-slate-950/60 text-slate-500 uppercase tracking-wider font-semibold">
              <tr>
                <th className="px-5 py-3.5">User</th>
                <th className="px-5 py-3.5">Workspaces & Roles</th>
                <th className="px-5 py-3.5">Account Status</th>
                <th className="px-5 py-3.5">Platform Role</th>
                <th className="px-5 py-3.5 text-right">Governance Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {users.map((u) => {
                const isSelf = u.id === currentAdminId;
                return (
                  <tr key={u.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-5 py-3.5">
                      <div className="font-bold text-slate-900 dark:text-white">
                        {u.full_name || "Unnamed User"} {isSelf && <span className="text-[10px] text-indigo-500">(You)</span>}
                      </div>
                      <div className="text-[11px] text-slate-500">{u.email}</div>
                      {u.phone_number && (
                        <div className="text-[10px] text-slate-400">{u.phone_number}</div>
                      )}
                    </td>
                    <td className="px-5 py-3.5">
                      {u.memberships.length === 0 ? (
                        <span className="text-slate-400">No workspace</span>
                      ) : (
                        <div className="flex flex-wrap gap-1.5">
                          {u.memberships.map((m) => (
                            <span
                              key={m.tenant_id}
                              className="px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-[11px] text-slate-700 dark:text-slate-300"
                            >
                              {m.tenant_name} ({m.role})
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-3.5">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
                          u.is_active
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                            : "bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300"
                        }`}
                      >
                        {u.is_active ? "Active" : "Deactivated"}
                      </span>
                    </td>
                    <td className="px-5 py-3.5">
                      {u.is_superuser ? (
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
                          <ShieldCheck className="w-3 h-3" />
                          Super Admin
                        </span>
                      ) : (
                        <span className="text-slate-400">Standard User</span>
                      )}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          disabled={isSelf || busyId === u.id}
                          onClick={() => handleToggleActive(u)}
                          className={`px-2.5 py-1.5 rounded-lg font-semibold inline-flex items-center gap-1 cursor-pointer disabled:opacity-40 ${
                            u.is_active
                              ? "bg-rose-50 text-rose-700 hover:bg-rose-100 dark:bg-rose-500/15 dark:text-rose-300"
                              : "bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:bg-emerald-500/15 dark:text-emerald-300"
                          }`}
                        >
                          {u.is_active ? (
                            <>
                              <UserX className="w-3 h-3" />
                              <span>Ban</span>
                            </>
                          ) : (
                            <>
                              <UserCheck className="w-3 h-3" />
                              <span>Restore</span>
                            </>
                          )}
                        </button>

                        <button
                          type="button"
                          disabled={isSelf || busyId === u.id}
                          onClick={() => handleToggleSuperuser(u)}
                          className="px-2.5 py-1.5 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-500/15 dark:text-indigo-300 font-semibold inline-flex items-center gap-1 cursor-pointer disabled:opacity-40"
                        >
                          {u.is_superuser ? (
                            <>
                              <ShieldOff className="w-3 h-3" />
                              <span>Revoke Admin</span>
                            </>
                          ) : (
                            <>
                              <ShieldCheck className="w-3 h-3" />
                              <span>Make Admin</span>
                            </>
                          )}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}

              {!loading && users.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-6 py-10 text-center text-slate-400">
                    No matching users found.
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
