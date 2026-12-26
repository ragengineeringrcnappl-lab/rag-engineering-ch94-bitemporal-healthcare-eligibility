import React, { useEffect, useState } from "react";
import { control } from "./api.js";
import Ask from "./pages/Ask.jsx";
import Ledger from "./pages/Ledger.jsx";
import Stewardship from "./pages/Stewardship.jsx";
import Audit from "./pages/Audit.jsx";
import ApiReference from "./pages/ApiReference.jsx";
import KnowledgeBase from "./pages/KnowledgeBase.jsx";
import CheckUnderstanding from "./pages/CheckUnderstanding.jsx";

const MENU = [
  { key: "ask", label: "Coverage questions", icon: "◎" },
  { key: "ledger", label: "Fact ledger", icon: "▤" },
  { key: "steward", label: "Stewardship", icon: "✎" },
  { key: "audit", label: "Audit trail", icon: "☰" },
  { key: "api", label: "API reference", icon: "</>" },
];

// Knowledge Base group. Order matters: About, Glossary, Tools & Frameworks, Explain the Code.
const KB_MENU = [
  { key: "kb-about", label: "About this Project", icon: "ⓘ" },
  { key: "kb-glossary", label: "Term Glossary", icon: "Aa" },
  { key: "kb-tools", label: "Tools & Frameworks", icon: "⚙" },
  { key: "kb-code", label: "Explain the Code", icon: "{ }" },
];

export default function App() {
  const [view, setView] = useState("ask");
  const [principals, setPrincipals] = useState([]);
  const [session, setSession] = useState(null);
  const [message, setMessage] = useState("signing in…");
  const [menuOpen, setMenuOpen] = useState(true);

  useEffect(() => {
    control.principals().then((res) => {
      if (res.ok) setPrincipals(res.data.principals);
      else setMessage("control service unreachable");
    });
  }, []);

  useEffect(() => {
    if (principals.length) signIn("ca-khan");
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [principals.length]);

  async function signIn(id) {
    const res = await control.login(id);
    if (res.ok) {
      setSession({ token: res.data.access_token, principal: res.data.principal });
      setMessage("");
    } else {
      setSession(null);
      setMessage(res.data?.detail || "sign-in failed");
    }
  }

  function Item({ item }) {
    const active = view === item.key;
    return (
      <button className={`nav-item ${active ? "active" : ""}`} onClick={() => setView(item.key)}>
        <span className="nav-icon">{item.icon}</span>
        <span>{item.label}</span>
      </button>
    );
  }

  const kbActive = KB_MENU.some((k) => k.key === view);
  const roles = session?.principal?.roles || [];

  return (
    <div className={`shell ${menuOpen ? "" : "collapsed"}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="logo">EH</div>
          <div>
            <div className="brand-title">Coverage History Explorer</div>
            <div className="brand-sub">Chapter 94 · Bitemporal RAG</div>
          </div>
        </div>

        <nav className="menu">
          <div className="menu-label">Workspace</div>
          {MENU.map((item) => <Item key={item.key} item={item} />)}

          <div className="menu-label">Knowledge Base</div>
          <div className={`kb-group ${kbActive ? "open" : ""}`}>
            {KB_MENU.map((item) => <Item key={item.key} item={item} />)}
          </div>
        </nav>

        <div className="menu-bottom">
          <button className={`nav-item ${view === "check" ? "active" : ""}`} onClick={() => setView("check")}>
            <span className="nav-icon">✓</span>
            <span>Check My Understanding</span>
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="ghost" onClick={() => setMenuOpen(!menuOpen)} aria-label="toggle menu">☰</button>
          <div className="signin">
            <select value={session?.principal?.sub || ""} onChange={(e) => signIn(e.target.value)} aria-label="demo identity">
              {principals.map((p) => <option key={p.sub} value={p.sub}>{p.name}</option>)}
            </select>
            {session ? (
              <span className="chip">{session.principal.name} · {roles.join(", ") || "no roles"}</span>
            ) : (
              <span className="chip warn">{message}</span>
            )}
            <span className="chip subtle"><a href="http://localhost:8106/docs" target="_blank" rel="noreferrer">Control Swagger</a></span>
            <span className="chip subtle"><a href="http://localhost:8107/docs" target="_blank" rel="noreferrer">Data Swagger</a></span>
          </div>
        </header>

        <main className="content" key={view}>
          {view === "ask" && <Ask session={session} />}
          {view === "ledger" && <Ledger session={session} />}
          {view === "steward" && <Stewardship session={session} />}
          {view === "audit" && <Audit session={session} />}
          {view === "api" && <ApiReference />}
          {view.startsWith("kb-") && <KnowledgeBase section={view} />}
          {view === "check" && <CheckUnderstanding />}
        </main>
      </div>
    </div>
  );
}
