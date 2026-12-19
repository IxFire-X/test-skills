"""I5: the line about the code names the requirements it counts, and the gaps of the marker are said as the questions left without an answer."""
from __future__ import annotations

from tests.test_pult_data import _facts, _pair
from tools import pult, run_report


def test_the_line_about_the_code_names_the_requirements_it_counts_by_their_numbers() -> None:
    facts = _facts(notes=[_pair("SREQ-1"), _pair("SREQ-2", topic="Вход")])
    assert facts["summary"]["code"]["line"] == "Код расходится с документом в 2 требованиях из 4 (U01, U02) — по чтению кода, автотесты не запускались."


def test_the_line_about_the_code_names_five_requirements_and_counts_the_rest() -> None:
    line = pult._code_line(15, list("1234567"), list("1234567"), [], "off", None, {}, 0, False, names=[f"№ {n}" for n in "1234567"])
    assert line == "Код расходится с документом в 7 требованиях из 15 (№ 1, № 2, № 3, № 4, № 5 и ещё 2) — по чтению кода, автотесты не запускались."


def test_the_line_about_the_code_keeps_its_words_where_no_names_are_given() -> None:
    assert pult._code_line(15, ["1"], ["1"], [], "off", None, {}, 0, False) == "Код расходится с документом в 1 требовании из 15 — по чтению кода, автотесты не запускались."


def test_the_gaps_of_the_marker_are_said_as_the_questions_left_without_an_answer() -> None:
    lines = run_report._scope_lines({"scope": {"gaps": 7, "answer": "продолжить как есть", "out_of_scope": []}})
    assert "- вопросов разметки без ответа: 7; ответ человека: продолжить как есть" in lines
