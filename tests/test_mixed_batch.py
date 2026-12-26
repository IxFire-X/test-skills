"""v0.10, C16, step 2: a batch of a repeat may mix what the code carries with what a model writes.  The code cuts the carried part and glues it to the answer before any
check; a requirement that goes with less than it had (a kind, a canonical requirement without a case) is named to the generator, and the answer is checked for it.
What the code decides piece by piece lives here; the commands are in ``test_mixed_batch_flow.py``."""
from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from tests.test_carry import _carried
from tests.test_verdict_per_case import _after, _cross, _kinds
from tools import carry, carry_records
from tools.batch_assembly import BatchAssemblyError
from tools.schema_validation import schema_diagnostics

ROOT = Path(__file__).resolve().parents[1]


# ---- what goes with less than it had: named to the generator, not written anew -----------------------------------------------------------

def test_a_requirement_that_would_lose_a_kind_goes_and_the_kind_is_named() -> None:
    plan = _after(_kinds(_cross(), TC3=(["negative"], None)), 2)  # the case of both, the only negative one, goes with the second
    assert _carried(plan) == ["TC-1", "TC-4", "TC-5"] and plan["affected"] == ["SREQ-0002"]
    assert plan["needs"] == {"SREQ-0001": {"kinds": ["negative", "сквозной"], "creq": []}}  # TC-3 checks the first requirement and the second: a through case, a kind too


def test_a_technique_is_named_as_a_kind_too() -> None:
    plan = _after(_kinds(_cross(), TC3=(["positive"], "BVA")), 2)
    assert plan["needs"] == {"SREQ-0001": {"kinds": ["BVA", "сквозной"], "creq": []}}


def test_a_canonical_requirement_without_a_carried_case_is_named() -> None:
    source = _cross()
    source["source_to_canonical_mappings"][0]["canonical_requirement_ids"] = ["CREQ-0001", "CREQ-0005"]
    source["requirements"].append({"requirement_id": "CREQ-0005", "text": "", "provenance": []})
    source["test_cases"][2]["requirement_ids"] = ["CREQ-0002", "CREQ-0005"]  # TC-3 is the one case of the fifth, and it goes with the second requirement
    plan = _after(source, 2)
    assert _carried(plan) == ["TC-1", "TC-4", "TC-5"] and plan["affected"] == ["SREQ-0002"]
    assert plan["needs"] == {"SREQ-0001": {"kinds": ["сквозной"], "creq": ["CREQ-0005"]}}


def test_a_requirement_that_loses_nothing_is_named_for_nothing() -> None:
    assert _after(_cross(), 3)["needs"] == {}  # TC-4, the case of the third, goes with it, and no requirement that stays had it


def test_a_requirement_that_does_not_go_has_no_need() -> None:
    assert "SREQ-0002" not in _after(_kinds(_cross(), TC3=(["negative"], None)), 2)["needs"]


# ---- which batch a requirement the code does not carry goes to ---------------------------------------------------------------------------

def _row(number: int, document: str = "docs/a.md") -> dict[str, Any]:
    return {"source_requirement_id": f"SREQ-{number:04}", "provenance": [f"{document}:{number}"]}


def _always(_namespace: str, _owned: list[str]) -> bool:
    return True


def test_a_new_requirement_goes_to_the_batch_of_the_requirement_before_it() -> None:
    rows = [_row(1), _row(2), _row(3), _row(4)]
    assert carry.assign_fresh(rows, {"SREQ-0001": "B1", "SREQ-0003": "B2", "SREQ-0004": "B2"}, _always) == ({"B1": ["SREQ-0002"]}, [])


def test_one_before_the_first_goes_to_the_batch_of_the_next() -> None:
    rows = [_row(1), _row(2), _row(3)]
    assert carry.assign_fresh(rows, {"SREQ-0002": "B1", "SREQ-0003": "B1"}, _always) == ({"B1": ["SREQ-0001"]}, [])


def test_requirements_one_after_another_go_to_the_same_batch() -> None:
    rows = [_row(1), _row(2), _row(3), _row(4)]
    assert carry.assign_fresh(rows, {"SREQ-0001": "B1", "SREQ-0004": "B2"}, _always) == ({"B1": ["SREQ-0002", "SREQ-0003"]}, [])


def test_a_document_without_a_carried_requirement_goes_to_new_batches() -> None:
    rows = [_row(1), _row(2, "docs/b.md"), _row(3, "docs/b.md")]
    assert carry.assign_fresh(rows, {"SREQ-0001": "B1"}, _always) == ({}, ["SREQ-0002", "SREQ-0003"])


def test_the_batch_of_another_document_is_never_taken() -> None:
    rows = [_row(1, "docs/b.md"), _row(2), _row(3, "docs/b.md")]
    assert carry.assign_fresh(rows, {"SREQ-0001": "B1", "SREQ-0003": "B1"}, _always) == ({}, ["SREQ-0002"])


def test_nothing_carried_assigns_nothing() -> None:
    assert carry.assign_fresh([_row(1), _row(2)], {}, _always) == ({}, ["SREQ-0001", "SREQ-0002"])


def test_a_batch_that_is_full_sends_the_requirement_to_a_new_batch_and_does_not_refuse() -> None:
    """The batch of the requirement before it is full: a new batch for the requirement (no refusal, no other batch tried), the one that fits still goes where it goes."""
    rows = [_row(1), _row(2), _row(3), _row(4)]
    asked: list[tuple[str, list[str]]] = []

    def fits(namespace: str, owned: list[str]) -> bool:
        asked.append((namespace, owned))
        return len(owned) < 2

    assert carry.assign_fresh(rows, {"SREQ-0001": "B1", "SREQ-0004": "B2"}, fits) == ({"B1": ["SREQ-0002"]}, ["SREQ-0003"])
    assert asked == [("B1", ["SREQ-0002"]), ("B1", ["SREQ-0002", "SREQ-0003"])]  # asked with what the batch would hold of the fresh


# ---- the carried part glued to the answer, before every check ----------------------------------------------------------------------------

def _cut() -> dict[str, Any]:
    return {"status": "COMPLETE", "batch_id": "BATCH-1", "digest": "sha256:" + "c" * 64, "owned_source_requirement_ids": ["SREQ-0001", "SREQ-0002"],
            "source_to_canonical_mappings": [{"source_requirement_id": "SREQ-0001", "canonical_requirement_ids": ["CREQ-B1-001"]}],
            "requirements": [{"requirement_id": "CREQ-B1-001", "text": "Один", "display_order": 1}],
            "operation_capabilities": [{"capability_id": "CAP-B1-open", "action": "открыть"}],
            "test_cases": [{"case_id": "TC-B1-001", "title": "Один", "requirement_ids": ["CREQ-B1-001"], "display_order": 1}],
            "diagnostics": [{"code": "D1", "message": "m", "path": "/p", "fix": "f"}], "analyst_questions": [{"question": "Q1", "requirement_ids": ["CREQ-B1-001"]}]}


def _answer() -> dict[str, Any]:
    return {"status": "COMPLETE", "batch_id": "BATCH-1", "namespace": "B1",
            "source_to_canonical_mappings": [{"source_requirement_id": "SREQ-0002", "canonical_requirement_ids": ["CREQ-B1-002"]}],
            "requirements": [{"requirement_id": "CREQ-B1-002", "text": "Два"}],
            "operation_capabilities": [],
            "test_cases": [{"case_id": "TC-B1-002", "title": "Два", "requirement_ids": ["CREQ-B1-001", "CREQ-B1-002"]}],
            "diagnostics": [], "analyst_questions": [{"question": "Q2", "requirement_ids": ["CREQ-B1-002"]}]}


def _ids(rows: list[dict[str, Any]], key: str) -> list[str]:
    return [row[key] for row in rows]


def test_the_carried_part_stands_before_the_answers_own() -> None:
    value, filled = carry.glue(_cut(), _answer())
    assert _ids(value["test_cases"], "case_id") == ["TC-B1-001", "TC-B1-002"] and _ids(value["requirements"], "requirement_id") == ["CREQ-B1-001", "CREQ-B1-002"]
    assert _ids(value["source_to_canonical_mappings"], "source_requirement_id") == ["SREQ-0001", "SREQ-0002"] and filled == []
    assert [row["capability_id"] for row in value["operation_capabilities"]] == ["CAP-B1-open"]


def test_a_case_of_the_answer_may_cite_a_carried_requirement() -> None:
    value, _filled = carry.glue(_cut(), _answer())
    assert value["test_cases"][1]["requirement_ids"] == ["CREQ-B1-001", "CREQ-B1-002"]


def test_the_orders_are_numbered_over_the_union() -> None:
    value, _filled = carry.glue(_cut(), _answer())
    assert [row["display_order"] for row in value["test_cases"]] == [1, 2] and [row["display_order"] for row in value["requirements"]] == [1, 2]


def test_a_carried_case_the_answer_wrote_again_stands_as_the_code_cut_it() -> None:
    answer = _answer()
    answer["test_cases"].append({"case_id": "TC-B1-001", "title": "Другое", "requirement_ids": ["CREQ-B1-001"]})
    value, filled = carry.glue(_cut(), answer)
    assert [row["title"] for row in value["test_cases"] if row["case_id"] == "TC-B1-001"] == ["Один"] and len(value["test_cases"]) == 2
    assert filled == ["модель изменила перенесённое: кейсов 1; взяты прежние версии"]  # the person learns the model did not agree


def test_a_carried_case_the_answer_wrote_again_word_for_word_is_restored() -> None:
    answer = _answer()
    answer["test_cases"].append({"case_id": "TC-B1-001", "title": "Один", "requirement_ids": ["CREQ-B1-001"]})
    value, filled = carry.glue(_cut(), answer)
    assert len(value["test_cases"]) == 2 and filled == ["перенесённое восстановлено ×1"]


def test_a_carried_requirement_and_mapping_the_answer_changed_stand_as_cut() -> None:
    answer = _answer()
    answer["requirements"].append({"requirement_id": "CREQ-B1-001", "text": "Иначе"})
    answer["source_to_canonical_mappings"].append({"source_requirement_id": "SREQ-0001", "canonical_requirement_ids": ["CREQ-B1-002"]})
    value, filled = carry.glue(_cut(), answer)
    assert [row["text"] for row in value["requirements"]] == ["Один", "Два"] and value["source_to_canonical_mappings"][0]["canonical_requirement_ids"] == ["CREQ-B1-001"]
    assert filled == ["модель изменила перенесённое: канонических требований 1, привязок 1; взяты прежние версии"]


def test_an_operation_the_answer_writes_with_the_same_bytes_is_no_conflict() -> None:
    answer = _answer()
    answer["operation_capabilities"] = [dict(_cut()["operation_capabilities"][0])]
    value, filled = carry.glue(_cut(), answer)
    assert len(value["operation_capabilities"]) == 1 and filled == []


def test_an_operation_the_answer_writes_with_other_bytes_stands_as_cut() -> None:
    answer = _answer()
    answer["operation_capabilities"] = [{"capability_id": "CAP-B1-open", "action": "закрыть"}]
    value, filled = carry.glue(_cut(), answer)
    assert value["operation_capabilities"] == [{"capability_id": "CAP-B1-open", "action": "открыть"}]
    assert filled == ["модель изменила перенесённое: операций 1; взяты прежние версии"]


def test_the_questions_and_the_diagnostics_of_both_are_kept_once() -> None:
    answer = _answer()
    answer["diagnostics"] = deepcopy(_cut()["diagnostics"])
    value, _filled = carry.glue(_cut(), answer)
    assert [row["question"] for row in value["analyst_questions"]] == ["Q1", "Q2"] and len(value["diagnostics"]) == 1


def test_the_fields_of_the_answer_are_the_answers_and_the_digest_it_sealed_is_gone() -> None:
    answer = {**_answer(), "digest": "sha256:" + "a" * 64}  # the seal of the answer as the model wrote it: the glued answer is another text
    value, _filled = carry.glue(_cut(), answer)
    assert value["namespace"] == "B1" and "digest" not in value


def test_the_owned_requirements_are_the_plans_where_the_answer_names_none() -> None:
    value, _filled = carry.glue(_cut(), _answer())
    assert value["owned_source_requirement_ids"] == ["SREQ-0001", "SREQ-0002"]


def test_the_answer_is_not_changed_and_a_failed_one_is_not_glued() -> None:
    answer = _answer()
    before = deepcopy(answer)
    carry.glue(_cut(), answer)
    assert answer == before
    failed = {"status": "FAILED", "batch_id": "BATCH-1", "failure": "x"}
    assert carry.glue(_cut(), failed) == (failed, [])


@pytest.mark.parametrize("answer", [None, [], "x"])
def test_an_answer_that_is_no_object_is_left_to_the_checks(answer: Any) -> None:
    assert carry.glue(_cut(), answer) == (answer, [])


def test_new_cases_are_numbered_above_the_carried_ones() -> None:
    cut = _cut()
    cut["test_cases"] = [{"case_id": "TC-B1-001"}, {"case_id": "TC-B1-007"}, {"case_id": "TC-B2-040"}, {"case_id": "TC-B1-x"}]
    cut["requirements"] = [{"requirement_id": "CREQ-B1-003"}, {"requirement_id": "CREQ-B1-002"}]
    assert carry.next_numbers(cut, "B1") == {"case": 8, "requirement": 4}


def test_numbering_starts_at_one_where_nothing_is_carried() -> None:
    assert carry.next_numbers({"test_cases": [], "requirements": []}, "B1") == {"case": 1, "requirement": 1}


# ---- what the answer must hold, and the refusal that says so ------------------------------------------------------------------------------

def _glued(*, cites_ready: bool = False) -> dict[str, Any]:
    """TC-B1-001 (positive) checks the carried requirement SREQ-0001, TC-B1-002 (negative, BVA) the new SREQ-0002 — and the carried one where *cites_ready*."""
    value, _filled = carry.glue(_cut(), _answer())
    value["test_cases"][0].update(categories=["positive"], technique="OTHER")
    value["test_cases"][1].update(categories=["negative"], technique="BVA", requirement_ids=["CREQ-B1-001", "CREQ-B1-002"] if cites_ready else ["CREQ-B1-002"])
    return value


def test_nothing_is_unmet_where_the_answer_holds_what_was_named() -> None:
    needs = [{"requirement": "SREQ-0002", "kinds": ["negative", "BVA"]}, {"creq": "CREQ-B1-002"}]
    assert carry.unmet_needs(needs, _glued()) == []


def test_a_kind_no_case_of_the_requirement_has_is_unmet() -> None:
    assert carry.unmet_needs([{"requirement": "SREQ-0002", "kinds": ["negative", "boundary"]}], _glued()) == [{"requirement": "SREQ-0002", "kind": "boundary"}]


def test_a_kind_is_asked_of_the_cases_of_the_requirement_alone() -> None:
    assert carry.unmet_needs([{"requirement": "SREQ-0001", "kinds": ["negative"]}], _glued()) == [{"requirement": "SREQ-0001", "kind": "negative"}]


def test_a_case_that_cites_the_ready_requirement_counts_for_it() -> None:
    assert carry.unmet_needs([{"requirement": "SREQ-0001", "kinds": ["negative", "BVA"]}], _glued(cites_ready=True)) == []


def test_a_canonical_requirement_no_case_cites_is_unmet() -> None:
    assert carry.unmet_needs([{"creq": "CREQ-B1-009"}], _glued()) == [{"creq": "CREQ-B1-009"}]


def test_the_refusal_of_a_kind_names_the_requirement_and_the_kind_whole() -> None:
    (row,) = carry.unmet_rows([{"requirement": "SREQ-0002", "kind": "negative"}])
    assert row == {"code": "BATCH_SEMANTIC_CONFLICT", "path": "/test_cases",
                   "message": "у требования SREQ-0002 не осталось кейса вида negative: в прошлом прогоне он был, перенесённые кейсы его не дают",
                   "fix": "добавь для требования SREQ-0002 кейс вида negative (в `categories`) со ссылкой на его каноническое требование в `requirement_ids` и подай фрагмент ещё раз"}


def test_the_refusal_of_a_technique_says_where_a_technique_goes() -> None:
    (row,) = carry.unmet_rows([{"requirement": "SREQ-0002", "kind": "BVA"}])
    assert row["fix"] == "добавь для требования SREQ-0002 кейс вида BVA (в `technique`) со ссылкой на его каноническое требование в `requirement_ids` и подай фрагмент ещё раз"


def test_the_refusal_of_a_canonical_requirement_names_it_whole() -> None:
    (row,) = carry.unmet_rows([{"creq": "CREQ-B1-004"}])
    assert row == {"code": "BATCH_SEMANTIC_CONFLICT", "path": "/test_cases",
                   "message": "у канонического требования CREQ-B1-004 нет ни одного кейса: перенесённые кейсы его не проверяют",
                   "fix": "добавь хотя бы один кейс, где CREQ-B1-004 стоит в `requirement_ids`, и подай фрагмент ещё раз"}


def test_the_refusal_is_one_error_with_all_the_rows() -> None:
    unmet = [{"requirement": "SREQ-0002", "kind": "negative"}, {"creq": "CREQ-B1-004"}]
    with pytest.raises(BatchAssemblyError) as raised:
        carry.refuse_unmet(unmet)
    assert raised.value.code == "BATCH_SEMANTIC_CONFLICT" and [row["path"] for row in raised.value.diagnostics] == ["/test_cases", "/test_cases"]
    assert [row["message"] for row in raised.value.diagnostics] == [row["message"] for row in carry.unmet_rows(unmet)]


def _asked(monkeypatch: pytest.MonkeyPatch, entry: Mapping[str, Any] | None) -> None:
    monkeypatch.setattr(carry, "_mixed_entry", lambda *_args: entry)


def test_an_answer_that_lacks_what_was_asked_is_refused_the_first_time(monkeypatch: pytest.MonkeyPatch) -> None:
    _asked(monkeypatch, {"needs": [{"creq": "CREQ-B1-009"}]})
    with pytest.raises(BatchAssemblyError) as raised:
        carry.check_needs(Path("."), "A", {"events": []}, "BATCH-1", _glued(), 1)
    assert raised.value.code == "BATCH_SEMANTIC_CONFLICT"


def test_the_retry_of_the_stage_is_not_refused_for_what_was_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    _asked(monkeypatch, {"needs": [{"creq": "CREQ-B1-009"}]})
    carry.check_needs(Path("."), "A", {}, "BATCH-1", _glued(), 2)  # no raise: the run goes on, the reviewer and the report say what is missing


def test_an_answer_after_a_refusal_of_the_stage_is_not_refused_for_what_was_asked(monkeypatch: pytest.MonkeyPatch) -> None:  # ``submit --follow`` names no flag of the retry
    _asked(monkeypatch, {"needs": [{"creq": "CREQ-B1-009"}]})
    monkeypatch.setattr(carry, "stage_refused", lambda _root, stage, attempt, events: stage == "tc-generator:BATCH-1" and attempt == "A")
    carry.check_needs(Path("."), "A", {"events": []}, "BATCH-1", _glued(), 1)


def test_a_batch_that_is_no_mixed_one_is_not_asked_for_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    _asked(monkeypatch, None)
    carry.check_needs(Path("."), "A", {"events": []}, "BATCH-1", _glued(), 1)


# ---- the carried part of a recorded mixed answer is proved byte for byte -------------------------------------------------------------

def _mixed_row() -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the receipt's row, the recorded answer)`` of a mixed batch whose carried part is the cut and whose own part is the answer's."""
    answer, _filled = carry.glue(_cut(), _answer())
    row = {"batch_id": "BATCH-1", "kind": "mixed", "content": carry.pasted_digest(_cut(), {"SREQ-0001"}, {"TC-B1-001"}, {"CAP-B1-open"}),
           "requirements": [{"source_requirement_id": "SREQ-0001"}], "cases": [{"case_id": "TC-B1-001"}], "operations": [{"capability_id": "CAP-B1-open"}]}
    return row, answer


def _proved(monkeypatch: pytest.MonkeyPatch, row: dict[str, Any], fragment: dict[str, Any]) -> None:
    monkeypatch.setattr(carry_records, "_listed", lambda *_args: {row["batch_id"]: row})
    carry_records.check_carried(Path("."), "A", {}, {"digest": "d", "batches": [{"batch_id": "BATCH-1", "namespace": "B1"}]}, [fragment])


def test_the_recorded_answer_that_holds_the_carried_part_is_proved(monkeypatch: pytest.MonkeyPatch) -> None:
    row, answer = _mixed_row()
    _proved(monkeypatch, row, answer)


def test_what_the_model_wrote_of_its_own_is_not_the_receipts_business(monkeypatch: pytest.MonkeyPatch) -> None:
    row, answer = _mixed_row()
    answer["test_cases"][1]["title"] = "Иное, своё"
    answer["test_cases"].append({"case_id": "TC-B1-003", "title": "Ещё", "requirement_ids": ["CREQ-B1-002"]})
    _proved(monkeypatch, row, answer)


def test_a_renumbered_carried_case_is_the_same_case(monkeypatch: pytest.MonkeyPatch) -> None:
    row, answer = _mixed_row()
    answer["test_cases"][0]["display_order"] = 9  # the order is what a glue numbers anew
    _proved(monkeypatch, row, answer)


@pytest.mark.parametrize("change", [lambda value: value["test_cases"][0].update(title="Другая проверка"), lambda value: value["requirements"][0].update(text="Другой текст"),
                                    lambda value: value["operation_capabilities"][0].update(action="закрыть"), lambda value: value["test_cases"].pop(0)],
                         ids=["a-case", "a-canonical-requirement", "an-operation", "a-case-gone"])
def test_a_changed_byte_of_the_carried_part_is_a_reuse_mismatch(monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    from tools.model_records import ModelReuseMismatch

    row, answer = _mixed_row()
    change(answer)
    with pytest.raises(ModelReuseMismatch):
        _proved(monkeypatch, row, answer)


# ---- who wrote what a repeat of a repeat carries --------------------------------------------------------------------------------------

def _source(batch: str = "BATCH-1") -> dict[str, Any]:
    request = {"model_id": "model-b", "invocation_id": "session-b", "nonce_sha256": "sha256:" + "b" * 64}
    return {"run_id": "r" * 32, "stages": {f"tc-generator:{batch}": (request, {}), "tc-generator:rework-1": ({"invocation_id": "session-r"}, {})}}


def test_the_origin_of_a_batch_the_source_wrote_itself_is_its_own_session() -> None:
    assert carry._written_by(_source(), "BATCH-1", None) == {"run_id": "r" * 32, "model": "model-b", "labels": ["session-b", "session-r"], "nonces": ["sha256:" + "b" * 64]}


def test_the_origin_of_a_whole_batch_the_source_carried_is_that_of_its_own_source() -> None:
    earlier = {"kind": "whole", "origin": {"run_id": "q" * 32, "model": "model-a", "labels": ["session-a"], "nonces": []}}
    assert carry._written_by(_source(), "BATCH-1", earlier) == {"run_id": "q" * 32, "model": "model-a", "labels": ["session-a", "session-r"], "nonces": []}


def test_the_origin_of_a_mixed_batch_the_source_carried_holds_both_sessions() -> None:
    earlier = {"kind": "mixed", "origin": {"run_id": "q" * 32, "model": "model-a", "labels": ["session-a"], "nonces": ["sha256:" + "a" * 64]}}
    said = carry._written_by(_source(), "BATCH-1", earlier)
    assert said == {"run_id": "q" * 32, "model": "model-a, model-b", "labels": ["session-a", "session-b", "session-r"], "nonces": ["sha256:" + "a" * 64, "sha256:" + "b" * 64]}


# ---- what the generator is told ------------------------------------------------------------------------------------------------------

def _view() -> dict[str, Any]:
    cut = _cut()
    cut["test_cases"][0].update(categories=["positive"], technique="BVA", steps=[{"step_id": "STEP-B1-001-01"}])
    dropped = [{"case_id": "TC-B1-005", "title": "Был", "categories": ["negative"], "technique": "OTHER", "requirement_ids": ["CREQ-B1-001"], "code": "CASE_STALE_LINE"}]
    return carry.ready_view(cut, dropped, [{"requirement": "SREQ-0001", "kinds": ["negative"]}, {"creq": "CREQ-B1-004"}], carry.next_numbers(cut, "B1"))


def test_the_view_names_the_ready_cases_by_their_headers_alone() -> None:
    view = _view()
    assert view["cases"] == [{"id": "TC-B1-001", "title": "Один", "kinds": ["BVA", "positive"], "creq": ["CREQ-B1-001"]}]
    assert "STEP-B1-001-01" not in json.dumps(view, ensure_ascii=False)


def test_the_view_names_the_ready_requirements_and_operations() -> None:
    view = _view()
    assert view["requirements"] == [{"id": "CREQ-B1-001", "text": "Один"}] and view["operations"] == [{"capability_id": "CAP-B1-open", "action": "открыть"}]  # the whole description


def test_the_view_names_the_dropped_cases_with_the_reason_of_the_table() -> None:
    view = _view()
    assert view["dropped"] == [{"id": "TC-B1-005", "title": "Был", "kinds": ["negative"], "creq": ["CREQ-B1-001"], "reason": carry.REASONS["CASE_STALE_LINE"]}]


def test_the_view_names_what_is_asked_and_where_the_numbers_start() -> None:
    view = _view()
    assert view["needs"] == [{"requirement": "SREQ-0001", "kinds": ["negative"]}, {"creq": "CREQ-B1-004"}] and view["next_numbers"] == {"case": 2, "requirement": 2}


def test_the_view_is_data_and_says_nothing_to_do() -> None:
    assert set(_view()) == {"requirements", "operations", "cases", "dropped", "needs", "next_numbers"}


# ---- the receipt ---------------------------------------------------------------------------------------------------------------------

def _value(entry_extra: Mapping[str, Any]) -> dict[str, Any]:
    entry = {"batch_id": "BATCH-1", "namespace": "B1", "origin": {"run_id": "a" * 32, "model": "m", "labels": ["l"], "nonces": []}, "content": "sha256:" + "d" * 64,
             "requirements": [{"source_requirement_id": "SREQ-0001", "carried_from": "SREQ-0001", "print": "sha256:" + "f" * 64}],
             "cases": [{"case_id": "TC-B1-001", "digest": "sha256:" + "e" * 64}], "operations": [], **entry_extra}
    return {"source": {"run_id": "a" * 32, "attempt_id": "b" * 32, "effective_digest": "sha256:" + "1" * 64, "document_digest": "sha256:" + "2" * 64,
                       "ledger_digest": "sha256:" + "3" * 64, "blocks_digest": "sha256:" + "4" * 64},
            "plan_digest": "sha256:" + "5" * 64, "batches": [entry], "affected": [], "share": 0.0}


def _problems(value: dict[str, Any]) -> list[Any]:
    return schema_diagnostics(value, ROOT / "schemas" / "carried-cases.schema.json", ROOT)


def test_a_mixed_batch_of_the_receipt_names_what_it_asks_and_what_it_leaves() -> None:
    mixed = {"kind": "mixed", "fresh": ["SREQ-0002"], "dropped": [{"case_id": "TC-B1-005", "code": "CASE_STALE_LINE"}],
             "needs": [{"requirement": "SREQ-0001", "kinds": ["negative"]}, {"creq": "CREQ-B1-004"}], "next_numbers": {"case": 6, "requirement": 5}}
    assert _problems(_value(mixed)) == []


def test_a_whole_batch_of_the_receipt_is_what_it_was() -> None:
    assert _problems(_value({})) == [] and _problems(_value({"kind": "whole"})) == []


@pytest.mark.parametrize("extra", [{"kind": "half"}, {"kind": "mixed", "needs": [{"creq": "CREQ-B1-004", "x": 1}]}, {"kind": "mixed", "next_numbers": {"case": 0, "requirement": 1}}])
def test_a_receipt_that_says_it_otherwise_is_refused(extra: dict[str, Any]) -> None:
    assert _problems(_value(extra)) != []


def _recorded(monkeypatch: pytest.MonkeyPatch, *kinds: str) -> None:
    for module in (carry_records, carry):  # the reader of the rows and those that ask the value itself
        monkeypatch.setattr(module, "_recorded_carry", lambda *_args: {"batches": [{"batch_id": f"BATCH-{n}", **({} if kind == "whole" else {"kind": kind})} for n, kind in enumerate(kinds, 1)]})


def test_the_code_answers_the_whole_batches_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    _recorded(monkeypatch, "whole", "mixed", "whole")
    assert sorted(carry.carried_listed(Path("run"), "a", {}, "sha256:p")) == ["BATCH-1", "BATCH-3"]


def test_a_run_of_mixed_batches_alone_has_no_batch_the_code_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    _recorded(monkeypatch, "mixed")
    assert carry.carried_listed(Path("run"), "a", {}, "sha256:p") == {}


def test_a_long_text_of_the_file_of_ready_cases_is_cut_and_a_short_one_is_not() -> None:
    cut = _cut()
    cut["requirements"][0]["text"] = "я" * 200
    cut["test_cases"][0]["title"] = "Один"
    view = carry.ready_view(cut, [], [], {"case": 2, "requirement": 2})
    assert view["requirements"][0]["text"] == "я" * 79 + "…" and view["cases"][0]["title"] == "Один"


# ---- the role ------------------------------------------------------------------------------------------------------------------------

def test_the_role_of_the_generator_says_of_the_file_of_ready_cases_in_one_short_paragraph() -> None:
    text = (ROOT / "skills" / "tc-generator" / "SKILL.md").read_text(encoding="utf-8")
    paragraphs = [block for block in text.split("\n\n") if "ready cases" in block]
    assert len(paragraphs) == 1 and len(paragraphs[0].encode("utf-8")) <= 925, paragraphs  # the one paragraph holds the operations too (round 3: it was two, 841 bytes without them) and the groups (round 3b: 851 → 922)
    assert "data" in paragraphs[0] and "next_numbers" in paragraphs[0] and "needs" in paragraphs[0]
    assert "operations_elsewhere" in paragraphs[0] and "operations_changed" in paragraphs[0]
