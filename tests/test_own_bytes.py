"""R&D-35, variant 0: the shadow count of a generator batch — what its input would weigh without the requirements of the other batches."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import answer_batch, shared_generator_run, stage_call as call
from tools import run_report, step_size
from tools.json_cli import jsonl_rows


def _measured(root: Path, stage: str) -> dict:
    return next(row for row in reversed(jsonl_rows(root / step_size.RECORD)) if row["step"] == stage)


def test_a_batch_is_counted_without_the_requirements_of_the_other_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    assert answer_batch(capsys, run, 0)[0] == 0 and call(capsys, "prepare", run["root"], run["stages"][1])[0] == 0
    for stage in run["stages"]:
        row = _measured(run["root"], stage)
        assert 0 < row["own_bytes"] < row["bytes"], stage
    reported = {row["step"]: row for row in run_report.step_sizes(run["root"])}
    assert reported[run["stages"][1]]["own_bytes"] == _measured(run["root"], run["stages"][1])["own_bytes"]
    assert [step for step, row in reported.items() if "own_bytes" in row and not step.startswith("tc-generator:BATCH-")] == []


def test_a_count_that_cannot_be_made_is_left_out(tmp_path: Path) -> None:
    run = shared_generator_run(tmp_path)
    assert step_size.own_bytes(run["root"], run["stages"][0], {"files": []}, 100) == {}
    assert step_size.own_bytes(run["root"], "tc-reviewer:canonical", {"files": []}, 100) == {}
