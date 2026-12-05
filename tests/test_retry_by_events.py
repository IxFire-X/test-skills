"""The one retry of a stage is counted by the journal (v0.9, strictness, item 6): the event of a refused answer names its stage and the call,
a second refused answer spends the retry whatever flag it came with, and a third is refused before it is read."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import shared_generator_run, stage_call, step_events, write_slot
from tools import stage_steps
from tools.fixes import RETRY_SPENT
from tools.json_cli import spent_stages, stage_refused

BAD = {"schema_version": "0"}


def _refused_twice(capsys: pytest.CaptureFixture[str], run: dict) -> tuple[Path, str]:
    """Two answers of the first batch refused, neither with --transport-attempts."""
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    for _ in range(2):
        code, out = stage_call(capsys, "submit", root, stage)
        assert code == 2, out
    return root, stage


def test_the_second_refused_answer_spends_the_retry_whatever_the_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused_twice(capsys, run)
    assert stage in spent_stages(root, run["attempt_id"])


def test_emptying_the_file_of_the_refusals_gives_no_retry_back(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused_twice(capsys, run)
    (root / "refusals.jsonl").write_bytes(b"")
    assert stage in spent_stages(root, run["attempt_id"]) and stage_refused(root, stage, run["attempt_id"])


def test_a_line_no_event_stands_behind_spends_nothing(tmp_path: Path) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    line = {"command": "submit", "code": "X", "stage": stage, "attempt": run["attempt_id"], "spent": True}
    (root / "refusals.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
    assert stage not in spent_stages(root, run["attempt_id"]) and not stage_refused(root, stage, run["attempt_id"])


@pytest.mark.parametrize("slot", ["right", "gone"])
def test_a_third_answer_is_refused_before_it_is_read(tmp_path: Path, capsys: pytest.CaptureFixture[str], slot: str) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = _refused_twice(capsys, run)
    if slot == "right":
        write_slot(root, stage, run["values"][0])
    else:
        stage_steps.slot(root, stage).unlink()
    events = step_events(root)
    code, out = stage_call(capsys, "submit", root, stage)
    assert (code, out["code"]) == (2, "MODEL_STAGE_RETRY_EXHAUSTED"), out
    assert f"{stage}: повтор стадии уже отклонён, третий ответ не принимается; ничего не записано" in out["message"], out
    assert out["fix"].startswith(RETRY_SPENT) and step_events(root) == events, out


def test_a_check_after_the_spent_retry_still_checks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``--dry-run`` is a check without a write: it stays open."""
    run = shared_generator_run(tmp_path)
    root, stage = _refused_twice(capsys, run)
    write_slot(root, stage, run["values"][0])
    code, out = stage_call(capsys, "submit", root, stage, "--dry-run")
    assert code == 0, out


def test_the_refusal_of_a_second_answer_without_the_flag_says_the_retry_is_spent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    assert not stage_call(capsys, "submit", root, stage)[1]["fix"].startswith(RETRY_SPENT)
    assert stage_call(capsys, "submit", root, stage)[1]["fix"].startswith(RETRY_SPENT)


def test_a_refused_check_spends_nothing_without_the_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``--dry-run`` as before: its refusal counts as the first one only for an answer given with the flag."""
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    assert stage_call(capsys, "submit", root, stage, "--dry-run")[0] == 2
    code, out = stage_call(capsys, "submit", root, stage)
    assert code == 2 and not out["fix"].startswith(RETRY_SPENT), out
    assert stage not in spent_stages(root, run["attempt_id"])


@pytest.mark.parametrize("text, refused", [("{", "MODEL_OUTPUT_TRUNCATED"), ("no answer", "ANSWER_JSON_INVALID")], ids=["cut", "malformed"])
def test_an_answer_that_is_no_json_counts_as_a_refused_answer(tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, refused: str) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    stage_steps.slot(root, stage).write_text(text, encoding="utf-8")
    for _ in range(2):
        assert stage_call(capsys, "submit", root, stage)[1]["code"] == refused
    assert stage in spent_stages(root, run["attempt_id"])
