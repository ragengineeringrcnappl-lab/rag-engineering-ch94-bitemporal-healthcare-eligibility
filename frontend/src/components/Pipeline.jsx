import React from "react";

// Animated stepper for the LangGraph workflow. Steps light up in order once the answer arrives.
export const PIPELINE_STEPS = [
  ["identity", "Identity", "Resolve references, surface ambiguity"],
  ["access_scope", "Access scope", "Role and member-scope gate"],
  ["temporal_graph", "Temporal graph", "Joins with valid + known-as-of tests"],
  ["conflicts", "Conflicts", "Overlapping contradictions"],
  ["retrieval", "RAG retrieval", "Effective-window documents in pgvector"],
  ["answer", "Answer", "Verdict with both qualifiers"],
  ["provenance", "Provenance", "Evidence, timeline, rejected edges"],
  ["audit", "Audit", "Append-only row for every question"],
];

export default function Pipeline({ active = -1, halted = false }) {
  return (
    <ol className="pipeline" aria-label="LangGraph workflow">
      {PIPELINE_STEPS.map(([key, label, sub], i) => {
        const state = active < 0 ? "idle" : i < active ? "done" : i === active ? "current" : "idle";
        const skipped = halted && i > 0 && i < 5;
        return (
          <li key={key} className={`step ${skipped ? "skipped" : state}`} style={{ animationDelay: `${i * 90}ms` }}>
            <span className="dot">{i + 1}</span>
            <span className="step-text"><b>{label}</b><small>{sub}</small></span>
          </li>
        );
      })}
    </ol>
  );
}
