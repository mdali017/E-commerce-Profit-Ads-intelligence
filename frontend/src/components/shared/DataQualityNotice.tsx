"use client";

import Link from "next/link";
import { AlertTriangle, ArrowUpRight, Info } from "lucide-react";
import { DataQuality } from "@/types";

/** Tells the owner what is missing or estimated inside the profit on this page. */
export function DataQualityNotice({ quality }: { quality?: DataQuality | null }) {
  if (!quality || quality.issues.length === 0) return null;

  const missing = quality.issues.filter((i) => i.severity !== "info");
  const estimates = quality.issues.filter((i) => i.severity === "info");
  const isIncomplete = !quality.is_complete;
  const Icon = isIncomplete ? AlertTriangle : Info;

  return (
    <section
      aria-label={isIncomplete ? "হিসাব অসম্পূর্ণ" : "হিসাবে যা আনুমানিক"}
      className={`rounded-2xl border p-4 ${
        isIncomplete
          ? "border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30"
          : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900"
      }`}
    >
      <h2
        className={`flex items-center gap-2 text-sm font-bold ${
          isIncomplete ? "text-amber-900 dark:text-amber-200" : "text-slate-700 dark:text-slate-300"
        }`}
      >
        <Icon className="w-4 h-4 shrink-0" />
        {isIncomplete ? "হিসাব অসম্পূর্ণ, নিচের তথ্য দিলে লাভের অঙ্ক ঠিক হবে" : "কিছু খরচ আনুমানিক ধরা হয়েছে"}
      </h2>
      <ul className="mt-2 space-y-1.5">
        {[...missing, ...estimates].map((issue) => (
          <li
            key={issue.code}
            className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 sm:gap-4 text-xs text-slate-700 dark:text-slate-300"
          >
            <span>{issue.message}</span>
            <Link
              href={issue.action_url}
              className="shrink-0 inline-flex items-center gap-1 font-semibold text-blue-700 dark:text-blue-300 hover:underline"
            >
              ঠিক করুন
              <ArrowUpRight className="w-3 h-3" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
