"use client";

import { backdropClose } from "@/lib/modal";
import { useState, useEffect } from "react";
import {
  CourierCredential,
  CourierProvider,
  CourierImportResponse,
} from "@/types";
import { couriersApi } from "@/lib/couriers";
import {
  X,
  Upload,
  FileSpreadsheet,
  ListChecks,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Loader2,
} from "lucide-react";

interface ImportCourierParcelsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onImported: () => void;
  credentials: CourierCredential[];
}

export function ImportCourierParcelsModal({
  isOpen,
  onClose,
  onImported,
  credentials,
}: ImportCourierParcelsModalProps) {
  const activeCreds = credentials.filter((c) => c.is_active);
  const defaultProvider =
    activeCreds.find((c) => c.is_default)?.provider || activeCreds[0]?.provider || "steadfast";

  const [provider, setProvider] = useState<CourierProvider>(defaultProvider);
  const [mode, setMode] = useState<"file" | "ids">("file");
  const [idsText, setIdsText] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CourierImportResponse | null>(null);

  useEffect(() => {
    if (isOpen) {
      const nextDefault =
        activeCreds.find((c) => c.is_default)?.provider || activeCreds[0]?.provider || "steadfast";
      setProvider(nextDefault);
      setError(null);
      setResult(null);
      setSelectedFile(null);
    }
  }, [isOpen]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!isOpen) return null;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    setError(null);
    setResult(null);
    setSelectedFile(file);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setResult(null);

    if (activeCreds.length === 0) {
      setError("Connect at least one courier API first before importing parcels.");
      return;
    }

    if (mode === "file") {
      if (!selectedFile) {
        setError("Please select an Excel (.xlsx) or CSV (.csv) export file first.");
        return;
      }
      setSubmitting(true);
      try {
        const res = await couriersApi.importExistingParcelsFile(selectedFile, provider);
        setResult(res);
        if (res.imported_count > 0 || res.updated_count > 0) {
          onImported();
        }
      } catch (err: any) {
        setError(err?.message || "Failed to import file.");
      } finally {
        setSubmitting(false);
      }
      return;
    }

    const consignmentIds = idsText
      .split(/[\n,;]+/)
      .map((s) => s.trim())
      .filter(Boolean);

    if (consignmentIds.length === 0) {
      setError("Enter at least one Consignment ID or Tracking Code.");
      return;
    }

    setSubmitting(true);
    try {
      const res = await couriersApi.importExistingParcels({
        provider,
        consignment_ids: consignmentIds,
        rows: [],
      });
      setResult(res);
      if (res.imported_count > 0 || res.updated_count > 0) {
        onImported();
      }
    } catch (err: any) {
      setError(err?.message || "Failed to import courier parcels.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div {...backdropClose(onClose)} className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="relative w-full max-w-xl bg-white dark:bg-slate-900 rounded-3xl shadow-2xl border border-slate-200 dark:border-slate-800 overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/80">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-indigo-600/10 text-indigo-600 dark:text-indigo-400 flex items-center justify-center">
              <Upload className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Import Existing Courier Parcels
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Upload Steadfast/Pathao/eCourier Excel (.xlsx) or CSV exports, or paste Consignment IDs
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-xl text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4 max-h-[75vh] overflow-y-auto">
          {activeCreds.length === 0 ? (
            <div className="p-4 rounded-2xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900/50 text-xs text-amber-800 dark:text-amber-200">
              No active courier connector found. Connect Steadfast, Pathao, or eCourier first.
            </div>
          ) : (
            <>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                  Connected Courier Provider
                </label>
                <div className="flex flex-wrap gap-2">
                  {activeCreds.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setProvider(c.provider)}
                      className={`px-3.5 py-2 rounded-xl text-xs font-bold capitalize border transition-all ${
                        provider === c.provider
                          ? "bg-indigo-600 text-white border-indigo-600"
                          : "bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700"
                      }`}
                    >
                      {c.provider}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800 pb-2">
                <button
                  type="button"
                  onClick={() => setMode("file")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold flex items-center gap-1.5 ${
                    mode === "file"
                      ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300"
                      : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  <FileSpreadsheet className="w-3.5 h-3.5" />
                  Upload Excel / CSV (.xlsx, .csv)
                </button>
                <button
                  type="button"
                  onClick={() => setMode("ids")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold flex items-center gap-1.5 ${
                    mode === "ids"
                      ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300"
                      : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  <ListChecks className="w-3.5 h-3.5" />
                  Paste Consignment IDs
                </button>
              </div>

              {mode === "file" ? (
                <div className="space-y-2">
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Upload Excel (.xlsx) or CSV exported from {provider.toUpperCase()} Portal
                  </label>
                  <input
                    type="file"
                    accept=".xlsx,.xlsm,.csv,.tsv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    onChange={handleFileChange}
                    className="block w-full text-xs text-slate-600 dark:text-slate-300 file:mr-3 file:py-2 file:px-3.5 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100"
                  />
                  {selectedFile && (
                    <p className="text-xs text-slate-600 dark:text-slate-300">
                      Ready to import <span className="font-mono font-semibold">{selectedFile.name}</span> (
                      {(selectedFile.size / 1024).toFixed(1)} KB)
                    </p>
                  )}
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Supports Steadfast (.xlsx) and CSV exports directly—preserves historical dates, customer
                    details, COD amounts, shipping charges, and automatically syncs active parcels.
                  </p>
                </div>
              ) : (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                    Consignment IDs (one per line or comma-separated)
                  </label>
                  <textarea
                    rows={5}
                    placeholder={"e.g.\n120444412\n120444413\n120444414"}
                    value={idsText}
                    onChange={(e) => setIdsText(e.target.value)}
                    className="w-full text-xs font-mono px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                  />
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                    We will fetch live status from your connected {provider} API and auto-create or match Orders.
                  </p>
                </div>
              )}
            </>
          )}

          {submitting && (
            <div className="p-4 rounded-2xl bg-indigo-50/90 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800/60 space-y-2.5">
              <div className="flex items-center gap-2.5 text-xs font-bold text-indigo-800 dark:text-indigo-200">
                <Loader2 className="w-4 h-4 animate-spin text-indigo-600 dark:text-indigo-400 shrink-0" />
                <span>
                  {mode === "file"
                    ? "Uploading & importing parcels into ProfitPulse..."
                    : "Fetching live tracking & importing parcels..."}
                </span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-indigo-200/70 dark:bg-indigo-900/60 overflow-hidden">
                <div className="h-full w-2/3 rounded-full bg-gradient-to-r from-indigo-500 via-violet-500 to-emerald-500 animate-pulse" />
              </div>
              <p className="text-[11px] text-indigo-700/80 dark:text-indigo-300/80">
                Matching existing orders, saving parcel history & syncing KPIs. Large exports (1,000+ rows) typically take 10–20 seconds—please keep this window open.
              </p>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/50 text-xs text-rose-800 dark:text-rose-300 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {result && (
            <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/50 text-xs text-emerald-900 dark:text-emerald-200 space-y-1.5">
              <div className="flex items-center gap-2 font-bold">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <span>
                  Processed {result.total_submitted} parcel(s): Imported {result.imported_count}, Updated{" "}
                  {result.updated_count}, Failed {result.failed_count}
                </span>
              </div>
              {result.failed_count > 0 && (
                <ul className="text-[11px] text-rose-700 dark:text-rose-300 list-disc pl-5 space-y-0.5 max-h-24 overflow-y-auto">
                  {result.results
                    .filter((r) => r.action === "failed")
                    .slice(0, 5)
                    .map((r) => (
                      <li key={r.identifier}>
                        {r.identifier}: {r.error}
                      </li>
                    ))}
                </ul>
              )}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-200 dark:border-slate-800">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={submitting || activeCreds.length === 0}
              className="px-4 py-2 rounded-xl text-xs font-bold text-white bg-indigo-600 hover:bg-indigo-700 flex items-center gap-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${submitting ? "animate-spin" : ""}`} />
              {submitting ? "Importing & Syncing..." : "Import & Sync Now"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
