import { useEffect, useState } from "react";
import { getConsent, onConsentChange, setConsent, type ConsentState } from "../measurement/consent";

export function useConsent(): ConsentState {
  const [state, setState] = useState<ConsentState>(getConsent());
  useEffect(() => onConsentChange(setState), []);
  return state;
}

export function ConsentBanner() {
  const state = useConsent();
  const [open, setOpen] = useState(false);
  if (state !== "unset" && !open) {
    return (
      <div className="consent-status" data-testid="consent-status">
        Analytics consent: <strong>{state}</strong>{" "}
        <button className="link" onClick={() => setOpen(true)}>change</button>
      </div>
    );
  }
  return (
    <div className="consent-banner" role="dialog" aria-label="Analytics consent" data-testid="consent-banner">
      <p>
        This demo store uses Google Analytics to measure purchases. Analytics tags load only if you accept.
        No advertising storage is used. All customers and orders are synthetic.
      </p>
      <div className="row">
        <button data-testid="consent-accept" onClick={() => { setConsent("granted"); setOpen(false); }}>Accept analytics</button>
        <button data-testid="consent-decline" className="secondary" onClick={() => { setConsent("denied"); setOpen(false); }}>Decline</button>
      </div>
    </div>
  );
}
