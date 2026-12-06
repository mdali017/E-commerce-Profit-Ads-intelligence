"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/layout/Sidebar";
import { Header } from "@/components/layout/Header";
import { authStorage, ImpersonationMeta, UserProfile } from "@/lib/auth";
import { apiClient } from "@/lib/api";
import { superadminApi, PlatformAnnouncement } from "@/lib/superadmin";
import { Eye, LogOut, Megaphone, AlertTriangle, Info, CheckCircle2, X } from "lucide-react";

interface AuthMeResponse extends UserProfile {
  impersonation?: {
    active: boolean;
    tenant_id: string;
    tenant_name?: string | null;
    read_only: boolean;
  } | null;
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [isAuthorized, setIsAuthorized] = useState<boolean | null>(null);
  const [impersonation, setImpersonation] = useState<ImpersonationMeta | null>(null);
  const [announcements, setAnnouncements] = useState<PlatformAnnouncement[]>([]);
  const [dismissedIds, setDismissedIds] = useState<string[]>([]);
  const [suspendedNotice, setSuspendedNotice] = useState<{ name: string; reason?: string | null } | null>(null);

  useEffect(() => {
    const token = authStorage.getToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    const currentImp = authStorage.getImpersonation();
    setImpersonation(currentImp);
    setIsAuthorized(true);

    // Sync user profile (including is_superuser) & server-side impersonation state
    apiClient<AuthMeResponse>("/auth/me")
      .then((me) => {
        authStorage.setUser(me);
        if (me.impersonation?.active) {
          setImpersonation({
            active: true,
            tenant_id: me.impersonation.tenant_id,
            tenant_name: me.impersonation.tenant_name || "Inspected Workspace",
            read_only: me.impersonation.read_only,
          });
        }
      })
      .catch(() => {});

    // Check if active workspace is suspended (for non-impersonating users)
    if (!currentImp?.active) {
      apiClient<
        Array<{
          tenant_id: string;
          tenant: { id: string; name: string; status?: string; suspended_reason?: string | null };
        }>
      >("/workspaces/me")
        .then((memberships) => {
          const activeId = authStorage.getActiveTenantId() || memberships?.[0]?.tenant_id;
          const activeWs = memberships.find((m) => m.tenant_id === activeId)?.tenant;
          if (activeWs?.status === "suspended") {
            setSuspendedNotice({ name: activeWs.name, reason: activeWs.suspended_reason });
          } else {
            setSuspendedNotice(null);
          }
        })
        .catch(() => {});
    }

    // Load active platform-wide announcements
    superadminApi
      .listActiveAnnouncements()
      .then((items) => setAnnouncements(items))
      .catch(() => {});
  }, [router]);

  const handleExitImpersonation = () => {
    authStorage.exitImpersonation();
    setImpersonation(null);
    window.location.href = "/admin/tenants";
  };

  if (isAuthorized === null) {
    return (
      <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center text-slate-400 gap-3">
        <div className="w-8 h-8 border-2 border-emerald-500 border-t-transparent rounded-full animate-spin" />
        <p className="text-xs font-medium tracking-wide text-slate-400">Verifying session...</p>
      </div>
    );
  }

  const visibleAnnouncements = announcements.filter((a) => !dismissedIds.includes(a.id));

  return (
    <div className="min-h-screen bg-slate-50/60 dark:bg-slate-950 text-slate-900 dark:text-slate-100 flex">
      {/* Fixed Left Sidebar */}
      <Sidebar />

      {/* Main Content Area */}
      <div className="flex-1 pl-64 flex flex-col min-h-screen">
        {impersonation?.active && (
          <div className="bg-amber-500 text-slate-950 px-6 py-2.5 flex items-center justify-between gap-4 text-xs font-semibold shadow-sm z-30">
            <div className="flex items-center gap-2.5">
              <Eye className="w-4 h-4 shrink-0" />
              <span>
                SUPPORT IMPERSONATION MODE (READ-ONLY): Viewing workspace{" "}
                <strong className="underline">{impersonation.tenant_name}</strong> — Editing or
                deleting data is blocked.
              </span>
            </div>
            <button
              type="button"
              onClick={handleExitImpersonation}
              className="px-3 py-1 rounded-md bg-slate-950 text-white hover:bg-slate-800 flex items-center gap-1.5 text-[11px] font-bold cursor-pointer shrink-0"
            >
              <LogOut className="w-3 h-3" />
              <span>Exit to Super Admin</span>
            </button>
          </div>
        )}

        {visibleAnnouncements.length > 0 && (
          <div className="px-8 pt-4 space-y-2">
            {visibleAnnouncements.map((ann) => {
              const styleMap: Record<string, string> = {
                critical:
                  "bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-800 text-rose-800 dark:text-rose-200",
                warning:
                  "bg-amber-50 dark:bg-amber-950/40 border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-200",
                success:
                  "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-200",
                info: "bg-indigo-50 dark:bg-indigo-950/40 border-indigo-200 dark:border-indigo-800 text-indigo-900 dark:text-indigo-200",
              };
              const Icon =
                ann.severity === "critical" || ann.severity === "warning"
                  ? AlertTriangle
                  : ann.severity === "success"
                  ? CheckCircle2
                  : ann.severity === "info"
                  ? Megaphone
                  : Info;

              return (
                <div
                  key={ann.id}
                  className={`px-4 py-2.5 rounded-xl border flex items-center justify-between gap-3 text-xs ${
                    styleMap[ann.severity] || styleMap.info
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <Icon className="w-4 h-4 shrink-0" />
                    <div>
                      <span className="font-bold mr-1.5">{ann.title}:</span>
                      <span>{ann.message}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label="Dismiss announcement"
                    onClick={() => setDismissedIds((prev) => [...prev, ann.id])}
                    className="p-1 rounded hover:bg-black/10 dark:hover:bg-white/10 cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        )}

        <Header />
        <main className="flex-1 p-8 max-w-7xl w-full mx-auto">
          {suspendedNotice && !impersonation?.active ? (
            <div className="max-w-xl mx-auto mt-12 p-8 rounded-2xl bg-white dark:bg-slate-900 border border-rose-200 dark:border-rose-800 shadow-lg text-center space-y-3">
              <div className="w-12 h-12 rounded-2xl bg-rose-50 dark:bg-rose-950/50 text-rose-600 dark:text-rose-400 flex items-center justify-center mx-auto">
                <AlertTriangle className="w-6 h-6" />
              </div>
              <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                Workspace Suspended
              </h2>
              <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                Your workspace <strong>{suspendedNotice.name}</strong> is currently suspended by
                the platform administrator.
                {suspendedNotice.reason ? ` Reason: ${suspendedNotice.reason}` : ""}
              </p>
              <p className="text-[11px] text-slate-400">
                If you have another active workspace, switch to it using the workspace selector in
                the top-left header, or contact ProfitPulse support.
              </p>
            </div>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
