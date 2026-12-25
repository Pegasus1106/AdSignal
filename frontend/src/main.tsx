import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes, useLocation } from "react-router-dom";
import { useEffect } from "react";
import { configuredAdvertisers } from "./api";
import { AdvertiserView, DashboardLayout, Overview, TransactionView } from "./dashboard/Dashboard";
import { initConsent } from "./measurement/consent";
import { captureCampaign } from "./measurement/context";
import { captureFaults } from "./measurement/faults";
import { CartPage, CatalogPage, CheckoutPage, ConfirmationPage, ProductPage, StoreLayout } from "./store/StorePages";
import "./styles.css";

// Consent defaults must be set before any tag can load.
initConsent();
captureCampaign();
captureFaults();

function LocationEffects() {
  const location = useLocation();
  useEffect(() => {
    captureCampaign(location.search);
    captureFaults(location.search);
  }, [location.search]);
  return null;
}

const STORE_LABELS: Record<string, string> = {
  northwind_outdoor: "Outdoor gear · USD",
  lumen_beauty: "Skincare · EUR",
  kestrel_books: "Books · GBP",
};

function Home() {
  return (
    <div className="home">
      <div className="dash-logo" style={{ color: "var(--accent)", padding: 0 }}>AdSignal</div>
      <h1>Conversion measurement and troubleshooting</h1>
      <p className="muted">
        Portfolio project. All advertisers, customers, and orders are fictional and synthetic.
        Place orders in a demo store, then compare the ledger with analytics in the agency dashboard.
      </p>
      <h2 style={{ marginTop: "2rem" }}>Demo storefronts</h2>
      <div className="home-grid">
        {configuredAdvertisers().map((a) => (
          <div key={a} className="card">
            <h3><Link to={`/store/${a}`}>{a}</Link></h3>
            <p className="muted small">{STORE_LABELS[a] ?? ""}</p>
            <Link className="small" to={`/store/${a}?utm_source=google&utm_medium=cpc&utm_campaign=${a}_brand_search`}>Enter from a campaign link</Link>
          </div>
        ))}
      </div>
      <h2>Agency</h2>
      <p><Link to="/dashboard">Open the agency dashboard</Link></p>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <LocationEffects />
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/store/:advertiserId" element={<StoreLayout />}>
        <Route index element={<CatalogPage />} />
        <Route path="product/:productId" element={<ProductPage />} />
        <Route path="cart" element={<CartPage />} />
        <Route path="checkout" element={<CheckoutPage />} />
        <Route path="order/:transactionId" element={<ConfirmationPage />} />
      </Route>
      <Route path="/dashboard" element={<DashboardLayout />}>
        <Route index element={<Overview />} />
        <Route path=":advertiserId" element={<AdvertiserView />} />
        <Route path=":advertiserId/txn/:transactionId" element={<TransactionView />} />
      </Route>
    </Routes>
  </BrowserRouter>,
);
