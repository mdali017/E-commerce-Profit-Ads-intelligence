import { apiClient } from "./api";
import { Role, Workspace } from "@/types";

export interface WorkspaceMembershipItem {
  id: string;
  tenant_id: string;
  user_id: string;
  role: Role;
  tenant: Workspace;
}

export interface WorkspaceMemberDetail {
  id: string;
  tenant_id: string;
  user_id: string;
  role: Role;
  created_at: string;
  user?: {
    id: string;
    email: string;
    full_name?: string | null;
    phone_number?: string | null;
  } | null;
}

export interface WorkspaceUsageCounters {
  orders_this_month: number;
  total_orders: number;
  team_members_count: number;
  products_count: number;
  active_meta_accounts: number;
  active_couriers: number;
  sms_sent_this_month: number;
}

export interface WorkspaceUsageResponse {
  tenant_id: string;
  name: string;
  slug: string;
  status: string;
  plan_tier: string;
  limits: {
    max_orders_per_month?: number;
    max_team_members?: number;
    ai_briefing_enabled?: boolean;
    sms_enabled?: boolean;
    meta_ads_enabled?: boolean;
    courier_sync_enabled?: boolean;
    [key: string]: any;
  };
  usage: WorkspaceUsageCounters;
  orders_usage_percent: number;
  members_usage_percent: number;
}

export const workspacesApi = {
  listMine: () => apiClient<WorkspaceMembershipItem[]>("/workspaces/me"),

  create: (payload: { name: string; currency?: string; timezone?: string; slug?: string }) =>
    apiClient<Workspace>("/workspaces/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  get: (tenantId: string) =>
    apiClient<Workspace>(`/workspaces/${tenantId}`, { requiresTenant: true }),

  update: (
    tenantId: string,
    payload: {
      name?: string;
      currency?: string;
      timezone?: string;
      date_basis?: string;
      usd_rate?: number | null;
      default_delivery_fee?: number | null;
      default_return_fee?: number | null;
      apply_usd_rate_to_past?: boolean;
    }
  ) =>
    apiClient<Workspace>(`/workspaces/${tenantId}`, {
      method: "PATCH",
      requiresTenant: true,
      body: JSON.stringify(payload),
    }),

  getUsage: (tenantId: string) =>
    apiClient<WorkspaceUsageResponse>(`/workspaces/${tenantId}/usage`, {
      requiresTenant: true,
    }),

  listMembers: (tenantId: string) =>
    apiClient<WorkspaceMemberDetail[]>(`/workspaces/${tenantId}/members`, {
      requiresTenant: true,
    }),

  addMember: (tenantId: string, payload: { email: string; role: Role }) =>
    apiClient<WorkspaceMemberDetail>(`/workspaces/${tenantId}/members`, {
      method: "POST",
      requiresTenant: true,
      body: JSON.stringify(payload),
    }),

  updateMemberRole: (tenantId: string, membershipId: string, role: Role) =>
    apiClient<WorkspaceMemberDetail>(`/workspaces/${tenantId}/members/${membershipId}`, {
      method: "PATCH",
      requiresTenant: true,
      body: JSON.stringify({ role }),
    }),

  removeMember: (tenantId: string, membershipId: string) =>
    apiClient<{ message: string }>(`/workspaces/${tenantId}/members/${membershipId}`, {
      method: "DELETE",
      requiresTenant: true,
    }),

  listIntegrations: (tenantId: string) =>
    apiClient<WorkspaceIntegrationsResponse>(`/workspaces/${tenantId}/integrations`, {
      requiresTenant: true,
    }),

  disconnectIntegration: (tenantId: string, category: string, itemId: string) =>
    apiClient<IntegrationDisconnectResponse>(
      `/workspaces/${tenantId}/integrations/${encodeURIComponent(category)}/${encodeURIComponent(itemId)}`,
      {
        method: "DELETE",
        requiresTenant: true,
      }
    ),
};

export interface ConnectedIntegrationItem {
  id: string;
  category: "store" | "meta_ads" | "courier" | "sms" | string;
  provider: string;
  name: string;
  detail?: string | null;
  status: string;
  connected_at?: string | null;
  manage_href: string;
}

export interface WorkspaceIntegrationsResponse {
  tenant_id: string;
  total_connected: number;
  items: ConnectedIntegrationItem[];
}

export interface IntegrationDisconnectResponse {
  success: boolean;
  category: string;
  id: string;
  message: string;
}
