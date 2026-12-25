import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { Funnel, RevenueChart, StateBar, type DailyPoint, type FunnelStep } from "../components/Charts";

// The fixture dataset is evaluated at a fixed point in time (fixtures/fault_manifest.yaml).
const FIXTURE_AS_OF = "2026-12-20T12:00:00Z";
const KEY_STORAGE = "adsignal:agency_key";
type Source = "fixture" | "ga4_export";

interface Advertiser {
  advertiser_id: string;
  name: string;
  currency: string;
  config_version: number;
  value_definition: string;
  delivery_window_hours: number;
  reporting_timezone: string;
}

interface Summary {
  transactions_total: number;
  eligible_transactions: number;
  eligible_window_closed: number;
  observed_eligible_transactions: number;
  states: Record<string, number>;
  orphan_events: number;
  orphan_events_linked: number;
  revenue: Record<string, string>;
  refunds: { ledger_count: number; ledger_amount: string; observed_count: number };
  findings_by_severity: Record<string, number>;
  findings_by_label: Record<string, number>;
  runtime_ms: number;
  currency: string;
  value_definition: string;
  analytics_source: Source;
}

interface RunInfo { run_id: number; as_of: string; analytics_source: Source; config_version?: number }
interface Rec { run: RunInfo | null; summary: Summary | null }
interface Rule { rule_id: string; label: string; severity: string; title: string; default_fix: string }

interface Finding {
  id: number;
  rule_id: string;
  label: string;
  severity: string;
  transaction_id: string | null;
  title: string;
  evidence: Record<string, unknown>;
  expected: Record<string, unknown>;
  observed: Record<string, unknown>;
  root_cause_hypothesis: string;
  suggested_fix: string;
  record_refs: { kind: string; id: string }[];
  resolution_status: string;
}

const SEVERITIES = ["critical", "high", "medium", "low"];
const PAGE_SIZE = 15;
const sevRank = (s: string) => SEVERITIES.indexOf(s);

function useSource(): [Source, (s: Source) => void] {
  const [params, setParams] = useSearchParams();
  const source = (params.get("source") === "ga4_export" ? "ga4_export" : "fixture") as Source;
  return [source, (s) => setParams((p) => { p.set("source", s); return p; })];
}

function useAgency() {
  const key = sessionStorage.getItem(KEY_STORAGE) || "";
  const [source] = useSource();
  return { key, source };
}

const money = (v: string | number | undefined, c: string) =>
  v === undefined ? "–" : new Intl.NumberFormat("en", { style: "currency", currency: c }).format(Number(v));
const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 1000) / 10}%` : "–");
const when = (iso?: string) => (iso ? new Date(iso).toISOString().replace("T", " ").slice(0, 16) + " UTC" : "–");

// ---------------------------------------------------------------------------------------------
// Layout and sign-in

export function DashboardLayout() {
  const [key, setKeyState] = useState<string | null>(sessionStorage.getItem(KEY_STORAGE));
  const setKey = (k: string | null) => {
    if (k) sessionStorage.setItem(KEY_STORAGE, k); else sessionStorage.removeItem(KEY_STORAGE);
    setKeyState(k);
  };
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useSource();
  const [advs, setAdvs] = useState<Advertiser[]>([]);

  useEffect(() => {
    if (key) api<Advertiser[]>("/advertisers", key).then(setAdvs).catch(() => setKey(null));
  }, [key]);

  if (!key) {
    return (
      <div className="signin">
        <div className="signin-card">
          <div className="dash-logo">AdSignal</div>
          <h1>Agency sign-in</h1>
          <p className="muted">Paste the agency key printed by <code>scripts/generate_dev_keys.py</code>. It is kept in session storage only.</p>
          <form onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("/advertisers", draft.trim());
              setKey(draft.trim());
            } catch (err) {
              setError((err as Error).message);
            }
          }}>
            <input type="password" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="ag_…"
                   aria-label="Agency key" data-testid="agency-key" />
            <button type="submit" className="primary" data-testid="agency-sign-in">Sign in</button>
          </form>
          {error && <p className="error">{error}</p>}
        </div>
      </div>
    );
  }
  return (
    <div className="dash">
      <aside className="dash-side">
        <Link to={`/dashboard?source=${source}`} className="dash-logo">AdSignal</Link>
        <div className="side-label">Workspace</div>
        <NavLink end to={`/dashboard?source=${source}`} className="side-link">Overview</NavLink>
        <div className="side-label">Advertisers</div>
        {advs.map((a) => (
          <NavLink key={a.advertiser_id} to={`/dashboard/${a.advertiser_id}?source=${source}`} className="side-link">
            {a.name.replace(/\s*\(fictional\)$/, "")}<span className="side-meta">{a.currency}</span>
          </NavLink>
        ))}
        <div className="side-foot">
          <button className="link" onClick={() => setKey(null)}>Sign out</button>
        </div>
      </aside>
      <div className="dash-body">
        <header className="dash-top">
          <div className="segmented" role="group" aria-label="Analytics source">
            <select value={source} onChange={(e) => setSource(e.target.value as Source)} data-testid="source-select">
              <option value="fixture">Synthetic fixtures</option>
              <option value="ga4_export">GA4 export (real demo property)</option>
            </select>
          </div>
          {source === "fixture"
            ? <div className="source-flag synthetic">SYNTHETIC FIXTURE DATA · simulated analytics, not a GA4 integration result</div>
            : <div className="source-flag ga4">GA4 EXPORT · demo property with synthetic test orders</div>}
        </header>
        <div className="dash-content">
          <Outlet />
        </div>
      </div>
    </div>
  );
}

function Kpi({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "warn" | "good" }) {
  return (
    <div className={`kpi ${tone ?? ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {hint && <div className="kpi-hint">{hint}</div>}
    </div>
  );
}

function SeverityPills({ counts }: { counts: Record<string, number> }) {
  return (
    <span className="pills">
      {SEVERITIES.map((s) => <span key={s} className={`pill sev-${s}`}>{s} {counts[s] ?? 0}</span>)}
    </span>
  );
}

// ---------------------------------------------------------------------------------------------
// Overview

export function Overview() {
  const { key, source } = useAgency();
  const [advs, setAdvs] = useState<Advertiser[]>([]);
  const [recs, setRecs] = useState<Record<string, Rec>>({});
  const [asOf, setAsOf] = useState(source === "fixture" ? FIXTURE_AS_OF : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setAsOf(source === "fixture" ? FIXTURE_AS_OF : ""), [source]);

  const load = useCallback(async () => {
    try {
      const list = await api<Advertiser[]>("/advertisers", key);
      setAdvs(list);
      const entries = await Promise.all(list.map(async (a) => [a.advertiser_id, await api<Rec>(
        `/reports/reconciliation?advertiser_id=${a.advertiser_id}&analytics_source=${source}&limit=1`, key)] as const));
      setRecs(Object.fromEntries(entries));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [key, source]);
  useEffect(() => { void load(); }, [load]);

  const runAll = async () => {
    setBusy(true);
    setError(null);
    try {
      for (const a of advs) {
        await api("/validation-runs", key, {
          method: "POST",
          body: { advertiser_id: a.advertiser_id, analytics_source: source, ...(asOf ? { as_of: asOf } : {}) },
        });
      }
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const totals = Object.values(recs).reduce((t, r) => {
    const s = r.summary;
    if (!s) return t;
    t.orders += s.transactions_total;
    t.eligible += s.eligible_transactions;
    t.observed += s.observed_eligible_transactions;
    t.missing += s.states.MISSING_AFTER_WINDOW ?? 0;
    t.open += Object.values(s.findings_by_severity).reduce((a, b) => a + b, 0);
    t.critHigh += (s.findings_by_severity.critical ?? 0) + (s.findings_by_severity.high ?? 0);
    return t;
  }, { orders: 0, eligible: 0, observed: 0, missing: 0, open: 0, critHigh: 0 });

  return (
    <section>
      <div className="page-head">
        <div>
          <h1>Overview</h1>
          <p className="muted">Ledger versus analytics for every advertiser, from the latest validation run per source.</p>
        </div>
        <div className="run-box">
          <label>As of (UTC)
            <input value={asOf} onChange={(e) => setAsOf(e.target.value)} placeholder="now" size={22} data-testid="as-of" />
          </label>
          <button className="primary" onClick={runAll} disabled={busy} data-testid="run-all">{busy ? "Running…" : "Run validation"}</button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      <div className="kpis">
        <Kpi label="Ledger orders" value={totals.orders.toLocaleString()} />
        <Kpi label="Eligible (consented)" value={totals.eligible.toLocaleString()} />
        <Kpi label="Observed in analytics" value={totals.observed.toLocaleString()} hint={`${pct(totals.observed, totals.eligible)} of eligible`} />
        <Kpi label="Missing after window" value={totals.missing} tone={totals.missing ? "warn" : "good"} />
        <Kpi label="Critical + high findings" value={totals.critHigh} tone={totals.critHigh ? "warn" : "good"} hint={`${totals.open} findings total`} />
      </div>
      <div className="adv-grid">
        {advs.map((a) => {
          const s = recs[a.advertiser_id]?.summary;
          const run = recs[a.advertiser_id]?.run;
          return (
            <Link key={a.advertiser_id} to={`/dashboard/${a.advertiser_id}?source=${source}`} className="card adv-card"
                  data-testid={`adv-${a.advertiser_id}`}>
              <div className="adv-head">
                <h3>{a.name}</h3>
                <span className="tag">{a.currency}</span>
              </div>
              <div className="muted small">config v{a.config_version} · value = {a.value_definition} · window {a.delivery_window_hours}h · {a.reporting_timezone}</div>
              {s ? (
                <>
                  <StateBar states={s.states} />
                  <div className="adv-stats">
                    <div><span>Match rate</span><strong>{pct(s.states.MATCHED ?? 0, s.eligible_window_closed)}</strong></div>
                    <div><span>Pending</span><strong>{s.states.PENDING_EXPORT ?? 0}</strong></div>
                    <div><span>Value gap</span><strong className={Number(s.revenue.value_discrepancy) ? "neg" : ""}>{money(s.revenue.value_discrepancy, s.currency)}</strong></div>
                  </div>
                  <SeverityPills counts={s.findings_by_severity} />
                  <div className="muted small">Run #{run?.run_id} · as of {when(run?.as_of)}</div>
                </>
              ) : <p className="muted">No validation run yet for this source.</p>}
            </Link>
          );
        })}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------------------------
// Advertiser detail

export function AdvertiserView() {
  const { advertiserId = "" } = useParams();
  const { key, source } = useAgency();
  const [rec, setRec] = useState<Rec | null>(null);
  const [funnel, setFunnel] = useState<{ steps: FunnelStep[]; ledger_orders: number; ledger_consent_eligible_orders: number } | null>(null);
  const [daily, setDaily] = useState<{ days: DailyPoint[]; reporting_timezone: string } | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [rules, setRules] = useState<Rule[]>([]);
  const [severity, setSeverity] = useState("");
  const [label, setLabel] = useState("");
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [shown, setShown] = useState(PAGE_SIZE);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setShown(PAGE_SIZE), [severity, label, status, query, advertiserId]);

  useEffect(() => {
    const q = `advertiser_id=${encodeURIComponent(advertiserId)}&analytics_source=${source}`;
    setError(null);
    Promise.all([
      api<Rec>(`/reports/reconciliation?${q}&limit=1`, key),
      api<{ steps: FunnelStep[]; ledger_orders: number; ledger_consent_eligible_orders: number }>(`/reports/funnel?${q}`, key),
      api<{ days: DailyPoint[]; reporting_timezone: string }>(`/reports/daily?${q}`, key),
      api<{ findings: Finding[] }>(`/findings?${q}`, key),
      api<Rule[]>("/rules", key),
    ]).then(([r, f, d, fd, ru]) => { setRec(r); setFunnel(f); setDaily(d); setFindings(fd.findings); setRules(ru); })
      .catch((e: Error) => setError(e.message));
  }, [advertiserId, key, source]);

  const filtered = useMemo(() => findings
    .filter((f) => (!severity || f.severity === severity) && (!label || f.label === label)
      && (!status || f.resolution_status === status)
      && (!query || (f.transaction_id ?? "").toLowerCase().includes(query.toLowerCase())))
    .sort((a, b) => sevRank(a.severity) - sevRank(b.severity) || a.id - b.id), [findings, severity, label, status, query]);

  const issues = useMemo(() => {
    const byLabel = new Map<string, Finding[]>();
    findings.forEach((f) => byLabel.set(f.label, [...(byLabel.get(f.label) ?? []), f]));
    return [...byLabel.entries()].map(([lbl, fs]) => ({ rule: rules.find((r) => r.label === lbl), label: lbl, findings: fs }))
      .sort((a, b) => sevRank(a.findings[0].severity) - sevRank(b.findings[0].severity) || b.findings.length - a.findings.length);
  }, [findings, rules]);

  if (error) return <p className="error">{error}</p>;
  if (!rec || !funnel || !daily) return <p className="muted">Loading…</p>;
  const s = rec.summary;
  return (
    <section>
      <div className="page-head">
        <div>
          <p className="crumbs"><Link to={`/dashboard?source=${source}`}>Overview</Link> / {advertiserId}</p>
          <h1>{advertiserId}</h1>
          {s && <p className="muted">Run #{rec.run?.run_id} · as of {when(rec.run?.as_of)} · config v{rec.run?.config_version} · value = {s.value_definition} · runtime {s.runtime_ms} ms</p>}
        </div>
      </div>
      {!s ? <p className="muted">No validation run for this source yet. Run one from the overview.</p> : (
        <>
          <div className="kpis">
            <Kpi label="Ledger transactions" value={s.transactions_total} />
            <Kpi label="Eligible (consented)" value={s.eligible_transactions} hint={`${s.states.CONSENT_EXCLUDED ?? 0} excluded by consent`} />
            <Kpi label="Observed eligible" value={s.observed_eligible_transactions} hint={`${pct(s.observed_eligible_transactions, s.eligible_transactions)} of eligible`} />
            <Kpi label="Pending export" value={s.states.PENDING_EXPORT ?? 0} hint="delivery window still open" />
            <Kpi label="Missing after window" value={s.states.MISSING_AFTER_WINDOW ?? 0} tone={(s.states.MISSING_AFTER_WINDOW ?? 0) ? "warn" : "good"} />
            <Kpi label="Orphan events" value={s.orphan_events} hint={`${s.orphan_events_linked} linked by session`} />
          </div>

          <div className="panel-grid">
            <div className="panel span-2">
              <div className="panel-head"><h2>Value per day</h2><span className="muted small">{daily.reporting_timezone} · closed windows only</span></div>
              <RevenueChart days={daily.days} currency={s.currency} />
            </div>
            <div className="panel">
              <div className="panel-head"><h2>Revenue reconciliation</h2></div>
              <dl className="recon">
                <dt>Expected value</dt><dd>{money(s.revenue.expected_value, s.currency)}</dd>
                <dt>Observed value</dt><dd>{money(s.revenue.observed_value, s.currency)}</dd>
                <dt>Value gap</dt><dd className={Number(s.revenue.value_discrepancy) ? "neg" : ""}>{money(s.revenue.value_discrepancy, s.currency)}</dd>
                <dt>Product revenue (ledger)</dt><dd>{money(s.revenue.ledger_product_revenue, s.currency)}</dd>
                <dt>Product revenue gap</dt><dd className={Number(s.revenue.product_revenue_discrepancy) ? "neg" : ""}>{money(s.revenue.product_revenue_discrepancy, s.currency)}</dd>
                <dt>Refunds ledger / observed</dt><dd>{s.refunds.ledger_count} / {s.refunds.observed_count}</dd>
              </dl>
              <p className="muted small">{s.revenue.basis}</p>
            </div>
          </div>

          <div className="panel-grid">
            <div className="panel">
              <div className="panel-head"><h2>Reconciliation states</h2></div>
              <StateBar states={s.states} height={18} legend />
            </div>
            <div className="panel span-2">
              <div className="panel-head"><h2>Funnel</h2><span className="muted small">{source === "fixture" ? "synthetic" : "GA4 export"} · sessions</span></div>
              <Funnel steps={funnel.steps} />
              <p className="muted small">Ledger orders {funnel.ledger_orders} · consent-eligible {funnel.ledger_consent_eligible_orders}</p>
            </div>
          </div>

          {issues.length > 0 && (
            <div className="panel">
              <div className="panel-head"><h2>Top issues</h2><SeverityPills counts={s.findings_by_severity} /></div>
              <div className="issue-grid">
                {issues.map((i) => (
                  <button key={i.label} className={`issue sev-border-${i.findings[0].severity} ${label === i.label ? "active" : ""}`}
                          onClick={() => setLabel(label === i.label ? "" : i.label)}>
                    <div className="issue-head"><span className={`pill sev-${i.findings[0].severity}`}>{i.findings[0].severity}</span>
                      <strong>{i.findings.length}</strong></div>
                    <div className="issue-title">{i.rule?.rule_id} · {i.rule?.title ?? i.label}</div>
                    <div className="issue-fix">{i.rule?.default_fix}</div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </>
      )}

      <div className="panel">
        <div className="panel-head">
          <h2>Findings <span className="muted small">{filtered.length} of {findings.length}</span></h2>
          <div className="filters">
            <input placeholder="Search transaction ID" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search transaction" />
            <select value={severity} onChange={(e) => setSeverity(e.target.value)} aria-label="Severity filter">
              <option value="">All severities</option>
              {SEVERITIES.map((x) => <option key={x}>{x}</option>)}
            </select>
            <select value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Rule filter">
              <option value="">All rules</option>
              {Object.keys(s?.findings_by_label ?? {}).map((x) => <option key={x}>{x}</option>)}
            </select>
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
              <option value="">Any status</option>
              {["open", "acknowledged", "resolved", "wont_fix"].map((x) => <option key={x}>{x}</option>)}
            </select>
          </div>
        </div>
        <table className="findings" data-testid="findings-table">
          <thead><tr><th>Severity</th><th>Rule</th><th>Transaction</th><th>Root-cause hypothesis</th><th>Status</th></tr></thead>
          <tbody>
            {filtered.slice(0, shown).map((f) => (
              <tr key={f.id}>
                <td><span className={`pill sev-${f.severity}`}>{f.severity}</span></td>
                <td title={f.title}><div className="mono">{f.rule_id}</div><div className="small">{f.label}</div></td>
                <td>{f.transaction_id ? (
                  <Link className="mono" to={`/dashboard/${advertiserId}/txn/${encodeURIComponent(f.transaction_id)}?source=${source}`}>{f.transaction_id}</Link>
                ) : "–"}</td>
                <td className="hyp">{f.root_cause_hypothesis}</td>
                <td><span className={`status-chip st-${f.resolution_status}`}>{f.resolution_status}</span></td>
              </tr>
            ))}
            {!filtered.length && <tr><td colSpan={5} className="muted">No findings match these filters.</td></tr>}
          </tbody>
        </table>
        {filtered.length > PAGE_SIZE && (
          <div className="table-foot">
            <span className="muted small">Showing {Math.min(shown, filtered.length)} of {filtered.length}</span>
            {shown < filtered.length
              ? <button className="secondary small" onClick={() => setShown(shown + PAGE_SIZE * 2)}>Show more</button>
              : <button className="secondary small" onClick={() => setShown(PAGE_SIZE)}>Show fewer</button>}
          </div>
        )}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------------------------
// Transaction detail

interface TimelineEntry { at: string; kind: "ledger" | "audit" | "analytics" | "refund"; title: string; detail: string; tone?: string }

export function TransactionView() {
  const { advertiserId = "", transactionId = "" } = useParams();
  const { key, source } = useAgency();
  const navigate = useNavigate();
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [d, setD] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api(`/transactions/${encodeURIComponent(transactionId)}?advertiser_id=${encodeURIComponent(advertiserId)}`, key)
      .then(setD).catch((e: Error) => setError(e.message));
  }, [advertiserId, transactionId, key]);
  useEffect(load, [load]);

  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const findings = (d.findings as Finding[]) ?? [];
  const o = d.order;
  const setStatus = async (id: number, st: string) => {
    await api(`/findings/${id}`, key, { method: "PATCH", body: { resolution_status: st } });
    load();
  };

  const timeline: TimelineEntry[] = [
    { at: o.created_at, kind: "ledger" as const, title: "Order written to ledger",
      detail: `${money(o.subtotal, o.currency)} items · tax ${o.tax} · shipping ${o.shipping} · consent ${o.analytics_consent}` },
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    ...d.event_audit.map((a: any) => ({ at: a.attempted_at, kind: "audit" as const,
      title: `Browser ${a.event_name} attempt #${a.attempt_number}: ${a.delivery_status}`,
      detail: `contract ${a.validation_outcome}${a.validation_errors?.length ? ` (${a.validation_errors.join(", ")})` : ""} · sent as ${a.transaction_id ?? "–"}`,
      tone: a.validation_outcome === "invalid" || (a.delivery_status === "sent" && a.attempt_number > 1) ? "bad" : undefined })),
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    ...d.analytics_events.map((e: any) => ({ at: e.event_time, kind: "analytics" as const,
      title: `Analytics ${e.event_name} (${e.source})`,
      detail: `${e.transaction_id ? `txn ${e.transaction_id} · ` : ""}${e.value ?? "–"} ${e.currency ?? "no currency"}${e.campaign?.source ? ` · ${e.campaign.source}/${e.campaign.medium ?? "-"}` : ""}`,
      tone: e.event_name === "purchase" && e.transaction_id !== transactionId ? "bad" : undefined })),
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    ...d.refunds.map((r: any) => ({ at: r.created_at, kind: "refund" as const, title: `Refund ${r.refund_id}`, detail: money(r.amount, o.currency) })),
  ].sort((a, b) => a.at.localeCompare(b.at));

  return (
    <section>
      <div className="page-head">
        <div>
          <p className="crumbs">
            <Link to={`/dashboard?source=${source}`}>Overview</Link> /{" "}
            <button className="link" onClick={() => navigate(`/dashboard/${advertiserId}?source=${source}`)}>{advertiserId}</button> / transaction
          </p>
          <h1 className="mono">{transactionId}</h1>
          <p className="muted">Data source: {d.data_source} · session <span className="mono">{d.session_id}</span>
            {d.latest_result && <> · state <span className="pill">{d.latest_result.state}</span></>}</p>
        </div>
      </div>

      <div className="panel-grid">
        <div className="panel span-2">
          <div className="panel-head"><h2>Findings</h2></div>
          {findings.map((f) => (
            <div key={f.id} className={`finding sev-border-${f.severity}`}>
              <div className="finding-head">
                <span className={`pill sev-${f.severity}`}>{f.severity}</span>
                <h3>{f.rule_id} · {f.title}</h3>
              </div>
              <p><strong>Root-cause hypothesis:</strong> {f.root_cause_hypothesis}</p>
              <p><strong>Suggested fix (for review, not auto-applied):</strong> {f.suggested_fix}</p>
              <div className="two-col">
                <div><h4>Expected</h4><pre>{JSON.stringify(f.expected, null, 2)}</pre></div>
                <div><h4>Observed</h4><pre>{JSON.stringify(f.observed, null, 2)}</pre></div>
              </div>
              <details><summary>Evidence</summary><pre>{JSON.stringify(f.evidence, null, 2)}</pre></details>
              <div className="row">
                <span>Status: <span className={`status-chip st-${f.resolution_status}`}>{f.resolution_status}</span></span>
                {["acknowledged", "resolved", "wont_fix"].map((st) => (
                  <button key={st} className="secondary small" onClick={() => setStatus(f.id, st)}>Mark {st.replace("_", " ")}</button>
                ))}
              </div>
            </div>
          ))}
          {!findings.length && <p className="ok">No findings for this transaction in the latest run.</p>}
        </div>
        <div className="panel">
          <div className="panel-head"><h2>Order</h2></div>
          <dl className="recon">
            <dt>Status</dt><dd>{o.status}</dd>
            <dt>Items</dt><dd>{money(o.subtotal, o.currency)}</dd>
            <dt>Tax</dt><dd>{money(o.tax, o.currency)}</dd>
            <dt>Shipping</dt><dd>{money(o.shipping, o.currency)}</dd>
            <dt>Expected GA4 value</dt><dd>{money(o.analytics_value, o.currency)}</dd>
            <dt>Consent</dt><dd>{o.analytics_consent}</dd>
            <dt>Campaign</dt><dd>{o.campaign?.source ? `${o.campaign.source} / ${o.campaign.medium ?? "-"} / ${o.campaign.campaign ?? "-"}` : "direct"}</dd>
          </dl>
          <ul className="mini-lines">
            {/* eslint-disable-next-line @typescript-eslint/no-explicit-any */}
            {o.items.map((i: any) => <li key={i.product_id}>{i.quantity} × {i.name} <span className="muted">{i.product_id}</span></li>)}
          </ul>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>Timeline</h2><span className="muted small">UTC · ledger, event audit, analytics, refunds</span></div>
        <ol className="timeline">
          {timeline.map((t, i) => (
            <li key={i} className={`tl-${t.kind} ${t.tone ?? ""}`}>
              <span className="tl-time">{when(t.at)}</span>
              <span className="tl-kind">{t.kind}</span>
              <span className="tl-title">{t.title}</span>
              <span className="tl-detail">{t.detail}</span>
            </li>
          ))}
        </ol>
      </div>

      <details className="panel raw">
        <summary>Raw records</summary>
        <h3>Reconciliation result</h3>
        <pre>{JSON.stringify(d.latest_result, null, 2)}</pre>
        <h3>Event audit (browser emission attempts)</h3>
        <pre>{JSON.stringify(d.event_audit, null, 2)}</pre>
        <h3>Analytics events (same transaction or session)</h3>
        <pre>{JSON.stringify(d.analytics_events, null, 2)}</pre>
      </details>
    </section>
  );
}
