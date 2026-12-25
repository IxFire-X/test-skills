"""The one retry of a stage is counted by the journal (v0.9, strictness, item 6): the event of a refused answer names its stage and the call,
a second refused answer spends the retry whatever flag it came with, and a third is refused before it is read."""
from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest

from tests.helpers_run import shared_generator_run, stage_call, step_events, write_slot
from tools import api, fixes, json_cli, model_steps, pilot_state, refusal_log, stage_steps
from tools.fixes import RETRY_SPENT
from tools.refusal_log import spent_stages, stage_refused

BAD = {"schema_version": "0"}
OTHER = {"schema_version": "0", "batch_id": "x"}  # another bad answer: the very same file spends nothing (V24)


def _refused_twice(capsys: pytest.CaptureFixture[str], run: dict) -> tuple[Path, str]:
    """Two answers of the first batch refused, neither with --transport-attempts."""
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    for answer in (BAD, OTHER):
        write_slot(root, stage, answer)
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
    write_slot(root, stage, OTHER)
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
    for answer in (text, text + " x"):
        stage_steps.slot(root, stage).write_text(answer, encoding="utf-8")
        assert stage_call(capsys, "submit", root, stage)[1]["code"] == refused
    assert stage in spent_stages(root, run["attempt_id"])


# the codes of the family FIX_ANSWER that spend no retry of a stage, each with its reason
SPEND_NOTHING = {
    "ANSWER_FILE_UNREADABLE": "the file of the answer was not read: no answer was judged",
    "ANSWER_UNCHANGED": "the very file refused last: the answer was not mended",
    "PLAN_ANSWER_INVALID": "the stage plan asks no model",
    "SCOPE_ANSWER_INVALID": "the stage scope is the decision of the human",
    "SCOPE_UNKNOWN_REQUIREMENT": "the stage scope is the decision of the human",
}


@pytest.mark.parametrize("code", fixes._FAMILY_CODES["FIX_ANSWER"].split())
def test_every_code_of_a_refused_answer_counts_for_the_retry(code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, stage, written = tmp_path / ".pilot-runs" / ("a" * 32), "tc-generator:BATCH-a", []
    root.mkdir(parents=True)
    (root / "run-manifest.json").write_bytes(b"{}")
    monkeypatch.setattr(pilot_state, "append_event", lambda *_args, **kwargs: written.append(kwargs))
    monkeypatch.setattr(refusal_log, "stage_refused", lambda *_args, **_kwargs: True)  # an answer of the stage was refused before
    monkeypatch.setattr(model_steps, "_spent_fix", lambda *_args: RETRY_SPENT)
    api._record_refusal(Namespace(run_root=root, command="submit", stage=stage), {"code": code, "message": f"{code}: x", "fix": "mend it"})
    error = ValueError(f"{code}: x; fix: mend it")  # no word of a retry in it: the code alone says that an answer was refused
    model_steps.say_retry_spent(root, "attempt", stage, error, 1)
    counted = code not in SPEND_NOTHING
    assert (written[0].get("stage_instance_id") == stage, json_cli.error_fields(error)["fix"] == RETRY_SPENT) == (counted, counted)


def test_a_refusal_with_no_advice_of_a_retry_counts_all_the_same(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    api._record_refusal(Namespace(run_root=root, command="submit", stage=stage), {"code": "STAND_URL_NAME", "message": "STAND_URL_NAME: x", "fix": "mend it"})
    write_slot(root, stage, BAD)
    code, out = stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")
    assert code == 2 and out["fix"].startswith(RETRY_SPENT), out


def test_no_code_outside_the_answer_family_advises_the_retry() -> None:
    assert [code for code, fix in fixes.FIXES.items() if "--transport-attempts 2" in str(fix) and fixes.family_of(code) != "FIX_ANSWER"] == []


def test_a_check_with_the_flag_never_says_the_retry_is_spent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Only a record spends the retry: the refusal of ``--dry-run --transport-attempts 2`` is no advice to close the run, the answer given after it can still be the retry."""
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    assert stage_call(capsys, "prepare", root, stage)[0] == 0
    write_slot(root, stage, BAD)
    assert stage_call(capsys, "submit", root, stage, "--dry-run")[0] == 2
    code, out = stage_call(capsys, "submit", root, stage, "--dry-run", "--transport-attempts", "2")
    assert code == 2 and not out["fix"].startswith(RETRY_SPENT), out
    write_slot(root, stage, run["values"][0])
    assert stage_call(capsys, "submit", root, stage, "--transport-attempts", "2")[0] == 0
