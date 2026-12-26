import React, { useEffect, useState } from "react";
import { control } from "../api.js";

// Audit trail: question hashes, decisions and verdicts, plus the fact event log. Auditors only.
export default function Audit({ session }) {
  const [events, setEvents] = useState([]);
  const [facts, setFacts] = useState([]);
  const [error, setError] = useState("");
  const allowed = session?.principal?.roles?.some((r) => ["claims_auditor", "compliance_officer"].includes(r));

  useEffect(() => {
    if (!session || !allowed) return;
    Promise.all([control.audit(session.token), control.events(session.token)]).then(([a, f]) => {
      if (a.ok) setEvents(a.data.events);
      else setError(a.data?.detail || "cannot read audit");
      if (f.ok) setFacts(f.data.events);
    });
  }, [session, allowed]);

  if (!session) return <div className="card notice">Sign in as an auditor to read the audit trail.</div>;
  if (!allowed) return <div className="card notice">Your role cannot read the audit trail. Sign in as ca-khan (claims auditor) or co-patel (compliance).</div>;

  return (
    <section>
      <header className="page-head">
        <h1>Audit trail</h1>
        <p>One row for every question and every write. Questions are stored as SHA-256 hashes. No question text, and no document text, is kept.</p>
      </header>
      {error && <div className="card error">{error}</div>}
      <div className="card table-wrap">
        <h3>Decisions</h3>
        <table>
          <thead><tr><th>Time</th><th>Service</th><th>Principal</th><th>Action</th><th>Decision</th><th>Verdict</th><th>Member</th><th>Valid</th><th>Question hash</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.event_id} className="fade-in">
                <td className="mono">{e.event_time.slice(0, 19).replace("T", " ")}</td>
                <td>{e.service}</td><td>{e.principal_id}</td><td>{e.action}</td>
                <td><span className={`chip ${e.decision === "deny" ? "warn" : "subtle"}`}>{e.decision}</span></td>
                <td>{e.verdict || "–"}</td><td className="mono">{e.member_id || "–"}</td><td className="mono">{e.valid_at || "–"}</td>
                <td className="mono">{e.question_sha256 ? `${e.question_sha256.slice(0, 12)}…` : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card table-wrap">
        <h3>Fact event log</h3>
        <table>
          <thead><tr><th>Time</th><th>Action</th><th>Fact</th><th>Related</th><th>Actor</th><th>Reason</th></tr></thead>
          <tbody>
            {facts.map((e) => (
              <tr key={e.event_id}><td className="mono">{String(e.recorded_at).slice(0, 19).replace("T", " ")}</td><td>{e.action}</td><td className="mono">{e.fact_id}</td><td className="mono">{e.related_fact_id || "–"}</td><td>{e.actor}</td><td>{e.reason || "–"}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
