"use client";

import { backdropClose } from "@/lib/modal";
import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import Link from "next/link";
import {
  BulkCostItem,
  BulkCostUploadResult,
  BulkMarginRuleResponse,
  OrderCatalogBootstrapResponse,
  Product,
  WooCommerceProductSyncResponse,
} from "@/types";
import { productsApi } from "@/lib/products";
import {
  X,
  RefreshCw,
  Percent,
  FileSpreadsheet,
  Plus,
  CheckCircle2,
  AlertCircle,
  Download,
  UploadCloud,
  ShoppingBag,
  Sparkles,
  ArrowRight,
  ExternalLink,
  Layers,
  Search,
  Save,
  Flame,
} from "lucide-react";

export type SmartCogsTab = "sync" | "margin_rule" | "csv" | "single";

interface SmartCogsSetupModalProps {
  isOpen: boolean;
  initialTab?: SmartCogsTab;
  categories?: string[];
  onClose: () => void;
  onSuccess: () => void;
}

/** Robust RFC-4180-safe CSV line parser (handles quoted commas like "Bedsheet, King Size"). */
function parseCsvLine(line: string): string[] {
  const result: string[] = [];
  let current = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        current += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      result.push(current.trim());
      current = "";
    } else {
      current += ch;
    }
  }
  result.push(current.trim());
  return result;
}

export function SmartCogsSetupModal({
  isOpen,
  initialTab = "sync",
  categories = [],
  onClose,
  onSuccess,
}: SmartCogsSetupModalProps) {
  const [activeTab, setActiveTab] = useState<SmartCogsTab>(initialTab);

  // Sync Store tab state + live synced catalog inline cost editor
  const [syncingWc, setSyncingWc] = useState(false);
  const [wcSyncResult, setWcSyncResult] = useState<WooCommerceProductSyncResponse | null>(null);
  const [importingOrders, setImportingOrders] = useState(false);
  const [orderImportResult, setOrderImportResult] = useState<OrderCatalogBootstrapResponse | null>(null);
  const [catalogProducts, setCatalogProducts] = useState<Product[]>([]);
  const [loadingCatalog, setLoadingCatalog] = useState(false);
  const [draftCosts, setDraftCosts] = useState<Record<string, { cost: string; pkg: string }>>({});
  const [tableSearch, setTableSearch] = useState("");
  const [showMissingOnly, setShowMissingOnly] = useState(false);
  const [savingDrafts, setSavingDrafts] = useState(false);
  const [draftSaveResult, setDraftSaveResult] = useState<BulkCostUploadResult | null>(null);

  // Bulk Margin Rule tab state
  const [costPercent, setCostPercent] = useState("60");
  const [rulePackaging, setRulePackaging] = useState("20");
  const [ruleHandling, setRuleHandling] = useState("10");
  const [ruleCategory, setRuleCategory] = useState("");
  const [onlyMissingCost, setOnlyMissingCost] = useState(true);
  const [applyingRule, setApplyingRule] = useState(false);
  const [ruleResult, setRuleResult] = useState<BulkMarginRuleResponse | null>(null);

  // CSV tab state
  const [exportingCsv, setExportingCsv] = useState(false);
  const [parsedItems, setParsedItems] = useState<BulkCostItem[]>([]);
  const [csvFileName, setCsvFileName] = useState<string | null>(null);
  const [uploadingCsv, setUploadingCsv] = useState(false);
  const [csvResult, setCsvResult] = useState<BulkCostUploadResult | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Single Product tab state
  const [name, setName] = useState("");
  const [sku, setSku] = useState("");
  const [category, setCategory] = useState("");
  const [regularPrice, setRegularPrice] = useState("");
  const [costPrice, setCostPrice] = useState("");
  const [packagingCost, setPackagingCost] = useState("0");
  const [handlingCost, setHandlingCost] = useState("0");
  const [savingSingle, setSavingSingle] = useState(false);
  const [singleSavedMsg, setSingleSavedMsg] = useState<string | null>(null);

  // Shared error notice
  const [error, setError] = useState<string | null>(null);

  const loadCatalogProducts = useCallback(async () => {
    setLoadingCatalog(true);
    try {
      const list = await productsApi.getProducts({ limit: 200 });
      setCatalogProducts(list);
    } catch {
      // Non-fatal; user can still sync or add manually
    } finally {
      setLoadingCatalog(false);
    }
  }, []);

  useEffect(() => {
    if (isOpen) {
      setActiveTab(initialTab);
      setError(null);
      setDraftSaveResult(null);
      loadCatalogProducts();
    }
  }, [isOpen, initialTab, loadCatalogProducts]);

  // Derived categories combining passed props + loaded catalog
  const allCategories = useMemo(() => {
    const set = new Set<string>(categories);
    catalogProducts.forEach((p) => {
      if (p.category) set.add(p.category);
    });
    return Array.from(set).sort();
  }, [categories, catalogProducts]);

  // Filtered products for inline table
  const missingCount = useMemo(
    () => catalogProducts.filter((p) => !p.has_cost).length,
    [catalogProducts]
  );

  const filteredCatalog = useMemo(() => {
    const q = tableSearch.trim().toLowerCase();
    return catalogProducts.filter((p) => {
      if (showMissingOnly && p.has_cost) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        (p.sku || "").toLowerCase().includes(q) ||
        (p.category || "").toLowerCase().includes(q)
      );
    });
  }, [catalogProducts, tableSearch, showMissingOnly]);

  // Compute valid changed items ready for 1-click batch save
  const pendingDraftItems = useMemo(() => {
    const items: BulkCostItem[] = [];
    for (const p of catalogProducts) {
      const draft = draftCosts[p.id];
      if (!draft) continue;
      const costNum = parseFloat(draft.cost);
      if (isNaN(costNum) || costNum <= 0) continue;
      const pkgNum = draft.pkg.trim() !== "" ? parseFloat(draft.pkg) : undefined;
      items.push({
        sku: p.sku || undefined,
        product_name: p.name,
        cost_price: costNum,
        packaging_cost: pkgNum !== undefined && !isNaN(pkgNum) && pkgNum >= 0 ? pkgNum : undefined,
        reason: "Quick inline COGS setup",
      });
    }
    return items;
  }, [catalogProducts, draftCosts]);

  if (!isOpen) return null;

  // After a finishing action succeeds, leave the success message visible for a moment, then close.
  const closeSoon = () => {
    window.setTimeout(onClose, 1500);
  };

  const clearSessionOverviewCache = () => {
    if (typeof window !== "undefined") {
      Object.keys(sessionStorage).forEach((k) => {
        if (k.startsWith("profitpulse_overview_cache_") || k === "profitpulse_products_cache") {
          sessionStorage.removeItem(k);
        }
      });
    }
  };

  const updateDraftField = (product: Product, field: "cost" | "pkg", value: string) => {
    setDraftSaveResult(null);
    setDraftCosts((prev) => {
      const existing = prev[product.id] ?? {
        cost:
          product.cost_price !== null && product.cost_price !== undefined
            ? String(Number(product.cost_price))
            : "",
        pkg: String(Number(product.packaging_cost || 0)),
      };
      return {
        ...prev,
        [product.id]: {
          ...existing,
          [field]: value,
        },
      };
    });
  };

  const handleSaveAllDraftCosts = async () => {
    if (pendingDraftItems.length === 0) return;
    setSavingDrafts(true);
    setError(null);
    setDraftSaveResult(null);
    try {
      const res = await productsApi.bulkUploadCosts(pendingDraftItems, true);
      setDraftSaveResult(res);
      setDraftCosts({});
      clearSessionOverviewCache();
      await loadCatalogProducts();
      onSuccess();
      if (!res.errors || res.errors.length === 0) closeSoon();
    } catch (err: any) {
      setError(err?.message || "Failed to save product costs.");
    } finally {
      setSavingDrafts(false);
    }
  };

  // 1. WooCommerce 1-Click Sync
  const handleSyncWooCommerce = async () => {
    setSyncingWc(true);
    setError(null);
    setWcSyncResult(null);
    setDraftSaveResult(null);
    try {
      const res = await productsApi.syncFromWooCommerce({
        include_variations: true,
        auto_backfill_orders: true,
      });
      setWcSyncResult(res);
      clearSessionOverviewCache();
      await loadCatalogProducts();
      onSuccess();
    } catch (err: any) {
      setError(err?.message || "Failed to sync products from WooCommerce.");
    } finally {
      setSyncingWc(false);
    }
  };

  // 2. Import Ordered Products
  const handleImportFromOrders = async () => {
    setImportingOrders(true);
    setError(null);
    setOrderImportResult(null);
    setDraftSaveResult(null);
    try {
      const res = await productsApi.importFromOrders();
      setOrderImportResult(res);
      clearSessionOverviewCache();
      await loadCatalogProducts();
      onSuccess();
    } catch (err: any) {
      setError(err?.message || "Failed to import products from orders.");
    } finally {
      setImportingOrders(false);
    }
  };

  // 3. Apply Bulk Margin Rule
  const handleApplyMarginRule = async (e: React.FormEvent) => {
    e.preventDefault();
    const pct = parseFloat(costPercent);
    if (isNaN(pct) || pct <= 0 || pct > 100) {
      setError("Cost percentage must be between 1 and 100.");
      return;
    }
    setApplyingRule(true);
    setError(null);
    setRuleResult(null);
    try {
      const res = await productsApi.applyBulkMarginRule({
        cost_percent_of_price: pct,
        packaging_cost: parseFloat(rulePackaging) || 0,
        handling_cost: parseFloat(ruleHandling) || 0,
        only_missing_cost: onlyMissingCost,
        category: ruleCategory || undefined,
        auto_backfill_orders: true,
      });
      setRuleResult(res);
      clearSessionOverviewCache();
      await loadCatalogProducts();
      onSuccess();
      closeSoon();
    } catch (err: any) {
      setError(err?.message || "Failed to apply bulk cost % rule.");
    } finally {
      setApplyingRule(false);
    }
  };

  // 4. CSV Export & Parse & Upload
  const handleExportCsv = async (missingOnly: boolean) => {
    setExportingCsv(true);
    setError(null);
    try {
      await productsApi.downloadCostCsv(missingOnly);
    } catch (err: any) {
      setError(err?.message || "Failed to download CSV template.");
    } finally {
      setExportingCsv(false);
    }
  };

  const handleCsvFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setCsvFileName(file.name);
    setError(null);
    setCsvResult(null);

    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        const text = String(ev.target?.result || "");
        const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
        if (lines.length < 2) {
          setError("CSV must contain a header row and at least one product row.");
          return;
        }
        const headers = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
        const skuIdx = headers.findIndex((h) => h === "sku" || h === "product_sku");
        const nameIdx = headers.findIndex(
          (h) => h === "product_name" || h === "name" || h === "title"
        );
        const costIdx = headers.findIndex(
          (h) => h === "cost_price" || h === "cost" || h === "cogs" || h === "unit_cost"
        );
        const pkgIdx = headers.findIndex(
          (h) => h === "packaging_cost" || h === "packaging"
        );
        const hndIdx = headers.findIndex(
          (h) => h === "handling_cost" || h === "handling"
        );
        const rsnIdx = headers.findIndex((h) => h === "reason" || h === "note");

        if ((skuIdx === -1 && nameIdx === -1) || costIdx === -1) {
          setError(
            "CSV must contain 'cost_price' plus either 'sku' or 'product_name'. Click 'Download Missing-Cost CSV' first!"
          );
          return;
        }

        const items: BulkCostItem[] = [];
        for (let i = 1; i < lines.length; i++) {
          const row = parseCsvLine(lines[i]);
          const rowSku = skuIdx !== -1 ? row[skuIdx] : "";
          const rowName = nameIdx !== -1 ? row[nameIdx] : "";
          const costVal = parseFloat(row[costIdx]);
          if ((rowSku || rowName) && !isNaN(costVal) && costVal > 0) {
            items.push({
              sku: rowSku || undefined,
              product_name: rowName || undefined,
              cost_price: costVal,
              packaging_cost:
                pkgIdx !== -1 && !isNaN(parseFloat(row[pkgIdx]))
                  ? parseFloat(row[pkgIdx])
                  : undefined,
              handling_cost:
                hndIdx !== -1 && !isNaN(parseFloat(row[hndIdx]))
                  ? parseFloat(row[hndIdx])
                  : undefined,
              reason: rsnIdx !== -1 && row[rsnIdx] ? row[rsnIdx] : "CSV bulk upload",
            });
          }
        }
        if (items.length === 0) {
          setError(
            "No rows with a valid positive 'cost_price' were found. Fill in the cost_price column in Excel and re-upload."
          );
          return;
        }
        setParsedItems(items);
      } catch {
        setError("Failed to parse CSV file. Please check the file format.");
      }
    };
    reader.readAsText(file);
  };

  const handleUploadCsv = async () => {
    if (parsedItems.length === 0) return;
    setUploadingCsv(true);
    setError(null);
    try {
      const res = await productsApi.bulkUploadCosts(parsedItems, true);
      setCsvResult(res);
      setParsedItems([]);
      clearSessionOverviewCache();
      await loadCatalogProducts();
      onSuccess();
      if (!res.errors || res.errors.length === 0) closeSoon();
    } catch (err: any) {
      setError(err?.message || "Failed to apply CSV costs.");
    } finally {
      setUploadingCsv(false);
    }
  };

  // 5. Single Product Create
  const handleSaveSingleProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    const priceNum = parseFloat(regularPrice);
    if (!name.trim() || isNaN(priceNum) || priceNum < 0) {
      setError("Product name and valid selling price are required.");
      return;
    }
    setSavingSingle(true);
    setError(null);
    setSingleSavedMsg(null);
    try {
      await productsApi.createProduct({
        name: name.trim(),
        sku: sku.trim() || undefined,
        category: category.trim() || undefined,
        regular_price: priceNum,
        cost_price: costPrice.trim() ? parseFloat(costPrice) : null,
        packaging_cost: parseFloat(packagingCost) || 0,
        handling_cost: parseFloat(handlingCost) || 0,
        is_active: true,
      });
      setSingleSavedMsg(`Saved "${name.trim()}" & updated profit metrics!`);
      setName("");
      setSku("");
      setRegularPrice("");
      setCostPrice("");
      clearSessionOverviewCache();
      await loadCatalogProducts();
      onSuccess();
    } catch (err: any) {
      setError(err?.message || "Failed to save product.");
    } finally {
      setSavingSingle(false);
    }
  };

  const samplePrice = 1000;
  const pctNum = parseFloat(costPercent) || 0;
  const sampleCost = Math.round((samplePrice * pctNum) / 100);
  const samplePkg = parseFloat(rulePackaging) || 0;
  const sampleHnd = parseFloat(ruleHandling) || 0;
  const sampleProfit = samplePrice - sampleCost - samplePkg - sampleHnd;
  const sampleMargin = ((sampleProfit / samplePrice) * 100).toFixed(1);

  const tabs: { id: SmartCogsTab; label: string; icon: React.ReactNode }[] = [
    {
      id: "sync",
      label: "1-Click Store Sync",
      icon: <RefreshCw className="w-3.5 h-3.5" />,
    },
    {
      id: "margin_rule",
      label: "Bulk Cost % Rule",
      icon: <Percent className="w-3.5 h-3.5" />,
    },
    {
      id: "csv",
      label: "CSV / Excel",
      icon: <FileSpreadsheet className="w-3.5 h-3.5" />,
    },
    {
      id: "single",
      label: "Single Product",
      icon: <Plus className="w-3.5 h-3.5" />,
    },
  ];

  const isWideModal = activeTab === "sync" && catalogProducts.length > 0;

  return (
    <div {...backdropClose(onClose)} className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-xs overflow-y-auto">
      <div
        className={`bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl w-full ${
          isWideModal ? "max-w-4xl" : "max-w-2xl"
        } shadow-2xl overflow-hidden my-4 transition-all`}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100 dark:border-slate-800">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-amber-500/15 text-amber-500 flex items-center justify-center">
              <Layers className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Smart Product Catalog &amp; Bulk COGS Setup
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                ১টি হোক বা ১,০০০+ প্রোডাক্ট — সিঙ্ক করে সরাসরি এখানেই কস্ট বসান, অথবা বাল্ক রুল/CSV ব্যবহার করুন।
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 rounded-full hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Mode Switcher Tabs */}
        <div className="px-6 pt-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 p-1 rounded-2xl bg-slate-100 dark:bg-slate-800/70">
            {tabs.map((tab) => {
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    setActiveTab(tab.id);
                    setError(null);
                  }}
                  className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl text-xs font-semibold transition-all cursor-pointer ${
                    active
                      ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-xs"
                      : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                  }`}
                >
                  {tab.icon}
                  <span className="truncate">{tab.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Body */}
        <div className="p-6 space-y-4 max-h-[75vh] overflow-y-auto">
          {error && (
            <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-300 text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {/* TAB 1: 1-CLICK STORE SYNC + LIVE INLINE COST EDITOR */}
          {activeTab === "sync" && (
            <div className="space-y-4">
              {/* Compact Sync Actions Row */}
              <div className="p-4 rounded-2xl border border-emerald-500/30 bg-emerald-50/30 dark:bg-emerald-950/15 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                        1-Click WooCommerce Product Auto-Sync
                      </h3>
                      <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                        Recommended
                      </span>
                    </div>
                    <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                      স্টোর থেকে সব প্রোডাক্ট, SKU ও সেলিং প্রাইস টেনে আনুন, তারপর নিচেই সরাসরি Cost Price বসিয়ে সেভ করুন।
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={handleSyncWooCommerce}
                      disabled={syncingWc}
                      className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-bold flex items-center gap-1.5 shadow-xs transition-colors cursor-pointer"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${syncingWc ? "animate-spin" : ""}`} />
                      <span>{syncingWc ? "Syncing..." : "Sync WooCommerce"}</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleImportFromOrders}
                      disabled={importingOrders}
                      title="Discover products already sold via orders"
                      className="px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 text-xs font-semibold hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-1.5 cursor-pointer disabled:opacity-60"
                    >
                      <ShoppingBag className="w-3.5 h-3.5 text-blue-500" />
                      <span>{importingOrders ? "Scanning..." : "From Orders"}</span>
                    </button>
                  </div>
                </div>

                {wcSyncResult && (
                  <div className="p-3 rounded-xl bg-white dark:bg-slate-900 border border-emerald-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400 font-bold">
                      <CheckCircle2 className="w-4 h-4 shrink-0" />
                      <span>{wcSyncResult.message}</span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => setActiveTab("margin_rule")}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-purple-600 text-white text-[11px] font-semibold hover:bg-purple-700 cursor-pointer"
                      >
                        <span>Bulk Cost % Rule</span>
                        <ArrowRight className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setActiveTab("csv")}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 text-[11px] font-semibold hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                      >
                        <span>CSV Export</span>
                      </button>
                    </div>
                  </div>
                )}

                {orderImportResult && (
                  <div className="p-2.5 rounded-xl bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 text-blue-700 dark:text-blue-300 text-xs flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>{orderImportResult.message}</span>
                  </div>
                )}
              </div>

              {/* LIVE SYNCED PRODUCTS LIST WITH DIRECT EDITABLE COST COLUMN */}
              {loadingCatalog && catalogProducts.length === 0 ? (
                <div className="p-6 rounded-2xl border border-slate-200 dark:border-slate-800 text-center text-xs text-slate-400">
                  Loading synced products...
                </div>
              ) : catalogProducts.length > 0 ? (
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/40 overflow-hidden">
                  {/* Table Toolbar */}
                  <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-xs font-bold text-slate-900 dark:text-white">
                        Synced Products ({catalogProducts.length})
                      </span>
                      {missingCount > 0 ? (
                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                          {missingCount} missing cost
                        </span>
                      ) : (
                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300">
                          100% COGS set
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      <div className="flex items-center bg-slate-100 dark:bg-slate-800 p-0.5 rounded-lg text-[11px]">
                        <button
                          type="button"
                          onClick={() => setShowMissingOnly(false)}
                          className={`px-2 py-1 rounded-md font-semibold cursor-pointer ${
                            !showMissingOnly
                              ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-xs"
                              : "text-slate-500"
                          }`}
                        >
                          All ({catalogProducts.length})
                        </button>
                        <button
                          type="button"
                          onClick={() => setShowMissingOnly(true)}
                          className={`px-2 py-1 rounded-md font-semibold cursor-pointer ${
                            showMissingOnly
                              ? "bg-amber-500/20 text-amber-700 dark:text-amber-300"
                              : "text-slate-500"
                          }`}
                        >
                          Missing ({missingCount})
                        </button>
                      </div>

                      <div className="relative w-44">
                        <Search className="w-3.5 h-3.5 absolute left-2.5 top-2 text-slate-400" />
                        <input
                          type="text"
                          value={tableSearch}
                          onChange={(e) => setTableSearch(e.target.value)}
                          placeholder="Filter products..."
                          className="w-full pl-7 pr-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs focus:outline-hidden"
                        />
                      </div>
                    </div>
                  </div>

                  {/* Draft Save Confirmation Banner */}
                  {draftSaveResult && (
                    <div className="px-4 py-2.5 bg-emerald-50 dark:bg-emerald-950/40 border-b border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 text-xs font-semibold flex items-center gap-2">
                      <CheckCircle2 className="w-4 h-4 shrink-0" />
                      <span>
                        Saved cost price for {draftSaveResult.updated_count} product(s)
                        {draftSaveResult.orders_recalculated
                          ? ` & recalculated ${draftSaveResult.orders_recalculated} historical order(s)!`
                          : "!"}
                      </span>
                    </div>
                  )}

                  {/* Scrollable Spreadsheet Table */}
                  <div className="max-h-64 overflow-y-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 z-10 bg-slate-50 dark:bg-slate-900 text-slate-500 dark:text-slate-400 uppercase text-[10px] font-bold border-b border-slate-100 dark:border-slate-800">
                        <tr>
                          <th className="px-4 py-2.5">Product &amp; SKU</th>
                          <th className="px-3 py-2.5 text-right">Selling Price</th>
                          <th className="px-3 py-2.5 w-36">Cost Price (COGS ৳)</th>
                          <th className="px-3 py-2.5 w-24">Pkg (৳)</th>
                          <th className="px-4 py-2.5 text-right">Unit Profit</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
                        {filteredCatalog.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-4 py-6 text-center text-slate-400 text-xs">
                              No products match this filter.
                            </td>
                          </tr>
                        ) : (
                          filteredCatalog.map((prod) => {
                            const draft = draftCosts[prod.id];
                            const costStr =
                              draft !== undefined
                                ? draft.cost
                                : prod.cost_price !== null && prod.cost_price !== undefined
                                ? String(Number(prod.cost_price))
                                : "";
                            const pkgStr =
                              draft !== undefined
                                ? draft.pkg
                                : String(Number(prod.packaging_cost || 0));

                            const selling = Number(prod.regular_price || 0);
                            const parsedCost = parseFloat(costStr);
                            const parsedPkg = parseFloat(pkgStr) || 0;
                            const hasLiveCost = !isNaN(parsedCost) && parsedCost > 0;
                            const liveProfit = hasLiveCost
                              ? selling - parsedCost - parsedPkg - Number(prod.handling_cost || 0)
                              : null;
                            const liveMargin =
                              liveProfit !== null && selling > 0
                                ? ((liveProfit / selling) * 100).toFixed(0)
                                : null;
                            const isEdited = draft !== undefined && hasLiveCost;

                            return (
                              <tr
                                key={prod.id}
                                className={`transition-colors ${
                                  isEdited
                                    ? "bg-emerald-50/40 dark:bg-emerald-950/15"
                                    : "hover:bg-slate-50/60 dark:hover:bg-slate-800/30"
                                }`}
                              >
                                <td className="px-4 py-2.5">
                                  <div className="flex items-center gap-2.5">
                                    {prod.image_url ? (
                                      <img
                                        src={prod.image_url}
                                        alt={prod.name}
                                        className="w-9 h-9 rounded-lg object-cover border border-slate-200 dark:border-slate-700 shrink-0 bg-slate-100 dark:bg-slate-800"
                                      />
                                    ) : (
                                      <div className="w-9 h-9 rounded-lg bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 flex items-center justify-center text-[10px] font-bold text-slate-500 uppercase shrink-0">
                                        {prod.name.slice(0, 2)}
                                      </div>
                                    )}
                                    <div className="min-w-0">
                                      <div className="flex items-center gap-1.5 flex-wrap">
                                        <span className="font-semibold text-slate-900 dark:text-white">
                                          {prod.name}
                                        </span>
                                        {(prod.order_count ?? 0) > 0 && (
                                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[9px] font-bold bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                                            <Flame className="w-2.5 h-2.5" />
                                            {prod.order_count}
                                          </span>
                                        )}
                                      </div>
                                      <div className="flex items-center gap-2 mt-0.5 text-[10px] text-slate-400">
                                        <span className="font-mono">{prod.sku || "No SKU"}</span>
                                        {prod.category && <span>• {prod.category}</span>}
                                      </div>
                                    </div>
                                  </div>
                                </td>

                                <td className="px-3 py-2.5 text-right font-semibold text-slate-700 dark:text-slate-200 whitespace-nowrap">
                                  ৳{selling.toLocaleString()}
                                </td>

                                <td className="px-3 py-2.5">
                                  <div className="relative">
                                    <span className="absolute left-2.5 top-1.5 text-[11px] text-slate-400">
                                      ৳
                                    </span>
                                    <input
                                      type="number"
                                      min="0"
                                      step="0.01"
                                      value={costStr}
                                      onChange={(e) => updateDraftField(prod, "cost", e.target.value)}
                                      placeholder="Enter cost"
                                      aria-label={`Cost price for ${prod.name}`}
                                      className={`w-full pl-6 pr-2 py-1.5 rounded-lg border text-xs font-semibold focus:outline-hidden focus:ring-2 transition-colors ${
                                        isEdited
                                          ? "border-emerald-500 bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 focus:ring-emerald-500/30"
                                          : !hasLiveCost
                                          ? "border-amber-400/70 dark:border-amber-600/60 bg-amber-50/40 dark:bg-amber-950/20 text-slate-900 dark:text-white focus:ring-amber-500/30"
                                          : "border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-blue-500/30"
                                      }`}
                                    />
                                  </div>
                                </td>

                                <td className="px-3 py-2.5">
                                  <input
                                    type="number"
                                    min="0"
                                    step="1"
                                    value={pkgStr}
                                    onChange={(e) => updateDraftField(prod, "pkg", e.target.value)}
                                    placeholder="0"
                                    aria-label={`Packaging cost for ${prod.name}`}
                                    className="w-full px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 text-xs focus:outline-hidden focus:ring-2 focus:ring-blue-500/30"
                                  />
                                </td>

                                <td className="px-4 py-2.5 text-right whitespace-nowrap">
                                  {liveProfit !== null ? (
                                    <div>
                                      <span
                                        className={`font-bold ${
                                          liveProfit >= 0
                                            ? "text-emerald-600 dark:text-emerald-400"
                                            : "text-rose-600 dark:text-rose-400"
                                        }`}
                                      >
                                        {liveProfit >= 0 ? "+" : ""}৳{Math.round(liveProfit).toLocaleString()}
                                      </span>
                                      {liveMargin !== null && (
                                        <span className="text-[10px] text-slate-400 block">
                                          {liveMargin}% margin
                                        </span>
                                      )}
                                    </div>
                                  ) : (
                                    <span className="text-[11px] text-amber-500/80 italic">
                                      Needs cost
                                    </span>
                                  )}
                                </td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  </div>

                  {/* Sticky Batch Save Bar */}
                  <div className="px-4 py-3 border-t border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/80 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-500 dark:text-slate-400">
                      {pendingDraftItems.length > 0
                        ? `${pendingDraftItems.length} product(s) edited — click Save to lock COGS & recalculate Net Profit.`
                        : "কস্টের ঘরে কেনা দাম লিখে Tab চেপে পরের প্রোডাক্টে যান, তারপর নিচের বাটনে সব একসাথে সেভ করুন।"}
                    </span>
                    <button
                      type="button"
                      onClick={handleSaveAllDraftCosts}
                      disabled={pendingDraftItems.length === 0 || savingDrafts}
                      className="shrink-0 inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-45 text-white text-xs font-bold shadow-xs transition-colors cursor-pointer"
                    >
                      <Save className="w-3.5 h-3.5" />
                      <span>
                        {savingDrafts
                          ? "Saving Costs..."
                          : `Save ${pendingDraftItems.length || ""} Cost${pendingDraftItems.length === 1 ? "" : "s"} & Recalculate`}
                      </span>
                    </button>
                  </div>
                </div>
              ) : (
                <div className="p-5 rounded-2xl border border-dashed border-slate-200 dark:border-slate-800 text-center text-xs text-slate-500 dark:text-slate-400">
                  এখনো কোনো প্রোডাক্ট সিঙ্ক হয়নি — উপরের <strong>Sync WooCommerce</strong> অথবা <strong>From Orders</strong> বাটনে ক্লিক করলেই আপনার সব প্রোডাক্ট এখানে চলে আসবে।
                </div>
              )}
            </div>
          )}

          {/* TAB 2: BULK DEFAULT COST % RULE */}
          {activeTab === "margin_rule" && (
            <form onSubmit={handleApplyMarginRule} className="space-y-4">
              <div className="p-3.5 rounded-xl bg-purple-50/60 dark:bg-purple-950/25 border border-purple-200/60 dark:border-purple-900/40 text-xs text-slate-700 dark:text-purple-100 flex items-start gap-2">
                <Sparkles className="w-4 h-4 text-purple-500 shrink-0 mt-0.5" />
                <span>
                  <strong>১০-সেকেন্ড বাল্ক সেটআপ:</strong> ১,০০০ প্রোডাক্টের আলাদা কেনা দাম না বসিয়ে এক ক্লিকে ডিফল্ট % রুল দিন — পরে শুধু টপ-সেলিং প্রোডাক্টগুলোর দাম টেবিলেই Inline এডিট করে নিবেন।
                </span>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700 dark:text-slate-300 block">
                  Default Wholesale Cost (% of Selling Price)
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  {["50", "55", "60", "65", "70"].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setCostPercent(preset)}
                      className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition-colors cursor-pointer ${
                        costPercent === preset
                          ? "bg-purple-600 text-white border-purple-600"
                          : "bg-slate-50 dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:border-purple-400"
                      }`}
                    >
                      {preset}%
                    </button>
                  ))}
                  <div className="relative flex-1 min-w-28">
                    <input
                      type="number"
                      min="1"
                      max="100"
                      step="0.5"
                      value={costPercent}
                      onChange={(e) => setCostPercent(e.target.value)}
                      className="w-full px-3 py-1.5 pr-8 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-white text-xs font-bold focus:outline-hidden focus:ring-2 focus:ring-purple-500/30"
                      placeholder="Custom %"
                    />
                    <span className="absolute right-3 top-1.5 text-xs text-slate-400 font-bold">%</span>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="text-xs font-semibold text-slate-600 dark:text-slate-400 block mb-1">
                    Default Packaging (৳)
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={rulePackaging}
                    onChange={(e) => setRulePackaging(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
                <div>
                  <label className="text-xs font-semibold text-slate-600 dark:text-slate-400 block mb-1">
                    Default Handling (৳)
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={ruleHandling}
                    onChange={(e) => setRuleHandling(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
                <div>
                  <label className="text-xs font-semibold text-slate-600 dark:text-slate-400 block mb-1">
                    Category Scope
                  </label>
                  <select
                    value={ruleCategory}
                    onChange={(e) => setRuleCategory(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  >
                    <option value="">All Categories</option>
                    {allCategories.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={onlyMissingCost}
                  onChange={(e) => setOnlyMissingCost(e.target.checked)}
                  className="rounded text-purple-600 focus:ring-purple-500"
                />
                <span>
                  Only apply to products missing cost (safe — preserves exact costs you already entered)
                </span>
              </label>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700/70 text-xs flex flex-wrap items-center justify-between gap-2">
                <span className="text-slate-500 dark:text-slate-400">
                  Preview on ৳1,000 item: <strong className="text-slate-900 dark:text-white">৳{sampleCost} COGS</strong> + ৳{samplePkg + sampleHnd} pkg/hnd
                </span>
                <span
                  className={`font-bold ${
                    sampleProfit >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-500"
                  }`}
                >
                  Unit Profit: ৳{sampleProfit} ({sampleMargin}%)
                </span>
              </div>

              <button
                type="submit"
                disabled={applyingRule}
                className="w-full py-2.5 px-4 rounded-xl bg-purple-600 hover:bg-purple-700 disabled:opacity-60 text-white text-xs font-bold flex items-center justify-center gap-2 shadow-xs transition-colors cursor-pointer"
              >
                <Percent className="w-4 h-4" />
                <span>
                  {applyingRule
                    ? "Applying Rule & Recalculating Orders..."
                    : `Apply ${costPercent || 0}% Cost Rule & Recalculate Profit`}
                </span>
              </button>

              {ruleResult && (
                <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 text-xs flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>{ruleResult.message}</span>
                </div>
              )}
            </form>
          )}

          {/* TAB 3: CSV / EXCEL BULK WORKFLOW */}
          {activeTab === "csv" && (
            <div className="space-y-4">
              <div className="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/30 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-900 dark:text-white">
                    Step 1: Export Your Real Catalog to Excel / CSV
                  </span>
                </div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  ডাউনলোড করা ফাইলে আপনার আসল প্রোডাক্টের নাম, SKU ও Selling Price দেওয়া থাকবে — শুধু <code className="px-1 py-0.5 rounded bg-slate-200 dark:bg-slate-700">cost_price</code> কলাম বসিয়ে সেভ করুন।
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => handleExportCsv(true)}
                    disabled={exportingCsv}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold transition-colors cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Download Missing-Cost CSV</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleExportCsv(false)}
                    disabled={exportingCsv}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 text-xs font-semibold hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Export Full Catalog CSV</span>
                  </button>
                </div>
              </div>

              {csvResult ? (
                <div className="p-4 rounded-2xl bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800 space-y-2">
                  <div className="flex items-center gap-2 text-emerald-700 dark:text-emerald-300 text-xs font-bold">
                    <CheckCircle2 className="w-4 h-4" />
                    <span>
                      Updated {csvResult.updated_count} product(s)
                      {csvResult.orders_recalculated
                        ? ` & recalculated ${csvResult.orders_recalculated} historical order(s)!`
                        : "!"}
                    </span>
                  </div>
                  {csvResult.failed_count > 0 && (
                    <p className="text-[11px] text-amber-600 dark:text-amber-400">
                      {csvResult.failed_count} row(s) did not match existing catalog SKUs/names.
                    </p>
                  )}
                </div>
              ) : parsedItems.length === 0 ? (
                <div
                  onClick={() => fileInputRef.current?.click()}
                  className="border-2 border-dashed border-slate-200 dark:border-slate-700 hover:border-blue-500 rounded-2xl p-6 text-center cursor-pointer transition-colors bg-slate-50/40 dark:bg-slate-800/20"
                >
                  <UploadCloud className="w-7 h-7 text-blue-500 mx-auto mb-2" />
                  <p className="text-xs font-bold text-slate-800 dark:text-white">
                    Step 2: Click to Upload Filled CSV File
                  </p>
                  <p className="text-[11px] text-slate-400 mt-1">
                    Matches by SKU or product_name and automatically recalculates order profits
                  </p>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".csv,text/csv"
                    className="hidden"
                    onChange={handleCsvFileChange}
                  />
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-700 dark:text-slate-200">
                      {csvFileName} — {parsedItems.length} valid row(s) ready
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setParsedItems([]);
                        setCsvFileName(null);
                      }}
                      className="text-rose-500 hover:underline cursor-pointer"
                    >
                      Clear
                    </button>
                  </div>
                  <div className="max-h-40 overflow-y-auto border border-slate-200 dark:border-slate-800 rounded-xl">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-100 dark:bg-slate-800 text-slate-500 font-semibold">
                        <tr>
                          <th className="px-3 py-1.5">SKU / Name</th>
                          <th className="px-3 py-1.5">Cost (৳)</th>
                          <th className="px-3 py-1.5">Pkg (৳)</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {parsedItems.slice(0, 8).map((item, idx) => (
                          <tr key={idx}>
                            <td className="px-3 py-1.5 font-mono text-slate-900 dark:text-white">
                              {item.sku || item.product_name}
                            </td>
                            <td className="px-3 py-1.5 font-semibold text-emerald-600 dark:text-emerald-400">
                              ৳{item.cost_price.toFixed(2)}
                            </td>
                            <td className="px-3 py-1.5 text-slate-400">
                              {item.packaging_cost !== undefined ? `৳${item.packaging_cost.toFixed(2)}` : "-"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <button
                    type="button"
                    onClick={handleUploadCsv}
                    disabled={uploadingCsv}
                    className="w-full py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
                  >
                    {uploadingCsv
                      ? "Importing Costs & Backfilling Orders..."
                      : `Apply ${parsedItems.length} Product Cost(s) Now`}
                  </button>
                </div>
              )}
            </div>
          )}

          {/* TAB 4: SINGLE PRODUCT QUICK ADD */}
          {activeTab === "single" && (
            <form onSubmit={handleSaveSingleProduct} className="space-y-3.5">
              {singleSavedMsg && (
                <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 text-xs flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>{singleSavedMsg}</span>
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Product Name *
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Premium Cotton Bedsheet"
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                    SKU
                  </label>
                  <input
                    type="text"
                    value={sku}
                    onChange={(e) => setSku(e.target.value)}
                    placeholder="e.g. BED-001"
                    className="w-full px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                    Category
                  </label>
                  <input
                    type="text"
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    placeholder="e.g. Bedsheets"
                    className="w-full px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Selling Price (৳) *
                  </label>
                  <input
                    type="number"
                    required
                    min="0"
                    step="0.01"
                    value={regularPrice}
                    onChange={(e) => setRegularPrice(e.target.value)}
                    placeholder="1200"
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Cost / COGS (৳)
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={costPrice}
                    onChange={(e) => setCostPrice(e.target.value)}
                    placeholder="650"
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Packaging (৳)
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={packagingCost}
                    onChange={(e) => setPackagingCost(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Handling (৳)
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={handlingCost}
                    onChange={(e) => setHandlingCost(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white text-xs"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={savingSingle}
                className="w-full py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
              >
                {savingSingle ? "Saving Product..." : "Save Product & Update Profit"}
              </button>
            </form>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3.5 border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 flex items-center justify-between text-xs">
          <Link
            href="/products"
            onClick={onClose}
            className="inline-flex items-center gap-1.5 text-blue-600 dark:text-blue-400 font-semibold hover:underline"
          >
            <span>Open Full Products &amp; COGS Catalog</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </Link>
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-1.5 rounded-xl text-slate-600 dark:text-slate-300 font-semibold hover:bg-slate-200/70 dark:hover:bg-slate-800 cursor-pointer"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
