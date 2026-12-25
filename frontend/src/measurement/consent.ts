/**
 * Basic consent mode.
 *
 * GTM (and therefore GA4) is not loaded at all until the user grants analytics
 * consent. Consent defaults are set to "denied" before anything else runs.
 * Ads-related storage stays denied: this demo runs no advertising.
 */

export type ConsentState = "granted" | "denied" | "unset";

const CONSENT_KEY = "adsignal:analytics_consent";
const GTM_ID_PATTERN = /^GTM-[A-Z0-9]{4,12}$/;

declare global {
  interface Window {
    dataLayer: unknown[];
    gtag?: (...args: unknown[]) => void;
    __adsignalGtmLoaded?: boolean;
  }
}

type Listener = (state: ConsentState) => void;
const listeners = new Set<Listener>();

export function getConsent(): ConsentState {
  const v = localStorage.getItem(CONSENT_KEY);
  return v === "granted" || v === "denied" ? v : "unset";
}

export function onConsentChange(fn: Listener): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function gtag(..._args: unknown[]): void {
  // GTM expects the Arguments object, not an array.
  // eslint-disable-next-line prefer-rest-params
  window.dataLayer.push(arguments);
}

export function initConsent(): void {
  window.dataLayer = window.dataLayer || [];
  window.gtag = gtag;
  gtag("consent", "default", {
    ad_storage: "denied",
    ad_user_data: "denied",
    ad_personalization: "denied",
    analytics_storage: "denied",
  });
  if (getConsent() === "granted") {
    gtag("consent", "update", { analytics_storage: "granted" });
    loadGtm();
  }
}

export function setConsent(state: "granted" | "denied"): void {
  const previous = getConsent();
  localStorage.setItem(CONSENT_KEY, state);
  gtag("consent", "update", { analytics_storage: state });
  if (state === "granted") loadGtm();
  listeners.forEach((fn) => fn(state));
  // Basic mode cannot unload tags that already ran; reload so nothing keeps collecting.
  if (previous === "granted" && state === "denied" && window.__adsignalGtmLoaded) window.location.reload();
}

export function gtmId(): string | null {
  const id = (import.meta.env.VITE_GTM_ID as string | undefined)?.trim();
  return id && GTM_ID_PATTERN.test(id) ? id : null;
}

function loadGtm(): void {
  const id = gtmId();
  if (!id || window.__adsignalGtmLoaded) return;
  window.__adsignalGtmLoaded = true;
  window.dataLayer.push({ "gtm.start": Date.now(), event: "gtm.js" });
  const s = document.createElement("script");
  s.async = true;
  s.src = `https://www.googletagmanager.com/gtm.js?id=${encodeURIComponent(id)}`;
  document.head.appendChild(s);
}
