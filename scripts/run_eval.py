"""Run the evaluation set against the live stack and report measured numbers.

For every query in backend/data/fixtures/eval_queries.json this script asks the data plane twice:
once with engine=graph (the LangGraph temporal traversal) and once with engine=relational (the SQL
self-join baseline). It compares each verdict with the hand-derived expectation and times each call.

Usage (stack running with docker compose up -d):
    python scripts/run_eval.py                 # prints a table, writes docs/evaluation-results.json
    python scripts/run_eval.py --no-write      # print only

Requires httpx. Synthetic data only.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "backend" / "data" / "fixtures" / "eval_queries.json"
OUT = ROOT / "docs" / "evaluation-results.json"
CONTROL = "http://localhost:8106"
DATA = "http://localhost:8107"
# Verdicts for which the relational baseline has no equivalent (it has no conflict or scope check).
BASELINE_SKIP = {"scope_denied", "conflict_unresolved"}


def login(principal: str) -> dict[str, str]:
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"principal_id": principal}, timeout=15)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def ask(headers: dict[str, str], q: dict, engine: str) -> tuple[dict | None, float, int]:
    body = {
        "question": f"Eval {q['id']}: {q['type']} coverage question for the evaluation set",
        "question_type": q["type"],
        "member_ref": q["member_id"],
        "valid_at": q["valid_at"],
        "known_as_of": q["known_as_of"],
        "engine": engine,
    }
    if q.get("provider_id"):
        body["provider_ref"] = q["provider_id"]
    if q.get("benefit_id"):
        body["benefit_ref"] = q["benefit_id"]
    started = time.perf_counter()
    r = httpx.post(f"{DATA}/v1/temporal-query", json=body, headers=headers, timeout=60)
    elapsed_ms = (time.perf_counter() - started) * 1000
    return (r.json() if r.status_code == 200 else None), elapsed_ms, r.status_code


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1))))
    return ordered[k]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-write", action="store_true", help="print results without writing the JSON file")
    args = parser.parse_args()

    queries = json.loads(EVAL.read_text(encoding="utf-8"))["queries"]
    tokens: dict[str, dict[str, str]] = {}
    rows = []
    graph_ms: list[float] = []
    relational_ms: list[float] = []
    graph_ok = relational_ok = 0
    baseline_compared = baseline_agree = 0
    errors = 0

    for q in queries:
        principal = q["principal"]
        tokens.setdefault(principal, login(principal))
        graph, g_ms, g_status = ask(tokens[principal], q, "graph")
        relational, r_ms, r_status = ask(tokens[principal], q, "relational")
        if graph is None or relational is None:
            errors += 1
        g_verdict = graph["verdict"] if graph else f"HTTP {g_status}"
        r_verdict = relational["verdict"] if relational else f"HTTP {r_status}"
        graph_ms.append(g_ms)
        relational_ms.append(r_ms)
        graph_ok += g_verdict == q["expected"]
        relational_ok += r_verdict == q["expected"]
        if q["expected"] not in BASELINE_SKIP and relational is not None:
            baseline_compared += 1
            baseline_agree += g_verdict == r_verdict
        rows.append({
            "id": q["id"], "type": q["type"], "principal": principal, "expected": q["expected"],
            "graph_verdict": g_verdict, "relational_verdict": r_verdict,
            "graph_ms": round(g_ms, 1), "relational_ms": round(r_ms, 1),
        })

    total = len(queries)
    summary = {
        "queries": total,
        "graph_accuracy": round(graph_ok / total, 4),
        "graph_correct": graph_ok,
        "relational_accuracy_on_expected": round(relational_ok / total, 4),
        "relational_correct": relational_ok,
        "relational_comparable_queries": baseline_compared,
        "relational_agrees_with_graph": baseline_agree,
        "errors": errors,
        "graph_latency_ms": {"p50": round(statistics.median(graph_ms), 1), "p95": round(percentile(graph_ms, 95), 1),
                             "mean": round(statistics.mean(graph_ms), 1)},
        "relational_latency_ms": {"p50": round(statistics.median(relational_ms), 1),
                                  "p95": round(percentile(relational_ms, 95), 1),
                                  "mean": round(statistics.mean(relational_ms), 1)},
    }

    print(f"{'id':6} {'type':17} {'expected':20} {'graph':20} {'relational':20} {'g ms':>8} {'r ms':>8}")
    for r in rows:
        print(f"{r['id']:6} {r['type']:17} {r['expected']:20} {r['graph_verdict']:20} "
              f"{r['relational_verdict']:20} {r['graph_ms']:8.1f} {r['relational_ms']:8.1f}")
    print(json.dumps(summary, indent=2))

    if not args.no_write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {OUT}")
    return 0 if graph_ok == total and errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
