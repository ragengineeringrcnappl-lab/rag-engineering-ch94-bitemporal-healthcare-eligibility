# Evaluation report: Chapter 94 temporal coverage questions

All numbers below come from one run of `scripts/run_eval.py` against the live Docker Compose stack on the author's
workstation (Docker Desktop, macOS). The raw output is in `docs/evaluation-results.json`. The run was sequential, one request
at a time, after the stack had been up for a while, so the latency figures are indicative, not a benchmark.

## Dataset

- `backend/data/fixtures/eval_queries.json`: 24 hand-written queries (EQ-01 to EQ-24) over the synthetic ledger seeded by
  `ledger_seed.json` (18 replayed operations, including a retroactive correction, a retraction, a conflict, a
  correction from approved to denied, a not-yet-effective fact and an expired fact).
- Query types: in_network 17, benefit_coverage 3, authorization 4.
- Expected verdicts were derived by hand from the seed operations, before the run. Two query expectations were corrected
  during development (EQ-06 and EQ-07 use member M-1002, because M-1001 is not enrolled in 2026). This was a fixture bug,
  not a tuning of the engine to the answers.
- Data is synthetic. No real member, provider or claims data is used.

## Results

| Measure | Graph engine (LangGraph) | Relational baseline (SQL self-join) |
|---|---|---|
| Queries with expected verdict | 24 / 24 (100%) | 24 / 24 (100%) |
| Errors (non-200 responses) | 0 | 0 |
| Agreement between engines | 21 of 21 comparable queries | (same) |
| Latency p50 | 13.6 ms | 11.6 ms |
| Latency p95 | 20.9 ms | 17.4 ms |
| Latency mean | 14.4 ms | 12.4 ms |

Comparable queries exclude `scope_denied` (2) and `conflict_unresolved` (1), because the baseline has no scope or conflict
check. Those three queries are answered by the graph engine only.

## What this does and does not show

- The graph engine returns the expected verdict on every query, including the conflict and scope cases.
- The two engines agree wherever the baseline can be compared. The join logic is equivalent on this set.
- The 24-query set is small and was written by the same author as the engine. It does not measure recall on unseen
  questions, retrieval quality for benefit documents, or answer phrasing. The offline test
  `test_offline_graph_engine_matches_every_expected_verdict` runs the same set without Docker.
- The graph engine adds about 2 ms at p50 on this set. That is the cost of recording rejected edges and the workflow steps.
- Latency was measured on one machine with a small dataset. Expect different numbers on Azure.

## Reproduce

```
docker compose up -d
python scripts/run_eval.py          # writes docs/evaluation-results.json
```
