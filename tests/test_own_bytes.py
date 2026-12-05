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


def test_the_report_says_under_the_table_what_the_batches_read_of_the_others() -> None:  # the phrase is the user's, 05.12
    def row(step: str, total: int, own: int | None = None) -> dict:
        counted = {} if own is None else {"own_bytes": own * 1024}
        return {**dict.fromkeys(run_report._STEP_KEYS), "step": step, "bytes": total * 1024, **counted}

    rows = [row("tc-generator:BATCH-001", 100, 90), row("tc-generator:BATCH-001", 200, 150),  # prepared twice: the last count stands
            row("tc-generator:BATCH-002", 100, 80), row("tc-reviewer:canonical", 300)]
    lines = run_report._step_size_lines({"step_sizes": rows})
    assert lines[-4].startswith("| tc-reviewer:canonical |") and lines[-3:] == [
        "", "Пачки генератора прочли 300 КБ входа, из них 70 КБ (23 %) — про требования других пачек. Это замер: вход пачек не менялся.", ""]
    assert run_report._step_size_lines({"step_sizes": rows[3:]})[-2].startswith("| tc-reviewer:canonical |")


def test_a_count_that_cannot_be_made_is_left_out(tmp_path: Path) -> None:
    run = shared_generator_run(tmp_path)
    assert step_size.own_bytes(run["root"], run["stages"][0], {"files": []}, 100) == {}
    assert step_size.own_bytes(run["root"], "tc-reviewer:canonical", {"files": []}, 100) == {}
