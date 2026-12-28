"""Answers under the head the package writes and under the questions of the file of questions copied into the file of answers: each goes to its own requirement, the words of the package are no
answer, and in doubt nothing is taken."""
from __future__ import annotations

from typing import Any

import pytest

from tools import scope_pause
from tools.pause_text import answer_head

DOC = "docs/x.md"
ANSWERS = "docs/otvety.md"


def _rows(document: str) -> list[dict[str, Any]]:
    return [{"source_requirement_id": f"SREQ-{at:04d}", "text": line, "provenance": [f"{DOC}:{at}"]} for at, line in enumerate(document.split("\n"), 1) if line and not line.startswith("#")]


def _head(document: str, at: int) -> str:
    lines = document.split("\n")
    return answer_head(DOC, at, lines[at - 1])


def _to(document: str, answers: str) -> list[str]:
    """The lines of *document* the answers of the file *answers* go to."""
    split = {DOC: document.split("\n"), ANSWERS: answers.split("\n")}
    lines = document.split("\n")
    return [lines[int(at) - 1] for _file, _first, _last, places in scope_pause.answers_of(_rows(document), split) for _path, at in sorted(places)]


NUMBERED = "# Т\n1. Статью создаёт вошедший пользователь.\n2. Статью удаляет только автор."
INSERTED = "# Т\n1. Статью создаёт вошедший пользователь.\n2. Статью меняет любой вошедший.\n3. Статью удаляет только автор."
PLAIN = "# Т\nСтатью создаёт вошедший пользователь.\nСтатью удаляет только автор."
MOVED = "# Т\nСтатью создаёт вошедший пользователь.\nЛента показывает двадцать статей.\nСтатью удаляет только автор."
TWINS = "# Т\nA01 Пользователь видит свои заказы и их состояния: новые.\nA02 Пользователь видит свои заказы и их состояния: старые."


def _said(document: str, answer: str) -> str:
    """What the person is told of the one *answer*, which the marking cites for every requirement of *document*."""
    rows = [{**row, "provenance": [*row["provenance"], f"{ANSWERS}:1"]} for row in _rows(document)]
    return scope_pause.answers_text(rows, {DOC: document, ANSWERS: answer}) or ""


def test_the_head_of_the_package_names_the_requirement_by_its_words_beside_its_number() -> None:
    assert _head(NUMBERED, 3) == "Ответ к 2 (docs/x.md, строка 3, «Статью удаляет только автор.»): "


@pytest.mark.parametrize(("asked", "at", "now", "goes"), [
    (NUMBERED, 3, NUMBERED, ["2. Статью удаляет только автор."]),
    (NUMBERED, 3, INSERTED, ["3. Статью удаляет только автор."]),
    (PLAIN, 3, MOVED, ["Статью удаляет только автор."]),
    (NUMBERED, 3, "# Т\n1. Статью создаёт вошедший пользователь.\n2. Статью меняет любой вошедший.", []),
    (PLAIN, 3, "# Т\nСтатью создаёт вошедший пользователь.\nСтатью удаляет любой вошедший.", []),
    ("# Т\nA01 Заказ платят картой.\nA01 Заказ отменяют.", 3, "# Т\nA01 Заказ платят картой.\nA01 Заказ отменяют.", ["A01 Заказ отменяют."]),
], ids=["nothing edited", "an item inserted, the numbers moved", "the line moved", "the requirement gone, its number on another", "the requirement rewritten", "one number on two requirements"])
def test_an_answer_goes_to_the_requirement_its_head_names_by_words(asked: str, at: int, now: str, goes: list[str]) -> None:
    assert _to(now, _head(asked, at) + "только автор") == goes


def test_two_requirements_that_begin_alike_take_an_answer_only_where_its_line_stands() -> None:
    head = _head(TWINS, 3)
    assert _to(TWINS, head + "да") == [TWINS.split("\n")[2]]
    moved = TWINS.replace("# Т\n", "# Т\nЛента показывает статьи.\n")
    assert _to(moved, head + "да") == []
    said = scope_pause.answers_text(_rows(moved), {DOC: moved, ANSWERS: head + "да"})
    assert scope_pause.WHOSE in (said or ""), said


def test_an_answer_whose_words_are_found_nowhere_says_the_document_was_edited() -> None:
    now = "# Т\n1. Статью создаёт вошедший пользователь.\n2. Статью меняет любой вошедший."
    said = scope_pause.answers_text(_rows(now), {DOC: now, ANSWERS: _head(NUMBERED, 3) + "только автор"})
    assert "Не засчитано: строка 1 «только автор» — требование «Статью удаляет только автор.» по этим словам не найдено: документ меняли, проверьте." in (said or ""), said


@pytest.mark.parametrize(("head", "named"), [
    ("Ответ к 2: ", "2 («Статью меняет любой вошедший.»)"),
    ("Ответ к 2 (docs/x.md, строка 3): ", "2 («Статью меняет любой вошедший.»)"),
    ("Ответ (docs/x.md, строка 4): ", "3 («Статью удаляет только автор.»)"),
], ids=["a number alone", "a number and a place", "a line alone"])
def test_an_answer_taken_is_named_by_the_number_and_the_first_words_of_its_requirement(head: str, named: str) -> None:
    """A head written by hand with a number alone is taken as before: the person sees what it went to, and so a slip."""
    assert f"Засчитано: {named} — «только автор»." in _said(INSERTED, head + "только автор")


def test_a_long_requirement_is_named_by_its_beginning_and_a_line_that_is_not_shown_by_none_of_its_words() -> None:
    long = "# Т\nЗаказ интернет-магазина для юридических лиц оплачивается в течение пяти дней."
    assert "Засчитано: строка 2 («Заказ интернет-магазина для юридических…») — «да»." in _said(long, "Ответ (docs/x.md, строка 2): да")
    secret = "Qw" + "erty" + "-9137x"
    said = _said(f'# Т\nA01 password = "{secret}"', "Ответ к A01: да")
    assert "Засчитано: A01 — «да»." in said and secret not in said, said


PATHS = "# Т\n`DELETE /api/articles/{slug}/comments/{id}` убирает комментарий.\n`DELETE /api/articles/{slug}/favorite` убирает отметку."


def test_the_words_of_a_head_do_not_stop_at_a_word_that_names_no_requirement() -> None:
    """A long path after the first word: cut at a blank, the words were «DELETE» alone and fitted every such line."""
    assert _head(PATHS, 2) == "Ответ (docs/x.md, строка 2, «DELETE /api/articles/{slug}/comments/{id»): "
    assert _to("# Т\n`DELETE /api/articles/{slug}/favorite` убирает отметку.", _head(PATHS, 2) + "да") == []
