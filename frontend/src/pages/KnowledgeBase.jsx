import React, { useState } from "react";
import Architecture from "../components/Architecture.jsx";
import { ABOUT, GLOSSARY, TOOLS, CODE_GUIDE } from "../content/kb.js";

export default function KnowledgeBase({ section }) {
  if (section === "kb-about") return <About />;
  if (section === "kb-glossary") return <Glossary />;
  if (section === "kb-tools") return <Tools />;
  return <Code />;
}

function About() {
  return (
    <section>
      <header className="page-head"><h1>{ABOUT.title}</h1><p>{ABOUT.summary}</p></header>
      <div className="card"><Architecture /></div>
      <div className="grid-2">
        <div className="card"><h3>Goals</h3><ul className="bullets">{ABOUT.goals.map((g) => <li key={g}>{g}</li>)}</ul></div>
        <div className="card"><h3>Architecture</h3><ul className="bullets">{ABOUT.architecture.map((g) => <li key={g}>{g}</li>)}</ul></div>
      </div>
      <div className="card">
        <h3>Personas</h3>
        <div className="persona-grid">
          {ABOUT.personas.map(([name, text], i) => (
            <div key={name} className="persona fade-in" style={{ animationDelay: `${i * 70}ms` }}><b>{name}</b><span>{text}</span></div>
          ))}
        </div>
      </div>
      <div className="card table-wrap">
        <h3>Acceptance criteria and where they are shown</h3>
        <table>
          <thead><tr><th>Criterion</th><th>Requirement</th><th>Evidence in this project</th></tr></thead>
          <tbody>{ABOUT.acceptance.map(([a, b, c]) => <tr key={a}><td><b>{a}</b></td><td>{b}</td><td className="muted">{c}</td></tr>)}</tbody>
        </table>
      </div>
      <div className="card table-wrap">
        <h3>Verdict vocabulary</h3>
        <table>
          <thead><tr><th>Verdict</th><th>Meaning</th></tr></thead>
          <tbody>{ABOUT.verdicts.map(([a, b]) => <tr key={a}><td className="mono">{a}</td><td>{b}</td></tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}

function Glossary() {
  const [q, setQ] = useState("");
  const rows = GLOSSARY.filter(([term, def]) => `${term} ${def}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <section>
      <header className="page-head"><h1>Term Glossary</h1><p>Terms used in the code, the database and the UI. Search to filter.</p></header>
      <input className="search" placeholder="Search terms" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="glossary">
        {rows.map(([term, def], i) => (
          <div key={term} className="card gloss fade-in" style={{ animationDelay: `${Math.min(i, 12) * 30}ms` }}>
            <b>{term}</b><p>{def}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

function Tools() {
  return (
    <section>
      <header className="page-head"><h1>Tools &amp; Frameworks</h1><p>Every technology used in the project and where it lives in the code.</p></header>
      <div className="card table-wrap">
        <table>
          <thead><tr><th>Technology</th><th>Used for</th><th>Where in the code</th></tr></thead>
          <tbody>{TOOLS.map(([a, b, c], i) => <tr key={a} className="fade-in" style={{ animationDelay: `${i * 30}ms` }}><td><b>{a}</b></td><td>{b}</td><td className="mono">{c}</td></tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}

function Code() {
  return (
    <section>
      <header className="page-head"><h1>Explain the Code</h1><p>{CODE_GUIDE.intro}</p></header>
      <ol className="code-steps">
        {CODE_GUIDE.steps.map(([title, body], i) => (
          <li key={title} className="card code-step fade-in" style={{ animationDelay: `${i * 70}ms` }}>
            <b>{title}</b><p>{body}</p>
          </li>
        ))}
      </ol>
      <div className="card">
        <h3>Invariants the tests check</h3>
        <ul className="bullets">{CODE_GUIDE.invariants.map((x) => <li key={x}>{x}</li>)}</ul>
      </div>
    </section>
  );
}
