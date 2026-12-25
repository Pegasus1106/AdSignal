/**
 * 24 browser journeys: 3 advertisers x 8 paths covering consent granted/denied,
 * reloads, refunds, campaign entry, and browser-side fault injection.
 *
 * Assertions use three independent views of each journey:
 *   1. the dataLayer (what GTM would receive),
 *   2. the first-party event audit and ledger (via the agency API),
 *   3. the UI.
 * No GTM container or GA4 property is involved; these are delivery tests, not
 * evidence of a GA4 integration.
 */
import { expect, request, test, type APIRequestContext, type Page } from "@playwright/test";

const API = "http://127.0.0.1:8001";
const AGENCY = "e2e-agency";
const ADVERTISERS = [
  { id: "northwind_outdoor", currency: "USD", prefix: "NWO-", valueDefinition: "items_subtotal" },
  { id: "lumen_beauty", currency: "EUR", prefix: "LMB-", valueDefinition: "items_subtotal" },
  { id: "kestrel_books", currency: "GBP", prefix: "KSB-", valueDefinition: "order_total" },
] as const;

type DL = Record<string, unknown> & { event?: string; ecommerce?: Record<string, unknown> };

let agency: APIRequestContext;
test.beforeAll(async () => {
  agency = await request.newContext({ baseURL: API, extraHTTPHeaders: { "X-API-Key": AGENCY } });
});
test.afterAll(async () => agency.dispose());

async function dataLayer(page: Page, event?: string): Promise<DL[]> {
  return page.evaluate((ev) => (window.dataLayer as DL[])
    .filter((e) => e && typeof e === "object" && "event" in e && (!ev || e.event === ev))
    .map((e) => JSON.parse(JSON.stringify(e))), event);
}

async function ecommerceEvents(page: Page): Promise<string[]> {
  const names = ["view_item", "add_to_cart", "begin_checkout", "purchase", "refund"];
  return (await dataLayer(page)).map((e) => e.event as string).filter((n) => names.includes(n));
}

async function buy(page: Page, adv: string, opts: { consent: "granted" | "denied"; query?: string }): Promise<string> {
  await page.goto(`/store/${adv}${opts.query ?? ""}`);
  await page.getByTestId(opts.consent === "granted" ? "consent-accept" : "consent-decline").click();
  await page.locator('[data-testid^="product-"]').first().click();
  await page.getByTestId("add-to-cart").click();
  await expect(page.getByTestId("added")).toBeVisible();
  await page.getByTestId("cart-link").click();
  await page.getByTestId("begin-checkout").click();
  await page.getByTestId("place-order").click();
  const txn = (await page.getByTestId("transaction-id").textContent())!.trim();
  await expect(page.getByTestId("purchase-status")).not.toHaveText(/pending/);
  return txn;
}

async function detail(adv: string, txn: string) {
  const r = await agency.get(`/transactions/${txn}`, { params: { advertiser_id: adv } });
  expect(r.ok()).toBeTruthy();
  return r.json();
}

for (const adv of ADVERTISERS) {
  test.describe(adv.id, () => {
    test("consent granted, direct entry: one valid purchase", async ({ page }) => {
      const txn = await buy(page, adv.id, { consent: "granted" });
      expect(txn.startsWith(adv.prefix)).toBeTruthy();
      // Single-page app: the whole funnel shares one dataLayer until a full reload.
      expect(await ecommerceEvents(page)).toEqual(["view_item", "add_to_cart", "begin_checkout", "purchase"]);
      const [p] = await dataLayer(page, "purchase");
      const ec = p.ecommerce as Record<string, unknown>;
      expect(ec.transaction_id).toBe(txn);
      expect(ec.currency).toBe(adv.currency);
      const d = await detail(adv.id, txn);
      const expectedValue = Number(d.order.analytics_value);
      expect(ec.value).toBeCloseTo(expectedValue, 2);
      if (adv.valueDefinition === "order_total") expect(expectedValue).toBeCloseTo(Number(d.order.total), 2);
      else expect(expectedValue).toBeCloseTo(Number(d.order.subtotal), 2);
      expect(d.expectation.consent_eligible).toBe(true);
      const purchases = d.event_audit.filter((a: { event_name: string }) => a.event_name === "purchase");
      expect(purchases).toHaveLength(1);
      expect(purchases[0]).toMatchObject({ delivery_status: "sent", validation_outcome: "valid" });
    });

    test("consent denied: order recorded, nothing collected", async ({ page }) => {
      const txn = await buy(page, adv.id, { consent: "denied" });
      expect(await ecommerceEvents(page)).toEqual([]);
      await expect(page.getByTestId("purchase-status")).toContainText("blocked_consent");
      expect(await page.evaluate(() => Boolean(window.__adsignalGtmLoaded))).toBe(false);
      const d = await detail(adv.id, txn);
      expect(d.expectation.consent_eligible).toBe(false);
      expect(d.event_audit).toEqual([]);
    });

    test("confirmation reload: second purchase suppressed by guard", async ({ page }) => {
      const txn = await buy(page, adv.id, { consent: "granted" });
      await page.reload();
      await expect(page.getByTestId("purchase-status")).toContainText("suppressed_duplicate");
      expect(await ecommerceEvents(page)).toEqual([]);
      const d = await detail(adv.id, txn);
      const statuses = d.event_audit.map((a: { delivery_status: string }) => a.delivery_status);
      expect(statuses).toEqual(["sent", "suppressed_duplicate"]);
    });

    test("refund: refund event with original transaction ID", async ({ page }) => {
      const txn = await buy(page, adv.id, { consent: "granted" });
      await page.locator('[data-testid^="refund-"]').first().click();
      await expect(page.getByTestId("refund-done")).toBeVisible();
      await expect(page.getByTestId("order-status")).toHaveText(/refunded/);
      const [r] = await dataLayer(page, "refund");
      expect((r.ecommerce as Record<string, unknown>).transaction_id).toBe(txn);
      expect((r.ecommerce as Record<string, unknown>).currency).toBe(adv.currency);
      const d = await detail(adv.id, txn);
      expect(d.refunds).toHaveLength(1);
      expect(Number((r.ecommerce as Record<string, unknown>).value)).toBeCloseTo(Number(d.refunds[0].amount), 2);
    });

    test("campaign entry: UTM context preserved to purchase", async ({ page }) => {
      const utm = `?utm_source=google&utm_medium=cpc&utm_campaign=${adv.id}_brand`;
      const txn = await buy(page, adv.id, { consent: "granted", query: utm });
      expect(page.url()).not.toContain("utm_");
      const [p] = await dataLayer(page, "purchase");
      expect(p.campaign_context).toEqual({ source: "google", medium: "cpc", campaign: `${adv.id}_brand` });
      const d = await detail(adv.id, txn);
      expect(d.order.campaign).toEqual({ source: "google", medium: "cpc", campaign: `${adv.id}_brand` });
    });

    test("fault duplicate_purchase: reload re-sends purchase", async ({ page }) => {
      const txn = await buy(page, adv.id, { consent: "granted", query: "?fault=duplicate_purchase" });
      await expect(page.getByTestId("fault-banner")).toBeVisible();
      await page.reload();
      await expect(page.getByTestId("purchase-status")).toContainText("sent (attempt 2)");
      const d = await detail(adv.id, txn);
      expect(d.event_audit.map((a: { delivery_status: string }) => a.delivery_status)).toEqual(["sent", "sent"]);
    });

    test("fault missing_currency: contract violation recorded before delivery", async ({ page }) => {
      const txn = await buy(page, adv.id, { consent: "granted", query: "?fault=missing_currency" });
      await expect(page.getByTestId("purchase-status")).toContainText("missing_currency");
      const [p] = await dataLayer(page, "purchase");
      expect(p.ecommerce).not.toHaveProperty("currency");
      const d = await detail(adv.id, txn);
      expect(d.event_audit[0]).toMatchObject({ validation_outcome: "invalid", validation_errors: ["missing_currency"] });
    });

    test("fault lost_campaign_context: purchase drops landing UTM", async ({ page }) => {
      const utm = `?utm_source=newsletter&utm_medium=email&utm_campaign=dec&fault=lost_campaign_context`;
      const txn = await buy(page, adv.id, { consent: "granted", query: utm });
      const [p] = await dataLayer(page, "purchase");
      expect(p.campaign_context).toEqual({});
      const d = await detail(adv.id, txn);
      expect(d.order.campaign.source).toBe("newsletter");
    });
  });
}

test("app orders reconcile only against GA4 export rows (none loaded: all pending or excluded)", async () => {
  for (const adv of ADVERTISERS) {
    const r = await agency.post("/validation-runs", { data: { advertiser_id: adv.id, analytics_source: "ga4_export" } });
    expect(r.status()).toBe(201);
    const { summary } = await r.json();
    const states = Object.keys(summary.states).sort();
    expect(states).toEqual(["CONSENT_EXCLUDED", "PENDING_EXPORT"]);
    // Pre-delivery contract violations are still reported while the export is pending.
    expect(summary.findings_by_label.INVALID_REVENUE_EVENT).toBe(1);
  }
});

test("agency dashboard: sign in, run validation, drill into a finding", async ({ page }) => {
  await buy(page, "northwind_outdoor", { consent: "granted", query: "?fault=missing_currency" });
  await page.goto("/dashboard?source=ga4_export");
  await page.getByTestId("agency-key").fill(AGENCY);
  await page.getByTestId("agency-sign-in").click();
  await expect(page.getByText("GA4 EXPORT · demo property")).toBeVisible();
  await page.getByTestId("run-all").click();
  await expect(page.getByTestId("run-all")).toHaveText("Run validation");
  await page.getByTestId("adv-northwind_outdoor").click();
  await expect(page.getByTestId("state-PENDING_EXPORT")).toBeVisible();
  const table = page.getByTestId("findings-table");
  await expect(table).toContainText("INVALID_REVENUE_EVENT");
  await table.getByRole("link").first().click();
  await expect(page.getByText("Root-cause hypothesis")).toBeVisible();
  // Timeline shows the browser attempt with its contract error, next to the ledger record.
  await expect(page.getByText("Browser purchase attempt #1: sent")).toBeVisible();
  await expect(page.getByText("contract invalid (missing_currency)", { exact: false })).toBeVisible();
  await expect(page.getByText("Order written to ledger")).toBeVisible();
});
