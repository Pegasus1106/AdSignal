import type { CampaignContext } from "./measurement/context";

export const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "http://127.0.0.1:8000").replace(/\/$/, "");

export function storefrontKey(advertiserId: string): string | undefined {
  try {
    const map = JSON.parse((import.meta.env.VITE_STOREFRONT_KEYS as string | undefined) || "{}") as Record<string, string>;
    return map[advertiserId];
  } catch {
    return undefined;
  }
}

export function configuredAdvertisers(): string[] {
  try {
    return Object.keys(JSON.parse((import.meta.env.VITE_STOREFRONT_KEYS as string | undefined) || "{}"));
  } catch {
    return [];
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, key: string, init: { method?: string; body?: unknown; keepalive?: boolean } = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: init.method ?? "GET",
    headers: { "X-API-Key": key, ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    keepalive: init.keepalive,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export interface Product {
  product_id: string;
  name: string;
  category: string;
  price: string;
  description?: string | null;
}

export interface Pricing {
  tax_rate: string;
  shipping_flat: string;
  free_shipping_over: string | null;
}

export interface StorefrontCatalog {
  advertiser_id: string;
  name: string;
  currency: string;
  brand: { tagline: string | null; accent_color: string };
  pricing: Pricing;
  value_definition: "items_subtotal" | "order_total";
  event_names: Record<string, string>;
  catalog: Product[];
}

export interface OrderLine {
  product_id: string;
  name: string;
  category: string;
  quantity: number;
  unit_price: string;
  refunded_quantity: number;
}

export interface Order {
  transaction_id: string;
  order_number: string;
  advertiser_id: string;
  created_at: string;
  status: string;
  currency: string;
  subtotal: string;
  tax: string;
  shipping: string;
  total: string;
  analytics_value: string;
  value_definition: string;
  items: OrderLine[];
  analytics_consent: "granted" | "denied";
  campaign: CampaignContext;
}

export interface RefundResult {
  refund_id: string;
  transaction_id: string;
  amount: string;
  currency: string;
  items: { product_id: string; quantity: number; unit_price: string }[];
  order_status: string;
}
