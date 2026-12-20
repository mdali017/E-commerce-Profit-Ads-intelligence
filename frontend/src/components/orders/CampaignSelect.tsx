"use client";

import { useEffect, useState } from "react";
import { adsApi } from "@/lib/ads";
import { MetaCampaign } from "@/types";

export const UNKNOWN_CAMPAIGN_LABEL = "কোন ক্যাম্পেইনের জানা নেই";

/** Campaigns of the active workspace, loaded while `enabled`. */
export function useCampaigns(enabled: boolean): { campaigns: MetaCampaign[]; failed: boolean } {
  const [campaigns, setCampaigns] = useState<MetaCampaign[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!enabled) return;
    let stale = false;
    adsApi
      .getCampaigns()
      .then((list) => {
        if (stale) return;
        setCampaigns(list);
        setFailed(false);
      })
      .catch(() => {
        if (!stale) setFailed(true);
      });
    return () => {
      stale = true;
    };
  }, [enabled]);

  return { campaigns, failed };
}

interface CampaignSelectProps {
  campaigns: MetaCampaign[];
  value: string; // "" = unknown
  onChange: (campaignId: string) => void;
  disabled?: boolean;
  id?: string;
  label?: string;
  className?: string;
}

export function CampaignSelect({
  campaigns,
  value,
  onChange,
  disabled,
  id,
  label = "ক্যাম্পেইন",
  className = "",
}: CampaignSelectProps) {
  const isListed = !value || campaigns.some((c) => c.campaign_id === value);
  return (
    <select
      id={id}
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
      className={`w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500 disabled:opacity-60 ${className}`}
    >
      <option value="">{UNKNOWN_CAMPAIGN_LABEL}</option>
      {!isListed && <option value={value}>{value}</option>}
      {campaigns.map((c) => (
        <option key={c.id} value={c.campaign_id}>
          {c.name}
          {c.status === "ACTIVE" ? "" : " (বন্ধ)"}
        </option>
      ))}
    </select>
  );
}
