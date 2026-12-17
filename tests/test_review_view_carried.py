"""v0.10, C16, steps 1 and 2: the reviewer of a repeat is told which carried cases call an operation whose line the edit changed (``CV_CARRIED_OPERATION``) —
the one softening of the carry the owner allowed, and only with this line — and which kind of case, which canonical requirement the generator of a mixed batch was
asked for and the set still lacks (``CV_CARRIED_KIND``): the bytes of the view of every other run stay."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.review_view import render

pytestmark = pytest.mark.contract

EXAMPLE = Path(__file__).resolve().parents[1] / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json"
OPERATION = "CAP-B1-search_all"


def _example() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _calling(document: dict, operation: str) -> list[str]:
    return [case["case_id"] for case in document["test_cases"]
            if any((holder.get("operation") or {}).get("capability_id") == operation for holder in (*case.get("setup", ()), *case["steps"]))]


def _hints(view: bytes) -> list[str]:
    text = view.decode("utf-8")
    return text.split("## Подсказки кода", 1)[1].split("\n## ", 1)[0].strip().splitlines()


def test_the_view_names_every_carried_case_that_calls_an_operation_whose_line_changed() -> None:
    document = _example()
    callers = _calling(document, OPERATION)
    assert len(callers) == 3
    assert (f"- CV_CARRIED_OPERATION: операция {OPERATION} описана по строке документа, которую правка изменила; её зовут перенесённые кейсы ({len(callers)}): "
            f"{', '.join(callers)}. Проверь, что они ещё верны: они перенесены как были.") in _hints(render(document, carried={OPERATION: callers}))


def test_a_view_with_no_operation_to_check_keeps_its_bytes() -> None:
    document = _example()
    assert render(document, carried={}) == render(document, carried=None) == render(document)


def test_the_line_stands_among_the_hints_and_adds_nothing_else() -> None:
    document = _example()
    plain, told = render(document), render(document, carried={OPERATION: _calling(document, OPERATION)})
    assert [row for row in told.decode().splitlines() if row not in plain.decode().splitlines()] == [row for row in _hints(told) if "CV_CARRIED_OPERATION" in row]


def test_more_than_sixty_cases_are_counted_and_cut() -> None:
    document = _example()
    ids = [case["case_id"] for case in document["test_cases"]]
    line = next(row for row in _hints(render(document, carried={"CAP-B1-mvc": ids})) if "CV_CARRIED_OPERATION" in row)
    assert "(64)" in line and line.endswith(", ".join(ids[:60]) + " и ещё 4. Проверь, что они ещё верны: они перенесены как были.")


def test_a_carried_case_the_document_no_longer_holds_is_not_named() -> None:
    document = _example()
    line = next(row for row in _hints(render(document, carried={OPERATION: [*_calling(document, OPERATION), "TC-GONE-1"]})) if "CV_CARRIED_OPERATION" in row)
    assert "TC-GONE-1" not in line and "(3)" in line


def test_an_operation_none_of_whose_cases_the_document_holds_has_no_line() -> None:
    document = _example()
    assert render(document, carried={OPERATION: ["TC-GONE-1"]}) == render(document)


def test_the_operations_are_named_in_the_order_of_their_ids() -> None:
    document = _example()
    first = document["test_cases"][0]["case_id"]
    told = [row for row in _hints(render(document, carried={"CAP-B1-search_all": [first], "CAP-B1-clock": [first]})) if "CV_CARRIED_OPERATION" in row]
    assert [row.split()[3] for row in told] == ["CAP-B1-clock", "CAP-B1-search_all"]


KIND = {"requirement": "SREQ-0001", "kind": "negative"}
CREQ = {"creq": "CREQ-B1-0009"}


def test_a_view_with_nothing_unmet_keeps_its_bytes() -> None:
    document = _example()
    assert render(document, unmet=[]) == render(document, unmet=()) == render(document)


def test_the_view_names_a_kind_the_generator_was_asked_for_and_did_not_write() -> None:
    told = [row for row in _hints(render(_example(), unmet=[KIND])) if "CV_CARRIED_KIND" in row]
    assert told == ["- CV_CARRIED_KIND: у требования SREQ-0001 в прошлом прогоне был кейс вида negative, а теперь его нет: генератору сказали, он не написал. Реши, нужен ли он."]


def test_the_view_names_a_canonical_requirement_no_case_is_left_for() -> None:
    told = [row for row in _hints(render(_example(), unmet=[CREQ])) if "CV_CARRIED_KIND" in row]
    assert told == ["- CV_CARRIED_KIND: у канонического требования CREQ-B1-0009 нет ни одного кейса: перенесённые его не проверяют, генератору сказали, он не написал. Реши, нужен ли он."]


def test_more_than_sixty_unmet_rows_are_counted_and_cut() -> None:
    told = [row for row in _hints(render(_example(), unmet=[{"creq": f"CREQ-B1-{number:04}"} for number in range(1, 65)])) if "CV_CARRIED_KIND" in row]
    assert len(told) == 61 and told[-1] == "- ещё 4 строк CV_CARRIED_KIND"
