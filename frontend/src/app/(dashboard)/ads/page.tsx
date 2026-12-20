"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import {
  CampaignPerformanceItem,
  AdsKPIStats,
  UpdateMetaEntityInput,
} from "@/types";
import { adsApi, AdsDateRange } from "@/lib/ads";
import { authStorage } from "@/lib/auth";
import {
  getSessionCache,
  setSessionCache,
  clearSessionCache,
} from "@/lib/swr";
import { AdsStats } from "@/components/ads/AdsStats";
import { CampaignTable } from "@/components/ads/CampaignTable";
import { ConnectMetaModal } from "@/components/ads/ConnectMetaModal";
import { CampaignDrilldownDrawer } from "@/components/ads/CampaignDrilldownDrawer";
import { UnattributedOrdersCard } from "@/components/ads/UnattributedOrdersCard";
import { AutoSyncTimestamp } from "@/components/shared/AutoSyncTimestamp";
import {
  TrendingUp,
  RefreshCw,
  Key,
  AlertCircle,
  CheckCircle2,
  HelpCircle,
  Calendar,
} from "lucide-react";

const ADS_CACHE_PREFIX = "profitpulse_ads_cache";
const ADS_AUTO_REFRESH_MS = 60000;

const DATE_RANGE_OPTIONS: { value: AdsDateRange; label: string }[] = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "last_7d", label: "Last 7 Days" },
  { value: "last_30d", label: "Last 30 Days" },
  { value: "all", label: "All Time" },
];

interface AdsCacheData {
  campaigns: CampaignPerformanceItem[];
  kpis: AdsKPIStats | null;
}

function getAdsCacheKey(dateRange: AdsDateRange): string {
  const tenantId = authStorage.getActiveTenantId() || "default";
  return `${ADS_CACHE_PREFIX}:${tenantId}:${dateRange}`;
}

export default function AdsPage() {
  const [dateRange, setDateRange] = useState<AdsDateRange>("last_30d");
  const [campaigns, setCampaigns] = useState<CampaignPerformanceItem[]>([]);
  const [kpis, setKpis] = useState<AdsKPIStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [revalidating, setRevalidating] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [updatingCampaignId, setUpdatingCampaignId] = useState<string | null>(null);
  const [selectedCampaign, setSelectedCampaign] = useState<CampaignPerformanceItem | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);
  const [nextUpdateAt, setNextUpdateAt] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);
  const [isConnectModalOpen, setIsConnectModalOpen] = useState(false);

  const memoryCacheRef = useRef<Record<string, AdsCacheData>>({});
  const activeRequestRangeRef = useRef<AdsDateRange>(dateRange);

  const loadData = useCallback(
    async (targetRange: AdsDateRange, silent = false) => {
      activeRequestRangeRef.current = targetRange;
      const cacheKey = getAdsCacheKey(targetRange);
      if (silent) {
        setRevalidating(true);
      } else {
        setLoading(true);
      }
      setError(null);

      try {
        const [perfData, kpisData] = await Promise.all([
          adsApi.getCampaignPerformance(targetRange),
          adsApi.getAdsKPIs(targetRange),
        ]);

        const payload: AdsCacheData = { campaigns: perfData, kpis: kpisData };
        memoryCacheRef.current[cacheKey] = payload;
        setSessionCache<AdsCacheData>(cacheKey, payload);

        if (activeRequestRangeRef.current === targetRange) {
          setCampaigns(perfData);
          setKpis(kpisData);
          const now = new Date();
          setLastUpdatedAt(now);
          setNextUpdateAt(new Date(now.getTime() + ADS_AUTO_REFRESH_MS));
        }
      } catch (err: any) {
        console.error("Failed to load ads intelligence:", err);
        if (activeRequestRangeRef.current === targetRange) {
          setError(
            err?.message ||
              "Failed to load ads data. Ensure backend is running and workspace is active."
          );
        }
      } finally {
        if (activeRequestRangeRef.current === targetRange) {
          setLoading(false);
          setRevalidating(false);
        }
      }
    },
    []
  );

  // Instant SWR hydration when switching date ranges or mounting
  useEffect(() => {
    const cacheKey = getAdsCacheKey(dateRange);
    const memCached = memoryCacheRef.current[cacheKey];
    const sessCached = memCached || getSessionCache<AdsCacheData>(cacheKey);

    if (sessCached) {
      memoryCacheRef.current[cacheKey] = sessCached;
      setCampaigns(sessCached.campaigns);
      setKpis(sessCached.kpis);
      setLoading(false);
      loadData(dateRange, true);
    } else {
      loadData(dateRange, campaigns.length > 0);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dateRange, loadData]);

  useEffect(() => {
    const interval = setInterval(() => {
      loadData(dateRange, true);
    }, ADS_AUTO_REFRESH_MS);
    return () => clearInterval(interval);
  }, [dateRange, loadData]);

  const handleSyncInsights = async () => {
    setSyncing(true);
    setError(null);
    setActionSuccess(null);
    try {
      const preset = dateRange === "all" ? "maximum" : dateRange;
      const res = await adsApi.syncDailyInsights(preset);
      memoryCacheRef.current = {};
      clearSessionCache(`${ADS_CACHE_PREFIX}:`);
      await loadData(dateRange, campaigns.length > 0);
      setActionSuccess(
        res?.message || `Meta Ads ডেটা সিঙ্ক সম্পন্ন হয়েছে (${res?.synced_records ?? 0} রেকর্ড)।`
      );
    } catch (err: any) {
      setError(err?.message || "Failed to sync Meta insights.");
    } finally {
      setSyncing(false);
    }
  };

  const updateCachedCampaign = (
    campaignId: string,
    patch: Partial<CampaignPerformanceItem>
  ) => {
    setCampaigns((prev) => {
      const updated = prev.map((c) =>
        c.campaign_id === campaignId ? { ...c, ...patch } : c
      );
      const cacheKey = getAdsCacheKey(dateRange);
      const payload: AdsCacheData = { campaigns: updated, kpis };
      memoryCacheRef.current[cacheKey] = payload;
      setSessionCache<AdsCacheData>(cacheKey, payload);
      return updated;
    });
  };

  const handleToggleCampaignStatus = async (
    campaignId: string,
    nextStatus: "ACTIVE" | "PAUSED"
  ) => {
    setUpdatingCampaignId(campaignId);
    setError(null);
    setActionSuccess(null);
    try {
      const res = await adsApi.updateCampaign(campaignId, { status: nextStatus });
      updateCachedCampaign(campaignId, { status: res.status || nextStatus });
      setActionSuccess(res.message);
    } catch (err: any) {
      setError(err?.message || "Campaign স্ট্যাটাস আপডেট করা যায়নি।");
    } finally {
      setUpdatingCampaignId(null);
    }
  };

  const handleUpdateCampaignBudget = async (
    campaignId: string,
    input: UpdateMetaEntityInput
  ) => {
    setUpdatingCampaignId(campaignId);
    setError(null);
    setActionSuccess(null);
    try {
      const res = await adsApi.updateCampaign(campaignId, input);
      updateCachedCampaign(campaignId, {
        ...(res.daily_budget !== undefined ? { daily_budget: res.daily_budget } : {}),
        ...(res.lifetime_budget !== undefined ? { lifetime_budget: res.lifetime_budget } : {}),
      });
      setActionSuccess(res.message);
    } catch (err: any) {
      setError(err?.message || "Campaign বাজেট আপডেট করা যায়নি।");
    } finally {
      setUpdatingCampaignId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white flex items-center gap-2.5">
            <TrendingUp className="w-6 h-6 text-purple-600 dark:text-purple-400" />
            Meta Ads &amp; True ROAS Intelligence
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            এখান থেকেই Campaign/Ad Set/Ad On-Off, বাজেট পরিবর্তন এবং True ROAS &amp; POAS যাচাই করুন।
          </p>
        </div>

        <div className="flex flex-col items-start sm:items-end gap-1.5">
          <div className="flex items-center gap-2.5">
            <button
              onClick={handleSyncInsights}
              disabled={syncing}
              className="px-3.5 py-2 rounded-xl text-xs font-bold border border-purple-200 dark:border-purple-900/60 bg-purple-50 dark:bg-purple-950/40 text-purple-700 dark:text-purple-300 hover:bg-purple-100 dark:hover:bg-purple-900/50 transition-colors flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? "animate-spin" : ""}`} />
              {syncing ? "Syncing Meta..." : "Sync Meta Insights"}
            </button>

            <button
              onClick={() => setIsConnectModalOpen(true)}
              className="px-4 py-2 rounded-xl text-xs font-bold text-white bg-blue-600 hover:bg-blue-700 transition-all shadow-md shadow-blue-500/20 flex items-center gap-1.5 cursor-pointer"
            >
              <Key className="w-4 h-4" />
              Connect Ad Account
            </button>
          </div>

          <AutoSyncTimestamp
            lastUpdatedAt={lastUpdatedAt}
            nextUpdateAt={nextUpdateAt}
            isUpdating={loading || revalidating}
          />
        </div>
      </div>

      {/* Date Range Filter Pills */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex items-center gap-1.5 p-1 rounded-xl bg-slate-100 dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
          <span className="px-2 text-[11px] font-semibold text-slate-500 dark:text-slate-400 inline-flex items-center gap-1">
            <Calendar className="w-3.5 h-3.5" />
            সময়সীমা:
          </span>
          {DATE_RANGE_OPTIONS.map((opt) => {
            const active = dateRange === opt.value;
            return (
              <button
                key={opt.value}
                onClick={() => setDateRange(opt.value)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                  active
                    ? "bg-white dark:bg-slate-800 text-purple-700 dark:text-purple-300 shadow-xs border border-purple-200/70 dark:border-purple-700/60"
                    : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        {revalidating && !loading && (
          <span className="text-[11px] text-slate-400 inline-flex items-center gap-1.5">
            <RefreshCw className="w-3 h-3 animate-spin" />
            ব্যাকগ্রাউন্ডে আপডেট হচ্ছে...
          </span>
        )}
      </div>

      {/* Feedback / Error Banners */}
      {actionSuccess && (
        <div className="p-3.5 rounded-2xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/50 flex items-center gap-3 text-xs text-emerald-800 dark:text-emerald-300">
          <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
          <span>{actionSuccess}</span>
        </div>
      )}

      {error && (
        <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/50 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-300">
          <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
          <span>{error}</span>
        </div>
      )}

      {/* Ground-Truth Explanation Alert */}
      <div className="bg-gradient-to-r from-purple-900/10 via-indigo-900/10 to-blue-900/10 dark:from-purple-950/40 dark:via-indigo-950/40 dark:to-blue-950/40 p-4 rounded-2xl border border-purple-200/60 dark:border-purple-800/60 flex items-start gap-3 text-xs text-slate-700 dark:text-slate-300">
        <HelpCircle className="w-4 h-4 text-purple-600 dark:text-purple-400 shrink-0 mt-0.5" />
        <div className="leading-relaxed">
          <span className="font-bold text-slate-900 dark:text-white">Why True ROAS Matters: </span>
          Meta Ads Manager shows purchases claimed by the Facebook Pixel—ignoring fake phone numbers, cancelled orders, and courier return packages. Our intelligence engine reconciles each campaign&apos;s spend directly with{" "}
          <span className="font-semibold text-emerald-600 dark:text-emerald-400">
            actual cash collected by Steadfast &amp; Pathao
          </span>{" "}
          to display your real bank-account ROAS and Blended POAS (Profit On Ad Spend).
        </div>
      </div>

      {/* KPI Cards */}
      <AdsStats stats={kpis} />

      {/* Campaign Attribution & Comparison Table */}
      <CampaignTable
        campaigns={campaigns}
        loading={loading}
        updatingCampaignId={updatingCampaignId}
        onToggleStatus={handleToggleCampaignStatus}
        onUpdateBudget={handleUpdateCampaignBudget}
        onInspectCampaign={setSelectedCampaign}
      />

      {/* Phone and inbox orders that no campaign is credited for yet */}
      <UnattributedOrdersCard
        dateRange={dateRange}
        refreshKey={lastUpdatedAt}
        onAssigned={() => loadData(dateRange, true)}
      />

      {/* Campaign -> Ad Set -> Ad Slide-over Drawer */}
      <CampaignDrilldownDrawer
        campaign={selectedCampaign}
        dateRange={dateRange}
        onClose={() => setSelectedCampaign(null)}
        onEntityUpdated={() => loadData(dateRange, true)}
      />

      {/* Connect Meta Modal */}
      <ConnectMetaModal
        isOpen={isConnectModalOpen}
        onClose={() => setIsConnectModalOpen(false)}
        onConnected={() => loadData(dateRange, false)}
      />
    </div>
  );
}
