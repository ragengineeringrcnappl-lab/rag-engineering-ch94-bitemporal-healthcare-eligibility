"""Verdict vocabulary. Every answer carries one of these verdicts, plus its temporal qualifiers."""

from __future__ import annotations

from app.temporal.graph import TraversalResult

YES_NO = {
    "in_network": ("in_network", "not_in_network"),
    "benefit_coverage": ("covered", "not_covered"),
    "authorization": ("authorized", "not_authorized"),
}

QUESTION_LABEL = {
    "in_network": "Was the provider in network for the member",
    "benefit_coverage": "Was the benefit covered for the member",
    "authorization": "Was the benefit authorized for the member",
}

HALT_VERDICTS = {"ambiguous", "erased", "not_found", "scope_denied"}


def decide(question_type: str, result: TraversalResult | None, blocking: list[dict]) -> str:
    if blocking:
        return "conflict_unresolved"
    yes, no = YES_NO[question_type]
    return yes if (result is not None and result.matched) else no
