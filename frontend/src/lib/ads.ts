import { apiClient } from "./api";
import {
  MetaAdAccount,
  ConnectAdAccountInput,
  MetaCampaign,
  CampaignPerformanceItem,
  AdsKPIStats,
  UpdateMetaEntityInput,
  MetaEntityUpdateResponse,
  MetaAdSetItem,
  MetaAdItem,
  UnattributedOrders,
} from "@/types";

export type AdsDateRange = "today" | "yesterday" | "last_7d" | "last_30d" | "all";

export const adsApi = {
  async getAdAccounts(): Promise<MetaAdAccount[]> {
    return apiClient<MetaAdAccount[]>("/ads/accounts", {
      requiresTenant: true,
    });
  },

  async connectAdAccount(input: ConnectAdAccountInput): Promise<MetaAdAccount> {
    return apiClient<MetaAdAccount>("/ads/accounts/connect", {
      method: "POST",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async syncDailyInsights(
    datePreset: string = "last_30d"
  ): Promise<{ status: string; synced_records: number; message: string }> {
    return apiClient<{ status: string; synced_records: number; message: string }>(
      `/ads/sync/daily-insights?date_preset=${encodeURIComponent(datePreset)}`,
      {
        method: "POST",
        requiresTenant: true,
      }
    );
  },

  async getCampaigns(): Promise<MetaCampaign[]> {
    return apiClient<MetaCampaign[]>("/ads/campaigns", {
      requiresTenant: true,
    });
  },

  async getUnattributedOrders(dateRange: AdsDateRange = "last_30d"): Promise<UnattributedOrders> {
    return apiClient<UnattributedOrders>(
      `/ads/unattributed-orders?date_range=${encodeURIComponent(dateRange)}`,
      { requiresTenant: true }
    );
  },

  async getCampaignPerformance(
    dateRange: AdsDateRange = "last_30d"
  ): Promise<CampaignPerformanceItem[]> {
    return apiClient<CampaignPerformanceItem[]>(
      `/ads/performance?date_range=${encodeURIComponent(dateRange)}`,
      { requiresTenant: true }
    );
  },

  async getAdsKPIs(dateRange: AdsDateRange = "last_30d"): Promise<AdsKPIStats> {
    return apiClient<AdsKPIStats>(
      `/ads/stats/kpis?date_range=${encodeURIComponent(dateRange)}`,
      { requiresTenant: true }
    );
  },

  async updateCampaign(
    campaignId: string,
    input: UpdateMetaEntityInput
  ): Promise<MetaEntityUpdateResponse> {
    return apiClient<MetaEntityUpdateResponse>(`/ads/campaigns/${campaignId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async getCampaignAdSets(
    campaignId: string,
    dateRange: AdsDateRange = "last_30d"
  ): Promise<MetaAdSetItem[]> {
    return apiClient<MetaAdSetItem[]>(
      `/ads/campaigns/${campaignId}/adsets?date_range=${encodeURIComponent(dateRange)}`,
      { requiresTenant: true }
    );
  },

  async updateAdSet(
    adsetId: string,
    input: UpdateMetaEntityInput
  ): Promise<MetaEntityUpdateResponse> {
    return apiClient<MetaEntityUpdateResponse>(`/ads/adsets/${adsetId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async getAdSetAds(
    adsetId: string,
    dateRange: AdsDateRange = "last_30d"
  ): Promise<MetaAdItem[]> {
    return apiClient<MetaAdItem[]>(
      `/ads/adsets/${adsetId}/ads?date_range=${encodeURIComponent(dateRange)}`,
      { requiresTenant: true }
    );
  },

  async updateAd(
    adId: string,
    input: UpdateMetaEntityInput
  ): Promise<MetaEntityUpdateResponse> {
    return apiClient<MetaEntityUpdateResponse>(`/ads/ads/${adId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },
};
