"use client";

import React, { useEffect, useRef, useState, useCallback } from "react";
import {
  PnLSummary,
  PnLTimeSeriesPoint,
  BreakEvenAnalysis,
  OperatingExpense,
  ProductPnLItem,
} from "@/types";
import { financeApi, ExpenseCategoryItem } from "@/lib/finance";
import { getSessionCache, setSessionCache } from "@/lib/swr";
import { localDateString } from "@/lib/dates";
import { PnLSummaryHero } from "@/components/pnl/PnLSummaryHero";
import { PnLWaterfall } from "@/components/pnl/PnLWaterfall";
import { PnLTrendChart } from "@/components/pnl/PnLTrendChart";
import { ExpenseModal } from "@/components/pnl/ExpenseModal";
import { ExpenseTable } from "@/components/pnl/ExpenseTable";
import { ProductPnLTable } from "@/components/pnl/ProductPnLTable";
import { AutoSyncTimestamp } from "@/components/shared/AutoSyncTimestamp";
import { DataQualityNotice } from "@/components/shared/DataQualityNotice";
import {
  TrendingUp,
  Download,
  Plus,
  Calendar,
  Layers,
  Package,
  Receipt,
} from "lucide-react";

const PNL_AUTO_REFRESH_MS = 60000;

interface PnLCacheData {
  summary: PnLSummary | null;
  trends: PnLTimeSeriesPoint[];
  breakeven: BreakEvenAnalysis | null;
  expenses: OperatingExpense[];
  categories: ExpenseCategoryItem[];
  productPnl: ProductPnLItem[];
}

const EMPTY_PNL: PnLCacheData = {
  summary: null,
  trends: [],
  breakeven: null,
  expenses: [],
  categories: [],
  productPnl: [],
};

export default function PnLPage() {
  const [dateRange, setDateRange] = useState<"7d" | "30d" | "month" | "today">("7d");
  const [dateBasis, setDateBasis] = useState<"delivery_date" | "order_date">("delivery_date");
  const [activeTab, setActiveTab] = useState<"waterfall" | "products" | "expenses">("waterfall");

  const [summary, setSummary] = useState<PnLSummary | null>(null);
  const [trends, setTrends] = useState<PnLTimeSeriesPoint[]>([]);
  const [breakeven, setBreakeven] = useState<BreakEvenAnalysis | null>(null);
  const [expenses, setExpenses] = useState<OperatingExpense[]>([]);
  const [categories, setCategories] = useState<ExpenseCategoryItem[]>([]);
  const [productPnl, setProductPnl] = useState<ProductPnLItem[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const latestViewRef = useRef("");
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);
  const [nextUpdateAt, setNextUpdateAt] = useState<Date | null>(null);
  const [isExpenseModalOpen, setIsExpenseModalOpen] = useState(false);

  // Calculate start & end date strings based on preset
  const getDateBounds = useCallback(() => {
    const start = new Date();
    if (dateRange === "7d") start.setDate(start.getDate() - 6);
    else if (dateRange === "30d") start.setDate(start.getDate() - 29);
    else if (dateRange === "month") start.setDate(1);
    return { start: localDateString(start), end: localDateString() };
  }, [dateRange]);

  const applyData = useCallback((next: PnLCacheData) => {
    setSummary(next.summary);
    setTrends(next.trends);
    setBreakeven(next.breakeven);
    setExpenses(next.expenses);
    setCategories(next.categories);
    setProductPnl(next.productPnl);
  }, []);

  const loadData = useCallback(async () => {
    const { start, end } = getDateBounds();
    const cacheKey = `profitpulse_pnl_${dateRange}_${dateBasis}`;
    latestViewRef.current = cacheKey;

    // Each block loads on its own, so one failing request does not blank the whole page
    const [sumRes, trendRes, beRes, expRes, catRes, prodRes] = await Promise.allSettled([
      financeApi.getPnLSummary(start, end, dateBasis),
      financeApi.getPnLTimeseries(start, end, dateBasis),
      financeApi.getBreakEvenAnalysis(start, end, dateBasis),
      financeApi.getExpenses(start, end),
      financeApi.getExpenseCategories(),
      financeApi.getProductPnL(start, end),
    ]);
    if (latestViewRef.current !== cacheKey) return; // The user has moved to another period

    if (sumRes.status === "fulfilled") setSummary(sumRes.value);
    if (trendRes.status === "fulfilled") setTrends(trendRes.value);
    if (beRes.status === "fulfilled") setBreakeven(beRes.value);
    if (expRes.status === "fulfilled") setExpenses(expRes.value);
    if (catRes.status === "fulfilled") setCategories(catRes.value);
    if (prodRes.status === "fulfilled") setProductPnl(prodRes.value);

    const failure = [sumRes, trendRes, beRes, expRes, catRes, prodRes].find((r) => r.status === "rejected");
    setError(
      failure
        ? `হিসাবের কিছু অংশ আনা যায়নি: ${failure.reason instanceof Error ? failure.reason.message : "সার্ভারের সমস্যা"}`
        : null
    );
    if (
      sumRes.status === "fulfilled" &&
      trendRes.status === "fulfilled" &&
      beRes.status === "fulfilled" &&
      expRes.status === "fulfilled" &&
      catRes.status === "fulfilled" &&
      prodRes.status === "fulfilled"
    ) {
      const now = new Date();
      setLastUpdatedAt(now);
      setNextUpdateAt(new Date(now.getTime() + PNL_AUTO_REFRESH_MS));
      setSessionCache<PnLCacheData>(cacheKey, {
        summary: sumRes.value,
        trends: trendRes.value,
        breakeven: beRes.value,
        expenses: expRes.value,
        categories: catRes.value,
        productPnl: prodRes.value,
      });
    }
    setLoading(false);
  }, [dateBasis, dateRange, getDateBounds]);

  useEffect(() => {
    // 1. Show the last known figures of this period at once. Figures of another period are never kept on screen
    const cached = getSessionCache<PnLCacheData>(`profitpulse_pnl_${dateRange}_${dateBasis}`);
    applyData(cached ?? EMPTY_PNL);
    setLoading(!cached);
    // 2. Revalidate, now and every minute
    loadData();
    const interval = setInterval(loadData, PNL_AUTO_REFRESH_MS);
    return () => clearInterval(interval);
  }, [dateRange, dateBasis, loadData, applyData]);

  async function handleDeleteExpense(id: string) {
    if (!confirm("Are you sure you want to delete this operating expense?")) return;
    try {
      await financeApi.deleteExpense(id);
      loadData();
    } catch (err) {
      alert("Failed to delete expense");
    }
  }

  function handleExportCsv() {
    const { start, end } = getDateBounds();
    const url = financeApi.getExportCsvUrl(start, end, dateBasis);
    window.open(url, "_blank");
  }

  return (
    <div className="space-y-6">
      {/* Page Header & Controls */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black tracking-tight text-slate-900 dark:text-white flex items-center gap-2.5">
            <TrendingUp className="w-6 h-6 text-emerald-500" />
            Profit &amp; Loss (P&amp;L) Financial Engine
          </h1>
          <p className="text-xs md:text-sm text-slate-500 dark:text-slate-400 mt-0.5">
            Real cash-basis financial intelligence matching courier delivery collections, COGS, and ad spend.
          </p>
        </div>

        <div className="flex flex-col items-start lg:items-end gap-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            {/* Date Basis Switcher */}
            <div className="bg-slate-100 dark:bg-slate-800 p-1 rounded-xl flex items-center text-xs font-semibold">
              <button
                onClick={() => setDateBasis("delivery_date")}
                className={`px-3 py-1.5 rounded-lg transition-all cursor-pointer ${
                  dateBasis === "delivery_date"
                    ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-xs"
                    : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
                }`}
              >
                Delivery Date (Cash)
              </button>
              <button
                onClick={() => setDateBasis("order_date")}
                className={`px-3 py-1.5 rounded-lg transition-all cursor-pointer ${
                  dateBasis === "order_date"
                    ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-xs"
                    : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
                }`}
              >
                Order Date (Cohort)
              </button>
            </div>

            {/* Date Range Presets */}
            <div className="bg-slate-100 dark:bg-slate-800 p-1 rounded-xl flex items-center text-xs font-semibold">
              {(["today", "7d", "30d", "month"] as const).map((r) => (
                <button
                  key={r}
                  onClick={() => setDateRange(r)}
                  className={`px-2.5 py-1.5 rounded-lg transition-all cursor-pointer ${
                    dateRange === r
                      ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-xs"
                      : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
                  }`}
                >
                  {r === "today"
                    ? "Today"
                    : r === "7d"
                    ? "7 Days"
                    : r === "30d"
                    ? "30 Days"
                    : "This Month"}
                </button>
              ))}
            </div>

            {/* Action Buttons */}
            <button
              onClick={() => setIsExpenseModalOpen(true)}
              className="flex items-center gap-1.5 px-3.5 py-2 bg-slate-900 dark:bg-white text-white dark:text-slate-900 rounded-xl text-xs font-bold hover:bg-slate-800 dark:hover:bg-slate-100 transition-all shadow-xs cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Add Expense
            </button>

            <button
              onClick={handleExportCsv}
              className="flex items-center gap-1.5 px-3.5 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl text-xs font-bold transition-all shadow-md shadow-emerald-600/20 cursor-pointer"
            >
              <Download className="w-4 h-4" />
              Export CSV
            </button>
          </div>

          <AutoSyncTimestamp
            lastUpdatedAt={lastUpdatedAt}
            nextUpdateAt={nextUpdateAt}
            isUpdating={loading}
          />
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/50 text-xs text-rose-800 dark:text-rose-300"
        >
          {error}
        </div>
      )}

      {/* Hero Summary & Benchmarks */}
      <PnLSummaryHero
        summary={summary}
        breakeven={breakeven}
        currency={summary?.currency || "BDT"}
      />

      <DataQualityNotice quality={summary?.data_quality} />

      {/* Navigation Tabs */}
      <div className="flex border-b border-slate-200 dark:border-slate-800 gap-6 text-sm font-semibold">
        <button
          onClick={() => setActiveTab("waterfall")}
          className={`pb-3 flex items-center gap-2 border-b-2 transition-all ${
            activeTab === "waterfall"
              ? "border-emerald-500 text-emerald-600 dark:text-emerald-400"
              : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
          }`}
        >
          <Layers className="w-4 h-4" />
          Waterfall &amp; Daily Trajectory
        </button>

        <button
          onClick={() => setActiveTab("products")}
          className={`pb-3 flex items-center gap-2 border-b-2 transition-all ${
            activeTab === "products"
              ? "border-emerald-500 text-emerald-600 dark:text-emerald-400"
              : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
          }`}
        >
          <Package className="w-4 h-4" />
          Product Profitability ({productPnl.length})
        </button>

        <button
          onClick={() => setActiveTab("expenses")}
          className={`pb-3 flex items-center gap-2 border-b-2 transition-all ${
            activeTab === "expenses"
              ? "border-emerald-500 text-emerald-600 dark:text-emerald-400"
              : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
          }`}
        >
          <Receipt className="w-4 h-4" />
          Operating Expenses ({expenses.length})
        </button>
      </div>

      {/* Tab Panels */}
      {activeTab === "waterfall" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-7">
            <PnLWaterfall
              items={summary?.waterfall || []}
              currency={summary?.currency || "BDT"}
            />
          </div>
          <div className="lg:col-span-5">
            <PnLTrendChart
              points={trends}
              loading={loading}
              currency={summary?.currency || "BDT"}
            />
          </div>
        </div>
      )}

      {activeTab === "products" && (
        <ProductPnLTable
          products={productPnl}
          currency={summary?.currency || "BDT"}
        />
      )}

      {activeTab === "expenses" && (
        <ExpenseTable
          expenses={expenses}
          onDelete={handleDeleteExpense}
          currency={summary?.currency || "BDT"}
        />
      )}

      {/* Add Expense Modal */}
      <ExpenseModal
        isOpen={isExpenseModalOpen}
        onClose={() => setIsExpenseModalOpen(false)}
        onSuccess={loadData}
        categories={categories}
        currency={summary?.currency || "BDT"}
      />
    </div>
  );
}
