"use client";

import { useState } from "react";
import { CampaignPerformanceItem, UpdateMetaEntityInput } from "@/types";
import {
  AlertTriangle,
  CheckCircle2,
  Percent,
  Layers,
  Power,
  Pencil,
  Check,
  X,
  Loader2,
  ChevronRight,
} from "lucide-react";

interface CampaignTableProps {
  campaigns: CampaignPerformanceItem[];
  loading: boolean;
  updatingCampaignId?: string | null;
  onToggleStatus: (campaignId: string, nextStatus: "ACTIVE" | "PAUSED") => void;
  onUpdateBudget: (campaignId: string, input: UpdateMetaEntityInput) => Promise<void>;
  onInspectCampaign: (campaign: CampaignPerformanceItem) => void;
}

export function CampaignTable({
  campaigns,
  loading,
  updatingCampaignId,
  onToggleStatus,
  onUpdateBudget,
  onInspectCampaign,
}: CampaignTableProps) {
  const [editingBudgetId, setEditingBudgetId] = useState<string | null>(null);
  const [budgetDraft, setBudgetDraft] = useState<string>("");
  const [budgetKind, setBudgetKind] = useState<"daily_budget" | "lifetime_budget">("daily_budget");

  const startEditBudget = (c: CampaignPerformanceItem) => {
    const kind: "daily_budget" | "lifetime_budget" =
      c.daily_budget != null || c.lifetime_budget == null ? "daily_budget" : "lifetime_budget";
    const currentAmount = kind === "daily_budget" ? c.daily_budget ?? 0 : c.lifetime_budget ?? 0;
    setEditingBudgetId(c.campaign_id);
    setBudgetKind(kind);
    setBudgetDraft(currentAmount > 0 ? String(currentAmount) : "");
  };

  const handleSaveBudget = async (campaignId: string) => {
    const numeric = Number(budgetDraft);
    if (!Number.isFinite(numeric) || numeric <= 0) return;
    await onUpdateBudget(
      campaignId,
      budgetKind === "daily_budget" ? { daily_budget: numeric } : { lifetime_budget: numeric }
    );
    setEditingBudgetId(null);
  };
  if (loading) {
    return (
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-8 space-y-4 animate-pulse">
        {[1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="h-12 bg-slate-100 dark:bg-slate-800/60 rounded-xl" />
        ))}
      </div>
    );
  }

  if (campaigns.length === 0) {
    return (
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-12 text-center">
        <div className="w-12 h-12 rounded-2xl bg-slate-100 dark:bg-slate-800 text-slate-400 mx-auto flex items-center justify-center mb-3">
          <Layers className="w-6 h-6" />
        </div>
        <h3 className="text-sm font-bold text-slate-800 dark:text-slate-200">
          No Campaigns Synced
        </h3>
        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-sm mx-auto">
          Connect your Meta Ad Account above and click "Sync Meta Insights" to see real campaign performance and True ROAS.
        </p>
      </div>
    );
  }

  return (
    <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl overflow-hidden shadow-xs">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-slate-800 uppercase font-semibold text-[11px] tracking-wider">
            <tr>
              <th className="px-5 py-3.5">Campaign Name</th>
              <th className="px-4 py-3.5 text-center">On / Off</th>
              <th className="px-4 py-3.5 text-right">Budget</th>
              <th className="px-4 py-3.5 text-right">Ad Spend</th>
              <th className="px-4 py-3.5 text-right">Clicks (CPC)</th>
              <th className="px-4 py-3.5 text-right">Meta Claimed ROAS</th>
              <th className="px-4 py-3.5 text-right">Actual Delivered ROAS</th>
              <th className="px-4 py-3.5 text-right">Blended POAS</th>
              <th className="px-4 py-3.5 text-center">Ground Truth</th>
              <th className="px-5 py-3.5 text-center">Ad Sets</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
            {campaigns.map((c) => {
              const isProfitable = c.blended_poas >= 1.0;
              const hasInflation = c.roas_inflation_percent > 20;
              const hasSpend = Number(c.spend) > 0;
              // "Accurate" is only fair when Meta claimed sales and some of them were delivered
              const notComparable = !hasSpend
                ? { label: "ডেটা নেই", hint: "এই সময়ে এই ক্যাম্পেইনের কোনো খরচ পাওয়া যায়নি" }
                : c.delivered_orders_count === 0
                ? { label: "ডেলিভারি নেই", hint: "এই ক্যাম্পেইনের কোনো অর্ডার এখনো ডেলিভারি হয়নি, তাই মেলানো যাচ্ছে না" }
                : c.meta_claimed_roas === 0
                ? { label: "Meta-র দাবি নেই", hint: "Meta এই ক্যাম্পেইনে কোনো বিক্রি দেখায়নি, তাই মেলানোর কিছু নেই" }
                : null;
              const isUpdating = updatingCampaignId === c.campaign_id;
              const isEditingBudget = editingBudgetId === c.campaign_id;
              const nextStatus = c.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
              const budgetAmount = c.daily_budget ?? c.lifetime_budget;
              const budgetLabel =
                c.daily_budget != null ? "Daily" : c.lifetime_budget != null ? "Lifetime" : "Daily";

              return (
                <tr
                  key={c.campaign_id}
                  className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
                >
                  {/* Campaign Name */}
                  <td className="px-5 py-3.5">
                    <button
                      onClick={() => onInspectCampaign(c)}
                      className="text-left group cursor-pointer"
                      title="Ad Sets ও Ads দেখতে ক্লিক করুন"
                    >
                      <div className="font-bold text-slate-900 dark:text-white max-w-[220px] truncate group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition-colors">
                        {c.campaign_name}
                      </div>
                      <div className="flex items-center gap-1.5 text-[10px] text-slate-400 font-mono mt-0.5">
                        <span>ID: {c.campaign_id}</span>
                        {c.objective && (
                          <span className="px-1.5 py-0.2 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-300 font-sans">
                            {c.objective}
                          </span>
                        )}
                      </div>
                    </button>
                  </td>

                  {/* Status On / Off Toggle */}
                  <td className="px-4 py-3.5 text-center">
                    <button
                      onClick={() => onToggleStatus(c.campaign_id, nextStatus)}
                      disabled={isUpdating}
                      className={`inline-flex items-center gap-1 text-[10px] px-2.5 py-1 rounded-full font-bold border transition-all cursor-pointer disabled:opacity-50 ${
                        c.status === "ACTIVE"
                          ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-400 border-slate-200 dark:border-slate-700"
                      }`}
                      title={c.status === "ACTIVE" ? "Pause campaign" : "Activate campaign"}
                    >
                      {isUpdating ? (
                        <Loader2 className="w-3 h-3 animate-spin" />
                      ) : (
                        <Power className="w-3 h-3" />
                      )}
                      {c.status === "ACTIVE" ? "ON" : "OFF"}
                    </button>
                  </td>

                  {/* Live Budget Editor */}
                  <td className="px-4 py-3.5 text-right">
                    {isEditingBudget ? (
                      <div className="inline-flex items-center justify-end gap-1">
                        <input
                          type="number"
                          min={1}
                          value={budgetDraft}
                          onChange={(e) => setBudgetDraft(e.target.value)}
                          className="w-20 px-1.5 py-1 text-xs rounded border border-indigo-400 bg-white dark:bg-slate-950 text-slate-900 dark:text-white outline-none text-right"
                          placeholder="৳"
                        />
                        <button
                          onClick={() => handleSaveBudget(c.campaign_id)}
                          disabled={isUpdating}
                          className="p-1 rounded bg-emerald-600 text-white hover:bg-emerald-700 cursor-pointer"
                          title="Save budget"
                        >
                          <Check className="w-3 h-3" />
                        </button>
                        <button
                          onClick={() => setEditingBudgetId(null)}
                          className="p-1 rounded bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200 cursor-pointer"
                          title="Cancel"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </div>
                    ) : (
                      <div className="inline-flex items-center justify-end gap-1.5">
                        <div>
                          <div className="font-bold text-slate-800 dark:text-slate-200">
                            {budgetAmount != null ? `৳${Number(budgetAmount).toFixed(0)}` : "Ad Set"}
                          </div>
                          <div className="text-[10px] text-slate-400">
                            {budgetAmount != null ? `${budgetLabel} budget` : "Level budget"}
                          </div>
                        </div>
                        <button
                          onClick={() => startEditBudget(c)}
                          className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-indigo-500 cursor-pointer"
                          title="বাজেট পরিবর্তন করুন"
                        >
                          <Pencil className="w-3 h-3" />
                        </button>
                      </div>
                    )}
                  </td>

                  {/* Ad Spend */}
                  <td className="px-4 py-3.5 text-right font-extrabold text-slate-900 dark:text-white">
                    ৳{Number(c.spend).toFixed(0)}
                  </td>

                  {/* Clicks & CPC */}
                  <td className="px-4 py-3.5 text-right">
                    <div className="font-semibold text-slate-800 dark:text-slate-200">
                      {c.clicks.toLocaleString()}
                    </div>
                    <div className="text-[10px] text-slate-400">
                      ৳{Number(c.cpc).toFixed(2)} CPC ({c.ctr}%)
                    </div>
                  </td>

                  {/* Meta Claimed ROAS */}
                  <td className="px-4 py-3.5 text-right">
                    <div className="font-bold text-purple-700 dark:text-purple-400">
                      {c.meta_claimed_roas}x
                    </div>
                    <div className="text-[10px] text-slate-400">
                      Claimed: ৳{Number(c.meta_reported_conversion_value).toFixed(0)}
                    </div>
                  </td>

                  {/* Actual Delivered ROAS */}
                  <td className="px-4 py-3.5 text-right">
                    <div
                      className={`font-black text-sm ${
                        c.actual_delivered_roas >= 2.0
                          ? "text-emerald-600 dark:text-emerald-400"
                          : c.actual_delivered_roas >= 1.0
                          ? "text-blue-600 dark:text-blue-400"
                          : "text-amber-600 dark:text-amber-400"
                      }`}
                    >
                      {c.actual_delivered_roas}x
                    </div>
                    <div className="text-[10px] text-slate-400">
                      Cash: ৳{Number(c.actual_delivered_revenue).toFixed(0)} ({c.delivered_orders_count} orders)
                    </div>
                  </td>

                  {/* Blended POAS */}
                  <td className="px-4 py-3.5 text-right">
                    <div
                      className={`font-black text-sm flex items-center justify-end gap-1 ${
                        !hasSpend
                          ? "text-slate-500 dark:text-slate-400"
                          : isProfitable
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400"
                      }`}
                    >
                      <Percent className="w-3.5 h-3.5" />
                      {c.blended_poas}x
                    </div>
                    <div className="text-[10px] text-slate-400">
                      Profit: ৳{Number(c.actual_gross_profit).toFixed(0)}
                    </div>
                  </td>

                  {/* Ground-Truth Gap Badge */}
                  <td className="px-4 py-3.5 text-center">
                    {hasInflation ? (
                      <span className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full font-bold bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200/80">
                        <AlertTriangle className="w-3 h-3 text-amber-600 dark:text-amber-400" />
                        +{c.roas_inflation_percent}% Meta Gap
                      </span>
                    ) : notComparable ? (
                      <span
                        title={notComparable.hint}
                        className="inline-flex items-center text-[10px] px-2 py-0.5 rounded-full font-bold bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300 border border-slate-200 dark:border-slate-700"
                      >
                        {notComparable.label}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full font-bold bg-emerald-50 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200/80">
                        <CheckCircle2 className="w-3 h-3 text-emerald-600 dark:text-emerald-400" />
                        Accurate
                      </span>
                    )}
                  </td>

                  {/* Ad Sets Drilldown */}
                  <td className="px-5 py-3.5 text-center">
                    <button
                      onClick={() => onInspectCampaign(c)}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-bold bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950/50 dark:text-indigo-300 dark:hover:bg-indigo-900/60 border border-indigo-200/80 dark:border-indigo-800/60 transition-colors cursor-pointer"
                    >
                      <Layers className="w-3 h-3" />
                      Ad Sets
                      <ChevronRight className="w-3 h-3" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

