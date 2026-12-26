import React from "react";

// Bitemporal interval chart. Each row is one fact version. The solid bar is valid time (when it was true),
// the outlined bar is transaction time (when the system believed it). Dashed line = the service date.
const DAY = 86400000;
const parse = (s) => (s ? new Date(`${s.length === 10 ? s : s.slice(0, 10)}T00:00:00Z`).getTime() : null);

export default function Timeline({ rows, validAt, knownAsOf }) {
  if (!rows || rows.length === 0) return <p className="muted">No versions to plot.</p>;
  const now = Date.now();
  const starts = rows.flatMap((r) => [parse(r.valid_from), parse(r.recorded_from)]);
  const ends = rows.flatMap((r) => [parse(r.valid_to) || parse("2027-12-31"), parse(r.recorded_to) || now]);
  const min = Math.min(...starts) - 30 * DAY;
  const max = Math.max(...ends, parse(validAt) || 0) + 30 * DAY;
  const width = 720, left = 150, scale = (t) => left + ((t - min) / (max - min)) * (width - left - 20);
  const rowH = 46, height = rows.length * rowH + 40;
  const pos = (t) => scale(t);
  return (
    <svg className="timeline" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Valid time and transaction time timeline">
      {rows.map((r, i) => {
        const y = 20 + i * rowH;
        const vx = pos(parse(r.valid_from));
        const vw = Math.max(4, pos(parse(r.valid_to) || parse("2027-12-31")) - vx);
        const tx = pos(parse(r.recorded_from));
        const tw = Math.max(4, pos(parse(r.recorded_to) || now) - tx);
        return (
          <g key={r.fact_id} style={{ animationDelay: `${i * 80}ms` }} className="tl-row">
            <text x="0" y={y + 12} className="tl-label">{r.fact_id}</text>
            <text x="0" y={y + 28} className="tl-sub">{r.status} · {r.object_id}</text>
            <rect x={tx} y={y + 22} width={tw} height="8" rx="4" className="tt-bar" />
            <rect x={vx} y={y + 6} width={vw} height="12" rx="6" className={`vt-bar ${r.status}`} />
          </g>
        );
      })}
      {validAt && <line x1={pos(parse(validAt))} x2={pos(parse(validAt))} y1="10" y2={height - 20} className="marker" />}
      {knownAsOf && <line x1={pos(parse(knownAsOf))} x2={pos(parse(knownAsOf))} y1="10" y2={height - 20} className="marker known" />}
      <text x={left} y={height - 4} className="tl-sub">solid = valid time · outline = transaction time · dashed = service date (blue) and as-known date (amber)</text>
    </svg>
  );
}
