"""Relational temporal baseline for the evaluation.

The same question as the graph traversal, written as one SQL self-join with explicit temporal
predicates on both timelines. It is the comparison point in docs/evaluation-report.md. It does not
produce rejected-edge explanations, so the graph engine remains the default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.temporal.graph import TraversalResult

_VISIBLE = ("e.valid_from <= %(v)s AND (e.valid_to IS NULL OR %(v)s < e.valid_to) "
            "AND e.recorded_from <= %(k)s AND (e.recorded_to IS NULL OR %(k)s < e.recorded_to) "
            "AND e.status <> 'retracted'")


def _scope_clause(principal) -> tuple[str, dict[str, Any]]:
    allowed = [s for s in principal.scopes if s != "member:*"]
    wildcard = "member:*" in principal.scopes
    return ("(e.access_scope = ANY(%(scopes)s) OR (%(wild)s AND e.access_scope LIKE 'member:%%'))",
            {"scopes": allowed, "wild": wildcard})


@dataclass
class RelationalBaseline:
    pool: Any
    ledger: Any

    def match(self, question_type: str, member_id: str, targets: dict[str, str], valid_at: date,
              known_as_of: datetime, principal) -> TraversalResult:
        scope_sql, scope_params = _scope_clause(principal)
        params: dict[str, Any] = {"m": member_id, "v": valid_at, "k": known_as_of, **scope_params}
        if question_type == "in_network":
            params["p"] = targets.get("provider_id")
            sql = f"""SELECT e1.fact_id AS f1, e2.fact_id AS f2
                FROM temporal_facts e1
                JOIN temporal_facts e2 ON e2.object_id = e1.object_id AND e2.predicate = 'in_network_with'
                WHERE e1.subject_id = %(m)s AND e1.predicate = 'enrolled_in'
                  AND e2.subject_id = %(p)s
                  AND {_VISIBLE.replace('e.', 'e1.')} AND {_VISIBLE.replace('e.', 'e2.')}
                  AND {scope_sql.replace('e.', 'e1.')} AND {scope_sql.replace('e.', 'e2.')}"""
        elif question_type == "benefit_coverage":
            params["b"] = targets.get("benefit_id")
            sql = f"""SELECT e1.fact_id AS f1, e2.fact_id AS f2
                FROM temporal_facts e1
                JOIN temporal_facts e2 ON e2.subject_id = e1.object_id AND e2.predicate = 'includes_benefit'
                WHERE e1.subject_id = %(m)s AND e1.predicate = 'enrolled_in'
                  AND e2.object_id = %(b)s
                  AND {_VISIBLE.replace('e.', 'e1.')} AND {_VISIBLE.replace('e.', 'e2.')}
                  AND {scope_sql.replace('e.', 'e1.')} AND {scope_sql.replace('e.', 'e2.')}"""
        else:
            params["b"] = targets.get("benefit_id")
            sql = f"""SELECT e1.fact_id AS f1, NULL::text AS f2
                FROM temporal_facts e1
                WHERE e1.subject_id = %(m)s AND e1.predicate = 'authorized_for'
                  AND e1.object_id = %(b)s AND e1.value = 'approved'
                  AND {_VISIBLE.replace('e.', 'e1.')} AND {scope_sql.replace('e.', 'e1.')}"""
        with self.pool.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        paths = []
        for row in rows:
            ids = [row["f1"]] + ([row["f2"]] if row["f2"] else [])
            paths.append([self.ledger.get(i) for i in ids])
        return TraversalResult(matched=bool(paths), paths=paths, rejected=[], examined=len(rows))
