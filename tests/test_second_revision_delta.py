"""C18, the second revision of the automation: only the files that changed (whole) and the rows ``case → (file, symbol)`` that changed; the rest the code takes from the first."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_short import full_rows, generated, shaped_document
from tools.automation_validation import validate_automation_artifact

FILES = {"FILE-1": "def test_one():\n    assert True\n", "FILE-2": "def test_two():\n    assert 1 == 1\n", "FILE-3": "def test_three():\n    assert 2 == 2\n"}
METHODS = {"TC-batch-a-001": ("FILE-1", "SYMBOL-001"), "TC-batch-a-002": ("FILE-2", "SYMBOL-002"), "TC-batch-a-003": ("FILE-3", "SYMBOL-003")}


def _document() -> dict:
    return shaped_document({"steps": [2, 1]}, {"steps": [1, 1]}, {"steps": [1]})


def _first(document: dict | None = None) -> dict:
    document = document or _document()
    answer = generated(document, dict(FILES), METHODS)
    answer["artifacts"]["implementation_relations"] = full_rows(document, METHODS)
    return answer


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _file(file_id: str, text: str, path: str) -> dict:
    return {"file_id": file_id, "path": path, "language": "python", "framework": "pytest", "content": text, "content_digest": _digest(text)}


def _delta(first: dict, *, files: tuple[dict, ...] = (), **artifacts) -> dict:
    """What a model writes in r2 when it changes some files: the files, the symbols of them if it names any, the revision; the rest it leaves out."""
    return {"schema_version": "5.0.0", "stage": "tc-to-autotest", "warnings": [],
            "artifacts": {"automation_revision": 2, "generated_files": list(files), **artifacts}}


def _expand(answer: dict, first: dict, document: dict) -> tuple[dict, list[str]]:
    from tools.automation_validation import expand_short

    return expand_short(answer, document, first, 2)


def _codes(answer: dict, document: dict) -> list[str]:
    answer = copy.deepcopy(answer)
    for key in ("predecessor_automation_sha256", "correction_review_sha256"):  # the digests of r1 and of its review: the code puts them at the write
        answer["artifacts"][key] = answer["artifacts"][key] or "sha256:" + "1" * 64
    return [row["code"] for row in validate_automation_artifact(answer, document)]


def test_a_file_that_changed_is_the_whole_answer_and_the_code_takes_the_rest_from_the_first() -> None:
    document, first = _document(), _first()
    new_text = "def test_two():\n    assert 1 == 1\n    assert 3 == 3\n"
    built, notes = _expand(_delta(first, files=(_file("FILE-2", new_text, "tests/test_2.py"),)), first, document)
    expected = copy.deepcopy(first)
    expected["artifacts"]["automation_revision"] = 2
    expected["artifacts"]["generated_files"][1] = _file("FILE-2", new_text, "tests/test_2.py")
    assert built == expected and _codes(built, document) == []
    assert any("FILE-1" in note and "FILE-3" in note and "r1" in note for note in notes)  # the files taken from r1 are named
    assert not any("FILE-2" in note and "без изменений" in note for note in notes)


def test_a_file_sent_with_the_bytes_of_the_first_is_unchanged() -> None:
    document, first = _document(), _first()
    built, notes = _expand(_delta(first, files=(copy.deepcopy(first["artifacts"]["generated_files"][0]),)), first, document)
    assert built["artifacts"]["generated_files"] == first["artifacts"]["generated_files"] and _codes(built, document) == []
    assert any("FILE-1" in note and "FILE-2" in note and "FILE-3" in note for note in notes)


def test_a_new_file_is_added_and_a_path_the_first_holds_is_a_duplicate() -> None:
    document, first = _document(), _first()
    extra = _file("FILE-4", "def test_four():\n    assert True\n", "tests/test_4.py")
    answer = _delta(first, files=(extra,), generated_symbols=[{"file_id": "FILE-4", "symbol_id": "SYMBOL-004", "locator": {"kind": "python_module_function", "function_name": "test_four"}}],
                    case_symbols=[{"case_id": "TC-batch-a-003", "file_id": "FILE-4", "symbol_id": "SYMBOL-004"}], removed_files=["FILE-3"])
    built, _notes = _expand(answer, first, document)
    assert [row["file_id"] for row in built["artifacts"]["generated_files"]] == ["FILE-1", "FILE-2", "FILE-4"]
    assert {(row["file_id"], row["symbol_id"]) for row in built["artifacts"]["implementation_relations"] if row["case_id"] == "TC-batch-a-003"} == {("FILE-4", "SYMBOL-004")}
    assert _codes(built, document) == []
    clash = _delta(first, files=(_file("FILE-4", "def test_four():\n    pass\n", "tests/test_1.py"),))
    assert "AUTOMATION_DUPLICATE_PATH" in _codes(_expand(clash, first, document)[0], document)


def test_a_file_to_remove_goes_with_its_symbols_and_its_cases_must_be_given_another_method() -> None:
    document, first = _document(), _first()
    gone = _delta(first, removed_files=["FILE-3"])
    from tools.automation_validation import ShortFormError

    with pytest.raises(ShortFormError) as refused:  # the case of FILE-3 still points to it: the refusal names the file and the case, not a row of the table built here
        _expand(gone, first, document)
    assert "removed_files[0]" in refused.value.detail and "FILE-3" in refused.value.detail and "TC-batch-a-003" in refused.value.detail
    moved = _delta(first, removed_files=["FILE-3"], case_symbols=[{"case_id": "TC-batch-a-003", "file_id": "FILE-1", "symbol_id": "SYMBOL-001"}])
    again, _notes = _expand(moved, first, document)
    assert [row["file_id"] for row in again["artifacts"]["generated_files"]] == ["FILE-1", "FILE-2"]
    assert all(row["file_id"] != "FILE-3" for row in again["artifacts"]["generated_symbols"])
    assert _codes(again, document) == []


@pytest.mark.parametrize("answer", [{"removed_files": ["FILE-9"]}, {"removed_files": "FILE-2"}, {"removed_files": [2]}])
def test_a_file_to_remove_that_the_first_has_not_is_refused(answer: dict) -> None:
    from tools.automation_validation import ShortFormError

    document, first = _document(), _first()
    with pytest.raises(ShortFormError):
        _expand(_delta(first, **answer), first, document)


def test_a_file_both_removed_and_sent_is_refused() -> None:
    from tools.automation_validation import ShortFormError

    document, first = _document(), _first()
    with pytest.raises(ShortFormError) as refused:
        _expand(_delta(first, files=(_file("FILE-2", "x = 1\n", "tests/test_2.py"),), removed_files=["FILE-2"]), first, document)
    assert "removed_files[0]" in refused.value.detail and "прислан в generated_files" in refused.value.detail  # the answer's own words, not the cases of r1 that still point to the file


def test_the_first_revision_has_nothing_to_remove() -> None:
    from tools.automation_validation import ShortFormError, expand_short

    document = _document()
    answer = _first(document)
    answer["artifacts"]["removed_files"] = ["FILE-1"]
    with pytest.raises(ShortFormError):
        expand_short(answer, document, None, 1)


def test_a_case_named_in_the_answer_is_taken_from_it_and_the_others_from_the_first() -> None:
    document, first = _document(), _first()
    first["artifacts"]["generated_symbols"].append({"file_id": "FILE-1", "symbol_id": "SYMBOL-NEW", "locator": {"kind": "python_module_function", "function_name": "test_new"}})
    answer = _delta(first, case_symbols=[{"case_id": "TC-batch-a-002", "file_id": "FILE-1", "symbol_id": "SYMBOL-NEW"}])
    answer["artifacts"]["generated_files"] = []
    built, _notes = _expand(answer, first, document)
    rows = built["artifacts"]["implementation_relations"]
    assert {(row["file_id"], row["symbol_id"]) for row in rows if row["case_id"] == "TC-batch-a-002"} == {("FILE-1", "SYMBOL-NEW")}
    assert [row for row in rows if row["case_id"] != "TC-batch-a-002"] == [row for row in first["artifacts"]["implementation_relations"] if row["case_id"] != "TC-batch-a-002"]
    assert len(rows) == len(first["artifacts"]["implementation_relations"])


def test_the_setup_of_a_case_is_taken_from_the_answer_when_it_names_one_and_from_the_first_otherwise() -> None:
    document = shaped_document({"steps": [1], "setups": 2}, {"steps": [1], "setups": 1})
    methods = {"TC-batch-a-001": ("FILE-1", "SYMBOL-001"), "TC-batch-a-002": ("FILE-2", "SYMBOL-002")}
    first = generated(document, {key: FILES[key] for key in ("FILE-1", "FILE-2")}, methods, extra_symbols=(("FILE-1", "SYMBOL-SETUP", "prepare_all"), ("FILE-2", "SYMBOL-SETUP-B", "prepare_b")))
    first["artifacts"]["implementation_relations"] = full_rows(document, methods, {("TC-batch-a-002", "SETUP-batch-a-002-01"): ("FILE-2", "SYMBOL-SETUP-B")})
    new_setups = [{"kind": "setup", "case_id": "TC-batch-a-001", "setup_id": f"SETUP-batch-a-001-0{k}", "file_id": "FILE-2", "symbol_id": "SYMBOL-SETUP-B"} for k in (1, 2)]
    answer = _delta(first, implementation_relations=new_setups)
    built, _notes = _expand(answer, first, document)
    rows = built["artifacts"]["implementation_relations"]
    assert [row for row in rows if row["kind"] == "setup" and row["case_id"] == "TC-batch-a-001"] == new_setups
    assert [row for row in rows if row["kind"] == "setup" and row["case_id"] == "TC-batch-a-002"] == [row for row in first["artifacts"]["implementation_relations"] if row["kind"] == "setup" and row["case_id"] == "TC-batch-a-002"]
    assert [row for row in rows if row["kind"] != "setup"] == [row for row in first["artifacts"]["implementation_relations"] if row["kind"] != "setup"]


def test_the_symbols_of_a_sent_file_are_the_answers_when_it_names_any_and_the_firsts_otherwise() -> None:
    document, first = _document(), _first()
    text = FILES["FILE-2"] + "\n# changed\n"
    kept, _notes = _expand(_delta(first, files=(_file("FILE-2", text, "tests/test_2.py"),)), first, document)
    assert kept["artifacts"]["generated_symbols"] == first["artifacts"]["generated_symbols"]
    renamed = {"file_id": "FILE-2", "symbol_id": "SYMBOL-002", "locator": {"kind": "python_module_function", "function_name": "test_two_renamed"}}
    taken, _notes = _expand(_delta(first, files=(_file("FILE-2", text, "tests/test_2.py"),), generated_symbols=[renamed]), first, document)
    assert [row for row in taken["artifacts"]["generated_symbols"] if row["file_id"] == "FILE-2"] == [renamed]
    assert [row for row in taken["artifacts"]["generated_symbols"] if row["file_id"] != "FILE-2"] == [row for row in first["artifacts"]["generated_symbols"] if row["file_id"] != "FILE-2"]
    assert _codes(taken, document) == []


def test_what_the_answer_leaves_out_is_the_firsts_and_the_revision_is_the_stage() -> None:
    document, first = _document(), _first()
    first["artifacts"]["manual_dispositions"] = []
    first["artifacts"]["diagnostics"] = []
    answer = {"schema_version": "5.0.0", "stage": "tc-to-autotest", "warnings": [], "artifacts": {"generated_files": []}}
    built, _notes = _expand(answer, first, document)
    assert built["artifacts"]["automation_revision"] == 2 and built["artifacts"]["source"] == first["artifacts"]["source"]
    assert built["artifacts"]["manual_dispositions"] == [] and built["artifacts"]["automation_status"] == "GENERATED"


def test_an_answer_that_holds_what_a_second_revision_held_before_is_passed_as_it_is() -> None:
    document, first = _document(), _first()
    full = copy.deepcopy(first)
    full["artifacts"]["automation_revision"] = 2
    full["artifacts"]["generated_files"][0] = _file("FILE-1", "def test_one():\n    assert 5 == 5\n", "tests/test_1.py")
    built, notes = _expand(full, first, document)
    assert built == full and notes == []


def test_a_blocked_second_revision_is_never_filled_from_the_first() -> None:
    document, first = _document(), _first()
    blocked = {"schema_version": "5.0.0", "stage": "tc-to-autotest", "warnings": [], "artifacts": {
        "automation_status": "BLOCKED", "automation_revision": 2, "generated_files": [], "generated_symbols": [], "implementation_relations": [], "manual_dispositions": [],
        "diagnostics": [{"code": "X", "message": "m"}]}}
    built, notes = _expand(copy.deepcopy(blocked), first, document)
    assert built == blocked and notes == []


def test_the_answer_of_a_changed_file_is_about_the_size_of_the_file() -> None:
    big = {f"FILE-{n}": f"def test_{n}():\n" + "    assert True\n" * 2000 for n in range(1, 6)}
    document = shaped_document(*({"steps": [2, 1]} for _ in range(5)))
    methods = {f"TC-batch-a-00{n}": (f"FILE-{n}", f"SYMBOL-00{n}") for n in range(1, 6)}
    first = generated(document, big, methods)
    first["artifacts"]["implementation_relations"] = full_rows(document, methods)
    changed = _file("FILE-3", big["FILE-3"] + "# fixed\n", "tests/test_3.py")
    delta = _delta(first, files=(changed,))
    size, whole = len(json.dumps(delta, ensure_ascii=False).encode()), len(json.dumps(first, ensure_ascii=False).encode())
    assert size < len(json.dumps(changed, ensure_ascii=False).encode()) + 800 and size < whole / 4
    assert _codes(_expand(delta, first, document)[0], document) == []


# ---- through the commands of the agent: r2 in the delta form is stored whole -----------------------------------------------------------------

def test_submit_takes_the_second_revision_in_the_delta_form_and_stores_the_whole_artifact(tmp_path: Path) -> None:
    from tests.helpers import prepare_stage, put_in_slot, submit_stage
    from tests.helpers_mode_b import run_generator, run_reviewer, shared_autotest_run
    from tools import pilot_state
    from tools.automation_validation import automation_sha256

    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    assert run_reviewer(run, "ТРЕБУЕТ ДОРАБОТКИ")[0] == 0
    assert prepare_stage(run["root"], "tc-to-autotest:r2", "--model-id", "model-automation")[0] == 0
    first = run["answers"][1][0]
    text = first["artifacts"]["generated_files"][0]["content"] + "# corrected\n"
    delta = _delta(first, files=({**first["artifacts"]["generated_files"][0], "content": text, "content_digest": _digest(text)},))
    put_in_slot(run["root"], "tc-to-autotest:r2", delta)
    code, out = submit_stage(run["root"], "tc-to-autotest:r2", None)
    assert code == 0, out
    state = pilot_state.derive_state(run["root"])
    digest = next(event["artifact_digest"] for event in state["events"] if event.get("stage_instance_id") == "tc-to-autotest:r2" and event["event_type"] == "CANDIDATE_PUBLISHED")
    stored = pilot_state.read_model_stage_artifact(run["root"], run["attempt"], "tc-to-autotest:r2", digest)["artifact"]
    assert stored["artifacts"]["generated_files"][0]["content"] == text and stored["artifacts"]["implementation_relations"] == first["artifacts"]["implementation_relations"]
    assert stored["artifacts"]["predecessor_automation_sha256"] == automation_sha256(first)
