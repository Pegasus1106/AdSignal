/**
 * dataLayer emission plus first-party event audit.
 *
 * Every ecommerce push goes through here so the event contract is checked and
 * each emission attempt is recorded server-side (no personal data). Nothing is
 * pushed or audited unless analytics consent is granted.
 */

import { api, type Order, type Product, type RefundResult } from "../api";
import { getConsent } from "./consent";
import { type CampaignContext, campaignFromSearch, demoSessionId, storedCampaign } from "./context";
import { type CanonicalEvent, type EcommerceItem, type EcommercePayload, validateEcommerce } from "./contract";
import { activeFaults } from "./faults";

export interface TrackerContext {
  advertiserId: string;
  apiKey: string;
  eventNames: Record<string, string>;
}

export type DeliveryStatus = "sent" | "suppressed_duplicate" | "blocked_consent" | "not_fired";

export interface EmitResult {
  status: DeliveryStatus;
  errors: string[];
  attempt?: number;
  payload?: EcommercePayload;
}

const num = (s: string | number) => Math.round(Number(s) * 100) / 100;

export function itemFromProduct(p: Product, quantity = 1): EcommerceItem {
  return { item_id: p.product_id, item_name: p.name, item_category: p.category, price: num(p.price), quantity };
}

function push(ctx: TrackerContext, event: CanonicalEvent, payload: EcommercePayload, campaign: CampaignContext): void {
  window.dataLayer = window.dataLayer || [];
  window.dataLayer.push({ ecommerce: null }); // clear previous ecommerce object (GA4 recommendation)
  window.dataLayer.push({
    event: ctx.eventNames[event] ?? event,
    ecommerce: payload,
    campaign_context: campaign,
    demo_session_id: demoSessionId(),
  });
}

async function audit(ctx: TrackerContext, event: CanonicalEvent, status: Exclude<DeliveryStatus, "not_fired">,
                     attempt: number, errors: string[], transactionId?: string): Promise<void> {
  try {
    await api("/event-audit", ctx.apiKey, {
      method: "POST",
      keepalive: true,
      body: {
        event_name: event,
        transaction_id: transactionId ?? null,
        session_id: demoSessionId(),
        attempt_number: attempt,
        delivery_status: status,
        validation_outcome: errors.length ? "invalid" : "valid",
        validation_errors: errors,
      },
    });
  } catch (e) {
    console.warn("event audit failed", e);
  }
}

/** Funnel events (view_item, add_to_cart, begin_checkout). */
export async function track(ctx: TrackerContext, event: Exclude<CanonicalEvent, "purchase">,
                            payload: EcommercePayload): Promise<EmitResult> {
  if (getConsent() !== "granted") return { status: "blocked_consent", errors: [] };
  const errors = validateEcommerce(event, payload);
  push(ctx, event, payload, storedCampaign());
  await audit(ctx, event, "sent", 1, errors, payload.transaction_id);
  return { status: "sent", errors, attempt: 1, payload };
}

// One emission per page load per transaction, independent of React re-renders.
const emittedThisPageLoad = new Map<string, Promise<EmitResult>>();

export function emitPurchase(ctx: TrackerContext, order: Order): Promise<EmitResult> {
  const existing = emittedThisPageLoad.get(order.transaction_id);
  if (existing) return existing;
  const p = doEmitPurchase(ctx, order);
  emittedThisPageLoad.set(order.transaction_id, p);
  return p;
}

async function doEmitPurchase(ctx: TrackerContext, order: Order): Promise<EmitResult> {
  // Consent is taken from the order record so it matches the ledger's measurement expectation.
  if (order.analytics_consent !== "granted" || getConsent() !== "granted") return { status: "blocked_consent", errors: [] };
  const faults = activeFaults();
  if (faults.has("missing_tag_trigger")) return { status: "not_fired", errors: [] };

  const txn = order.transaction_id;
  const guardKey = `adsignal:purchase_sent:${txn}`;
  const attemptKey = `adsignal:purchase_attempts:${txn}`;
  const attempt = Number(localStorage.getItem(attemptKey) || "0") + 1;
  localStorage.setItem(attemptKey, String(attempt));

  if (localStorage.getItem(guardKey) && !faults.has("duplicate_purchase")) {
    await audit(ctx, "purchase", "suppressed_duplicate", attempt, [], txn);
    return { status: "suppressed_duplicate", errors: [], attempt };
  }

  const payload: EcommercePayload = {
    transaction_id: faults.has("wrong_transaction_id") ? order.order_number : txn,
    value: faults.has("incorrect_revenue") ? num(order.total) : num(order.analytics_value),
    tax: num(order.tax),
    shipping: num(order.shipping),
    currency: order.currency,
    items: order.items.map((i) => ({
      item_id: i.product_id, item_name: i.name, item_category: i.category, price: num(i.unit_price), quantity: i.quantity,
    })),
  };
  if (faults.has("missing_currency")) delete payload.currency;
  if (faults.has("incorrect_revenue") && order.value_definition === "order_total") payload.value = num(order.subtotal);
  const campaign = faults.has("lost_campaign_context") ? campaignFromSearch(window.location.search) : storedCampaign();

  const errors = validateEcommerce("purchase", payload);
  push(ctx, "purchase", payload, campaign);
  localStorage.setItem(guardKey, "1");
  await audit(ctx, "purchase", "sent", attempt, errors, payload.transaction_id);
  return { status: "sent", errors, attempt, payload };
}

export async function emitRefund(ctx: TrackerContext, refund: RefundResult, order: Order): Promise<EmitResult> {
  if (order.analytics_consent !== "granted" || getConsent() !== "granted") return { status: "blocked_consent", errors: [] };
  const names = new Map(order.items.map((i) => [i.product_id, i]));
  const payload: EcommercePayload = {
    transaction_id: refund.transaction_id,
    value: num(refund.amount),
    currency: refund.currency,
    items: refund.items.map((i) => ({
      item_id: i.product_id, item_name: names.get(i.product_id)?.name ?? i.product_id,
      item_category: names.get(i.product_id)?.category, price: num(i.unit_price), quantity: i.quantity,
    })),
  };
  const errors = validateEcommerce("refund", payload);
  push(ctx, "refund", payload, storedCampaign());
  await audit(ctx, "refund", "sent", 1, errors, refund.transaction_id);
  return { status: "sent", errors, attempt: 1, payload };
}
