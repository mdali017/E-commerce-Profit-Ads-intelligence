"use client";

import { useState } from "react";
import { PackageMinus } from "lucide-react";
import { OrderDetail, OrderUpdateInput } from "@/types";

interface PartialDeliveryCardProps {
  order: OrderDetail;
  onSave: (orderId: string, input: OrderUpdateInput) => Promise<OrderDetail>;
}

/** For delivered orders: what the customer really paid for and kept, when it was not the whole parcel. */
export function PartialDeliveryCard({ order, onSave }: PartialDeliveryCardProps) {
  const asText = (value?: number | null) => (value === null || value === undefined ? "" : String(Number(value)));
  const [isPartial, setIsPartial] = useState(Boolean(order.is_partial_delivery));
  const [collected, setCollected] = useState(asText(order.realized_amount));
  const [keptCost, setKeptCost] = useState(asText(order.realized_cogs));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const save = async () => {
    if (isPartial && collected.trim() === "") {
      setMessage({ ok: false, text: "কত টাকা আদায় হয়েছে লিখুন।" });
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      await onSave(order.id, {
        is_partial_delivery: isPartial,
        realized_amount: isPartial ? Number(collected) : null,
        realized_cogs: isPartial && keptCost.trim() !== "" ? Number(keptCost) : null,
        sync_to_store: false,
      });
      setMessage({ ok: true, text: "সেভ হয়েছে। লাভের হিসাবে এই অঙ্কই ধরা হবে।" });
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : "সেভ করা যায়নি।" });
    } finally {
      setSaving(false);
    }
  };

  const inputClass =
    "w-full mt-1 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500";

  return (
    <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200/80 dark:border-slate-800 space-y-3 text-xs">
      <label className="flex items-center gap-2 font-bold text-slate-600 dark:text-slate-300 cursor-pointer">
        <input
          type="checkbox"
          checked={isPartial}
          onChange={(e) => setIsPartial(e.target.checked)}
          className="w-4 h-4 rounded border-slate-300"
        />
        <PackageMinus className="w-3.5 h-3.5 text-amber-500" />
        আংশিক ডেলিভারি (গ্রাহক সব পণ্য রাখেননি)
      </label>

      {isPartial && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-slate-600 dark:text-slate-400">
          <label>
            আদায় হওয়া টাকা
            <input
              type="number"
              min="0"
              step="any"
              value={collected}
              onChange={(e) => setCollected(e.target.value)}
              className={inputClass}
            />
          </label>
          <label>
            গ্রাহক যা রেখেছেন তার কেনা দাম
            <input
              type="number"
              min="0"
              step="any"
              placeholder="না জানলে খালি রাখুন"
              value={keptCost}
              onChange={(e) => setKeptCost(e.target.value)}
              className={inputClass}
            />
          </label>
        </div>
      )}

      {(isPartial || order.is_partial_delivery) && (
        <button
          type="button"
          onClick={save}
          disabled={saving}
          className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold disabled:opacity-50 cursor-pointer"
        >
          {saving ? "সেভ হচ্ছে..." : "সেভ করুন"}
        </button>
      )}
      {message && (
        <p role="status" className={message.ok ? "text-emerald-700 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}>
          {message.text}
        </p>
      )}
    </div>
  );
}
