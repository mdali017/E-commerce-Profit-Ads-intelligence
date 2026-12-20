"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { HelpCircle } from "lucide-react";
import { adsApi, AdsDateRange } from "@/lib/ads";
import { ordersApi } from "@/lib/orders";
import { MetaCampaign, UnattributedOrders } from "@/types";
import { CampaignSelect, UNKNOWN_CAMPAIGN_LABEL, useCampaigns } from "@/components/orders/CampaignSelect";

const SOURCE_LABELS: Record<string, string> = {
  phone_call: "ফোন",
  manual: "হাতে লেখা",
  facebook: "Facebook",
  messenger: "Messenger",
  whatsapp: "WhatsApp",
  woocommerce: "ওয়েবসাইট",
  shopify: "Shopify",
  api: "কুরিয়ার থেকে",
};

const STATUS_LABELS: Record<string, string> = {
  pending: "অপেক্ষায়",
  confirmed: "নিশ্চিত",
  processing: "প্যাকিং",
  on_hold: "স্থগিত",
  in_courier: "কুরিয়ারে",
  delivered: "ডেলিভারি হয়েছে",
  returned: "ফেরত",
};

interface UnattributedOrdersCardProps {
  dateRange: AdsDateRange;
  refreshKey?: unknown; // Reloads the list when it changes
  onAssigned: () => void;
}

/** Orders no campaign is credited for (phone, inbox, walk-in), with a quick way to pick the campaign. */
export function UnattributedOrdersCard({ dateRange, refreshKey, onAssigned }: UnattributedOrdersCardProps) {
  const { campaigns } = useCampaigns(true);
  const [data, setData] = useState<UnattributedOrders | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const latestRequest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latestRequest.current;
    try {
      const result = await adsApi.getUnattributedOrders(dateRange);
      if (request === latestRequest.current) {
        setData(result);
        setError(null);
      }
    } catch (err) {
      if (request === latestRequest.current) {
        setError(err instanceof Error ? err.message : "অর্ডারের তালিকা আনা যায়নি।");
      }
    }
  }, [dateRange]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- state is set after the request returns
    load();
  }, [load, refreshKey]);

  const assign = async (orderId: string, campaign: MetaCampaign["campaign_id"]) => {
    if (!campaign) return;
    setSavingId(orderId);
    setError(null);
    try {
      await ordersApi.setOrderCampaign(orderId, campaign);
      await load();
      onAssigned();
    } catch (err) {
      setError(err instanceof Error ? err.message : "ক্যাম্পেইন সেভ করা যায়নি।");
    } finally {
      setSavingId(null);
    }
  };

  if (!error && (!data || data.total_orders === 0)) return null;

  return (
    <section
      aria-label={UNKNOWN_CAMPAIGN_LABEL}
      className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs overflow-hidden"
    >
      <div className="p-5 flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <HelpCircle className="w-4 h-4 text-amber-500" />
            {UNKNOWN_CAMPAIGN_LABEL}
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            ফোন বা ইনবক্সের অর্ডার Meta নিজে চিনতে পারে না। এদের লাভ মোট হিসাবে আছে, তবে ক্যাম্পেইন বাছাই না করা পর্যন্ত
            কোনো ক্যাম্পেইনের নামে যোগ হয় না।
          </p>
        </div>
        {data && (
          <div className="shrink-0 md:text-right">
            <div className="text-xl font-bold text-slate-900 dark:text-white">
              {data.count} <span className="text-sm font-medium text-slate-500">/ {data.total_orders} অর্ডার</span>
            </div>
            <div className="text-xs text-slate-500 dark:text-slate-400">
              ডেলিভারি হয়েছে {data.delivered_count}টি, ৳{Number(data.delivered_revenue).toLocaleString("en-IN")}
            </div>
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="px-5 pb-4 text-xs text-rose-600 dark:text-rose-400">
          {error}
        </p>
      )}

      {data && data.orders.length > 0 && (
        <div className="max-h-96 overflow-auto border-t border-slate-100 dark:border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 text-slate-500 dark:text-slate-400">
              <tr>
                <th className="px-5 py-2.5 font-semibold">অর্ডার</th>
                <th className="px-4 py-2.5 font-semibold">গ্রাহক</th>
                <th className="px-4 py-2.5 font-semibold">উৎস</th>
                <th className="px-4 py-2.5 font-semibold">অবস্থা</th>
                <th className="px-4 py-2.5 font-semibold text-right">টাকা</th>
                <th className="px-5 py-2.5 font-semibold min-w-56">ক্যাম্পেইন বাছাই করুন</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 text-slate-700 dark:text-slate-300">
              {data.orders.map((order) => (
                <tr key={order.id}>
                  <td className="px-5 py-2.5 font-semibold text-slate-900 dark:text-white">{order.order_number}</td>
                  <td className="px-4 py-2.5">
                    {order.customer_name}
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">{order.customer_phone}</div>
                  </td>
                  <td className="px-4 py-2.5">{SOURCE_LABELS[order.source] ?? order.source}</td>
                  <td className="px-4 py-2.5">{STATUS_LABELS[order.status] ?? order.status}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">৳{Number(order.amount).toLocaleString("en-IN")}</td>
                  <td className="px-5 py-2.5">
                    <CampaignSelect
                      campaigns={campaigns}
                      value=""
                      disabled={savingId !== null}
                      onChange={(id) => assign(order.id, id)}
                      label={`${order.order_number} কোন ক্যাম্পেইনের`}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.count > data.orders.length && (
            <p className="px-5 py-3 text-xs text-slate-500 dark:text-slate-400">
              নতুন {data.orders.length}টি দেখানো হচ্ছে। এগুলো বাছাই করলে পরেরগুলো আসবে।
            </p>
          )}
        </div>
      )}
    </section>
  );
}
