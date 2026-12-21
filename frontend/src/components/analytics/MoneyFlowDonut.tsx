"use client";

import { ExecutiveKPIs } from "@/types";
import { DonutChart, DonutSlice } from "@/components/charts/DonutChart";
import { ChartCard, ChartSkeleton } from "@/components/charts/ChartCard";
import { taka } from "@/components/charts/format";

interface Props {
  kpis?: ExecutiveKPIs | null;
  loading?: boolean;
}

/** "Where did my sales money go?" One ring: every cost plus what is left as profit. */
export function MoneyFlowDonut({ kpis, loading = false }: Props) {
  const title = "বিক্রির টাকা কোথায় গেল?";
  const help = "পুরো বৃত্তটা আপনার ডেলিভারি হওয়া বিক্রি। প্রতিটা রঙ একেকটা খরচ, সবুজ অংশটা আপনার লাভ।";

  if (loading || !kpis) {
    return (
      <ChartCard title={title} help={help}>
        <ChartSkeleton />
      </ChartCard>
    );
  }

  const revenue = Number(kpis.delivered_revenue) || 0;
  const net = Number(kpis.net_profit) || 0;
  const costs: DonutSlice[] = [
    { key: "product", label: "পণ্যের কেনা দাম", value: Number(kpis.product_cost) || 0, color: "var(--viz-1)" },
    { key: "ads", label: "বিজ্ঞাপন", value: Number(kpis.total_ad_spend) || 0, color: "var(--viz-2)" },
    { key: "courier", label: "কুরিয়ার ও ফেরত", value: Number(kpis.courier_cost) || 0, color: "var(--viz-3)" },
    {
      key: "charges",
      label: "প্যাকেজিং ও পেমেন্ট চার্জ",
      value: (Number(kpis.packaging_cost) || 0) + (Number(kpis.gateway_fees) || 0),
      color: "var(--viz-4)",
    },
    { key: "opex", label: "ভাড়া, বেতন ও অন্যান্য", value: Number(kpis.total_opex) || 0, color: "var(--viz-5)" },
  ];
  const costTotal = costs.reduce((s, c) => s + c.value, 0);
  const slices: DonutSlice[] =
    net > 0 || (revenue <= 0 && costTotal <= 0)
      ? [...costs, { key: "profit", label: "নিট লাভ", value: Math.max(net, 0), color: "var(--viz-6)" }]
      : costs;

  const biggest = [...costs].sort((a, b) => b.value - a.value)[0];
  const biggestPct = costTotal > 0 ? Math.round((biggest.value / costTotal) * 100) : 0;
  const margin = Math.round(Number(kpis.net_margin_percent) || 0);

  let insight: string;
  if (revenue <= 0 && costTotal <= 0) {
    insight = "এই সময়ে বিক্রি ৳0 ও খরচ ৳0। অর্ডার ও খরচ এলে এখানে হিসাব আপডেট হবে।";
  } else if (revenue <= 0) {
    insight = `এই সময়ে ডেলিভারি হওয়া কোনো বিক্রি নেই, অথচ ${taka(costTotal)} খরচ হয়েছে।`;
  } else if (net >= 0) {
    insight = `প্রতি 100 টাকা বিক্রিতে প্রায় ${margin} টাকা লাভ থাকছে। সবচেয়ে বড় খরচ: ${biggest.label} (খরচের ${biggestPct}%)।`;
  } else {
    insight = `প্রতি 100 টাকা বিক্রিতে প্রায় ${Math.abs(margin)} টাকা ক্ষতি হচ্ছে। সবচেয়ে বড় খরচ: ${biggest.label} (খরচের ${biggestPct}%)।`;
  }

  return (
    <ChartCard title={title} help={help} insight={insight}>
      <DonutChart
        slices={slices}
        ariaLabel="বিক্রির টাকা কোথায় গেল"
        centerValue={revenue <= 0 && costTotal <= 0 ? taka(0) : revenue <= 0 ? taka(costTotal) : net >= 0 ? `${margin}%` : taka(net)}
        centerCaption={revenue <= 0 && costTotal <= 0 ? "মোট বিক্রি" : revenue <= 0 ? "মোট খরচ" : net >= 0 ? "লাভের হার" : "নিট ক্ষতি"}
        formatValue={(v) => taka(v)}
      />
    </ChartCard>
  );
}
