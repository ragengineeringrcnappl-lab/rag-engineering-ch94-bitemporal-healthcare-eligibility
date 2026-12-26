import React, { useEffect, useState } from "react";
import { control } from "../api.js";
import Timeline from "../components/Timeline.jsx";

// Fact ledger explorer: query the bitemporal table as of two clocks and inspect any fact's versions.
export default function Ledger({ session }) {
  const [subject, setSubject] = useState("M-1001");
  const [validAt, setValidAt] = useState("2025-02-15");
  const [known, setKnown] = useState("2025-02-01T00:00");
  const [rows, setRows] = useState([]);
  const [current, setCurrent] = useState([]);
  const [selected, setSelected] = useState(null);
  const [history, setHistory] = useState(null);
  const [msg, setMsg] = useState("");

  async function load() {
    if (!session) return;
    const asKnown = new Date(`${known}:00Z`).toISOString();
    const [a, b] = await Promise.all([
      control.facts(session.token, { subject_id: subject, valid_at: validAt, known_as_of: asKnown }),
      control.facts(session.token, { subject_id: subject, valid_at: validAt }),
    ]);
    if (!a.ok) { setMsg(a.data?.detail || "could not load facts"); setRows([]); return; }
    setMsg("");
    setRows(a.data.facts);
    setCurrent(b.ok ? b.data.facts : []);
  }

  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [session]);

  async function open(fact) {
    setSelected(fact.fact_id);
    const res = await control.history(session.token, fact.fact_id);
    setHistory(res.ok ? res.data : null);
  }

  return (
    <section>
      <header className="page-head">
        <h1>Fact ledger</h1>
        <p>Every row is a version. Filter by service date (valid time) and by the instant the system knew it (transaction time). Superseded versions are kept.</p>
      </header>
      <div className="card form-grid">
        <label>Subject ID<input value={subject} onChange={(e) => setSubject(e.target.value)} aria-label="subject id" /></label>
        <label>Valid time (service date)<input type="date" value={validAt} onChange={(e) => setValidAt(e.target.value)} aria-label="ledger valid at" /></label>
        <label>Known as of<input type="datetime-local" value={known} onChange={(e) => setKnown(e.target.value)} aria-label="ledger known as of" /></label>
        <div className="form-actions"><button className="primary" onClick={load}>Query as of</button>{msg && <span className="chip warn">{msg}</span>}</div>
      </div>

      <div className="grid-2">
        <div className="card table-wrap">
          <h3>Visible as known at {known.replace("T", " ")} for service date {validAt}</h3>
          <table>
            <thead><tr><th>Fact</th><th>Predicate</th><th>Object</th><th>Value</th><th>Valid</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((f) => (
                <tr key={f.fact_id} className="clickable" onClick={() => open(f)}>
                  <td className="mono">{f.fact_id}</td><td>{f.predicate}</td><td>{f.object_id}</td><td>{f.value || "–"}</td>
                  <td className="mono">{f.valid_from} → {f.valid_to || "open"}</td><td><span className="chip subtle">{f.status}</span></td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan="6" className="muted">No version is visible on both clocks.</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="card table-wrap">
          <h3>Current belief for the same service date</h3>
          <table>
            <thead><tr><th>Fact</th><th>Predicate</th><th>Object</th><th>Valid</th></tr></thead>
            <tbody>
              {current.map((f) => (
                <tr key={f.fact_id} className="clickable" onClick={() => open(f)}><td className="mono">{f.fact_id}</td><td>{f.predicate}</td><td>{f.object_id}</td><td className="mono">{f.valid_from} → {f.valid_to || "open"}</td></tr>
              ))}
              {current.length === 0 && <tr><td colSpan="4" className="muted">Nothing is currently believed for this date.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {history && (
        <div className="card fade-in">
          <h3>Version history of {selected}</h3>
          <Timeline rows={history.versions} validAt={validAt} knownAsOf={known.slice(0, 10)} />
          <div className="table-wrap">
            <table>
              <thead><tr><th>Event</th><th>Fact</th><th>Related</th><th>Actor</th><th>When</th><th>Reason</th></tr></thead>
              <tbody>
                {history.events.map((e) => (
                  <tr key={e.event_id}><td><span className="chip subtle">{e.action}</span></td><td className="mono">{e.fact_id}</td><td className="mono">{e.related_fact_id || "–"}</td><td>{e.actor}</td><td className="mono">{String(e.recorded_at).slice(0, 19)}</td><td>{e.reason || "–"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
