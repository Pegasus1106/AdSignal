/**
 * Browser-side fault injection for testing the diagnostic engine.
 * Enabled only in dev builds (or with VITE_ENABLE_FAULTS=1). Activate with
 * ?fault=duplicate_purchase,missing_currency on any storefront URL.
 * The active faults are never sent to the backend; the detector must infer them.
 */

export const BROWSER_FAULTS = [
  "duplicate_purchase",
  "missing_currency",
  "wrong_transaction_id",
  "missing_tag_trigger",
  "lost_campaign_context",
  "incorrect_revenue",
] as const;
export type BrowserFault = (typeof BROWSER_FAULTS)[number];

const KEY = "adsignal:faults";

export function faultsEnabled(): boolean {
  return Boolean(import.meta.env.DEV) || import.meta.env.VITE_ENABLE_FAULTS === "1";
}

export function captureFaults(search: string = window.location.search): void {
  if (!faultsEnabled()) return;
  const raw = new URLSearchParams(search).get("fault");
  if (raw === null) return;
  const valid = raw.split(",").map((s) => s.trim()).filter((s): s is BrowserFault =>
    (BROWSER_FAULTS as readonly string[]).includes(s));
  if (valid.length) sessionStorage.setItem(KEY, JSON.stringify(valid));
  else sessionStorage.removeItem(KEY);
}

export function activeFaults(): Set<BrowserFault> {
  if (!faultsEnabled()) return new Set();
  try {
    return new Set(JSON.parse(sessionStorage.getItem(KEY) || "[]") as BrowserFault[]);
  } catch {
    return new Set();
  }
}
