"""C18, round 2: the short form raises only ``ShortFormError``, with the place in what the model wrote (the row of ``case_symbols``, ``generated_files``, ``removed_files``…), never in
the table the code built; the sweep puts every field of the answer through the types a JSON can carry.  A row of ``case_symbols`` is checked against the tables of the answer and of r1;
an empty ``manual_dispositions`` or ``excluded_cases`` of a delta is r1's; a blocked answer takes an empty ``case_symbols``; the order of the rows is the code's in the second revision too."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_short import case_rows, full_rows, generated, shaped_document
from tools.automation_validation import ShortFormError, expand_short, validate_automation_artifact

FILES = {f"FILE-{n}": f"def test_{n}():\n    assert {n} == {n}\n" for n in range(1, 5)}
METHODS = {f"TC-batch-a-00{n}": (f"FILE-{n}", f"SYMBOL-00{n}") for n in range(1, 5)}
HELPER = (("FILE-2", "SYMBOL-SETUP", "prepare_two"),)
BAD = [None, 7, [], {}, "", ["x"], {"a": 1}]


def _document() -> dict:
    """Four cases in four files; the case 2 has a manual step, the case 3 a setup (its helper stands in FILE-2), the case 5 a blocker for all it has."""
    return shaped_document({"steps": [1]}, {"steps": [1, 1], "manual": [2]}, {"steps": [1], "setups": 1}, {"steps": [1]}, {"steps": [1], "blocked": [1]})


def _first() -> tuple[dict, dict]:
    """(document, r1 in the old full form)."""
    document = _document()
    helper = {("TC-batch-a-003", document["test_cases"][2]["setup"][0]["setup_id"]): ("FILE-2", "SYMBOL-SETUP")}
    answer = generated(document, dict(FILES), METHODS, extra_symbols=HELPER)
    body = answer["artifacts"]
    body["implementation_relations"] = full_rows(document, METHODS, helper)
    body["manual_dispositions"] = [{"case_id": "TC-batch-a-002", "step_id": document["test_cases"][1]["steps"][1]["step_id"]}]
    body["excluded_cases"] = [{"case_id": "TC-batch-a-005"}]
    return document, answer


def _short_first() -> tuple[dict, dict]:
    document, answer = _first()
    short = copy.deepcopy(answer)
    rows = short["artifacts"]["implementation_relations"]
    short["artifacts"]["case_symbols"] = case_rows(METHODS)
    short["artifacts"]["implementation_relations"] = [row for row in rows if row["kind"] == "setup"]
    return document, short


def _delta(first: dict) -> dict:
    """r2 as the model writes it: FILE-2 changed (whole), its symbols, FILE-4 removed and the case 4 on a method of FILE-3, which names its symbols."""
    new = FILES["FILE-2"] + "# corrected\n"
    body = {"automation_revision": 2, "predecessor_automation_sha256": None, "correction_review_sha256": None,
            "generated_files": [{**next(row for row in first["artifacts"]["generated_files"] if row["file_id"] == "FILE-2"), "content": new}],
            "removed_files": ["FILE-4"],
            "generated_symbols": [row for row in first["artifacts"]["generated_symbols"] if row["file_id"] in ("FILE-2", "FILE-3")]
            + [{"file_id": "FILE-3", "symbol_id": "SYMBOL-004B", "locator": {"kind": "python_module_function", "function_name": "test_004b"}}],
            "case_symbols": [{"case_id": "TC-batch-a-004", "file_id": "FILE-3", "symbol_id": "SYMBOL-004B"}], "implementation_relations": []}
    import hashlib

    body["generated_files"][0]["content_digest"] = "sha256:" + hashlib.sha256(new.encode("utf-8")).hexdigest()
    return {"schema_version": "5.0.0", "stage": "tc-to-autotest", "warnings": [], "artifacts": body}


def _valid(answer: dict, document: dict) -> list[str]:
    answer = copy.deepcopy(answer)
    for key in ("predecessor_automation_sha256", "correction_review_sha256"):  # the digests of r1 and of its review: the code puts them at the write
        if answer["artifacts"]["automation_revision"] == 2:
            answer["artifacts"][key] = answer["artifacts"][key] or "sha256:" + "1" * 64
    return [row["code"] for row in validate_automation_artifact(answer, document)]


def test_the_bases_of_the_sweeps_are_the_forms_the_code_lays_out_whole() -> None:
    document, short = _short_first()
    built, _notes = expand_short(short, document, None, 1)
    assert _valid(built, document) == [] and built["artifacts"]["implementation_relations"] == _first()[1]["artifacts"]["implementation_relations"]
    document, first = _first()
    built, notes = expand_short(_delta(first), document, first, 2)
    assert _valid(built, document) == [], notes
    assert built["artifacts"]["manual_dispositions"] == first["artifacts"]["manual_dispositions"] and built["artifacts"]["excluded_cases"] == first["artifacts"]["excluded_cases"]


# ---- the sweep of the types ------------------------------------------------------------------------------------------------------------------

def _paths(body: dict) -> list[tuple]:
    """Every key of the answer, to the leaves: ``("generated_files", 0, "file_id")``; a table row by row, a dict by key."""
    out: list[tuple] = []

    def walk(value: Any, path: tuple) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                out.append((*path, key))
                if key not in ("content",):
                    walk(item, (*path, key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                out.append((*path, index))
                walk(item, (*path, index))

    walk(body, ())
    return out


def _with(answer: dict, path: tuple, value: Any, delete: bool = False) -> dict:
    out = copy.deepcopy(answer)
    holder = out["artifacts"]
    for key in path[:-1]:
        holder = holder[key]
    if delete:
        del holder[path[-1]]
    else:
        holder[path[-1]] = value
    return out


def _sweep(answer: dict, document: dict, first: dict | None, revision: int) -> list[tuple]:
    """(path, replacement, what came out) for every replacement that did not end in the answer or in ``ShortFormError``, or in an error that names no place."""
    failures = []
    for path in _paths(answer["artifacts"]):
        for value in [*BAD, "<delete>"]:
            changed = _with(answer, path, value, delete=value == "<delete>")
            try:
                expand_short(changed, document, first, revision)
            except ShortFormError as error:
                if len(path) > 1 and not any(str(item) in error.detail + " " + error.fix for item in path[:1]):
                    failures.append((path, value, "no place named: " + error.detail[:100]))
            except Exception as error:  # noqa: BLE001 — the point of the sweep
                failures.append((path, value, f"{type(error).__name__}: {str(error)[:80]}"))
    return failures


def test_no_field_of_a_first_revision_in_the_short_form_ends_in_anything_but_the_answer_or_a_short_form_error() -> None:
    document, short = _short_first()
    assert _sweep(short, document, None, 1) == []


def test_no_field_of_a_second_revision_delta_ends_in_anything_but_the_answer_or_a_short_form_error() -> None:
    document, first = _first()
    assert _sweep(_delta(first), document, first, 2) == []


def test_the_place_of_a_refusal_is_a_row_the_model_wrote() -> None:
    document, short = _short_first()
    short["artifacts"]["case_symbols"][2]["file_id"] = 5
    with pytest.raises(ShortFormError) as refused:
        expand_short(short, document, None, 1)
    assert "case_symbols[2]" in refused.value.detail and "implementation_relations[" not in refused.value.detail


# ---- a row of case_symbols against the tables --------------------------------------------------------------------------------------------------

def _refused(answer: dict, document: dict, first: dict | None = None, revision: int = 1) -> str:
    with pytest.raises(ShortFormError) as refused:
        expand_short(answer, document, first, revision)
    return refused.value.detail + " | " + refused.value.fix


@pytest.mark.parametrize(("row", "needles"), [
    ({"case_id": "TC-batch-a-001", "file_id": "FILE-9", "symbol_id": "SYMBOL-001"}, ["case_symbols[0]", "TC-batch-a-001", "файл FILE-9 не прислан и его нет в r1"]),  # a file the answer has not
    ({"case_id": "TC-batch-a-001", "file_id": "FILE-1", "symbol_id": "SYMBOL-404"}, ["case_symbols[0]", "TC-batch-a-001", "SYMBOL-404"]),  # a symbol it has not
    ({"case_id": "TC-batch-a-001", "file_id": "FILE-1", "symbol_id": "SYMBOL-002"}, ["case_symbols[0]", "SYMBOL-002", "FILE-2"]),  # a symbol of another file: where it stands
])
def test_a_row_of_a_first_revision_that_names_no_file_or_no_symbol_of_the_answer_is_refused_with_its_index_and_its_case(row: dict, needles: list[str]) -> None:
    document, short = _short_first()
    short["artifacts"]["case_symbols"][0] = row
    text = _refused(short, document)
    assert all(needle in text for needle in needles), text


def test_a_row_for_a_file_that_the_answer_removes_is_refused_with_the_index_and_the_file() -> None:
    document, first = _first()
    delta = _delta(first)
    delta["artifacts"]["case_symbols"] = [{"case_id": "TC-batch-a-004", "file_id": "FILE-4", "symbol_id": "SYMBOL-004"}]
    text = _refused(delta, document, first, 2)
    assert "case_symbols[0]" in text and "TC-batch-a-004" in text and "файл FILE-4 убран в removed_files" in text


def test_an_explicit_setup_row_that_names_no_file_or_no_symbol_of_the_answer_is_refused_at_its_row_and_its_case() -> None:
    document, short = _short_first()
    row = short["artifacts"]["implementation_relations"][0]  # the setup of the case 3
    row["file_id"] = "FILE-9"
    text = _refused(short, document)
    assert "implementation_relations[0]" in text and row["case_id"] in text and "файл FILE-9 не прислан и его нет в r1" in text, text
    row.update(file_id="FILE-2", symbol_id="SYMBOL-404")
    assert "implementation_relations[0]" in _refused(short, document) and "SYMBOL-404" in _refused(short, document)


def test_an_answer_of_the_old_form_whose_table_is_no_table_is_left_to_the_schema_as_it_is() -> None:
    document, first = _first()
    for table in (7, "x", {"a": 1}):
        answer = copy.deepcopy(first)
        answer["artifacts"]["implementation_relations"] = table
        assert expand_short(answer, document, None, 1) == (answer, [])


def test_a_removed_file_that_cases_still_point_to_is_refused_with_the_cases_and_what_to_write() -> None:
    document, first = _first()
    delta = _delta(first)
    delta["artifacts"]["case_symbols"] = []  # the case 4 stays on FILE-4 in r1
    text = _refused(delta, document, first, 2)
    assert "removed_files[0]" in text and "FILE-4" in text and "TC-batch-a-004" in text and "case_symbols" in text, text


def test_a_symbol_that_the_answer_drops_while_a_case_of_r1_still_points_to_it_is_refused_with_the_case() -> None:
    document, first = _first()
    delta = _delta(first)
    delta["artifacts"]["generated_symbols"] = [row for row in delta["artifacts"]["generated_symbols"] if row["symbol_id"] != "SYMBOL-003"]  # FILE-3 is named, SYMBOL-003 is not
    text = _refused(delta, document, first, 2)
    assert "TC-batch-a-003" in text and "SYMBOL-003" in text, text


def test_a_case_named_twice_with_the_same_method_is_refused_with_both_indexes() -> None:
    document, short = _short_first()
    short["artifacts"]["case_symbols"].append(dict(short["artifacts"]["case_symbols"][0]))
    text = _refused(short, document)
    assert "case_symbols[4]" in text and "case_symbols[0]" in text, text


def test_a_case_that_the_answer_excludes_is_refused_at_its_row() -> None:
    document, short = _short_first()
    short["artifacts"]["case_symbols"].append({"case_id": "TC-batch-a-005", "file_id": "FILE-1", "symbol_id": "SYMBOL-001"})
    text = _refused(short, document)
    assert "case_symbols[4]" in text and "TC-batch-a-005" in text and "excluded_cases" in text, text


def test_a_helper_of_a_setup_named_as_the_test_of_a_case_is_refused_at_its_row() -> None:
    document, short = _short_first()
    short["artifacts"]["case_symbols"][0] = {"case_id": "TC-batch-a-001", "file_id": "FILE-2", "symbol_id": "SYMBOL-SETUP"}
    text = _refused(short, document)
    assert "case_symbols[0]" in text and "SYMBOL-SETUP" in text and "setup" in text, text


# ---- a delta leaves out what is r1's ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("empty", [[], None])
def test_an_empty_manual_dispositions_and_excluded_cases_of_a_delta_are_r1s_and_the_answer_says_so(empty: Any) -> None:
    document, first = _first()
    delta = _delta(first)
    delta["artifacts"].update(manual_dispositions=copy.deepcopy(empty), excluded_cases=copy.deepcopy(empty))
    built, notes = expand_short(delta, document, first, 2)
    assert built["artifacts"]["manual_dispositions"] == first["artifacts"]["manual_dispositions"] and built["artifacts"]["excluded_cases"] == first["artifacts"]["excluded_cases"]
    text = " ".join(notes)
    assert "manual_dispositions" in text and "excluded_cases" in text and _valid(built, document) == []


def test_a_manual_dispositions_that_the_delta_writes_is_taken_as_sent() -> None:
    document, first = _first()
    delta = _delta(first)
    sent = [{"case_id": "TC-batch-a-002", "step_id": document["test_cases"][1]["steps"][1]["step_id"]}]
    delta["artifacts"]["manual_dispositions"] = sent
    delta["artifacts"]["excluded_cases"] = [{"case_id": "TC-batch-a-005"}]
    built, notes = expand_short(delta, document, first, 2)
    assert built["artifacts"]["manual_dispositions"] == sent and "manual_dispositions" not in " ".join(notes)


# ---- the rest ----------------------------------------------------------------------------------------------------------------------------------

def test_a_blocked_answer_takes_an_empty_case_symbols_and_an_empty_removed_files() -> None:
    document, _first_ = _first()
    blocked = {"schema_version": "5.0.0", "stage": "tc-to-autotest", "warnings": [], "artifacts": {"automation_status": "BLOCKED", "automation_revision": 1, "generated_files": [],
                                                                                          "generated_symbols": [], "implementation_relations": [], "case_symbols": [], "removed_files": []}}
    built, _notes = expand_short(blocked, document, None, 1)
    assert "case_symbols" not in built["artifacts"] and "removed_files" not in built["artifacts"]
    blocked["artifacts"]["case_symbols"] = [{"case_id": "TC-batch-a-001", "file_id": "FILE-1", "symbol_id": "SYMBOL-001"}]
    assert "case_symbols" in _refused(blocked, document)


def test_the_rows_of_a_second_revision_that_names_a_removed_files_key_and_writes_its_rows_are_put_in_order_by_the_code() -> None:
    document, first = _first()
    rows = list(reversed(first["artifacts"]["implementation_relations"]))  # the model wrote the rows by hand, in the wrong order
    answer = copy.deepcopy(first)
    answer["artifacts"].update(automation_revision=2, implementation_relations=rows, removed_files=[], predecessor_automation_sha256=None, correction_review_sha256=None)
    built, _notes = expand_short(answer, document, first, 2)
    assert built["artifacts"]["implementation_relations"] == first["artifacts"]["implementation_relations"]


# ---- the texts of the role -----------------------------------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_the_role_does_not_ask_the_second_revision_for_the_whole_file_set() -> None:
    skill = _text("skills/tc-to-autotest/SKILL.md")
    assert "complete proposed generated file set" not in skill


def test_the_role_says_what_the_two_keys_are_what_a_row_replaces_and_the_two_guesses_of_the_models() -> None:
    flat = " ".join(_text("skills/tc-to-autotest/SKILL.md").split())
    assert "keys of the answer only" in flat and "replacing all that case's pairs" in flat
    assert "several `setup` rows" in flat and "`param_group`" in flat and "same `symbol_id`" in flat


def test_the_sample_of_the_second_revision_shows_neither_manual_dispositions_nor_excluded_cases() -> None:
    sample = _text("skills/tc-to-autotest/references/artifact-sample.md")
    after = sample.split("```")[2]  # what follows the sample of the first revision: the second is told in words
    assert "manual_dispositions" in after and "excluded_cases" in after and "r1" in after and "то же" not in after


def test_the_role_is_not_longer_than_it_was_before_the_change() -> None:
    from tools.step_size import role_files

    assert sum(len(path.read_bytes().replace(b"\r\n", b"\n")) for path in role_files("tc-to-autotest")) <= 21_829


def test_the_dry_run_of_a_refused_row_is_a_stage_artifact_refusal_with_the_place(tmp_path: Path) -> None:
    from tests.helpers import prepare_stage, put_in_slot, submit_stage
    from tests.helpers_mode_b import shared_autotest_run
    from tests.test_automation_revision_budget import automation

    run = shared_autotest_run(tmp_path)
    prepare_stage(run["root"], "tc-to-autotest:r1")
    short = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    short["artifacts"]["case_symbols"] = [{"case_id": "TC-batch-a-001", "file_id": 5, "symbol_id": "SYMBOL-products"}]
    short["artifacts"]["implementation_relations"] = []
    put_in_slot(run["root"], "tc-to-autotest:r1", short)
    code, out = submit_stage(run["root"], "tc-to-autotest:r1", None, "--dry-run")
    assert code == 2 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "case_symbols[0]" in json.dumps(out, ensure_ascii=False), out
