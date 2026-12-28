"""v0.10, C16, round 2 (the review of step 1): what the probes of the review found, as tests.  1: a case whose canonical requirement cites a changed line stays out;
2: a repeat of a repeat reads what the receipt of its source recorded, not the lines of an earlier document; 4: a through case that is lost is a kind the generator is
asked for, and fewer cases than before are said; 5, 6, 8, 9, 10: the words the human and the reviewer read; 11: a question about two requirements goes with neither.
The commands: ``test_c16_round2_flow.py``."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.test_carry import _document, _read, _resting, _second_of_two
from tests.test_review_view_carried import OPERATION, _calling, _example, _hints
from tests.test_verdict_per_case import _after, _carried, _cross, _found, _left
from tools import carry, run_report
from tools.carry import carry_choice, carry_plan
from tools.digests import json_digest
from tools.review_view import render
from tools.schema_validation import schema_diagnostics

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas" / "carried-cases.schema.json"


def _plan(source: dict[str, Any], *edited: int, earlier: dict[str, Any] | None = None) -> dict[str, Any]:
    """``_after`` of a source the receipt of whose own carry is *earlier*."""
    rows = [{**row, "text": row["text"] + " иначе"} if int(row["source_requirement_id"][5:]) in edited else row for row in source["source_requirements"]]
    return carry_plan(source, rows, earlier=earlier)


# ---- 1: the places a canonical requirement of a case cites are the places of its checks -------------------------------------------------------

def test_a_case_whose_canonical_requirement_cites_a_changed_line_stays_out() -> None:
    source = _resting()
    source["requirements"][0]["provenance"] = ["docs/spec.md:6 — то же правило"]  # CREQ-0001 is written from a line in the block of the third requirement
    plan = _after(source, 3)
    assert "TC-1" not in _carried(plan) and _left(plan)["TC-1"] == "CASE_STALE_LINE"


def test_a_case_whose_canonical_requirement_cites_its_own_line_stays() -> None:
    source = _resting()
    source["requirements"][0]["provenance"] = ["docs/spec.md:1 — своё"]
    assert "TC-1" in _carried(_after(source, 3))


def test_the_canonical_requirement_a_case_does_not_check_is_not_asked() -> None:
    source = _resting()
    source["requirements"][1]["provenance"] = ["docs/spec.md:6 — то же правило"]  # CREQ-0002: the second case's
    plan = _after(source, 3)
    assert "TC-1" in _carried(plan) and _left(plan)["TC-2"] == "CASE_STALE_LINE"


# ---- 2: a repeat of a repeat ----------------------------------------------------------------------------------------------------------------

def _recorded(source: dict[str, Any], leaning: dict[str, Any] | None = None, *, only: tuple[str, ...] = ("TC-1",), operations: tuple[str, ...] = ("OP-1",)) -> dict[str, Any]:
    """What the receipt of the source says of what it carried into itself: the cases *only* and the *operations*, by id and digest, and *leaning* where it is said."""
    cases = [{"case_id": case["case_id"], "digest": carry.case_digest(case)} for case in source["test_cases"] if case["case_id"] in only]
    described = [{"capability_id": row["capability_id"], "digest": json_digest(row)} for row in source.get("operation_capabilities", ()) if row["capability_id"] in operations]
    return {"batches": [{"cases": cases, "operations": described}], **({"leaning": leaning} if leaning is not None else {})}


def test_a_case_the_source_carried_leans_on_what_its_receipt_recorded() -> None:
    source = _resting()  # the marks of TC-1 say the line 1: the first requirement, in the document of the run the case was written in
    plan = _plan(source, 4, earlier=_recorded(source, {"cases": {"TC-1": ["SREQ-0004"]}}))  # this run knows it rests on the fourth
    assert _left(plan)["TC-1"] == "CASE_STALE_LINE"


def test_a_case_the_source_carried_is_not_read_by_the_lines_of_its_marks_again() -> None:
    source = _resting(types="docs/spec.md:7 — x")  # the mark says the fourth requirement
    assert "TC-1" in _carried(_plan(source, 4, earlier=_recorded(source, {"cases": {"TC-1": []}})))  # the receipt knows it rests on none


def test_a_case_the_source_carried_without_lines_in_its_receipt_does_not_go() -> None:
    source = _resting()
    assert _left(_plan(source, 5, earlier=_recorded(source)))["TC-1"] == "CASE_LINES_UNKNOWN"


def test_an_operation_the_source_carried_leans_on_what_its_receipt_recorded() -> None:
    source = _resting()  # the mark of OP-1 says the line 1
    plan = _plan(source, 3, earlier=_recorded(source, {"cases": {"TC-1": []}, "operations": {"OP-1": ["SREQ-0003"]}}))
    assert plan["operations_to_check"] == {"OP-1": ["TC-1"]}


def test_an_operation_the_source_carried_without_lines_in_its_receipt_is_named_whatever_changed() -> None:
    source = _resting()
    assert _plan(source, 5, earlier=_recorded(source, {"cases": {"TC-1": []}}))["operations_to_check"] == {"OP-1": ["TC-1"]}  # in doubt the reviewer reads it


def test_the_plan_records_what_the_carried_cases_and_operations_lean_on_in_the_numbers_of_the_new_run() -> None:
    plan = _after(_resting(call="docs/spec.md:3 — x"), 5)
    assert plan["leaning"] == {"cases": {"TC-1": ["SREQ-0001"], "TC-2": [], "TC-3": [], "TC-4": []}, "operations": {"OP-1": ["SREQ-0002"]}}


def test_an_operation_that_rests_on_a_changed_line_is_not_recorded() -> None:
    assert "OP-1" not in _after(_resting(call="docs/spec.md:6 — x"), 3)["leaning"]["operations"]  # its lines are those of no requirement of the new run: the next repeat is in doubt


def test_the_plan_names_the_requirement_of_the_new_run_whose_line_an_operation_rests_on() -> None:
    assert _after(_resting(call="docs/spec.md:6 — x"), 3)["operation_requirements"] == {"OP-1": ["SREQ-0003"]}


def test_the_receipt_says_what_the_carry_leans_on_and_which_requirements_have_fewer_cases() -> None:
    found = _found({"OP-1": ["TC-1"]})
    found["choice"].update(leaning={"cases": {"TC-1": ["SREQ-0001"]}, "operations": {"OP-1": []}}, fewer={"SREQ-0001": 2}, operation_requirements={"OP-1": ["SREQ-0003"]})
    value = carry.carried_value(found, {"digest": "sha256:" + "b" * 64, "batches": []}, [])
    assert value["leaning"] == {"cases": {"TC-1": ["SREQ-0001"]}, "operations": {"OP-1": []}} and value["fewer"] == [{"requirement": "SREQ-0001", "was": 2}]
    assert value["operations_to_check"] == [{"capability_id": "OP-1", "case_ids": ["TC-1"], "requirement_ids": ["SREQ-0003"]}]
    value["batches"] = [{"batch_id": "BATCH-1", "namespace": "B1", "content": "sha256:" + "c" * 64, "operations": [],
                         "origin": {"run_id": "a" * 32, "model": "m", "labels": ["g-1"], "nonces": []},
                         "requirements": [{"source_requirement_id": "SREQ-0001", "carried_from": "SREQ-0001", "print": "sha256:" + "d" * 64}],
                         "cases": [{"case_id": "TC-1", "digest": "sha256:" + "e" * 64}]}]
    assert schema_diagnostics(value, SCHEMA, ROOT) == []


# ---- 4: a through case that is lost ---------------------------------------------------------------------------------------------------------

def test_a_through_case_that_goes_is_a_kind_its_other_requirement_is_asked_to_keep() -> None:
    assert _after(_cross(), 2)["needs"] == {"SREQ-0001": {"kinds": ["сквозной"], "creq": []}}  # TC-3 checks the first requirement and the second; the second changes


def test_a_through_case_that_stays_is_no_need() -> None:
    assert _after(_cross(), 3)["needs"] == {}


def _answer(*cited: tuple[str, ...]) -> dict[str, Any]:
    """The glued answer: CREQ-1 of SREQ-0001, CREQ-2 of SREQ-0002, a case for each of *cited* (the canonical requirements it cites)."""
    return {"source_to_canonical_mappings": [{"source_requirement_id": "SREQ-0001", "canonical_requirement_ids": ["CREQ-1"]},
                                             {"source_requirement_id": "SREQ-0002", "canonical_requirement_ids": ["CREQ-2"]}],
            "test_cases": [{"case_id": f"TC-{at}", "requirement_ids": list(ids), "categories": ["positive"]} for at, ids in enumerate(cited, 1)]}


NEED = [{"requirement": "SREQ-0001", "kinds": ["сквозной"]}]


def test_a_case_that_cites_the_canonical_requirements_of_two_source_requirements_is_a_through_one() -> None:
    assert carry.unmet_needs(NEED, _answer(("CREQ-1",), ("CREQ-1", "CREQ-2"))) == []


def test_a_case_of_one_requirement_is_no_through_case() -> None:
    assert carry.unmet_needs(NEED, _answer(("CREQ-1",), ("CREQ-2",))) == [{"requirement": "SREQ-0001", "kind": "сквозной"}]


def test_the_refusal_of_a_through_case_says_what_it_is() -> None:
    row = carry.unmet_rows([{"requirement": "SREQ-0001", "kind": "сквозной"}])[0]
    assert row["message"] == "у требования SREQ-0001 не осталось сквозного кейса: в прошлом прогоне он был, перенесённые кейсы его не дают"
    assert row["fix"] == ("добавь кейс, который проверяет требование SREQ-0001 вместе с другим требованием этой пачки (в `requirement_ids` — канонические требования обоих) "
                          "и подай фрагмент ещё раз")


def test_a_requirement_that_lost_cases_is_named_with_how_many_it_had() -> None:
    assert _after(_cross(), 2)["fewer"] == {"SREQ-0001": 2, "SREQ-0002": 2}  # TC-1 and TC-3, TC-3 goes; the second, written again, had TC-2 and TC-3


def test_a_requirement_that_lost_no_case_is_not_named() -> None:
    assert _after(_cross(), 3)["fewer"] == {"SREQ-0003": 1}  # no requirement that stays lost a case; the third, written again, had one


def test_fewer_cases_than_before_is_a_row_not_a_refusal() -> None:
    assert carry.fewer_cases({"SREQ-0001": 2}, _answer(("CREQ-1",))) == [{"requirement": "SREQ-0001", "was": 2, "now": 1}]
    assert carry.fewer_cases({"SREQ-0001": 2}, _answer(("CREQ-1",), ("CREQ-1", "CREQ-2"))) == []


# ---- 5: the report says what it knows ---------------------------------------------------------------------------------------------------

def _repeat(**more: Any) -> dict[str, Any]:
    return {"carried_cases": {"carried": 2, "cases": 3, "run_id": "a" * 32, "models": "m", "affected": ["SREQ-0002"], "anew": ["TC-B1-0002"], **more}}


def test_the_report_names_the_lines_the_checks_were_written_by() -> None:
    assert run_report._repeat_lines(_repeat())[2] == ("- Перенесено без переписывания: 2 из 3 кейсов — их требования и строки документов, по которым написаны проверки, "
                                                      "не изменились (прогон aaaaaaaa, генератор — m). Написано заново: 1. Ревью — всего набора.")


def test_the_report_says_how_many_carried_cases_call_an_operation_whose_line_changed() -> None:
    lines = run_report._repeat_lines(_repeat(operation_cases=2))
    assert lines[3] == "- У 2 из них изменилась строка, по которой описана операция: ревьюеру они названы."


def test_the_report_says_nothing_of_operations_where_no_line_changed() -> None:
    assert not [row for row in run_report._repeat_lines(_repeat()) if "описана операция" in row]


def test_the_report_names_the_requirements_that_have_fewer_cases() -> None:
    lines = run_report._repeat_lines(_repeat(fewer=[{"requirement": "P01", "was": 2, "now": 1}], fewer_count=1))
    assert "- Кейсов стало меньше у требований: P01 (было 2, стало 1) — проверьте, всё ли нужное покрыто." in lines


# ---- 6: the note of a plan is read by the human ------------------------------------------------------------------------------------------

def test_the_note_of_a_plan_says_the_reasons_and_the_counts_and_no_case_numbers() -> None:
    assert carry.carried_note(_after(_cross(), 2)) == "Кейсов переносится: 3 из 5; требований пишется заново: 1. Не идут — изменено или удалено требование кейса: 2."


def test_the_agent_has_the_case_numbers_in_a_field_of_its_own() -> None:
    assert carry.carry_left(_after(_cross(), 2)) == [{"code": "CASE_REQ_CHANGED", "reason": "изменено или удалено требование кейса", "case_ids": ["TC-2", "TC-3"], "count": 2}]


# ---- 8: the words of the reasons ---------------------------------------------------------------------------------------------------------

def test_the_reason_of_a_number_in_a_text_says_which_requirements() -> None:
    assert carry.REASONS["CASE_NAMED_ID"] == "в тексте назван номер требования, которое изменено или получило другой номер"


def test_the_reason_of_the_limit_is_one_phrase_of_the_requirements() -> None:
    """Live run r01 (28.12): the reason said «все кейсы будут написаны заново» after the printer had said it, counted twice and named SREQ-0001 — a number no document of the person has."""
    assert carry.REASONS["OVER_HALF_CHANGED"] == "{what} — {share}"


def test_no_requirement_confirmed_is_said_only_where_none_is() -> None:
    old = "# Документ\n\n" + "".join(f"FR-{n}. Правило {n}.\n\n" for n in range(1, 7))
    new = "# Документ\n\nFR-1. Правило 1.\n\n" + "".join(f"FR-{n}. Иное правило {n}.\n\n" for n in (2, 3))  # the first stands, two are said otherwise, three are gone
    rows, blocks = _read(old)
    source = {**_document([""] * 6, [(n,) for n in range(1, 7)]), "source_requirements": rows}
    chosen = carry_choice(source, blocks, *_read(new))
    assert chosen["code"] == "OVER_HALF_CHANGED" and chosen["reason"].endswith("— больше половины набора") and "SREQ" not in chosen["reason"], chosen


# ---- 9, 10: what the reviewer reads --------------------------------------------------------------------------------------------------------

def _told(view: bytes, code: str) -> list[str]:
    return [row for row in _hints(view) if code in row]


def test_the_reviewer_is_told_the_requirement_whose_line_an_operation_rests_on_and_the_new_cases_that_call_it() -> None:
    document = _example()
    callers = _calling(document, OPERATION)
    told = _told(render(document, carried={OPERATION: callers[:2]}, carry={"requirements": {OPERATION: ["SREQ-0003"]}}), "CV_CARRIED_OPERATION")
    assert told == [f"- CV_CARRIED_OPERATION: операция {OPERATION} описана по строке требования SREQ-0003, которую правка изменила; её зовут перенесённые кейсы (2): "
                    f"{', '.join(callers[:2])} — и новые (1): {callers[2]}. Проверь, что они ещё верны: перенесённые остались как были."]


def test_more_than_ten_operations_are_counted_and_cut() -> None:
    document = _example()
    first = document["test_cases"][0]["case_id"]
    told = _told(render(document, carried={f"CAP-B1-op{n:02}": [first] for n in range(12)}), "CV_CARRIED_OPERATION")
    assert len(told) == 11 and told[-1] == "- ещё 2 операций с CV_CARRIED_OPERATION"


def test_a_hint_that_could_not_be_built_says_so() -> None:
    assert _told(render(_example(), carry={"unbuilt": True}), "CV_CARRIED_OPERATION") == [
        "- CV_CARRIED_OPERATION: список перенесённых кейсов с изменёнными операциями не построен: проверь операции всех перенесённых"]


def test_a_repeat_tells_the_reviewer_how_many_cases_were_carried_and_which_requirements_changed() -> None:
    assert _told(render(_example(), carry={"cases": 61, "changed": ["SREQ-0002", "SREQ-0005"]}), "CV_CARRIED_CHANGED") == [
        "- CV_CARRIED_CHANGED: Перенесено 61 кейсов. Изменены требования: SREQ-0002, SREQ-0005. Прочти их новый текст и проверь, не стал ли неверным кто-то из перенесённых."]


def test_a_repeat_that_changed_nothing_says_so_in_the_same_line() -> None:
    assert _told(render(_example(), carry={"cases": 61, "changed": []}), "CV_CARRIED_CHANGED") == ["- CV_CARRIED_CHANGED: Перенесено 61 кейсов. Изменённых требований нет."]


def test_an_ordinary_run_keeps_the_bytes_of_its_view() -> None:
    document = _example()
    assert render(document, carry=None) == render(document)


def test_fewer_cases_than_before_reach_the_reviewer() -> None:
    assert _told(render(_example(), unmet=[{"requirement": "SREQ-0001", "was": 3, "now": 2}]), "CV_CARRIED_COUNT") == [
        "- CV_CARRIED_COUNT: у требования SREQ-0001 было 3 кейсов, стало 2. Реши, не потерялось ли что-то нужное."]


# ---- 11: a question about two requirements --------------------------------------------------------------------------------------------------

def test_a_question_about_two_requirements_of_which_one_is_left_out_is_not_carried() -> None:
    cut = _second_of_two(written=("SREQ-0008",), analyst_questions=[{"question": "оба?", "requirement_ids": ["CREQ-0001", "CREQ-0002"]}, {"question": "второе?", "requirement_ids": ["CREQ-0002"]}])
    assert cut["analyst_questions"] == [{"question": "второе?", "requirement_ids": ["CREQ-0002"]}]


def test_the_question_that_did_not_go_is_in_the_file_of_ready_cases() -> None:
    asked = [{"question": "оба?", "requirement_ids": ["CREQ-0001", "CREQ-0002"]}]
    assert carry.ready_view(_second_of_two(), [], [], {"case": 1, "requirement": 1}, questions=asked)["questions"] == asked


def test_the_file_of_ready_cases_without_such_a_question_keeps_its_keys() -> None:
    assert "questions" not in carry.ready_view(_second_of_two(), [], [], {"case": 1, "requirement": 1})


# ---- 4: a case the code does not carry is its generator's to write, whatever its requirement says ---------------------------------------------

def _entry(monkeypatch: Any, *, dropped: list[dict[str, str]]) -> dict[str, Any]:
    requirement = {"source_requirement_id": "SREQ-0001", "text": "t", "provenance": ["docs/a.md:1"]}
    row = {"fragment": {}, "pairs": {"SREQ-0001": "SREQ-0001"}, "case_ids": [], "needs": [], "dropped": dropped, "origin": {"run_id": "r" * 32, "model": "m", "labels": [], "nonces": []}}
    batch = {"batch_id": "BATCH-1", "namespace": "B1", "owned_source_requirement_ids": ["SREQ-0001"], "context_receipt_digest": "sha256:" + "a" * 64}
    monkeypatch.setattr(carry, "_cut", lambda *_rest: {"test_cases": []})
    monkeypatch.setattr(carry, "_taken", lambda *_rest: {"cases": [], "operations": []})
    return carry._carried_entry({"effective": {"document": {"source_requirements": [requirement]}}}, {}, [row], row, batch)


def test_a_batch_that_keeps_every_requirement_but_loses_a_case_is_a_mixed_one(monkeypatch: Any) -> None:
    entry = _entry(monkeypatch, dropped=[{"case_id": "TC-B1-0002", "code": "CASE_STALE_LINE"}])
    assert (entry["kind"], entry["fresh"], entry["dropped"]) == ("mixed", [], [{"case_id": "TC-B1-0002", "code": "CASE_STALE_LINE"}])


def test_a_batch_that_loses_nothing_is_a_whole_one(monkeypatch: Any) -> None:
    assert "kind" not in _entry(monkeypatch, dropped=[])
