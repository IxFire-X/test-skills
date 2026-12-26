"""q3d: a requirement the document marks as having no expected result gets no case — and keeps its question for the analyst."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_requirement_labels as labels
from tests.test_openspec_selection import _scan
from tests.test_requirement_labels import DOC, _marker, _project
from tests.test_scope_pause import _published_plan_of, _record, _submit_plan
from tests.test_sections import _plan
from tests.test_unclear_questions import FIRST, _marked_run
from tools import scope_pause
from tools.run_report import write_report

TBD = "REQ-1 Размер страницы — TBD."
DETAIL = "REQ-1 Отказ даёт 400. Неподтверждённое условие: код отказа не описан."
ROWS = [{"source_requirement_id": "SREQ-1", "text": TBD}, {"source_requirement_id": "SREQ-2", "text": "Оплата картой."}]


def test_a_requirement_marked_unset_is_left_out_of_the_plan_and_keeps_its_question(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    _record(root, attempt_id, excluded=[], reason=None, proceed=True)  # the pause of a requirement the code cuts: the human lets it go on
    assert _submit_plan(capsys, root)[0] == 0
    plan = _published_plan_of(root, attempt_id)
    assert plan["out_of_scope"] == [{"source_requirement_id": FIRST, "reason": scope_pause.UNCLEAR_REASON}]
    assert FIRST not in [item for batch in plan["batches"] for item in batch["owned_source_requirement_ids"]]
    assert [(row["source_requirement_id"], row.get("no_case")) for row in scope_pause.unclear_rows(root, attempt_id)] == [(FIRST, True)]


def test_a_mark_of_a_detail_of_a_set_behaviour_keeps_the_case(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, DETAIL)
    assert _submit_plan(capsys, root)[0] == 0
    assert "out_of_scope" not in _published_plan_of(root, attempt_id)


def test_a_requirement_with_the_verb_to_refine_keeps_its_case() -> None:
    assert scope_pause.cut_rows([dict(ROWS[0], text="REQ-1 Пользователь может уточнить поиск фильтрами."), ROWS[1]], set()) == []


def test_two_requirements_that_cannot_both_hold_are_cut_when_each_text_says_it_needs_clarifying() -> None:
    rows = [dict(ROWS[0], text="REQ-1 На странице 5 владельцев (требует уточнения)."), dict(ROWS[0], source_requirement_id="SREQ-3", text="REQ-3 На странице 10 владельцев (требует уточнения)."), ROWS[1]]
    assert [row["source_requirement_id"] for row in scope_pause.cut_rows(rows, set())] == ["SREQ-1", "SREQ-3"]


def test_a_requirement_with_a_case_of_the_human_is_not_cut() -> None:
    assert scope_pause.cut_rows(ROWS, set(), {"cases": [{"source_requirement_ids": ["SREQ-1"]}]}) == []


def test_a_document_marked_unset_in_every_requirement_is_not_cut() -> None:
    assert scope_pause.cut_rows([dict(row, text=TBD) for row in ROWS], set()) == []


def test_the_report_says_in_one_line_how_many_requirements_have_no_case_and_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    _record(root, attempt_id, excluded=[], reason=None, proceed=True)
    assert _submit_plan(capsys, root)[0] == 0
    write_report(root.parent.parent, root.name)
    line = f"- без кейса: 1 требование ({FIRST}) — ожидаемый результат не задан; строка документа не прочитана у {FIRST}; вопросы аналитику — questions-for-analyst.md"
    assert line + "\n" in (root / "report.md").read_text(encoding="utf-8")  # the end of the line: nothing about a run that did not stop follows
    assert json.loads((root / "report.json").read_text(encoding="utf-8"))["unconfirmed"]["without_case"] == [FIRST]


def test_a_mark_the_marker_worded_away_is_found_in_the_line_of_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scan = _scan(_project(tmp_path, "1.1.1. Оплата картой.\n2.1.1. Размер страницы — TBD.\n"), monkeypatch, [DOC])
    assert _marker(tmp_path / "project", scan, 2, capsys)[0] == 0  # the rows say «Требование 2» without the mark
    _record(Path(scan["run_root"]), scan["attempt_id"], excluded=[], reason=None, proceed=True)
    assert _plan(scan, capsys)[0] == 0
    plan = _published_plan_of(Path(scan["run_root"]), scan["attempt_id"])
    assert plan["out_of_scope"] == [{"source_requirement_id": "SREQ-0002", "reason": scope_pause.UNCLEAR_REASON}]


def test_a_marked_line_two_requirements_were_taken_from_holds_both_where_the_marker_asked_about_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    row = {"display_order": 1, "text": "Требование", "provenance": [f"{labels.DOC}:1"]}
    monkeypatch.setattr(labels, "_rows", lambda _count: [dict(row, source_requirement_id="SREQ-0001"), dict(row, source_requirement_id="SREQ-0002", display_order=2, provenance=[f"{labels.DOC}:2"]),
                                                          dict(row, source_requirement_id="SREQ-0003", display_order=3, provenance=[f"{labels.DOC}:2"])])
    scan = _scan(labels._project(tmp_path, "1.1.1. Оплата картой.\n2.1.1. Размер страницы — TBD. 2.1.2. Ответ на ошибку — 400.\n"), monkeypatch, [labels.DOC])
    assert labels._marker(tmp_path / "project", scan, 3, capsys)[0] == 0
    assert _plan(scan, capsys)[0] != 0  # the person is asked first
    _record(Path(scan["run_root"]), scan["attempt_id"], excluded=[], reason=None, proceed=True)
    assert _plan(scan, capsys)[0] == 0
    assert [row["source_requirement_id"] for row in _published_plan_of(Path(scan["run_root"]), scan["attempt_id"])["out_of_scope"]] == ["SREQ-0002", "SREQ-0003"]


@pytest.mark.parametrize("text", ["Платёж не требует уточнения адреса.", "Открытых вопросов нет.", "Нет открытого вопроса по оплате.", "Карточка без открытых вопросов.",
                                  "Открытые вопросы закрыты, сумма берётся из счёта."])
def test_a_denial_of_the_mark_does_not_cut_the_requirement(text: str) -> None:
    assert scope_pause.cut_rows([dict(ROWS[0], text=text), ROWS[1]], set()) == []


@pytest.mark.parametrize("text", ["Нет ответа на открытый вопрос.", "Открытый вопрос не закрыт.", "Открытый вопрос закрытия смены.", "Открытый вопрос нет ответа от заказчика."])
def test_a_denial_that_is_no_denial_of_the_mark_still_cuts_the_requirement(text: str) -> None:
    assert [row["source_requirement_id"] for row in scope_pause.cut_rows([dict(ROWS[0], text=text), ROWS[1]], set())] == ["SREQ-1"]
