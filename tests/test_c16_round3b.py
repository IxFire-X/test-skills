"""v0.10, C16, the tail of round 3 (the second review): a group of parameters the code pastes into another batch is a name the model of a mixed batch must not take (N2: shown to it,
refused at its own submit); two requirements edited side by side are counted one by one, one edited and one removed are said so, with the starts of their texts, and never summed
(N3); the ids of a fragment are renumbered without touching a digest.  The refusal of a taken number: ``test_c16_round3.py``.  The commands: ``test_c16_round3_flow.py``."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import batch_fragment, batch_header, batch_plan, context_receipt, renumbered
from tests.test_c16_round2 import _told
from tests.test_mixed_batch import _cut
from tests.test_review_view_carried import _example
from tests.test_verdict_per_case import _cross
from tools import batch_assembly, carry, run_report
from tools.batch_assembly import BatchAssemblyError, validate_fragment
from tools.carry import carry_plan
from tools.review_view import render


# ---- the floating test: «0001» is a number of an id, never a piece of a digest ---------------------------------------------------------------

def test_renumbering_changes_the_numbers_of_the_ids_and_never_a_digest() -> None:
    digest = "sha256:" + "ab0001cd" * 8
    text = f'{{"case_id": "TC-B1-0001", "step_id": "STEP-B1-0001-01", "source": "SREQ-0001", "digest": "{digest}"}}'
    assert renumbered(text, 2) == f'{{"case_id": "TC-B1-0002", "step_id": "STEP-B1-0002-01", "source": "SREQ-0002", "digest": "{digest}"}}'


# ---- N2: the groups the code pastes into the other batches ----------------------------------------------------------------------------------

def _proved(monkeypatch: Any) -> dict[str, Any]:
    """A carry that pastes two cases of one group into B3 and one case of another group into B2; what ``_taken`` takes is what the row of the source holds."""
    monkeypatch.setattr(carry, "_taken", lambda _canon, answered, _pairs, _only=None: {"cases": answered["cases"]})
    def row(namespace: str, cases: list[dict[str, str]]) -> dict[str, Any]:
        return {"batch": {"namespace": namespace}, "fragment": {"cases": cases}, "pairs": {}, "case_ids": []}

    return {"found": {"effective": {"document": {}}}, "rows": [row("B1", [{"case_id": "TC-B1-0001", "param_group": "PG-own"}]),
                                                              row("B2", [{"case_id": "TC-B2-0001", "param_group": "PG-two"}]),
                                                              row("B3", [{"case_id": "TC-B3-0001", "param_group": "PG-one"}, {"case_id": "TC-B3-0002", "param_group": "PG-one"},
                                                                         {"case_id": "TC-B3-0003"}])]}


def test_the_cases_the_code_pastes_into_the_other_batches_are_named_by_batch(monkeypatch: Any) -> None:
    assert [(part["namespace"], [case["case_id"] for case in part["test_cases"]]) for part in carry.pasted_cases(_proved(monkeypatch), "B1")] == [
        ("B2", ["TC-B2-0001"]), ("B3", ["TC-B3-0001", "TC-B3-0002", "TC-B3-0003"])]


def test_the_file_of_ready_cases_names_the_groups_of_the_other_batches_once_each(monkeypatch: Any) -> None:
    parts = carry.pasted_cases(_proved(monkeypatch), "B1")
    view = carry.ready_view(_cut(), [], [], {"case": 2, "requirement": 2}, groups=carry.pasted_groups(parts))
    assert view["param_groups_elsewhere"] == ["PG-one", "PG-two"]


def test_the_file_of_ready_cases_without_groups_elsewhere_keeps_its_keys() -> None:
    assert "param_groups_elsewhere" not in carry.ready_view(_cut(), [], [], {"case": 2, "requirement": 2})


def _taken(name: str = "PG-one") -> list[dict[str, Any]]:
    return [{"namespace": "B3", "test_cases": [{"case_id": "TC-B3-0001", "param_group": name, "setup": [{"setup_id": "SETUP-X-01"}]}]}]


def _grouped(name: str, *, setup: str | None = None) -> dict[str, Any]:
    case = {"case_id": "TC-B1-0001", "param_group": name, **({"setup": [{"setup_id": setup}]} if setup else {})}
    return {"namespace": "B1", "test_cases": [case]}


def test_a_group_name_a_batch_the_code_answers_took_is_a_row_of_the_refusal() -> None:
    rows = batch_assembly._taken_groups(_grouped("PG-one"), [], _taken())
    assert [(path, "B3" in message) for path, message in rows] == [("/test_cases/0/param_group", True)]


def test_a_group_name_of_its_own_is_no_row() -> None:
    assert batch_assembly._taken_groups(_grouped("PG-mine"), [], _taken()) == []


def test_a_setup_id_a_batch_the_code_answers_took_is_a_row_of_the_refusal() -> None:
    rows = batch_assembly._taken_setups(_grouped("PG-mine", setup="SETUP-X-01"), _taken())
    assert [(path, "B3" in message) for path, message in rows] == [("/test_cases/0/setup/0/setup_id", True)]


def test_a_setup_id_of_its_own_is_no_row() -> None:
    assert batch_assembly._taken_setups(_grouped("PG-mine", setup="SETUP-B1-0001-01"), _taken()) == []


def test_the_answer_of_a_batch_is_refused_at_its_own_submit_for_a_group_the_code_pastes_elsewhere() -> None:
    header, context = batch_header(), context_receipt()
    plan = batch_plan(header, context)
    fragment = batch_fragment(plan, context, 0)
    fragment["test_cases"][0]["param_group"] = "PG-one"
    with pytest.raises(BatchAssemblyError) as caught:
        validate_fragment(fragment, plan, header, context, carried_cases=_taken())
    assert any(row["path"] == "/test_cases/0/param_group" and "B3" in row["message"] for row in caught.value.diagnostics)


def test_a_setup_id_the_code_pastes_elsewhere_is_a_row_of_the_refusal_at_the_submit_of_the_batch(monkeypatch: Any) -> None:
    seen: list[Any] = []

    def taken(fragment: dict[str, Any], carried: Any) -> list[tuple[str, str]]:
        seen.append(carried)
        return [("/test_cases/0/setup/0/setup_id", "SETUP-X-01: the setup id is already in batch B3")]

    monkeypatch.setattr(batch_assembly, "_taken_setups", taken)
    header, context = batch_header(), context_receipt()
    plan = batch_plan(header, context)
    with pytest.raises(BatchAssemblyError) as caught:
        validate_fragment(batch_fragment(plan, context, 0), plan, header, context, carried_cases=_taken())
    assert seen == [_taken()] and [row["code"] for row in caught.value.diagnostics if row["path"] == "/test_cases/0/setup/0/setup_id"] == ["BATCH_ID_CONFLICT"]


def test_the_names_the_code_pastes_are_part_of_what_the_answer_is_checked_against(monkeypatch: Any) -> None:
    monkeypatch.setattr(carry, "_mixed_entry", lambda *_args: {"fresh": [], "needs": [], "cases": []})
    monkeypatch.setattr(carry, "_cut_of", lambda *_args: ({**_cut(), "namespace": "B1"}, {"fragment": {}, "batch": {"namespace": "B1"}}, _proved(monkeypatch)))
    monkeypatch.setattr(carry, "pasted_operations", lambda *_args: [{"capability_id": "CAP-B3-find"}])
    checks = carry.paste_checked(Path("."), "a" * 32, {}, "BATCH-1", {"status": "COMPLETE"}).checks
    assert [item["capability_id"] for item in checks["carried_operations"]] == ["CAP-B3-find"] and [part["namespace"] for part in checks["carried_cases"]] == ["B2", "B3"]


# ---- N3: edits side by side ---------------------------------------------------------------------------------------------------------------

def _rows(source: dict[str, Any], *, edited: tuple[int, ...] = (), removed: tuple[int, ...] = ()) -> list[dict[str, Any]]:
    return [{**row, "text": row["text"] + " иначе"} if int(row["source_requirement_id"][5:]) in edited else row
            for row in source["source_requirements"] if int(row["source_requirement_id"][5:]) not in removed]


def test_an_edit_and_a_removal_side_by_side_are_not_summed_and_the_removal_is_said() -> None:
    plan = carry_plan(_cross(), _rows(_cross(), edited=(2,), removed=(3,)))
    assert "SREQ-0002" not in plan["fewer"] and plan["removed"] == []
    assert plan["removed_among"] == [{"count": 1, "of": [{"id": "SREQ-0002", "text": "б"}, {"id": "SREQ-0003", "text": "в"}]}]


def test_two_edits_side_by_side_are_counted_one_by_one() -> None:
    plan = carry_plan(_cross(), _rows(_cross(), edited=(2, 3)))
    assert (plan["fewer"]["SREQ-0002"], plan["fewer"]["SREQ-0003"]) == (2, 1) and "removed_among" not in plan  # TC-2 and TC-3 of the second, TC-4 of the third


def test_two_removals_side_by_side_are_both_removed() -> None:
    plan = carry_plan(_cross(), _rows(_cross(), removed=(2, 3)))
    assert [row["id"] for row in plan["removed"]] == ["SREQ-0002", "SREQ-0003"] and "removed_among" not in plan


def test_more_old_requirements_than_new_ones_say_how_many_are_gone_at_least() -> None:
    plan = carry_plan(_cross(), _rows(_cross(), edited=(2,), removed=(3, 4)))
    assert [row["count"] for row in plan["removed_among"]] == [2] and [row["id"] for row in plan["removed_among"][0]["of"]] == ["SREQ-0002", "SREQ-0003", "SREQ-0004"]


def test_a_removal_apart_from_an_edit_is_still_named_by_itself() -> None:
    plan = carry_plan(_cross(), _rows(_cross(), edited=(1,), removed=(4,)))
    assert [row["id"] for row in plan["removed"]] == ["SREQ-0004"] and plan["fewer"]["SREQ-0001"] == 2 and "removed_among" not in plan


def test_more_new_requirements_than_old_ones_are_not_counted() -> None:
    source = _cross()
    rows = _rows(source, edited=(2,))
    rows.insert(2, {**rows[1], "source_requirement_id": "SREQ-0009", "text": "ещё одно"})
    assert "SREQ-0002" not in carry_plan(source, rows)["fewer"]


def _found(**choice: Any) -> dict[str, Any]:
    return {"other_version": False, "source": {"run_id": "a" * 32, "attempt": {"attempt_id": "b" * 32}},
            "effective": {"digest": "sha256:" + "1" * 64, "document_digest": "sha256:" + "2" * 64, "reviewer_session_digest": "sha256:" + "3" * 64},
            "blocks_digest": "sha256:" + "4" * 64, "choice": {"affected": ["SREQ-0002"], "share": 0.4, **choice}}


AMONG = [{"count": 1, "of": [{"id": "SREQ-0002", "text": "б"}, {"id": "SREQ-0003", "text": "в"}]}]


def test_the_receipt_holds_the_removals_that_are_known_only_among_some() -> None:
    value = carry.carried_value(_found(removed_among=AMONG), {"digest": "sha256:" + "5" * 64, "batches": []}, [])
    assert value["removed_among"] == AMONG
    assert "removed_among" not in carry.carried_value(_found(), {"digest": "sha256:" + "5" * 64, "batches": []}, [])


def test_the_facts_for_the_reviewer_hold_the_removals_among_some(monkeypatch: Any) -> None:
    monkeypatch.setattr(carry, "_receipt_of", lambda *_args: {"batches": [], "affected": ["SREQ-0002"], "removed_among": AMONG})
    monkeypatch.setattr("tools.run_receipts.publication_in", lambda *_args: {"artifact_digest": "x"})
    assert carry.review_facts(Path("."), "A", {})["removed_among"] == AMONG


def test_the_reviewer_reads_how_many_are_gone_at_least_and_the_starts_of_the_texts() -> None:
    told = _told(render(_example(), carry={"cases": 61, "changed": ["SREQ-0002"], "removed_among": AMONG}), "CV_CARRIED_CHANGED")
    assert len(told) == 1 and "Удалено не меньше 1 из: «б», «в»." in told[0]


def test_the_report_says_how_many_are_gone_at_least_by_the_numbers_of_the_document() -> None:
    row = {"carried": 2, "cases": 3, "run_id": "a" * 32, "models": "m", "affected": ["SREQ-0002"], "anew": ["TC-B1-0002"], "anew_labels": ["ТК-2"], "changed": ["O02"],
           "removed_among": [{"count": 1, "of": ["O02", "O03"]}]}
    assert "- Написано заново: ТК-2 (1). Изменены требования: O02. В этом наборе нет не меньше 1 из: O02, O03 (удалены из документа или не записаны разметкой)." in run_report._repeat_lines({"carried_cases": row})


# ---- N5: the refusal of an operation names the input the batch has -----------------------------------------------------------------------------

def _two_batches() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    header, context = batch_header(), context_receipt()
    plan = batch_plan(header, context)
    return batch_fragment(plan, context, 0), plan, header, context, deepcopy(batch_fragment(plan, context, 0)["operation_capabilities"][0])


def test_the_refusal_of_an_operation_of_a_batch_without_a_file_of_ready_cases_names_the_input_it_has() -> None:
    fragment, plan, header, context, other = _two_batches()
    other["results"] = [{"name": "x", "semantic_type": {"kind": "json", "type": "integer"}}]
    with pytest.raises(BatchAssemblyError) as caught:
        batch_assembly._require_prior_capabilities(fragment, [{"operation_capabilities": [other]}], ready=False)
    assert "prior capabilities input" in str(caught.value) and "file of ready cases" not in str(caught.value)


def test_the_refusal_of_an_operation_of_a_mixed_batch_names_both_inputs() -> None:
    fragment, plan, header, context, other = _two_batches()
    other["results"] = [{"name": "x", "semantic_type": {"kind": "json", "type": "integer"}}]
    with pytest.raises(BatchAssemblyError) as caught:
        validate_fragment(fragment, plan, header, context, carried_operations=[other])
    assert "file of ready cases" in str(caught.value)


def test_a_setup_id_of_a_batch_accepted_before_is_refused_at_the_submit_of_the_batch(monkeypatch: Any) -> None:
    """The clash was seen only by the assembly at the last batch, where both answers are written already."""
    seen: list[Any] = []
    monkeypatch.setattr(batch_assembly, "_taken_setups", lambda _fragment, others: seen.extend(part["namespace"] for part in others) or [])
    header, context = batch_header(), context_receipt()
    plan = batch_plan(header, context)
    first = batch_fragment(plan, context, 0)
    validate_fragment(batch_fragment(plan, context, 1), plan, header, context, [first])
    assert seen == [first["namespace"]]
