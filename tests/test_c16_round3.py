"""v0.10, C16, round 3 (the review of round 2): what a repeat carries — a case, a canonical requirement, an operation — follows one rule.  It goes when no line it was written
from changed (1); what goes the generator sees whole, to use it (2); another's text under a number that is taken is a refusal, never a quiet swap (3); what is lost is told to
the generator where it can help, to the reviewer and to the human (4).  The commands: ``test_c16_round3_flow.py``."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import batch_fragment, batch_header, batch_plan, context_receipt, refresh_digest
from tests.test_c16_round2 import _plan, _recorded, _repeat, _told
from tests.test_carry import _carried, _resting
from tests.test_mixed_batch import _answer, _cut
from tests.test_review_view_carried import _example
from tests.test_verdict_per_case import _after, _cross, _left
from tools import carry, run_report
from tools.batch_assembly import BatchAssemblyError, validate_fragment
from tools.carry import carry_plan
from tools.review_view import render


# ---- 1: a canonical requirement goes with its requirement only if no line it was written from changed ---------------------------------------

def _second_canonical(source: dict[str, Any], line: int, *, owners: tuple[int, ...] = (1,)) -> dict[str, Any]:
    """A canonical requirement CREQ-0006 written from the line *line*, mapped to the requirements *owners*, with a case of its own (TC-6)."""
    source["requirements"].append({"requirement_id": "CREQ-0006", "text": "", "provenance": [f"docs/spec.md:{line} — то же правило"]})
    for number in owners:
        source["source_to_canonical_mappings"][number - 1]["canonical_requirement_ids"].append("CREQ-0006")
    source["test_cases"].append({"case_id": "TC-6", "requirement_ids": ["CREQ-0006"]})
    return source


def test_a_requirement_one_of_whose_canonical_requirements_cites_a_changed_line_is_written_again() -> None:
    plan = _after(_second_canonical(_resting(), 6), 3)  # the line 6 stands in the block of the third requirement
    assert "SREQ-0001" in plan["affected"] and _left(plan)["TC-1"] == "CASE_STALE_LINE" and "TC-2" in _carried(plan)


def test_no_case_is_asked_for_a_canonical_requirement_written_from_a_changed_line() -> None:
    assert _after(_second_canonical(_resting(), 6), 3)["needs"] == {}


def test_a_requirement_whose_canonical_requirement_maps_to_a_changed_one_too_is_written_again() -> None:
    plan = _after(_second_canonical(_resting(), 1, owners=(1, 3)), 3)
    assert "SREQ-0001" in plan["affected"] and plan["needs"] == {}


def test_a_requirement_whose_canonical_requirements_cite_its_own_lines_is_carried() -> None:
    plan = _after(_second_canonical(_resting(), 1), 3)
    assert {"TC-1", "TC-6"} <= set(_carried(plan)) and plan["needs"] == {}


# ---- 1: a repeat of a repeat reads what its receipt recorded, of a case and of a canonical requirement --------------------------------------

def test_a_case_the_source_wrote_again_under_the_same_number_is_read_by_its_record_and_its_marks() -> None:
    source = _resting()  # the marks of TC-1 say the line 1
    earlier = _recorded(source, {"cases": {"TC-1": ["SREQ-0004"]}})
    earlier["batches"][0]["cases"][0]["digest"] = "sha256:" + "0" * 64  # a letter of its title was mended: not the case the receipt carried
    assert _left(_plan(source, 4, earlier=earlier))["TC-1"] == "CASE_STALE_LINE"  # the record says the fourth requirement
    assert _left(_plan(source, 1, earlier=earlier))["TC-1"] == "CASE_REQ_CHANGED"  # and the marks the first
    assert "TC-1" in _carried(_plan(source, 5, earlier=earlier))


def test_a_new_case_on_a_carried_canonical_requirement_rests_on_the_lines_its_receipt_recorded() -> None:
    source = _resting()
    source["requirements"][1]["provenance"] = ["docs/spec.md:3 — как перенесло"]  # CREQ-0002 as the carry placed it: the line of its own requirement
    earlier = _recorded(source, {"cases": {"TC-1": []}, "requirements": {"CREQ-0002": ["SREQ-0004"]}})  # but it was written from a line of the fourth
    assert _left(_plan(source, 4, earlier=earlier))["TC-2"] == "CASE_STALE_LINE"


def test_a_requirement_whose_carried_canonical_requirement_rested_on_a_line_the_receipt_recorded_is_written_again() -> None:
    source = _resting()  # the marks of CREQ-0002 say nothing: the carry placed it by the line of its own requirement
    earlier = _recorded(source, {"cases": {"TC-1": []}, "requirements": {"CREQ-0002": ["SREQ-0004"]}})
    assert "SREQ-0002" in _plan(source, 4, earlier=earlier)["affected"]


def test_the_plan_records_what_a_carried_canonical_requirement_rests_on() -> None:
    source = _resting()
    source["requirements"][1]["provenance"] = ["docs/spec.md:7 — x"]  # CREQ-0002, of the second requirement, cites a line of the fourth
    assert _after(source, 5)["leaning"]["requirements"] == {"CREQ-0002": ["SREQ-0004"]}


def test_a_canonical_requirement_that_rests_on_nothing_but_its_own_lines_is_not_recorded() -> None:
    assert "requirements" not in _after(_resting(), 5)["leaning"] or _after(_resting(), 5)["leaning"]["requirements"] == {}


# ---- 2: a requirement that goes with fewer cases than it had is counted, a changed one too ---------------------------------------------------

def test_a_changed_requirement_is_counted_against_the_cases_it_had() -> None:
    assert _after(_cross(), 1)["fewer"]["SREQ-0001"] == 2  # TC-1 and the case of both


def test_a_requirement_written_again_for_a_line_it_cites_is_counted_too() -> None:
    assert _after(_second_canonical(_resting(), 6), 3)["fewer"]["SREQ-0001"] == 2  # TC-1 and TC-6


# ---- 2: the cases of a removed requirement are no work of the generator -------------------------------------------------------------------------

def _without(source: dict[str, Any], number: int) -> list[dict[str, Any]]:
    return [row for row in source["source_requirements"] if row["source_requirement_id"] != f"SREQ-{number:04}"]


def test_the_cases_of_a_removed_requirement_have_a_reason_of_their_own() -> None:
    source = _resting()
    assert _left(carry_plan(source, _without(source, 3)))["TC-3"] == "CASE_REQ_REMOVED"
    assert carry.say(carry.reason_for("CASE_REQ_REMOVED"))


def test_the_cases_of_a_changed_requirement_keep_their_reason() -> None:
    assert _left(_after(_resting(), 3))["TC-3"] == "CASE_REQ_CHANGED"


def test_a_case_of_a_removed_requirement_and_a_changed_one_is_still_written_again() -> None:
    source = _cross()  # TC-3 checks the first and the second
    rows = [{**row, "text": row["text"] + " иначе"} if row["source_requirement_id"] == "SREQ-0001" else row for row in _without(source, 2)]
    assert _left(carry_plan(source, rows))["TC-3"] == "CASE_REQ_CHANGED"


def test_a_requirement_a_changed_one_stands_in_for_is_not_a_removed_one() -> None:
    source = _resting()
    rows = [row for row in source["source_requirements"] if row["source_requirement_id"] != "SREQ-0003"]
    rows.insert(2, {**source["source_requirements"][2], "text": "другое"})  # the third requirement said otherwise, in its place
    assert _left(carry_plan(source, rows))["TC-3"] == "CASE_REQ_CHANGED"


def test_the_generator_is_asked_for_the_cases_that_are_its_work_alone() -> None:
    fragment = {"test_cases": [{"case_id": "TC-1"}, {"case_id": "TC-2"}, {"case_id": "TC-3"}]}
    codes = {"TC-1": "CASE_REQ_REMOVED", "TC-2": "CASE_STALE_LINE"}
    assert carry.dropped_for_model(fragment, codes) == [{"case_id": "TC-2", "code": "CASE_STALE_LINE"}]


def test_a_through_case_is_asked_for_only_where_the_batch_keeps_the_other_requirement() -> None:
    rows = [{"requirement": "SREQ-0001", "kinds": ["negative", "сквозной"]}, {"creq": "CREQ-0003"}]
    through = {"SREQ-0001": ["SREQ-0002"]}
    assert carry.asked_of(rows, through, {"SREQ-0001", "SREQ-0002"}) == rows
    assert carry.asked_of(rows, through, {"SREQ-0001"}) == [{"requirement": "SREQ-0001", "kinds": ["negative"]}, {"creq": "CREQ-0003"}]


def test_a_requirement_left_with_nothing_to_be_asked_has_no_row() -> None:
    assert carry.asked_of([{"requirement": "SREQ-0001", "kinds": ["сквозной"]}], {"SREQ-0001": []}, {"SREQ-0001"}) == []


def test_the_plan_names_the_requirements_a_lost_through_case_linked() -> None:
    source = _cross()  # TC-3 checks the first and the second
    assert carry_plan(source, _without(source, 2))["through_with"] == {"SREQ-0001": []}  # the second is removed: nothing remains to link
    assert _after(source, 2)["through_with"] == {"SREQ-0001": ["SREQ-0002"]}  # the second is written again, in its place


def test_a_batch_whose_only_loss_is_a_through_case_nobody_can_write_is_a_whole_one(monkeypatch: Any) -> None:
    requirement = {"source_requirement_id": "SREQ-0001", "text": "t", "provenance": ["docs/a.md:1"]}
    row = {"fragment": {}, "pairs": {"SREQ-0001": "SREQ-0001"}, "case_ids": [], "needs": [{"requirement": "SREQ-0001", "kinds": ["сквозной"]}], "dropped": [],
           "origin": {"run_id": "r" * 32, "model": "m", "labels": [], "nonces": []}}
    batch = {"batch_id": "BATCH-1", "namespace": "B1", "owned_source_requirement_ids": ["SREQ-0001"], "context_receipt_digest": "sha256:" + "a" * 64}
    monkeypatch.setattr(carry, "_cut", lambda *_rest: {"test_cases": []})
    monkeypatch.setattr(carry, "_taken", lambda *_rest: {"cases": [], "operations": []})
    found = {"effective": {"document": {"source_requirements": [requirement]}}, "choice": {"through_with": {"SREQ-0001": []}}}
    assert "kind" not in carry._carried_entry(found, {}, [row], row, batch)


# ---- 3: another's text under a number that is taken is a refusal --------------------------------------------------------------------------

def _writing(**row: Any) -> dict[str, Any]:
    answer = _answer()
    answer["test_cases"].append({"case_id": "TC-B1-001", "title": "Другое", "requirement_ids": ["CREQ-B1-002"], **row})
    return answer


def test_a_case_under_the_number_of_a_carried_one_is_refused_with_the_number_to_start_from() -> None:
    rows = carry.occupied_rows(_cut(), _writing(), "B1")
    assert len(rows) == 1 and rows[0]["code"] == "BATCH_ID_CONFLICT" and rows[0]["path"] == "/test_cases/1"
    assert "TC-B1-001 занят перенесённым кейсом «Один»" in rows[0]["message"] and "TC-B1-0002" in rows[0]["message"]


FRESH = ["SREQ-0002"]  # the requirement the generator of the batch must write


def _taking(answer: dict[str, Any]) -> dict[str, Any]:
    """*answer* with the requirement it must write bound to the number of the carried canonical requirement, under other words: another's text under a number that is taken."""
    answer["requirements"].append({"requirement_id": "CREQ-B1-001", "text": "Иначе"})
    answer["source_to_canonical_mappings"].append({"source_requirement_id": "SREQ-0002", "canonical_requirement_ids": ["CREQ-B1-001"]})
    return answer


def test_the_number_a_refusal_starts_from_goes_past_the_ids_the_code_did_not_carry() -> None:
    answer = _taking(_writing())
    rows = carry.occupied_rows(_cut(), answer, "B1", ["TC-B1-007", "CREQ-B1-005"], FRESH)  # the ids of the source batch that did not go: `next_numbers` of the file does not give them again
    said = " | ".join(row["message"] for row in rows)
    assert "новые кейсы — с TC-B1-0008" in said and "новые канонические требования — с CREQ-B1-0006" in said


def test_the_refusal_of_a_taken_number_names_the_number_the_file_of_ready_cases_names(monkeypatch: Any) -> None:
    source = {"test_cases": [{"case_id": "TC-B1-009"}], "requirements": [{"requirement_id": "CREQ-B1-005"}]}  # the batch of the source held these; the code did not carry them
    monkeypatch.setattr(carry, "_mixed_entry", lambda *_args: ENTRY)
    monkeypatch.setattr(carry, "_cut_of", lambda *_args: ({**_cut(), "namespace": "B1"}, {"fragment": source, "batch": {"namespace": "B1"}}, {}))
    monkeypatch.setattr(carry, "pasted_operations", lambda *_args: [])
    monkeypatch.setattr(carry, "pasted_cases", lambda *_args: [])
    pasted = carry.paste_checked(Path("."), "a" * 32, {}, "BATCH-1", _writing())
    assert "новые кейсы — с TC-B1-0010" in pasted.occupied[0]["message"]
    assert carry.next_numbers(_cut(), "B1", ["TC-B1-009", "CREQ-B1-005"]) == {"case": 10, "requirement": 6}  # what `_carried_entry` writes into the file


def test_a_case_the_answer_wrote_again_word_for_word_is_no_refusal() -> None:
    answer = _answer()
    answer["test_cases"].append(deepcopy(_cut()["test_cases"][0]))
    assert carry.occupied_rows(_cut(), answer, "B1") == []


def test_a_canonical_requirement_under_the_number_of_a_carried_one_is_refused_where_a_new_requirement_is_bound_to_it() -> None:
    rows = carry.occupied_rows(_cut(), _taking(_answer()), "B1", fresh=FRESH)
    assert len(rows) == 1 and "CREQ-B1-001 занят перенесённым" in rows[0]["message"] and "CREQ-B1-0002" in rows[0]["message"]


def test_an_operation_under_the_id_of_a_carried_one_is_refused_with_the_way_out() -> None:
    answer = _answer()
    answer["operation_capabilities"] = [{"capability_id": "CAP-B1-open", "action": "закрыть"}]
    rows = carry.occupied_rows(_cut(), answer, "B1")
    assert len(rows) == 1 and "CAP-B1-open" in rows[0]["message"] and "action" in rows[0]["fix"] and "слово в слово" in rows[0]["fix"]


def test_every_row_of_the_answer_that_is_taken_is_named_at_once() -> None:
    assert len(carry.occupied_rows(_cut(), _taking(_writing()), "B1", fresh=FRESH)) == 2


def test_an_honest_repeat_of_a_ready_canonical_requirement_is_no_refusal() -> None:
    answer = _answer()
    answer["requirements"].append({"requirement_id": "CREQ-B1-001", "text": "О"})  # the ready one as the file of ready cases shows it: the text cut, no provenance
    assert carry.occupied_rows(_cut(), answer, "B1", fresh=FRESH) == []


def test_a_repeat_of_a_ready_canonical_requirement_is_put_back_as_it_was_and_told() -> None:
    answer = _answer()
    answer["requirements"].append({"requirement_id": "CREQ-B1-001", "text": "О"})
    value, filled = carry.glue(_cut(), answer)
    assert [row["text"] for row in value["requirements"] if row["requirement_id"] == "CREQ-B1-001"] == ["Один"] and "канонических требований 1" in " ".join(filled)


def test_a_new_requirement_bound_to_a_taken_number_is_no_theft_where_the_batch_must_write_nothing() -> None:
    assert carry.occupied_rows(_cut(), _taking(_answer()), "B1") == []  # no requirement is named as its own to write: nothing claims the number


def test_the_refusal_of_a_taken_number_names_both_ways_out() -> None:
    rows = carry.occupied_rows(_cut(), _taking(_writing()), "B1", fresh=FRESH)
    assert len(rows) == 2 and all("убери строку" in row["fix"] and " уже в наборе" in row["fix"] for row in rows)


def _ready_entry(monkeypatch: Any) -> None:
    monkeypatch.setattr(carry, "_mixed_entry", lambda *_args: ENTRY)
    monkeypatch.setattr(carry, "_cut_of", lambda *_args: ({**_cut(), "namespace": "B1"}, {"fragment": {}, "batch": {"namespace": "B1"}}, {}))
    monkeypatch.setattr(carry, "pasted_operations", lambda *_args: [])
    monkeypatch.setattr(carry, "pasted_cases", lambda *_args: [])


def test_the_requirements_the_batch_must_write_tell_a_repeat_from_a_theft_where_the_answer_is_checked(monkeypatch: Any) -> None:
    _ready_entry(monkeypatch)
    honest = _answer()
    honest["requirements"].append({"requirement_id": "CREQ-B1-001", "text": "О"})
    assert carry.paste_checked(Path("."), "a" * 32, {}, "BATCH-1", honest).occupied == []
    taken = carry.paste_checked(Path("."), "a" * 32, {}, "BATCH-1", _taking(_answer())).occupied
    assert len(taken) == 1 and "CREQ-B1-001 занят" in taken[0]["message"]


def test_a_mapping_the_answer_changed_is_no_number_to_refuse() -> None:
    answer = _answer()
    answer["source_to_canonical_mappings"].append({"source_requirement_id": "SREQ-0001", "canonical_requirement_ids": ["CREQ-B1-002"]})
    assert carry.occupied_rows(_cut(), answer, "B1") == []


@pytest.mark.parametrize("ident", [["TC-B1-001"], {"a": 1}, 7, None])
def test_an_id_that_is_no_text_is_left_to_the_checks(ident: Any) -> None:
    answer = _answer()
    answer["test_cases"].append({"case_id": ident, "title": "Х"})
    answer["requirements"].append({"requirement_id": ident, "text": "Х"})
    answer["operation_capabilities"] = [{"capability_id": ident}]
    assert carry.occupied_rows(_cut(), answer, "B1") == []
    carry.glue(_cut(), answer)


def test_numbering_goes_past_the_cases_the_code_did_not_carry() -> None:
    assert carry.next_numbers(_cut(), "B1", ["TC-B1-009", "TC-B2-040", "TC-B1-x"]) == {"case": 10, "requirement": 2}


def test_the_owned_requirements_of_a_mixed_batch_are_the_plans_whatever_the_answer_names() -> None:
    answer = {**_answer(), "owned_source_requirement_ids": ["SREQ-0002"]}
    assert carry.glue(_cut(), answer)[0]["owned_source_requirement_ids"] == ["SREQ-0001", "SREQ-0002"]


# ---- 3: a requirement the generator must write has a case of its own -------------------------------------------------------------------------

ENTRY = {"fresh": ["SREQ-0002"], "needs": [], "cases": [{"case_id": "TC-B1-001"}]}


def test_a_fresh_requirement_with_a_case_of_its_own_is_covered() -> None:
    glued, _filled = carry.glue(_cut(), _answer())
    assert carry.unmet_fresh(ENTRY, glued) == []


def test_a_fresh_requirement_none_of_whose_cases_is_the_answers_own_is_not() -> None:
    answer = {**_answer(), "test_cases": []}
    answer["source_to_canonical_mappings"] = [{"source_requirement_id": "SREQ-0002", "canonical_requirement_ids": ["CREQ-B1-001"]}]  # the canonical requirement of another
    glued, _filled = carry.glue(_cut(), answer)
    assert carry.unmet_fresh(ENTRY, glued) == ["SREQ-0002"]


def test_the_refusal_of_a_fresh_requirement_without_a_case_says_which() -> None:
    row = carry.unmet_rows([{"fresh": "SREQ-0002"}])[0]
    assert row["code"] == "BATCH_UNCOVERED_REQUIREMENT" and "SREQ-0002" in row["message"] and "next_numbers" in row["fix"]


def test_a_fresh_requirement_without_a_case_of_its_own_is_refused_on_the_retry_too(monkeypatch: Any) -> None:
    monkeypatch.setattr(carry, "_mixed_entry", lambda *_args: ENTRY)
    glued, _filled = carry.glue(_cut(), {**_answer(), "test_cases": [], "source_to_canonical_mappings": []})
    for attempts in (1, 2):
        with pytest.raises(BatchAssemblyError) as caught:
            carry.check_needs(Path("."), "A", {}, "BATCH-1", glued, attempts)
        assert caught.value.code == "BATCH_UNCOVERED_REQUIREMENT"


# ---- 2 and 3: the generator sees the operations of the whole carry, and an answer that clashes with one is refused -----------------------

OPEN = {"capability_id": "CAP-B1-open", "adapter": "native", "action": "open-page", "arguments": [{"name": "page", "required": True}],
        "results": [{"name": "rows_total", "semantic_type": {"kind": "json", "type": "integer"}}], "provenance": ["docs/a.md:4 — список"]}
OTHER = {"capability_id": "CAP-B3-find", "adapter": "native", "action": "find-owner", "arguments": [], "results": [], "provenance": ["docs/a.md:9 — поиск"]}


def test_the_file_of_ready_cases_holds_the_whole_description_of_an_operation() -> None:
    assert carry.ready_view({**_cut(), "operation_capabilities": [OPEN]}, [], [], {"case": 2, "requirement": 2})["operations"] == [OPEN]


def test_the_file_of_ready_cases_holds_the_operations_of_the_other_batches_whole() -> None:
    view = carry.ready_view(_cut(), [], [], {"case": 2, "requirement": 2}, elsewhere=[OTHER])
    assert view["operations_elsewhere"] == [OTHER]


def test_the_file_of_ready_cases_names_the_operation_whose_line_the_edit_changed() -> None:
    view = carry.ready_view(_cut(), [], [], {"case": 2, "requirement": 2}, changed=[{"id": "CAP-B1-open", "requirements": ["SREQ-0002"]}])
    assert view["operations_changed"] == [{"id": "CAP-B1-open", "requirements": ["SREQ-0002"]}]


def test_the_file_of_ready_cases_without_operations_elsewhere_or_changed_keeps_its_keys() -> None:
    assert set(carry.ready_view(_cut(), [], [], {"case": 2, "requirement": 2})) == {"requirements", "operations", "cases", "dropped", "needs", "next_numbers"}


def test_the_text_of_a_canonical_requirement_a_case_is_asked_for_is_not_cut() -> None:
    cut = {**_cut(), "requirements": [{"requirement_id": "CREQ-B1-001", "text": "Д" * 200}, {"requirement_id": "CREQ-B1-002", "text": "Е" * 200}]}
    view = carry.ready_view(cut, [], [{"creq": "CREQ-B1-001"}], {"case": 2, "requirement": 3})
    assert view["requirements"][0]["text"] == "Д" * 200 and view["requirements"][1]["text"].endswith("…")


def _fragment_of_batch_one() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    header, context = batch_header(), context_receipt()
    plan = batch_plan(header, context)
    return batch_fragment(plan, context, 0), plan, header, context


def test_an_answer_that_describes_an_operation_of_another_batch_in_other_words_is_refused() -> None:
    fragment, plan, header, context = _fragment_of_batch_one()
    other = {**fragment["operation_capabilities"][0], "results": [{"name": "x", "semantic_type": {"kind": "json", "type": "integer"}}]}  # the same id, another description
    with pytest.raises(BatchAssemblyError, match="BATCH_CAPABILITY_CONFLICT"):
        validate_fragment(fragment, plan, header, context, carried_operations=[other])


def test_an_answer_that_takes_an_operation_of_another_batch_verbatim_is_no_conflict() -> None:
    fragment, plan, header, context = _fragment_of_batch_one()
    validate_fragment(fragment, plan, header, context, carried_operations=[deepcopy(fragment["operation_capabilities"][0])])


def test_an_answer_that_describes_the_action_of_another_batch_under_an_id_of_its_own_is_refused() -> None:
    fragment, plan, header, context = _fragment_of_batch_one()
    fragment["operation_capabilities"][0]["capability_id"] = "CAP-B1-mine"
    refresh_digest(fragment)
    with pytest.raises(BatchAssemblyError, match="BATCH_CAPABILITY_CONFLICT") as caught:
        validate_fragment(fragment, plan, header, context, carried_operations=[{**fragment["operation_capabilities"][0], "capability_id": "CAP-shared"}])
    assert "CAP-shared" in str(caught.value)  # the refusal holds the verbatim description: no way out is left to guess


# ---- 4: the reviewer is told what changed and what was removed, the human what the generator did not write ---------------------------------

def test_the_facts_for_the_reviewer_name_the_changed_requirements_and_the_removed_ones_apart(monkeypatch: Any) -> None:
    recorded = {"batches": [{"cases": [{"case_id": "TC-1"}]}], "affected": ["SREQ-0002", "SREQ-0003"], "changed": ["SREQ-0002"],
                "removed": [{"id": "SREQ-0009", "text": "Пользователь видит список"}]}
    monkeypatch.setattr(carry, "_receipt_of", lambda *_args: recorded)
    monkeypatch.setattr("tools.run_receipts.publication_in", lambda *_args: {"artifact_digest": "x"})
    facts = carry.review_facts(Path("."), "A", {})
    assert facts["changed"] == ["SREQ-0002"] and facts["removed"] == [{"id": "SREQ-0009", "text": "Пользователь видит список"}]


def test_the_facts_for_the_reviewer_of_an_older_receipt_name_the_requirements_written_again(monkeypatch: Any) -> None:
    monkeypatch.setattr(carry, "_receipt_of", lambda *_args: {"batches": [], "affected": ["SREQ-0002"]})
    monkeypatch.setattr("tools.run_receipts.publication_in", lambda *_args: {"artifact_digest": "x"})
    assert carry.review_facts(Path("."), "A", {})["changed"] == ["SREQ-0002"] and "removed" not in carry.review_facts(Path("."), "A", {})


def test_the_reviewer_reads_the_removed_requirements_apart_from_the_changed_ones() -> None:
    told = _told(render(_example(), carry={"cases": 61, "changed": ["SREQ-0002"], "removed": [{"id": "SREQ-0009", "text": "Пользователь видит список"}]}), "CV_CARRIED_CHANGED")
    assert len(told) == 1 and "Изменены требования: SREQ-0002." in told[0] and "Удалены требования: «Пользователь видит список»" in told[0]


def test_a_repeat_that_removed_a_requirement_does_not_say_nothing_changed() -> None:
    told = _told(render(_example(), carry={"cases": 61, "changed": [], "removed": [{"id": "SREQ-0009", "text": "Пользователь видит список"}]}), "CV_CARRIED_CHANGED")
    assert "Изменённых требований нет" not in told[0] and "Удалены требования: «Пользователь видит список»" in told[0] and "Изменены требования" not in told[0]


def test_a_repeat_that_changed_and_removed_nothing_says_so() -> None:
    assert _told(render(_example(), carry={"cases": 61, "changed": [], "removed": []}), "CV_CARRIED_CHANGED") == ["- CV_CARRIED_CHANGED: Перенесено 61 кейсов. Изменённых требований нет."]


def test_the_start_of_a_removed_requirement_is_cut() -> None:
    told = _told(render(_example(), carry={"cases": 61, "changed": [], "removed": [{"id": "SREQ-0009", "text": "Д" * 300}]}), "CV_CARRIED_CHANGED")
    assert "Д" * 300 not in told[0] and "Д" * 40 in told[0]


def test_the_report_says_what_the_generator_was_asked_for_and_did_not_write() -> None:
    lines = run_report._repeat_lines(_repeat(unmet=[{"requirement": "SREQ-0001", "kind": "negative"}, {"creq": "CREQ-B1-0004"}], unmet_count=2))
    line = next(row for row in lines if "этого нет" in row)
    assert "SREQ-0001" in line and "negative" in line and "CREQ-B1-0004" in line


def test_the_report_says_nothing_of_what_was_not_asked() -> None:
    assert not [row for row in run_report._repeat_lines(_repeat()) if "этого нет" in row]


def test_the_report_counts_the_rest_of_what_was_not_written() -> None:
    rows = [{"requirement": f"SREQ-{n:04}", "kind": "negative"} for n in range(1, 4)]
    line = next(row for row in run_report._repeat_lines(_repeat(unmet=rows[:2], unmet_count=3)) if "этого нет" in row)
    assert "и ещё 1" in line


# ---- 2: what the generator is asked of is what is its work ----------------------------------------------------------------------------------

def test_the_batch_a_removed_requirements_case_leaves_is_asked_for_nothing(monkeypatch: Any) -> None:
    from tools import model_inputs

    plan = {"batches": [{"batch_id": "BATCH-1", "namespace": "B1", "owned_source_requirement_ids": ["SREQ-0001", "SREQ-0002"]}]}
    source = {"run_id": "r" * 32, "root": Path("."), "state": {}, "attempt": {"attempt_id": "a" * 32},
              "stages": {"tc-generator:BATCH-1": [{"model_id": "m", "invocation_id": "i"}, None]}}
    found = {"source": source, "earlier": None, "answers": [{"test_cases": [{"case_id": "TC-B1-0001"}, {"case_id": "TC-B1-0002"}]}],
             "choice": {"carried": [{"requirements": {"SREQ-0001": "SREQ-0001"}, "case_ids": ["TC-B1-0001"]}], "needs": {},
                        "items": [{"case_id": "TC-B1-0002", "taken": False, "code": "CASE_REQ_REMOVED"}]}}
    monkeypatch.setattr(model_inputs, "strict_read", lambda *_args: plan)
    assert carry.carried_batches(Path("."), found)[0]["dropped"] == []


def _found(**choice: Any) -> dict[str, Any]:
    return {"other_version": False, "source": {"run_id": "a" * 32, "attempt": {"attempt_id": "b" * 32}},
            "effective": {"digest": "sha256:" + "1" * 64, "document_digest": "sha256:" + "2" * 64, "reviewer_session_digest": "sha256:" + "3" * 64},
            "blocks_digest": "sha256:" + "4" * 64, "choice": {"affected": ["SREQ-0002", "SREQ-0003"], "share": 0.4, **choice}}


def test_the_receipt_holds_what_changed_and_what_was_removed() -> None:
    value = carry.carried_value(_found(changed=["SREQ-0002"], removed=[{"id": "SREQ-0009", "text": "Список"}]), {"digest": "sha256:" + "5" * 64, "batches": []}, [])
    assert value["changed"] == ["SREQ-0002"] and value["removed"] == [{"id": "SREQ-0009", "text": "Список"}]


def test_the_receipt_of_a_repeat_that_changed_nothing_says_so_and_names_no_removal() -> None:
    value = carry.carried_value(_found(changed=[]), {"digest": "sha256:" + "5" * 64, "batches": []}, [])
    assert value["changed"] == [] and "removed" not in value


def test_the_receipt_records_the_lines_a_canonical_requirement_rests_on() -> None:
    value = carry.carried_value(_found(leaning={"cases": {}, "operations": {}, "requirements": {"CREQ-0002": ["SREQ-0004"]}}), {"digest": "sha256:" + "5" * 64, "batches": []}, [])
    assert value["leaning"]["requirements"] == {"CREQ-0002": ["SREQ-0004"]}
