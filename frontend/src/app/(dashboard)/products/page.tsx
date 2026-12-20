"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { Product, CostCoverageStats, ProductCreateInput, BulkCostItem, BulkCostUploadResult } from "@/types";
import { productsApi } from "@/lib/products";
import { getSessionCache, setSessionCache } from "@/lib/swr";
import { ProductStats } from "@/components/products/ProductStats";
import { ProductTable } from "@/components/products/ProductTable";
import { AddProductModal } from "@/components/products/AddProductModal";
import { CostAuditModal } from "@/components/products/CostAuditModal";
import { BulkUploadModal } from "@/components/products/BulkUploadModal";
import { SmartCogsSetupModal, SmartCogsTab } from "@/components/products/SmartCogsSetupModal";
import { AutoSyncTimestamp } from "@/components/shared/AutoSyncTimestamp";
import { TablePager } from "@/components/shared/TablePager";
import { Plus, UploadCloud, AlertCircle, Percent, CheckCircle2, CloudDownload } from "lucide-react";

const PRODUCTS_CACHE_KEY = "profitpulse_products_cache";
const PRODUCTS_AUTO_REFRESH_MS = 60000;
const DEFAULT_PAGE_SIZE = 50;

interface ProductsCacheData {
  products: Product[];
  stats: CostCoverageStats | null;
  total: number;
  totalPages: number;
  categories: string[];
}

export default function ProductsPage() {
  const [products, setProducts] = useState<Product[]>([]);
  const [stats, setStats] = useState<CostCoverageStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);
  const [nextUpdateAt, setNextUpdateAt] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Filters state
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [costFilter, setCostFilter] = useState("all"); // 'all' | 'has_cost' | 'missing' | 'no_profit'
  const [categories, setCategories] = useState<string[]>([]);

  // Pagination state. `shownPage` is the page whose rows are on screen, `page` the one asked for.
  const [page, setPage] = useState(1);
  const [shownPage, setShownPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const currentViewRef = useRef("");
  const isDefaultView =
    !search.trim() && !categoryFilter && costFilter === "all" && page === 1 && pageSize === DEFAULT_PAGE_SIZE;

  const changeCostFilter = (filter: string) => {
    setCostFilter(filter);
    setPage(1);
  };

  // Modals state
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [editingProduct, setEditingProduct] = useState<Product | null>(null);
  const [auditProduct, setAuditProduct] = useState<Product | null>(null);
  const [isBulkModalOpen, setIsBulkModalOpen] = useState(false);
  const [smartModalTab, setSmartModalTab] = useState<SmartCogsTab | null>(null);
  const [syncingWc, setSyncingWc] = useState(false);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  // Load data with silent background revalidation
  const view = JSON.stringify([search, categoryFilter, costFilter, page, pageSize]);
  const loadData = useCallback(async (silent = false) => {
    if (!silent && products.length === 0) setLoading(true);
    setError(null);
    try {
      let hasCostParam: boolean | undefined = undefined;
      if (costFilter === "has_cost") hasCostParam = true;
      if (costFilter === "missing") hasCostParam = false;

      const [pageData, statsData] = await Promise.all([
        productsApi.getProductsPage({
          search: search.trim() || undefined,
          category: categoryFilter || undefined,
          has_cost: hasCostParam,
          no_profit: costFilter === "no_profit",
          page,
          page_size: pageSize,
        }),
        productsApi.getCostCoverageStats(),
      ]);
      if (currentViewRef.current !== view) return; // The user has moved on to other filters or another page

      setProducts(pageData.items);
      setTotal(pageData.total);
      setTotalPages(pageData.total_pages);
      setPage(pageData.page);
      setShownPage(pageData.page);
      setCategories(pageData.categories);
      setStats(statsData);
      const now = new Date();
      setLastUpdatedAt(now);
      setNextUpdateAt(new Date(now.getTime() + PRODUCTS_AUTO_REFRESH_MS));

      if (isDefaultView) {
        setSessionCache<ProductsCacheData>(PRODUCTS_CACHE_KEY, {
          products: pageData.items,
          stats: statsData,
          total: pageData.total,
          totalPages: pageData.total_pages,
          categories: pageData.categories,
        });
      }
    } catch (err: any) {
      console.error("Failed to load products data:", err);
      setError(err?.message || "Failed to load products. Make sure backend is running and workspace is selected.");
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter, costFilter, page, pageSize, view, isDefaultView, products.length]);

  useEffect(() => {
    currentViewRef.current = view;
    // 1. Immediately hydrate from client session cache for 0ms instant render
    const cached = getSessionCache<ProductsCacheData>(PRODUCTS_CACHE_KEY);
    if (cached?.total !== undefined && isDefaultView) {
      setProducts(cached.products);
      setStats(cached.stats);
      setTotal(cached.total);
      setTotalPages(cached.totalPages);
      setCategories(cached.categories);
      setShownPage(1);
      setLoading(false);
    }
    // 2. Silently revalidate fresh metrics in background
    loadData(!!cached);
  }, [loadData, view, isDefaultView]);

  useEffect(() => {
    const interval = setInterval(() => {
      loadData(true);
    }, PRODUCTS_AUTO_REFRESH_MS);
    return () => clearInterval(interval);
  }, [loadData]);

  const clearOverviewSessionCache = () => {
    if (typeof window !== "undefined") {
      Object.keys(sessionStorage).forEach((k) => {
        if (k.startsWith("profitpulse_overview_cache_") || k === PRODUCTS_CACHE_KEY) {
          sessionStorage.removeItem(k);
        }
      });
    }
  };

  // Handlers
  const handleCreateOrUpdateProduct = async (data: ProductCreateInput) => {
    if (editingProduct) {
      await productsApi.updateProduct(editingProduct.id, data);
    } else {
      await productsApi.createProduct(data);
    }
    clearOverviewSessionCache();
    await loadData();
  };

  const handleUpdateCost = async (productId: string, newCost: number, reason: string) => {
    await productsApi.updateCostPrice(productId, {
      new_cost_price: newCost,
      reason,
    });
    clearOverviewSessionCache();
    await loadData();
  };

  const handleInlineUpdateCost = async (productId: string, newCost: number) => {
    await productsApi.updateCostPrice(productId, {
      new_cost_price: newCost,
      reason: "Inline quick-edit cost update",
    });
    clearOverviewSessionCache();
    await loadData(true);
  };

  const handleQuickSyncWooCommerce = async () => {
    setSyncingWc(true);
    setError(null);
    setActionBanner(null);
    try {
      const res = await productsApi.syncFromWooCommerce({
        include_variations: true,
        auto_backfill_orders: true,
      });
      setActionBanner(res.message);
      clearOverviewSessionCache();
      await loadData();
    } catch (err: any) {
      setError(err?.message || "Failed to sync products from WooCommerce.");
    } finally {
      setSyncingWc(false);
    }
  };

  const handleDeleteProduct = async (productId: string) => {
    if (!window.confirm("Are you sure you want to delete this product? This action cannot be undone.")) {
      return;
    }
    try {
      await productsApi.deleteProduct(productId);
      clearOverviewSessionCache();
      await loadData();
    } catch (err: any) {
      alert(err?.message || "Failed to delete product.");
    }
  };

  const handleBulkUpload = async (items: BulkCostItem[]): Promise<BulkCostUploadResult> => {
    const res = await productsApi.bulkUploadCosts(items, true);
    clearOverviewSessionCache();
    return res;
  };

  return (
    <div className="space-y-6">
      {/* Top Banner / Actions Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Product Catalog & Cost (COGS) Management
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Track unit cost prices, packaging overheads, profit margins, and audit cost history.
          </p>
        </div>

        <div className="flex flex-col items-start sm:items-end gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handleQuickSyncWooCommerce}
              disabled={syncingWc}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-emerald-500/40 bg-emerald-50 dark:bg-emerald-950/40 text-xs font-semibold text-emerald-700 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/50 shadow-xs transition-colors cursor-pointer disabled:opacity-60"
            >
              <CloudDownload className={`w-4 h-4 ${syncingWc ? "animate-bounce" : ""}`} />
              {syncingWc ? "Syncing Store..." : "Sync WooCommerce"}
            </button>

            <button
              onClick={() => setSmartModalTab("margin_rule")}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-purple-500/30 bg-purple-50 dark:bg-purple-950/40 text-xs font-semibold text-purple-700 dark:text-purple-300 hover:bg-purple-100 dark:hover:bg-purple-900/50 shadow-xs transition-colors cursor-pointer"
            >
              <Percent className="w-4 h-4" />
              Bulk Cost % Rule
            </button>

            <button
              onClick={() => setIsBulkModalOpen(true)}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 shadow-xs transition-colors cursor-pointer"
            >
              <UploadCloud className="w-4 h-4 text-blue-500" />
              CSV Export / Upload
            </button>

            <button
              onClick={() => {
                setEditingProduct(null);
                setIsAddModalOpen(true);
              }}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-xs font-semibold text-white shadow-xs transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Add Product
            </button>
          </div>

          <AutoSyncTimestamp
            lastUpdatedAt={lastUpdatedAt}
            nextUpdateAt={nextUpdateAt}
            isUpdating={loading}
          />
        </div>
      </div>

      {/* Sync / Bulk Success Notice */}
      {actionBanner && (
        <div className="p-3.5 rounded-2xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 text-xs flex items-center justify-between">
          <div className="flex items-center gap-2 font-medium">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{actionBanner}</span>
          </div>
          <button
            onClick={() => setActionBanner(null)}
            className="text-[11px] font-semibold hover:underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Error Notice */}
      {error && (
        <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300 text-xs flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
          <button
            onClick={() => loadData()}
            className="px-2.5 py-1 rounded-lg bg-rose-100 dark:bg-rose-900/60 font-semibold text-[11px] hover:bg-rose-200"
          >
            Retry
          </button>
        </div>
      )}

      {/* 1. Cost Coverage & Health KPI Cards */}
      <ProductStats
        stats={stats}
        selectedFilter={costFilter}
        onFilterMissingCost={() => changeCostFilter(costFilter === "missing" ? "all" : "missing")}
        onFilterNoProfit={() => changeCostFilter(costFilter === "no_profit" ? "all" : "no_profit")}
      />

      {/* 2. Responsive Product Table */}
      <ProductTable
        products={products}
        loading={loading}
        search={search}
        onSearchChange={(value) => {
          setSearch(value);
          setPage(1);
        }}
        categoryFilter={categoryFilter}
        onCategoryFilterChange={(value) => {
          setCategoryFilter(value);
          setPage(1);
        }}
        costFilter={costFilter}
        onCostFilterChange={changeCostFilter}
        categories={categories}
        onOpenAuditModal={(prod) => setAuditProduct(prod)}
        onOpenEditModal={(prod) => {
          setEditingProduct(prod);
          setIsAddModalOpen(true);
        }}
        onDeleteProduct={handleDeleteProduct}
        onInlineUpdateCost={handleInlineUpdateCost}
        footer={
          <TablePager
            page={page}
            pageSize={pageSize}
            total={total}
            totalPages={totalPages}
            itemCount={products.length}
            noun="products"
            fetching={page !== shownPage}
            onPageChange={setPage}
            onPageSizeChange={(size) => {
              setPageSize(size);
              setPage(1);
            }}
          />
        }
      />

      {/* Smart COGS Setup Modal (Sync / Margin Rule / CSV / Single) */}
      <SmartCogsSetupModal
        isOpen={smartModalTab !== null}
        initialTab={smartModalTab ?? "margin_rule"}
        categories={categories}
        onClose={() => setSmartModalTab(null)}
        onSuccess={() => loadData()}
      />

      {/* Add / Edit Product Modal */}
      <AddProductModal
        isOpen={isAddModalOpen}
        onClose={() => {
          setIsAddModalOpen(false);
          setEditingProduct(null);
        }}
        onSubmit={handleCreateOrUpdateProduct}
        editProduct={editingProduct}
      />

      {/* Cost Audit & History Modal */}
      <CostAuditModal
        isOpen={!!auditProduct}
        onClose={() => setAuditProduct(null)}
        product={auditProduct}
        onUpdateCost={handleUpdateCost}
      />

      {/* Bulk CSV Upload Modal */}
      <BulkUploadModal
        isOpen={isBulkModalOpen}
        onClose={() => setIsBulkModalOpen(false)}
        onUpload={handleBulkUpload}
        onSuccessRefresh={() => loadData()}
      />
    </div>
  );
}
