import { describe, expect, it } from "vitest";
import { campaignFromSearch } from "./context";
import { validateEcommerce } from "./contract";

const item = { item_id: "NWO-TENT-2P", item_name: "Tent", price: 189, quantity: 1 };

describe("validateEcommerce", () => {
  it("accepts a complete purchase", () => {
    expect(validateEcommerce("purchase", {
      transaction_id: "NWO-1", value: 189, tax: 15.12, shipping: 0, currency: "USD", items: [item],
    })).toEqual([]);
  });

  it("flags missing currency when value is set", () => {
    expect(validateEcommerce("purchase", { transaction_id: "NWO-1", value: 189, items: [item] }))
      .toEqual(["missing_currency"]);
  });

  it("requires transaction_id and value on purchase", () => {
    expect(validateEcommerce("purchase", { currency: "USD", items: [item] }))
      .toEqual(["missing_transaction_id", "missing_value"]);
  });

  it("rejects unexpected fields such as personal data", () => {
    const p = { transaction_id: "NWO-1", value: 1, currency: "USD", items: [item], email: "x@example.com" };
    expect(validateEcommerce("purchase", p as never)).toContain("unexpected_field");
  });

  it("validates item shape", () => {
    expect(validateEcommerce("add_to_cart", { items: [{ ...item, quantity: 0 }] })).toEqual(["invalid_item_quantity"]);
    expect(validateEcommerce("view_item", { items: [] })).toEqual(["missing_items"]);
  });
});

describe("campaignFromSearch", () => {
  it("reads and sanitizes UTM parameters", () => {
    expect(campaignFromSearch("?utm_source=google&utm_medium=cpc&utm_campaign=<b>brand</b>"))
      .toEqual({ source: "google", medium: "cpc", campaign: "bbrand/b" });
  });
  it("returns empty for direct traffic", () => {
    expect(campaignFromSearch("")).toEqual({});
  });
});
