import React from "react";

// Animated architecture diagram. Packets travel along the paths; nodes fade in.
const NODES = [
  { id: "ui", x: 30, y: 100, label: "React UI", sub: "nginx :80 (host 8203)" },
  { id: "ctl", x: 290, y: 30, label: "Control plane", sub: "FastAPI · ledger writes" },
  { id: "data", x: 290, y: 160, label: "Data plane", sub: "FastAPI · LangGraph" },
  { id: "pg", x: 550, y: 60, label: "PostgreSQL 17", sub: "pgvector · append-only" },
  { id: "emb", x: 550, y: 175, label: "Embeddings", sub: "text-embedding-3-large / local" },
];
const EDGES = [
  ["ui", "ctl", "/api/control"],
  ["ui", "data", "/api/data"],
  ["ctl", "pg", "facts"],
  ["data", "pg", "as-of reads + RAG"],
  ["data", "emb", "vectors"],
];

function center(id) {
  const n = NODES.find((x) => x.id === id);
  return { x: n.x + 95, y: n.y + 26 };
}

export default function Architecture() {
  return (
    <svg className="arch" viewBox="0 0 780 250" role="img" aria-label="Architecture diagram">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" fill="#64748b" />
        </marker>
      </defs>
      {EDGES.map(([a, b, label], i) => {
        const p = center(a);
        const q = center(b);
        const id = `edge-${i}`;
        return (
          <g key={id}>
            <path id={id} d={`M${p.x},${p.y} C${(p.x + q.x) / 2},${p.y} ${(p.x + q.x) / 2},${q.y} ${q.x},${q.y}`}
              fill="none" stroke="#94a3b8" strokeWidth="2" markerEnd="url(#arrow)" className="arch-edge" />
            <circle r="5" fill="#6366f1" className="packet">
              <animateMotion dur={`${2.2 + i * 0.4}s`} repeatCount="indefinite" begin={`${i * 0.5}s`}>
                <mpath href={`#${id}`} />
              </animateMotion>
            </circle>
            <text x={(p.x + q.x) / 2} y={(p.y + q.y) / 2 - 6} textAnchor="middle" className="arch-label">{label}</text>
          </g>
        );
      })}
      {NODES.map((n, i) => (
        <g key={n.id} transform={`translate(${n.x},${n.y})`}>
          <g className="arch-node" style={{ animationDelay: `${i * 120}ms` }}>
            <rect width="190" height="52" rx="12" />
            <text x="95" y="22" textAnchor="middle" className="arch-title">{n.label}</text>
            <text x="95" y="40" textAnchor="middle" className="arch-sub">{n.sub}</text>
          </g>
        </g>
      ))}
    </svg>
  );
}
