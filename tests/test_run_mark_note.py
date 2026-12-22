"""v0.11 (№ 144, 3 testers of 11): a case with ``<метка прогона>`` says nothing of what to put there — the file of the set says it once, at its start, only where the mark is in the set."""
from __future__ import annotations

import copy

from tests.test_requirement_traceability import canonical_fixture
from tools.case_projections import render_html_preview, render_markdown, render_zephyr_csv

NOTE = "<метка прогона> — подставьте любое своё слово или дату: так данные разных прогонов не пересекутся."


def _marked() -> dict:
    document = copy.deepcopy(canonical_fixture())
    document["test_cases"][0]["title"] = "Карточка товара <метка прогона>"
    return document


def _md(document: dict) -> str:
    return render_markdown(document).payload.decode("utf-8")


def test_the_set_with_the_mark_says_once_what_to_put_there_before_its_cases() -> None:
    text = _md(_marked())
    assert text.count(NOTE) == 1 and text.index(NOTE) < text.index("## ТК-1."), text[:600]


def test_a_set_without_the_mark_says_nothing_of_it() -> None:
    assert NOTE not in _md(canonical_fixture())


def test_the_csv_and_the_page_of_the_set_are_as_before() -> None:
    document = _marked()
    assert NOTE not in render_zephyr_csv(document).payload.decode("utf-8-sig")
    assert NOTE not in render_html_preview(document).payload.decode("utf-8")  # the receipt of the set holds these bytes: a review opened by the version before must still end
