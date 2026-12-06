import { apiClient } from "./api";

export interface DailyPlatformTrendPoint {
  date: string;
  new_tenants: number;
  orders_count: number;
  gmv: number;
}

export interface TopWorkspaceItem {
  tenant_id: string;
  name: string;
  slug: string;
  plan_tier: string;
  status: string;
  orders_count: number;
  total_gmv: number;
  members_count: number;
}

export interface PlatformOverview {
  total_tenants: number;
  active_tenants: number;
  trial_tenants: number;
  suspended_tenants: number;
  new_tenants_last_7d: number;
  tenants_by_plan: Record<string, number>;
  total_users: number;
  active_users: number;
  superusers_count: number;
  new_users_last_7d: number;
  total_orders: number;
  orders_last_7d: number;
  orders_today: number;
  total_gmv: number;
  delivered_gmv: number;
  total_ad_spend_tracked: number;
  total_sms_sent: number;
  active_meta_accounts: number;
  active_courier_integrations: number;
  courier_providers_breakdown: Record<string, number>;
  total_shipments: number;
  active_sms_gateways: number;
  expiring_pathao_tokens: number;
  daily_trend: DailyPlatformTrendPoint[];
  top_workspaces: TopWorkspaceItem[];
}

export interface TenantIntegrationSummary {
  has_meta_ads: boolean;
  has_courier: boolean;
  courier_providers: string[];
  has_sms_gateway: boolean;
  order_sources: string[];
}

export interface AdminTenantListItem {
  id: string;
  name: string;
  slug: string;
  currency: string;
  timezone: string;
  status: string;
  plan_tier: string;
  limits: Record<string, any>;
  suspended_reason?: string | null;
  suspended_at?: string | null;
  owner_email?: string | null;
  owner_name?: string | null;
  members_count: number;
  orders_count: number;
  orders_this_month: number;
  total_gmv: number;
  integrations: TenantIntegrationSummary;
  created_at: string;
}

export interface PaginatedTenants {
  items: AdminTenantListItem[];
  total: number;
  page: number;
  limit: number;
}

export interface TenantMemberInfo {
  membership_id: string;
  user_id: string;
  email: string;
  full_name?: string | null;
  role: string;
  is_active: boolean;
  is_superuser: boolean;
  joined_at: string;
}

export interface TenantCourierHealthItem {
  provider: string;
  is_active: boolean;
  is_default: boolean;
  is_sandbox: boolean;
  token_expires_at?: string | null;
  updated_at: string;
}

export interface TenantMetaHealthItem {
  account_id: string;
  name: string;
  currency: string;
  is_active: boolean;
  last_synced_at?: string | null;
}

export interface TenantSMSHealthItem {
  provider: string;
  sender_id: string;
  is_active: boolean;
  remaining_balance: number;
}

export interface AdminTenantDetail {
  id: string;
  name: string;
  slug: string;
  currency: string;
  timezone: string;
  date_basis: string;
  status: string;
  plan_tier: string;
  limits: Record<string, any>;
  suspended_reason?: string | null;
  suspended_at?: string | null;
  created_at: string;
  updated_at: string;
  members_count: number;
  products_count: number;
  customers_count: number;
  orders_count: number;
  orders_this_month: number;
  shipments_count: number;
  total_gmv: number;
  delivered_gmv: number;
  total_ad_spend: number;
  total_sms_sent: number;
  order_sources: string[];
  members: TenantMemberInfo[];
  courier_integrations: TenantCourierHealthItem[];
  meta_integrations: TenantMetaHealthItem[];
  sms_integrations: TenantSMSHealthItem[];
}

export interface ImpersonationPayload {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  read_only: boolean;
  tenant_id: string;
  tenant_name: string;
  tenant_slug: string;
  tenant_status: string;
  plan_tier: string;
}

export interface UserMembershipBrief {
  tenant_id: string;
  tenant_name: string;
  tenant_status: string;
  role: string;
}

export interface AdminUserListItem {
  id: string;
  email: string;
  full_name?: string | null;
  phone_number?: string | null;
  is_active: boolean;
  is_superuser: boolean;
  workspaces_count: number;
  memberships: UserMembershipBrief[];
  created_at: string;
}

export interface PaginatedUsers {
  items: AdminUserListItem[];
  total: number;
  page: number;
  limit: number;
}

export interface CourierTokenAlertItem {
  tenant_id: string;
  tenant_name: string;
  provider: string;
  is_sandbox: boolean;
  token_expires_at?: string | null;
  status: string;
}

export interface MetaSyncAlertItem {
  tenant_id: string;
  tenant_name: string;
  account_id: string;
  name: string;
  last_synced_at?: string | null;
  status: string;
}

export interface SystemJobItem {
  job_id: string;
  type: string;
  status: string;
  progress: number;
  created_at: string;
  updated_at: string;
  result?: any;
  error?: string | null;
}

export interface SystemHealth {
  environment: string;
  database_status: string;
  database_dialect: string;
  database_latency_ms: number;
  redis_status: string;
  redis_mode: string;
  total_active_couriers: number;
  courier_breakdown: Record<string, number>;
  expiring_pathao_tokens: CourierTokenAlertItem[];
  stale_meta_accounts: MetaSyncAlertItem[];
  recent_jobs: SystemJobItem[];
}

export interface AuditLogItem {
  id: string;
  actor_user_id?: string | null;
  actor_email: string;
  action: string;
  target_type: string;
  target_id?: string | null;
  target_label?: string | null;
  details?: Record<string, any> | null;
  ip_address?: string | null;
  created_at: string;
}

export interface PaginatedAuditLogs {
  items: AuditLogItem[];
  total: number;
  page: number;
  limit: number;
}

export interface PlatformAnnouncement {
  id: string;
  title: string;
  message: string;
  severity: "info" | "warning" | "critical" | "success" | string;
  is_active: boolean;
  starts_at?: string | null;
  expires_at?: string | null;
  created_by_user_id?: string | null;
  created_at: string;
  updated_at: string;
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      qs.set(k, String(v));
    }
  }
  const str = qs.toString();
  return str ? `?${str}` : "";
}

export const superadminApi = {
  getOverview: () => apiClient<PlatformOverview>("/superadmin/overview"),

  listTenants: (params: {
    search?: string;
    status?: string;
    plan_tier?: string;
    page?: number;
    limit?: number;
  } = {}) =>
    apiClient<PaginatedTenants>(`/superadmin/tenants${buildQuery(params)}`),

  getTenantDetail: (tenantId: string) =>
    apiClient<AdminTenantDetail>(`/superadmin/tenants/${tenantId}`),

  updateTenantStatus: (tenantId: string, status: string, reason?: string) =>
    apiClient<AdminTenantDetail>(`/superadmin/tenants/${tenantId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, reason }),
    }),

  updateTenantPlan: (
    tenantId: string,
    payload: { plan_tier: string; limits?: Record<string, any>; apply_tier_defaults?: boolean }
  ) =>
    apiClient<AdminTenantDetail>(`/superadmin/tenants/${tenantId}/plan`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  impersonateTenant: (tenantId: string) =>
    apiClient<ImpersonationPayload>(`/superadmin/tenants/${tenantId}/impersonate`, {
      method: "POST",
    }),

  listUsers: (params: {
    search?: string;
    is_active?: boolean;
    is_superuser?: boolean;
    page?: number;
    limit?: number;
  } = {}) =>
    apiClient<PaginatedUsers>(`/superadmin/users${buildQuery(params)}`),

  updateUserStatus: (userId: string, is_active: boolean, reason?: string) =>
    apiClient<AdminUserListItem>(`/superadmin/users/${userId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ is_active, reason }),
    }),

  toggleUserSuperuser: (userId: string, is_superuser: boolean, reason?: string) =>
    apiClient<AdminUserListItem>(`/superadmin/users/${userId}/superuser`, {
      method: "PATCH",
      body: JSON.stringify({ is_superuser, reason }),
    }),

  getSystemHealth: () => apiClient<SystemHealth>("/superadmin/system/health"),

  triggerCourierSync: (sync_type: "ecourier_poll" | "pathao_refresh") =>
    apiClient<{ sync_type: string; job_id: string; status: string; summary: Record<string, any> }>(
      "/superadmin/system/courier-sync",
      {
        method: "POST",
        body: JSON.stringify({ sync_type }),
      }
    ),

  listAuditLogs: (params: {
    action?: string;
    target_type?: string;
    search?: string;
    page?: number;
    limit?: number;
  } = {}) =>
    apiClient<PaginatedAuditLogs>(`/superadmin/audit-logs${buildQuery(params)}`),

  listAnnouncements: () =>
    apiClient<PlatformAnnouncement[]>("/superadmin/announcements"),

  createAnnouncement: (payload: {
    title: string;
    message: string;
    severity: string;
    is_active: boolean;
  }) =>
    apiClient<PlatformAnnouncement>("/superadmin/announcements", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateAnnouncement: (
    id: string,
    payload: Partial<{ title: string; message: string; severity: string; is_active: boolean }>
  ) =>
    apiClient<PlatformAnnouncement>(`/superadmin/announcements/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteAnnouncement: (id: string) =>
    apiClient<{ message: string; id: string }>(`/superadmin/announcements/${id}`, {
      method: "DELETE",
    }),

  listActiveAnnouncements: () =>
    apiClient<PlatformAnnouncement[]>("/platform/announcements/active"),
};
