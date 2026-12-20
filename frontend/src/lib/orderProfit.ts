import { Order } from "@/types";

/** Profit on the goods of one order, before courier and ad costs.
 *  `null` when there is none to show: nothing was sold, or it is not known what the customer kept. */
export function orderProfit(order: Order): number | null {
  if (order.status === "cancelled" || order.status === "returned") return null;
  if (!order.is_partial_delivery) return Number(order.gross_profit);
  if (order.realized_amount == null || order.realized_cogs == null) return null;
  return (
    Number(order.realized_amount) -
    Number(order.realized_cogs) -
    Number(order.total_packaging_cost) -
    Number(order.total_handling_cost)
  );
}
