"""I5 (F6): a question of the marker that names a requirement by the mark of its document (``REQ-1``) reaches the page, and the report does not say there are no questions where one did not."""
from __future__ import annotations

from tests.test_pult_data import _document, FOUR, _facts, _requirement

GAP = {"kind": "gap", "number": "U01", "numbers": ["U01"], "source": "U01 сценарий (docs/api.md:4)", "topic": "нет канала", "blocks": "проверка входа", "ask": "как проверить вход?", "text": ""}
TEXTS = {"SREQ-1": "U01 Регистрация: логин не короче трёх знаков."}


def test_a_question_that_names_a_requirement_by_the_mark_of_its_document_is_asked_under_that_requirement() -> None:
    facts = _facts(document=_document(FOUR, texts=TEXTS), notes=[GAP])
    assert [row["ask"] for row in facts["data"]["requirements"] if row["ask"]] == [[{"what": "нет канала", "ask": "как проверить вход?"}]]
    assert facts["summary"]["questions"]["line"].startswith("Главные вопросы аналитику — по требованиям")


def test_a_question_that_names_no_requirement_is_said_where_the_report_would_say_there_are_none() -> None:
    facts = _facts(notes=[{**GAP, "number": "ZZ-9", "numbers": ["ZZ-9"]}])
    assert (facts["summary"]["loose"], facts["summary"]["questions"]["line"]) == (1, "Ещё 1 вопрос не привязан к требованиям: он в questions-for-analyst.md.")


def test_no_question_at_all_still_says_there_are_none() -> None:
    assert _facts()["summary"]["questions"]["line"] == "Вопросов аналитику по требованиям нет."


def test_a_mark_that_is_only_a_part_of_a_longer_word_names_no_requirement() -> None:
    facts = _facts(document=_document(FOUR, texts={"SREQ-1": "XU01-2 Регистрация."}), notes=[GAP])
    assert not [row for row in facts["data"]["requirements"] if row["ask"]] and facts["summary"]["loose"] == 1


def test_the_report_names_the_file_of_the_questions_once_where_the_line_names_it() -> None:
    from tools import run_report

    line = "Ещё 1 вопрос не привязан к требованиям: он в questions-for-analyst.md."
    lines = run_report._first_lines({"analyst_file": "questions-for-analyst.md", "page": {"facts": {"summary": {"questions": {"line": line, "top": []}}}}})
    assert lines[0] == line
