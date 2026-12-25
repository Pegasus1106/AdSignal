import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Link, Outlet, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Order, type RefundResult, type StorefrontCatalog } from "../api";
import { ConsentBanner, useConsent } from "../components/ConsentBanner";
import { ProductArt } from "../components/ProductArt";
import { getConsent } from "../measurement/consent";
import { demoSessionId, storedCampaign } from "../measurement/context";
import { activeFaults } from "../measurement/faults";
import { emitPurchase, emitRefund, itemFromProduct, track, type EmitResult } from "../measurement/tracker";
import { formatMoney, StoreProvider, useStore } from "./StoreContext";

export function StoreLayout() {
  const { advertiserId = "" } = useParams();
  return (
    <StoreProvider advertiserId={advertiserId}>
      <StoreChrome />
    </StoreProvider>
  );
}

function StoreChrome() {
  const { catalog, cart } = useStore();
  const faults = [...activeFaults()];
  const count = cart.reduce((n, l) => n + l.quantity, 0);
  const base = `/store/${catalog.advertiser_id}`;
  const brandName = catalog.name.replace(/\s*\(fictional\)\s*$/i, "");
  return (
    <div className="store" style={{ "--brand": catalog.brand.accent_color } as CSSProperties}>
      <div className="synthetic-banner">Demo storefront · fictional advertiser · synthetic customers and orders</div>
      {faults.length > 0 && (
        <div className="fault-banner" data-testid="fault-banner">Fault injection active: {faults.join(", ")}</div>
      )}
      <header className="store-header">
        <Link to={base} className="store-brand">
          <span className="store-logo" aria-hidden="true">{brandName.charAt(0)}</span>
          <span>
            <span className="store-name">{brandName}</span>
            {catalog.brand.tagline && <span className="store-tagline">{catalog.brand.tagline}</span>}
          </span>
        </Link>
        <nav className="store-nav">
          <Link to={base}>Shop</Link>
          <Link to={`${base}/cart`} className="cart-pill" data-testid="cart-link">
            Cart ({count})
          </Link>
        </nav>
      </header>
      <main className="store-main">
        <Outlet />
      </main>
      <footer className="store-footer">
        <span>© 2026 {brandName}{brandName.endsWith(".") ? "" : "."} A fictional brand for the AdSignal demo.</span>
        <span>{freeShippingNote(catalog)}</span>
        <Link to="/">All demo stores</Link>
      </footer>
      <ConsentBanner />
    </div>
  );
}

function freeShippingNote(c: StorefrontCatalog): string {
  const over = c.pricing.free_shipping_over;
  return over ? `Free shipping on orders over ${formatMoney(over, c.currency)}` : `Flat shipping ${formatMoney(c.pricing.shipping_flat, c.currency)}`;
}

export function CatalogPage() {
  const { catalog } = useStore();
  const categories = [...new Set(catalog.catalog.map((p) => p.category))];
  const [filter, setFilter] = useState<string | null>(null);
  const products = catalog.catalog.filter((p) => !filter || p.category === filter);
  return (
    <section>
      <div className="store-hero">
        <h1>{catalog.brand.tagline ?? "Shop"}</h1>
        <p className="muted">{freeShippingNote(catalog)}. Prices in {catalog.currency}.</p>
      </div>
      <div className="chips" role="group" aria-label="Filter by category">
        <button className={`chip ${filter === null ? "active" : ""}`} onClick={() => setFilter(null)}>All</button>
        {categories.map((c) => (
          <button key={c} className={`chip ${filter === c ? "active" : ""}`} onClick={() => setFilter(c)}>{c}</button>
        ))}
      </div>
      <div className="product-grid">
        {products.map((p) => (
          <Link key={p.product_id} to={`/store/${catalog.advertiser_id}/product/${p.product_id}`} className="product-card"
                data-testid={`product-${p.product_id}`}>
            <ProductArt category={p.category} name={p.name} color={catalog.brand.accent_color} />
            <div className="product-card-body">
              <div className="eyebrow">{p.category}</div>
              <h3>{p.name}</h3>
              <div className="price">{formatMoney(p.price, catalog.currency)}</div>
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}

export function ProductPage() {
  const { productId = "" } = useParams();
  const { catalog, tracker, cart, setCart } = useStore();
  const consent = useConsent();
  const product = catalog.catalog.find((p) => p.product_id === productId);
  const sentFor = useRef<string | null>(null);
  const [added, setAdded] = useState(false);

  useEffect(() => {
    // Fire once per product view; re-fires if consent is granted while on the page.
    if (!product || consent !== "granted" || sentFor.current === product.product_id) return;
    sentFor.current = product.product_id;
    void track(tracker, "view_item", { value: Number(product.price), currency: catalog.currency, items: [itemFromProduct(product)] });
  }, [product, consent, tracker, catalog.currency]);

  if (!product) return <p>Product not found.</p>;
  const inCart = cart.find((l) => l.product_id === product.product_id)?.quantity ?? 0;
  const add = () => {
    setCart(inCart
      ? cart.map((l) => (l.product_id === product.product_id ? { ...l, quantity: Math.min(20, l.quantity + 1) } : l))
      : [...cart, { product_id: product.product_id, quantity: 1 }]);
    setAdded(true);
    void track(tracker, "add_to_cart", { value: Number(product.price), currency: catalog.currency, items: [itemFromProduct(product)] });
  };
  return (
    <section>
      <nav className="breadcrumb">
        <Link to={`/store/${catalog.advertiser_id}`}>Shop</Link> / <span>{product.category}</span>
      </nav>
      <div className="product-detail">
        <ProductArt category={product.category} name={product.name} color={catalog.brand.accent_color} size="lg" />
        <div>
          <div className="eyebrow">{product.category}</div>
          <h1>{product.name}</h1>
          <p className="price big">{formatMoney(product.price, catalog.currency)}</p>
          {product.description && <p className="description">{product.description}</p>}
          <div className="row">
            <button className="primary" onClick={add} data-testid="add-to-cart">Add to cart</button>
            {added && <span className="ok" data-testid="added">Added. {inCart} in cart.</span>}
          </div>
          <ul className="perks">
            <li>{freeShippingNote(catalog)}</li>
            <li>30-day returns (demo refund flow on the order page)</li>
            <li>SKU <code>{product.product_id}</code></li>
          </ul>
        </div>
      </div>
    </section>
  );
}

function cartTotals(lines: { product_id: string; quantity: number }[], catalog: StorefrontCatalog) {
  const rows = lines.flatMap((l) => {
    const p = catalog.catalog.find((x) => x.product_id === l.product_id);
    return p ? [{ product: p, quantity: l.quantity }] : [];
  });
  const round = (n: number) => Math.round(n * 100) / 100;
  const subtotal = round(rows.reduce((s, r) => s + Number(r.product.price) * r.quantity, 0));
  // Display estimate only; the server prices the order and is the source of truth.
  const tax = round(subtotal * Number(catalog.pricing.tax_rate));
  const over = catalog.pricing.free_shipping_over;
  const shipping = rows.length === 0 || (over !== null && subtotal >= Number(over)) ? 0 : Number(catalog.pricing.shipping_flat);
  return { rows, subtotal, tax, shipping, total: round(subtotal + tax + shipping) };
}

function Summary({ t, currency, label }: { t: ReturnType<typeof cartTotals>; currency: string; label: string }) {
  return (
    <aside className="summary">
      <h3>{label}</h3>
      <dl>
        <dt>Items</dt><dd>{formatMoney(t.subtotal, currency)}</dd>
        <dt>Tax (est.)</dt><dd>{formatMoney(t.tax, currency)}</dd>
        <dt>Shipping</dt><dd>{t.shipping === 0 ? "Free" : formatMoney(t.shipping, currency)}</dd>
        <dt className="total">Total (est.)</dt><dd className="total">{formatMoney(t.total, currency)}</dd>
      </dl>
    </aside>
  );
}

export function CartPage() {
  const { catalog, cart, setCart, tracker } = useStore();
  const navigate = useNavigate();
  const t = cartTotals(cart, catalog);
  const checkout = async () => {
    await track(tracker, "begin_checkout", {
      value: t.subtotal, currency: catalog.currency, items: t.rows.map((r) => itemFromProduct(r.product, r.quantity)),
    });
    navigate(`/store/${catalog.advertiser_id}/checkout`);
  };
  if (!t.rows.length) {
    return (
      <section className="empty">
        <h1>Your cart is empty</h1>
        <Link to={`/store/${catalog.advertiser_id}`} className="button-link">Continue shopping</Link>
      </section>
    );
  }
  return (
    <section>
      <h1>Cart</h1>
      <div className="two-pane">
        <div className="lines">
          {t.rows.map((r) => (
            <div key={r.product.product_id} className="line">
              <ProductArt category={r.product.category} name={r.product.name} color={catalog.brand.accent_color} size="sm" />
              <div className="line-main">
                <strong>{r.product.name}</strong>
                <span className="muted">{formatMoney(r.product.price, catalog.currency)} each</span>
              </div>
              <input type="number" min={1} max={20} value={r.quantity} aria-label={`Quantity ${r.product.name}`}
                     onChange={(e) => setCart(cart.map((l) => l.product_id === r.product.product_id
                       ? { ...l, quantity: Math.max(1, Math.min(20, Number(e.target.value) || 1)) } : l))} />
              <span className="line-total">{formatMoney(Number(r.product.price) * r.quantity, catalog.currency)}</span>
              <button className="link" onClick={() => setCart(cart.filter((l) => l.product_id !== r.product.product_id))}>Remove</button>
            </div>
          ))}
        </div>
        <div>
          <Summary t={t} currency={catalog.currency} label="Order summary" />
          <button className="primary wide" onClick={checkout} data-testid="begin-checkout">Checkout</button>
        </div>
      </div>
    </section>
  );
}

export function CheckoutPage() {
  const { catalog, cart, setCart, apiKey } = useStore();
  const consent = useConsent();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const t = cartTotals(cart, catalog);
  const campaign = storedCampaign();

  const place = async () => {
    setBusy(true);
    setError(null);
    try {
      const order = await api<Order>("/orders", apiKey, {
        method: "POST",
        body: {
          items: cart,
          session_id: demoSessionId(),
          // Unset consent is treated as denied (basic consent mode).
          analytics_consent: getConsent() === "granted" ? "granted" : "denied",
          campaign,
        },
      });
      setCart([]);
      // Confirmation URL carries no UTM parameters; campaign context comes from stored landing context.
      navigate(`/store/${catalog.advertiser_id}/order/${order.transaction_id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setBusy(false);
    }
  };

  if (!t.rows.length) return <section className="empty"><h1>Checkout</h1><p>Your cart is empty.</p></section>;
  return (
    <section>
      <h1>Checkout</h1>
      <div className="two-pane">
        <div>
          <fieldset className="demo-fields" disabled>
            <legend>Contact and delivery</legend>
            <p className="muted">
              Demo checkout: the fields below are fixed placeholders. No name, email, address, or payment details are
              collected, stored, or sent to analytics.
            </p>
            <label>Name<input value="Demo Customer" readOnly /></label>
            <label>Email<input value="customer@example.invalid" readOnly /></label>
            <label>Address<input value="1 Example Street, Sampletown" readOnly /></label>
            <label>Payment<input value="Demo payment (no card)" readOnly /></label>
          </fieldset>
          <div className="meta-box">
            <div data-testid="checkout-campaign">
              Campaign context: {campaign.source ? `${campaign.source} / ${campaign.medium ?? "-"} / ${campaign.campaign ?? "-"}` : "direct (none)"}
            </div>
            <div>Analytics consent: {consent === "unset" ? "not chosen (treated as declined)" : consent}</div>
          </div>
        </div>
        <div>
          <aside className="summary">
            <h3>Your order</h3>
            <ul className="mini-lines">
              {t.rows.map((r) => <li key={r.product.product_id}>{r.quantity} × {r.product.name}</li>)}
            </ul>
          </aside>
          <Summary t={t} currency={catalog.currency} label="Totals" />
          <button className="primary wide" onClick={place} disabled={busy} data-testid="place-order">
            {busy ? "Placing order…" : "Place demo order"}
          </button>
          {error && <p className="error">{error}</p>}
        </div>
      </div>
    </section>
  );
}

export function ConfirmationPage() {
  const { transactionId = "" } = useParams();
  const { catalog, apiKey, tracker } = useStore();
  const [order, setOrder] = useState<Order | null>(null);
  const [emit, setEmit] = useState<EmitResult | null>(null);
  const [refund, setRefund] = useState<RefundResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Order>(`/orders/${encodeURIComponent(transactionId)}`, apiKey)
      .then((o) => {
        setOrder(o);
        return emitPurchase(tracker, o).then(setEmit);
      })
      .catch((e: Error) => setError(e.message));
  }, [transactionId, apiKey, tracker]);

  const doRefund = async (productId: string) => {
    if (!order) return;
    try {
      const r = await api<RefundResult>("/refunds", apiKey, {
        method: "POST", body: { transaction_id: order.transaction_id, items: [{ product_id: productId, quantity: 1 }] },
      });
      setRefund(r);
      await emitRefund(tracker, r, order);
      setOrder(await api<Order>(`/orders/${encodeURIComponent(transactionId)}`, apiKey));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  if (error) return <p className="error">{error}</p>;
  if (!order) return <p>Loading order…</p>;
  return (
    <section>
      <div className="confirm-head">
        <div className="check" aria-hidden="true">✓</div>
        <div>
          <h1>Thank you for your order</h1>
          <p>Order <strong data-testid="order-number">{order.order_number}</strong>{" "}
            <span className="muted">(transaction ID <code data-testid="transaction-id">{order.transaction_id}</code>)</span></p>
          <p className="muted">Status: <span data-testid="order-status" className="status">{order.status}</span></p>
        </div>
      </div>
      <div className="two-pane">
        <div className="lines">
          {order.items.map((i) => (
            <div key={i.product_id} className="line">
              <ProductArt category={i.category} name={i.name} color={catalog.brand.accent_color} size="sm" />
              <div className="line-main">
                <strong>{i.name}</strong>
                <span className="muted">{i.quantity} × {formatMoney(i.unit_price, order.currency)}
                  {i.refunded_quantity > 0 && ` · ${i.refunded_quantity} refunded`}</span>
              </div>
              {i.refunded_quantity < i.quantity ? (
                <button className="secondary small" data-testid={`refund-${i.product_id}`} onClick={() => doRefund(i.product_id)}>Refund 1</button>
              ) : <span className="muted">Refunded</span>}
            </div>
          ))}
          {refund && <p className="ok" data-testid="refund-done">Refund {refund.refund_id} issued: {formatMoney(refund.amount, refund.currency)}</p>}
        </div>
        <aside className="summary">
          <h3>Charged</h3>
          <dl>
            <dt>Items</dt><dd>{formatMoney(order.subtotal, order.currency)}</dd>
            <dt>Tax</dt><dd>{formatMoney(order.tax, order.currency)}</dd>
            <dt>Shipping</dt><dd>{Number(order.shipping) === 0 ? "Free" : formatMoney(order.shipping, order.currency)}</dd>
            <dt className="total">Total</dt><dd className="total">{formatMoney(order.total, order.currency)}</dd>
          </dl>
        </aside>
      </div>
      <details className="debug">
        <summary>Measurement debug</summary>
        <p data-testid="purchase-status">purchase: {emit?.status ?? "pending"}{emit?.attempt ? ` (attempt ${emit.attempt})` : ""}
          {emit?.errors.length ? ` · contract errors: ${emit.errors.join(", ")}` : ""}</p>
        <p>value definition: {catalog.value_definition}; analytics value {order.analytics_value} {order.currency}</p>
        <p>campaign: {order.campaign.source ? `${order.campaign.source} / ${order.campaign.medium ?? "-"} / ${order.campaign.campaign ?? "-"}` : "direct"}</p>
      </details>
    </section>
  );
}
