"use client";

import { ExecutiveKPIs } from "@/types";
import { DonutChart, DonutSlice } from "@/components/charts/DonutChart";
import { ChartCard, ChartSkeleton } from "@/components/charts/ChartCard";

interface Props {
  kpis?: ExecutiveKPIs | null;
  loading?: boolean;
}

/** How many orders were delivered, are still on the way, came back or were cancelled. */
export function OrderStatusDonut({ kpis, loading = false }: Props) {
  const title = "অর্ডারগুলোর অবস্থা";
  const help = "এই সময়ের সব অর্ডার কোন অবস্থায় আছে।";

  if (loading || !kpis) {
    return (
      <ChartCard title={title} help={help}>
        <ChartSkeleton />
      </ChartCard>
    );
  }

  const total = Number(kpis.total_orders) || 0;
  const delivered = Number(kpis.delivered_orders) || 0;
  const returned = Number(kpis.returned_orders) || 0;
  const cancelled = Number(kpis.cancelled_orders) || 0;
  const inProgress = Math.max(total - delivered - returned - cancelled, 0);

  const slices: DonutSlice[] = [
    { key: "delivered", label: "ডেলিভারি হয়েছে", value: delivered, color: "var(--viz-good)" },
    { key: "progress", label: "পথে বা প্রক্রিয়াধীন", value: inProgress, color: "var(--viz-1)" },
    { key: "returned", label: "ফেরত এসেছে", value: returned, color: "var(--viz-critical)" },
    { key: "cancelled", label: "বাতিল", value: cancelled, color: "var(--viz-neutral)" },
  ];

  const returnRate = Math.round(Number(kpis.return_rate) || 0);
  const insight =
    total <= 0
      ? "এই সময়ে এখনো কোনো অর্ডার আসেনি (মোট 0টি)।"
      : delivered + returned > 0
        ? `${delivered}টি ডেলিভারি আর ${returned}টি ফেরত। ফেরতের হার ${returnRate}%${returnRate >= 20 ? " — একটু বেশি, কারণ খুঁজে দেখুন।" : "।"}`
        : `মোট ${total}টি অর্ডার, এখনো ডেলিভারি বা ফেরতের হিসাব আসেনি।`;

  return (
    <ChartCard title={title} help={help} insight={insight}>
      <DonutChart
        slices={slices}
        ariaLabel="অর্ডারগুলোর অবস্থা"
        centerValue={`${total}টি`}
        centerCaption="মোট অর্ডার"
        formatValue={(v) => `${v}টি`}
      />
    </ChartCard>
  );
}
