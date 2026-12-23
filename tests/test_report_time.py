"""«Время, мин» of the numbers of a run is the clock of the run: batches written at once count once, a revision inside the review is not counted twice (J2)."""
from __future__ import annotations

from tools import run_report


def _time_line(*rows: tuple[str, str | None, int]) -> str:
    """The line of the time of a report of the journal ``(event, stage, minute)``, its phases and steps as the report builds them."""
    events = [{"seq": seq, "event_type": event, "stage_instance_id": stage, "observed_at": f"2026-01-01T10:{minute:02d}:00Z"} for seq, (event, stage, minute) in enumerate(rows, 1)]
    steps = [{"seq": row["seq"], "event": row["event_type"], "stage": row["stage_instance_id"], "at": row["observed_at"]} for row in events]
    return run_report._numbers_lines({"phases": run_report.phases(events), "steps": steps})[1]


def test_batches_written_at_once_count_once() -> None:
    line = _time_line(("MODEL_REQUESTED", "tc-generator:BATCH-1", 0), ("MODEL_REQUESTED", "tc-generator:BATCH-2", 0),
                      ("CANDIDATE_PUBLISHED", "tc-generator:BATCH-1", 10), ("CANDIDATE_PUBLISHED", "tc-generator:BATCH-2", 12), ("ATTEMPT_TERMINAL", None, 12))
    assert "генерация 12,0" in line and line.endswith("всего 12,0.")


def test_a_revision_inside_the_review_counts_in_the_generation_alone() -> None:
    line = _time_line(("REVIEW_REQUESTED", "tc-reviewer:1", 0), ("MODEL_REQUESTED", "tc-generator:BATCH-1", 3), ("CANDIDATE_PUBLISHED", "tc-generator:BATCH-1", 7),
                      ("MODEL_RESPONSE_RECEIVED", "tc-reviewer:1", 10), ("ATTEMPT_TERMINAL", None, 10))
    assert "генерация 4,0; ревью 6,0" in line and line.endswith("всего 10,0.")


def test_the_total_is_the_clock_to_the_close_and_the_rest_is_what_is_left_of_it() -> None:
    line = _time_line(("CONTEXT_SELECTED", None, 0), ("MODEL_REQUESTED", "context-marker:baseline", 5), ("MODEL_RESPONSE_RECEIVED", "context-marker:baseline", 9),
                      ("ATTEMPT_TERMINAL", None, 30), ("ARTIFACT_PUBLISHED", None, 45))
    assert line == "Время, мин: разметка 4,0; ревью 0,0; остальное 26,0; всего 30,0."
