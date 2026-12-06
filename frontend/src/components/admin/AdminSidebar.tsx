"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  Building2,
  Users,
  Activity,
  ScrollText,
  Megaphone,
  ShieldCheck,
  ArrowLeft,
  LogOut,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { authStorage } from "@/lib/auth";

const ADMIN_NAV = [
  { title: "Platform Overview", href: "/admin", icon: LayoutDashboard },
  { title: "Tenants & Plans", href: "/admin/tenants", icon: Building2 },
  { title: "Users Directory", href: "/admin/users", icon: Users },
  { title: "System & Ops", href: "/admin/system", icon: Activity },
  { title: "Audit Logs", href: "/admin/audit-logs", icon: ScrollText },
  { title: "Announcements", href: "/admin/announcements", icon: Megaphone },
];

export function AdminSidebar({ userEmail }: { userEmail?: string }) {
  const pathname = usePathname();
  const router = useRouter();

  const handleLogout = () => {
    authStorage.clearAuth();
    router.push("/login");
  };

  return (
    <aside className="w-64 border-r border-slate-800 bg-slate-950 text-slate-100 flex flex-col h-screen fixed left-0 top-0 z-30">
      {/* Control Plane Header */}
      <div className="h-16 flex items-center px-5 border-b border-slate-800 gap-3">
        <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-indigo-600 to-amber-500 flex items-center justify-center text-white shadow-md shadow-indigo-500/25">
          <ShieldCheck className="w-5 h-5" />
        </div>
        <div>
          <span className="font-bold text-white text-base tracking-tight block">
            ProfitPulse
          </span>
          <span className="text-[10px] text-amber-400 font-bold tracking-widest uppercase block">
            Super Admin
          </span>
        </div>
      </div>

      {/* Admin Links */}
      <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
        <div className="px-3 pb-2 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
          Control Plane
        </div>
        {ADMIN_NAV.map((item) => {
          const isActive =
            item.href === "/admin"
              ? pathname === "/admin"
              : pathname.startsWith(item.href);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center gap-3 px-3.5 py-2.5 rounded-lg text-sm font-medium transition-colors",
                isActive
                  ? "bg-indigo-600/20 text-indigo-300 border border-indigo-500/30 font-semibold"
                  : "text-slate-400 hover:bg-slate-900 hover:text-white"
              )}
            >
              <Icon
                className={cn(
                  "w-4 h-4 shrink-0",
                  isActive ? "text-amber-400" : "text-slate-500"
                )}
              />
              <span className="truncate">{item.title}</span>
            </Link>
          );
        })}
      </nav>

      {/* Bottom Workspace Return & Session Info */}
      <div className="p-4 border-t border-slate-800 space-y-2.5">
        {userEmail && (
          <div className="px-3 py-2 rounded-lg bg-slate-900/90 border border-slate-800">
            <div className="text-[10px] uppercase tracking-wider font-bold text-amber-400">
              Authenticated Root
            </div>
            <div className="text-xs text-slate-300 truncate mt-0.5">{userEmail}</div>
          </div>
        )}
        <Link
          href="/overview"
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-700 transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>Return to Workspace</span>
        </Link>
        <button
          type="button"
          onClick={handleLogout}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-semibold text-rose-400 hover:bg-rose-950/40 transition-colors cursor-pointer"
        >
          <LogOut className="w-3.5 h-3.5" />
          <span>Log Out</span>
        </button>
      </div>
    </aside>
  );
}
