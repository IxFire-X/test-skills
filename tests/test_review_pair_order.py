"""The review of the automation covers every required pair once; the order of the pairs guards nothing, and a wrong set is refused at ``submit``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import INDEPENDENT, add_second_file, automation, boundary_of, review, shared_autotest_run
from tests.test_stage_steps import _events
from tools import automation_validation, generated_delta

GENERATOR, REVIEWER = "tc-to-autotest:r1", "autotest-reviewer:r1"
FIRST, SECOND = {"file_id": "FILE-products", "symbol_id": "SYMBOL-products"}, {"file_id": "FILE-second", "symbol_id": "SYMBOL-second"}


def _answer(run: dict, *flags: str) -> dict:
    """A run with two pairs, the generator answered, the reviewer prepared: the review that is right in every part."""
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    add_second_file(artifact)
    run["answers"][1] = [artifact]
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    assert submit_stage(run["root"], GENERATOR, artifact)[0] == 0
    assert prepare_stage(run["root"], REVIEWER, *(flags or INDEPENDENT))[0] == 0
    record = boundary_of(run)
    return review(run["document"], artifact, record, "ПРИНЯТО", session_id=record["reviewer_session_id"])


def _pairs(answer: dict, pairs: list) -> dict:
    answer["artifacts"]["autotest_review"]["reviewed_symbol_pairs"] = pairs
    return answer


def test_the_same_pairs_in_another_order_are_taken_by_a_dry_run_and_by_submit(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    answer = _pairs(_answer(run), [SECOND, FIRST])
    before = _events(run["root"])
    code, out = submit_stage(run["root"], REVIEWER, answer, "--dry-run")
    assert code == 0 and out["result"]["dry_run"] is True and _events(run["root"]) == before
    assert submit_stage(run["root"], REVIEWER, None)[0] == 0 and _events(run["root"])[-1] == f"MODEL_RESPONSE_RECEIVED:{REVIEWER}"


def test_materialize_takes_a_journal_whose_review_has_the_pairs_in_another_order(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    assert submit_stage(run["root"], REVIEWER, _pairs(_answer(run), [SECOND, FIRST]))[0] == 0
    assert generated_delta.materialization_refusal(run["root"], run["attempt"]) is None


@pytest.mark.parametrize("pairs", [[FIRST], [FIRST, SECOND, {**SECOND, "symbol_id": "SYMBOL-third"}], []], ids=["missing", "extra", "empty"])
@pytest.mark.parametrize("flags", [("--dry-run",), ()], ids=["dry-run", "submit"])
def test_a_wrong_set_of_pairs_is_refused_before_it_is_written_and_names_the_code(tmp_path: Path, pairs: list, flags: tuple) -> None:
    run = shared_autotest_run(tmp_path)
    answer = _pairs(_answer(run), pairs)
    before = _events(run["root"])
    code, out = submit_stage(run["root"], REVIEWER, answer, *flags)
    assert code == 2 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "AUTOTEST_REVIEW_COVERAGE" in json.dumps(out) and out["fix"] and _events(run["root"]) == before


def test_a_wrong_set_of_pairs_is_the_refusal_of_the_chain_of_materialize(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    add_second_file(artifact)
    record = {"reviewer_invocation_id": "r", "generator_invocation_id": "g"}
    for pairs in ([FIRST], [FIRST, SECOND, {**SECOND, "symbol_id": "SYMBOL-third"}], []):
        rows = automation_validation.review_binding_rows(_pairs(review(run["document"], artifact, record, "ПРИНЯТО", session_id="s"), pairs), artifact, run["document"], None)
        assert "AUTOTEST_REVIEW_COVERAGE" in {row["code"] for row in rows}, pairs


def test_a_pair_twice_is_refused_by_the_function_itself_without_the_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    add_second_file(artifact)
    monkeypatch.setattr(automation_validation, "schema_diagnostics", lambda *_args, **_kwargs: [])
    answer = _pairs(review(run["document"], artifact, {"reviewer_invocation_id": "r", "generator_invocation_id": "g"}, "ПРИНЯТО", session_id="s"), [FIRST, FIRST, SECOND])
    assert "AUTOTEST_REVIEW_COVERAGE" in {row["code"] for row in automation_validation.review_binding_rows(answer, artifact, run["document"], None)}


def test_a_review_in_the_same_session_is_taken_at_submit(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path, self_review=True)
    answer = _pairs(_answer(run, "--fresh-context", "no"), [SECOND, FIRST])
    assert submit_stage(run["root"], REVIEWER, answer)[0] == 0 and generated_delta.materialization_refusal(run["root"], run["attempt"]) is None


def test_a_review_in_the_same_session_with_the_pairs_in_order_is_taken_at_submit_as_before(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path, self_review=True)
    assert submit_stage(run["root"], REVIEWER, _answer(run, "--fresh-context", "no"))[0] == 0 and generated_delta.materialization_refusal(run["root"], run["attempt"]) is None


def test_the_refusal_of_a_chain_in_the_journal_names_the_code_and_the_pointer_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import stage_steps

    run = shared_autotest_run(tmp_path)
    answer = _pairs(_answer(run), [FIRST])
    monkeypatch.setitem(stage_steps.STEPS, "autotest-reviewer", (*stage_steps.STEPS["autotest-reviewer"][:2], None))  # a journal of a build that never checked the pairs
    assert submit_stage(run["root"], REVIEWER, answer)[0] == 0
    refusal = generated_delta.materialization_refusal(run["root"], run["attempt"])
    assert "chain is invalid" in refusal and "AUTOTEST_REVIEW_COVERAGE /artifacts/autotest_review/reviewed_symbol_pairs" in refusal and str(tmp_path) not in refusal


def test_a_wrong_pair_refusal_points_at_the_pairs(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    code, out = submit_stage(run["root"], REVIEWER, _pairs(_answer(run), [FIRST]), "--dry-run")
    assert code == 2 and "/artifacts/autotest_review/reviewed_symbol_pairs AUTOTEST_REVIEW_COVERAGE" in json.dumps(out)


def test_a_row_the_reviewer_cannot_mend_is_not_raised_at_submit_but_stays_in_materialize(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    answer = _answer(run)
    answer["artifacts"]["autotest_review"]["reviewer_session_id"] = "another-session"
    assert submit_stage(run["root"], REVIEWER, answer, "--dry-run")[0] == 0 and submit_stage(run["root"], REVIEWER, None)[0] == 0
    refusal = generated_delta.materialization_refusal(run["root"], run["attempt"])
    assert refusal and "chain is invalid" in refusal and "AUTOTEST_REVIEW_" in refusal



def test_two_early_refusals_close_the_run_and_its_first_line_is_not_accepted(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from tools.run_pipeline import cmd_finish
    from tools.run_report import _acceptance_lines, build_report

    run = shared_autotest_run(tmp_path)
    answer = _pairs(_answer(run), [FIRST])
    assert submit_stage(run["root"], REVIEWER, answer)[0] == 2 and submit_stage(run["root"], REVIEWER, None)[0] == 2
    cmd_finish(SimpleNamespace(project=str(run["root"].parents[1]), run=run["root"].name, abandon="STAGE_RETRY_EXHAUSTED"))
    from tests.test_partial_report import _acceptance

    report = build_report(run["root"].parents[1], run["root"].name)[0]  # this fixture has no cases review: its acceptance is set as if the cases were all accepted
    assert (report["counts"]["automation"], report["counts"]["accepted"], report["stops"]["reason_code"]) == (False, False, "STAGE_RETRY_EXHAUSTED"), report["counts"]
    lines = _acceptance_lines({**report, "acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0)})
    assert "Прогон не принят." in lines[2] and not lines[2].startswith("**ПРИНЯТ:"), lines


def _files(answer: dict, files: list) -> dict:
    answer["artifacts"]["autotest_review"]["reviewed_files"] = files
    return answer


def _file_rows(answer: dict) -> list:
    return list(answer["artifacts"]["autotest_review"]["reviewed_files"])


def test_the_same_files_in_another_order_are_taken_by_submit_and_by_materialize(tmp_path: Path) -> None:
    run = shared_autotest_run(tmp_path)
    answer = _answer(run)
    _files(answer, _file_rows(answer)[::-1])
    assert submit_stage(run["root"], REVIEWER, answer, "--dry-run")[0] == 0 and submit_stage(run["root"], REVIEWER, None)[0] == 0
    assert generated_delta.materialization_refusal(run["root"], run["attempt"]) is None


@pytest.mark.parametrize("spoil", [lambda rows: rows[:1], lambda rows: [*rows, {"file_id": "FILE-third", "content_digest": rows[0]["content_digest"]}], lambda rows: [*rows, rows[0]], lambda rows: []],
                         ids=["missing", "extra", "twice", "empty"])
@pytest.mark.parametrize("flags", [("--dry-run",), ()], ids=["dry-run", "submit"])
def test_a_wrong_set_of_files_is_refused_at_submit_and_points_at_the_files(tmp_path: Path, spoil, flags: tuple) -> None:
    run = shared_autotest_run(tmp_path)
    answer = _answer(run)
    _files(answer, spoil(_file_rows(answer)))
    before = _events(run["root"])
    code, out = submit_stage(run["root"], REVIEWER, answer, *flags)
    assert code == 2 and "/artifacts/autotest_review/reviewed_files" in json.dumps(out) and _events(run["root"]) == before


@pytest.mark.parametrize("spoil", [lambda rows: rows[:1], lambda rows: [*rows, {"file_id": "FILE-third", "content_digest": rows[0]["content_digest"]}], lambda rows: []], ids=["missing", "extra", "empty"])
def test_a_wrong_set_of_files_is_the_refusal_of_the_chain_of_materialize(tmp_path: Path, spoil) -> None:
    run = shared_autotest_run(tmp_path)
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    add_second_file(artifact)
    answer = review(run["document"], artifact, {"reviewer_invocation_id": "r", "generator_invocation_id": "g"}, "ПРИНЯТО", session_id="s")
    _files(answer, spoil(_file_rows(answer)))
    assert "AUTOTEST_REVIEW_FILE_COVERAGE" in {row["code"] for row in automation_validation.review_binding_rows(answer, artifact, run["document"], None)}


def test_a_file_twice_is_refused_by_the_function_itself_without_the_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    add_second_file(artifact)
    monkeypatch.setattr(automation_validation, "schema_diagnostics", lambda *_args, **_kwargs: [])
    answer = review(run["document"], artifact, {"reviewer_invocation_id": "r", "generator_invocation_id": "g"}, "ПРИНЯТО", session_id="s")
    rows = _file_rows(answer)
    _files(answer, [rows[0], rows[0]])
    assert "AUTOTEST_REVIEW_FILE_COVERAGE" in {row["code"] for row in automation_validation.review_binding_rows(answer, artifact, run["document"], None)}
