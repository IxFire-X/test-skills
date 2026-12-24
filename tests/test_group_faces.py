"""A parameter group is one section only where its cases read the same: the section prints the preconditions, the priority and the folder of its first case for all of them.  An imported case
(``--cases``) keeps its own, so a group of two such cases with different ones is shown case by case; the canonical keeps the group."""
from __future__ import annotations

import pytest

from tests.helpers_canon import grouped
from tools.canonical_document import validate_canonical_document
from tools.case_projections import DEFAULT_PROFILE as PROFILE, render_html_preview_validated, render_markdown_validated, shown_groups
from tools.review_view import render

OWN = "У владельца есть питомец с открытым визитом."


def _members(document: dict) -> list[dict]:
    return [case for case in document["test_cases"] if "param_group" in case]


def _imported() -> dict:
    document = grouped()
    for number, case in enumerate(_members(document), 1):
        case["management"]["external_keys"] = {"zephyr_scale": f"PC-T{number}"}
    return document


def _lines_of_a_slot_alone(document: dict) -> list[str]:
    """A view that compared the cases line by line across different numbers of lines writes a bare «<имя>» where a step was."""
    return [line for line in render(document).decode("utf-8").splitlines() if line.strip(" .") == "<имя>"]


def _preconditions(case: dict) -> None:
    case["preconditions"] = [OWN]


def _priority(case: dict) -> None:
    case["priority"] = "CRITICAL" if case["priority"] != "CRITICAL" else "LOW"


def _folder(case: dict) -> None:
    case["management"]["folder"] = "/Регресс/Владельцы"


@pytest.mark.parametrize("change", [_preconditions, _priority, _folder], ids=["preconditions", "priority", "folder"])
def test_cases_that_differ_in_what_a_section_prints_are_shown_one_by_one(change) -> None:
    document = _imported()
    change(_members(document)[1])
    assert validate_canonical_document(document) == [] and shown_groups(document, True) == []
    assert len(shown_groups(document)) == 1  # a set of v0.10 keeps its sections: the numbers «ТК-n» are those of its files


def test_the_precondition_of_a_second_case_is_in_the_files_the_tester_reads() -> None:
    document = _imported()
    _preconditions(_members(document)[1])
    for render in (render_markdown_validated, render_html_preview_validated):
        assert OWN in render(document, PROFILE, {"setup_shown": 3}).payload.decode("utf-8")


def test_the_reviewer_reads_the_steps_of_cases_with_different_numbers_of_preconditions() -> None:
    document = _imported()
    first, second = _members(document)[:2]
    first["preconditions"], second["preconditions"] = [], [OWN, "Визит не оплачен.", "Владелец вошёл."]
    assert not _lines_of_a_slot_alone(document)


def test_imported_cases_that_read_the_same_stay_one_section() -> None:
    assert len(shown_groups(_imported(), True)) == 1 and not _lines_of_a_slot_alone(_imported())
