"use client";

import { useState } from "react";
import { Tag } from "lucide-react";
import { ordersApi } from "@/lib/orders";
import { OrderDetail } from "@/types";
import { CampaignSelect, useCampaigns } from "./CampaignSelect";

/** Shows which campaign gets the credit for an order, and lets staff correct it. */
export function OrderCampaignCard({ order }: { order: OrderDetail }) {
  const { campaigns, failed } = useCampaigns(true);
  const [attribution, setAttribution] = useState(order.attribution);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  // Website orders may carry only a UTM tag (a campaign id or name); match it like the server does
  const tag = attribution?.utm_campaign?.trim().toLowerCase();
  const selected =
    attribution?.campaign_id ||
    (tag
      ? campaigns.find((c) => c.campaign_id === tag || c.name.trim().toLowerCase() === tag)?.campaign_id
      : "") ||
    "";

  const save = async (campaignId: string) => {
    setSaving(true);
    setMessage(null);
    try {
      const updated = await ordersApi.setOrderCampaign(order.id, campaignId || null);
      setAttribution(updated.attribution);
      setMessage({ ok: true, text: "ক্যাম্পেইন সেভ হয়েছে।" });
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : "ক্যাম্পেইন সেভ করা যায়নি।" });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200/80 dark:border-slate-800 space-y-2 text-xs">
      <label
        htmlFor="order-campaign"
        className="font-bold text-slate-600 dark:text-slate-300 flex items-center gap-1.5"
      >
        <Tag className="w-3.5 h-3.5 text-blue-500" />
        অর্ডারটি কোন ক্যাম্পেইন থেকে এসেছে
      </label>
      <CampaignSelect
        id="order-campaign"
        campaigns={campaigns}
        value={selected}
        onChange={save}
        disabled={saving}
        label="অর্ডারটি কোন ক্যাম্পেইন থেকে এসেছে"
      />
      {failed && <p className="text-rose-600 dark:text-rose-400">ক্যাম্পেইনের তালিকা আনা যায়নি।</p>}
      {message && (
        <p role="status" className={message.ok ? "text-emerald-700 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}>
          {message.text}
        </p>
      )}
      {(attribution?.utm_source || attribution?.utm_campaign || attribution?.fbclid) && (
        <dl className="pt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400">
          {attribution.utm_source && (
            <>
              <dt>UTM Source</dt>
              <dd className="truncate text-slate-700 dark:text-slate-300">{attribution.utm_source}</dd>
            </>
          )}
          {attribution.utm_campaign && (
            <>
              <dt>UTM Campaign</dt>
              <dd className="truncate text-slate-700 dark:text-slate-300">{attribution.utm_campaign}</dd>
            </>
          )}
          {attribution.fbclid && (
            <>
              <dt>fbclid</dt>
              <dd className="truncate font-mono text-slate-700 dark:text-slate-300">{attribution.fbclid}</dd>
            </>
          )}
        </dl>
      )}
    </div>
  );
}
