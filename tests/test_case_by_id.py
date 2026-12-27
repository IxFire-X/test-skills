"""A case is known by its id.  The words «ТК-n «название»» and «ТК-n (вариант k)» are only said, never read back: the variants of a group share the number, so the number
read out of such words is the whole group."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tools import carry, case_selection, change_check, pult

CREATE = ("owners", "Create")
NUMBERS = {"A1": 1, "A2": 1, "B": 2, "F": 3}  # A1 and A2 are the variants of a group, «ТК-1»
NEWEST, OLDER = "a" * 32, "b" * 32


def _document() -> dict[str, Any]:
    names = ("Create", "Fax")
    return {"source_requirements": [{"source_requirement_id": f"S-{name}", "provenance": [f"openspec/specs/owners/spec.md:1 — capability=owners; ### Requirement: {name}"]} for name in names],
            "source_to_canonical_mappings": [{"source_requirement_id": f"S-{name}", "canonical_requirement_ids": [f"C-{name}"]} for name in names],
            "test_cases": [{"case_id": case_id, "title": f"Проверка {case_id}", "requirement_ids": ["C-Fax" if case_id == "F" else "C-Create"]} for case_id in NUMBERS]}


def _said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, choices: dict[str, Any], runs: tuple[str, ...] = (NEWEST,)) -> str:
    """The words of the check of a change of «Create»; *choices*: run id → the ids the person took out of its set, or what ``applied`` returns for a choice that does not apply."""
    document = _document()
    labels = pult.case_labels(document, NUMBERS)

    def applied(_project: Path, run: Path, _state: Any) -> dict[str, Any] | None:
        choice = choices.get(run.name)
        if choice is None or isinstance(choice, dict):
            return choice
        titles = {case["case_id"]: case["title"] for case in document["test_cases"]}
        return {"removed": list(choice), "dropped": [[labels[item], None] for item in choice], "titles": {labels[item]: titles[item] for item in choice}}

    monkeypatch.setattr(case_selection, "applied", applied)
    monkeypatch.setattr(carry, "_accepted_runs", lambda *_args: ((tmp_path / ".pilot-runs" / run, {}, "attempt", document, NUMBERS) for run in runs))
    return change_check.stale_cases(tmp_path, tmp_path, {CREATE}, set())["words"]


WHOLE = "ТК-1 «Проверка A1», ТК-2 «Проверка B» (2 из 3)"


@pytest.mark.parametrize("taken, expected", [
    pytest.param((), WHOLE, id="nothing taken out"),
    pytest.param(("B",), "ТК-1 «Проверка A1» (1 из 2)", id="a case taken out"),
    pytest.param(("F",), "ТК-1 «Проверка A1», ТК-2 «Проверка B» (2 из 2)", id="a case of another requirement"),
    pytest.param(("A1", "A2"), "ТК-2 «Проверка B» (1 из 2)", id="every variant"),
    pytest.param(("A1", "A2", "B"), "нет (0 из 1)", id="every case of the requirement"),
    pytest.param({"broken": "файл выбора изменён"}, WHOLE, id="a choice that does not apply"),
    pytest.param(("A1",), "ТК-1 «Проверка A2», ТК-2 «Проверка B» (2 из 3)", id="the first variant"),
    pytest.param(("A2",), WHOLE, id="the second variant"),
    pytest.param(("A1", "B"), "ТК-1 «Проверка A2» (1 из 2)", id="a variant and a case"),
])
def test_the_case_taken_out_goes_and_no_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, taken: Any, expected: str) -> None:
    assert _said(tmp_path, monkeypatch, {NEWEST: taken}) == f"{change_check.STALE_CASES}: {expected}."


def test_an_older_set_does_not_stand_in_for_cases_taken_out_of_a_newer_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = _said(tmp_path, monkeypatch, {NEWEST: ("A1", "A2", "B")}, runs=(NEWEST, OLDER))
    assert said == f"{change_check.STALE_CASES}: нет (0 из 1)."
