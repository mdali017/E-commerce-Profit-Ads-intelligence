"use client";

import Link from "next/link";
import { useEffect, useState, useCallback, useRef } from "react";
import {
  CourierShipment,
  CourierKPIStats,
  CourierCredential,
  PaginatedCourierShipmentsResponse,
} from "@/types";
import { couriersApi } from "@/lib/couriers";
import { authStorage } from "@/lib/auth";
import { jobsApi, BackgroundJob } from "@/lib/jobs";
import { getSessionCache, setSessionCache, clearSessionCache } from "@/lib/swr";
import { CourierStats } from "@/components/couriers/CourierStats";
import { ShipmentTable } from "@/components/couriers/ShipmentTable";
import { ConfigureCourierModal } from "@/components/couriers/ConfigureCourierModal";
import { ImportCourierParcelsModal } from "@/components/couriers/ImportCourierParcelsModal";
import { ShipmentDetailDrawer } from "@/components/couriers/ShipmentDetailDrawer";
import { BackgroundJobToast } from "@/components/shared/BackgroundJobToast";
import { AutoSyncTimestamp } from "@/components/shared/AutoSyncTimestamp";
import {
  Truck,
  RefreshCw,
  Search,
  Key,
  CheckCircle2,
  Clock,
  RotateCcw,
  AlertCircle,
  BarChart3,
  Banknote,
  Settings2,
  Radio,
  Upload,
} from "lucide-react";

const COURIER_PAGE_CACHE_PREFIX = "profitpulse_courier_page_v2_";
const COURIER_SUMMARY_CACHE_PREFIX = "profitpulse_courier_summary_v2_";
const COURIER_STALE_MS = 30000;

interface CachedPageEntry {
  data: PaginatedCourierShipmentsResponse;
  fetchedAt: number;
}

interface CourierSummaryCache {
  kpis: CourierKPIStats | null;
  credentials: CourierCredential[];
  fetchedAt: number;
}

// Fast in-memory SWR cache for instant 0ms tab & page switching across renders
const memoryPageCache = new Map<string, CachedPageEntry>();

const STATUS_TABS = [
  { id: "all", label: "All Parcels" },
  { id: "in_transit", label: "In Transit / Delivery", icon: Truck },
  { id: "delivered", label: "Delivered", icon: CheckCircle2 },
  { id: "booked", label: "Booked", icon: Clock },
  { id: "returned", label: "Returned", icon: RotateCcw },
];

const COURIER_AUTO_REFRESH_MS = 45000;

export default function CouriersPage() {
  const [shipments, setShipments] = useState<CourierShipment[]>([]);
  const [kpis, setKpis] = useState<CourierKPIStats | null>(null);
  const [credentials, setCredentials] = useState<CourierCredential[]>([]);
  const [loading, setLoading] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [polling, setPolling] = useState(false);
  const [activeJob, setActiveJob] = useState<BackgroundJob | null>(null);
  const [pollNote, setPollNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Pagination & Filters state
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [selectedStatus, setSelectedStatus] = useState("all");
  const [providerFilter, setProviderFilter] = useState("all");
  const [settlementFilter, setSettlementFilter] = useState("all");
  const [daysFilter, setDaysFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");

  useEffect(() => {
    if (debouncedSearch === search) return;
    const t = setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [search, debouncedSearch]);

  // Modals state
  const [isConfigModalOpen, setIsConfigModalOpen] = useState(false);
  const [isImportModalOpen, setIsImportModalOpen] = useState(false);
  const [selectedShipment, setSelectedShipment] = useState<CourierShipment | null>(null);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);
  const [nextUpdateAt, setNextUpdateAt] = useState<Date | null>(null);

  const activeQueryKeyRef = useRef<string>("");

  const buildPageCacheKey = useCallback(
    (targetPage: number) => {
      const tid = authStorage.getActiveTenantId() || "default";
      const q = debouncedSearch.trim().toLowerCase();
      return `${COURIER_PAGE_CACHE_PREFIX}${tid}_${selectedStatus}_${providerFilter}_${settlementFilter}_${daysFilter}_${pageSize}_${targetPage}_${q}`;
    },
    [selectedStatus, providerFilter, settlementFilter, daysFilter, pageSize, debouncedSearch]
  );

  const readCachedPage = useCallback((cacheKey: string): CachedPageEntry | null => {
    const mem = memoryPageCache.get(cacheKey);
    if (mem) return mem;
    const sess = getSessionCache<CachedPageEntry>(cacheKey);
    if (sess) {
      memoryPageCache.set(cacheKey, sess);
      return sess;
    }
    return null;
  }, []);

  const writeCachedPage = useCallback(
    (cacheKey: string, data: PaginatedCourierShipmentsResponse, persistSession: boolean) => {
      const entry: CachedPageEntry = { data, fetchedAt: Date.now() };
      memoryPageCache.set(cacheKey, entry);
      if (persistSession && !debouncedSearch.trim()) {
        setSessionCache<CachedPageEntry>(cacheKey, entry);
      }
    },
    [debouncedSearch]
  );

  const invalidateCourierCache = useCallback(() => {
    memoryPageCache.clear();
    clearSessionCache(COURIER_PAGE_CACHE_PREFIX);
    clearSessionCache(COURIER_SUMMARY_CACHE_PREFIX);
  }, []);

  const prefetchPage = useCallback(
    async (targetPage: number) => {
      const cacheKey = buildPageCacheKey(targetPage);
      if (readCachedPage(cacheKey)) return;
      try {
        const pageData = await couriersApi.getShipmentsPaginated({
          status: selectedStatus !== "all" ? selectedStatus : undefined,
          provider: providerFilter !== "all" ? providerFilter : undefined,
          is_settled:
            settlementFilter === "settled"
              ? true
              : settlementFilter === "unsettled"
              ? false
              : undefined,
          days: daysFilter !== "all" ? Number(daysFilter) : undefined,
          search: debouncedSearch.trim() || undefined,
          page: targetPage,
          page_size: pageSize,
        });
        writeCachedPage(cacheKey, pageData, targetPage <= 3);
      } catch {
        // Silent background prefetch failure is safe to ignore
      }
    },
    [
      buildPageCacheKey,
      readCachedPage,
      writeCachedPage,
      selectedStatus,
      providerFilter,
      settlementFilter,
      daysFilter,
      debouncedSearch,
      pageSize,
    ]
  );

  const loadShipmentsOnly = useCallback(
    async (silent = false) => {
      const cacheKey = buildPageCacheKey(page);
      activeQueryKeyRef.current = cacheKey;
      if (!silent) {
        setFetching(true);
      }
      setError(null);
      try {
        const pageData = await couriersApi.getShipmentsPaginated({
          status: selectedStatus !== "all" ? selectedStatus : undefined,
          provider: providerFilter !== "all" ? providerFilter : undefined,
          is_settled:
            settlementFilter === "settled"
              ? true
              : settlementFilter === "unsettled"
              ? false
              : undefined,
          days: daysFilter !== "all" ? Number(daysFilter) : undefined,
          search: debouncedSearch.trim() || undefined,
          page,
          page_size: pageSize,
        });

        writeCachedPage(cacheKey, pageData, page <= 3);

        // Ignore stale response if user already switched tabs/pages while request was in flight
        if (activeQueryKeyRef.current !== cacheKey) {
          return pageData;
        }

        setShipments(pageData.items);
        setTotal(pageData.total);
        setTotalPages(pageData.total_pages);
        if (pageData.page !== page) {
          setPage(pageData.page);
        }
        const now = new Date();
        setLastUpdatedAt(now);
        setNextUpdateAt(new Date(now.getTime() + COURIER_AUTO_REFRESH_MS));

        if (pageData.page < pageData.total_pages) {
          setTimeout(() => {
            prefetchPage(pageData.page + 1);
          }, 150);
        }
        return pageData;
      } catch (err: any) {
        if (activeQueryKeyRef.current === cacheKey) {
          console.error("Failed to load courier shipments:", err);
          setError(
            err?.message ||
              "Failed to load courier data. Ensure backend is running and workspace is active."
          );
        }
        return null;
      } finally {
        if (activeQueryKeyRef.current === cacheKey) {
          setLoading(false);
          setFetching(false);
        }
      }
    },
    [
      buildPageCacheKey,
      writeCachedPage,
      prefetchPage,
      page,
      pageSize,
      selectedStatus,
      providerFilter,
      settlementFilter,
      daysFilter,
      debouncedSearch,
    ]
  );

  const loadSummary = useCallback(async () => {
    const tid = authStorage.getActiveTenantId() || "default";
    const summaryKey = `${COURIER_SUMMARY_CACHE_PREFIX}${tid}`;
    try {
      const [kpisData, credsData] = await Promise.all([
        couriersApi.getCourierKPIs(),
        couriersApi.getCredentials().catch(() => [] as CourierCredential[]),
      ]);
      setKpis(kpisData);
      setCredentials(credsData);
      setSessionCache<CourierSummaryCache>(summaryKey, {
        kpis: kpisData,
        credentials: credsData,
        fetchedAt: Date.now(),
      });
      return { kpisData, credsData };
    } catch {
      return null;
    }
  }, []);

  const loadData = useCallback(
    async (silent = false, forceInvalidate = false) => {
      if (forceInvalidate) {
        invalidateCourierCache();
      }
      await Promise.all([loadShipmentsOnly(silent), loadSummary()]);
    },
    [invalidateCourierCache, loadShipmentsOnly, loadSummary]
  );

  // Hydrate summary cache + load initial summary (KPIs & credentials) once on mount
  useEffect(() => {
    const tid = authStorage.getActiveTenantId() || "default";
    const summaryKey = `${COURIER_SUMMARY_CACHE_PREFIX}${tid}`;
    const cachedSummary = getSessionCache<CourierSummaryCache>(summaryKey);
    if (cachedSummary) {
      setKpis(cachedSummary.kpis);
      setCredentials(cachedSummary.credentials);
    }
    loadSummary();
  }, [loadSummary]);

  // Instant 0ms SWR hydration on tab/page/filter change; only fetch if missing or stale
  useEffect(() => {
    const cacheKey = buildPageCacheKey(page);
    const cached = readCachedPage(cacheKey);
    if (cached) {
      activeQueryKeyRef.current = cacheKey;
      setShipments(cached.data.items);
      setTotal(cached.data.total);
      setTotalPages(cached.data.total_pages);
      setLoading(false);
      setFetching(false);

      const isFresh = Date.now() - cached.fetchedAt < COURIER_STALE_MS;
      if (!isFresh) {
        loadShipmentsOnly(true);
      } else if (cached.data.page < cached.data.total_pages) {
        setTimeout(() => {
          prefetchPage(cached.data.page + 1);
        }, 150);
      }
      return;
    }

    loadShipmentsOnly(false);
  }, [buildPageCacheKey, readCachedPage, loadShipmentsOnly, prefetchPage, page]);

  // Workspace switcher support
  useEffect(() => {
    const handler = () => loadData(false, true);
    window.addEventListener("tenantChanged", handler);
    return () => window.removeEventListener("tenantChanged", handler);
  }, [loadData]);

  // Silent auto-refresh every 45 seconds
  useEffect(() => {
    const interval = setInterval(() => {
      loadData(true, false);
    }, COURIER_AUTO_REFRESH_MS);
    return () => clearInterval(interval);
  }, [loadData]);

  const handleViewShipment = (shipment: CourierShipment) => {
    setSelectedShipment(shipment);
    setIsDrawerOpen(true);
  };

  const handleSyncShipment = async (shipmentId: string) => {
    const updated = await couriersApi.syncShipmentStatus(shipmentId);
    if (selectedShipment?.id === shipmentId) {
      setSelectedShipment(updated);
    }
    await loadData(false, true);
  };

  const activeCredentials = credentials.filter((c) => c.is_active);

  const handlePollConnectedCouriers = async () => {
    if (activeCredentials.length === 0) {
      setPollNote("No courier connected yet. Connect Steadfast, Pathao, or eCourier first.");
      return;
    }
    setPolling(true);
    setPollNote(null);
    try {
      const init = await jobsApi.triggerCourierSync();
      setActiveJob({
        job_id: init.job_id,
        type: "courier_polling",
        status: "queued",
        progress: 10,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      });
      const completedJob = await jobsApi.pollJobUntilDone(init.job_id, (job) => {
        setActiveJob(job);
      });
      const summary = completedJob.result?.courier_summary;
      if (summary) {
        setPollNote(
          summary.message ||
            `Courier sync complete: matched ${summary.matched_orders || 0} order(s), checked ${summary.checked || 0} parcel(s), updated ${summary.updated || 0}.`
        );
      }
      await loadData(false, true);
    } catch (err: any) {
      setPollNote(err?.message || "Courier sync failed.");
    } finally {
      setPolling(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white flex items-center gap-2.5">
            <Truck className="w-6 h-6 text-indigo-600 dark:text-indigo-400" />
            Courier Tracking & COD Intelligence
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Unified Steadfast, Pathao, and eCourier tracking, automated polling, and COD cash reconciliation.
          </p>
          <div className="flex flex-wrap items-center gap-2 mt-2.5">
            <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
              Active Connectors:
            </span>
            {activeCredentials.length > 0 ? (
              activeCredentials.map((c) => (
                <span
                  key={c.id}
                  className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800"
                  title={
                    c.last_synced_at
                      ? `Last synced: ${new Date(c.last_synced_at).toLocaleString()}`
                      : "Connected"
                  }
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  <span className="capitalize">{c.provider}</span>
                  {c.is_default && (
                    <span className="text-[9px] px-1.5 py-0.2 rounded bg-emerald-200/70 dark:bg-emerald-800/70 font-bold uppercase tracking-wider">
                      Default
                    </span>
                  )}
                </span>
              ))
            ) : (
              <span className="text-xs text-amber-600 dark:text-amber-400 font-medium">
                No courier connected yet
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-col items-start lg:items-end gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/couriers/settlements"
              className="px-3.5 py-2 rounded-xl text-xs font-bold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-1.5"
            >
              <Banknote className="w-3.5 h-3.5 text-emerald-500" />
              Settlements
            </Link>

            <Link
              href="/couriers/analytics"
              className="px-3.5 py-2 rounded-xl text-xs font-bold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-1.5"
            >
              <BarChart3 className="w-3.5 h-3.5 text-indigo-500" />
              Analytics
            </Link>

            <Link
              href="/settings/couriers"
              className="px-3.5 py-2 rounded-xl text-xs font-bold border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-1.5"
            >
              <Settings2 className="w-3.5 h-3.5 text-slate-500" />
              API Settings
            </Link>

            <button
              type="button"
              onClick={() => setIsImportModalOpen(true)}
              disabled={activeCredentials.length === 0}
              className="px-3 py-2 rounded-xl text-xs font-bold border border-indigo-200 dark:border-indigo-900/60 bg-indigo-50 dark:bg-indigo-950/30 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
              title="Import existing parcels by consignment ID or CSV from your courier portal"
            >
              <Upload className="w-3.5 h-3.5" />
              Import Existing
            </button>

            <button
              type="button"
              onClick={handlePollConnectedCouriers}
              disabled={polling || activeCredentials.length === 0}
              className="px-3 py-2 rounded-xl text-xs font-bold border border-amber-200 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300 hover:bg-amber-100 flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
              title="Sync orders & live parcel status for all connected couriers"
            >
              <Radio className={`w-3.5 h-3.5 ${polling ? "animate-pulse" : ""}`} />
              {polling ? "Syncing..." : "Sync Couriers"}
            </button>

            <button
              onClick={() => setIsConfigModalOpen(true)}
              className="px-4 py-2 rounded-xl text-xs font-bold text-white bg-indigo-600 hover:bg-indigo-700 transition-all shadow-md shadow-indigo-500/20 flex items-center gap-1.5 cursor-pointer"
            >
              <Key className="w-4 h-4" />
              Connect Courier API
            </button>
          </div>

          <AutoSyncTimestamp
            lastUpdatedAt={lastUpdatedAt}
            nextUpdateAt={nextUpdateAt}
            isUpdating={loading}
          />
        </div>
      </div>

      {/* Poll Notification */}
      {pollNote && (
        <div className="p-3 rounded-2xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-900/50 text-xs text-indigo-800 dark:text-indigo-200 flex items-center justify-between">
          <span>{pollNote}</span>
          <button onClick={() => setPollNote(null)} className="text-[11px] font-bold underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Error Banner */}
      {error && (
        <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/50 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-300">
          <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
          <span>{error}</span>
        </div>
      )}

      {/* KPI Cards */}
      <CourierStats
        stats={kpis}
        selectedStatus={selectedStatus}
        onSelectStatus={(st) => {
          setSelectedStatus(st);
          setPage(1);
        }}
      />

      {/* Status Filter Tabs */}
      <div className="flex items-center gap-1 border-b border-slate-200 dark:border-slate-800 overflow-x-auto pb-1 text-xs">
        {STATUS_TABS.map((tab) => {
          const isActive = selectedStatus === tab.id;
          let count = 0;
          if (kpis) {
            if (tab.id === "all") count = kpis.total_shipments;
            if (tab.id === "in_transit") count = kpis.in_transit_count;
            if (tab.id === "delivered") count = kpis.delivered_count;
            if (tab.id === "booked") count = kpis.booked_count;
            if (tab.id === "returned") count = kpis.returned_count;
          }

          return (
            <button
              key={tab.id}
              onClick={() => {
                setSelectedStatus(tab.id);
                setPage(1);
              }}
              className={`px-4 py-2.5 rounded-xl font-bold whitespace-nowrap transition-all flex items-center gap-2 ${
                isActive
                  ? "bg-slate-900 text-white dark:bg-white dark:text-slate-900 shadow-xs"
                  : "text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
              }`}
            >
              {tab.label}
              <span
                className={`text-[10px] px-1.5 py-0.5 rounded-full font-extrabold ${
                  isActive
                    ? "bg-slate-700 text-slate-100 dark:bg-slate-200 dark:text-slate-900"
                    : "bg-slate-100 dark:bg-slate-800 text-slate-500"
                }`}
              >
                {count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Search & Multi-Filters Bar */}
      <div className="flex flex-col md:flex-row items-center justify-between gap-3 bg-white dark:bg-slate-900 p-3 rounded-2xl border border-slate-200 dark:border-slate-800">
        <div className="relative w-full md:w-80">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            placeholder="Search Consignment, Tracking, Phone, Name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full text-xs pl-9 pr-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white focus:outline-hidden focus:border-indigo-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2 w-full md:w-auto">
          <select
            value={providerFilter}
            onChange={(e) => {
              setProviderFilter(e.target.value);
              setPage(1);
            }}
            className="text-xs px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200 focus:outline-hidden"
          >
            <option value="all">All Couriers</option>
            <option value="steadfast">Steadfast Courier</option>
            <option value="pathao">Pathao Courier</option>
            <option value="ecourier">eCourier</option>
          </select>

          <select
            value={settlementFilter}
            onChange={(e) => {
              setSettlementFilter(e.target.value);
              setPage(1);
            }}
            className="text-xs px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200 focus:outline-hidden"
          >
            <option value="all">All Settlements</option>
            <option value="unsettled">Unsettled Cash</option>
            <option value="settled">Settled</option>
          </select>

          <select
            value={daysFilter}
            onChange={(e) => {
              setDaysFilter(e.target.value);
              setPage(1);
            }}
            className="text-xs px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200 focus:outline-hidden"
          >
            <option value="all">All Time</option>
            <option value="1">Last 24 Hours</option>
            <option value="7">Last 7 Days</option>
            <option value="30">Last 30 Days</option>
          </select>
        </div>
      </div>

      {/* Shipment Table */}
      <ShipmentTable
        shipments={shipments}
        loading={loading}
        fetching={fetching}
        page={page}
        pageSize={pageSize}
        total={total}
        totalPages={totalPages}
        onPageChange={(nextPage) => setPage(nextPage)}
        onPageSizeChange={(nextSize) => {
          setPageSize(nextSize);
          setPage(1);
        }}
        onViewShipment={handleViewShipment}
        onSyncShipment={handleSyncShipment}
        connectedProviders={activeCredentials.map((c) => c.provider)}
      />

      {/* Configure Courier API Modal */}
      <ConfigureCourierModal
        isOpen={isConfigModalOpen}
        onClose={() => setIsConfigModalOpen(false)}
        onSaved={() => loadData(false, true)}
      />

      {/* Import Existing / Portal Parcels Modal */}
      <ImportCourierParcelsModal
        isOpen={isImportModalOpen}
        onClose={() => setIsImportModalOpen(false)}
        onImported={() => loadData(false, true)}
        credentials={credentials}
      />

      {/* Shipment Detail & Tracking Timeline Drawer */}
      <ShipmentDetailDrawer
        shipment={selectedShipment}
        isOpen={isDrawerOpen}
        onClose={() => {
          setIsDrawerOpen(false);
          setSelectedShipment(null);
        }}
        onUpdated={(updated) => {
          setSelectedShipment(updated);
          loadData(true, true);
        }}
      />

      {/* Floating Background Sync Toast */}
      <BackgroundJobToast
        job={activeJob}
        onDismiss={() => setActiveJob(null)}
        title="Courier Shipment Polling"
      />
    </div>
  );
}
