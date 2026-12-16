"""C18, the short form of the answer of the automation: one row ``case → (file, symbol)``; the code builds the operation and assertion rows of every ready step."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.helpers_short import case_rows, full_rows, generated, shaped_document
from tools.automation_validation import validate_automation_artifact

METHODS = {"TC-batch-a-001": ("FILE-1", "SYMBOL-001"), "TC-batch-a-002": ("FILE-1", "SYMBOL-002"), "TC-batch-a-003": ("FILE-1", "SYMBOL-003")}
HELPER = (("FILE-1", "SYMBOL-SETUP", "prepare_all"),)


def _codes(answer: dict, document: dict) -> list[str]:
    return [row["code"] for row in validate_automation_artifact(answer, document)]


def _short(document: dict, methods: dict, *, setups: bool = False, **more) -> dict:
    answer = generated(document, methods=methods, **{**more, "extra_symbols": (*more.get("extra_symbols", ()), *(HELPER if setups else ()))})
    answer["artifacts"]["implementation_relations"] = [row for row in full_rows(document, methods) if row["kind"] == "setup"]
    answer["artifacts"]["case_symbols"] = case_rows(methods)
    return answer


def _expand(answer: dict, document: dict) -> tuple[dict, list[str]]:
    from tools.automation_validation import expand_short

    return expand_short(answer, document)


def test_a_row_of_a_case_builds_the_operation_and_the_assertions_of_every_step() -> None:
    document = shaped_document({"steps": [2, 1]}, {"steps": [1, 1]}, {"steps": [3]})
    answer, _notes = _expand(_short(document, METHODS), document)
    assert answer["artifacts"]["implementation_relations"] == full_rows(document, METHODS)
    assert "case_symbols" not in answer["artifacts"] and _codes(answer, document) == []


def test_the_built_table_is_what_a_model_writes_by_hand() -> None:
    document = shaped_document({"steps": [2, 1]}, {"steps": [1, 1]}, {"steps": [3]})
    by_hand = generated(document, methods=METHODS)
    by_hand["artifacts"]["implementation_relations"] = full_rows(document, METHODS)
    built, _notes = _expand(_short(document, METHODS), document)
    assert built == by_hand and _codes(by_hand, document) == []


def test_a_manual_step_gets_no_row_and_a_blocked_case_none_at_all() -> None:
    document = shaped_document({"steps": [1, 1], "manual": [2]}, {"steps": [1]}, {"steps": [1, 1], "blocked": [2]})
    methods = {key: METHODS[key] for key in ("TC-batch-a-001", "TC-batch-a-002")}
    answer = _short(document, methods)
    answer["artifacts"]["manual_dispositions"] = [{"case_id": "TC-batch-a-001", "step_id": "STEP-batch-a-001-02"}]
    answer["artifacts"]["excluded_cases"] = [{"case_id": "TC-batch-a-003"}]
    built, _notes = _expand(answer, document)
    assert built["artifacts"]["implementation_relations"] == full_rows(document, methods) and _codes(built, document) == []


def test_the_rows_of_setup_are_kept_and_put_in_the_order_of_the_document_whatever_their_order() -> None:
    document = shaped_document({"steps": [1], "setups": 2}, {"steps": [1], "setups": 1})
    methods = {key: METHODS[key] for key in ("TC-batch-a-001", "TC-batch-a-002")}
    answer = _short(document, methods, setups=True)
    answer["artifacts"]["implementation_relations"].reverse()
    built, _notes = _expand(answer, document)
    assert built["artifacts"]["implementation_relations"] == full_rows(document, methods) and _codes(built, document) == []


def test_two_pairs_of_one_case_are_both_required() -> None:
    document = shaped_document({"steps": [1, 1]})
    methods = {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")}
    answer = _short(document, methods, extra_symbols=(("FILE-1", "SYMBOL-002", "other"),))
    answer["artifacts"]["case_symbols"].append({"case_id": "TC-batch-a-001", "file_id": "FILE-1", "symbol_id": "SYMBOL-002"})
    built, _notes = _expand(answer, document)
    rows = built["artifacts"]["implementation_relations"]
    assert len(rows) == 2 * len(full_rows(document, methods)) and {(row["file_id"], row["symbol_id"]) for row in rows} == {("FILE-1", "SYMBOL-001"), ("FILE-1", "SYMBOL-002")}
    assert _codes(built, document) == []


def test_the_same_row_twice_is_refused_at_the_second_row_not_as_a_duplicate_of_the_table_the_code_built() -> None:
    from tools.automation_validation import ShortFormError

    document = shaped_document({"steps": [1]})
    methods = {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")}
    answer = _short(document, methods)
    answer["artifacts"]["case_symbols"] *= 2
    with pytest.raises(ShortFormError) as refused:
        _expand(answer, document)
    assert "case_symbols[1]" in refused.value.detail and "case_symbols[0]" in refused.value.detail


def test_two_cases_of_a_group_may_name_one_method() -> None:
    document = shaped_document({"steps": [1]}, {"steps": [1]})
    methods = {"TC-batch-a-001": ("FILE-1", "SYMBOL-001"), "TC-batch-a-002": ("FILE-1", "SYMBOL-001")}
    built, _notes = _expand(_short(document, methods), document)
    assert built["artifacts"]["implementation_relations"] == full_rows(document, methods) and _codes(built, document) == []


def test_a_row_for_a_case_the_document_has_not_is_refused_with_the_case_named() -> None:
    from tools.automation_validation import ShortFormError

    document = shaped_document({"steps": [1]})
    answer = _short(document, {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")})
    answer["artifacts"]["case_symbols"].append({"case_id": "TC-nothing", "file_id": "FILE-1", "symbol_id": "SYMBOL-001"})
    with pytest.raises(ShortFormError) as refused:
        _expand(answer, document)
    assert "TC-nothing" in refused.value.detail


@pytest.mark.parametrize("row", [{"case_id": "TC-batch-a-001", "file_id": "FILE-1"}, {"case_id": "TC-batch-a-001", "file_id": "FILE-1", "symbol_id": 7},
                                 {"case_id": "TC-batch-a-001", "file_id": "FILE-1", "symbol_id": "SYMBOL-001", "step_id": "STEP-1"}, "TC-batch-a-001"])
def test_a_row_that_is_not_three_strings_is_refused(row) -> None:
    from tools.automation_validation import ShortFormError

    document = shaped_document({"steps": [1]})
    answer = _short(document, {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")})
    answer["artifacts"]["case_symbols"] = [row]
    with pytest.raises(ShortFormError):
        _expand(answer, document)


def test_the_cases_that_no_row_names_are_listed_with_the_row_to_write() -> None:
    from tools.automation_validation import ShortFormError

    document = shaped_document({"steps": [1]}, {"steps": [1]}, {"steps": [1], "manual": [1]}, {"steps": [1, 1], "blocked": [2]}, {"steps": [1]})
    answer = _short(document, {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")})
    answer["artifacts"]["excluded_cases"] = [{"case_id": "TC-batch-a-004"}]
    with pytest.raises(ShortFormError) as refused:
        _expand(answer, document)
    text = refused.value.detail + " " + refused.value.fix
    assert "TC-batch-a-002" in text and "TC-batch-a-005" in text  # ready cases, not named
    assert "TC-batch-a-003" not in text and "TC-batch-a-004" not in text and "TC-batch-a-001" not in refused.value.detail  # a manual one, an excluded one, a named one
    assert '"case_id"' in refused.value.fix and '"file_id"' in refused.value.fix and '"symbol_id"' in refused.value.fix and "excluded_cases" in refused.value.fix


def test_a_first_revision_with_no_row_of_a_step_and_no_case_symbols_names_every_ready_case() -> None:
    from tools.automation_validation import ShortFormError

    document = shaped_document({"steps": [1]}, {"steps": [1], "manual": [1]}, {"steps": [1]})
    answer = generated(document, methods={"TC-batch-a-001": ("FILE-1", "SYMBOL-001"), "TC-batch-a-003": ("FILE-1", "SYMBOL-003")})  # no relation at all: the row was forgotten
    with pytest.raises(ShortFormError) as refused:
        _expand(answer, document)
    text = refused.value.detail + " " + refused.value.fix
    assert "TC-batch-a-001" in text and "TC-batch-a-003" in text and "TC-batch-a-002" not in refused.value.detail and "case_symbols" in text


def test_a_step_with_a_blocker_gets_no_row_in_a_case_that_is_named() -> None:
    document = shaped_document({"steps": [1, 1], "blocked": [2]})
    built, _notes = _expand(_short(document, {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")}), document)
    steps = {row["step_id"] for row in built["artifacts"]["implementation_relations"]}
    assert steps == {document["test_cases"][0]["steps"][0]["step_id"]}  # the check names the case that is not excluded; the code does not write a row for what the canon blocks


def test_an_answer_in_the_old_form_is_passed_as_it_is() -> None:
    document = shaped_document({"steps": [2, 1]}, {"steps": [1]})
    methods = {key: METHODS[key] for key in ("TC-batch-a-001", "TC-batch-a-002")}
    answer = generated(document, methods=methods)
    answer["artifacts"]["implementation_relations"] = full_rows(document, methods)
    before = json.dumps(answer, sort_keys=True)
    built, notes = _expand(answer, document)
    assert built is answer or json.dumps(built, sort_keys=True) == before
    assert notes == []


def test_a_wrong_order_of_hand_written_rows_is_still_refused_in_the_old_form() -> None:
    document = shaped_document({"steps": [1]}, {"steps": [1]})
    methods = {key: METHODS[key] for key in ("TC-batch-a-001", "TC-batch-a-002")}
    answer = generated(document, methods=methods)
    answer["artifacts"]["implementation_relations"] = list(reversed(full_rows(document, methods)))
    built, _notes = _expand(answer, document)
    assert _codes(built, document) == ["AUTOMATION_RELATION_ORDER"]


def test_the_case_rows_of_the_recorded_table_are_the_rows_that_build_it_back() -> None:
    from tools.automation_validation import case_symbols_of

    document = shaped_document({"steps": [2, 1], "setups": 1}, {"steps": [1]}, {"steps": [1, 1]})
    recorded = full_rows(document, METHODS)
    assert case_symbols_of(recorded) == case_rows(METHODS)
    answer = generated(document, methods=METHODS, extra_symbols=HELPER)
    answer["artifacts"]["implementation_relations"] = [row for row in recorded if row["kind"] == "setup"]
    answer["artifacts"]["case_symbols"] = case_symbols_of(recorded)
    assert _expand(answer, document)[0]["artifacts"]["implementation_relations"] == recorded


def test_the_notes_say_how_many_rows_the_code_built() -> None:
    document = shaped_document({"steps": [2, 1]})
    built, notes = _expand(_short(document, {"TC-batch-a-001": ("FILE-1", "SYMBOL-001")}), document)
    assert len(built["artifacts"]["implementation_relations"]) == 5 and any("case_symbols" in note and "5" in note for note in notes)


# ---- through the commands of the agent: the journal keeps the full artifact ------------------------------------------------------------------

def _submit_short(tmp_path: Path, dry_run: bool = False, case_symbols: list[dict] | None = None) -> tuple[dict, dict, int, dict]:
    from tests.helpers import prepare_stage, put_in_slot, submit_stage
    from tests.helpers_mode_b import shared_autotest_run
    from tests.test_automation_revision_budget import automation

    run = shared_autotest_run(tmp_path)
    prepare_stage(run["root"], "tc-to-autotest:r1")
    full = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    short = copy.deepcopy(full)
    short["artifacts"]["case_symbols"] = case_symbols or [{"case_id": "TC-batch-a-001", "file_id": "FILE-products", "symbol_id": "SYMBOL-products"}]
    short["artifacts"]["implementation_relations"] = []
    put_in_slot(run["root"], "tc-to-autotest:r1", short)
    code, out = submit_stage(run["root"], "tc-to-autotest:r1", None, *(["--dry-run"] if dry_run else []))
    return run, full, code, out


def test_submit_takes_the_short_answer_and_the_journal_holds_the_full_artifact(tmp_path: Path) -> None:
    from tools import pilot_state

    run, full, code, out = _submit_short(tmp_path)
    assert code == 0, out
    state = pilot_state.derive_state(run["root"])
    digest = next(event["artifact_digest"] for event in state["events"] if event.get("stage_instance_id") == "tc-to-autotest:r1" and event["event_type"] == "CANDIDATE_PUBLISHED")
    stored = pilot_state.read_model_stage_artifact(run["root"], run["attempt"], "tc-to-autotest:r1", digest)["artifact"]
    assert stored["artifacts"]["implementation_relations"] == full["artifacts"]["implementation_relations"] and "case_symbols" not in stored["artifacts"]


def test_submit_dry_run_names_what_the_code_built(tmp_path: Path) -> None:
    _run, _full, code, out = _submit_short(tmp_path, dry_run=True)
    assert code == 0 and any("case_symbols" in str(note) for note in out["result"]["filled"]), out


def test_submit_refuses_a_row_the_code_cannot_lay_out_as_a_stage_artifact_with_the_id_and_the_row_to_write(tmp_path: Path) -> None:
    from tools import pilot_state

    run, _full, code, out = _submit_short(tmp_path, case_symbols=[{"case_id": "TC-nowhere", "file_id": "FILE-products", "symbol_id": "SYMBOL-products"}])
    assert code != 0 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "TC-nowhere" in json.dumps(out, ensure_ascii=False) and "--transport-attempts 2" in json.dumps(out, ensure_ascii=False), out
    assert not any(event.get("event_type") == "CANDIDATE_PUBLISHED" and event.get("stage_instance_id") == "tc-to-autotest:r1" for event in pilot_state.derive_state(run["root"])["events"])  # nothing is written
