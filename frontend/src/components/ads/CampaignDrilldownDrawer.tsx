"use client";

import { backdropClose } from "@/lib/modal";
import { useEffect, useRef, useState } from "react";
import {
  CampaignPerformanceItem,
  MetaAdItem,
  MetaAdSetItem,
  UpdateMetaEntityInput,
} from "@/types";
import { adsApi, AdsDateRange } from "@/lib/ads";
import {
  X,
  Layers,
  ChevronDown,
  ChevronRight,
  Pencil,
  Check,
  Loader2,
  AlertCircle,
  CheckCircle2,
  Image as ImageIcon,
  Power,
  RefreshCw,
} from "lucide-react";

interface CampaignDrilldownDrawerProps {
  campaign: CampaignPerformanceItem | null;
  dateRange: AdsDateRange;
  onClose: () => void;
  onEntityUpdated?: () => void;
}

export function CampaignDrilldownDrawer({
  campaign,
  dateRange,
  onClose,
  onEntityUpdated,
}: CampaignDrilldownDrawerProps) {
  const [adsets, setAdsets] = useState<MetaAdSetItem[]>([]);
  const [loadingAdsets, setLoadingAdsets] = useState(false);
  const [expandedAdsetIds, setExpandedAdsetIds] = useState<Record<string, boolean>>({});
  const [adsByAdset, setAdsByAdset] = useState<Record<string, MetaAdItem[]>>({});
  const [loadingAdsByAdset, setLoadingAdsByAdset] = useState<Record<string, boolean>>({});
  const [updatingEntityId, setUpdatingEntityId] = useState<string | null>(null);

  const [editingBudgetId, setEditingBudgetId] = useState<string | null>(null);
  const [budgetDraft, setBudgetDraft] = useState<string>("");
  const [budgetKind, setBudgetKind] = useState<"daily_budget" | "lifetime_budget">("daily_budget");

  const [feedback, setFeedback] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const adsetsCacheRef = useRef<Record<string, MetaAdSetItem[]>>({});
  const adsCacheRef = useRef<Record<string, MetaAdItem[]>>({});

  useEffect(() => {
    if (!campaign) return;
    setFeedback(null);
    setEditingBudgetId(null);
    setExpandedAdsetIds({});

    const cacheKey = `${campaign.campaign_id}:${dateRange}`;
    const cached = adsetsCacheRef.current[cacheKey];
    if (cached) {
      setAdsets(cached);
      setLoadingAdsets(false);
    } else {
      setLoadingAdsets(true);
    }

    let cancelled = false;
    adsApi
      .getCampaignAdSets(campaign.campaign_id, dateRange)
      .then((rows) => {
        if (cancelled) return;
        adsetsCacheRef.current[cacheKey] = rows;
        setAdsets(rows);
      })
      .catch((err: any) => {
        if (cancelled) return;
        setFeedback({
          type: "error",
          text: err?.message || "Ad Sets লোড করা যায়নি।",
        });
      })
      .finally(() => {
        if (!cancelled) setLoadingAdsets(false);
      });

    return () => {
      cancelled = true;
    };
  }, [campaign, dateRange]);

  if (!campaign) return null;

  const refreshAdsets = async () => {
    setLoadingAdsets(true);
    setFeedback(null);
    try {
      const rows = await adsApi.getCampaignAdSets(campaign.campaign_id, dateRange);
      adsetsCacheRef.current[`${campaign.campaign_id}:${dateRange}`] = rows;
      setAdsets(rows);
    } catch (err: any) {
      setFeedback({ type: "error", text: err?.message || "Ad Sets রিফ্রেশ ব্যর্থ হয়েছে।" });
    } finally {
      setLoadingAdsets(false);
    }
  };

  const toggleExpandAdset = async (adsetId: string) => {
    const nextOpen = !expandedAdsetIds[adsetId];
    setExpandedAdsetIds((prev) => ({ ...prev, [adsetId]: nextOpen }));
    if (!nextOpen) return;

    const cacheKey = `${adsetId}:${dateRange}`;
    const cached = adsCacheRef.current[cacheKey];
    if (cached) {
      setAdsByAdset((prev) => ({ ...prev, [adsetId]: cached }));
      return;
    }

    setLoadingAdsByAdset((prev) => ({ ...prev, [adsetId]: true }));
    try {
      const rows = await adsApi.getAdSetAds(adsetId, dateRange);
      adsCacheRef.current[cacheKey] = rows;
      setAdsByAdset((prev) => ({ ...prev, [adsetId]: rows }));
    } catch (err: any) {
      setFeedback({ type: "error", text: err?.message || "Ads লোড করা যায়নি।" });
    } finally {
      setLoadingAdsByAdset((prev) => ({ ...prev, [adsetId]: false }));
    }
  };

  const handleToggleAdSetStatus = async (adset: MetaAdSetItem) => {
    const nextStatus = adset.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
    setUpdatingEntityId(adset.adset_id);
    setFeedback(null);
    try {
      const res = await adsApi.updateAdSet(adset.adset_id, { status: nextStatus });
      const updated = adsets.map((item) =>
        item.adset_id === adset.adset_id
          ? { ...item, status: res.status || nextStatus }
          : item
      );
      setAdsets(updated);
      adsetsCacheRef.current[`${campaign.campaign_id}:${dateRange}`] = updated;
      setFeedback({ type: "success", text: res.message });
      onEntityUpdated?.();
    } catch (err: any) {
      setFeedback({ type: "error", text: err?.message || "Ad Set আপডেট ব্যর্থ হয়েছে।" });
    } finally {
      setUpdatingEntityId(null);
    }
  };

  const startEditBudget = (adset: MetaAdSetItem) => {
    const kind: "daily_budget" | "lifetime_budget" =
      adset.daily_budget != null || adset.lifetime_budget == null
        ? "daily_budget"
        : "lifetime_budget";
    const currentAmount =
      kind === "daily_budget" ? adset.daily_budget ?? 0 : adset.lifetime_budget ?? 0;
    setEditingBudgetId(adset.adset_id);
    setBudgetKind(kind);
    setBudgetDraft(currentAmount > 0 ? String(currentAmount) : "");
  };

  const saveBudget = async (adset: MetaAdSetItem) => {
    const numeric = Number(budgetDraft);
    if (!Number.isFinite(numeric) || numeric <= 0) {
      setFeedback({ type: "error", text: "সঠিক বাজেট পরিমাণ দিন (০-এর বেশি)।" });
      return;
    }

    const payload: UpdateMetaEntityInput =
      budgetKind === "daily_budget"
        ? { daily_budget: numeric }
        : { lifetime_budget: numeric };

    setUpdatingEntityId(adset.adset_id);
    setFeedback(null);
    try {
      const res = await adsApi.updateAdSet(adset.adset_id, payload);
      const updated = adsets.map((item) =>
        item.adset_id === adset.adset_id
          ? {
              ...item,
              daily_budget:
                res.daily_budget !== undefined ? res.daily_budget : item.daily_budget,
              lifetime_budget:
                res.lifetime_budget !== undefined ? res.lifetime_budget : item.lifetime_budget,
            }
          : item
      );
      setAdsets(updated);
      adsetsCacheRef.current[`${campaign.campaign_id}:${dateRange}`] = updated;
      setEditingBudgetId(null);
      setFeedback({ type: "success", text: res.message });
      onEntityUpdated?.();
    } catch (err: any) {
      setFeedback({ type: "error", text: err?.message || "বাজেট আপডেট ব্যর্থ হয়েছে।" });
    } finally {
      setUpdatingEntityId(null);
    }
  };

  const handleToggleAdStatus = async (adsetId: string, ad: MetaAdItem) => {
    const nextStatus = ad.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
    setUpdatingEntityId(ad.ad_id);
    setFeedback(null);
    try {
      const res = await adsApi.updateAd(ad.ad_id, { status: nextStatus });
      const currentList = adsByAdset[adsetId] || [];
      const updatedList = currentList.map((item) =>
        item.ad_id === ad.ad_id ? { ...item, status: res.status || nextStatus } : item
      );
      setAdsByAdset((prev) => ({ ...prev, [adsetId]: updatedList }));
      adsCacheRef.current[`${adsetId}:${dateRange}`] = updatedList;
      setFeedback({ type: "success", text: res.message });
      onEntityUpdated?.();
    } catch (err: any) {
      setFeedback({ type: "error", text: err?.message || "Ad স্ট্যাটাস আপডেট ব্যর্থ হয়েছে।" });
    } finally {
      setUpdatingEntityId(null);
    }
  };

  return (
    <div {...backdropClose(onClose)} className="fixed inset-0 z-50 flex justify-end bg-slate-950/60 backdrop-blur-xs">
      <div className="w-full max-w-2xl bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 h-full flex flex-col shadow-2xl">
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 dark:text-indigo-400">
              <Layers className="w-4 h-4" />
              <span>Campaign Ad Sets &amp; Ads Control</span>
            </div>
            <h2 className="text-lg font-bold text-slate-900 dark:text-white truncate mt-0.5">
              {campaign.campaign_name}
            </h2>
            <div className="flex flex-wrap items-center gap-2 mt-1 text-[11px] text-slate-500">
              <span className="font-mono">ID: {campaign.campaign_id}</span>
              {campaign.objective && (
                <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-semibold">
                  {campaign.objective}
                </span>
              )}
              <span
                className={`px-2 py-0.5 rounded-full font-bold ${
                  campaign.status === "ACTIVE"
                    ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300"
                    : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                }`}
              >
                {campaign.status}
              </span>
              <span className="font-semibold text-slate-700 dark:text-slate-300">
                Spend: ৳{Number(campaign.spend).toFixed(0)}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={refreshAdsets}
              disabled={loadingAdsets}
              className="p-2 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              title="Refresh Ad Sets"
            >
              <RefreshCw className={`w-4 h-4 ${loadingAdsets ? "animate-spin" : ""}`} />
            </button>
            <button
              onClick={onClose}
              className="p-2 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              aria-label="Close drawer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {feedback && (
            <div
              className={`p-3 rounded-xl border text-xs flex items-start gap-2.5 ${
                feedback.type === "error"
                  ? "bg-red-50 dark:bg-red-950/40 border-red-200 dark:border-red-900/60 text-red-700 dark:text-red-300"
                  : "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-900/60 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              {feedback.type === "error" ? (
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              ) : (
                <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          {loadingAdsets && adsets.length === 0 ? (
            <div className="space-y-3">
              {[1, 2].map((i) => (
                <div
                  key={i}
                  className="h-28 rounded-2xl bg-slate-100 dark:bg-slate-800/60 animate-pulse"
                />
              ))}
            </div>
          ) : adsets.length === 0 ? (
            <div className="text-center py-12 border border-dashed border-slate-200 dark:border-slate-800 rounded-2xl text-sm text-slate-500">
              এই Campaign-এ এখনো কোনো Ad Set পাওয়া যায়নি।
            </div>
          ) : (
            adsets.map((adset) => {
              const isExpanded = !!expandedAdsetIds[adset.adset_id];
              const adsList = adsByAdset[adset.adset_id] || [];
              const loadingAds = !!loadingAdsByAdset[adset.adset_id];
              const isUpdating = updatingEntityId === adset.adset_id;
              const isEditingBudget = editingBudgetId === adset.adset_id;
              const budgetAmount = adset.daily_budget ?? adset.lifetime_budget;
              const budgetLabel = adset.daily_budget != null ? "Daily" : adset.lifetime_budget != null ? "Lifetime" : "Daily";

              return (
                <div
                  key={adset.adset_id}
                  className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 overflow-hidden"
                >
                  <div className="p-4 space-y-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="font-bold text-sm text-slate-900 dark:text-white truncate">
                            {adset.name}
                          </h3>
                          {adset.optimization_goal && (
                            <span className="text-[10px] px-2 py-0.5 rounded-full bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 font-semibold">
                              {adset.optimization_goal}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-slate-400 font-mono mt-0.5">
                          Ad Set ID: {adset.adset_id}
                        </div>
                      </div>

                      {/* On / Off Toggle */}
                      <button
                        onClick={() => handleToggleAdSetStatus(adset)}
                        disabled={isUpdating}
                        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-bold border transition-all cursor-pointer disabled:opacity-50 ${
                          adset.status === "ACTIVE"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800"
                            : "bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700"
                        }`}
                        title="Click to pause or activate Ad Set"
                      >
                        {isUpdating ? (
                          <Loader2 className="w-3 h-3 animate-spin" />
                        ) : (
                          <Power className="w-3 h-3" />
                        )}
                        {adset.status === "ACTIVE" ? "ON (Active)" : "OFF (Paused)"}
                      </button>
                    </div>

                    {/* Budget + Metrics Row */}
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 pt-1 text-xs">
                      <div className="col-span-2 sm:col-span-1 bg-white dark:bg-slate-900 rounded-xl p-2.5 border border-slate-200/80 dark:border-slate-800">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">
                          {budgetLabel} Budget
                        </div>
                        {isEditingBudget ? (
                          <div className="flex items-center gap-1 mt-1">
                            <input
                              type="number"
                              min={1}
                              value={budgetDraft}
                              onChange={(e) => setBudgetDraft(e.target.value)}
                              className="w-20 px-1.5 py-0.5 text-xs rounded border border-indigo-400 bg-white dark:bg-slate-950 text-slate-900 dark:text-white outline-none"
                              placeholder="৳"
                            />
                            <button
                              onClick={() => saveBudget(adset)}
                              disabled={isUpdating}
                              className="p-1 rounded bg-emerald-600 text-white hover:bg-emerald-700"
                              title="Save"
                            >
                              <Check className="w-3 h-3" />
                            </button>
                            <button
                              onClick={() => setEditingBudgetId(null)}
                              className="p-1 rounded bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200"
                              title="Cancel"
                            >
                              <X className="w-3 h-3" />
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-center justify-between gap-1 mt-0.5">
                            <span className="font-bold text-slate-900 dark:text-white">
                              {budgetAmount != null ? `৳${Number(budgetAmount).toFixed(0)}` : "CBO / N/A"}
                            </span>
                            <button
                              onClick={() => startEditBudget(adset)}
                              className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-indigo-500"
                              title="Edit Ad Set Budget"
                            >
                              <Pencil className="w-3 h-3" />
                            </button>
                          </div>
                        )}
                      </div>

                      <div className="bg-white dark:bg-slate-900 rounded-xl p-2.5 border border-slate-200/80 dark:border-slate-800">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">Spend</div>
                        <div className="font-bold text-slate-900 dark:text-white mt-0.5">
                          ৳{Number(adset.spend).toFixed(0)}
                        </div>
                      </div>

                      <div className="bg-white dark:bg-slate-900 rounded-xl p-2.5 border border-slate-200/80 dark:border-slate-800">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">Clicks / CPC</div>
                        <div className="font-bold text-slate-900 dark:text-white mt-0.5">
                          {adset.clicks}{" "}
                          <span className="text-[10px] font-normal text-slate-400">
                            (৳{Number(adset.cpc).toFixed(2)})
                          </span>
                        </div>
                      </div>

                      <div className="bg-white dark:bg-slate-900 rounded-xl p-2.5 border border-slate-200/80 dark:border-slate-800">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">CTR</div>
                        <div className="font-bold text-slate-900 dark:text-white mt-0.5">
                          {Number(adset.ctr).toFixed(2)}%
                        </div>
                      </div>

                      <div className="bg-white dark:bg-slate-900 rounded-xl p-2.5 border border-slate-200/80 dark:border-slate-800">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">Purchases</div>
                        <div className="font-bold text-emerald-600 dark:text-emerald-400 mt-0.5">
                          {adset.purchases}
                        </div>
                      </div>
                    </div>

                    {/* Expand Ads Trigger */}
                    <button
                      onClick={() => toggleExpandAdset(adset.adset_id)}
                      className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      {isExpanded ? (
                        <ChevronDown className="w-3.5 h-3.5" />
                      ) : (
                        <ChevronRight className="w-3.5 h-3.5" />
                      )}
                      {isExpanded ? "Ads লুকান" : "ভেতরের Ads দেখুন ও On/Off করুন"}
                    </button>
                  </div>

                  {/* Expanded Ads Section */}
                  {isExpanded && (
                    <div className="border-t border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-3.5 space-y-2.5">
                      {loadingAds && adsList.length === 0 ? (
                        <div className="flex items-center gap-2 text-xs text-slate-500 py-2">
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          <span>Ads লোড হচ্ছে...</span>
                        </div>
                      ) : adsList.length === 0 ? (
                        <div className="text-xs text-slate-500 py-2">
                          এই Ad Set-এ কোনো Ad পাওয়া যায়নি।
                        </div>
                      ) : (
                        adsList.map((ad) => {
                          const adUpdating = updatingEntityId === ad.ad_id;
                          return (
                            <div
                              key={ad.ad_id}
                              className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/40"
                            >
                              <div className="flex items-start gap-3 min-w-0">
                                {ad.thumbnail_url ? (
                                  <img
                                    src={ad.thumbnail_url}
                                    alt={ad.name}
                                    className="w-11 h-11 rounded-lg object-cover border border-slate-200 dark:border-slate-700 shrink-0"
                                  />
                                ) : (
                                  <div className="w-11 h-11 rounded-lg bg-slate-200/70 dark:bg-slate-800 flex items-center justify-center shrink-0 text-slate-400">
                                    <ImageIcon className="w-4 h-4" />
                                  </div>
                                )}
                                <div className="min-w-0">
                                  <div className="font-bold text-xs text-slate-900 dark:text-white truncate">
                                    {ad.name}
                                  </div>
                                  {(ad.creative_title || ad.creative_body) && (
                                    <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate max-w-xs">
                                      {ad.creative_title || ad.creative_body}
                                    </div>
                                  )}
                                  <div className="text-[10px] text-slate-400 font-mono mt-0.5 flex flex-wrap items-center gap-2">
                                    <span>Spend: ৳{Number(ad.spend).toFixed(0)}</span>
                                    <span>Clicks: {ad.clicks}</span>
                                    <span>CTR: {Number(ad.ctr).toFixed(2)}%</span>
                                    <span>Purchases: {ad.purchases}</span>
                                  </div>
                                </div>
                              </div>

                              <button
                                onClick={() => handleToggleAdStatus(adset.adset_id, ad)}
                                disabled={adUpdating}
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-bold border transition-all shrink-0 self-start sm:self-center cursor-pointer disabled:opacity-50 ${
                                  ad.status === "ACTIVE"
                                    ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800"
                                    : "bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700"
                                }`}
                              >
                                {adUpdating ? (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                ) : (
                                  <Power className="w-3 h-3" />
                                )}
                                {ad.status === "ACTIVE" ? "ON" : "OFF"}
                              </button>
                            </div>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
