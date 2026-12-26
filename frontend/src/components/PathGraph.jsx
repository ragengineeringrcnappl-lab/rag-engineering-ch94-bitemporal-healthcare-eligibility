import React from "react";

// Explainable path: the member's edges to plans and providers, animated in order.
const KIND = { member: "#6366f1", plan: "#14b8a6", provider: "#f59e0b", benefit: "#8b5cf6", unknown: "#64748b" };

export default function PathGraph({ graph }) {
  const nodes = graph?.nodes || [];
  const edges = graph?.edges || [];
  if (nodes.length === 0) return <p className="muted">No path was traversed for this question.</p>;
  const order = ["member", "plan", "provider", "benefit", "unknown"];
  const sorted = [...nodes].sort((a, b) => order.indexOf(a.type) - order.indexOf(b.type));
  const pos = Object.fromEntries(sorted.map((n, i) => [n.id, { x: 110 + i * 250, y: 64 }]));
  return (
    <svg className="path-graph" viewBox={`0 0 ${Math.max(720, 220 + sorted.length * 250)} 190`} role="img" aria-label="Evidence path">
      {edges.map((e, i) => {
        const a = pos[e.from], b = pos[e.to];
        if (!a || !b) return null;
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - 24 };
        return (
          <g key={`${e.fact_id}-${i}`} className="pg-edge" style={{ animationDelay: `${i * 250}ms` }}>
            <line x1={a.x + 36} y1={a.y} x2={b.x - 36} y2={b.y} stroke={e.status === "rejected" || e.status === "retracted" ? "#dc2626" : "#334155"} strokeWidth="2.5" strokeDasharray={e.status === "rejected" ? "3 5" : "6 4"} className="pg-line" />
            <text x={mid.x} y={mid.y} textAnchor="middle" className="pg-label">{e.predicate} · {e.fact_id}</text>
            {e.status === "rejected" && <text x={mid.x} y={mid.y + 14} textAnchor="middle" className="pg-reject">rejected: {e.reason}</text>}
          </g>
        );
      })}
      {sorted.map((n, i) => (
        <g key={n.id} transform={`translate(${pos[n.id].x - 36},${pos[n.id].y - 36})`}>
        <g className="pg-node" style={{ animationDelay: `${i * 120}ms` }}>
          <circle cx="36" cy="36" r="36" fill={KIND[n.type] || KIND.unknown} />
          <text x="36" y="41" textAnchor="middle" className="pg-id" style={{ fontSize: n.id.length > 8 ? 8.5 : 12 }}>{n.id}</text>
          <text x="36" y="104" textAnchor="middle" className="pg-caption">{(n.label || "").slice(0, 30)}</text>
          <text x="36" y="122" textAnchor="middle" className="pg-type">{n.type}</text>
        </g>
        </g>
      ))}
    </svg>
  );
}
