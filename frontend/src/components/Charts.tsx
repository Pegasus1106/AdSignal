/** Small dependency-free SVG charts for the agency dashboard. */

export const STATE_COLORS: Record<string, string> = {
  MATCHED: "#2e7d4f",
  PENDING_EXPORT: "#8a94a3",
  CONSENT_EXCLUDED: "#c3cad4",
  MISSING_AFTER_WINDOW: "#c62828",
  VALUE_MISMATCH: "#ef6c00",
  CURRENCY_MISMATCH: "#ad1457",
  DUPLICATE_EMISSION: "#6a1b9a",
  ORPHAN_EVENT: "#455a64",
};
export const STATE_ORDER = Object.keys(STATE_COLORS);

export function StateBar({ states, height = 14, legend = false }: { states: Record<string, number>; height?: number; legend?: boolean }) {
  const total = Object.values(states).reduce((a, b) => a + b, 0) || 1;
  const parts = STATE_ORDER.filter((s) => states[s]);
  return (
    <div>
      <div className="state-bar" style={{ height }} role="img"
           aria-label={parts.map((s) => `${s} ${states[s]}`).join(", ")}>
        {parts.map((s) => (
          <span key={s} title={`${s}: ${states[s]}`} style={{ width: `${(states[s] / total) * 100}%`, background: STATE_COLORS[s] }} />
        ))}
      </div>
      {legend && (
        <div className="legend">
          {parts.map((s) => (
            <span key={s} className="legend-item" data-testid={`state-${s}`}>
              <i style={{ background: STATE_COLORS[s] }} />{s.replace(/_/g, " ").toLowerCase()} <strong>{states[s]}</strong>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export interface FunnelStep { event_name: string; events: number; sessions: number }

export function Funnel({ steps }: { steps: FunnelStep[] }) {
  const flow = steps.filter((s) => s.event_name !== "refund");
  const max = Math.max(1, ...flow.map((s) => s.sessions));
  return (
    <div className="funnel">
      {flow.map((s, i) => {
        const prev = i > 0 ? flow[i - 1].sessions : null;
        const rate = prev ? Math.round((s.sessions / prev) * 1000) / 10 : null;
        return (
          <div key={s.event_name} className="funnel-row">
            <span className="funnel-label">{s.event_name}</span>
            <span className="funnel-track"><span className="funnel-bar" style={{ width: `${(s.sessions / max) * 100}%` }} /></span>
            <span className="funnel-num"><strong>{s.sessions.toLocaleString()}</strong> sessions
              {rate !== null && <span className="muted"> · {rate}% of previous</span>}</span>
          </div>
        );
      })}
    </div>
  );
}

export interface DailyPoint { date: string; expected_value: string; observed_value: string; orders: number; eligible: number; observed: number; closed: number }

export function RevenueChart({ days: allDays, currency }: { days: DailyPoint[]; currency: string }) {
  // Days whose orders are all still inside the delivery window have nothing to compare yet.
  const days = allDays.filter((d) => d.closed > 0);
  const pendingDays = allDays.length - days.length;
  if (!days.length) return <p className="muted">No closed delivery windows in this run yet.</p>;
  const W = 720, H = 220, P = { l: 56, r: 12, t: 12, b: 28 };
  const exp = days.map((d) => Number(d.expected_value));
  const obs = days.map((d) => Number(d.observed_value));
  const max = Math.max(1, ...exp, ...obs);
  const x = (i: number) => P.l + (days.length === 1 ? (W - P.l - P.r) / 2 : (i / (days.length - 1)) * (W - P.l - P.r));
  const y = (v: number) => H - P.b - (v / max) * (H - P.t - P.b);
  const path = (vals: number[]) => vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const fmt = new Intl.NumberFormat("en", { style: "currency", currency, notation: "compact", maximumFractionDigits: 1 });
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const labelEvery = Math.max(1, Math.ceil(days.length / 8));
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Expected versus observed value per day">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} stroke="#e3e7ec" />
            <text x={P.l - 6} y={y(t) + 4} textAnchor="end" className="axis">{fmt.format(t)}</text>
          </g>
        ))}
        {days.map((d, i) => i % labelEvery === 0 && (
          <text key={d.date} x={x(i)} y={H - 8} textAnchor="middle" className="axis">{d.date.slice(5)}</text>
        ))}
        <path d={path(exp)} fill="none" stroke="#8a94a3" strokeWidth="2" strokeDasharray="5 4" />
        <path d={path(obs)} fill="none" stroke="var(--accent)" strokeWidth="2.5" />
        {days.map((d, i) => Math.abs(exp[i] - obs[i]) > 0.01 && (
          <circle key={d.date} cx={x(i)} cy={y(obs[i])} r="3.5" fill="#c62828"><title>{`${d.date}: expected ${exp[i]}, observed ${obs[i]}`}</title></circle>
        ))}
      </svg>
      <div className="legend">
        <span className="legend-item"><i className="swatch-dashed" />ledger (expected)</span>
        <span className="legend-item"><i style={{ background: "var(--accent)" }} />analytics (observed)</span>
        <span className="legend-item"><i style={{ background: "#c62828", borderRadius: "50%" }} />day with a gap</span>
        {pendingDays > 0 && <span className="muted">{pendingDays} recent day(s) hidden: export window still open</span>}
      </div>
    </div>
  );
}
