"""The values of a group stand by their places.  Each place where the variants differ has its own column and its own name, a place stays within one line, and where a place
cannot be cut out, the variants are shown case by case.  One place (the same value in many spots is one) is shown as before; a set built before keeps its bytes."""
from __future__ import annotations

import json

from tests.helpers_canon import grouped, variant_rows
from tools.case_projections import (DEFAULT_PROFILE as PROFILE, LINES_COUNTED, PRINTED_NOW, mark_matters, render_html_preview_validated, render_markdown_validated,
                                    render_zephyr_csv_validated, shown_groups)
from tools.review_view import render

NAMES = ("Anna", "Boris", "Clara")
MAILS = ("a7", "b8", "c9")  # the part of the e-mail that varies: what stands around it is the same


def _members(document: dict) -> list[dict]:
    return [case for case in document["test_cases"] if "param_group" in case]


def _data(document: dict, step: int, *texts: str) -> dict:
    """The test data of *step* of each variant; the literal inputs stay, so only the texts tell the places."""
    for case, text in zip(_members(document), texts):
        case["steps"][step]["test_data"] = text
    return document


def _expected(document: dict, step: int, *texts: str) -> dict:
    for case, text in zip(_members(document), texts):
        case["steps"][step]["expectations"][0]["text"] = text
    return document


def _named(*values: str) -> dict:
    """The group with *values* standing where the three names stood."""
    document = grouped()
    for case, name, value in zip(_members(document), NAMES, values):
        case.update(json.loads(json.dumps(case, ensure_ascii=False).replace(name, json.dumps(value, ensure_ascii=False)[1:-1])))
    return document


def _two_places() -> dict:
    """The name in the data of step 3 and, in the data of step 2, an e-mail that no input gives."""
    return _data(grouped(), 1, *(f"Email: {mail}@x.test" for mail in MAILS))


def _bodies(*terms: str) -> tuple[str, ...]:
    return tuple(f'{{\n  "name": "Плата {number}",\n  "currencyCode": "USD",\n  "chargeTimeType": "{term}"\n}}' for number, term in enumerate(terms, 33))


def _md(document: dict, mark: object = PRINTED_NOW) -> str:
    return render_markdown_validated(document, PROFILE, {"setup_shown": mark}).payload.decode("utf-8")


def _page(document: dict) -> str:
    return render_html_preview_validated(document, PROFILE, {"setup_shown": PRINTED_NOW}).payload.decode("utf-8")


def _view(document: dict) -> str:
    return render(document).decode("utf-8")


def _head(text: str) -> str:
    return text.split("**Варианты данных**")[1].split("\n| ", 1)[1].split("\n")[0]


def _cells(row: str) -> list[str]:
    return [cell.strip() for cell in row.strip("|").split("|")]


def _view_table(text: str) -> list[list[str]]:
    block = text.split("### PG-first-name")[1].split("\n### ")[0]
    return [_cells(line) for line in block.splitlines() if line.startswith("| ")]


# --- ordinary inputs: one place, as before -------------------------------------------------------------------------------------------

def test_one_place_is_one_column_under_the_name_of_the_parameter() -> None:
    text = _md(grouped())
    assert _head(text) == "№ | имя | Ожидаемый результат |"
    assert [_cells(row) for row in variant_rows(text)] == [["1", "Anna", "Anna"], ["2", "Boris", "Boris"], ["3", "Clara", "Clara"]]
    assert "<значение из таблицы вариантов>" in text and "значение 1" not in text


def test_the_same_value_in_two_steps_is_one_place() -> None:
    document = _data(grouped(), 1, *(f"Имя: {name}" for name in NAMES))
    assert [_cells(row)[1] for row in variant_rows(_md(document))] == list(NAMES)


def test_a_phrase_that_varies_within_its_line_is_one_place() -> None:
    rows = variant_rows(_md(_named("при выдаче", "при выдаче транша", "при активации счёта")))
    assert [_cells(row)[1] for row in rows] == ["выдаче", "выдаче транша", "активации счёта"]


def test_fragments_that_share_words_stay_one_place() -> None:
    names = ("https://example.com/std", "http://example.com/std", "mailto:owner@example.com")
    assert [_cells(row)[1] for row in variant_rows(_md(_named(*names)))] == list(names)


def test_an_empty_variant_of_one_place_says_so() -> None:
    assert [_cells(row)[1] for row in variant_rows(_md(grouped(("Anna", "", "Clara"))))] == ["Anna", "(пусто)", "Clara"]


def test_a_title_that_differs_stands_in_its_own_column() -> None:
    document = grouped()
    _members(document)[1]["title"] += " (Boris)"
    assert _head(_md(document)) == "№ | имя | Ожидаемый результат | Вариант |"


def test_one_value_in_two_inputs_of_a_step_is_still_shown_case_by_case() -> None:
    document = grouped()
    for case in _members(document):
        params = next(item["source"]["value"] for item in case["steps"][2]["inputs"] if item["target"]["name"] == "params")
        params["address"] = params["firstName"]
    assert shown_groups(document, PRINTED_NOW) == [] and "**Варианты данных**" not in _md(document)


def test_the_files_of_a_set_built_before_keep_the_joined_cell() -> None:
    text = _md(_two_places(), LINES_COUNTED)
    assert _head(text) == "№ | имя |"
    assert [_cells(row)[1] for row in variant_rows(text)] == [f"{mail}; {name}" for mail, name in zip(MAILS, NAMES)]


def test_lines_of_a_set_built_before_stay_in_one_cell() -> None:
    document = _data(grouped(), 1, *_bodies("при выдаче", "с каждого взноса", "к сроку"))
    assert "<br>" in variant_rows(_md(document, LINES_COUNTED))[0]


def test_the_file_of_zephyr_has_the_own_values_of_each_case() -> None:
    lines = render_zephyr_csv_validated(_two_places(), PROFILE, setup_shown=PRINTED_NOW).payload.decode("utf-8-sig")
    assert all(f"Email: {mail}@x.test" in lines for mail in MAILS) and "значение 1" not in lines


def test_the_view_of_the_reviewer_keeps_one_column_for_one_place() -> None:
    table = _view_table(_view(grouped()))
    assert table[0][1] == "имя" and [row[1] for row in table[1:]] == list(NAMES)


# --- two places and more -------------------------------------------------------------------------------------------------------------

def test_two_places_in_two_steps_have_two_columns_with_their_own_names() -> None:
    text = _md(_two_places())
    assert _head(text) == "№ | значение 1 | значение 2 | Ожидаемый результат |"
    assert [_cells(row)[1:4] for row in variant_rows(text)] == [[mail, name, name] for mail, name in zip(MAILS, NAMES)]
    assert "Email: <значение 1>@x.test" in text and 'firstName="<значение 2>"' in text and "; " not in "".join(variant_rows(text))


def test_two_places_of_the_page_have_two_columns() -> None:
    page = _page(_two_places())
    table = page[page.index("Варианты данных"):]
    table = table[:table.index("</table>")]
    assert "<th>значение 1</th><th>значение 2</th>" in table and "Anna; " not in table and "&lt;значение 2&gt;" in page


def test_two_places_in_two_lines_of_one_field_keep_the_other_lines() -> None:
    document = _data(grouped(("Anna", "Anna", "Anna")), 1, *_bodies("при выдаче", "с каждого взноса", "к сроку"))
    text = _md(document)
    assert _head(text) == "№ | значение 1 | значение 2 |"
    assert [_cells(row)[1:] for row in variant_rows(text)] == [["33", "при выдаче"], ["34", "с каждого взноса"], ["35", "к сроку"]]
    assert '"currencyCode": "USD"' in text and '"name": "Плата <значение 1>"' in text and "<br>" not in text.split("**Варианты данных**")[1]


def test_the_same_value_on_two_lines_of_a_field_is_one_column() -> None:
    document = _data(grouped(), 1, *(f"Имя: {name}\nФамилия: {name}" for name in NAMES))
    text = _md(document)
    assert [_cells(row)[1] for row in variant_rows(text)] == list(NAMES) and "Фамилия: <имя>" in text


def test_variants_whose_lines_differ_in_number_are_shown_case_by_case() -> None:
    document = _data(grouped(), 1, "Email: a7@x.test", "Email: b8@x.test\nГород: Madison", "Email: c9@x.test")
    assert shown_groups(document, PRINTED_NOW) == []
    assert "**Варианты данных**" not in _md(document) and "Город: Madison" in _md(document)


def test_the_address_of_a_step_names_the_place_of_its_value() -> None:
    document = _two_places()
    for case, name in zip(_members(document), NAMES):
        step = case["steps"][2]
        step["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/owners", "base_url_source": {"kind": "environment", "name": "URL", "provenance": ["t"]}}
        step["inputs"] = [{"input_id": f"{case['case_id']}-q", "display_order": 1, "target": {"location": "query", "name": "firstName", "sensitive": False},
                           "source": {"kind": "literal", "value": name}, "semantic_type": {"kind": "json", "type": "string"}}]
    assert "firstName=<значение 2>" in _md(document) and "<имя>" not in _md(document).split("**Варианты данных**")[0]


def test_two_expected_places_have_two_columns() -> None:
    document = _expected(_expected(grouped(), 0, "Ответ A.", "Ответ B.", "Ответ C."), 4, "Итог 1.", "Итог 2.", "Итог 3.")
    _expected(document, 3, *["Карточка открыта."] * 3)  # else the name sent is a third expected place
    head = _cells(_head(_md(document)))
    assert head[-2:] == ["Ожидаемый результат 1", "Ожидаемый результат 2"]
    assert [_cells(row)[-2:] for row in variant_rows(_md(document))] == [["A", "1"], ["B", "2"], ["C", "3"]]


def test_the_view_of_the_reviewer_has_a_column_for_each_place() -> None:
    table = _view_table(_view(_two_places()))
    assert table[0][1:3] == ["значение 1", "значение 2"]
    assert [row[1:3] for row in table[1:]] == [[mail, name] for mail, name in zip(MAILS, NAMES)]


def test_the_view_of_the_reviewer_shows_case_by_case_where_lines_differ_in_number() -> None:
    document = _data(grouped(), 1, "Email: a7@x.test", "Email: b8@x.test\nГород: Madison", "Email: c9@x.test")
    view = _view(document)
    assert "### PG-first-name" not in view and all(f"### {case['case_id']} " in view for case in _members(document))


def test_the_rule_of_a_set_matters_where_only_today_shows_case_by_case() -> None:
    document = _data(grouped(), 1, "Email: a7@x.test", "Email: b8@x.test\nГород: Madison", "Email: c9@x.test")
    assert len(shown_groups(document, LINES_COUNTED)) == 1 and mark_matters(document)
