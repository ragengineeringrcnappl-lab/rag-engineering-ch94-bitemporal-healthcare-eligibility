import React, { useEffect, useRef, useState } from "react";
import { data } from "../api.js";
import Counter from "../components/Counter.jsx";
import Pipeline, { PIPELINE_STEPS } from "../components/Pipeline.jsx";
import Timeline from "../components/Timeline.jsx";
import PathGraph from "../components/PathGraph.jsx";

const PRESETS = [
  { label: "Historical valid time (in network, 2025-06-01)", who: "ca-khan", q: { member_ref: "M-1001", provider_ref: "PRV-101", valid_at: "2025-06-01", known_as_of: "" } },
  { label: "Known as of 2025-02-01 (before correction)", who: "ms-rivera", q: { member_ref: "M-1001", provider_ref: "PRV-101", valid_at: "2025-02-15", known_as_of: "2025-02-01T00:00" } },
  { label: "Retroactive correction: current view differs", who: "ca-khan", q: { member_ref: "M-1001", provider_ref: "PRV-101", valid_at: "2025-01-15", known_as_of: "2025-02-01T00:00" } },
  { label: "Not yet effective provider (2026-03-01)", who: "ca-khan", q: { member_ref: "M-1002", provider_ref: "PRV-102", valid_at: "2026-03-01", known_as_of: "" } },
  { label: "Expired provider directory record", who: "ca-khan", q: { member_ref: "M-1001", provider_ref: "PRV-201", valid_at: "2025-06-01", known_as_of: "" } },
  { label: "Overlapping contradictory enrolment", who: "ca-khan", q: { member_ref: "M-1003", provider_ref: "PRV-101", valid_at: "2025-07-15", known_as_of: "" } },
  { label: "Ambiguous member alias (not guessed)", who: "ca-khan", q: { member_ref: "EDI-834:EDI-DUP-55", provider_ref: "PRV-101", valid_at: "2025-06-01", known_as_of: "" } },
  { label: "Member outside the caller's panel", who: "ms-rivera", q: { member_ref: "M-1003", provider_ref: "PRV-101", valid_at: "2025-05-15", known_as_of: "" } },
  { label: "Retracted authorization, as known before", who: "ca-khan", q: { question_type: "authorization", member_ref: "M-1004", benefit_ref: "BEN-PT", valid_at: "2025-07-01", known_as_of: "2025-06-15T00:00" } },
];

const VERDICT_CLASS = {
  in_network: "good", covered: "good", authorized: "good",
  not_in_network: "bad", not_covered: "bad", not_authorized: "bad",
  conflict_unresolved: "warn", ambiguous: "warn", erased: "warn", not_found: "warn", scope_denied: "bad",
};

function toIso(local) {
  if (!local) return undefined;
  return new Date(local.length === 16 ? `${local}:00Z` : local).toISOString();
}

export default function Ask({ session }) {
  const [form, setForm] = useState({ question_type: "in_network", member_ref: "M-1001", provider_ref: "PRV-101", benefit_ref: "BEN-PT", valid_at: "2025-06-01", known_as_of: "", engine: "graph" });
  const [question, setQuestion] = useState("Was the provider in network for the member on the service date?");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [step, setStep] = useState(-1);
  const timer = useRef(null);

  useEffect(() => () => clearInterval(timer.current), []);

  function set(name, value) { setForm((f) => ({ ...f, [name]: value })); }

  function applyPreset(p) {
    setForm((f) => ({ ...f, question_type: "in_network", ...p.q }));
    setQuestion(p.label);
    setResult(null);
    setError("");
  }

  async function submit(e) {
    e?.preventDefault();
    if (!session) return;
    setBusy(true); setError(""); setResult(null); setStep(0);
    let i = 0;
    clearInterval(timer.current);
    timer.current = setInterval(() => { i = Math.min(i + 1, PIPELINE_STEPS.length - 2); setStep(i); }, 260);
    const body = {
      question,
      question_type: form.question_type,
      member_ref: form.member_ref,
      valid_at: form.valid_at,
      engine: form.engine,
      ...(form.question_type === "in_network" ? { provider_ref: form.provider_ref } : {}),
      ...(form.question_type !== "in_network" ? { benefit_ref: form.benefit_ref } : {}),
      ...(form.known_as_of ? { known_as_of: toIso(form.known_as_of) } : {}),
    };
    const res = await data.ask(session.token, body);
    clearInterval(timer.current);
    setBusy(false);
    if (res.ok) { setResult(res.data); setStep(PIPELINE_STEPS.length); }
    else { setError(res.data?.detail?.detail || res.data?.detail || "request failed"); setStep(-1); }
  }

  const halted = result && ["ambiguous", "erased", "not_found", "scope_denied"].includes(result.verdict);
  const verdictCls = (v) => VERDICT_CLASS[v] || "";

  return (
    <section>
      <header className="page-head">
        <h1>Coverage questions</h1>
        <p>Ask with two clocks: <b>valid time</b> (the service date) and <b>transaction time</b> (what the system knew then). The answer shows both, with evidence.</p>
      </header>

      <div className="presets">
        {PRESETS.map((p) => (
          <button key={p.label} className="chip preset" onClick={() => applyPreset(p)}>{p.label}</button>
        ))}
      </div>

      <form className="card form-grid" onSubmit={submit}>
        <label className="span-2">Question
          <input value={question} onChange={(e) => setQuestion(e.target.value)} aria-label="question" />
        </label>
        <label>Question type
          <select value={form.question_type} onChange={(e) => set("question_type", e.target.value)} aria-label="question type">
            <option value="in_network">In network (member, provider)</option>
            <option value="benefit_coverage">Benefit covered (member, benefit)</option>
            <option value="authorization">Authorization (member, benefit)</option>
          </select>
        </label>
        <label>Member reference
          <input value={form.member_ref} onChange={(e) => set("member_ref", e.target.value)} aria-label="member reference" />
        </label>
        {form.question_type === "in_network" ? (
          <label>Provider reference
            <input value={form.provider_ref} onChange={(e) => set("provider_ref", e.target.value)} aria-label="provider reference" />
          </label>
        ) : (
          <label>Benefit
            <select value={form.benefit_ref} onChange={(e) => set("benefit_ref", e.target.value)} aria-label="benefit">
              <option value="BEN-PT">BEN-PT Physical therapy</option>
              <option value="BEN-PCP">BEN-PCP Primary care visits</option>
            </select>
          </label>
        )}
        <label>Valid time: service date
          <input type="date" value={form.valid_at} onChange={(e) => set("valid_at", e.target.value)} aria-label="valid at" />
        </label>
        <label>Transaction time: known as of (blank = now)
          <input type="datetime-local" value={form.known_as_of} onChange={(e) => set("known_as_of", e.target.value)} aria-label="known as of" />
        </label>
        <label>Engine
          <select value={form.engine} onChange={(e) => set("engine", e.target.value)} aria-label="engine">
            <option value="graph">Temporal graph (LangGraph)</option>
            <option value="relational">Relational baseline (SQL)</option>
          </select>
        </label>
        <div className="form-actions">
          <button className="primary" disabled={busy || !session} type="submit">{busy ? "Running workflow…" : "Ask"}</button>
          {!session && <span className="chip warn">Sign in to ask questions</span>}
          {session && <span className="chip subtle">Signed in as {session.principal.name}</span>}
        </div>
      </form>

      <div className="card">
        <h3>Workflow</h3>
        <Pipeline active={step} halted={halted} />
      </div>

      {error && <div className="card error">{error}</div>}

      {result && (
        <div className="fade-in">
          <div className="verdict-row">
            <div className={`card verdict ${verdictCls(result.verdict)}`}>
              <small>As known on {result.known_as_of.slice(0, 10)}</small>
              <div className="verdict-word">{result.verdict.replace(/_/g, " ")}</div>
              <small>valid time {result.valid_at}</small>
            </div>
            <div className={`card verdict ${verdictCls(result.current_verdict)}`}>
              <small>Current corrected view</small>
              <div className="verdict-word">{result.current_verdict.replace(/_/g, " ")}</div>
              <small>{result.current_verdict === result.verdict ? "same answer" : "differs: a later correction or retraction"}</small>
            </div>
            <div className="card stat"><small>Evidence edges</small><div className="big"><Counter value={result.evidence.length} /></div></div>
            <div className="card stat"><small>Rejected edges</small><div className="big"><Counter value={result.rejected.length} /></div></div>
            <div className="card stat"><small>Documents cited</small><div className="big"><Counter value={result.citations.length} /></div></div>
          </div>

          <div className="card answer">
            <h3>Answer</h3>
            <p>{result.answer}</p>
            <div className="chips">
              {result.qualifiers && <span className="chip">{result.qualifiers}</span>}
              <span className="chip subtle">request {result.request_id}</span>
              <span className="chip subtle">engine {result.engine}</span>
            </div>
          </div>

          {result.blocking_conflicts?.length > 0 && (
            <div className="card warn-card">
              <h3>Routed to a data steward</h3>
              {result.blocking_conflicts.map((c) => (
                <p key={c.fact_ids.join()}>{c.predicate}: {c.fact_ids.join(" vs ")} overlap from {c.overlap_valid_from}. The system did not choose a winner.</p>
              ))}
            </div>
          )}

          <div className="card">
            <h3>Evidence path (solid = used, dashed red = rejected by the temporal join)</h3>
            <PathGraph graph={result.graph} />
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Bitemporal timeline</h3>
              <Timeline rows={result.timeline} validAt={result.valid_at} knownAsOf={result.known_as_of.slice(0, 10)} />
            </div>
          </div>

          <div className="grid-2">
            <div className="card table-wrap">
              <h3>Evidence (source, version, intervals)</h3>
              <table>
                <thead><tr><th>Fact</th><th>Edge</th><th>Source</th><th>v</th><th>Valid</th><th>Recorded</th><th>Status</th></tr></thead>
                <tbody>
                  {result.evidence.map((e) => (
                    <tr key={e.fact_id}>
                      <td className="mono">{e.fact_id}</td>
                      <td>{e.predicate}</td>
                      <td>{e.source_id}</td>
                      <td>{e.source_version}</td>
                      <td className="mono">{e.valid_from} → {e.valid_to || "open"}</td>
                      <td className="mono">{e.recorded_from.slice(0, 10)} → {e.recorded_to ? e.recorded_to.slice(0, 10) : "open"}</td>
                      <td><span className={`chip ${e.status === "retracted" ? "warn" : "subtle"}`}>{e.status}</span></td>
                    </tr>
                  ))}
                  {result.evidence.length === 0 && <tr><td colSpan="7" className="muted">No evidence is returned for this outcome.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="card table-wrap">
              <h3>Rejected edges (temporal join)</h3>
              <table>
                <thead><tr><th>Fact</th><th>Edge</th><th>Reason</th></tr></thead>
                <tbody>
                  {result.rejected.map((r, i) => (
                    <tr key={`${r.fact_id}-${i}`} className="fade-in"><td className="mono">{r.fact_id}</td><td>{r.predicate}</td><td><span className="chip warn">{r.reason}</span></td></tr>
                  ))}
                  {result.rejected.length === 0 && <tr><td colSpan="3" className="muted">Nothing was rejected.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h3>Documents used (effective window and scope)</h3>
            <div className="persona-grid">
              {result.citations.map((c) => (
                <div key={c.doc_id} className="persona fade-in"><b>{c.doc_id}</b><span>{c.title} · v{c.version} · scope {c.access_scope}</span></div>
              ))}
              {result.citations.length === 0 && <span className="muted">No document passed the effective-window and scope filters.</span>}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
