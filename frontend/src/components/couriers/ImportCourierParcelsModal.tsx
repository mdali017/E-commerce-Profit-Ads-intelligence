"use client";

import { useState, useEffect } from "react";
import {
  CourierCredential,
  CourierProvider,
  CourierImportRowInput,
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
} from "lucide-react";

interface ImportCourierParcelsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onImported: () => void;
  credentials: CourierCredential[];
}

function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      out.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

function parseCourierCsv(csvText: string): CourierImportRowInput[] {
  const lines = csvText
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length < 2) return [];

  const headers = parseCsvLine(lines[0]).map((h) =>
    h.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "")
  );

  const pick = (row: Record<string, string>, keys: string[]): string | undefined => {
    for (const k of keys) {
      if (row[k] !== undefined && row[k] !== "") return row[k];
    }
    return undefined;
  };

  const toNum = (val?: string): number | undefined => {
    if (!val) return undefined;
    const cleaned = val.replace(/[^0-9.-]/g, "");
    if (!cleaned) return undefined;
    const n = Number(cleaned);
    return Number.isFinite(n) ? n : undefined;
  };

  const parsed: CourierImportRowInput[] = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = parseCsvLine(lines[i]);
    const rowObj: Record<string, string> = {};
    headers.forEach((h, idx) => {
      rowObj[h] = (cols[idx] || "").trim();
    });

    const consignment_id = pick(rowObj, ["consignment_id", "cid", "consignment", "id"]);
    const tracking_code = pick(rowObj, ["tracking_code", "tracking_no", "tracking_id", "tracking"]);
    const invoice_number = pick(rowObj, [
      "invoice",
      "invoice_number",
      "merchant_order_id",
      "order_id",
      "ep_id",
    ]);
    if (!consignment_id && !tracking_code && !invoice_number) continue;

    parsed.push({
      consignment_id,
      tracking_code,
      invoice_number,
      recipient_name: pick(rowObj, ["recipient_name", "customer_name", "name"]),
      recipient_phone: pick(rowObj, ["recipient_phone", "customer_phone", "phone", "mobile", "recipient_mobile"]),
      recipient_address: pick(rowObj, ["recipient_address", "customer_address", "address"]),
      recipient_city: pick(rowObj, ["recipient_city", "city"]),
      cod_amount: toNum(pick(rowObj, ["cod_amount", "cod", "amount", "amount_to_collect", "product_price"])),
      collected_amount: toNum(pick(rowObj, ["collected_amount", "cod_collected"])),
      delivery_fee: toNum(pick(rowObj, ["delivery_fee", "delivery_charge", "shipping_charge", "charge"])),
      raw_status: pick(rowObj, ["delivery_status", "order_status", "order_status_slug", "status"]),
    });
  }
  return parsed;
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
  const [mode, setMode] = useState<"ids" | "csv">("ids");
  const [idsText, setIdsText] = useState("");
  const [csvRows, setCsvRows] = useState<CourierImportRowInput[]>([]);
  const [csvFileName, setCsvFileName] = useState<string | null>(null);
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
    }
  }, [isOpen]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!isOpen) return null;

  const handleCsvUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setResult(null);
    setCsvFileName(file.name);
    try {
      const text = await file.text();
      const rows = parseCourierCsv(text);
      if (rows.length === 0) {
        setError(
          "No valid parcel rows found in CSV. Ensure headers include consignment_id, tracking_code, or invoice."
        );
      }
      setCsvRows(rows);
    } catch {
      setError("Could not read the selected CSV file.");
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setResult(null);

    if (activeCreds.length === 0) {
      setError("Connect at least one courier API first before importing parcels.");
      return;
    }

    const consignmentIds =
      mode === "ids"
        ? idsText
            .split(/[\n,;]+/)
            .map((s) => s.trim())
            .filter(Boolean)
        : [];

    if (mode === "ids" && consignmentIds.length === 0) {
      setError("Enter at least one Consignment ID or Tracking Code.");
      return;
    }
    if (mode === "csv" && csvRows.length === 0) {
      setError("Upload a valid CSV file with courier parcels first.");
      return;
    }

    setSubmitting(true);
    try {
      const res = await couriersApi.importExistingParcels({
        provider,
        consignment_ids: consignmentIds,
        rows: mode === "csv" ? csvRows : [],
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
    <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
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
                Pull prior parcels from Steadfast, Pathao, or eCourier into ProfitPulse for live auto-sync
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
                <button
                  type="button"
                  onClick={() => setMode("csv")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold flex items-center gap-1.5 ${
                    mode === "csv"
                      ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300"
                      : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  <FileSpreadsheet className="w-3.5 h-3.5" />
                  Upload Courier CSV Export
                </button>
              </div>

              {mode === "ids" ? (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                    Consignment IDs (one per line or comma-separated)
                  </label>
                  <textarea
                    rows={5}
                    placeholder={"e.g.\n10928374\n10928375\n10928376"}
                    value={idsText}
                    onChange={(e) => setIdsText(e.target.value)}
                    className="w-full text-xs font-mono px-3 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                  />
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                    We will fetch live status from your connected {provider} API and auto-create or match Orders.
                  </p>
                </div>
              ) : (
                <div className="space-y-2">
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Upload CSV exported from {provider.toUpperCase()} Merchant Portal
                  </label>
                  <input
                    type="file"
                    accept=".csv,text/csv"
                    onChange={handleCsvUpload}
                    className="block w-full text-xs text-slate-600 dark:text-slate-300 file:mr-3 file:py-2 file:px-3.5 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100"
                  />
                  {csvFileName && (
                    <p className="text-xs text-slate-600 dark:text-slate-300">
                      Parsed <span className="font-bold">{csvRows.length}</span> parcel row(s) from{" "}
                      <span className="font-mono">{csvFileName}</span>.
                    </p>
                  )}
                </div>
              )}
            </>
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
                  Imported {result.imported_count}, Updated {result.updated_count}, Failed {result.failed_count}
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
