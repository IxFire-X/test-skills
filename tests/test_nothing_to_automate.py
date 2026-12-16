"""С19: a document with nothing to automate (every step manual, or a blocker at each case) closes the attempt at once, with a reason of its own — the generator, the reviewer and the refusal of ``materialize`` are not needed for it."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.helpers_mode_b import autotest_run, automation_chain, next_of
from tests.helpers_short import shaped_document
from tools.finalize_attempt import automation_next
from tools.run_pipeline import main

BLOCKER, MANUAL, READY = {"blocked": [1]}, {"manual": [1]}, {"steps": [1]}
NOTHING = [pytest.param((MANUAL, MANUAL), id="all-manual"), pytest.param((BLOCKER, BLOCKER), id="blocker-at-each"), pytest.param((BLOCKER, MANUAL), id="blocker-and-manual")]


def _run_of(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cases: tuple) -> dict:
    document = shaped_document(*cases)
    monkeypatch.setattr("tests.helpers_canon.automated_document", lambda: copy.deepcopy(document))
    return autotest_run(tmp_path)


def _cli(capsys: pytest.CaptureFixture[str], tmp_path: Path, run: dict, command: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = main([command, "--project", str(tmp_path), "--run", run["root"].name])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("cases", NOTHING)
def test_the_next_step_is_finish_and_no_model_is_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cases: tuple) -> None:
    run = _run_of(tmp_path, monkeypatch, cases)
    assert next_of(run)[:2] == ("closure", "finish")
    assert "tc-to-autotest:r1" not in (run["root"] / "events.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("cases", NOTHING)
def test_finish_closes_the_attempt_with_a_reason_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cases: tuple) -> None:
    run = _run_of(tmp_path, monkeypatch, cases)
    code, closed = _cli(capsys, tmp_path, run, "finish")
    assert closed["reason_code"] == "NOTHING_TO_AUTOMATE" and closed["branch"] == "no-execution" and closed["completion"] == "PARTIAL" and code != 0, closed
    assert "автоматизировать нечего" in closed["next_run"]["why"], closed


def test_one_case_with_a_step_to_automate_keeps_the_generator_as_the_next_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run_of(tmp_path, monkeypatch, (BLOCKER, MANUAL, READY))
    assert next_of(run) == ("automation", "prepare", "tc-to-autotest:r1")


def test_a_run_where_the_generator_already_answered_goes_the_old_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    document = shaped_document(BLOCKER, BLOCKER)
    root, attempt_id = automation_chain(tmp_path, [None], blocked=True, document=document)  # the answer r1 (BLOCKED) is recorded, as an older version left it
    assert automation_next(root, attempt_id)[0] == "AUTOMATION_BLOCKED"
