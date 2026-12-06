"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AdminSidebar } from "@/components/admin/AdminSidebar";
import { authStorage, UserProfile } from "@/lib/auth";
import { apiClient } from "@/lib/api";
import { ShieldAlert } from "lucide-react";

interface AuthMePayload extends UserProfile {
  impersonation?: {
    active: boolean;
    tenant_id: string;
    tenant_name?: string | null;
    read_only: boolean;
  } | null;
}

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [status, setStatus] = useState<"checking" | "authorized" | "denied">("checking");
  const [adminUser, setAdminUser] = useState<UserProfile | null>(null);

  useEffect(() => {
    const token = authStorage.getToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    apiClient<AuthMePayload>("/auth/me")
      .then((me) => {
        if (me.impersonation?.active) {
          // If still holding an impersonation token, redirect to inspected workspace
          router.replace("/overview");
          return;
        }
        if (!me.is_superuser) {
          setStatus("denied");
          setTimeout(() => router.replace("/overview"), 1200);
          return;
        }
        authStorage.setUser(me);
        setAdminUser(me);
        setStatus("authorized");
      })
      .catch(() => {
        authStorage.clearAuth();
        router.replace("/login");
      });
  }, [router]);

  if (status === "checking") {
    return (
      <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center text-slate-400 gap-3">
        <div className="w-8 h-8 border-2 border-amber-400 border-t-transparent rounded-full animate-spin" />
        <p className="text-xs font-semibold tracking-wider uppercase text-slate-400">
          Verifying Super Admin Clearance...
        </p>
      </div>
    );
  }

  if (status === "denied") {
    return (
      <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center text-slate-200 gap-3 p-6">
        <ShieldAlert className="w-10 h-10 text-rose-500" />
        <h1 className="text-lg font-bold">Super Admin Access Required</h1>
        <p className="text-xs text-slate-400">Redirecting back to your workspace...</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 flex">
      <AdminSidebar userEmail={adminUser?.email} />
      <div className="flex-1 pl-64 flex flex-col min-h-screen min-w-0">
        <header className="h-16 border-b border-slate-200 dark:border-slate-800 bg-white/85 dark:bg-slate-950/90 backdrop-blur-md px-8 flex items-center justify-between sticky top-0 z-20">
          <div className="flex items-center gap-2.5">
            <span className="px-2.5 py-1 rounded-full text-[11px] font-bold uppercase tracking-wider bg-indigo-50 text-indigo-700 border border-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:border-indigo-500/30">
              Platform Control Plane
            </span>
            <span className="text-xs text-slate-500 dark:text-slate-400">
              Multi-Tenant Governance & Live Ops
            </span>
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
            <span className="font-medium">{adminUser?.full_name || adminUser?.email}</span>
          </div>
        </header>
        <main className="flex-1 p-8 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
