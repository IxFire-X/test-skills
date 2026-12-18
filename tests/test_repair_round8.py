"""C20 switch-on: the repair reads the tests that ran — the newest revision of the automation, not the first when a second one was made."""
from __future__ import annotations

from tools import step_size


def _state(*stages: str) -> dict:
    return {"events": [{"attempt_id": "A", "event_type": "CANDIDATE_PUBLISHED", "stage_instance_id": stage, "artifact_digest": f"sha256:{stage}"} for stage in stages]}


def test_the_repair_reads_the_second_revision_of_the_tests_when_there_is_one() -> None:
    assert step_size._tests_digest(_state("tc-to-autotest:r1", "tc-to-autotest:r2"), "A") == "sha256:tc-to-autotest:r2"


def test_the_repair_reads_the_first_revision_when_it_is_the_only_one() -> None:
    assert step_size._tests_digest(_state("tc-to-autotest:r1"), "A") == "sha256:tc-to-autotest:r1"


def test_the_repair_reads_no_tests_where_no_revision_was_published() -> None:
    assert step_size._tests_digest(_state("tc-to-autotest:repair"), "A") is None
