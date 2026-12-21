"use client";

import { useEffect, useState } from "react";
import { ordersApi } from "@/lib/orders";

/** Fetches the workspace webhook secret (owner/admin only). Returns "" until loaded or if not allowed. */
export function useWebhookSecret(enabled: boolean = true): string {
  const [secret, setSecret] = useState("");

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    ordersApi
      .getWebhookConfig()
      .then((cfg) => {
        if (!cancelled) setSecret(cfg.webhook_secret);
      })
      .catch(() => {
        if (!cancelled) setSecret("");
      });
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return secret;
}

/** Appends the workspace secret to a webhook URL as ?token=. */
export function withWebhookToken(url: string, secret: string): string {
  return secret ? `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(secret)}` : url;
}
