"""Every line of a file of answers is one of three: of an answer to a requirement, told to the person as «не видно, на что отвечает», or one that answers nothing — a greeting, a signature, a
question written again, a heading or a head of a table with no value.  None drops out without a word: the headings are named in one line of their own."""
from __future__ import annotations

import re
import pytest

from tests.test_answers_file import ANSWERS
from tools import scope_pause

DOC = "R01. Срок хранения — TBD.\nR02. Отменяет TBD.\nR03. Скидка постоянным.\n"
ANSWER, TOLD, ASIDE = "A", "?", "-"  # the first sign of a row: what the line after it must be; «.» a line of no words


def _sorted(body: str) -> tuple[set[int], set[int], set[int]]:
    """``(lines of answers to a requirement, lines told, lines that answer nothing)`` of the file of answers *body*."""
    rows = [{"source_requirement_id": f"SREQ-{n}", "text": line, "provenance": [f"docs/a.md:{n}"]} for n, line in enumerate(DOC.splitlines(), 1)]
    split = {"docs/a.md": scope_pause.text_lines(DOC), ANSWERS: scope_pause.text_lines(body)}
    answered, told = set(), set()
    for (_path, at), read in scope_pause._answer_lines(split, scope_pause._marks_of(rows, split)).items():
        (answered if read.whose else told).update(read.lines(at))
    return answered, told, scope_pause.no_answers(split[ANSWERS])


AS_BEFORE = {
    "a number and the answer": ["A R01: 30 дней", "A R02: только автор"],
    "the head of the package": ["A Ответ к R01: 30 дней", "A Ответ к R02: только автор"],
    "the answer under a heading": ["A ## R01", ". ", "A 30 дней"],
    "a greeting and a signature apart": ["- Добрый день!", ". ", "A R01: 30 дней", ". ", "- С уважением,", "- Анна Смирнова"],
    "a question written again": ["- Сколько дней хранить заказ?", "A R01: 30 дней", ". ", "- Кто отменяет?", "A R02: только автор"],
    "a quoted question": ["- > Сколько дней хранить заказ?", "A R01: 30 дней"],
    "a quoted question and words of no number": ["? > Сколько дней хранить заказ?", "? 30 дней"],
    "an answer of two lines": ["A R01: 30 дней.", "A Для юрлиц 60 дней."],
    "a list under the answer": ["A R01: роли:", "A - админ", "A - автор"],
    "a table of answers": ["- | № | Ответ |", ". |---|---|", "A | R01 | 30 дней |", "A | R02 | только автор |"],
    "a title of the file": ["- # Ответы аналитика", ". ", "A R01: 30 дней"],
    "thanks at the end": ["A R01: 30 дней", "- Спасибо!"],
    "thanks to all": ["A R01: 30 дней", "- Спасибо всем"],
    "a name with initials and a date": ["A R01: 30 дней", "- Иванов И. И., 27.12.2026", "A R02: только автор"],
    "a surname and a date at the end": ["A R01: 30 дней", ". ", "- Иванов, 27.12.2026"],
    "two words and a date right under an answer": ["A R01: 30 дней", "- Анна Смирнова, 27.12.2026", "A R02: только автор"],
    "questions and answers with no line between": ["- Сколько дней?", "A R01: 30 дней", "- Кто отменяет?", "A R02: только автор"],
    "a counter question in the second line": ["A R01: 30 дней.", "A Для юрлиц срок 60 дней, это тоже учесть?", "A R02: только автор"],
    "the same under the head": ["A Ответ к R01: 30 дней.", "A Для юрлиц 60 дней, правильно понимаю?", "A Ответ к R02: только автор"],
    "a full name and a date right under the last answer": ["A R01: 30 дней", "- Анна Смирнова, 27 декабря 2026"],
    "a date that is a rule": ["A R01: 30 дней", "A Релиз, 15.01.2027", "A R02: только автор"],
    "no answer known": ["A R02: не знаю"],
    "a common rule apart": ["A R01: 30 дней", ". ", "? Везде при ошибке код 400."],
    "a numbered list of rules with no number of a requirement": ["? 1. Везде при ошибке код 400.", "? 2) Даты в UTC."],
    "numbered steps under an answer": ["A R01: порядок:", "A 1. проверить права", "A 2. удалить"],
    "the head of the package in a list": ["A 1. Ответ к R01: 30 дней", "A 2) Ответ к R02: только автор"],
}

NOW_TOLD_OR_KEPT = {
    "a statement before the question apart": ["A R01: 30 дней", ". ", "? Для юрлиц срок шестьдесят дней. Это тоже учесть?", "A R02: только автор"],
    "a signature of three lines": ["A R01: 30 дней", "- С уважением,", "- Анна Смирнова", "- Ведущий аналитик"],
    "who answered, right under the answer": ["A R01: 30 дней", "- Ответы: Анна Смирнова, аналитик, 27.12.2026"],
    "an answer after the regards": ["A R01: 30 дней", "- С уважением, Анна", "? Да", "A R02: только автор"],
    "one word under bare regards, answers below": ["A R01: 30 дней", "- С уважением,", "? Да", "A R02: только автор"],
    "a date that is a rule, the last line": ["A R01: 30 дней", "A Релиз, 15.01.2027"],
    "a surname and a date right under the last answer": ["A R01: 30 дней", "A Иванов, 27.12.2026"],
    "one word of thanks under an answer": ["A R01: 30 дней", "A Спасибо"],
    "thanks as the words of the answer": ["A R01: после оплаты пишем:", "A Спасибо всем"],
    "thanks under a head with no words": ["A R01:", "A Спасибо всем"],
    "a quoted word of thanks": ["A R01: 30 дней", ". ", "? «Спасибо»"],
    "a heading of its own": ["- ## Скидки", ". ", "A R01: 30 дней"],
    "a numbered heading": ["- ## 1. Оплата", "A R01: 30 дней"],
    "numbers of sections": ["- ## 2.3 Оплата", "A R01: 30 дней", "- ## Раздел 4", "A R02: только автор"],
    "a round with its date": ["- ## Круг 2, 28.12.2026", "A R02: только автор"],
    "a title with the run": ["- # Ответы аналитика от 27.12.2026, прогон 3f2a91", ". ", "A R01: 30 дней"],
    "a heading with a value": ["? ## Везде код 400", ". ", "A R01: 30 дней"],
    "a heading with days": ["? ## Срок 30 дней", ". ", "A R01: 30 дней"],
    "a head of a table of its own words": ["- | Тема | Решение |", ". |---|---|", "A | R01 | 30 дней |"],
    "a head of a table with a value": ["? | Срок | 30 дней |", ". |---|---|", "A | R01 | 30 дней |"],
    "a sign alone": ["A R01: 30 дней", ". ", "? +"],
    "a numbered list of answers": ["A 1. R01: 30 дней", "A 2. R02: только автор"],
    "the other sign of a numbered list": ["A 1) R01 — 30 дней", "A 2) **R02**: только автор"],
    "the words under a numbered number": ["A 1. R01:", "A Спасибо всем", "A 2. R02: только автор"],
    "a numbered question with the answer under it": ["A 1. R01: сколько дней хранить?", "A 30 дней"],
    "a number of another requirement in a list": ["A R01: 30 дней", "? 2. R09: 45 дней"],
}

NUMBERED = "1. Срок хранения — TBD.\n2. Отменяет TBD.\n"

@pytest.mark.parametrize("rows", [*AS_BEFORE.values(), *NOW_TOLD_OR_KEPT.values()], ids=[*AS_BEFORE, *NOW_TOLD_OR_KEPT])
def test_every_line_falls_into_one_of_three(rows: list[str]) -> None:
    body = "".join(row[2:] + "\n" for row in rows)
    answered, told, aside = _sorted(body)
    assert not (answered & told or answered & aside or told & aside), (answered, told, aside)
    worded = {at for at, row in enumerate(rows, 1) if row[0] != "."}
    assert answered | told | aside == worded
    assert {at: ANSWER if at in answered else TOLD if at in told else ASIDE for at in worded} == {at: rows[at - 1][0] for at in worded}


def _said(body: str) -> str:
    rows = [{"source_requirement_id": "SREQ-1", "text": "Срок", "provenance": ["docs/a.md:1", f"{ANSWERS}:{body.splitlines().index('R01: 30 дней.') + 1}"]}]
    return re.sub(r" \(«[^»]*»\)(?= —)", "", scope_pause.answers_text(rows, {"docs/a.md": DOC, ANSWERS: body}) or "")  # without the first words of the requirement


def test_the_headings_are_named_in_one_line_and_a_question_stays_in_its_answer() -> None:
    said = _said("# Ответы аналитика\n## Скидки\nR01: 30 дней.\nДля юрлиц 60 дней?\n\n## Оплата\n")
    assert said.split("\n")[1:-1] == ["Засчитано: R01 — «30 дней. Для юрлиц 60 дней?».", "Заголовки ответами не считаю: «Скидки», «Оплата»."], said


def test_a_heading_with_a_value_is_told_as_a_line_of_its_own() -> None:
    said = _said("## Везде код 400\n\nR01: 30 дней.\n")
    assert f"Не засчитано: строка 1 «## Везде код 400» — {scope_pause.WHOSE}." in said and "Заголовки" not in said, said


@pytest.mark.parametrize(("line", "how"), [("1. 30 дней", scope_pause.BARE_NUMBER), ("2. Отменяет: только автор", scope_pause.BARE_NUMBER), ("1. v1: вернуть 200", scope_pause.BARE_NUMBER)])
def test_where_the_document_numbers_so_the_number_of_a_list_is_the_number_of_the_requirement(line: str, how: str) -> None:
    rows = [{"source_requirement_id": f"SREQ-{n}", "text": text, "provenance": [f"docs/a.md:{n}"]} for n, text in enumerate(NUMBERED.splitlines(), 1)]
    split = {"docs/a.md": scope_pause.text_lines(NUMBERED), ANSWERS: scope_pause.text_lines(line + "\n")}
    assert [read.how for read in scope_pause._answer_lines(split, scope_pause._marks_of(rows, split)).values()] == [how]


ASKED = ["SREQ-1 вопрос (docs/a.md:1) — срок не назван — Сколько дней хранить заказ?"]


@pytest.mark.parametrize(("body", "named"), [
    ("Сколько дней хранить заказ?\nR01: 30 дней.\n", None),
    ("**Срок не назван.** Сколько дней хранить заказ?\nR01: 30 дней.\n", None),
    ("> Сколько дней хранить заказ?\n\nR01: 30 дней.\n", None),
    ("R01: 30 дней.\n\nА для юрлиц тоже 30?\nR02: только автор\n", "А для юрлиц тоже 30?"),
    ("Сколько дней хранить заказ?\nR01: 30 дней.\nДля юрлиц срок 60 дней, это тоже учесть?\nR02: только автор\n", "Для юрлиц срок 60 дней, это тоже учесть?"),
    ("R01: 30 дней.\n\nСколько дней хранить заказ?\nR02: только автор\n", "Сколько дней хранить заказ?"),
    ("Сколько дней хранить заказ? И для кого?\nR01: 30 дней.\n", "Сколько дней хранить заказ? И для кого?"),
], ids=["the question of the package", "with what is not named", "quoted", "a question back", "the second line of an answer", "the question of another requirement", "with words added"])
def test_only_the_question_the_package_asked_of_the_requirement_is_passed_over(body: str, named: str | None) -> None:
    rows = [{"source_requirement_id": f"SREQ-{n}", "text": line, "provenance": [f"docs/a.md:{n}"]} for n, line in enumerate(DOC.splitlines(), 1)]
    said = scope_pause.answers_text(rows, {"docs/a.md": DOC, ANSWERS: body}, ASKED) or ""
    assert [line for line in said.split("\n") if line.startswith("Вопросы ")] == ([f"Вопросы ответами не считаю: «{named}»."] if named else []), said


def test_a_numbered_heading_that_is_the_number_of_a_requirement_stands_over_its_answer() -> None:
    rows = [{"source_requirement_id": f"SREQ-{n}", "text": text, "provenance": [f"docs/a.md:{n}"]} for n, text in enumerate(NUMBERED.splitlines(), 1)]
    split = {"docs/a.md": scope_pause.text_lines(NUMBERED), ANSWERS: scope_pause.text_lines("## 1. Срок хранения\n30 дней\n")}
    reads = scope_pause._answer_lines(split, scope_pause._marks_of(rows, split))
    assert [(read.whose, read.how) for read in reads.values()] == [(("docs/a.md", "1"), scope_pause.HEARD)]
