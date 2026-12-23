"""The four sides of a verdict of the repair — the test, the application, the stand, not to be told by the requirements — and a line of the report for every group of the input."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import repair_circle as rc
from tools.run_report import _repair_lines
from tools.schema_engine import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "tc-to-autotest-repair-output.schema.json"
REQUIREMENT = "An owner is created with the answer 201."
NO_QUOTE = {"group": "G1", "case_id": "TC-1", "reason": "the stand answered for the access"}
QUOTED = {**NO_QUOTE, "quote": REQUIREMENT}


def _codes(verdict: dict) -> list[str]:
    document = {"groups": [{"group": "G1", "class": "setup", "cases": ["TC-1"]}]}
    return [row["code"] for row in rc.verdict_rows(document, [verdict], {"TC-1": [REQUIREMENT]})]


@pytest.mark.parametrize("side", ["stand", "unclear"])
def test_a_verdict_of_the_stand_or_unclear_needs_a_reason_and_no_quote(side: str) -> None:
    assert _codes({**NO_QUOTE, "side": side}) == []
    assert _codes({**NO_QUOTE, "side": side, "reason": " "}) == ["REPAIR_VERDICT_REASON"]


@pytest.mark.parametrize("side", ["stand", "unclear"])
def test_a_quote_given_with_the_stand_or_unclear_is_not_refused(side: str) -> None:
    assert _codes({**NO_QUOTE, "side": side, "quote": "words of no requirement"}) == []


@pytest.mark.parametrize("side", ["test", "application"])
def test_the_test_and_the_application_still_need_a_quote(side: str) -> None:
    assert _codes({**NO_QUOTE, "side": side}) == ["REPAIR_VERDICT_QUOTE"]
    assert _codes({**QUOTED, "side": side}) == []


@pytest.mark.parametrize("side, taken", [("test", True), ("application", True), ("stand", True), ("unclear", True), ("flaky", False)])
def test_the_schema_of_the_answer_takes_the_four_sides(side: str, taken: bool) -> None:
    answer = {"schema_version": "5.0.0", "stage": "tc-to-autotest-repair", "warnings": [],
              "artifacts": {"repair_input_digest": "sha256:" + "a" * 64, "files": [], "verdicts": [{**NO_QUOTE, "side": side}]}}

    assert Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).is_valid(answer) is taken


@pytest.mark.parametrize("side", ["application", "stand", "unclear"])
def test_a_group_that_is_not_the_tests_takes_no_change(side: str) -> None:
    groups = [{"cases": ["TC-1"], "tests": ["A.one"]}, {"cases": ["TC-2"], "tests": ["A.two"]}]
    verdicts = [{"group": "G1", "side": side}, {"group": "G2", "side": "test"}]

    assert rc.selected_after_verdicts(groups, verdicts, 2) == ["A.two"]
    assert rc.chosen_cases(groups, verdicts, 2) == frozenset({"TC-2"})


def test_the_note_of_an_answer_with_no_file_names_the_sides() -> None:
    note = rc.repair_note({"files": [], "verdicts": [{"group": "G1", "side": "stand"}, {"group": "G2", "side": "unclear"}, {"group": "G3", "side": "stand"}]})

    assert "стенд: 2" in note and "не определить: 1" in note and "приложение" not in note
    assert rc.repair_note({"files": [], "verdicts": [{"group": "G1", "side": "application"}]}) == rc.EMPTY_REPAIR_NOTE


def test_the_reviewer_reads_no_quote_where_the_verdict_has_none() -> None:
    document = {"groups": [{"group": "G1", "class": "setup", "count": 2}]}

    lines = "\n".join(rc.verdict_lines(document, {"G1": {**NO_QUOTE, "side": "unclear"}}))

    assert "по требованиям не определить" in lines and "цитата" not in lines and "None" not in lines


# --- the report ------------------------------------------------------------------------------------------------------------------------------

def _row(**over) -> dict:
    return {"group": "G1", "side": "application", "case_id": "TC-1", "quote": REQUIREMENT, "reason": "the requirement asks 201", "count": 77, "class": "setup", "answer_code": 403,
            "of": "requirement", "unchanged": True, "reviewer": None, **over}


def _report(*rows: dict, state: dict | None = None, closed: bool = True, **over) -> str:
    found = {"state": {"generator": "ответил", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": [], **(state or {})}, "verdicts": list(rows), "files": [],
             "shared": [], "self": None, **over}
    return "\n".join(_repair_lines({"repair": found, **({"quarantine": [{}]} if closed else {})}))  # a closed run has its findings; an open one has none yet


def _line(text: str, group: str) -> str:
    return next(line for line in text.split("\n") if f" {group} — " in line)


def test_the_block_of_the_verdicts_says_they_are_the_models_words() -> None:
    assert _report(_row()).split("\n")[0] == "> Разбор упавших (слова модели, не проверка):"


@pytest.mark.parametrize("side, said", [("application", "виновато приложение"), ("test", "виноват тест"), ("stand", "виноват стенд"), ("unclear", "по требованиям не определить")])
def test_every_group_has_a_line_with_its_side_and_reason(side: str, said: str) -> None:
    line = _line(_report(_row(side=side)), "G1")

    assert f"G1 — 77 тестов (ответ сервера 403), кейс TC-1: {said} — the requirement asks 201. Вторая модель: не проверяла" in line


def test_every_group_of_the_answer_has_its_line() -> None:
    text = _report(*[_row(group=f"G{number}", side="test", count=1) for number in range(1, 7)])

    assert all(_line(text, f"G{number}") for number in range(1, 7))


@pytest.mark.parametrize("heard, state, said", [({"agree": True, "reason": "ok"}, {}, "Вторая модель: согласна"),
                                                ({"agree": False, "reason": "another thing"}, {}, "Вторая модель: не согласна: another thing"),
                                                (None, {"reviewer": "спросили"}, "Вторая модель: ответа нет")])
def test_the_line_says_what_the_second_model_said(heard, state: dict, said: str) -> None:
    assert said in _line(_report(_row(reviewer=heard), state=state), "G1")


def test_a_review_in_the_same_session_is_not_called_a_second_model() -> None:
    text = _report(_row(reviewer={"agree": True, "reason": "ok"}), self=True)

    assert "Вторая модель" not in text and "в той же сессии (SELF): согласна" in _line(text, "G1")


def test_a_group_of_the_code_of_a_test_without_a_verdict_has_its_line() -> None:
    line = _line(_report(_row(), unjudged=[{"group": "G2", "count": 1, "cases": ["TC-2"]}]), "G2")

    assert "1 тест, кейс TC-2" in line and "ошибка в коде самого теста" in line


def test_the_failures_the_repair_does_not_judge_have_one_line() -> None:
    text = _report(_row(), rest={"check": 11, "project": 2}, omitted=4)

    assert "Остальные падения (проверка — 11, код проекта — 2, не вошли во вход починки — 4) разбор не судит: они в «Находках»." in text
    assert "Остальные падения" not in _report(_row())


def test_before_the_closing_the_findings_of_the_failures_not_judged_are_promised_not_named() -> None:
    text = _report(_row(), rest={"check": 11}, closed=False)

    assert "Остальные падения (проверка — 11) разбор не судит: они появятся в «Находках» после завершения прогона." in text


def test_the_words_of_the_model_are_one_line_with_no_invisible_signs_and_no_markup() -> None:
    text = _report(_row(reason="first\u202e line\n\n# <img src=x> second\u200b"))

    assert "\u202e" not in text and "\u200b" not in text
    assert "first line \\# \\<img src=x\\> second" in _line(text, "G1")


def test_a_long_reason_of_the_second_model_is_cut() -> None:
    line = _line(_report(_row(reviewer={"agree": False, "reason": "w" * 900})), "G1")

    assert "w" * 900 not in line and "…" in line


def test_the_block_is_closed_by_an_empty_quote_line_so_what_follows_is_not_part_of_the_list() -> None:
    lines = _report(_row(), files=["A.java"]).split("\n")

    assert lines[lines.index(next(line for line in lines if " G1 — " in line)) + 1] == ">"
