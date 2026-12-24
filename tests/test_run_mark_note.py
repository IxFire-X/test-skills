"""v0.11 (№ 144, 3 testers of 11): a case with ``<метка прогона>`` says nothing of what to put there — the file of the set says it once, at its start, only where the mark is in the set."""
from __future__ import annotations

import copy

from tests.helpers_canon import grouped
from tests.test_requirement_traceability import canonical_fixture
from tools.case_projections import render_html_preview, render_markdown, render_zephyr_csv

NOTE = "<метка прогона> — подставьте своё слово из 6 латинских букв, каждый раз новое: так данные разных прогонов не пересекутся."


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


def test_the_expected_result_of_a_group_says_its_value_is_the_one_of_the_table() -> None:  # № 144, r04, r09, r10: the name of the input parameter stood where a value was expected
    text = render_markdown(grouped()).payload.decode("utf-8")
    case = text.split("## ТК-1.", 1)[1].split("## ТК-2.", 1)[0]
    assert "Карточка показывает <значение из таблицы вариантов> PilotLifecycle" in case, case
    assert 'firstName="<имя>"' in case and "Параметр «имя»: кейс на каждую строку." in case, case  # the data keeps the name of the parameter the table is headed by
    assert "\ue000" not in text and "\ue001" not in text
