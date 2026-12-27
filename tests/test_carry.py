"""v0.9, B5: the print of a requirement, the groups the cases tie, which of them are carried (П1); what keeps two runs from having one code (П2); the
fragment the code cuts for a carried batch (step 1); the prints of the places of the requirements in the documents (step 2); the source of a carry
and the receipt of what is taken from it (step 3)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import letter_digest
from tests.helpers_project import CSV, python_project, write
from tests.helpers_run import DOCS, build_generated_run, published_plan_of, scan_nested, stage_call, submit_plan, submit_scope, write_slot
from tests.test_requirements_file import DOC, _marked
from tests.test_review_canaries import _answer, _select
from tests.test_reuse_cases import REVIEW, _follow, _new, _own_context, _source
from tools import carry, carry_records, model_inputs, model_records, stage_steps
from tools.canonical_document import with_digest
from tests.helpers_short import shaped_document
from tools.carry import carry_choice, carry_plan, code_differences, cut_fragment, requirement_blocks, requirement_print, tied_groups
from tools.fixes import CLOSE_RUN_FIX
from tools.refusal_log import spent_stages
from tools.model_records import ModelReuseMismatch
from tools.orchestrate_test_case_revision import journal_assembly
from tools.run_report import _repeat_lines, _section_lines
from tools.pilot_state import derive_state, publish_bound, publish_context_selection, read_attempt_receipt, read_effective_canonical


def _requirement(number: int, text: str, mark: str = "docs/spec.md:7 — строка") -> dict[str, Any]:
    return {"source_requirement_id": f"SREQ-{number:04}", "text": text, "provenance": [mark]}


def _document(texts: list[str], cases: list[tuple[int, ...]], **groups: str) -> dict[str, Any]:
    """A canonical document of one canonical requirement per source one; case ``TC-k`` checks the requirements of ``cases[k-1]``;
    ``TC2="PG-1"`` puts a case into a group of parameters."""
    return {
        "source_requirements": [_requirement(number, text) for number, text in enumerate(texts, start=1)],
        "source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{n:04}", "canonical_requirement_ids": [f"CREQ-{n:04}"]}
                                         for n in range(1, len(texts) + 1)],
        "test_cases": [{"case_id": f"TC-{k}", "requirement_ids": [f"CREQ-{n:04}" for n in numbers],
                        **({"param_group": groups[f"TC{k}"]} if f"TC{k}" in groups else {})}
                       for k, numbers in enumerate(cases, start=1)],
        "requirements": [{"requirement_id": f"CREQ-{n:04}", "text": "", "provenance": []} for n in range(1, len(texts) + 1)],
    }


def _carried(plan: dict[str, Any]) -> list[str]:
    return [case for group in plan["carried"] for case in group["case_ids"]]


def test_the_number_and_the_line_are_no_part_of_the_print() -> None:
    assert requirement_print(_requirement(1, "а", "docs/spec.md:7 — x")) == requirement_print(_requirement(9, "а", "docs/spec.md:40-42, 51 — y"))
    assert requirement_print(_requirement(1, "а", "docs/spec.md:7")) != requirement_print(_requirement(1, "а", "docs/other.md:7"))


def test_a_chain_of_cases_is_one_group() -> None:
    assert tied_groups(_document(["а", "б", "в", "г"], [(1, 2), (2, 3), (4,)])) == [
        (["SREQ-0001", "SREQ-0002", "SREQ-0003"], ["TC-1", "TC-2"]), (["SREQ-0004"], ["TC-3"])]


def test_the_cases_of_one_param_group_are_one_group() -> None:
    assert tied_groups(_document(["а", "б"], [(1,), (2,)], TC1="PG-1", TC2="PG-1")) == [(["SREQ-0001", "SREQ-0002"], ["TC-1", "TC-2"])]


def test_a_requirement_put_in_before_moves_the_numbers_and_nothing_else() -> None:
    source = _document(["а", "б"], [(1,), (2,)])
    plan = carry_plan(source, [_requirement(1, "новое"), _requirement(2, "а"), _requirement(3, "б")])
    assert [group["requirements"] for group in plan["carried"]] == [{"SREQ-0001": "SREQ-0002"}, {"SREQ-0002": "SREQ-0003"}]
    assert plan["affected"] == ["SREQ-0001"] and plan["left"] == []


def test_a_changed_requirement_leaves_its_whole_group() -> None:
    source = _document(["а", "б", "в", "г", "д"], [(1, 2), (3,), (4,), (5,)])
    plan = carry_plan(source, [_requirement(1, "а"), _requirement(2, "б иначе"), _requirement(3, "в"), _requirement(4, "г"), _requirement(5, "д")])
    assert _carried(plan) == ["TC-2", "TC-3", "TC-4"] and plan["affected"] == ["SREQ-0001", "SREQ-0002"]
    assert plan["left"] == [{"source_requirement_ids": ["SREQ-0001", "SREQ-0002"], "case_ids": ["TC-1"], "gone": ["SREQ-0002"]}]


def _resting(call: str = "", types: str = "", *, doc: str = "docs/spec.md", setup: bool = False, schema: str = "") -> dict[str, Any]:
    """Five requirements on the lines 1, 3, 5, 7, 9 of *doc*, a case each; the first case calls the operation OP-1 whose mark is *call* (in its ``setup``
    where *setup*) and holds an input whose type is described at *types*, and an output whose ``schema_ref`` is described at *schema*."""
    source = _document(["а", "б", "в", "г", "д"], [(1,), (2,), (3,), (4,), (5,)])
    source["source_requirements"] = [_requirement(n, text, f"{doc}:{2 * n - 1} — x") for n, text in enumerate(["а", "б", "в", "г", "д"], start=1)]
    source["operation_capabilities"] = [{"capability_id": "OP-1", "provenance": [call or f"{doc}:1 — x"]}]
    step = {"operation": {"capability_id": "OP-1"}, "inputs": [{"type_provenance": [types or f"{doc}:1 — x"]}],
            "outputs": [{"source": {"kind": "schema_ref", "provenance": [schema or f"{doc}:1 — x"]}}]}
    source["test_cases"][0]["setup" if setup else "steps"] = [step]
    return source


def _edited(source: dict[str, Any], number: int) -> dict[str, Any]:
    return carry_plan(source, [{**row, "text": row["text"] + " иначе"} if row["source_requirement_id"] == f"SREQ-{number:04}" else row
                               for row in source["source_requirements"]])


def test_a_case_that_calls_an_operation_cited_on_a_changed_line_is_carried_and_the_reviewer_is_told() -> None:
    plan = _edited(_resting(call="docs/spec.md:6 — x"), 3)  # the line 6 stands in the block of the third requirement
    assert _carried(plan) == ["TC-1", "TC-2", "TC-4", "TC-5"] and plan["operations_to_check"] == {"OP-1": ["TC-1"]}


def test_a_case_that_holds_a_type_described_on_a_changed_line_is_written_again() -> None:
    plan = _edited(_resting(types="docs/spec.md:5 — x"), 3)
    assert _carried(plan) == ["TC-2", "TC-4", "TC-5"]


def test_an_operation_cited_on_a_line_nothing_changed_at_is_carried_as_before() -> None:
    assert _carried(_edited(_resting(call="docs/spec.md:4 — x", types="docs/spec.md:4 — x"), 3)) == ["TC-1", "TC-2", "TC-4", "TC-5"]


def test_an_operation_no_carried_case_calls_asks_nothing() -> None:
    source = _resting(call="docs/spec.md:5 — x")
    source["test_cases"][0]["steps"] = []
    plan = _edited(source, 3)
    assert _carried(plan) == ["TC-1", "TC-2", "TC-4", "TC-5"] and plan["operations_to_check"] == {}


@pytest.mark.parametrize("mark", ["docs/spec.md:4-6 — x", "docs/spec.md:2,6 — x", "docs/spec.md:2, 6 — x", "docs/spec.md:6", "docs/spec.md:3–6 — x",
                                  "docs/spec.md:6 - x", "docs/spec.md:1-1000000 — x", "./docs/spec.md:6 — x", "docs\\spec.md:6 — x",
                                  "удаляет статьи автора (docs/spec.md:6)", "удаляет статьи автора (docs/spec.md:4-6)"],
                         ids=["range", "list", "list-with-space", "no-description", "en-dash-range", "dash-separator", "huge-range", "dot-slash", "backslash",
                              "in-brackets", "range-in-brackets"])
def test_every_form_of_a_cited_line_is_read(mark: str) -> None:
    assert _carried(_edited(_resting(types=mark), 3)) == ["TC-2", "TC-4", "TC-5"]
    assert _edited(_resting(call=mark), 3)["operations_to_check"] == {"OP-1": ["TC-1"]}


@pytest.mark.parametrize("doc", ["docs/spec.rst", "docs/spec.adoc", "docs/spec.markdown", "docs/my spec.md"])
def test_a_document_of_any_kind_the_package_takes_is_read(doc: str) -> None:
    assert _carried(_edited(_resting(types=f"{doc}:6 — x", doc=doc), 3)) == ["TC-2", "TC-4", "TC-5"]


def _lines_run_in_carry(source: dict[str, Any]) -> int:
    """How many lines of ``tools/carry.py`` the plan of an edited source runs, counted by a trace (no clock); more than 20 000 stops the count."""
    import os
    import sys

    path, count, before = os.path.normcase(carry.__file__), 0, sys.gettrace()

    def local(frame: Any, event: str, _arg: Any) -> Any:
        nonlocal count
        if event == "line":
            count += 1
            if count > 20_000:
                raise AssertionError("the plan runs the range line by line")
        return local

    sys.settrace(lambda frame, event, _arg: local if os.path.normcase(frame.f_code.co_filename) == path else None)
    try:
        _edited(source, 3)
    finally:
        sys.settrace(before)
    return count


def test_a_range_costs_the_same_at_any_width() -> None:
    assert _lines_run_in_carry(_resting(call="docs/spec.md:1-1000000 — x")) == _lines_run_in_carry(_resting(call="docs/spec.md:1-10 — x"))


def test_no_requirements_leave_the_share_at_one() -> None:
    plan = carry_plan({"source_requirements": [], "source_to_canonical_mappings": [], "test_cases": []}, [])
    assert plan["carried"] == [] and plan["affected"] == [] and plan["share"] == 1.0


def test_a_type_of_the_setup_is_read() -> None:
    assert _carried(_edited(_resting(types="docs/spec.md:6 — x", setup=True), 3)) == ["TC-2", "TC-4", "TC-5"]


def test_the_schema_a_check_cites_is_read() -> None:
    assert _carried(_edited(_resting(schema="docs/spec.md:6 — x"), 3)) == ["TC-2", "TC-4", "TC-5"]


def test_a_range_that_holds_no_changed_line_is_carried() -> None:
    assert _carried(_edited(_resting(call="docs/spec.md:1-4 — x"), 3)) == ["TC-1", "TC-2", "TC-4", "TC-5"]


def test_the_reason_of_a_carry_that_goes_nowhere_names_the_requirements_a_case_rests_on() -> None:
    rows, blocks = _read(TEXT_OF_PAGE)
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows,
              "operation_capabilities": [{"capability_id": "OP-1", "provenance": [f"{PAGE}:1 — x"]}]}
    source["test_cases"][0]["steps"] = [{"operation": {"capability_id": "OP-1"}, "inputs": [{"type_provenance": [f"{PAGE}:11 — x"]}]}]
    chosen = carry_choice(source, blocks, *_read(TEXT_OF_PAGE.replace("по фамилии", "по имени")))
    assert chosen["carried"] == [] and "опираются на строки изменённых требований (SREQ-0002)" in chosen["reason"], chosen


def test_a_requirement_named_twice_is_doubt() -> None:
    source = _document(["а", "б", "в"], [(1,), (2,), (3,)])
    plan = carry_plan(source, [_requirement(1, "а"), _requirement(2, "б"), _requirement(3, "в"), _requirement(4, "в")])
    assert _carried(plan) == ["TC-1", "TC-2"] and plan["affected"] == ["SREQ-0003", "SREQ-0004"]


def test_a_requirement_no_case_checks_is_written_again() -> None:
    plan = carry_plan(_document(["а", "б", "в"], [(1,), (2,)]), [_requirement(1, "а"), _requirement(2, "б"), _requirement(3, "в")])
    assert plan["affected"] == ["SREQ-0003"]


def test_a_requirement_whose_canonical_requirement_lost_its_cases_is_written_again() -> None:
    source = _document(["а", "б", "в"], [(1,), (2,), (3,)])
    source["source_to_canonical_mappings"][0]["canonical_requirement_ids"] = ["CREQ-0001", "CREQ-0004"]  # a successor by subtraction: no case is left of the second
    plan = carry_plan(source, [_requirement(1, "а"), _requirement(2, "б"), _requirement(3, "в")])
    assert _carried(plan) == ["TC-2", "TC-3"] and plan["affected"] == ["SREQ-0001"]


def _first_gone(place: str, said: str) -> dict[str, Any]:
    """The plan of a repeat of four requirements that lost the first: *said* stands in the question to the analyst, the diagnostic, the canonical
    requirement or the case of the second."""
    source = _document(["а", "б", "в", "г"], [(1,), (2,), (3,), (4,)])
    answered = {"owned_source_requirement_ids": [row["source_requirement_id"] for row in source["source_requirements"]],
                "requirements": source["requirements"], "test_cases": source["test_cases"],
                "analyst_questions": [{"question": said, "requirement_ids": ["CREQ-0002"]}] if place == "question" else [],
                "diagnostics": [{"code": "N", "message": said}] if place == "diagnostic" else []}
    if place == "canon":
        source["requirements"][1]["text"] = said
    if place == "case":
        source["test_cases"][1]["title"] = said
    return carry_plan(source, [_requirement(number, text) for number, text in enumerate(["б", "в", "г"], start=1)], answers=[answered])


@pytest.mark.parametrize(("place", "said"), [("question", "SREQ-0002 противоречит SREQ-0001?"), ("diagnostic", "SREQ-0002 противоречит SREQ-0001"),
                                             ("canon", "см. SREQ-0001"), ("case", "см. SREQ-0001")], ids=["question", "diagnostic", "canon", "case"])
def test_a_group_whose_text_names_a_requirement_outside_it_is_written_again(place: str, said: str) -> None:
    plan = _first_gone(place, said)
    assert _carried(plan) == ["TC-3", "TC-4"] and plan["affected"] == ["SREQ-0001"]


def test_a_question_that_names_its_own_requirement_goes_with_it() -> None:
    assert _carried(_first_gone("question", "SREQ-0002 — какой формат?")) == ["TC-2", "TC-3", "TC-4"]


def test_a_case_that_names_the_old_number_of_its_requirement_is_written_again() -> None:
    assert _carried(_first_gone("case", "проверка SREQ-0002")) == ["TC-3", "TC-4"]


def test_with_over_half_affected_nothing_is_carried() -> None:
    plan = carry_plan(_document(["а", "б", "в"], [(1,), (2,), (3,)]), [_requirement(1, "а"), _requirement(2, "x"), _requirement(3, "y")])
    assert plan["carried"] == [] and plan["affected"] == ["SREQ-0001", "SREQ-0002", "SREQ-0003"] and plan["share"] == 0.667


def test_the_fragments_cut_from_the_effective_canon_are_taken_and_assembled_as_they_are(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = _source(tmp_path)
    canon = read_effective_canonical(source["run_root"], source["attempt_id"])["document"]
    answered = journal_assembly(source["run_root"], source["attempt_id"])[2]
    run = _follow(source, reuse_marker=False)
    plan = json.loads(Path(source["plan"]).read_bytes())
    for batch, fragment, stage in zip(plan["batches"], answered, run["stages"], strict=True):
        cut = cut_fragment(canon, fragment, {item: item for item in batch["owned_source_requirement_ids"]}, plan, batch, fragment["context_receipt"])
        assert stage_call(capsys, "prepare", run["run_root"], stage)[0] == 0
        write_slot(run["run_root"], stage, cut)
        code, said = stage_call(capsys, "submit", run["run_root"], stage)  # the check of a fragment, as for an answer of a model
        assert code == 0, said
    assert journal_assembly(run["run_root"], run["attempt_id"])[0] == canon


def _second_of_two(code: str = "src/app.py:3", written: tuple[str, ...] = (), first: tuple[str, str] = ("а", "а"), bare: bool = False, **answered: Any) -> dict[str, Any]:
    """The cut that carries the second requirement of a source batch of two (now ``SREQ-0007``, two lines lower); ``code`` — the place of the mark of
    the code, ``first`` — the text of the first requirement in the source and in the new run, ``written`` — the requirements a generator writes in the same batch, ``answered`` — more of what the source batch recorded."""
    canon = _document([first[0], "б"], [(1,), (2,)])
    canon["requirements"] = [{"requirement_id": f"CREQ-{n:04}", "display_order": n, "text": "условие",
                              "provenance": [f"{PAGE}:7 — раздел (SREQ-{n:04})", f"{code} — SREQ-{n:04}"]} for n in (1, 2)]
    for case, called in zip(canon["test_cases"], ["CAP-a", "CAP-b"]):
        case["steps"] = [{"operation": {"kind": "project_action", "capability_id": called}}]
    canon["operation_capabilities"] = [{"capability_id": name} for name in ("CAP-a", "CAP-b", "CAP-idle")]
    if bare:  # the second requirement waits for the answer to its question and has no case
        del canon["test_cases"][1]
    recorded = {"owned_source_requirement_ids": ["SREQ-0001", "SREQ-0002"], "requirements": canon["requirements"], "test_cases": canon["test_cases"],
                "operation_capabilities": canon["operation_capabilities"], **answered}
    batch = {"batch_id": "BATCH-x", "namespace": "B1", "header_digest": "h", "context_receipt_digest": "c", "owned_source_requirement_ids": ["SREQ-0007", *written]}
    plan = {"digest": "p", "source_requirements": [_requirement(7, "б", f"{PAGE}:9 — строка"), _requirement(8, first[1])]}  # the first as the new run holds it
    return cut_fragment(canon, recorded, {"SREQ-0002": "SREQ-0007"}, plan, batch, {"digest": "c"}, documents={PAGE})


def test_a_cut_takes_what_belongs_to_its_requirements_under_their_new_numbers() -> None:
    cut = _second_of_two(written=("SREQ-0008",), analyst_questions=[{"question": "оба?", "requirement_ids": ["CREQ-0001", "CREQ-0002"]},
                                                                    {"question": "первое?", "requirement_ids": ["CREQ-0001"]}])
    assert cut["source_to_canonical_mappings"] == [{"source_requirement_id": "SREQ-0007", "canonical_requirement_ids": ["CREQ-0002"]}]
    assert [(case["case_id"], case["display_order"]) for case in cut["test_cases"]] == [("TC-2", 1)]
    assert [row["capability_id"] for row in cut["operation_capabilities"]] == ["CAP-b", "CAP-idle"]  # «idle»: declared by the batch, called by no case
    assert "analyst_questions" not in cut  # a question that names a requirement left out is not carried, whole or cut: the generator of the batch is given it


def test_a_question_no_generator_is_given_stays_with_the_requirement_carried() -> None:
    cut = _second_of_two(analyst_questions=[{"question": "оба?", "requirement_ids": ["CREQ-0001", "CREQ-0002"]}, {"question": "первое?", "requirement_ids": ["CREQ-0001"]}])
    assert cut["analyst_questions"] == [{"question": "оба?", "requirement_ids": ["CREQ-0002"]}]  # the code answers this batch alone: else nobody asks it again


def test_a_diagnostic_of_the_source_goes_unless_it_names_only_what_is_left_out() -> None:
    said = ["про TC-2", "про TC-1.", "про CREQ-0001 и TC-2", "про всю пачку", "про SREQ-0001"]
    cut = _second_of_two(diagnostics=[{"code": "N", "message": message} for message in said])
    assert [row["message"] for row in cut["diagnostics"]] == ["про TC-2", "про CREQ-0001 и TC-2", "про всю пачку"]


def test_a_cut_names_the_places_and_the_ids_of_the_new_run() -> None:
    cut = _second_of_two(analyst_questions=[{"question": "SREQ-0002 и SREQ-0001?", "requirement_ids": ["CREQ-0002"]}],
                         diagnostics=[{"code": "N", "message": "про SREQ-0002."}])
    assert cut["requirements"][0]["provenance"] == [f"{PAGE}:9 — строка", "src/app.py:3 — SREQ-0007"]
    assert cut["analyst_questions"][0]["question"] == "SREQ-0007 и SREQ-0001?"  # an id not carried stays the source's
    assert cut["diagnostics"][0]["message"] == "про SREQ-0007."


def test_the_id_inside_the_path_of_a_mark_of_the_code_keeps_its_name() -> None:
    cut = _second_of_two("src/SREQ-0002/Foo.java:3")
    assert cut["requirements"][0]["provenance"][1] == "src/SREQ-0002/Foo.java:3 — SREQ-0007"


def test_the_canon_of_a_plan_that_writes_anew_follows_the_requirements() -> None:
    whole = _document(["а", "б", "в"], [(3,), (1,), (2,)])
    whole["source_requirements"] = [{**row, "display_order": number} for number, row in enumerate(whole["source_requirements"], start=1)]  # as a plan has them
    whole["requirements"] = [{"requirement_id": f"CREQ-{n:04}"} for n in (1, 2, 3)]

    def batch(requirements: list[int], cases: list[int]) -> dict[str, Any]:
        return {"source_to_canonical_mappings": [whole["source_to_canonical_mappings"][n - 1] for n in requirements],
                "requirements": [whole["requirements"][n - 1] for n in requirements], "test_cases": [whole["test_cases"][k - 1] for k in cases]}

    ordered = [batch([3, 1], [1, 2]), batch([2], [3])]  # the carried batch, its answer in its own order; the batch written anew
    document = {**whole, **{name: [row for part in ordered for row in part[name]] for name in ("source_to_canonical_mappings", "requirements", "test_cases")}}
    carry_records.in_requirement_order({"order": "requirements"}, ordered, document)
    assert [case["case_id"] for case in document["test_cases"]] == ["TC-3", "TC-1", "TC-2"]  # TC-2 stays behind TC-1, as its batch answered
    assert [row["requirement_id"] for row in document["requirements"]] == ["CREQ-0002", "CREQ-0003", "CREQ-0001"]


PAGE = "docs/spec.md"
TEXT_OF_PAGE = ("# Документ\n\nВводная.\n\n## Телефон\n\nFR-1. Телефон — 10 цифр. Для юрлиц — 12.\n\n"
                "## Поиск\n\nFR-2. Поиск по фамилии.\n\nFR-3. Список по 5.\n")


def _read(text: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The markup of a page — one requirement a line that begins «FR-», its record the first sentence after the number — and its blocks."""
    found = [(number, line) for number, line in enumerate(text.splitlines(), start=1) if line.startswith("FR-")]
    rows = [_requirement(n, ". ".join(line.split(". ")[:2]).rstrip(".") + ".", f"{PAGE}:{number} — x") for n, (number, line) in enumerate(found, start=1)]
    return rows, requirement_blocks(rows, {PAGE: text.encode("utf-8")})


def _chosen(text: str) -> dict[str, Any]:
    """What a run of the page ``text`` carries from the accepted run of ``TEXT_OF_PAGE``, one case a requirement."""
    rows, blocks = _read(TEXT_OF_PAGE)
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}
    return carry_choice(source, blocks, *_read(text))


LONG_PAGE = TEXT_OF_PAGE + "".join(f"\nFR-{number}. Поле {number} обязательно.\n" for number in range(4, 11))


def _two_parts(page: str = LONG_PAGE, edited: str = "Список по 7", left: tuple[str, ...] = ("CREQ-0091",), **flags: bool) -> dict[str, Any]:
    """An accepted set where the first requirement has a second part without a case (*left* — those a question to the analyst stands for), and what a run with an edited page carries of it."""
    rows, blocks = _read(page)
    source = {**_document([""] * len(rows), [(1,), (1, 2), *((number,) for number in range(2, len(rows) + 1))]), "source_requirements": rows, "requirements_without_case": list(left)}
    for name in left or ("CREQ-0091",):
        source["source_to_canonical_mappings"][0]["canonical_requirement_ids"].append(name)
        source["requirements"].append({"requirement_id": name, "text": "", "provenance": []})
    return carry_choice(source, blocks, *_read(page.replace("Список по 5", edited)), **flags)


def test_a_part_left_to_the_analyst_holds_back_no_case_of_its_requirement() -> None:
    """Live run 84 again (27.12): «нарушение уникальности — 409» waited for the analyst, and twelve cases of refusals were written anew for it."""
    chosen = _two_parts()
    assert (chosen["affected"], chosen["cases"], chosen["needs"], chosen["waiting"]) == (["SREQ-0003"], {"total": 11, "kept": 10}, {}, ["SREQ-0001"])


@pytest.mark.parametrize("given", [
    {"page": TEXT_OF_PAGE, "edited": "Список по 5"}, {"page": LONG_PAGE.split("\nFR-9")[0]}, {"left": ("CREQ-0091", "CREQ-0092")},
], ids=["a-set-too-small-for-a-question", "no-room-for-a-question-of-the-model", "two-that-wait-and-an-edit"])
def test_with_no_room_for_questions_the_requirement_is_written_anew(given: dict[str, Any]) -> None:
    """Found by k1 (27.12): a line removed from a document of five left the set over its limit, and the run could not go on."""
    chosen = _two_parts(**given)
    assert "SREQ-0001" in chosen["affected"] and "waiting" not in chosen


def test_a_receipt_of_before_has_a_requirement_that_waits_in_part_written_anew() -> None:
    before = _two_parts(waits=False)
    assert "SREQ-0001" in before["affected"] and "waiting" not in before


def test_a_part_that_lost_its_case_has_its_requirement_written_anew() -> None:
    assert "SREQ-0001" in _two_parts(left=())["affected"]


HIDDEN = "vault://catalog/api-token"


def _refused_now(**flags: bool) -> dict[str, Any]:
    """An accepted set whose second case shows the handle of a secret its setup uses — a check of this version refuses it, a release before took it — and what a run of the same page carries of it."""
    rows, blocks = _read(TEXT_OF_PAGE)
    cases = shaped_document(*({"steps": [1], "setups": int(number == 2)} for number in (1, 2, 3)))["test_cases"]
    for number, case in enumerate(cases, start=1):
        case.update(case_id=f"TC-{number}", requirement_ids=[f"CREQ-{number:04}"])
    cases[1]["setup"][0]["inputs"] = [{"input_id": "INPUT-S", "display_order": 1, "target": {"location": "header", "name": "X-Token", "sensitive": True},
                                       "source": {"kind": "secret_handle", "handle": HIDDEN, "safe_label": "токен каталога"},
                                       "semantic_type": {"kind": "json", "type": "string"}, "type_provenance": ["test"]}]
    cases[1]["title"] += f" {HIDDEN}"
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows, "test_cases": cases}
    return carry_choice(source, blocks, *_read(TEXT_OF_PAGE), **flags)


def test_a_case_a_check_of_this_version_refuses_is_not_carried_and_its_requirement_is_written_anew() -> None:
    chosen = _refused_now()
    assert chosen["affected"] == chosen["new_checks"] == ["SREQ-0002"] and _carried(chosen) == ["TC-1", "TC-3"]
    assert [row["code"] for row in chosen["items"] if not row["taken"]] == ["CASE_NEW_CHECKS"]


def test_a_receipt_of_before_carries_such_a_case_as_it_did() -> None:
    before = _refused_now(rechecked=False)
    assert before["affected"] == [] and "new_checks" not in before


def test_the_report_names_the_requirements_written_anew_for_the_checks_of_this_version() -> None:
    lines = _repeat_lines({"model_calls": [], "carried_cases": {"run_id": "a" * 32, "cases": 3, "carried": 2, "models": "m", "anew": [], "new_checks": ["FR-2"]}})
    assert "- Прежние кейсы по требованиям FR-2 не проходят проверки этой версии пакета: эти требования написаны заново." in lines


def test_a_line_of_a_block_outside_the_record_affects_its_requirement() -> None:
    assert _chosen(TEXT_OF_PAGE)["affected"] == []
    assert _chosen(TEXT_OF_PAGE.replace("юрлиц — 12", "юрлиц — 11"))["affected"] == ["SREQ-0001"]


def test_a_requirement_moved_under_another_heading_is_affected() -> None:
    moved = TEXT_OF_PAGE.replace("## Поиск\n\nFR-2. Поиск по фамилии.\n\n", "FR-2. Поиск по фамилии.\n\n## Поиск\n\n")
    assert _chosen(moved)["affected"] == ["SREQ-0002"]


@pytest.mark.parametrize(("old", "new", "reason"), [
    ("Вводная.", "Иная вводная.", "изменены строки вне требований: docs/spec.md. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел без требований заставляет писать все кейсы заново"),
    ("FR-2. Поиск по фамилии.\n\nFR-3. Список по 5.", "FR-3. Список по 5.\n\nFR-2. Поиск по фамилии.", "общие требования стоят в другом порядке: docs/spec.md"),
], ids=["a-line-outside-the-blocks", "requirements-changed-places"])
def test_a_change_of_a_document_outside_its_requirements_carries_nothing(old: str, new: str, reason: str) -> None:
    chosen = _chosen(TEXT_OF_PAGE.replace(old, new))
    assert (chosen["carried"], chosen.get("reason")) == ([], reason)


def test_where_no_case_has_its_lines_confirmed_the_reason_says_so() -> None:
    changed = TEXT_OF_PAGE.replace("юрлиц — 12", "юрлиц — 11").replace("по фамилии", "по имени").replace("по 5", "по 6")  # every requirement line says another thing
    assert _chosen(changed)["reason"] == "ни у одного кейса прошлого прогона не подтверждены те же требования и строки документов"


def test_with_over_half_of_the_requirements_affected_the_reason_says_so() -> None:
    changed = TEXT_OF_PAGE.replace("юрлиц — 12", "юрлиц — 11").replace("по фамилии", "по имени")
    assert _chosen(changed)["reason"] == ("изменено или удалено требований: 2 из 3; кейсов прошлого прогона 3, могло бы перенестись 1 — "
                                          "меньше половины, и требований затронуто больше половины: все кейсы будут написаны заново. Если прошлый набор уже в Zephyr, загрузите новый, а прошлый перенесите в архив: иначе останутся две версии одних проверок")


def test_the_reason_counts_the_cases_a_changed_requirement_takes_with_it() -> None:
    rows, blocks = _read(TEXT_OF_PAGE)
    source = {**_document(["", "", ""], [(1, 2, 3)]), "source_requirements": rows}  # one case checks all three
    chosen = carry_choice(source, blocks, *_read(TEXT_OF_PAGE.replace("юрлиц — 12", "юрлиц — 11")))
    assert chosen["reason"] == ("изменено или удалено требований: 1 из 3; кейсов прошлого прогона 1, могло бы перенестись 0 — "
                                "меньше половины, и требований затронуто больше половины: все кейсы будут написаны заново. Если прошлый набор уже в Zephyr, загрузите новый, а прошлый перенесите в архив: иначе останутся две версии одних проверок")


def _wide(changed: str = "") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Ten requirements, the first of them said as *changed* adds: the shape of a document with a section of rules common to every operation."""
    return _read("# Документ\n\n" + "".join(f"FR-{n}. Правило {n}{changed if n == 1 else ''}.\n\n" for n in range(1, 11)))


def test_the_limit_is_over_half_of_the_requirements_and_of_the_cases() -> None:
    from tools.carry import MOST_AFFECTED

    rows, blocks = _wide()
    source = {**_document([""] * 10, [tuple(range(1, 9)), (9,), (10,)]), "source_requirements": rows}  # one case checks the first eight
    assert MOST_AFFECTED == 0.5
    assert [(len(sources), len(cases)) for sources, cases in tied_groups(source)] == [(8, 1), (1, 1), (1, 1)]
    chosen = carry_choice(source, blocks, *_wide(" и ещё"))  # eight of ten requirements are affected, two of the three cases stay: carried
    assert [group["case_ids"] for group in chosen["carried"]] == [["TC-2"], ["TC-3"]] and len(chosen["affected"]) == 8
    assert carry_choice(source, blocks, *_wide())["affected"] == []  # nothing changed: all is carried


def test_the_reason_of_a_document_with_common_rules_says_how_many_cases_stay() -> None:
    rows, blocks = _wide()
    source = {**_document([""] * 10, [tuple(range(1, 9)), (9,), (10,)]), "source_requirements": rows}
    text = "# Документ\n\n" + "".join(f"FR-{n}. Правило {n}{' и ещё' if n in (1, 9, 10) else ''}.\n\n" for n in range(1, 11))
    assert carry_choice(source, blocks, *_read(text))["reason"] == ("изменено или удалено требований: 3 из 10; кейсов прошлого прогона 3, могло бы перенестись 0 — "
                                                                    "меньше половины, и требований затронуто больше половины: все кейсы будут написаны заново. Если прошлый набор уже в Zephyr, загрузите новый, а прошлый перенесите в архив: иначе останутся две версии одних проверок")


def _planned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    root, _said = _marked(tmp_path, monkeypatch, capsys)
    assert submit_scope(capsys, root, {"decision": "continue"})[0] == 0  # the second requirement says TBD: the code leaves it out, and the human lets it go on
    code, said = submit_plan(capsys, root)
    assert code == 0, said
    return root


def _blocks_of(root: Path) -> dict[str, Any]:
    attempt_id = str(derive_state(root)["attempts"][-1]["attempt_id"])
    return read_attempt_receipt(root, attempt_id, "requirement-blocks", "ARTIFACT_PUBLISHED")["record"]["blocks"]


def test_a_run_whose_plan_stands_holds_the_prints_of_its_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    blocks = _blocks_of(_planned(tmp_path, monkeypatch, capsys))
    assert [row["path"] for row in blocks["documents"]] == [DOC]
    # the second is left out of the scope (its result is unclear) and cuts its block all the same; the fourth is written in other words
    assert [row["verbatim"] for row in blocks["requirements"]] == [True, True, True, False]


def test_the_repeat_of_a_plan_writes_the_receipt_a_cut_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    with monkeypatch.context() as cut:
        cut.setattr(carry, "publish_blocks", lambda _root: {})
        root = _planned(tmp_path, monkeypatch, capsys)
    with pytest.raises((OSError, ValueError)):
        _blocks_of(root)
    code, said = submit_plan(capsys, root)
    assert code == 0, said
    assert _blocks_of(root)["requirements"]


def test_a_receipt_that_cannot_be_written_is_said_in_the_answer_and_stops_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys)
    assert submit_scope(capsys, root, {"decision": "continue"})[0] == 0

    def broken(*_args: Any) -> None:
        raise TypeError("поломка в нашем коде")

    monkeypatch.setattr(carry, "requirement_blocks", broken)
    code, said = submit_plan(capsys, root)
    assert code == 0 and said["result"]["requirement_blocks_error"] == "TypeError: поломка в нашем коде", said
    with pytest.raises((OSError, ValueError)):
        _blocks_of(root)


@pytest.mark.parametrize("cases", [[()], [(9,)]], ids=["a-case-of-no-requirement", "a-canonical-requirement-nothing-maps-to"])
def test_a_source_canon_that_does_not_hang_together_carries_nothing(cases: list[tuple[int, ...]]) -> None:
    rows, blocks = _read(TEXT_OF_PAGE)
    chosen = carry_choice({**_document(["", "", ""], cases), "source_requirements": rows}, blocks, rows, blocks)
    assert chosen["carried"] == [] and chosen["reason"].startswith("канон прогона-источника не разбирается")


def _accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, blocks: bool = True, evidence: list[str] | None = None) -> dict[str, Any]:
    """An accepted run of two requirements, one a line of ``PAGE`` — the documents of every run here are that page —, with its ``requirement-blocks``."""
    monkeypatch.setattr(carry, "run_documents", lambda *_run: {PAGE: "Оплата.\nВозврат.\n".encode()})
    rows = [{"source_requirement_id": item, "display_order": line, "text": text, "provenance": [f"{PAGE}:{line} — {text}"], "digest": letter_digest("a")}
            for line, (item, text) in enumerate([("SREQ-payment", "Оплата."), ("SREQ-refund", "Возврат.")], start=1)]
    run = build_generated_run(tmp_path, requirements=rows)
    stage_steps.prepare(run["run_root"], REVIEW, invocation_id="reviewer-subagent-1", fresh_context=True)
    _select(run, {**_answer(run), **({"evidence": evidence} if evidence else {})})
    if blocks:
        carry.publish_blocks(run["run_root"])
    return run


def _found(source: dict[str, Any], run_root: Path) -> dict[str, Any]:
    state = derive_state(run_root)
    rows = json.loads(Path(source["plan"]).read_bytes())["source_requirements"]
    return carry.carry_from(source["project"].resolve(), run_root.resolve(), state, state["attempts"][-1], source["run_root"].name, rows)


def _carrying(source: dict[str, Any], change: str = "") -> dict[str, Any]:
    """A second run with the plan of ``source`` and the receipt of a carry of all of it; *change* — the label of a generator the receipt says instead."""
    run = _follow(source, reuse_marker=False)
    root = run["run_root"].resolve()
    found = _found(source, root)
    value = carry.carried_value(found, published_plan_of(root, run["attempt_id"]), carry.carried_batches(source["project"].resolve(), found))
    if change:
        value["batches"][-1]["origin"] = {**value["batches"][-1]["origin"], "labels": [change]}
    publish_bound(root, run["attempt_id"], "carried-cases", {"carried": value})
    return run


def _proved(source: dict[str, Any], run: dict[str, Any]) -> dict[str, Any] | None:
    state = derive_state(run["run_root"])
    return carry.proved_carry(source["project"].resolve(), run["run_root"].resolve(), state, state["attempts"][-1])


def test_the_carry_of_a_run_is_proved_against_its_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    carried = _proved(source, _carrying(source))["carried"]
    document = read_effective_canonical(source["run_root"], source["attempt_id"])["document"]
    assert [row["origin"]["labels"] for row in carried["batches"]] == [["invoke-1"], ["invoke-2"]] and carried["affected"] == []
    assert [case["case_id"] for row in carried["batches"] for case in row["cases"]] == [case["case_id"] for case in document["test_cases"]]


@pytest.mark.parametrize("edited", ["a-field-of-the-receipt", "a-case-of-the-source"])
def test_a_carry_that_differs_from_its_source_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edited: str) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run = _carrying(source, change="invoke-9" if edited == "a-field-of-the-receipt" else "")
    if edited == "a-case-of-the-source":
        held = source["run_root"] / "receipts" / f"{source['attempt_id']}.effective-canonical.json"
        held.write_bytes(held.read_bytes().replace("Проверить сценарий".encode(), "Проверить иначе".encode()))
    with pytest.raises(ModelReuseMismatch, match="MODEL_REUSE_MISMATCH"):
        _proved(source, run)


def test_a_refused_answer_the_code_writes_ends_the_run_with_its_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _carrying(_accepted(tmp_path, monkeypatch))
    whole = carry.code_fragment

    def broken(root: Path, attempt_id: str, batch_id: str) -> tuple[dict[str, Any], str]:  # a defect of the cut: a batch without its cases
        fragment, run_id = whole(root, attempt_id, batch_id)
        return with_digest({**{key: value for key, value in fragment.items() if key != "digest"}, "test_cases": []}), run_id

    monkeypatch.setattr(carry, "code_fragment", broken)
    for _call in range(2):  # the same refusal and the same way out, however often it is asked
        code, refused = stage_call(capsys, "prepare", run["run_root"], run["stages"][0])
        assert (code, refused["code"], refused["family"], refused["fix"]) == (2, "MODEL_REUSE_MISMATCH", "STOP_NEW_RUN", CLOSE_RUN_FIX), refused
    assert spent_stages(run["run_root"]) == set()  # no retry of a model is spent on it


def test_a_source_without_the_prints_of_its_documents_carries_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch, blocks=False)
    assert "requirement-blocks" in _found(source, _follow(source, reuse_marker=False)["run_root"])["reason"]


@pytest.mark.parametrize("why", ["PACK_OLD", "requirement-blocks"], ids=["a-release-before-0-11", "no-prints-of-its-documents"])
def test_a_source_a_refusal_without_files_stops_is_not_compared_by_its_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    source = _accepted(tmp_path, monkeypatch, blocks=why != "requirement-blocks")
    run_root = _follow(source, reuse_marker=False)["run_root"]
    if why == "PACK_OLD":
        monkeypatch.setattr(carry, "BEFORE_0_11", {model_inputs.run_source(source["project"], source["run_root"].name)["pack"]})
    monkeypatch.setattr(carry, "code_differences", lambda *_runs: pytest.fail("код сравнивают после отказов, которым файлы не нужны"))
    assert {"PACK_OLD": carry.REASONS["PACK_OLD"]}.get(why, why) in _found(source, run_root)["reason"]


def test_a_plan_that_carries_goes_on_after_an_update_of_the_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # begun in v0.10.1, cut between two batches
    source = _accepted(tmp_path, monkeypatch)
    run_root = _follow(source, reuse_marker=False)["run_root"]
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: letter_digest("f"))
    assert "reason" not in _found(source, run_root)


def test_a_source_of_another_rest_of_a_document_is_dropped_by_its_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run_root = _follow(source, reuse_marker=False)["run_root"]
    monkeypatch.setattr(carry, "run_documents", lambda *_run: {PAGE: "Оплата.\nВозврат.\n# Прочее\nНовая строка.\n".encode()})
    monkeypatch.setattr(carry, "code_differences", lambda *_runs: pytest.fail("код сравнивают у источника, которого отсеяла квитанция"))
    read, how_whole = model_inputs.run_source, []
    monkeypatch.setattr(model_inputs, "run_source", lambda *asked, **how: how_whole.append(how.get("whole", True)) or read(*asked, **how))
    assert _found(source, run_root) == {"reason": f"изменены строки вне требований: {PAGE}. Ответ на вопрос аналитика ставьте в строку требования или сразу под ней: новый раздел без требований заставляет писать все кейсы заново", "code": "DOCS_OUTSIDE", "decided": True}
    assert how_whole == [False]  # the source is never read whole


def test_a_search_reads_the_files_of_the_run_that_carries_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    carry.publish_blocks(_follow(source, reuse_marker=False)["run_root"])
    run_root = _follow(source, reuse_marker=False)["run_root"].resolve()
    read: list[Path] = []
    monkeypatch.setattr(carry, "_frozen_files", lambda _project, root, *_rest, **_how: read.append(root) or {"src/app.py": [root.name]})  # no code is the same
    monkeypatch.setattr(model_inputs, "source_refusal", lambda *_source: None)  # the second earlier run, not accepted, is compared too
    assert carry.plan_source(run_root)[0] is None
    assert (read.count(run_root), len(read)) == (1, 3)


@pytest.mark.parametrize("file", ["src/evidence.py", "src/extra.py"], ids=["read-by-the-scan", "not-read-by-the-scan"])
def test_a_source_whose_reviewer_was_given_a_file_carries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str) -> None:
    source = _accepted(tmp_path, monkeypatch, evidence=[file])
    assert "reason" not in _found(source, _follow(source, reuse_marker=False)["run_root"].resolve())


def test_a_run_whose_reviewer_was_given_a_file_proves_its_carry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.project_inventory import read_execution_baseline, read_inventory_receipt, select_context_batches

    source = _accepted(tmp_path, monkeypatch)
    run = _carrying(source)
    root = run["run_root"].resolve()
    attempt = derive_state(root)["attempts"][-1]
    baseline = read_execution_baseline(root.parent.parent, root, root / "baselines" / (attempt["baseline_digest"].removeprefix("sha256:") + ".json"))
    inventory = read_inventory_receipt(root.parent.parent, root, root / "inventories" / (baseline["inventory_digest"].removeprefix("sha256:") + ".json"))
    only = [row["opaque_id"] for row in inventory["files"] if row["project_path"] == "src/extra.py"]  # the receipt ``provide_reviewer_evidence`` publishes
    publish_context_selection(root, run["attempt_id"], select_context_batches(inventory, source["project"].resolve(), only, byte_budget=4096)[0]["receipt"])
    assert _proved(source, run) is not None


def test_a_file_given_to_the_reviewer_and_changed_afterwards_carries_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch, evidence=["src/extra.py"])
    write(source["project"], "src/extra.py", "extra = 3\n")
    run_root, attempt_id = _new(source["project"])
    _own_context(run_root, attempt_id, source["project"])
    assert "src/extra.py" in _found(source, run_root)["reason"]


def test_a_changed_file_of_the_code_carries_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    write(source["project"], "src/extra.py", "extra = 3\n")
    run_root, attempt_id = _new(source["project"])
    _own_context(run_root, attempt_id, source["project"])
    assert "src/extra.py" in _found(source, run_root)["reason"]


def _differences_after(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str, text: str, **request: Any) -> list[str]:
    """Two scans of one project with the same *request*, ``changed`` written between them: what the second run says keeps it from the code of the first."""
    project = python_project(tmp_path, runtime=False)
    if request.get("cases"):
        write(project, request["cases"], CSV)
    code, first = scan_nested(project, monkeypatch, **request)
    assert code == 0, first
    write(project, changed, text)
    code, second = scan_nested(project, monkeypatch, new_run=True, **request)
    assert code == 0, second
    source_root, run_root = Path(first["run_root"]), Path(second["run_root"])
    source_state, state = derive_state(source_root), derive_state(run_root)
    source = {"run_id": source_root.name, "root": source_root, "state": source_state, "attempt": source_state["attempts"][-1]}
    return code_differences(project, run_root, state, state["attempts"][-1], source)


def test_a_changed_document_of_the_task_leaves_the_code_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _differences_after(tmp_path, monkeypatch, DOCS, "Пользователь видит список и пустое состояние.\n") == []


def test_a_changed_file_of_the_code_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _differences_after(tmp_path, monkeypatch, "services/api/src/app.py", "X = 2\n") == ["services/api/src/app.py"]


def test_without_docs_an_edited_document_is_a_difference_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run without ``--docs`` (it takes the CSV of its cases instead: a scan with neither is refused, DOCS_REQUIRED) takes as its documents every file of its context that is no
    source code, and P2 compares each of them: the rest of such a file (``requirement-blocks``) never keeps a carry that P2 would let through."""
    assert _differences_after(tmp_path, monkeypatch, DOCS, "Пользователь видит список и пустое состояние.\n", docs=None, cases="cases/zephyr.csv") == [DOCS]


def _samples(run: dict[str, Any], text: str) -> None:
    """The style samples of ``.skillsrc`` — ``text`` is the CSV of the team's cases — published for the attempt of *run*."""
    from tools.style_samples import select
    from tools.cases_import import parse_zephyr_csv

    data = text.encode("utf-8")
    model_inputs.publish_style_samples(run["run_root"].resolve(), run["attempt_id"], "qa/style.csv", data, select(parse_zephyr_csv(data), "qa/style.csv")[0])


def test_samples_of_style_only_in_the_new_run_carry_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run = _follow(source, reuse_marker=False)
    _samples(run, CSV)
    assert "образцы стиля" in _found(source, run["run_root"])["reason"]


def test_the_same_samples_of_style_in_both_runs_carry_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run = _follow(source, reuse_marker=False)
    for each in (source, run):
        _samples(each, CSV)
    assert "reason" not in _found(source, run["run_root"])


@pytest.mark.parametrize("damage", ["gone", "not json", "a byte changed"])
def test_a_receipt_of_style_samples_of_the_source_that_does_not_read_carries_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str) -> None:
    source = _accepted(tmp_path, monkeypatch)
    _samples(source, CSV)
    run = _follow(source, reuse_marker=False)
    held = source["run_root"] / "receipts" / f"{source['attempt_id']}.style-samples.json"
    held.unlink() if damage == "gone" else held.write_bytes(b"{not json" if damage == "not json" else held.read_bytes().replace(b"cases", b"cazes", 1))
    with pytest.raises(model_records.ReuseSourceInvalid, match="style-samples"):
        _found(source, run["run_root"])


def test_no_earlier_run_says_nothing_and_a_run_that_never_carries_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run_root = _follow(source, reuse_marker=False)["run_root"].resolve()
    monkeypatch.setattr(carry, "cases_never_carried", lambda *_run: carry.reason_for("NO_CARRY_CSV"))
    assert carry.plan_source(run_root) == (None, carry.REASONS["NO_CARRY_CSV"])
    assert carry.plan_source(run_root)[0] is None


def test_a_source_that_does_not_carry_gives_its_reason_to_the_plan_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch, blocks=False)
    run_root = _follow(source, reuse_marker=False)["run_root"].resolve()
    found, reason = carry.plan_source(run_root)
    assert found is None and "requirement-blocks" in str(reason)


def test_where_the_marking_wrote_most_requirements_in_its_own_words_the_reason_says_how_many_stand_verbatim() -> None:
    rows, blocks = _read(TEXT_OF_PAGE)
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}
    loose = [rows[0], *({**row, "text": "Иными словами: " + row["text"]} for row in rows[1:])]
    chosen = carry_choice(source, blocks, loose, requirement_blocks(loose, {PAGE: TEXT_OF_PAGE.encode("utf-8")}))
    assert chosen["carried"] == [] and chosen["reason"] == ("дословно в документе стоят требований: 1 из 3 (33 %); остальные разметка записала своими словами — "
                                                            "затронуто больше половины: кейсы пишутся заново")


FIVE = "# Документ\n\n" + "".join(f"FR-{n}. Правило {n}.\n\n" for n in range(1, 6))


def test_where_most_are_not_verbatim_the_reason_says_so_before_the_order() -> None:
    rows, blocks = _read(FIVE)
    source = {**_document([""] * 5, [(1,), (2,), (3,), (4,), (5,)]), "source_requirements": rows}
    swapped = FIVE.replace("FR-1. Правило 1.\n\nFR-2. Правило 2.", "FR-2. Правило 2.\n\nFR-1. Правило 1.")
    new, _ = _read(swapped)
    new = [*new[:2], *({**row, "text": "Иными словами: " + row["text"]} for row in new[2:])]  # three of five in its own words
    reason = carry_choice(source, blocks, new, requirement_blocks(new, {PAGE: swapped.encode("utf-8")}))["reason"]
    assert reason.startswith("дословно в документе стоят требований: 2 из 5 (40 %)"), reason


def test_a_removed_requirement_is_no_change_of_none() -> None:
    text = "# Документ\n\n" + "".join(f"FR-{n}. Правило {n}.\n\n" for n in range(1, 11))
    rows, blocks = _read(text)
    source = {**_document([""] * 10, [tuple(range(1, 11))]), "source_requirements": rows}  # one case checks all ten
    reason = carry_choice(source, blocks, *_read(text.replace("FR-1. Правило 1.\n\n", "")))["reason"]
    assert reason.startswith("изменено или удалено требований: 1 из 9; кейсов прошлого прогона 1, могло бы перенестись 0"), reason


def test_a_release_before_0_11_is_said_in_a_short_phrase_without_the_fingerprints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run_root = _follow(source, reuse_marker=False)["run_root"].resolve()
    monkeypatch.setattr(carry, "BEFORE_0_11", {model_inputs.run_source(source["project"], source["run_root"].name)["pack"]})
    reason = carry.plan_source(run_root)[1]
    assert reason == f"прогон {source['run_root'].name}: {carry.REASONS['PACK_OLD']}" and "sha256" not in reason


def test_the_reason_of_a_source_the_choice_refused_wins_over_a_newer_one_that_does_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    newer = _follow(source, reuse_marker=False)["run_root"].resolve()
    root = _follow(source, reuse_marker=False)["run_root"].resolve()

    def asked(_project: Path, _root: Path, _state: Any, _attempt: Any, run_id: str, *_rest: Any, **_how: Any) -> dict[str, Any]:
        return {"reason": "y", "decided": True} if run_id == source["run_root"].name else {"reason": f"прогон {run_id}: ревью кейсов не принято (ревью нет)"}

    monkeypatch.setattr(carry, "carry_from", asked)
    assert newer.name != root.name and carry.plan_source(root) == (None, "y")


def test_the_texts_describe_the_carry_by_cases_and_tell_the_agent_to_retell_the_reason() -> None:
    root = Path(__file__).resolve().parents[1]
    how_to_use, scan_md = [(root / name).read_text(encoding="utf-8") for name in ("HOW-TO-USE.md", "skills/orchestrate/references/scan.md")]
    assert "Перенос идёт группами" not in how_to_use and "goes whole or not at all" not in scan_md
    assert "Перенос идёт по кейсам: кейс переносится, если не изменились требования, которые он проверяет" in how_to_use
    assert "Кейс, который зовёт операцию, описанную изменённой строкой, переносится" in how_to_use
    assert "В прогоне с автотестами кейсы переносятся так же, а автотесты пишутся заново." in how_to_use
    assert "the cases are carried one by one" in scan_md and "retell it to the human once" in scan_md
    assert "into a run with autotests nothing is carried" not in scan_md and "a run with autotests carries its cases too" in scan_md


def _scoped(text: str, out: int, **more: Any) -> dict[str, Any]:
    """:func:`_chosen` of a run whose scope leaves the requirement *out* of the page out: its blocks are of the whole marking."""
    rows, blocks = _read(TEXT_OF_PAGE)
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}
    marked, here = _read(text)
    return carry_choice(source, blocks, [row for row in marked if row["source_requirement_id"] != f"SREQ-{out:04}"], here, **more)


@pytest.mark.parametrize("text", [TEXT_OF_PAGE, TEXT_OF_PAGE.replace("по фамилии", "по имени")], ids=["as it was", "edited too"])
def test_a_requirement_the_scope_leaves_out_is_not_removed(text: str) -> None:
    chosen = _scoped(text, 2)
    assert ([row["id"] for row in chosen["outside"]], chosen["removed"], _carried(chosen)) == (["SREQ-0002"], [], ["TC-1", "TC-3"])
    assert [row["code"] for row in chosen["items"]] == [None, "CASE_REQ_OUTSIDE", None]


def test_a_requirement_the_document_lost_is_removed_beside_one_out_of_the_scope() -> None:
    chosen = _scoped(TEXT_OF_PAGE.replace("FR-3. Список по 5.\n", ""), 2)
    assert ([row["id"] for row in chosen["outside"]], [row["id"] for row in chosen["removed"]]) == (["SREQ-0002"], ["SREQ-0003"])


def test_a_receipt_of_before_counts_what_the_scope_leaves_out_as_removed() -> None:
    chosen = _scoped(TEXT_OF_PAGE, 2, scoped=False)
    assert "outside" not in chosen and [row["id"] for row in chosen["removed"]] == ["SREQ-0002"]


# ---- an update of the package: the accepted cases are carried, what the models answered is not taken ------------------------------------------


def test_the_cases_are_carried_after_an_update_of_the_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: letter_digest("f"))
    assert "reason" not in _found(source, _follow(source, reuse_marker=False)["run_root"])
    assert _proved(source, _carrying(source))["carried"]["source"]["run_id"] == source["run_root"].name


@pytest.mark.parametrize("old", ["a-line-less", "a-line-more", "a-line-outside"])
def test_a_document_divided_another_way_carries_nothing_of_what_differs(old: str) -> None:
    """The receipt of an older version may divide a document into blocks another way than this one: a difference only forbids."""
    rows, blocks = _read(TEXT_OF_PAGE)
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}
    theirs = json.loads(json.dumps(blocks))
    if old == "a-line-outside":
        theirs["documents"][0]["rest"] = letter_digest("e")
    else:
        theirs["requirements"][1]["blocks"] = theirs["requirements"][1]["blocks"][:-1] if old == "a-line-less" else [*theirs["requirements"][1]["blocks"], theirs["requirements"][0]["blocks"][0]]
    plan = carry_choice(source, theirs, *_read(TEXT_OF_PAGE))
    assert "TC-2" not in _carried(plan)


# ---- № 183: a section appears, goes or changes (27.12) ------------------------------------------------------------------------------------

SHEET = "# Документ\n\nВводная.\n\n## Телефон\n\nFR-1. Телефон — 10 цифр.\n\n## Поиск\n\nFR-2. Поиск по фамилии.\n\nFR-3. Список по 5.\n\n## Общие\n\nВсе ошибки — 422.\n"
COMMENTS = "\n## Комментарии\n\nОтвет 409 на повтор.\n"


def _marking(text: str, marks: tuple[str, ...]) -> tuple[list[dict[str, Any]], dict[str, Any], tuple[Any, ...]]:
    """The markup of a page — one requirement a line that begins with one of *marks* —, its blocks and what is read of it to prove that lines only moved."""
    found = [(number, line) for number, line in enumerate(text.splitlines(), start=1) if line.startswith(marks)]
    rows = [_requirement(n, line, f"{PAGE}:{number} — x") for n, (number, line) in enumerate(found, start=1)]
    documents = {PAGE: text.encode("utf-8")}
    return rows, requirement_blocks(rows, documents), (rows, documents, None)


def _edited_page(old: str, new: str, *, marks: tuple[str, ...] = ("FR-",), more: tuple[str, ...] = (), sectioned: bool = True) -> dict[str, Any]:
    """What a run of the page *new* carries from the accepted run of the page *old*, one case a requirement; *more* — the marks the new marking takes besides, *sectioned* off: a receipt of before."""
    rows, blocks, _read_of = _marking(old, marks)
    if not sectioned:
        blocks = {**blocks, "documents": [{key: value for key, value in row.items() if key != "sections"} for row in blocks["documents"]]}
    source = {**_document(["" for _row in rows], [(number,) for number in range(1, len(rows) + 1)]), "source_requirements": rows}
    mine, held, pages = _marking(new, (*marks, *more))
    return carry_choice(source, blocks, mine, held, pages=lambda: pages)


def _taken_cases(chosen: dict[str, Any]) -> list[str]:
    return sorted(case for group in chosen["carried"] for case in group["case_ids"])


@pytest.mark.parametrize("sectioned", [True, False], ids=["sections-in-the-receipt", "a-receipt-of-before"])
def test_lines_that_stood_outside_the_requirements_and_are_requirements_now_write_their_section_anew(sectioned: bool) -> None:
    chosen = _edited_page(SHEET + COMMENTS, SHEET + COMMENTS, more=("Ответ 409",), sectioned=sectioned)
    assert _taken_cases(chosen) == ["TC-1", "TC-2", "TC-3"] and chosen["affected"] == ["SREQ-0004"]
    assert chosen["anew_sections"] == [{"section": "Комментарии", "why": "строки, которые были вне требований, стали требованиями"}]


@pytest.mark.parametrize("sectioned", [True, False], ids=["sections-in-the-receipt", "a-receipt-of-before"])
def test_a_general_rule_changed_in_a_section_with_no_requirement_carries_nothing(sectioned: bool) -> None:
    chosen = _edited_page(SHEET, SHEET.replace("— 422", "— 400"), sectioned=sectioned)
    assert _taken_cases(chosen) == [] and chosen["code"] == "DOCS_OUTSIDE"


@pytest.mark.parametrize("sectioned", [True, False], ids=["sections-in-the-receipt", "a-receipt-of-before"])
def test_a_line_that_changed_on_its_way_into_a_requirement_carries_nothing(sectioned: bool) -> None:
    chosen = _edited_page(SHEET + COMMENTS, SHEET + COMMENTS.replace("409", "400"), more=("Ответ 400",), sectioned=sectioned)
    assert _taken_cases(chosen) == [] and chosen["code"] == "DOCS_OUTSIDE"


@pytest.mark.parametrize("sectioned", [True, False], ids=["sections-in-the-receipt", "a-receipt-of-before"])
def test_a_new_section_with_its_own_requirements_touches_no_case_of_the_others(sectioned: bool) -> None:
    chosen = _edited_page(SHEET, SHEET + "\n## Роли\n\nFR-4. Гость только читает.\n", sectioned=sectioned)
    assert _taken_cases(chosen) == ["TC-1", "TC-2", "TC-3"] and chosen["affected"] == ["SREQ-0004"] and "anew_sections" not in chosen


def test_a_new_section_beside_a_changed_line_outside_the_requirements_carries_nothing_by_a_receipt_of_before() -> None:
    chosen = _edited_page(SHEET, SHEET.replace("— 422", "— 400") + "\n## Роли\n\nFR-4. Гость только читает.\n", sectioned=False)
    assert _taken_cases(chosen) == [] and chosen["code"] == "DOCS_OUTSIDE"


def test_a_section_with_requirements_that_is_gone_touches_no_case_of_the_others() -> None:
    chosen = _edited_page(SHEET, SHEET.replace("## Телефон\n\nFR-1. Телефон — 10 цифр.\n\n", ""))
    assert _taken_cases(chosen) == ["TC-2", "TC-3"]


def test_a_line_changed_outside_the_requirements_of_a_section_writes_that_section_anew() -> None:
    old = SHEET.replace("## Поиск\n\n", "## Поиск\n\nПоиск без учёта регистра.\n\n").replace("10 цифр.\n\n", "10 цифр.\n\nFR-7. Телефон начинается с плюса.\n\n")
    chosen = _edited_page(old, old.replace("без учёта", "с учётом"))
    assert _taken_cases(chosen) == ["TC-1", "TC-2"] and chosen["affected"] == ["SREQ-0003", "SREQ-0004"]
    assert chosen["anew_sections"] == [{"section": "Поиск", "why": "изменились строки вне требований"}]


@pytest.mark.parametrize("new", [SHEET + COMMENTS, SHEET.replace("Вводная.", "Вводная: всё под паролем."), SHEET.replace("## Общие\n\nВсе ошибки — 422.\n", ""),
                                 SHEET + "\n## Поиск\n\nFR-4. Ещё один поиск.\n"],
                         ids=["a-new-section-with-no-requirement", "the-preamble", "a-section-with-no-requirement-is-gone", "two-sections-of-one-name"])
def test_a_change_no_section_explains_carries_nothing(new: str) -> None:
    chosen = _edited_page(SHEET, new)
    assert _taken_cases(chosen) == [] and chosen["code"] == "DOCS_OUTSIDE"


def test_the_report_names_the_section_written_anew_and_why() -> None:
    said = _section_lines({"sections_anew": [{"section": "Комментарии", "why": "строки, которые были вне требований, стали требованиями"}]})
    assert said == ["- Раздел «Комментарии» написан заново: строки, которые были вне требований, стали требованиями."]


def test_a_marking_all_in_its_own_words_says_so_and_names_no_changed_line() -> None:
    """Campaign r04 (27.12): a table, not one record word for word, and the reason said the cases rest on lines of changed requirements though nothing had changed."""
    rows = [{**row, "text": f"пересказ {row['source_requirement_id']}"} for row in _read(TEXT_OF_PAGE)[0]]
    blocks = requirement_blocks(rows, {PAGE: TEXT_OF_PAGE.encode("utf-8")})
    chosen = carry_choice({**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}, blocks, rows, blocks)
    assert chosen["carried"] == [] and chosen["reason"] == "модель записала требования этого документа своими словами, поэтому не видно, что изменилось: кейсы пишутся заново"


def test_the_search_of_lines_that_became_requirements_ends_whatever_the_number_of_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    page = "# Документ\n\n" + "".join(f"## Раздел {n}\n\nВводная.\n" + "".join(f"FR-{n}{m}. Правило {m}.\n" for m in range(8)) for n in range(30))
    made: list[int] = []
    real = carry.json_digest
    monkeypatch.setattr(carry, "json_digest", lambda value: made.append(1) or real(value))
    chosen = _edited_page(page, page.replace("Вводная.", "Вводная изменена.", 1), marks=("FR-00",), more=("FR-",), sectioned=False)
    assert _taken_cases(chosen) == [] and len(made) < 3 * carry._MOVED_SETS


# ---- № 298: a requirement that names the number of another (live repeat r05b, 27.12) -----------------------------------------------------

ARTICLES = ("# Документ\n\n## Статьи\n\nA01. Заголовок не длиннее 120.\n\nA02. Слаг из заголовка.\n\nA04. Правка заголовка подчиняется A01.\n\n"
            "A05. Правка тела — по правилам A04.\n\nA06. Список по дате.\n\nA07. Метки по алфавиту.\n\nA08. Удаляет автор.\n\nA09. Читает любой.\n")


def test_a_requirement_that_names_a_changed_one_is_written_anew_and_so_on_along_the_chain() -> None:
    chosen = _edited_page(ARTICLES, ARTICLES.replace("длиннее 120", "длиннее 150"), marks=("A0",))
    assert chosen["affected"] == ["SREQ-0001", "SREQ-0003", "SREQ-0004"] and chosen["referring"] == ["SREQ-0003", "SREQ-0004"]
    assert _taken_cases(chosen) == ["TC-2", "TC-5", "TC-6", "TC-7", "TC-8"]


def test_a_requirement_that_names_a_removed_one_is_written_anew() -> None:
    chosen = _edited_page(ARTICLES, ARTICLES.replace("A01. Заголовок не длиннее 120.\n\n", ""), marks=("A0",))
    assert chosen["referring"] == ["SREQ-0002", "SREQ-0003"] and _taken_cases(chosen) == ["TC-2", "TC-5", "TC-6", "TC-7", "TC-8"]


def test_a_requirement_that_names_one_left_as_it_was_is_carried() -> None:
    chosen = _edited_page(ARTICLES, ARTICLES.replace("Читает любой", "Читает вошедший"), marks=("A0",))
    assert chosen["affected"] == ["SREQ-0008"] and "referring" not in chosen


def test_a_number_on_a_line_under_the_requirement_is_read_too() -> None:
    page = ARTICLES.replace("A06. Список по дате.\n", "A06. Список по дате.\nПорядок при равенстве — как в A01.\n")
    chosen = _edited_page(page, page.replace("длиннее 120", "длиннее 150"), marks=("A0",))
    assert "SREQ-0005" in chosen["affected"]


@pytest.mark.parametrize("written", ["a01", "\N{CYRILLIC CAPITAL LETTER A}01", "\N{CYRILLIC SMALL LETTER A}01"], ids=["another case", "a Cyrillic letter", "both"])
def test_a_number_written_a_little_otherwise_names_the_requirement_too(written: str) -> None:
    page = ARTICLES.replace("подчиняется A01", f"подчиняется {written}")
    chosen = _edited_page(page, page.replace("длиннее 120", "длиннее 150"), marks=("A0",))
    assert chosen["referring"] == ["SREQ-0003", "SREQ-0004"]


def test_a_latin_letter_names_a_requirement_numbered_in_cyrillic() -> None:
    page = ARTICLES.replace("A0", "\N{CYRILLIC CAPITAL LETTER A}0").replace("подчиняется \N{CYRILLIC CAPITAL LETTER A}01", "подчиняется a01")
    chosen = _edited_page(page, page.replace("длиннее 120", "длиннее 150"), marks=("\N{CYRILLIC CAPITAL LETTER A}0",))
    assert chosen["referring"] == ["SREQ-0003", "SREQ-0004"]


def test_the_own_number_written_otherwise_is_no_reference() -> None:
    """Two requirements numbered «A02», one taken out: the one that stays and names itself names no other."""
    page = ARTICLES.replace("A06. Список по дате.", "A02. Список по дате, поле a02.")
    chosen = _edited_page(page, page.replace("A02. Слаг из заголовка.\n\n", ""), marks=("A0",))
    assert "referring" not in chosen and "TC-5" in _taken_cases(chosen)


def test_a_number_of_two_characters_is_named_only_as_it_is_written() -> None:
    page = ARTICLES.replace("A0", "V").replace("Список по дате.", "Список отдаёт /api/v1/orders.")
    chosen = _edited_page(page, page.replace("длиннее 120", "длиннее 150"), marks=("V",))
    assert chosen["referring"] == ["SREQ-0003", "SREQ-0004"]


def test_an_id_written_otherwise_is_left_as_it_is_by_the_renumbering() -> None:
    cyrillic = "SR\N{CYRILLIC CAPITAL LETTER IE}Q-0001"
    assert carry._renumbered(f"SREQ-0001, sreq-0001, {cyrillic}", {"SREQ-0001": "SREQ-0004"}) == f"SREQ-0004, sreq-0001, {cyrillic}"


LIMIT = ("Комментарий не длиннее 500 символов, пустой отклоняется с кодом 400.", "Комментарий не длиннее 1000 символов, пустой отклоняется с кодом 400.")


@pytest.mark.parametrize("question", ["Что ответить на комментарий длиннее 500 символов?", "Обрезаются ли пробелы до проверки «500 символов»?"], ids=["longer", "quoted"])
def test_a_question_that_quotes_a_number_the_document_no_longer_says_is_not_carried(question: str) -> None:
    """Run No. 181 (the second repeat of 84): 500 became 1000, and a question of a requirement carried went on asking about «до 500 символов»."""
    cut = _second_of_two(first=LIMIT, analyst_questions=[{"question": question, "requirement_ids": ["CREQ-0002"]}])
    assert "analyst_questions" not in cut


def test_a_question_of_a_requirement_without_a_case_stays_whatever_it_quotes() -> None:
    """The requirement has no case because it is asked about: without its question it would have neither."""
    question = "Обрезаются ли пробелы до проверки «500 символов»?"
    cut = _second_of_two(first=LIMIT, bare=True, analyst_questions=[{"question": question, "requirement_ids": ["CREQ-0002"]}])
    assert cut["test_cases"] == [] and [row["question"] for row in cut["analyst_questions"]] == [question]


@pytest.mark.parametrize("question", ["Какой код при чужой статье: 400 или 403?", "Показывать по 500 строк или меньше?"], ids=["a code", "the same number of other things"])
def test_a_question_of_its_own_is_carried_though_another_line_lost_the_same_number(question: str) -> None:
    texts = ("Комментарий не длиннее 500 символов, иначе код 400.", "Комментарий не длиннее 1000 символов, иначе код 422.")
    assert [row["question"] for row in _second_of_two(first=texts, analyst_questions=[{"question": question, "requirement_ids": ["CREQ-0002"]}])["analyst_questions"]] == [question]


@pytest.mark.parametrize("question", ["Какой код при пустом комментарии: 400 или 422?", "Считаются ли 2 пробела пустым комментарием?", "Что с комментарием из пробелов по SREQ-0001?",
                                      "Отвечает ли сервис HTTP-500 на сбой?"], ids=["number-that-stays", "number-of-no-requirement", "id-of-a-requirement", "code-after-a-hyphen"])
def test_a_question_that_quotes_no_number_the_document_lost_is_carried(question: str) -> None:
    cut = _second_of_two(first=LIMIT, analyst_questions=[{"question": question, "requirement_ids": ["CREQ-0002"]}])
    assert [row["question"] for row in cut["analyst_questions"]] == [question]


def test_a_receipt_written_with_the_question_of_a_changed_line_is_still_proved(monkeypatch: pytest.MonkeyPatch) -> None:
    """A carry begun by 0.11.0, which carried such a question, goes on after the update: its receipt is that of the cut with the question."""
    from tools import model_records, run_receipts

    recorded = {"source": {"run_id": "s"}, "batches": ["cut with the question"]}
    monkeypatch.setattr(run_receipts, "publication_in", lambda *_: object())
    monkeypatch.setattr(model_records, "generator_input", lambda *_: {"digest": "p", "source_requirements": []})
    monkeypatch.setattr(carry, "_recorded_carry", lambda *_: recorded)
    monkeypatch.setattr(carry, "carry_from", lambda *_, **__: {})
    monkeypatch.setattr(carry, "carried_batches", lambda *_: [])
    monkeypatch.setattr(carry, "carried_value", lambda found, plan, rows: recorded if found.get("keep_quotes") else {"batches": ["cut without it"]})

    assert carry.proved_carry(Path("p"), Path("r"), {}, {"attempt_id": "A"})["found"]["keep_quotes"] is True


# ---- a document under a new name: the same paper (order of 27.12) ----------------------------------------------------------------------------

PAPER = "# Документ\n\n## Поиск\n\nFR-1. Поиск по фамилии.\n\nFR-2. Список по 5.\n\nFR-3. Телефон — 10 цифр.\n\n## Права\n\nFR-4. Удаляет автор.\n"


def _files(files: dict[str, str]) -> dict[str, Any]:
    """The blocks of a marking of ``files`` (path → text), one requirement a line that begins «FR-»."""
    rows = [_requirement(n, line, f"{path}:{number} — x") for n, (path, number, line) in enumerate(
        ((path, number, line) for path, text in files.items() for number, line in enumerate(text.splitlines(), start=1) if line.startswith("FR-")), start=1)]
    return requirement_blocks(rows, {path: text.encode("utf-8") for path, text in files.items()})


def _moved_pairs(before: dict[str, str], after: dict[str, str]) -> dict[str, str]:
    return carry.moved_documents(_files(before), _files(after))


def test_one_document_under_a_new_name_is_the_same_paper() -> None:
    assert _moved_pairs({"docs/a.md": PAPER}, {"docs/b.md": PAPER.replace("по 5", "по 6")}) == {"docs/a.md": "docs/b.md"}


@pytest.mark.parametrize("after", [
    {"docs/b.md": PAPER.replace("## Права", "## Права\n\nАдминистратор видит всё.")},  # a document like it: a line outside the requirements differs
    {"docs/b.md": PAPER.replace("по фамилии", "по имени").replace("по 5", "по 6")},  # half of the requirements word for word, no more
], ids=["another-paper", "exactly-half"])
def test_a_document_that_only_looks_like_the_old_one_is_no_new_name(after: dict[str, str]) -> None:
    assert _moved_pairs({"docs/a.md": PAPER}, after) == {}


def test_two_documents_gone_and_one_come_are_no_new_name() -> None:
    assert _moved_pairs({"docs/a.md": PAPER, "docs/c.md": "# Иное\n"}, {"docs/b.md": PAPER}) == {}


# ---- a requirement the marking put together of two places of the document (walk of 27.12, 7.1) ------------------------------------------

TWO_PLACES = ("# Документ\n\n## Регистрация\n\nFR-1. Чертёж подключают несколько раз.\n\n## Адреса\n\nFR-2. Поиск по фамилии.\n\n"
              "## Повтор\n\nСрабатывает не всякий чертёж.\n")
JOINED = "FR-1. Чертёж подключают несколько раз.\nСрабатывает не всякий чертёж."


def _two_places(page: str, text: str = JOINED) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [_requirement(1, text, f"{PAGE}:5 — x"), _requirement(2, "FR-2. Поиск по фамилии.", f"{PAGE}:9 — x")]
    rows[0]["provenance"].append(f"{PAGE}:13 — x")
    return rows, requirement_blocks(rows, {PAGE: page.encode("utf-8")})


@pytest.mark.parametrize("retold", [False, True], ids=["a receipt of this version", "a receipt that held it in the marking's words"])
def test_a_requirement_put_together_of_two_places_of_the_document_is_carried(retold: bool) -> None:
    rows, blocks = _two_places(TWO_PLACES)
    assert [row["verbatim"] for row in blocks["requirements"]] == [True, True]
    blocks["requirements"][0]["verbatim"] = not retold  # up to this version such a record was held as written in other words
    source = {**_document(["", ""], [(1,), (2,)]), "source_requirements": rows}
    assert _carried(carry_choice(source, blocks, *_two_places(TWO_PLACES + "\n"))) == ["TC-1", "TC-2"]


@pytest.mark.parametrize("text", [
    "Срабатывает не всякий чертёж.\nFR-1. Чертёж подключают несколько раз.",
    "FR-1. Чертёж подключают несколько раз.\nСрабатывает почти любой чертёж.",
    "FR-1. Чертёж подключают несколько раз.\nне всякий",
    JOINED + "\nИ ещё одно правило.",
], ids=["the parts the other way round", "one part word for word, the other retold", "a part of two words", "a line of no place"])
def test_a_requirement_whose_parts_do_not_make_up_its_places_is_none_word_for_word(text: str) -> None:
    assert _two_places(TWO_PLACES, text)[1]["requirements"][0]["verbatim"] is False


@pytest.mark.parametrize("edited", [False, True], ids=["as it was", "the shared line edited"])
def test_two_requirements_with_one_shared_line_go_and_are_written_anew_together(edited: bool) -> None:
    page = TWO_PLACES + "\n## Прочее\n\nFR-3. Список по 5.\n\nFR-4. Телефон — 10 цифр.\n"  # two more, so that the shared line touches less than half

    def shared(page: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        rows = [_requirement(1, JOINED, f"{PAGE}:5 — x"), _requirement(2, "Срабатывает не всякий чертёж.", f"{PAGE}:13 — x"),
                *(_requirement(n, text, f"{PAGE}:{line} — x") for n, text, line in ((3, "FR-2. Поиск по фамилии.", 9), (4, "FR-3. Список по 5.", 17), (5, "FR-4. Телефон — 10 цифр.", 19)))]
        rows[0]["provenance"].append(f"{PAGE}:13 — x")
        return rows, requirement_blocks(rows, {PAGE: page.encode("utf-8")})

    rows, blocks = shared(page)
    source = {**_document([""] * 5, [(number,) for number in range(1, 6)]), "source_requirements": rows}
    new = page.replace("не всякий чертёж", "не всякий чертёж и не всегда") if edited else page + "\n"
    assert _carried(carry_choice(source, blocks, *shared(new))) == (["TC-3", "TC-4", "TC-5"] if edited else ["TC-1", "TC-2", "TC-3", "TC-4", "TC-5"])
