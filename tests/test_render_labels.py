"""The texts of the case files the user approved on 02.12 (texts-approval-20261202 p. 10–17), word for word: the head of the set, the table of the set,
the section of coverage, the label of the data of a step, the line of the variants of a group."""
from __future__ import annotations

import json

from tests.test_param_groups import EXAMPLE, grouped
from tools.test_case_projections import _data_label, render_html_preview, render_markdown


def _example() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _md(document: dict) -> str:
    return render_markdown(document).payload.decode("utf-8")


def _html(document: dict) -> str:
    return render_html_preview(document).payload.decode("utf-8")


def test_the_head_of_a_case_has_the_priority_and_no_requirements() -> None:
    assert "\n\n**Приоритет:** High.\n\n" in _md(_example()) and "<p><strong>Приоритет:</strong> High.</p>" in _html(_example())


def test_the_table_of_the_set_has_the_technique_when_some_case_has_one() -> None:
    document = _example()
    assert "| № | Название | Папка | Приоритет |" in _md(document)
    document["test_cases"][0]["technique"] = "BVA"
    text, page = _md(document), _html(document)
    assert "| № | Название | Папка | Техника | Приоритет |" in text and "<th>Техника</th>" in page and "Техника: " not in text + page
    assert "| Граничные значения | High |" in text


def test_the_end_of_the_file_has_the_section_of_the_coverage_of_requirements() -> None:
    document = _example()
    text, page = _md(document), _html(document)
    assert "\n## Покрытие требований\n\n| Требование | Кейсы |\n|---|---|\n| docs/portable-owner-lifecycle-requirements.md#L0004-L0004 — «" in text
    assert text.rstrip().endswith("| ТК-64 |") and "<h2>Покрытие требований</h2>" in page and "<th>Требование</th><th>Кейсы</th>" in page


def test_the_head_of_the_set_counts_its_cases_once() -> None:
    document = _example()
    assert f"**Кейсов:** {len(document['test_cases'])}\n" in _md(document) and f"<strong>Кейсов:</strong> {len(document['test_cases'])}</p>" in _html(document)


def test_a_group_folded_into_one_section_is_said_in_the_count() -> None:
    document = grouped()
    said = "Параметрический раздел показан одним: ТК-1 (в файле для Zephyr он развёрнут на 3 кейса)"
    assert f"**Кейсов:** {len(document['test_cases'])}. {said}\n" in _md(document)
    assert f"<strong>Кейсов:</strong> {len(document['test_cases'])}. {said}</p>" in _html(document)


def test_the_data_of_a_step_is_labelled_by_what_it_is() -> None:
    document = _example()
    assert "**Данные**" in _md(document) and "**Тестовые данные / запрос**" in _md(document)
    request = {"operation": {"kind": "http"}, "inputs": []}
    assert _data_label([request]) == "Тестовые данные / запрос" and _data_label([{"operation": None, "inputs": []}]) == "Данные"


def test_the_line_of_the_variants_of_a_group_names_the_parameter_only() -> None:
    text, page = _md(grouped()), _html(grouped())
    assert "Параметр «имя»: кейс на каждую строку." in text and "Параметр «имя»: кейс на каждую строку." in page and "Группа " not in text.split("**Варианты данных**")[1].split("\n---\n")[0]
