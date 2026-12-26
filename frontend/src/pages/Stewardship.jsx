import React, { useEffect, useState } from "react";
import { control } from "../api.js";

// Data steward workspace: record, correct, retract, resolve conflicts, register entities, and erasure.
function Notice({ children }) {
  return <div className="card notice fade-in">{children}</div>;
}

export default function Stewardship({ session }) {
  const roles = session?.principal?.roles || [];
  const isSteward = roles.includes("data_steward");
  const isCompliance = roles.includes("compliance_officer");
  const [member, setMember] = useState("M-1003");
  const [conflicts, setConflicts] = useState([]);
  const [log, setLog] = useState([]);
  const [msg, setMsg] = useState(null);
  const [fact, setFact] = useState({ subject_id: "M-1002", predicate: "enrolled_in", object_id: "PLN-GOLD-2025", value: "", valid_from: "2026-01-01", valid_to: "", source_id: "EDI-834-ENROLL", access_scope: "member:M-1002" });
  const [change, setChange] = useState({ target: "F-0002", field: "valid_from", value: "2025-03-01", reason: "Steward correction after employer letter" });
  const [entity, setEntity] = useState({ entity_id: "M-2001", name: "Synthetic Member Foxtrot", alias_system: "EDI-834", alias: "EDI-F-2001" });
  const [erase, setErase] = useState({ member: "M-2001", reason: "Member requested erasure (synthetic test)" });

  async function refreshConflicts() {
    if (!session) return;
    const res = await control.conflicts(session.token, member);
    setConflicts(res.ok ? res.data.conflicts : []);
    if (!res.ok) setMsg({ ok: false, text: res.data?.detail || "cannot read conflicts" });
  }

  useEffect(() => { refreshConflicts(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [session]);

  async function showResult(res, ok) {
    setMsg({ ok: res.ok, text: res.ok ? ok(res.data) : (res.data?.detail || `failed (${res.status})`) });
    refreshConflicts();
    const audit = await control.audit(session.token);
    if (audit.ok) setLog(audit.data.events.slice(0, 8));
  }

  async function record(e) {
    e.preventDefault();
    const body = { ...fact, valid_to: fact.valid_to || null, value: fact.value || null, source_version: 1 };
    showResult(await control.assert(session.token, body), (d) => `Recorded ${d.fact_id} (${d.predicate}, status ${d.status}).`);
  }

  async function correct(e) {
    e.preventDefault();
    const res = await control.correct(session.token, change.target, { changes: { [change.field]: change.value }, reason: change.reason });
    showResult(res, (d) => `Recorded ${d.fact_id} superseding ${d.supersedes_fact_id}. The old version is closed in transaction time, not deleted.`);
  }

  async function retract(factId) {
    const res = await control.retract(session.token, factId, { reason: "Steward retraction from the conflict queue" });
    showResult(res, (d) => `Retracted ${factId} with ${d.fact_id}. The original stays in history.`);
  }

  async function createEntity(e) {
    e.preventDefault();
    const res = await control.createEntity(session.token, { entity_id: entity.entity_id, entity_type: "member", name: entity.name, aliases: [[entity.alias_system, entity.alias]] });
    showResult(res, (d) => `Registered ${d.entity_id}. The name is encrypted with a member key.`);
  }

  async function eraseMember(e) {
    e.preventDefault();
    const res = await control.erase(session.token, erase.member, erase.reason);
    showResult(res, (d) => `Erasure ${d.outcome}: removed ${d.removed.join(", ")}. Kept ${d.kept.join(", ")}.`);
  }

  if (!session) return <Notice>Sign in as a data steward to use these forms.</Notice>;

  return (
    <section>
      <header className="page-head">
        <h1>Stewardship</h1>
        <p>Writes are appends. A correction supersedes a version, a retraction marks it as no longer in effect, and a conflict is resolved by retracting the side that is rejected.</p>
      </header>
      {!isSteward && <Notice>Your role ({roles.join(", ") || "none"}) cannot write. Sign in as ds-nguyen (data steward) to record, correct or retract facts.</Notice>}
      {msg && <div className={`card ${msg.ok ? "ok-card" : "error"} fade-in`}>{msg.text}</div>}

      <div className="grid-2">
        <form className="card form-grid" onSubmit={record}>
          <h3 className="span-2">Record a fact</h3>
          <label>Subject ID<input value={fact.subject_id} onChange={(e) => setFact({ ...fact, subject_id: e.target.value, access_scope: `member:${e.target.value}` })} /></label>
          <label>Predicate
            <select value={fact.predicate} onChange={(e) => setFact({ ...fact, predicate: e.target.value })}>
              <option>enrolled_in</option><option>authorized_for</option><option>in_network_with</option><option>includes_benefit</option>
            </select>
          </label>
          <label>Object ID<input value={fact.object_id} onChange={(e) => setFact({ ...fact, object_id: e.target.value })} /></label>
          <label>Value (optional)<input value={fact.value} onChange={(e) => setFact({ ...fact, value: e.target.value })} /></label>
          <label>Valid from<input type="date" value={fact.valid_from} onChange={(e) => setFact({ ...fact, valid_from: e.target.value })} /></label>
          <label>Valid to (blank = open)<input type="date" value={fact.valid_to} onChange={(e) => setFact({ ...fact, valid_to: e.target.value })} /></label>
          <label>Source<input value={fact.source_id} onChange={(e) => setFact({ ...fact, source_id: e.target.value })} /></label>
          <label>Access scope<input value={fact.access_scope} onChange={(e) => setFact({ ...fact, access_scope: e.target.value })} /></label>
          <div className="form-actions span-2"><button className="primary" disabled={!isSteward}>Record fact</button></div>
        </form>

        <form className="card form-grid" onSubmit={correct}>
          <h3 className="span-2">Correct or retract</h3>
          <label>Fact ID<input value={change.target} onChange={(e) => setChange({ ...change, target: e.target.value })} /></label>
          <label>Field
            <select value={change.field} onChange={(e) => setChange({ ...change, field: e.target.value })}>
              <option>valid_from</option><option>valid_to</option><option>value</option><option>object_id</option>
            </select>
          </label>
          <label>New value<input value={change.value} onChange={(e) => setChange({ ...change, value: e.target.value })} /></label>
          <label>Reason<input value={change.reason} onChange={(e) => setChange({ ...change, reason: e.target.value })} /></label>
          <div className="form-actions span-2">
            <button className="primary" disabled={!isSteward}>Record correction</button>
            <button type="button" disabled={!isSteward} onClick={() => retract(change.target)}>Retract this fact</button>
          </div>
        </form>
      </div>

      <div className="card">
        <div className="row-between">
          <h3>Conflict review queue</h3>
          <span><input value={member} onChange={(e) => setMember(e.target.value)} aria-label="conflict member" /> <button onClick={refreshConflicts}>Refresh</button></span>
        </div>
        {conflicts.length === 0 && <p className="muted">No overlapping contradictions for {member} as known now.</p>}
        {conflicts.map((c) => (
          <div key={c.fact_ids.join()} className="conflict fade-in">
            <div><b>{c.predicate}</b> overlap {c.overlap_valid_from} → {c.overlap_valid_to || "open"}</div>
            <div className="chips">
              {c.fact_ids.map((id, i) => (
                <button key={id} className="chip" disabled={!isSteward} onClick={() => retract(id)}>
                  Reject {id} ({c.values[i]})
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div className="grid-2">
        <form className="card form-grid" onSubmit={createEntity}>
          <h3 className="span-2">Register a member</h3>
          <label>Member ID<input value={entity.entity_id} onChange={(e) => setEntity({ ...entity, entity_id: e.target.value })} /></label>
          <label>Synthetic name<input value={entity.name} onChange={(e) => setEntity({ ...entity, name: e.target.value })} /></label>
          <label>Source system<input value={entity.alias_system} onChange={(e) => setEntity({ ...entity, alias_system: e.target.value })} /></label>
          <label>Alias<input value={entity.alias} onChange={(e) => setEntity({ ...entity, alias: e.target.value })} /></label>
          <div className="form-actions span-2"><button className="primary" disabled={!isSteward}>Register</button></div>
        </form>

        <form className="card form-grid" onSubmit={eraseMember}>
          <h3 className="span-2">Governed erasure (compliance)</h3>
          <label>Member ID<input value={erase.member} onChange={(e) => setErase({ ...erase, member: e.target.value })} /></label>
          <label>Basis<input value={erase.reason} onChange={(e) => setErase({ ...erase, reason: e.target.value })} /></label>
          <p className="span-2 muted small">Deletes the member key and aliases. Coverage history stays, linked only to the pseudonymous ID.</p>
          <div className="form-actions span-2"><button className="danger" disabled={!isCompliance}>Erase member identifiers</button></div>
        </form>
      </div>

      {log.length > 0 && (
        <div className="card table-wrap">
          <h3>Latest control-plane audit rows</h3>
          <table>
            <thead><tr><th>When</th><th>Principal</th><th>Action</th><th>Decision</th><th>Member</th></tr></thead>
            <tbody>{log.map((e) => (
              <tr key={e.event_id}><td className="mono">{e.event_time.slice(11, 19)}</td><td>{e.principal_id}</td><td>{e.action}</td><td>{e.decision}</td><td className="mono">{e.member_id || "–"}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
