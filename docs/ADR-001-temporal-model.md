# ADR-001: Bitemporal ledger with a temporal graph traversal, instead of a PRD-baseline relational validity table

Status: Accepted for this chapter. Synthetic data only.

## Context

The PRD baseline stores eligibility as one relational table of enrolments, network contracts and authorisations, each with
a valid-from and valid-to date. A question such as "was provider PRV-101 in network for member M-1001 on 2025-06-01?" becomes a
SQL join on the member, the plan and the provider, filtered by the service date.

That baseline cannot answer the questions a plan auditor asks:

1. What did the system believe on a given date? A correction made in February that moves an effective date back to January
   must not rewrite the answer that was given in January.
2. Which rows were rejected, and why? An answer with no explanation of the excluded evidence cannot be audited.
3. Which facts conflict? Two enrolments in different plans for the same valid period must surface as a conflict, not as an
   arbitrary winner.
4. Can a member be erased without losing the audit trail?

Updating rows in place loses (1). Deleting rows loses (2) and (4).

## Decision

1. **Bitemporal fact ledger.** Each fact has valid time (`valid_from`, `valid_to`, DATE, half-open) and transaction time
   (`recorded_from`, `recorded_to`, TIMESTAMPTZ). Corrections and retractions insert a new row with `supersedes_fact_id`
   and close the target's `recorded_to` exactly once. A PostgreSQL trigger (`guard_temporal_facts`) allows only that change.
   Facts are never updated in place and never deleted (`guard_append_only`).
2. **Temporal graph traversal.** Questions are answered by traversing fixed path specifications (`PATH_SPECS` in
   `backend/app/temporal/graph.py`). Each candidate edge is either accepted or rejected with a reason
   (`not_yet_recorded`, `superseded_as_of_known_time`, `not_yet_effective`, `expired`, `retracted`, `value_mismatch`).
   The provenance agent returns both accepted and rejected edges.
3. **Derived conflicts.** Functional predicates (one enrolment per member at a time, one authorisation value) produce
   conflicts. A blocking conflict yields the verdict `conflict_unresolved` and is routed to a data steward.
4. **LangGraph workflow** (identity, access scope, temporal graph, conflicts, retrieval, answer, provenance, audit), with halt
   routing for ambiguous identities, erased members, and scope denials.
5. **Crypto-erasure** of member identifiers: a per-member data key is wrapped by a key encryption key. Erasure deletes the
   key and sets the display name to NULL. The ledger keeps pseudonymous rows, so the audit trail remains.

## Alternatives considered

| Option | Keeps history | Explains rejections | Handles conflicts | Cost |
|---|---|---|---|---|
| PRD baseline: single relational validity table with updates | No | No | No (last write wins) | Lowest |
| Relational SQL self-join over an append-only table (`engine=relational`) | Yes | Partly (SQL cannot return rejected rows without extra queries) | Not in the baseline path | Low |
| Bitemporal ledger plus graph traversal (chosen) | Yes, both times | Yes, per edge | Yes, derived and blocking | Higher: more code, trigger guards, traversal logic |
| External graph database | Yes | Yes | Yes | Operational cost of a second store, not needed at this data size |

## Consequences

- Verdicts are reproducible for any (valid time, known time) pair. The UI and API both show the "as known" verdict and the
  "current" verdict when they differ.
- The relational SQL baseline is kept in `backend/app/db/relational_baseline.py` so the two engines can be compared on the
  same questions. On the 24-query evaluation set both engines return the expected verdict, and they agree on all 21 queries
  that the baseline can express (see `docs/evaluation-report.md`). The baseline does not check conflicts or scopes, so the
  result shows the join logic is equivalent here, not that the baseline is sufficient for audit.
- Writes are heavier: each correction is two row operations and needs the transaction lock in `PgLedger`.
- Erasure is simplified: the KEK is read from an environment variable, not a managed key vault.

## Verification

- Unit tests cover the bitemporal rules, the graph, conflicts and access (see `backend/tests/`).
- Live tests (`LIVE_STACK=1`) check the append-only triggers in PostgreSQL and parity between the graph and relational
  engines on the evaluation set.
