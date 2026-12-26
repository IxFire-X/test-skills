"""С19: a document with nothing to automate (every step manual, or a blocker at each case) closes the attempt at once, with a reason of its own — the generator, the reviewer and the refusal of ``materialize`` are not needed for it."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.helpers import prepare_stage
from tests.helpers_mode_b import autotest_run, automation_chain, next_of
from tests.helpers_short import shaped_document
from tests.test_stage_steps import _events
from tools.finalize_attempt import automation_next
from tools.run_pipeline import main
from tools.fixes import SECOND_PASS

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
    assert "автоматизировать нечего" in SECOND_PASS[closed["reason_code"]], closed  # the first line of the report and the next run say it


def test_finish_gives_the_words_of_a_new_request_and_no_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # release code review F2: the same scan closes the same way
    run = _run_of(tmp_path, monkeypatch, (MANUAL, MANUAL))
    _code, closed = _cli(capsys, tmp_path, run, "finish")
    assert "next_run" not in closed and closed["next_request"] == SECOND_PASS["NOTHING_TO_AUTOMATE"], closed


def test_one_case_with_a_step_to_automate_keeps_the_generator_as_the_next_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run_of(tmp_path, monkeypatch, (BLOCKER, MANUAL, READY))
    assert next_of(run) == ("automation", "prepare", "tc-to-autotest:r1")


def test_a_run_where_the_generator_already_answered_goes_the_old_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    document = shaped_document(BLOCKER, BLOCKER)
    root, attempt_id = automation_chain(tmp_path, [None], blocked=True, document=document)  # the answer r1 (BLOCKED) is recorded, as an older version left it
    assert automation_next(root, attempt_id)[0] == "AUTOMATION_BLOCKED"


def test_a_generator_that_answered_before_leaves_the_run_on_the_way_to_the_review(tmp_path: Path) -> None:
    root, attempt_id = automation_chain(tmp_path, [None], document=shaped_document(MANUAL, MANUAL))
    assert automation_next(root, attempt_id) == ("PENDING", "autotest-reviewer:r1")


@pytest.mark.parametrize("cases", NOTHING)
def test_the_generator_cannot_be_prepared_for_a_document_with_nothing_to_automate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cases: tuple) -> None:
    run = _run_of(tmp_path, monkeypatch, cases)
    before = _events(run["root"])
    code, out = prepare_stage(run["root"], "tc-to-autotest:r1", "--model-id", "model-automation")
    assert code == 2 and out["code"] == "STAGE_UNKNOWN" and _events(run["root"]) == before, out


# --- круг 2: the cost of the question, and a request an older version left ----------------------------------------------------------

def test_status_after_an_accepted_review_runs_the_precheck_of_materialize_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_mode_b import run_generator, run_reviewer
    from tools import execution_gate

    run = autotest_run(tmp_path)
    assert run_generator(run)[0] == 0 and run_reviewer(run)[0] == 0
    delta, calls = execution_gate.load_mode_b("generated_delta"), []
    real = delta.materialization_refusal
    monkeypatch.setattr(delta, "materialization_refusal", lambda *args, **kwargs: (calls.append(1), real(*args, **kwargs))[1])
    assert next_of(run)[1] == "materialize"
    assert len(calls) <= 1, f"the precheck ran {len(calls)} times for one status"  # the answer of the reviewer asks it; «nothing to automate» is a reading of the document, not of the chain


@pytest.mark.parametrize("cases", NOTHING)
def test_a_request_of_the_generator_that_an_older_version_left_unanswered_leads_to_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cases: tuple, capsys: pytest.CaptureFixture[str]) -> None:
    run = _run_of(tmp_path, monkeypatch, cases)
    with monkeypatch.context() as older:  # the version that asked the generator whatever the document held
        older.setattr("tools.finalize_attempt.automatable_cases", lambda _document: ["TC-batch-a-001"])
        assert prepare_stage(run["root"], "tc-to-autotest:r1", "--model-id", "model-automation")[0] == 0
    assert next_of(run)[:2] == ("closure", "finish")  # not «submit» of a stage that submit does not know
    code, closed = _cli(capsys, tmp_path, run, "finish")
    assert closed["reason_code"] == "NOTHING_TO_AUTOMATE" and code != 0, closed
