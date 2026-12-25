import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, storefrontKey, type StorefrontCatalog } from "../api";
import type { TrackerContext } from "../measurement/tracker";

export interface CartLine {
  product_id: string;
  quantity: number;
}

interface StoreValue {
  catalog: StorefrontCatalog;
  apiKey: string;
  tracker: TrackerContext;
  cart: CartLine[];
  setCart: (lines: CartLine[]) => void;
}

const Ctx = createContext<StoreValue | null>(null);

export function useStore(): StoreValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useStore outside StoreProvider");
  return v;
}

const cartKey = (adv: string) => `adsignal:cart:${adv}`;

export function StoreProvider({ advertiserId, children }: { advertiserId: string; children: ReactNode }) {
  const apiKey = storefrontKey(advertiserId);
  const [catalog, setCatalog] = useState<StorefrontCatalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cart, setCartState] = useState<CartLine[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(cartKey(advertiserId)) || "[]") as CartLine[];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    if (!apiKey) return;
    api<StorefrontCatalog>("/storefront/catalog", apiKey).then(setCatalog).catch((e: Error) => setError(e.message));
  }, [apiKey]);

  const value = useMemo<StoreValue | null>(() => {
    if (!catalog || !apiKey) return null;
    return {
      catalog,
      apiKey,
      tracker: { advertiserId, apiKey, eventNames: catalog.event_names },
      cart,
      setCart: (lines) => {
        localStorage.setItem(cartKey(advertiserId), JSON.stringify(lines));
        setCartState(lines);
      },
    };
  }, [catalog, apiKey, advertiserId, cart]);

  if (!apiKey) return <p className="error">No storefront key configured for “{advertiserId}”. Run scripts/generate_dev_keys.py.</p>;
  if (error) return <p className="error">Could not load storefront: {error}</p>;
  if (!value) return <p>Loading…</p>;
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function formatMoney(amount: string | number, currency: string): string {
  return new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(amount));
}
