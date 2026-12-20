"use client";

import React from "react";
import { SourceRevenueItem } from "@/types";
import { MetricValueLoader } from "@/components/shared/MetricValueLoader";
import { ShoppingBag, Globe, Share2, Smartphone } from "lucide-react";

interface ChannelRevenueCardProps {
  sources: SourceRevenueItem[];
  loading?: boolean;
  currency?: string;
}

export function ChannelRevenueCard({
  sources,
  loading = false,
  currency = "৳",
}: ChannelRevenueCardProps) {
  const getIcon = (source: string) => {
    switch (source.toLowerCase()) {
      case "facebook":
        return <Share2 className="w-3.5 h-3.5 text-blue-500" />;
      case "woocommerce":
        return <Globe className="w-3.5 h-3.5 text-purple-500" />;
      default:
        return <ShoppingBag className="w-3.5 h-3.5 text-emerald-500" />;
    }
  };

  return (
    <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xs space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center space-x-2">
          <ShoppingBag className="w-4 h-4 text-emerald-500" />
          <span>Sales Channels &amp; Source Revenue</span>
        </h3>
        <span className="text-xs text-slate-400 flex items-center gap-1">
          <span>Total Channels:</span>
          {loading ? <MetricValueLoader width="w-5" height="h-3.5" /> : <span>{sources.length}</span>}
        </span>
      </div>

      <div className="space-y-3">
        {loading ? (
          [1, 2].map((i) => (
            <div key={i} className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <MetricValueLoader width="w-24" height="h-3.5" />
                <MetricValueLoader width="w-20" height="h-3.5" />
              </div>
              <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div className={`h-full bg-emerald-500/35 animate-pulse rounded-full ${i === 1 ? "w-2/3" : "w-1/3"}`} />
              </div>
              <div className="flex justify-end">
                <MetricValueLoader width="w-12" height="h-2.5" />
              </div>
            </div>
          ))
        ) : sources.length > 0 ? (
          sources.map((item) => (
            <div key={item.source} className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="flex items-center space-x-1.5 font-medium text-slate-700 dark:text-slate-300 capitalize">
                  {getIcon(item.source)}
                  <span>{item.source.replace("_", " ")}</span>
                </span>
                <span className="font-semibold text-slate-900 dark:text-white">
                  {currency}{Number(item.total_revenue).toLocaleString()} ({item.percentage}%)
                </span>
              </div>
              <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div
                  className="h-full bg-emerald-500 rounded-full transition-all duration-300"
                  style={{ width: `${Math.min(100, Math.max(2, item.percentage))}%` }}
                />
              </div>
              <span className="text-[10px] text-slate-400 block text-right">
                {item.order_count} delivered
                {item.returned_count ? ` • ${item.returned_count} returned` : ""}
              </span>
            </div>
          ))
        ) : (
          <div className="text-center py-6 text-xs text-slate-400">
            No sales recorded in this period.
          </div>
        )}
      </div>
    </div>
  );
}

