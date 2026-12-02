"use client";
import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function get(path) {
  const r = await fetch(`${API}${path}`);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

function Assets({ assets }) {
  if (!assets || assets.length === 0) return <div className="note">No downstream assets found (lineage manifest missing or table has no children).</div>;
  return (
    <div className="assets">
      {assets.map((a) => (
        <span key={a.id || a.name} className={`asset ${a.type}`} title={`depth ${a.depth}`}>
          {a.type === "exposure" ? "dashboard: " : ""}{a.name}
        </span>
      ))}
    </div>
  );
}

function Incident({ inc, selected, onSelect }) {
  return (
    <div className={`row ${selected ? "sel" : ""}`} onClick={onSelect}>
      <div className="t"><span className={`pill ${inc.severity}`}>{inc.severity}</span>{inc.title}</div>
      <div className="m">
        {new Date(inc.detected_at).toLocaleString()} | owner {inc.owner} | status {inc.status}
        {inc.confirmed_real === true ? " | confirmed real" : inc.confirmed_real === false ? " | false alarm" : ""}
      </div>
    </div>
  );
}

export default function Home() {
  const [stats, setStats] = useState(null);
  const [incidents, setIncidents] = useState([]);
  const [sel, setSel] = useState(null);
  const [faults, setFaults] = useState({});
  const [trial, setTrial] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([get("/stats"), get("/incidents?target=raw"), get("/faults/types")])
      .then(([s, i, f]) => { setStats(s); setIncidents(i); setSel(i[0] || null); setFaults(f); })
      .catch((e) => setError(String(e)));
  }, []);

  async function inject(type) {
    setBusy(true); setError("");
    try {
      const r = await fetch(`${API}/faults/inject`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fault_type: type }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || r.status);
      setTrial(j);
    } catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  }

  const card = (k, v) => (<div className="card"><div className="k">{k}</div><div className="v">{v ?? "n/a"}</div></div>);

  return (
    <main>
      <h1>Data Trust Layer</h1>
      <p className="sub">It tells a team their data is wrong before the business does. Real public data from SEC EDGAR, ECB and US Treasury.</p>
      {error && <p className="err">{error}</p>}

      <h2>Real-world observation</h2>
      {stats && (
        <div className="grid">
          {card("Sources monitored", stats.sources_monitored)}
          {card("Tables under contract", stats.tables_monitored)}
          {card("Checks run", stats.checks_run)}
          {card("Incidents flagged", stats.incidents_flagged)}
          {card("Confirmed real", stats.incidents_confirmed_real)}
          {card("False alarms", stats.incidents_false_alarm)}
        </div>
      )}
      {stats && (
        <p className="note">
          Collection success: {stats.collection.map((c) => `${c.source} ${(c.success_rate * 100).toFixed(1)}% of ${c.pulls} pulls`).join(", ") || "no pulls yet"}.
          Incidents are reviewed by a human before they count as real or false alarms.
        </p>
      )}

      <h2>Incident feed</h2>
      {incidents.length === 0 && <p className="note">No real-world incidents yet.</p>}
      {incidents.map((i) => (<Incident key={i.id} inc={i} selected={sel && sel.id === i.id} onSelect={() => setSel(i)} />))}
      {sel && (
        <div className="card" style={{ marginTop: 12 }}>
          <div className="k">Likely cause</div>
          <div>{sel.likely_cause}</div>
          <div className="k" style={{ marginTop: 12 }}>Blast radius (from dbt lineage)</div>
          <Assets assets={sel.affected_assets} />
        </div>
      )}

      <h2>Inject a fault</h2>
      <span className="label">CONTROLLED TEST: runs on a sandbox copy of the data, never on the real tables</span>
      <div className="btns">
        {Object.entries(faults).map(([k, v]) => (
          <button key={k} disabled={busy} onClick={() => inject(k)} title={v}>{k}</button>
        ))}
      </div>
      {trial && (
        <div className="card" style={{ marginTop: 12 }}>
          <div><b>{trial.result.fault_type}</b>: {trial.result.detected ? "detected" : "not detected"}
            {trial.result.detection_seconds != null && ` in ${trial.result.detection_seconds.toFixed(2)}s`}
            {trial.result.checks_fired.length > 0 && ` by ${trial.result.checks_fired.join(", ")}`}</div>
          {trial.incident && <div className="note" style={{ marginTop: 6 }}>{trial.incident.likely_cause}</div>}
          <div className="k" style={{ marginTop: 12 }}>Blast radius</div>
          <Assets assets={trial.incident && trial.incident.affected_assets} />
        </div>
      )}
    </main>
  );
}
