"""C16b: a review that sends the set back with a blocking finding that names no case, beside findings that do, is asked about once at ``submit``.

Such a finding sends the whole set back (``NO_CASES``): a live run lost 82 cases and half an hour to one remark that named a requirement.  The code cannot
drop the finding, nor give it to cases it guesses; the reviewer is asked once, in words, what to do — name the cases, make it a warning, or give the same answer
again, which is then taken as it was: the last word is the reviewer's, the strictness is the same."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import journal_bytes as _journal, put_json as _put
from tests.journal_helpers import assert_refused_once
from tests.helpers_review import review_cycle as _cycle, select_verdict as _select_verdict
from tests.test_partial_acceptance import _canary, _finding, _ids, _real, _report, r1_document
from tests.test_review_decision import _requested
from tools import revision_selection
from tools.canonical_document import document_sha256
from tools.orchestrate_test_case_revision import journal_assembly

LONE = {"severity": "BLOCKING", "code": "SHARED_CLEANUP_USERS", "message": "Пользователей не убирают, объясните словами.", "evidence": ["REQ"], "related_ids": ["CREQ-B1-008"]}


def _asked(document: dict, *findings: dict, canaries=()) -> list[dict]:
    return revision_selection.blocking_without_case(document, _report(document, *findings), canaries)


def test_a_finding_without_a_case_beside_one_with_a_case_is_the_one_to_ask_about() -> None:
    document = r1_document()
    assert _asked(document, *_real(document, 1), LONE) == [LONE]


def test_where_every_blocking_finding_names_no_case_the_whole_set_is_refused_on_purpose() -> None:
    assert _asked(r1_document(), LONE, {**LONE, "code": "OTHER"}) == []


def test_where_every_blocking_finding_names_a_case_nothing_is_asked() -> None:
    document = r1_document()
    assert _asked(document, *_real(document, 1, 2)) == []


def test_a_warning_without_a_case_is_not_asked_about() -> None:
    document = r1_document()
    assert _asked(document, *_real(document, 1), {**LONE, "severity": "WARNING"}) == []


def test_a_finding_on_a_control_error_does_not_count_as_one_that_names_a_case() -> None:
    document = r1_document()
    on_canary = _finding("BLOCKING", [_ids(document, 4)["exp"]], "Названо 7771.")
    assert _asked(document, on_canary, LONE, canaries=[_canary(document, 4, "7771")]) == []
    assert _asked(document, on_canary, LONE) == [LONE]  # without the canary it names the case of that expectation


def _sent_back(run: dict, *findings: dict, name: str = "review.json") -> str:
    """The answer of a review that sends the set back with *findings*."""
    candidate = journal_assembly(run["run_root"], run["attempt_id"])[0]
    ref = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": document_sha256(candidate)}
    report = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ", "candidate": ref, "effective": None, "corrections": [], "findings": list(findings),
              "reviewed_case_ids": [case["case_id"] for case in candidate["test_cases"]]}
    return _put(run["tmp"] / name, {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []})


def _mixed(run: dict, name: str = "review.json") -> str:
    case = journal_assembly(run["run_root"], run["attempt_id"])[0]["test_cases"][0]["case_id"]
    return _sent_back(run, _finding("BLOCKING", [case], "Нет проверки."), LONE, name=name)


def test_the_first_answer_is_refused_in_words_and_the_same_answer_again_is_taken_as_it_was(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    answer, before = _mixed(run), _journal(run["run_root"])
    code, refused = _select_verdict(run, answer)
    assert code == 2 and refused["code"] == "REVIEW_BLOCKING_NO_CASE", refused
    assert "SHARED_CLEANUP_USERS" in refused["message"] and "весь набор" in refused["message"] and "related_ids" in refused["fix"] and "WARNING" in refused["fix"]
    assert "--transport-attempts 2" in refused["fix"]
    assert_refused_once(run["run_root"], before, "REVIEW_BLOCKING_NO_CASE", "submit")
    code, taken = _select_verdict(run, answer, "--transport-attempts", "2")
    assert code == 0 and taken["result"]["status"] == "REWORK", taken


def test_an_answer_with_no_blocking_finding_that_names_a_case_is_taken_at_once(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    code, taken = _select_verdict(run, _sent_back(run, LONE))
    assert code == 0 and taken["result"]["status"] == "REWORK", taken


def test_a_refusal_of_another_kind_comes_first_and_this_finding_is_then_taken_as_it_was(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    case = journal_assembly(run["run_root"], run["attempt_id"])[0]["test_cases"][0]["case_id"]
    wrong = _sent_back(run, _finding("BLOCKING", [case], "Нет проверки."), name="wrong.json")
    value = json.loads(Path(wrong).read_text(encoding="utf-8"))
    value["artifacts"]["validation_report"]["reviewed_case_ids"] = [case]
    code, refused = _select_verdict(run, _put(run["tmp"] / "wrong.json", value))
    assert code == 2 and refused["code"] == "REVIEW_DECISION_INVALID", refused
    code, taken = _select_verdict(run, _mixed(run, "second.json"), "--transport-attempts", "2")
    assert code == 0 and taken["result"]["status"] == "REWORK", taken


def test_an_answer_given_as_the_retry_from_the_start_is_not_asked_about(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    code, taken = _select_verdict(run, _mixed(run), "--transport-attempts", "2")
    assert code == 0 and taken["result"]["status"] == "REWORK", taken


def test_the_same_answer_without_the_flag_after_the_question_is_taken_too(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    answer = _mixed(run)
    assert _select_verdict(run, answer)[0] == 2
    code, taken = _select_verdict(run, answer)
    assert code == 0 and taken["result"]["status"] == "REWORK", taken


def test_a_trial_is_asked_the_same_and_writes_nothing(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    before = _journal(run["run_root"])
    code, refused = _select_verdict(run, _mixed(run), "--dry-run")
    assert code == 2 and refused["code"] == "REVIEW_BLOCKING_NO_CASE" and _journal(run["run_root"]) == before, refused
    assert _cycle("submit", run, "--dry-run")[0] == 0  # the trial of the same answer again: the question was put once


# --- a slip in the ID of a case ---

@pytest.mark.parametrize("written", [str.lower, lambda item: item.replace("-", "\u2011"), lambda item: item + "x"], ids=["letters", "dash", "extra"])
def test_a_slip_in_the_id_of_a_case_is_asked_about_and_rejects_no_set(tmp_path: Path, written) -> None:
    run = _requested(tmp_path)
    slip = written(journal_assembly(run["run_root"], run["attempt_id"])[0]["test_cases"][0]["case_id"])
    code, refused = _select_verdict(run, _sent_back(run, _finding("BLOCKING", [slip], "Нет проверки.")))
    assert code == 2 and refused["code"] == "REVIEW_BLOCKING_NO_CASE" and slip in refused["message"], refused


def test_a_slip_beside_a_case_that_is_known_is_asked_about_too() -> None:
    document = r1_document()
    finding = _finding("BLOCKING", [document["test_cases"][0]["case_id"], "TC-B1-0O2"])
    assert revision_selection.blocking_unknown_case(document, _report(document, finding)) == (finding, "TC-B1-0O2")


def test_an_unknown_check_beside_a_known_case_is_not_asked_about() -> None:
    document = r1_document()
    finding = _finding("BLOCKING", [document["test_cases"][0]["case_id"], "ASSERT-B1-001-01-1-9"])
    assert revision_selection.blocking_unknown_case(document, _report(document, finding)) is None


# --- a check before the answer is there ---

def test_a_check_before_the_file_of_the_answer_is_there_does_not_spend_the_question(tmp_path: Path) -> None:
    run = _requested(tmp_path)
    code, absent = _cycle("submit", run, "--dry-run")
    assert code == 2 and absent["code"] == "ANSWER_FILE_UNREADABLE", absent
    code, refused = _select_verdict(run, _mixed(run))
    assert code == 2 and refused["code"] == "REVIEW_BLOCKING_NO_CASE", refused
