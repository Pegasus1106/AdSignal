/** Demo session ID and campaign (UTM) context preserved from landing through checkout. */

export interface CampaignContext {
  source?: string;
  medium?: string;
  campaign?: string;
}

const SESSION_KEY = "adsignal:session_id";
const CAMPAIGN_KEY = "adsignal:campaign_context";

export function demoSessionId(): string {
  let id = sessionStorage.getItem(SESSION_KEY);
  if (!id) {
    id = "s-" + crypto.randomUUID().replace(/-/g, "").slice(0, 16);
    sessionStorage.setItem(SESSION_KEY, id);
  }
  return id;
}

function clean(v: string | null, max: number): string | undefined {
  if (!v) return undefined;
  const out = v.replace(/[<>"'\\\u0000-\u001f]/g, "").trim().slice(0, max);
  return out || undefined;
}

export function campaignFromSearch(search: string): CampaignContext {
  const p = new URLSearchParams(search);
  const ctx: CampaignContext = {
    source: clean(p.get("utm_source"), 100),
    medium: clean(p.get("utm_medium"), 100),
    campaign: clean(p.get("utm_campaign"), 200),
  };
  return Object.fromEntries(Object.entries(ctx).filter(([, v]) => v)) as CampaignContext;
}

/** Call on every route change: a new UTM-tagged landing replaces stored context. */
export function captureCampaign(search: string = window.location.search): void {
  const ctx = campaignFromSearch(search);
  if (ctx.source || ctx.medium || ctx.campaign) sessionStorage.setItem(CAMPAIGN_KEY, JSON.stringify(ctx));
}

export function storedCampaign(): CampaignContext {
  try {
    return JSON.parse(sessionStorage.getItem(CAMPAIGN_KEY) || "{}") as CampaignContext;
  } catch {
    return {};
  }
}
