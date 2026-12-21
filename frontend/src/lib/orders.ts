import { apiClient } from "./api";
import {
  OrderDetail,
  OrderCreateInput,
  OrderUpdateInput,
  OrderDeleteResult,
  OrderKPIStats,
  OrderStatus,
  PaginatedOrdersResponse,
  PossibleDuplicateOrder,
  WooCommerceSyncConfig,
  WooCommerceSyncConfigInput,
  WooCommerceSyncTestResult,
  WooCommercePrimaryConnectInput,
  WooCommercePrimaryConnectResult,
} from "@/types";

export interface OrderFilterParams {
  status?: string;
  source?: string;
  search?: string;
  page?: number;
  page_size?: number;
}

export interface WebhookVerifyResult {
  verified: boolean;
  platform: string;
  status: string;
  source_host?: string | null;
  last_event_type?: string | null;
  verified_at?: string | null;
  reconnect_token?: string | null;
  message: string;
}

export const ordersApi = {
  async getOrdersPage(params: OrderFilterParams = {}): Promise<PaginatedOrdersResponse> {
    const query = new URLSearchParams();
    if (params.status && params.status !== "all") query.append("status", params.status);
    if (params.source && params.source !== "all") query.append("source", params.source);
    if (params.search) query.append("search", params.search.trim());
    if (params.page !== undefined) query.append("page", String(params.page));
    if (params.page_size !== undefined) query.append("page_size", String(params.page_size));

    const qs = query.toString();
    return apiClient<PaginatedOrdersResponse>(`/orders/paginated${qs ? `?${qs}` : ""}`, {
      requiresTenant: true,
    });
  },

  async getOrderDetail(orderId: string): Promise<OrderDetail> {
    return apiClient<OrderDetail>(`/orders/${orderId}`, {
      requiresTenant: true,
    });
  },

  async getOrderKPIs(): Promise<OrderKPIStats> {
    return apiClient<OrderKPIStats>("/orders/stats/kpis", {
      requiresTenant: true,
    });
  },

  async createOrder(input: OrderCreateInput): Promise<OrderDetail> {
    return apiClient<OrderDetail>("/orders/", {
      method: "POST",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async getPossibleDuplicates(phone: string): Promise<PossibleDuplicateOrder[]> {
    const qs = new URLSearchParams({ phone });
    return apiClient<PossibleDuplicateOrder[]>(`/orders/possible-duplicates?${qs.toString()}`, {
      requiresTenant: true,
    });
  },

  /** `null` marks the campaign as unknown. */
  async setOrderCampaign(orderId: string, campaignId: string | null): Promise<OrderDetail> {
    return apiClient<OrderDetail>(`/orders/${orderId}/campaign`, {
      method: "PUT",
      body: JSON.stringify({ campaign_id: campaignId }),
      requiresTenant: true,
    });
  },

  async updateOrderStatus(
    orderId: string,
    status: OrderStatus,
    reason: string = "Status updated via dashboard"
  ): Promise<OrderDetail> {
    return apiClient<OrderDetail>(`/orders/${orderId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, reason }),
      requiresTenant: true,
    });
  },

  async updateOrder(
    orderId: string,
    input: OrderUpdateInput
  ): Promise<OrderDetail> {
    return apiClient<OrderDetail>(`/orders/${orderId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async deleteOrder(orderId: string, syncToStore: boolean = true): Promise<OrderDeleteResult> {
    const qs = new URLSearchParams({ sync_to_store: String(syncToStore) });
    return apiClient<OrderDeleteResult>(`/orders/${orderId}?${qs.toString()}`, {
      method: "DELETE",
      requiresTenant: true,
    });
  },

  async getWooCommerceSyncConfig(): Promise<WooCommerceSyncConfig> {
    return apiClient<WooCommerceSyncConfig>("/orders/store-sync/woocommerce", {
      method: "GET",
      requiresTenant: true,
    });
  },

  async saveWooCommerceSyncConfig(
    input: WooCommerceSyncConfigInput
  ): Promise<WooCommerceSyncConfig> {
    return apiClient<WooCommerceSyncConfig>("/orders/store-sync/woocommerce", {
      method: "POST",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async testWooCommerceSyncConnection(input: {
    store_url?: string;
    consumer_key?: string;
    consumer_secret?: string;
  }): Promise<WooCommerceSyncTestResult> {
    return apiClient<WooCommerceSyncTestResult>("/orders/store-sync/woocommerce/test", {
      method: "POST",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async connectWooCommercePrimaryStore(
    input: WooCommercePrimaryConnectInput
  ): Promise<WooCommercePrimaryConnectResult> {
    return apiClient<WooCommercePrimaryConnectResult>("/orders/store-sync/woocommerce/connect", {
      method: "POST",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async getWebhookConfig(): Promise<{ webhook_secret: string }> {
    return apiClient<{ webhook_secret: string }>("/orders/webhook/config", {
      method: "GET",
      requiresTenant: true,
    });
  },

  async getWebhookStatus(platform: string = "woocommerce"): Promise<WebhookVerifyResult> {
    const qs = new URLSearchParams({ platform });
    return apiClient<WebhookVerifyResult>(`/orders/webhook/status?${qs.toString()}`, {
      method: "GET",
      requiresTenant: true,
    });
  },

  async verifyWebhook(platform: string = "woocommerce"): Promise<WebhookVerifyResult> {
    return apiClient<WebhookVerifyResult>("/orders/webhook/verify", {
      method: "POST",
      body: JSON.stringify({ platform }),
      requiresTenant: true,
    });
  },
};

