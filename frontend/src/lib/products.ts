import { apiClient } from "./api";
import { authStorage } from "./auth";
import {
  Product,
  ProductCreateInput,
  ProductUpdateInput,
  CostCoverageStats,
  BulkCostItem,
  BulkCostUploadResult,
  PaginatedProductsResponse,
  ProductVariant,
  WooCommerceProductSyncResponse,
  BulkMarginRuleRequest,
  BulkMarginRuleResponse,
  OrderCatalogBootstrapResponse,
} from "@/types";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000/api/v1";

export interface ProductFilterParams {
  search?: string;
  category?: string;
  has_cost?: boolean;
  is_active?: boolean;
  skip?: number;
  limit?: number;
}

export interface ProductPageParams {
  search?: string;
  category?: string;
  has_cost?: boolean;
  no_profit?: boolean;
  page: number;
  page_size: number;
}

export const productsApi = {
  async getProductsPage(params: ProductPageParams): Promise<PaginatedProductsResponse> {
    const query = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
    });
    if (params.search) query.append("search", params.search);
    if (params.category) query.append("category", params.category);
    if (params.has_cost !== undefined) query.append("has_cost", String(params.has_cost));
    if (params.no_profit) query.append("no_profit", "true");
    return apiClient<PaginatedProductsResponse>(`/products/paginated?${query}`, {
      requiresTenant: true,
    });
  },

  async getProducts(params: ProductFilterParams = {}): Promise<Product[]> {
    const query = new URLSearchParams();
    if (params.search) query.append("search", params.search);
    if (params.category) query.append("category", params.category);
    if (params.has_cost !== undefined) query.append("has_cost", String(params.has_cost));
    if (params.is_active !== undefined) query.append("is_active", String(params.is_active));
    if (params.skip !== undefined) query.append("skip", String(params.skip));
    if (params.limit !== undefined) query.append("limit", String(params.limit));

    const qs = query.toString();
    return apiClient<Product[]>(`/products/${qs ? `?${qs}` : ""}`, {
      requiresTenant: true,
    });
  },

  async getProductDetail(productId: string): Promise<Product> {
    return apiClient<Product>(`/products/${productId}`, {
      requiresTenant: true,
    });
  },

  async createProduct(input: ProductCreateInput): Promise<Product> {
    return apiClient<Product>("/products/", {
      method: "POST",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async updateProduct(productId: string, input: ProductUpdateInput): Promise<Product> {
    return apiClient<Product>(`/products/${productId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
      requiresTenant: true,
    });
  },

  async updateCostPrice(
    productId: string,
    payload: { new_cost_price: number; variant_id?: string; reason?: string }
  ): Promise<Product> {
    return apiClient<Product>(`/products/${productId}/cost`, {
      method: "POST",
      body: JSON.stringify(payload),
      requiresTenant: true,
    });
  },

  async deleteProduct(productId: string): Promise<{ message: string }> {
    return apiClient<{ message: string }>(`/products/${productId}`, {
      method: "DELETE",
      requiresTenant: true,
    });
  },

  async getCostCoverageStats(): Promise<CostCoverageStats> {
    return apiClient<CostCoverageStats>("/products/stats/cost-coverage", {
      requiresTenant: true,
    });
  },

  async bulkUploadCosts(
    items: BulkCostItem[],
    autoBackfillOrders = true
  ): Promise<BulkCostUploadResult> {
    return apiClient<BulkCostUploadResult>("/products/bulk/costs", {
      method: "POST",
      body: JSON.stringify({ items, auto_backfill_orders: autoBackfillOrders }),
      requiresTenant: true,
    });
  },

  async syncFromWooCommerce(options?: {
    include_variations?: boolean;
    auto_backfill_orders?: boolean;
    max_pages?: number;
  }): Promise<WooCommerceProductSyncResponse> {
    return apiClient<WooCommerceProductSyncResponse>("/products/sync/woocommerce", {
      method: "POST",
      body: JSON.stringify({
        include_variations: options?.include_variations ?? true,
        auto_backfill_orders: options?.auto_backfill_orders ?? true,
        max_pages: options?.max_pages ?? 20,
      }),
      requiresTenant: true,
    });
  },

  async importFromOrders(): Promise<OrderCatalogBootstrapResponse> {
    return apiClient<OrderCatalogBootstrapResponse>("/products/sync/from-orders", {
      method: "POST",
      requiresTenant: true,
    });
  },

  async applyBulkMarginRule(
    payload: BulkMarginRuleRequest
  ): Promise<BulkMarginRuleResponse> {
    return apiClient<BulkMarginRuleResponse>("/products/bulk/apply-margin-rule", {
      method: "POST",
      body: JSON.stringify(payload),
      requiresTenant: true,
    });
  },

  async downloadCostCsv(missingOnly = true): Promise<void> {
    const token = authStorage.getToken();
    const tenantId = authStorage.getActiveTenantId();
    const headers: Record<string, string> = {};
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (tenantId) headers["X-Tenant-Id"] = tenantId;

    const res = await fetch(
      `${API_BASE_URL}/products/export/cost-template?missing_only=${missingOnly}`,
      { headers }
    );
    if (!res.ok) {
      throw new Error(`Failed to export CSV (HTTP ${res.status})`);
    }
    const csvText = await res.text();
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute(
      "download",
      missingOnly
        ? "profitpulse_missing_costs.csv"
        : "profitpulse_all_product_costs.csv"
    );
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  },

  async addVariant(productId: string, variant: Partial<ProductVariant>): Promise<ProductVariant> {
    return apiClient<ProductVariant>(`/products/${productId}/variants`, {
      method: "POST",
      body: JSON.stringify(variant),
      requiresTenant: true,
    });
  },

  async deleteVariant(productId: string, variantId: string): Promise<{ message: string }> {
    return apiClient<{ message: string }>(`/products/${productId}/variants/${variantId}`, {
      method: "DELETE",
      requiresTenant: true,
    });
  },
};

