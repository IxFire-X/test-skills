"""Small things a person sees on a first run: each behaviour, one test."""
from __future__ import annotations

from tools import run_report


def test_a_fresh_review_is_said_as_the_agents_claim() -> None:
    line = run_report._review_line({"acceptance": {"outcome": "PARTIAL"}, "reviewer_isolation_state": "verified"})
    assert line is not None and "заявил агент" in line and "INDEPENDENT" not in line
