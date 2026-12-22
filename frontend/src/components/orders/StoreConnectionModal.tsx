"use client";

import { backdropClose } from "@/lib/modal";
import { useEffect, useState } from "react";
import { authStorage } from "@/lib/auth";
import { ordersApi, WebhookVerifyResult } from "@/lib/orders";
import { WooCommerceSyncConfig } from "@/types";
import {
  X,
  Copy,
  Check,
  Globe,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Code,
  Terminal,
  ShoppingBag,
  Layers,
  ArrowLeftRight,
  HelpCircle,
  Save,
} from "lucide-react";

export type StorePlatform = "woocommerce" | "custom" | "shopify" | "wix";

export type CodeLanguage = "javascript" | "php" | "curl" | "python";

export interface StoreConnectionModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConnected?: () => void;
}

export function StoreConnectionModal({
  isOpen,
  onClose,
  onConnected,
}: StoreConnectionModalProps) {
  const [selectedPlatform, setSelectedPlatform] = useState<StorePlatform>("woocommerce");
  const [codeLang, setCodeLang] = useState<CodeLanguage>("javascript");
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);
  const [verifyingConnection, setVerifyingConnection] = useState(false);
  const [verifyResult, setVerifyResult] = useState<WebhookVerifyResult | null>(null);
  const [reconnectToken, setReconnectToken] = useState<string | null>(null);
  const [webhookSecret, setWebhookSecret] = useState<string>("");

  // Primary WooCommerce Read/Write REST API state (fields always start empty)
  const [guideOpen, setGuideOpen] = useState(false);
  const [codeOpen, setCodeOpen] = useState(false);
  const [syncConfig, setSyncConfig] = useState<WooCommerceSyncConfig | null>(null);
  const [wcStoreUrl, setWcStoreUrl] = useState("");
  const [wcConsumerKey, setWcConsumerKey] = useState("");
  const [wcConsumerSecret, setWcConsumerSecret] = useState("");
  const [connectingWcPrimary, setConnectingWcPrimary] = useState(false);
  const [wcSyncFeedback, setWcSyncFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const tenantId = authStorage.getActiveTenantId() || "";
  const backendBase = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000/api/v1";

  const checkLiveStatus = async (platform: StorePlatform, showPending = false): Promise<boolean> => {
    try {
      const res = showPending
        ? await ordersApi.verifyWebhook(platform)
        : await ordersApi.getWebhookStatus(platform);

      setReconnectToken(res.verified ? null : res.reconnect_token || null);
      if (res.verified || showPending) {
        setVerifyResult(res);
      } else {
        setVerifyResult(null);
      }
      if (res.verified) {
        // A confirmed connection makes any earlier (stale) error message wrong.
        setWcSyncFeedback((prev) => (prev?.type === "error" ? null : prev));
        if (onConnected) onConnected();
      }
      return Boolean(res.verified);
    } catch (err: any) {
      if (showPending) {
        setVerifyResult({
          verified: false,
          platform,
          status: "error",
          message: err.message || "Unable to verify website webhook connection.",
        });
      }
      return false;
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    ordersApi
      .getWebhookConfig()
      .then((cfg) => setWebhookSecret(cfg.webhook_secret))
      .catch(() => setWebhookSecret(""));
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    checkLiveStatus(selectedPlatform, false);
    if (selectedPlatform === "woocommerce") {
      ordersApi
        .getWooCommerceSyncConfig()
        .then((cfg) => setSyncConfig(cfg))
        .catch(() => {});
    }
    const onFocus = () => checkLiveStatus(selectedPlatform, false);
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, selectedPlatform]);

  if (!isOpen) return null;

  const handleClose = () => {
    setWcSyncFeedback(null);
    setGuideOpen(false);
    setCodeOpen(false);
    onClose();
  };

  // After a successful connect, leave the success message visible for a moment, then close.
  const closeSoon = () => {
    window.setTimeout(handleClose, 1500);
  };

  const handleSelectPlatform = (platform: StorePlatform) => {
    setSelectedPlatform(platform);
    setGuideOpen(false);
    setCodeOpen(false);
    setVerifyResult(null);
    setReconnectToken(null);
  };

  const handleVerifyConnection = async () => {
    setVerifyingConnection(true);
    const verified = await checkLiveStatus(selectedPlatform, true);
    setVerifyingConnection(false);
    if (verified) closeSoon();
  };

  const wcFormComplete =
    wcStoreUrl.trim() !== "" && wcConsumerKey.trim() !== "" && wcConsumerSecret.trim() !== "";

  const handleConnectWooCommercePrimary = async () => {
    if (!wcFormComplete) {
      setWcSyncFeedback({
        type: "error",
        text: "Store URL, Consumer Key ও Consumer Secret — তিনটিই দিন।",
      });
      return;
    }
    setConnectingWcPrimary(true);
    setWcSyncFeedback(null);
    try {
      const res = await ordersApi.connectWooCommercePrimaryStore({
        store_url: wcStoreUrl.trim(),
        consumer_key: wcConsumerKey.trim(),
        consumer_secret: wcConsumerSecret.trim(),
        two_way_sync_enabled: true,
        sync_delete_to_store: Boolean(syncConfig?.sync_delete_to_store),
        webhook_delivery_url: endpoints.woocommerce,
      });

      if (res.connected && res.verified) {
        // Never keep secrets in the form after a successful save.
        setWcStoreUrl("");
        setWcConsumerKey("");
        setWcConsumerSecret("");
        setSyncConfig({
          platform: "woocommerce",
          store_url: res.store_url,
          consumer_key_masked: res.consumer_key_masked,
          has_consumer_key: true,
          has_consumer_secret: true,
          two_way_sync_enabled: res.two_way_sync_enabled,
          sync_delete_to_store: res.sync_delete_to_store,
          configured: true,
        });
        setVerifyResult({
          verified: true,
          platform: "woocommerce",
          status: "connected",
          source_host: res.store_url,
          last_event_type: "api_connect",
          message: res.message,
        });
        setReconnectToken(null);
        setWcSyncFeedback({ type: "success", text: res.message });
        if (onConnected) onConnected();
        closeSoon();
      } else {
        setWcSyncFeedback({ type: "error", text: res.message });
      }
    } catch (err: any) {
      setWcSyncFeedback({
        type: "error",
        text: err?.message || "WooCommerce স্টোর কানেক্ট করা যায়নি।",
      });
    } finally {
      setConnectingWcPrimary(false);
    }
  };

  // Dedicated Webhook Endpoints (append fresh nonce after disconnect so WooCommerce forces a new ping)
  const queryParts: string[] = [];
  if (tenantId) queryParts.push(`tenant_id=${tenantId}`);
  if (webhookSecret) queryParts.push(`token=${encodeURIComponent(webhookSecret)}`);
  if (reconnectToken) queryParts.push(`v=${reconnectToken}`);
  const querySuffix = queryParts.length > 0 ? `?${queryParts.join("&")}` : "";

  const endpoints: Record<StorePlatform, string> = {
    woocommerce: `${backendBase}/orders/webhook/woocommerce${querySuffix}`,
    custom: `${backendBase}/orders/webhook/custom${querySuffix}`,
    shopify: `${backendBase}/orders/webhook/shopify${querySuffix}`,
    wix: `${backendBase}/orders/webhook/custom${querySuffix}`,
  };

  const activeWebhookUrl = endpoints[selectedPlatform];

  const handleCopyUrl = () => {
    navigator.clipboard.writeText(activeWebhookUrl);
    setCopiedUrl(true);
    setTimeout(() => setCopiedUrl(false), 2200);
  };

  const handleCopyCode = (codeText: string) => {
    navigator.clipboard.writeText(codeText);
    setCopiedCode(true);
    setTimeout(() => setCopiedCode(false), 2200);
  };

  // Code Snippets for Custom Code Integration
  const codeSnippets: Record<CodeLanguage, string> = {
    javascript: `// Next.js (App Router / Pages) or React / Node.js
async function sendOrderToProfitPulse(order) {
  const response = await fetch("${activeWebhookUrl}", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Tenant-ID": "${tenantId}"
    },
    body: JSON.stringify({
      order_id: order.id, // e.g. "ORD-9821"
      customer_name: order.customer.name,
      customer_phone: order.customer.phone,
      customer_email: order.customer.email,
      shipping_address: order.shipping.address,
      shipping_city: order.shipping.city || "Dhaka",
      shipping_fee: order.shipping_cost || 80.00,
      discount_amount: order.discount || 0.00,
      payment_method: order.payment_method || "cod", // "cod", "bkash", "nagad", "card"
      payment_status: order.is_paid ? "paid" : "pending",
      items: order.items.map(item => ({
        product_name: item.title,
        sku: item.sku, // Matches catalog for auto COGS
        quantity: item.qty,
        unit_price: item.price
      })),
      utm_source: order.utm_source || "custom_website",
      utm_campaign: order.utm_campaign,
      fbclid: order.fbclid
    })
  });
  return await response.json();
}`,
    php: `<?php
// PHP / Laravel Checkout Controller
function sendOrderToProfitPulse($order) {
    $url = "${activeWebhookUrl}";
    
    $payload = [
        "order_id" => (string)$order['id'],
        "customer_name" => $order['customer_name'],
        "customer_phone" => $order['phone'],
        "customer_email" => $order['email'] ?? null,
        "shipping_address" => $order['address'],
        "shipping_city" => $order['city'] ?? "Dhaka",
        "shipping_fee" => (float)($order['shipping_fee'] ?? 80.00),
        "discount_amount" => (float)($order['discount'] ?? 0.00),
        "payment_method" => $order['payment_method'] ?? "cod",
        "payment_status" => !empty($order['is_paid']) ? "paid" : "pending",
        "items" => array_map(function($item) {
            return [
                "product_name" => $item['name'],
                "sku" => $item['sku'] ?? null,
                "quantity" => (int)$item['qty'],
                "unit_price" => (float)$item['price']
            ];
        }, $order['items'])
    ];

    $ch = curl_init($url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_POST, true);
    curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($payload));
    curl_setopt($ch, CURLOPT_HTTPHEADER, [
        "Content-Type: application/json",
        "X-Tenant-ID: ${tenantId}"
    ]);

    $response = curl_exec($ch);
    curl_close($ch);
    return json_decode($response, true);
}`,
    curl: `curl -X POST "${activeWebhookUrl}" \\
  -H "Content-Type: application/json" \\
  -H "X-Tenant-ID: ${tenantId}" \\
  -d '{
    "order_id": "ORD-10921",
    "customer_name": "Karim Hasan",
    "customer_phone": "01712345678",
    "customer_email": "karim@example.com",
    "shipping_address": "House 24, Road 7, Dhanmondi",
    "shipping_city": "Dhaka",
    "shipping_fee": 80.00,
    "discount_amount": 0.00,
    "payment_method": "cod",
    "payment_status": "pending",
    "items": [
      {
        "product_name": "Men Casual Polo Shirt",
        "sku": "POLO-BLK-M",
        "quantity": 1,
        "unit_price": 1200.00
      }
    ],
    "utm_source": "facebook",
    "utm_campaign": "eid_mega_sale"
  }'`,
    python: `# Python / Django / FastAPI Backend
import requests

def send_order_to_profitpulse(order_data):
    url = "${activeWebhookUrl}"
    headers = {
        "Content-Type": "application/json",
        "X-Tenant-ID": "${tenantId}"
    }
    payload = {
        "order_id": str(order_data["id"]),
        "customer_name": order_data["customer_name"],
        "customer_phone": order_data["phone"],
        "shipping_address": order_data["address"],
        "shipping_city": order_data.get("city", "Dhaka"),
        "shipping_fee": float(order_data.get("shipping_fee", 80.0)),
        "discount_amount": float(order_data.get("discount", 0.0)),
        "payment_method": order_data.get("payment_method", "cod"),
        "payment_status": "paid" if order_data.get("is_paid") else "pending",
        "items": [
            {
                "product_name": item["name"],
                "sku": item.get("sku"),
                "quantity": int(item["qty"]),
                "unit_price": float(item["price"])
            }
            for item in order_data.get("items", [])
        ]
    }
    res = requests.post(url, json=payload, headers=headers)
    return res.json()`,
  };

  return (
    <div {...backdropClose(handleClose)} className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-3 sm:p-4 animate-in fade-in duration-200">
      <div className="relative w-full max-w-2xl bg-white dark:bg-slate-900 rounded-3xl shadow-2xl border border-slate-200 dark:border-slate-800 overflow-hidden my-6">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/80 backdrop-blur-sm">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-gradient-to-tr from-purple-600 to-indigo-600 text-white flex items-center justify-center shadow-md shadow-purple-500/20">
              <Globe className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <span>Connect Your Website / Store</span>
                <span className="text-[10px] font-extrabold uppercase px-2 py-0.5 rounded-full bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300">
                  Universal Hub
                </span>
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                রিয়েল-টাইম অর্ডার ইনজেশন, স্বয়ংক্রিয় COGS স্ন্যাপশট ও নেট প্রফিট ক্যালকুলেশন
              </p>
            </div>
          </div>
          <button
            onClick={handleClose}
            className="p-2 rounded-xl text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Platform Selector Tabs */}
        <div className="p-6 pb-0">
          <label className="block text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2.5">
            ধাপ ১: আপনার ওয়েবসাইটের প্রযুক্তি (Platform / Tech) নির্বাচন করুন:
          </label>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            {/* WooCommerce */}
            <button
              type="button"
              onClick={() => handleSelectPlatform("woocommerce")}
              className={`p-3 rounded-2xl border text-left transition-all cursor-pointer flex flex-col justify-between ${
                selectedPlatform === "woocommerce"
                  ? "border-purple-600 bg-purple-50/60 dark:bg-purple-950/40 text-purple-950 dark:text-purple-200 shadow-xs ring-2 ring-purple-600/20"
                  : "border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300"
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <span className="w-7 h-7 rounded-lg bg-purple-100 dark:bg-purple-900/60 text-purple-600 dark:text-purple-300 flex items-center justify-center font-bold text-xs">
                  W
                </span>
                <span className="text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-purple-200/60 dark:bg-purple-900 text-purple-800 dark:text-purple-200">
                  WordPress
                </span>
              </div>
              <div>
                <p className="text-xs font-bold">WooCommerce</p>
                <p className="text-[10px] text-slate-500 dark:text-slate-400">ওয়ার্ডপ্রেস শপ</p>
              </div>
            </button>

            {/* Custom Code */}
            <button
              type="button"
              onClick={() => handleSelectPlatform("custom")}
              className={`p-3 rounded-2xl border text-left transition-all cursor-pointer flex flex-col justify-between ${
                selectedPlatform === "custom"
                  ? "border-blue-600 bg-blue-50/60 dark:bg-blue-950/40 text-blue-950 dark:text-blue-200 shadow-xs ring-2 ring-blue-600/20"
                  : "border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300"
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <span className="w-7 h-7 rounded-lg bg-blue-100 dark:bg-blue-900/60 text-blue-600 dark:text-blue-300 flex items-center justify-center font-bold text-xs">
                  <Code className="w-3.5 h-3.5" />
                </span>
                <span className="text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-blue-200/60 dark:bg-blue-900 text-blue-800 dark:text-blue-200">
                  Universal API
                </span>
              </div>
              <div>
                <p className="text-xs font-bold">Custom Code</p>
                <p className="text-[10px] text-slate-500 dark:text-slate-400">Next.js / PHP / React</p>
              </div>
            </button>

            {/* Shopify */}
            <button
              type="button"
              onClick={() => handleSelectPlatform("shopify")}
              className={`p-3 rounded-2xl border text-left transition-all cursor-pointer flex flex-col justify-between ${
                selectedPlatform === "shopify"
                  ? "border-emerald-600 bg-emerald-50/60 dark:bg-emerald-950/40 text-emerald-950 dark:text-emerald-200 shadow-xs ring-2 ring-emerald-600/20"
                  : "border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300"
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <span className="w-7 h-7 rounded-lg bg-emerald-100 dark:bg-emerald-900/60 text-emerald-600 dark:text-emerald-300 flex items-center justify-center font-bold text-xs">
                  <ShoppingBag className="w-3.5 h-3.5" />
                </span>
                <span className="text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-emerald-200/60 dark:bg-emerald-900 text-emerald-800 dark:text-emerald-200">
                  Shopify
                </span>
              </div>
              <div>
                <p className="text-xs font-bold">Shopify Store</p>
                <p className="text-[10px] text-slate-500 dark:text-slate-400">অটোমেটিক ওয়েবহুক</p>
              </div>
            </button>

            {/* Wix */}
            <button
              type="button"
              onClick={() => handleSelectPlatform("wix")}
              className={`p-3 rounded-2xl border text-left transition-all cursor-pointer flex flex-col justify-between ${
                selectedPlatform === "wix"
                  ? "border-amber-600 bg-amber-50/60 dark:bg-amber-950/40 text-amber-950 dark:text-amber-200 shadow-xs ring-2 ring-amber-600/20"
                  : "border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300"
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <span className="w-7 h-7 rounded-lg bg-amber-100 dark:bg-amber-900/60 text-amber-600 dark:text-amber-300 flex items-center justify-center font-bold text-xs">
                  <Layers className="w-3.5 h-3.5" />
                </span>
                <span className="text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-amber-200/60 dark:bg-amber-900 text-amber-800 dark:text-amber-200">
                  Wix / Form
                </span>
              </div>
              <div>
                <p className="text-xs font-bold">Wix & Landing</p>
                <p className="text-[10px] text-slate-500 dark:text-slate-400">Wix Automations</p>
              </div>
            </button>
          </div>
        </div>

        {/* Dynamic Content Body based on Selected Platform */}
        <div className="p-6 space-y-4 max-h-[60vh] overflow-y-auto">
          {selectedPlatform === "woocommerce" ? (
            <>
              {/* PRIMARY WooCommerce Read/Write Connect Card */}
              <div className="rounded-2xl border border-purple-200 dark:border-purple-900/60 p-4.5 bg-purple-50/35 dark:bg-purple-950/20 space-y-3.5 text-xs">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-200 flex items-center gap-2">
                    <ArrowLeftRight className="w-4 h-4 text-purple-600 dark:text-purple-400" />
                    <span>ধাপ ২: WooCommerce Read/Write API কানেক্ট করুন</span>
                  </h3>
                  <div className="flex items-center gap-2">
                    {syncConfig?.configured && (
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-900/60 dark:text-emerald-300">
                        Connected
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => setGuideOpen((v) => !v)}
                      className="text-[11px] font-semibold text-purple-700 dark:text-purple-300 hover:underline flex items-center gap-1 cursor-pointer"
                    >
                      <HelpCircle className="w-3.5 h-3.5" />
                      {guideOpen ? "গাইড বন্ধ করুন" : "API Key কোথায় পাবেন?"}
                    </button>
                  </div>
                </div>

                {guideOpen && (
                  <ol className="text-xs text-slate-600 dark:text-slate-400 space-y-1.5 list-decimal list-inside leading-relaxed rounded-xl bg-white/70 dark:bg-slate-900/60 border border-purple-100 dark:border-purple-900/50 p-3">
                    <li>
                      WordPress Admin ➔ <strong className="text-slate-900 dark:text-white">WooCommerce</strong> ➔{" "}
                      <strong className="text-slate-900 dark:text-white">Settings</strong> ➔{" "}
                      <strong className="text-slate-900 dark:text-white">Advanced</strong> ➔{" "}
                      <strong className="text-slate-900 dark:text-white">REST API</strong> ট্যাবে যান।
                    </li>
                    <li>
                      <strong className="text-slate-900 dark:text-white">&quot;Add key&quot;</strong> ক্লিক করে Permissions সিলেক্ট করুন{" "}
                      <span className="font-mono font-bold text-purple-700 dark:text-purple-300">Read/Write</span> এবং{" "}
                      <strong className="text-slate-900 dark:text-white">&quot;Generate API key&quot;</strong> দিন।
                    </li>
                    <li>
                      নিচে আপনার <strong>Store URL</strong>, <strong>Consumer Key</strong> ও <strong>Consumer Secret</strong> বসিয়ে{" "}
                      <strong>Save &amp; Sync</strong> চাপুন।
                    </li>
                  </ol>
                )}

                {wcSyncFeedback && (
                  <div
                    className={`p-2.5 rounded-xl border text-[11px] flex items-start gap-2 ${
                      wcSyncFeedback.type === "success"
                        ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-800 text-emerald-800 dark:text-emerald-200"
                        : "bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-800 text-rose-800 dark:text-rose-200"
                    }`}
                  >
                    {wcSyncFeedback.type === "success" ? (
                      <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    ) : (
                      <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    )}
                    <span>{wcSyncFeedback.text}</span>
                  </div>
                )}

                <div className="space-y-2.5 pt-1">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">
                      WooCommerce Store URL *
                    </label>
                    <input
                      type="text"
                      value={wcStoreUrl}
                      onChange={(e) => setWcStoreUrl(e.target.value)}
                      placeholder="https://yourstore.com"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white font-mono text-xs focus:outline-none focus:ring-2 focus:ring-purple-500/30"
                    />
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">
                        Consumer Key (ck_...) *
                      </label>
                      <input
                        type="text"
                        value={wcConsumerKey}
                        onChange={(e) => setWcConsumerKey(e.target.value)}
                        placeholder="ck_xxxxxxxxxxxxxxxx"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white font-mono text-xs focus:outline-none focus:ring-2 focus:ring-purple-500/30"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">
                        Consumer Secret (cs_...) *
                      </label>
                      <input
                        type="password"
                        value={wcConsumerSecret}
                        onChange={(e) => setWcConsumerSecret(e.target.value)}
                        placeholder="cs_xxxxxxxxxxxxxxxx"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white font-mono text-xs focus:outline-none focus:ring-2 focus:ring-purple-500/30"
                      />
                    </div>
                  </div>

                  <div className="flex items-center justify-end pt-1">
                    <button
                      type="button"
                      disabled={connectingWcPrimary || !wcFormComplete}
                      onClick={handleConnectWooCommercePrimary}
                      className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white font-bold text-xs flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer shadow-xs"
                    >
                      {connectingWcPrimary ? (
                        <>
                          <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                          <span>Saving...</span>
                        </>
                      ) : (
                        <>
                          <Save className="w-3.5 h-3.5" />
                          <span>Save &amp; Sync</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>
            </>
          ) : (
            /* Custom / Shopify / Wix: copy the URL, then verify */
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 p-4.5 bg-slate-50/50 dark:bg-slate-900/50 space-y-3.5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                  ধাপ ২: Webhook URL কপি করে আপনার সাইটে বসান
                </h3>
                <button
                  type="button"
                  onClick={() => setGuideOpen((v) => !v)}
                  className="text-[11px] font-semibold text-purple-700 dark:text-purple-300 hover:underline flex items-center gap-1 cursor-pointer"
                >
                  <HelpCircle className="w-3.5 h-3.5" />
                  {guideOpen ? "গাইড বন্ধ করুন" : "কীভাবে সেটআপ করবেন?"}
                </button>
              </div>

              {guideOpen && (
                <div className="rounded-xl bg-white/70 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 p-3">
                {/* Custom Code Specific Steps */}
                {selectedPlatform === "custom" && (
                  <ol className="text-xs text-slate-600 dark:text-slate-400 space-y-2 list-decimal list-inside leading-relaxed">
                    <li>
                      আপনার ওয়েবসাইটের Checkout / Order Confirmation ব্যাকএন্ড ফাংশনে নিচের Universal API-তে একটি HTTP POST রিকোয়েস্ট পাঠান।
                    </li>
                    <li>
                      যেকোনো ফ্রেমওয়ার্ক (Next.js, PHP, Laravel, Node.js, Python) থেকে সরাসরি ডেটা রিসিভ করা যাবে।
                    </li>
                    <li>
                      অর্ডার প্লেস হওয়ার সাথে সাথে গ্রাহকের নাম, ফোন, আইটেমের দাম ও UTM ট্র্যাকিং ট্যাগ স্বয়ংক্রিয়ভাবে ইনজেস্ট হবে।
                    </li>
                  </ol>
                )}

                {/* Shopify Specific Steps */}
                {selectedPlatform === "shopify" && (
                  <ol className="text-xs text-slate-600 dark:text-slate-400 space-y-2 list-decimal list-inside leading-relaxed">
                    <li>
                      Shopify Admin প্যানেলে যান ➔ <strong className="text-slate-900 dark:text-white">Settings</strong> (নিচে বামে) ➔{" "}
                      <strong className="text-slate-900 dark:text-white">Notifications</strong> এ ক্লিক করুন।
                    </li>
                    <li>
                      স্ক্রোল করে নিচে <strong className="text-slate-900 dark:text-white">Webhooks</strong> সেকশনে গিয়ে{" "}
                      <strong className="text-slate-900 dark:text-white">Create webhook</strong> এ ক্লিক করুন।
                    </li>
                    <li>
                      <strong>Event:</strong> নির্বাচন করুন <span className="font-mono text-emerald-600 font-semibold">Order creation</span>,{" "}
                      <strong>Format:</strong> <span className="font-mono">JSON</span>।
                    </li>
                    <li>
                      <strong>URL:</strong> নিচের কপি করা Shopify Webhook URL টি পেস্ট করে <strong>Save</strong> দিন।
                    </li>
                  </ol>
                )}

                {/* Wix Specific Steps */}
                {selectedPlatform === "wix" && (
                  <ol className="text-xs text-slate-600 dark:text-slate-400 space-y-2 list-decimal list-inside leading-relaxed">
                    <li>
                      Wix Dashboard ➔ <strong className="text-slate-900 dark:text-white">Automations</strong> ➔{" "}
                      <strong className="text-slate-900 dark:text-white">New Automation</strong> এ যান।
                    </li>
                    <li>
                      <strong>Trigger:</strong> সিলেক্ট করুন <span className="font-semibold text-amber-600">&quot;Wix Stores: Customer places an order&quot;</span>।
                    </li>
                    <li>
                      <strong>Action:</strong> সিলেক্ট করুন <span className="font-semibold text-amber-600">&quot;Connect to Webhook&quot;</span> এবং নিচের URL টি পেস্ট করুন।
                    </li>
                  </ol>
                )}
                </div>
              )}

              {/* Dedicated Delivery URL Copy Box */}
              <div>
                <label className="flex items-center justify-between gap-2 text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                  <span>আপনার Webhook URL:</span>
                  {reconnectToken && (
                    <span className="normal-case text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200">
                      Updated for Reconnect — Copy &amp; Paste
                    </span>
                  )}
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    readOnly
                    value={activeWebhookUrl}
                    className="w-full text-xs font-mono px-3.5 py-2.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-800 dark:text-slate-200 select-all focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={handleCopyUrl}
                    className="px-4 py-2.5 rounded-xl bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900 text-xs font-bold flex items-center gap-1.5 shrink-0 hover:opacity-90 transition-opacity cursor-pointer shadow-xs"
                  >
                    {copiedUrl ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-emerald-400" />
                        Copied!
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        Copy URL
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* Developer code (Custom Code only) */}
              {selectedPlatform === "custom" && (
                <div>
                  <button
                    type="button"
                    onClick={() => setCodeOpen((v) => !v)}
                    className="text-[11px] font-semibold text-blue-700 dark:text-blue-300 hover:underline flex items-center gap-1 cursor-pointer"
                  >
                    <Code className="w-3.5 h-3.5" />
                    {codeOpen ? "কোড বন্ধ করুন" : "ডেভেলপারের জন্য কোড দেখুন"}
                  </button>
                  {codeOpen && (
                    <div className="mt-2 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden bg-slate-950 text-slate-100">
                      <div className="flex items-center justify-between px-4 py-2.5 bg-slate-900/90 border-b border-slate-800">
                        <div className="flex items-center gap-1.5">
                          <Terminal className="w-3.5 h-3.5 text-slate-400" />
                          <span className="text-xs font-bold text-slate-300">কোড স্নিপেট:</span>
                        </div>
                        <div className="flex items-center gap-1">
                          {(["javascript", "php", "curl", "python"] as CodeLanguage[]).map((lang) => (
                            <button
                              key={lang}
                              type="button"
                              onClick={() => setCodeLang(lang)}
                              className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold transition-colors cursor-pointer capitalize ${
                                codeLang === lang
                                  ? "bg-blue-600 text-white"
                                  : "text-slate-400 hover:text-slate-200 hover:bg-slate-800"
                              }`}
                            >
                              {lang === "javascript" ? "Next.js / JS" : lang.toUpperCase()}
                            </button>
                          ))}
                        </div>
                      </div>
                      <div className="relative p-4 font-mono text-[11px] leading-relaxed overflow-x-auto max-h-56">
                        <button
                          type="button"
                          onClick={() => handleCopyCode(codeSnippets[codeLang])}
                          className="absolute top-3 right-3 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-[10px] font-bold flex items-center gap-1 transition-colors cursor-pointer"
                        >
                          {copiedCode ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                          <span>{copiedCode ? "Copied" : "Copy Code"}</span>
                        </button>
                        <pre>{codeSnippets[codeLang]}</pre>
                      </div>
                    </div>
                  )}
                </div>
              )}

              <div className="flex items-center justify-end pt-1">
                <button
                  type="button"
                  onClick={handleVerifyConnection}
                  disabled={verifyingConnection}
                  className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white font-bold text-xs flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer shadow-xs"
                >
                  {verifyingConnection ? (
                    <>
                      <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                      <span>Verifying...</span>
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>Verify Connection</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Live Webhook Verification Feedback Banner (always visible above footer) */}
        {verifyResult && (
          <div
            className={`px-6 py-3 border-t flex items-start justify-between gap-3 animate-in fade-in duration-200 ${
              verifyResult.verified
                ? "bg-emerald-50 dark:bg-emerald-950/50 border-emerald-200 dark:border-emerald-800/70 text-emerald-900 dark:text-emerald-200"
                : "bg-amber-50 dark:bg-amber-950/40 border-amber-200 dark:border-amber-800/70 text-amber-900 dark:text-amber-200"
            }`}
          >
            <div className="flex items-start gap-2.5 text-xs">
              {verifyResult.verified ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
              ) : (
                <AlertCircle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
              )}
              <div>
                <div className="font-bold">
                  {verifyResult.verified
                    ? "Website connected successfully!"
                    : "Waiting for Website Handshake"}
                </div>
                <p className="text-[11px] opacity-90 mt-0.5 leading-relaxed">
                  {verifyResult.message}
                </p>
              </div>
            </div>
            {verifyResult.verified && verifyResult.source_host && (
              <span className="text-[10px] font-mono font-semibold px-2 py-0.5 rounded-full bg-emerald-100 dark:bg-emerald-900/70 text-emerald-800 dark:text-emerald-200 shrink-0">
                {verifyResult.source_host}
              </span>
            )}
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 px-6 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/80">
          <p className="text-xs text-slate-500 dark:text-slate-400 flex items-center gap-1">
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
            <span>কোনো ডুপ্লিকেট অর্ডার ঢুকবে না।</span>
          </p>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleClose}
              className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
            >
              Close
            </button>
            {verifyResult?.verified ? (
              <button
                type="button"
                onClick={handleClose}
                className="px-5 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-700 text-white flex items-center gap-1.5 transition-all cursor-pointer shadow-xs"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Verified — Done</span>
              </button>
            ) : (
              <button
                type="button"
                disabled
                className="px-5 py-2 rounded-xl text-xs font-bold bg-emerald-600 text-white flex items-center gap-1.5 opacity-40 cursor-not-allowed"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Done</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// Backwards-compatible alias for existing imports
export const WooCommerceSettingsModal = StoreConnectionModal;

