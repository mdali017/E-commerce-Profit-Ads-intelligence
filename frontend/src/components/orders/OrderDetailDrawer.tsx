"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  OrderDetail,
  OrderStatus,
  PaymentMethod,
  PaymentStatus,
  OrderUpdateInput,
  OrderItemCreateInput,
  CourierShipment,
} from "@/types";
import { couriersApi } from "@/lib/couriers";
import { FraudCheckBadge } from "@/components/couriers/FraudCheckBadge";
import { TrackingTimeline } from "@/components/couriers/TrackingTimeline";
import {
  X,
  CheckCircle2,
  Clock,
  Truck,
  TrendingUp,
  Tag,
  User,
  History,
  Send,
  Copy,
  Check,
  RefreshCw,
  Pencil,
  Save,
  Plus,
  Trash2,
  AlertCircle,
  ArrowLeftRight,
} from "lucide-react";

interface OrderDetailDrawerProps {
  order: OrderDetail | null;
  isOpen: boolean;
  initialEditMode?: boolean;
  onClose: () => void;
  onUpdateStatus: (orderId: string, status: OrderStatus, reason: string) => Promise<void>;
  onUpdateOrder?: (orderId: string, input: OrderUpdateInput) => Promise<OrderDetail>;
  onDeleteOrder?: (orderId: string) => Promise<void>;
  onOpenDispatch?: (order: OrderDetail) => void;
}

interface EditableItemRow {
  product_id?: string | null;
  variant_id?: string | null;
  product_name: string;
  variant_name?: string | null;
  sku: string;
  quantity: number;
  unit_price: number;
  unit_cost_price?: number | null;
  unit_packaging_cost?: number;
  unit_handling_cost?: number;
}

const ORDER_STATUS_OPTIONS: { value: OrderStatus; label: string }[] = [
  { value: "pending", label: "Pending (Awaiting Call)" },
  { value: "confirmed", label: "Confirmed" },
  { value: "processing", label: "Processing / Packing" },
  { value: "in_courier", label: "In Courier" },
  { value: "delivered", label: "Delivered" },
  { value: "on_hold", label: "On Hold" },
  { value: "cancelled", label: "Cancelled" },
  { value: "returned", label: "Returned" },
];

const PAYMENT_METHOD_OPTIONS: { value: PaymentMethod; label: string }[] = [
  { value: "cod", label: "Cash on Delivery (COD)" },
  { value: "bkash", label: "bKash" },
  { value: "nagad", label: "Nagad" },
  { value: "card", label: "Card" },
  { value: "bank_transfer", label: "Bank Transfer" },
  { value: "other", label: "Other" },
];

const PAYMENT_STATUS_OPTIONS: { value: PaymentStatus; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "partial", label: "Partial Paid" },
  { value: "paid", label: "Paid" },
  { value: "refunded", label: "Refunded" },
];

export function OrderDetailDrawer({
  order,
  isOpen,
  initialEditMode = false,
  onClose,
  onUpdateStatus,
  onUpdateOrder,
  onDeleteOrder,
  onOpenDispatch,
}: OrderDetailDrawerProps) {
  const [updating, setUpdating] = useState(false);
  const [actionReason, setActionReason] = useState("");
  const [shipment, setShipment] = useState<CourierShipment | null>(null);
  const [shipmentLoading, setShipmentLoading] = useState(false);
  const [syncingShipment, setSyncingShipment] = useState(false);
  const [copiedTracking, setCopiedTracking] = useState(false);

  // Full Edit Order Mode State
  const [isEditing, setIsEditing] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deletingOrder, setDeletingOrder] = useState(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "warning" | "error";
    title: string;
    detail?: string;
  } | null>(null);

  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [customerEmail, setCustomerEmail] = useState("");
  const [shippingAddress, setShippingAddress] = useState("");
  const [shippingCity, setShippingCity] = useState("");
  const [shippingZone, setShippingZone] = useState("");
  const [customerNotes, setCustomerNotes] = useState("");
  const [internalNotes, setInternalNotes] = useState("");
  const [shippingFee, setShippingFee] = useState("0");
  const [discountAmount, setDiscountAmount] = useState("0");
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("cod");
  const [paymentStatus, setPaymentStatus] = useState<PaymentStatus>("pending");
  const [orderStatus, setOrderStatus] = useState<OrderStatus>("pending");
  const [statusReason, setStatusReason] = useState("");
  const [editItems, setEditItems] = useState<EditableItemRow[]>([]);

  const hydrateEditForm = (target: OrderDetail) => {
    setCustomerName(target.customer_name || "");
    setCustomerPhone(target.customer_phone || "");
    setCustomerEmail(target.customer_email || "");
    setShippingAddress(target.shipping_address || "");
    setShippingCity(target.shipping_city || "");
    setShippingZone(target.shipping_zone || "");
    setCustomerNotes(target.customer_notes || "");
    setInternalNotes(target.internal_notes || "");
    setShippingFee(String(Number(target.shipping_fee || 0)));
    setDiscountAmount(String(Number(target.discount_amount || 0)));
    setPaymentMethod((target.payment_method as PaymentMethod) || "cod");
    setPaymentStatus(
      target.payment_status === "partially_paid"
        ? "partial"
        : ((target.payment_status as PaymentStatus) || "pending")
    );
    setOrderStatus((target.status as OrderStatus) || "pending");
    setStatusReason("");
    setEditItems(
      (target.items || []).map((item) => ({
        product_id: item.product_id,
        variant_id: item.variant_id,
        product_name: item.product_name,
        variant_name: item.variant_name,
        sku: item.sku || "",
        quantity: item.quantity,
        unit_price: Number(item.unit_price || 0),
        unit_cost_price: item.unit_cost_price !== null && item.unit_cost_price !== undefined ? Number(item.unit_cost_price) : null,
        unit_packaging_cost: Number(item.unit_packaging_cost || 0),
        unit_handling_cost: Number(item.unit_handling_cost || 0),
      }))
    );
  };

  useEffect(() => {
    if (!isOpen || !order?.id) {
      setShipment(null);
      setIsEditing(false);
      setConfirmDelete(false);
      setFeedback(null);
      return;
    }
    hydrateEditForm(order);
    setIsEditing(Boolean(initialEditMode));
    setConfirmDelete(false);
    setFeedback(null);

    let cancelled = false;
    setShipmentLoading(true);
    couriersApi
      .getShipmentByOrder(order.id)
      .then((res) => {
        if (!cancelled) setShipment(res);
      })
      .catch(() => {
        if (!cancelled) setShipment(null);
      })
      .finally(() => {
        if (!cancelled) setShipmentLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, order?.id, initialEditMode]);

  if (!isOpen || !order) return null;

  const handleSyncShipment = async () => {
    if (!shipment) return;
    setSyncingShipment(true);
    try {
      const updated = await couriersApi.syncShipmentStatus(shipment.id);
      setShipment(updated);
    } catch {
      // ignore sync error
    } finally {
      setSyncingShipment(false);
    }
  };

  const handleCopyTracking = (value: string) => {
    navigator.clipboard.writeText(value);
    setCopiedTracking(true);
    setTimeout(() => setCopiedTracking(false), 1800);
  };

  const handleStatusChange = async (status: OrderStatus, defaultReason: string) => {
    setUpdating(true);
    setFeedback(null);
    try {
      await onUpdateStatus(order.id, status, actionReason || defaultReason);
      setActionReason("");
    } catch (err: any) {
      setFeedback({
        type: "error",
        title: "Failed to update status",
        detail: err?.message || "Please try again.",
      });
    } finally {
      setUpdating(false);
    }
  };

  const handleItemFieldChange = (
    index: number,
    field: keyof EditableItemRow,
    value: string | number
  ) => {
    setEditItems((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, [field]: value } : row))
    );
  };

  const handleAddItemRow = () => {
    setEditItems((prev) => [
      ...prev,
      {
        product_name: "",
        sku: "",
        quantity: 1,
        unit_price: 0,
        unit_cost_price: null,
        unit_packaging_cost: 0,
        unit_handling_cost: 0,
      },
    ]);
  };

  const handleRemoveItemRow = (index: number) => {
    setEditItems((prev) => (prev.length > 1 ? prev.filter((_, idx) => idx !== index) : prev));
  };

  const previewSubtotal = editItems.reduce(
    (acc, item) => acc + Math.max(1, Number(item.quantity || 1)) * Math.max(0, Number(item.unit_price || 0)),
    0
  );
  const previewShipping = Math.max(0, Number(shippingFee || 0));
  const previewDiscount = Math.max(0, Number(discountAmount || 0));
  const previewPayable = Math.max(0, previewSubtotal - previewDiscount + previewShipping);

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onUpdateOrder) return;
    if (!customerName.trim() || !customerPhone.trim() || !shippingAddress.trim()) {
      setFeedback({
        type: "error",
        title: "Required fields missing",
        detail: "Customer Name, Phone, and Delivery Address are required.",
      });
      return;
    }
    const validItems: OrderItemCreateInput[] = editItems
      .filter((i) => i.product_name.trim() !== "")
      .map((i) => ({
        product_id: i.product_id || null,
        variant_id: i.variant_id || null,
        product_name: i.product_name.trim(),
        variant_name: i.variant_name || null,
        sku: i.sku.trim() || null,
        quantity: Math.max(1, Math.floor(Number(i.quantity || 1))),
        unit_price: Math.max(0, Number(i.unit_price || 0)),
        unit_cost_price: i.unit_cost_price ?? null,
        unit_packaging_cost: i.unit_packaging_cost ?? 0,
        unit_handling_cost: i.unit_handling_cost ?? 0,
      }));

    if (validItems.length === 0) {
      setFeedback({
        type: "error",
        title: "At least one item is required",
        detail: "Please provide a product name for at least one line item.",
      });
      return;
    }

    setSavingEdit(true);
    setFeedback(null);
    try {
      const updated = await onUpdateOrder(order.id, {
        customer_name: customerName.trim(),
        customer_phone: customerPhone.trim(),
        customer_email: customerEmail.trim() || null,
        shipping_address: shippingAddress.trim(),
        shipping_city: shippingCity.trim() || null,
        shipping_zone: shippingZone.trim() || null,
        customer_notes: customerNotes.trim() || null,
        internal_notes: internalNotes.trim() || null,
        shipping_fee: previewShipping,
        discount_amount: previewDiscount,
        payment_method: paymentMethod,
        payment_status: paymentStatus,
        status: orderStatus,
        status_reason: statusReason.trim() || undefined,
        items: validItems,
        sync_to_store: true,
      });

      hydrateEditForm(updated);
      setIsEditing(false);

      if (updated.store_sync_status === "synced") {
        setFeedback({
          type: "success",
          title: "Order updated & synced to WooCommerce!",
          detail: updated.store_sync_message || undefined,
        });
      } else if (updated.store_sync_status === "failed") {
        setFeedback({
          type: "warning",
          title: "Order saved in ProfitPulse (Store sync warning)",
          detail: updated.store_sync_message || undefined,
        });
      } else {
        setFeedback({
          type: "success",
          title: "Order updated successfully!",
          detail: "Totals, COGS, and Locked Gross Profit have been recalculated.",
        });
      }
    } catch (err: any) {
      setFeedback({
        type: "error",
        title: "Could not save order edits",
        detail: err?.message || "Please check your inputs and try again.",
      });
    } finally {
      setSavingEdit(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!onDeleteOrder) return;
    setDeletingOrder(true);
    try {
      await onDeleteOrder(order.id);
      onClose();
    } catch (err: any) {
      setFeedback({
        type: "error",
        title: "Failed to delete order",
        detail: err?.message || "Only Workspace Owner or Admin can delete orders.",
      });
      setConfirmDelete(false);
    } finally {
      setDeletingOrder(false);
    }
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case "pending":
        return "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border-amber-200 dark:border-amber-800";
      case "confirmed":
        return "bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300 border-blue-200 dark:border-blue-800";
      case "processing":
        return "bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-300 border-sky-200 dark:border-sky-800";
      case "in_courier":
        return "bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800";
      case "delivered":
        return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800";
      case "on_hold":
        return "bg-orange-100 text-orange-800 dark:bg-orange-950/60 dark:text-orange-300 border-orange-200 dark:border-orange-800";
      case "cancelled":
        return "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300 border-rose-200 dark:border-rose-800";
      case "returned":
        return "bg-purple-100 text-purple-800 dark:bg-purple-950/60 dark:text-purple-300 border-purple-200 dark:border-purple-800";
      default:
        return "bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-300";
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-hidden bg-slate-900/60 backdrop-blur-xs flex justify-end">
      <div className="relative w-full max-w-2xl bg-white dark:bg-slate-900 h-full shadow-2xl flex flex-col border-l border-slate-200 dark:border-slate-800 animate-in slide-in-from-right duration-300">
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-slate-50 dark:bg-slate-900/50 gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                {order.order_number}
              </h2>
              <span
                className={`text-xs px-2.5 py-0.5 rounded-full font-semibold border ${getStatusBadge(
                  order.status
                )}`}
              >
                {order.status.toUpperCase()}
              </span>
              {order.external_order_id && (
                <span className="text-[10px] font-mono px-2 py-0.5 rounded-md bg-purple-100 text-purple-700 dark:bg-purple-950/50 dark:text-purple-300">
                  {order.external_order_id}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Source: <span className="font-semibold uppercase">{order.source}</span> • Created at{" "}
              {new Date(order.created_at).toLocaleString()}
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {onUpdateOrder && (
              <button
                type="button"
                onClick={() => {
                  if (isEditing) {
                    hydrateEditForm(order);
                    setIsEditing(false);
                  } else {
                    hydrateEditForm(order);
                    setFeedback(null);
                    setIsEditing(true);
                  }
                }}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold flex items-center gap-1.5 transition-colors cursor-pointer ${
                  isEditing
                    ? "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-200 hover:bg-slate-300 dark:hover:bg-slate-700"
                    : "bg-blue-600 text-white hover:bg-blue-700 shadow-xs"
                }`}
              >
                <Pencil className="w-3.5 h-3.5" />
                {isEditing ? "Cancel Edit" : "Edit Order"}
              </button>
            )}
            <button
              onClick={onClose}
              className="p-2 rounded-xl text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {/* Save / Two-Way Sync Feedback Banner */}
          {feedback && (
            <div
              className={`rounded-2xl p-3.5 border flex items-start gap-2.5 text-xs ${
                feedback.type === "success"
                  ? "bg-emerald-50 dark:bg-emerald-950/35 border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-200"
                  : feedback.type === "warning"
                  ? "bg-amber-50 dark:bg-amber-950/35 border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-200"
                  : "bg-rose-50 dark:bg-rose-950/35 border-rose-200 dark:border-rose-800 text-rose-900 dark:text-rose-200"
              }`}
            >
              {feedback.type === "success" ? (
                <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5 text-emerald-600 dark:text-emerald-400" />
              ) : (
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              )}
              <div>
                <p className="font-bold">{feedback.title}</p>
                {feedback.detail && <p className="text-[11px] mt-0.5 opacity-90">{feedback.detail}</p>}
              </div>
            </div>
          )}

          {isEditing ? (
            <form id="order-edit-form" onSubmit={handleSaveEdit} className="space-y-5">
              {/* Two-Way Sync Hint for WooCommerce Orders */}
              {order.source === "woocommerce" && (
                <div className="rounded-2xl p-3 bg-purple-50 dark:bg-purple-950/30 border border-purple-200 dark:border-purple-900/50 text-[11px] text-purple-800 dark:text-purple-200 flex items-center gap-2">
                  <ArrowLeftRight className="w-4 h-4 shrink-0 text-purple-600 dark:text-purple-400" />
                  <span>
                    Edits always save in ProfitPulse immediately. If <strong>WooCommerce Two-Way Sync</strong> is enabled in Connect Store, status &amp; customer changes also push to WordPress automatically.
                  </span>
                </div>
              )}

              {/* Section 1: Customer & Shipping */}
              <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                  <User className="w-3.5 h-3.5 text-blue-500" />
                  Customer &amp; Delivery Information
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Customer Name *
                    </label>
                    <input
                      type="text"
                      required
                      value={customerName}
                      onChange={(e) => setCustomerName(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Phone Number *
                    </label>
                    <input
                      type="text"
                      required
                      value={customerPhone}
                      onChange={(e) => setCustomerPhone(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Email (Optional)
                    </label>
                    <input
                      type="email"
                      value={customerEmail}
                      onChange={(e) => setCustomerEmail(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      City / District
                    </label>
                    <input
                      type="text"
                      value={shippingCity}
                      onChange={(e) => setShippingCity(e.target.value)}
                      placeholder="e.g. Dhaka"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Full Delivery Address *
                    </label>
                    <textarea
                      rows={2}
                      required
                      value={shippingAddress}
                      onChange={(e) => setShippingAddress(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Delivery Zone
                    </label>
                    <input
                      type="text"
                      value={shippingZone}
                      onChange={(e) => setShippingZone(e.target.value)}
                      placeholder="Inside Dhaka / Outside Dhaka"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Customer Note
                    </label>
                    <input
                      type="text"
                      value={customerNotes}
                      onChange={(e) => setCustomerNotes(e.target.value)}
                      placeholder="e.g. Call before delivery"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Internal Team Notes
                    </label>
                    <input
                      type="text"
                      value={internalNotes}
                      onChange={(e) => setInternalNotes(e.target.value)}
                      placeholder="Operator verification note..."
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                    />
                  </div>
                </div>
              </div>

              {/* Section 2: Status & Payment Controls */}
              <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                  Order Status &amp; Payment
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Order Status
                    </label>
                    <select
                      value={orderStatus}
                      onChange={(e) => setOrderStatus(e.target.value as OrderStatus)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none"
                    >
                      {ORDER_STATUS_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Payment Method
                    </label>
                    <select
                      value={paymentMethod}
                      onChange={(e) => setPaymentMethod(e.target.value as PaymentMethod)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none"
                    >
                      {PAYMENT_METHOD_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                      Payment Status
                    </label>
                    <select
                      value={paymentStatus}
                      onChange={(e) => setPaymentStatus(e.target.value as PaymentStatus)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none"
                    >
                      {PAYMENT_STATUS_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {orderStatus !== order.status && (
                    <div className="sm:col-span-3">
                      <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                        Status Change Reason (Logged in Audit History)
                      </label>
                      <input
                        type="text"
                        value={statusReason}
                        onChange={(e) => setStatusReason(e.target.value)}
                        placeholder="e.g. Confirmed with customer on phone call"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none"
                      />
                    </div>
                  )}
                </div>
              </div>

              {/* Section 3: Line Items Editor */}
              <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                    Order Items ({editItems.length})
                  </h3>
                  <button
                    type="button"
                    onClick={handleAddItemRow}
                    className="px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    Add Item
                  </button>
                </div>

                <div className="space-y-2.5">
                  {editItems.map((item, idx) => (
                    <div
                      key={idx}
                      className="p-3 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 grid grid-cols-12 gap-2 items-end text-xs"
                    >
                      <div className="col-span-12 sm:col-span-5">
                        <label className="block text-[10px] text-slate-400 mb-0.5">
                          Product Name *
                        </label>
                        <input
                          type="text"
                          required
                          value={item.product_name}
                          onChange={(e) => handleItemFieldChange(idx, "product_name", e.target.value)}
                          placeholder="Product title"
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                        />
                      </div>
                      <div className="col-span-5 sm:col-span-2">
                        <label className="block text-[10px] text-slate-400 mb-0.5">SKU</label>
                        <input
                          type="text"
                          value={item.sku}
                          onChange={(e) => handleItemFieldChange(idx, "sku", e.target.value)}
                          placeholder="SKU"
                          className="w-full px-2 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white font-mono text-[11px]"
                        />
                      </div>
                      <div className="col-span-3 sm:col-span-2">
                        <label className="block text-[10px] text-slate-400 mb-0.5">Qty</label>
                        <input
                          type="number"
                          min={1}
                          value={item.quantity}
                          onChange={(e) =>
                            handleItemFieldChange(idx, "quantity", Math.max(1, Number(e.target.value || 1)))
                          }
                          className="w-full px-2 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                        />
                      </div>
                      <div className="col-span-3 sm:col-span-2">
                        <label className="block text-[10px] text-slate-400 mb-0.5">Price (৳)</label>
                        <input
                          type="number"
                          min={0}
                          step="0.01"
                          value={item.unit_price}
                          onChange={(e) =>
                            handleItemFieldChange(idx, "unit_price", Math.max(0, Number(e.target.value || 0)))
                          }
                          className="w-full px-2 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                        />
                      </div>
                      <div className="col-span-1 flex justify-end">
                        <button
                          type="button"
                          disabled={editItems.length <= 1}
                          onClick={() => handleRemoveItemRow(idx)}
                          title="Remove item"
                          className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 disabled:opacity-30 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Section 4: Delivery Fee, Discount & Live Total Preview */}
              <div className="bg-slate-900 text-white rounded-2xl p-4 space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">
                      Delivery Fee (৳)
                    </label>
                    <input
                      type="number"
                      min={0}
                      step="1"
                      value={shippingFee}
                      onChange={(e) => setShippingFee(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl bg-slate-800 border border-slate-700 text-white focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">
                      Discount Amount (৳)
                    </label>
                    <input
                      type="number"
                      min={0}
                      step="1"
                      value={discountAmount}
                      onChange={(e) => setDiscountAmount(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl bg-slate-800 border border-slate-700 text-white focus:outline-none focus:border-blue-500"
                    />
                  </div>
                </div>
                <div className="pt-2.5 border-t border-slate-800 flex items-center justify-between">
                  <div className="text-slate-300">
                    Subtotal: <span className="font-bold">৳{previewSubtotal.toFixed(0)}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 mr-2">New Payable:</span>
                    <span className="text-lg font-extrabold text-blue-400">
                      ৳{previewPayable.toFixed(0)}
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => {
                    hydrateEditForm(order);
                    setIsEditing(false);
                  }}
                  className="px-4 py-2 rounded-xl text-xs font-bold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="px-5 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-700 text-white flex items-center gap-1.5 shadow-sm disabled:opacity-50 cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5" />
                  {savingEdit ? "Saving Changes..." : "Save Order Changes"}
                </button>
              </div>
            </form>
          ) : (
            <>
              {/* Quick Confirmation Action Bar for Operators */}
              {order.status === "pending" && (
                <div className="bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900/50 rounded-2xl p-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-bold text-amber-800 dark:text-amber-300 flex items-center gap-1.5">
                      <Clock className="w-4 h-4 text-amber-600 dark:text-amber-400" />
                      Order Needs Phone Confirmation
                    </span>
                    <span className="text-[11px] text-amber-700 dark:text-amber-400">
                      Call Customer:{" "}
                      <a
                        href={`tel:${order.customer_phone}`}
                        className="font-bold underline text-blue-600 dark:text-blue-400"
                      >
                        {order.customer_phone}
                      </a>
                    </span>
                  </div>
                  <p className="text-xs text-amber-700/80 dark:text-amber-400/80 mb-3">
                    Verify customer address and product selection before booking delivery courier.
                  </p>
                  <div className="flex items-center gap-2">
                    <button
                      disabled={updating}
                      onClick={() => handleStatusChange("confirmed", "Verified & confirmed via phone call")}
                      className="px-4 py-2 text-xs font-bold rounded-xl bg-blue-600 hover:bg-blue-700 text-white transition-all shadow-xs flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Confirm Order (Phone Verified)
                    </button>
                    <button
                      disabled={updating}
                      onClick={() => handleStatusChange("cancelled", "Customer requested cancellation on phone call")}
                      className="px-3 py-2 text-xs font-semibold rounded-xl border border-rose-300 text-rose-600 dark:border-rose-900/60 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 transition-colors disabled:opacity-50 cursor-pointer"
                    >
                      Cancel Order
                    </button>
                  </div>
                </div>
              )}

              {/* Customer & Shipping Summary */}
              <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200/80 dark:border-slate-800 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                  <User className="w-3.5 h-3.5 text-blue-500" />
                  Customer Details
                </h3>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <span className="text-slate-400 block text-[11px]">Customer Name:</span>
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {order.customer_name}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[11px]">Phone:</span>
                    <a
                      href={`tel:${order.customer_phone}`}
                      className="font-bold text-blue-600 dark:text-blue-400 underline"
                    >
                      {order.customer_phone}
                    </a>
                  </div>
                  <div className="col-span-2">
                    <span className="text-slate-400 block text-[11px]">Delivery Address:</span>
                    <span className="text-slate-700 dark:text-slate-300">
                      {order.shipping_address}{" "}
                      {order.shipping_city ? `(${order.shipping_city})` : ""}
                      {order.shipping_zone ? ` • ${order.shipping_zone}` : ""}
                    </span>
                  </div>
                  {order.internal_notes && (
                    <div className="col-span-2">
                      <span className="text-slate-400 block text-[11px]">Internal Notes:</span>
                      <span className="text-slate-600 dark:text-slate-300 italic">
                        {order.internal_notes}
                      </span>
                    </div>
                  )}
                </div>

                {order.customer_phone && (
                  <div className="pt-2 border-t border-slate-200/70 dark:border-slate-700/60">
                    <FraudCheckBadge phone={order.customer_phone} />
                  </div>
                )}
              </div>

              {/* Courier Shipment & Live Tracking */}
              <div className="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                    <Truck className="w-3.5 h-3.5 text-indigo-500" />
                    Courier &amp; Live Tracking
                  </h3>
                  {shipment && (
                    <div className="flex items-center gap-2">
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                        {shipment.provider}
                      </span>
                      <Link
                        href="/couriers"
                        className="text-[11px] font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                      >
                        Open Dashboard
                      </Link>
                    </div>
                  )}
                </div>

                {shipmentLoading ? (
                  <div className="text-xs text-slate-400 py-2">Loading courier status...</div>
                ) : shipment ? (
                  <div className="space-y-3">
                    <div className="grid grid-cols-2 gap-2.5 text-xs bg-slate-50 dark:bg-slate-800/50 rounded-xl p-3 border border-slate-200/70 dark:border-slate-800">
                      <div>
                        <span className="text-[10px] text-slate-400 block">Consignment ID</span>
                        <div className="flex items-center gap-1 font-mono font-bold text-slate-900 dark:text-white">
                          <span className="truncate">{shipment.consignment_id}</span>
                          <button
                            type="button"
                            onClick={() => handleCopyTracking(shipment.consignment_id)}
                            className="text-slate-400 hover:text-indigo-500 shrink-0"
                            title="Copy Consignment ID"
                          >
                            {copiedTracking ? (
                              <Check className="w-3 h-3 text-emerald-500" />
                            ) : (
                              <Copy className="w-3 h-3" />
                            )}
                          </button>
                        </div>
                      </div>
                      <div>
                        <span className="text-[10px] text-slate-400 block">COD &amp; Settlement</span>
                        <div className="font-bold text-slate-900 dark:text-white">
                          ৳{Number(shipment.cod_amount || 0).toLocaleString()}{" "}
                          <span
                            className={`ml-1 text-[10px] px-1.5 py-0.5 rounded ${
                              shipment.is_settled
                                ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300"
                                : "bg-amber-100 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300"
                            }`}
                          >
                            {shipment.is_settled ? "Settled" : "Unsettled"}
                          </span>
                        </div>
                      </div>
                    </div>

                    <TrackingTimeline
                      status={shipment.status}
                      events={shipment.tracking_events}
                      compact
                      onSync={handleSyncShipment}
                      syncing={syncingShipment}
                    />

                    {(shipment.status === "returned" || shipment.status === "cancelled") &&
                      onOpenDispatch && (
                        <button
                          type="button"
                          onClick={() => onOpenDispatch(order)}
                          className="w-full py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold flex items-center justify-center gap-1.5 transition-colors"
                        >
                          <RefreshCw className="w-3.5 h-3.5" />
                          Re-dispatch with Another Courier
                        </button>
                      )}
                  </div>
                ) : (
                  <div className="flex items-center justify-between gap-3 py-1">
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {order.status === "confirmed"
                        ? "Order is confirmed and ready for Steadfast, Pathao, or eCourier booking."
                        : "No courier consignment linked to this order yet."}
                    </p>
                    {order.status === "confirmed" && onOpenDispatch && (
                      <button
                        type="button"
                        onClick={() => onOpenDispatch(order)}
                        className="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold inline-flex items-center gap-1.5 shrink-0 transition-colors cursor-pointer"
                      >
                        <Send className="w-3.5 h-3.5" />
                        Dispatch Courier
                      </button>
                    )}
                  </div>
                )}
              </div>

              {/* Line Items & COGS Breakdown */}
              <div>
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2.5">
                  Purchased Items ({order.items?.length || 0})
                </h3>
                <div className="border border-slate-200 dark:border-slate-800 rounded-2xl overflow-hidden divide-y divide-slate-200 dark:divide-slate-800">
                  {order.items?.map((item) => (
                    <div key={item.id} className="p-3 bg-white dark:bg-slate-900 text-xs">
                      <div className="flex items-start justify-between">
                        <div>
                          <div className="font-bold text-slate-900 dark:text-white">
                            {item.product_name}
                            {item.variant_name && (
                              <span className="ml-1 text-slate-500 text-[11px]">
                                ({item.variant_name})
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-400 mt-0.5">
                            SKU: {item.sku || "N/A"} • Qty: {item.quantity} × ৳{item.unit_price}
                          </div>
                        </div>
                        <div className="text-right">
                          <span className="font-extrabold text-slate-900 dark:text-white">
                            ৳{Number(item.total_price).toFixed(0)}
                          </span>
                        </div>
                      </div>

                      {/* COGS Snapshot Row */}
                      <div className="mt-2 pt-2 border-t border-dashed border-slate-100 dark:border-slate-800 flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400">
                        <span>
                          Catalog Snapshot COGS:{" "}
                          <span className="font-semibold text-slate-700 dark:text-slate-300">
                            ৳{item.unit_cost_price !== null ? item.unit_cost_price : "0 (missing)"}
                          </span>{" "}
                          + Packaging: ৳{item.unit_packaging_cost} + Handling: ৳{item.unit_handling_cost}
                        </span>
                        <span className="font-semibold text-slate-600 dark:text-slate-300">
                          Total Cost: ৳{Number(item.total_cost || 0).toFixed(0)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Financial Breakdown & Locked Profit Box */}
              <div className="bg-slate-900 text-white rounded-2xl p-4.5 space-y-3">
                <div className="flex items-center justify-between text-xs text-slate-300">
                  <span>Subtotal:</span>
                  <span>৳{Number(order.subtotal).toFixed(0)}</span>
                </div>
                <div className="flex items-center justify-between text-xs text-slate-300">
                  <span>Delivery Fee:</span>
                  <span>৳{Number(order.shipping_fee).toFixed(0)}</span>
                </div>
                {Number(order.discount_amount) > 0 && (
                  <div className="flex items-center justify-between text-xs text-rose-300">
                    <span>Discount Applied:</span>
                    <span>-৳{Number(order.discount_amount).toFixed(0)}</span>
                  </div>
                )}
                <div className="pt-2 border-t border-slate-800 flex items-center justify-between">
                  <span className="font-bold text-slate-200 text-sm">Customer Payable:</span>
                  <span className="text-xl font-extrabold text-blue-400">
                    ৳{Number(order.total_amount).toFixed(0)}
                  </span>
                </div>

                <div className="pt-3 border-t border-slate-800 grid grid-cols-2 gap-2 text-xs">
                  <div className="bg-slate-800/80 rounded-xl p-3">
                    <span className="text-[11px] text-slate-400 block">Total Catalog COGS:</span>
                    <span className="text-base font-bold text-slate-200">
                      ৳{Number(order.total_cogs).toFixed(0)}
                    </span>
                  </div>
                  <div className="bg-slate-800/80 rounded-xl p-3">
                    <span className="text-[11px] text-emerald-400 block font-semibold flex items-center gap-1">
                      <TrendingUp className="w-3.5 h-3.5" />
                      Locked Gross Profit:
                    </span>
                    <span className="text-base font-black text-emerald-400">
                      ৳{Number(order.gross_profit).toFixed(0)}
                    </span>
                  </div>
                </div>
              </div>

              {/* Marketing Attribution (UTM & Ads) */}
              {order.attribution && (
                <div className="bg-slate-50 dark:bg-slate-800/40 rounded-2xl p-4 border border-slate-200/80 dark:border-slate-800 space-y-2 text-xs">
                  <h3 className="font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 text-[11px] flex items-center gap-1.5">
                    <Tag className="w-3.5 h-3.5 text-blue-500" />
                    Marketing Attribution
                  </h3>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <span className="text-slate-400 text-[11px]">UTM Source:</span>
                      <span className="block font-semibold text-slate-800 dark:text-slate-200">
                        {order.attribution.utm_source || "N/A"}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400 text-[11px]">UTM Campaign:</span>
                      <span className="block font-semibold text-slate-800 dark:text-slate-200">
                        {order.attribution.utm_campaign || "N/A"}
                      </span>
                    </div>
                    {order.attribution.fbclid && (
                      <div className="col-span-2">
                        <span className="text-slate-400 text-[11px]">FB Click ID (fbclid):</span>
                        <span className="block font-mono text-[10px] truncate text-slate-600 dark:text-slate-400">
                          {order.attribution.fbclid}
                        </span>
                      </div>
                    )}
                    <div>
                      <span className="text-slate-400 text-[11px]">Attribution Confidence:</span>
                      <span className="block font-semibold text-blue-600 dark:text-blue-400">
                        {order.attribution.attribution_confidence}
                      </span>
                    </div>
                  </div>
                </div>
              )}

              {/* Order Lifecycle Transition History Audit Log */}
              <div>
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2 flex items-center gap-1.5">
                  <History className="w-3.5 h-3.5 text-blue-500" />
                  Audit Log &amp; Lifecycle History
                </h3>
                <div className="space-y-2">
                  {order.status_history?.map((log) => (
                    <div
                      key={log.id}
                      className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200 dark:border-slate-800 text-xs flex items-center justify-between"
                    >
                      <div>
                        <div className="font-semibold text-slate-800 dark:text-slate-200">
                          {log.from_status ? `${log.from_status.toUpperCase()} ➔ ` : ""}
                          <span className="text-blue-600 dark:text-blue-400">
                            {log.to_status.toUpperCase()}
                          </span>
                        </div>
                        {log.reason && (
                          <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                            &quot;{log.reason}&quot;
                          </div>
                        )}
                      </div>
                      <span className="text-[10px] text-slate-400">
                        {new Date(log.created_at).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>

        {/* Footer Actions */}
        <div className="p-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/80 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {onDeleteOrder && !isEditing && (
              confirmDelete ? (
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={deletingOrder}
                    onClick={handleConfirmDelete}
                    className="px-3 py-1.5 rounded-xl text-xs font-bold bg-rose-600 hover:bg-rose-700 text-white disabled:opacity-50 cursor-pointer"
                  >
                    {deletingOrder ? "Deleting..." : "Confirm Delete"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(false)}
                    className="px-2.5 py-1.5 rounded-xl text-xs font-semibold text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-800 cursor-pointer"
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  className="px-3 py-1.5 rounded-xl text-xs font-semibold text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 flex items-center gap-1.5 transition-colors cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Delete Order
                </button>
              )
            )}
            <div className="hidden sm:block text-xs text-slate-500">
              Payment: <span className="font-semibold uppercase">{order.payment_method}</span> (
              {order.payment_status})
            </div>
          </div>
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-xl text-xs font-bold text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-800 transition-colors cursor-pointer"
          >
            Close Details
          </button>
        </div>
      </div>
    </div>
  );
}
