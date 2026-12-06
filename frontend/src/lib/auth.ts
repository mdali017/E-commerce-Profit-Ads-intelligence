export interface UserProfile {
  id: string;
  email: string;
  full_name?: string | null;
  phone_number?: string | null;
  is_active: boolean;
  is_superuser: boolean;
  created_at?: string;
}

export interface ImpersonationMeta {
  active: boolean;
  tenant_id: string;
  tenant_name: string;
  plan_tier?: string;
  read_only: boolean;
  expires_in_minutes?: number;
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  slug: string;
  currency: string;
  timezone: string;
  role: string;
}

const TOKEN_KEY = "profitpulse_token";
const USER_KEY = "profitpulse_user";
const ACTIVE_TENANT_KEY = "profitpulse_tenant_id";
const ADMIN_BACKUP_TOKEN_KEY = "profitpulse_admin_backup_token";
const ADMIN_BACKUP_USER_KEY = "profitpulse_admin_backup_user";
const ADMIN_BACKUP_TENANT_KEY = "profitpulse_admin_backup_tenant";
const IMPERSONATION_META_KEY = "profitpulse_impersonation";

export const authStorage = {
  getToken(): string | null {
    if (typeof window === "undefined") return null;
    return localStorage.getItem(TOKEN_KEY);
  },

  setToken(token: string) {
    if (typeof window === "undefined") return;
    localStorage.setItem(TOKEN_KEY, token);
    document.cookie = `${TOKEN_KEY}=${token}; path=/; max-age=604800; SameSite=Lax`;
  },

  clearAuth() {
    if (typeof window === "undefined") return;
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    localStorage.removeItem(ACTIVE_TENANT_KEY);
    localStorage.removeItem(ADMIN_BACKUP_TOKEN_KEY);
    localStorage.removeItem(ADMIN_BACKUP_USER_KEY);
    localStorage.removeItem(ADMIN_BACKUP_TENANT_KEY);
    localStorage.removeItem(IMPERSONATION_META_KEY);
    document.cookie = `${TOKEN_KEY}=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT`;
  },

  getUser(): UserProfile | null {
    if (typeof window === "undefined") return null;
    const data = localStorage.getItem(USER_KEY);
    return data ? JSON.parse(data) : null;
  },

  setUser(user: UserProfile) {
    if (typeof window === "undefined") return;
    localStorage.setItem(USER_KEY, JSON.stringify(user));
    window.dispatchEvent(new Event("profitpulse-user-updated"));
  },

  getActiveTenantId(): string | null {
    if (typeof window === "undefined") return null;
    return localStorage.getItem(ACTIVE_TENANT_KEY);
  },

  setActiveTenantId(tenantId: string) {
    if (typeof window === "undefined") return;
    localStorage.setItem(ACTIVE_TENANT_KEY, tenantId);
  },

  getImpersonation(): ImpersonationMeta | null {
    if (typeof window === "undefined") return null;
    const raw = localStorage.getItem(IMPERSONATION_META_KEY);
    if (!raw) return null;
    try {
      return JSON.parse(raw);
    } catch {
      return null;
    }
  },

  isImpersonating(): boolean {
    return !!this.getImpersonation()?.active;
  },

  startImpersonation(impersonationToken: string, meta: ImpersonationMeta) {
    if (typeof window === "undefined") return;
    // Backup original admin session once
    if (!localStorage.getItem(ADMIN_BACKUP_TOKEN_KEY)) {
      const origToken = localStorage.getItem(TOKEN_KEY);
      const origUser = localStorage.getItem(USER_KEY);
      const origTenant = localStorage.getItem(ACTIVE_TENANT_KEY);
      if (origToken) localStorage.setItem(ADMIN_BACKUP_TOKEN_KEY, origToken);
      if (origUser) localStorage.setItem(ADMIN_BACKUP_USER_KEY, origUser);
      if (origTenant) localStorage.setItem(ADMIN_BACKUP_TENANT_KEY, origTenant);
    }
    this.setToken(impersonationToken);
    this.setActiveTenantId(meta.tenant_id);
    localStorage.setItem(IMPERSONATION_META_KEY, JSON.stringify(meta));
  },

  exitImpersonation() {
    if (typeof window === "undefined") return;
    const backupToken = localStorage.getItem(ADMIN_BACKUP_TOKEN_KEY);
    const backupUser = localStorage.getItem(ADMIN_BACKUP_USER_KEY);
    const backupTenant = localStorage.getItem(ADMIN_BACKUP_TENANT_KEY);

    if (backupToken) {
      this.setToken(backupToken);
    }
    if (backupUser) {
      localStorage.setItem(USER_KEY, backupUser);
    }
    if (backupTenant) {
      localStorage.setItem(ACTIVE_TENANT_KEY, backupTenant);
    } else {
      localStorage.removeItem(ACTIVE_TENANT_KEY);
    }

    localStorage.removeItem(ADMIN_BACKUP_TOKEN_KEY);
    localStorage.removeItem(ADMIN_BACKUP_USER_KEY);
    localStorage.removeItem(ADMIN_BACKUP_TENANT_KEY);
    localStorage.removeItem(IMPERSONATION_META_KEY);
  },
};

