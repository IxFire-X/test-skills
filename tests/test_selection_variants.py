"""v0.11 В2: a variant of a group is a case to the person — taking one out takes out that one alone.  The rule «a group of one is no group» is a rule of the accepted document,
so only the copy the files are built from says it."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_canon import grouped
from tools import case_selection
from tools.case_projections import DEFAULT_PROFILE
from tools.publish_test_case_bundle import build_bundle


def _variants(document: dict) -> list[str]:
    return [case["case_id"] for case in document["test_cases"] if "param_group" in case]


def _published(root: Path, document: dict) -> case_selection.Published:
    return case_selection.Published(root.parent.parent, root, "attempt-1", {"attempts": [], "events": []}, document, {"csv_profile": DEFAULT_PROFILE}, root / "published" / "d.r1.zephyr-scale.csv")


def _records_of(document: dict, case_id: str) -> bytes:
    """The records of one case as the CSV of the set has them."""
    from tools.carry import new_only_csv

    return new_only_csv(document, [case_id], DEFAULT_PROFILE, None).split(b"\r\n", 1)[1]


@pytest.fixture
def set_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A choice of a set with no case of the person and none written anew: nothing of it is read from a journal."""
    from tools import orchestrate_test_case_revision as orchestrate

    monkeypatch.setattr(orchestrate, "dropped_rows", lambda *_args: [])
    monkeypatch.setattr(orchestrate, "restored_tail", lambda *_args: b"")
    monkeypatch.setattr(case_selection, "_new_there", lambda _published: [])


@pytest.mark.parametrize("names, taken", [(("Anna", "Boris"), (0,)), (("Anna", "Boris"), (1,)), (("Anna", "Boris", "Clara"), (0, 2))],
                         ids=["the first of two", "the second of two", "two of three"])
def test_the_csv_of_the_choice_is_the_whole_file_without_the_rows_of_the_taken_out(names: tuple[str, ...], taken: tuple[int, ...], set_alone: None) -> None:
    document = grouped(names)
    removed = [_variants(document)[at] for at in taken]
    data, _new, _rows = case_selection.derive(_published(Path("project/.pilot-runs/run"), document), removed)
    full = expected = build_bundle(document).csv_bytes
    for case_id in removed:
        expected = expected.replace(_records_of(document, case_id), b"", 1)
    assert data == expected and len(expected) < len(full)


def test_the_question_says_that_a_case_of_the_person_stays_as_it_was() -> None:
    document = grouped(("Anna", "Boris"))
    first = _variants(document)[0]
    said = case_selection._asked(_published(Path("project/.pilot-runs/run"), document), {first: "ТК-1"}, {first: None}, [], [(first, {"key": "PC-T1", "row": 2})])
    assert "Кейсы из вашего CSV останутся в файле прежним текстом: Key PC-T1 (строка 2)." in said, said
