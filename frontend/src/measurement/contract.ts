/**
 * Event contract from docs/measurement_plan.md.
 * Validation runs before delivery; failures are recorded in the event audit.
 */

export type CanonicalEvent = "view_item" | "add_to_cart" | "begin_checkout" | "purchase" | "refund";

export interface EcommerceItem {
  item_id: string;
  item_name: string;
  item_category?: string;
  price: number;
  quantity: number;
}

export interface EcommercePayload {
  transaction_id?: string;
  value?: number;
  tax?: number;
  shipping?: number;
  currency?: string;
  items: EcommerceItem[];
}

const ALLOWED_FIELDS = new Set(["transaction_id", "value", "tax", "shipping", "currency", "items"]);
const ALLOWED_ITEM_FIELDS = new Set(["item_id", "item_name", "item_category", "price", "quantity"]);

export function validateEcommerce(event: CanonicalEvent, p: EcommercePayload): string[] {
  const errors = new Set<string>();
  for (const k of Object.keys(p)) if (!ALLOWED_FIELDS.has(k)) errors.add("unexpected_field");
  if (!Array.isArray(p.items) || p.items.length === 0) errors.add("missing_items");
  for (const item of p.items ?? []) {
    for (const k of Object.keys(item)) if (!ALLOWED_ITEM_FIELDS.has(k)) errors.add("unexpected_item_field");
    if (!item.item_id) errors.add("missing_item_id");
    if (!(Number.isInteger(item.quantity) && item.quantity >= 1)) errors.add("invalid_item_quantity");
    if (!(typeof item.price === "number" && item.price >= 0)) errors.add("invalid_item_price");
  }
  if (p.value !== undefined) {
    if (!(typeof p.value === "number" && Number.isFinite(p.value) && p.value >= 0)) errors.add("invalid_value");
    if (!p.currency) errors.add("missing_currency");
  }
  if (p.currency !== undefined && !/^[A-Z]{3}$/.test(p.currency)) errors.add("invalid_currency");
  if (event === "purchase" || event === "refund") {
    if (!p.transaction_id) errors.add("missing_transaction_id");
  }
  if (event === "purchase" && p.value === undefined) errors.add("missing_value");
  return [...errors].sort();
}
