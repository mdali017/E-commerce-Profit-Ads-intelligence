import { apiClient } from "./api";
import { authStorage, UserProfile } from "./auth";

export interface AuthMeResponse extends UserProfile {
  created_at: string;
  impersonation?: {
    active: boolean;
    tenant_id: string;
    tenant_name?: string | null;
    read_only: boolean;
    impersonated_by: string;
  } | null;
}

export interface AuthActionResponse {
  status: string;
  message: string;
}

export interface ForgotPasswordResponse {
  status: string;
  message: string;
  dev_reset_token?: string | null;
  dev_reset_url?: string | null;
}

export interface ResetPasswordVerifyResponse {
  valid: boolean;
  email_hint?: string | null;
  reason?: string | null;
}

export const authApi = {
  getMe() {
    return apiClient<AuthMeResponse>("/auth/me", { method: "GET" });
  },

  async updateProfile(payload: { full_name?: string; phone_number?: string }) {
    const updated = await apiClient<AuthMeResponse>("/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    authStorage.setUser(updated);
    return updated;
  },

  changePassword(payload: { current_password: string; new_password: string }) {
    return apiClient<AuthActionResponse>("/auth/change-password", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  forgotPassword(email: string) {
    return apiClient<ForgotPasswordResponse>("/auth/forgot-password", {
      method: "POST",
      requiresAuth: false,
      body: JSON.stringify({ email }),
    });
  },

  verifyResetToken(token: string) {
    const encoded = encodeURIComponent(token);
    return apiClient<ResetPasswordVerifyResponse>(`/auth/reset-password/verify?token=${encoded}`, {
      method: "GET",
      requiresAuth: false,
    });
  },

  resetPassword(payload: { token: string; new_password: string }) {
    return apiClient<AuthActionResponse>("/auth/reset-password", {
      method: "POST",
      requiresAuth: false,
      body: JSON.stringify(payload),
    });
  },
};
