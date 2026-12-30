"""The values of a group stand by their places.  Each place where the variants differ has its own column and its own name, a place stays within one line, and where a place
cannot be cut out, the variants are shown case by case.  One place (the same value in many spots is one) is shown as before; a set built before keeps its bytes and its numbers.
The sums of the sets built before are those of the files of the build before this rule."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import grouped, variant_rows
from tools.case_projections import (DEFAULT_PROFILE as PROFILE, LINES_COUNTED, PARTS_SHOWN, PRINTED_NOW, mark_matters, render_html_preview_validated, render_markdown_validated,
                                    render_zephyr_csv_validated, section_labels, shown_groups)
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


def _mixed() -> dict:
    """Two places of values, two of expected results of their own and one expected result that is a value sent (step 4 of the example)."""
    return _expected(_expected(_two_places(), 0, "Ответ A.", "Ответ B.", "Ответ C."), 4, "Итог 1.", "Итог 2.", "Итог 3.")


def _lines() -> dict:
    return _data(grouped(("Anna", "Anna", "Anna")), 1, *_bodies("при выдаче", "с каждого взноса", "к сроку"))


def _uncut() -> dict:
    """The variants differ in the number of their lines: today's rule cannot cut them apart."""
    return _data(grouped(), 1, "Email: a7@x.test", "Email: b8@x.test\nГород: Madison", "Email: c9@x.test")


def _address() -> dict:
    document = _two_places()
    for case, name in zip(_members(document), NAMES):
        step = case["steps"][2]
        step["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/owners", "base_url_source": {"kind": "environment", "name": "URL", "provenance": ["t"]}}
        step["inputs"] = [{"input_id": f"INPUT-{case['case_id']}-q", "display_order": 1, "target": {"location": "query", "name": "firstName", "sensitive": False},
                           "source": {"kind": "literal", "value": name}, "semantic_type": {"kind": "json", "type": "string"}}]
    return document


DOCUMENTS = {"one": grouped, "two": _two_places, "mixed": _mixed, "lines": _lines, "uncut": _uncut, "address": _address}


def _sum(*blobs: bytes) -> str:
    return hashlib.sha256(b"\0".join(blobs)).hexdigest()[:12]


def _files(document: dict, mark: object) -> str:
    """The sum of the .md and the .html of *document* in a set of *mark*."""
    extras = {"setup_shown": mark}
    return _sum(render_markdown_validated(document, PROFILE, extras).payload, render_html_preview_validated(document, PROFILE, extras).payload)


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
    names = ("https://example.com/std", "ftp://example.com/std", "mailto:owner@example.com")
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


@pytest.mark.parametrize("name, printed", [("one", "952f169a99ab"), ("two", "c958592afa99"), ("mixed", "8df13a9786f8"), ("lines", "105580b18d96"), ("uncut", "5db594269549"),
                                           ("address", "c1b2ae538239")])
def test_a_set_of_the_former_mark_keeps_the_bytes_of_its_files(name: str, printed: str) -> None:
    assert _files(DOCUMENTS[name](), PARTS_SHOWN) == printed


@pytest.mark.parametrize("name, seen", [("one", "d2f088801281"), ("two", "3fbe65287e59"), ("mixed", "8ba9eb85f176"), ("lines", "3890b664cee9"), ("uncut", "eddf83d1fb52")])
def test_the_view_of_a_set_of_the_former_mark_keeps_its_bytes(name: str, seen: str) -> None:
    assert _sum(render(DOCUMENTS[name](), mark=PARTS_SHOWN)) == seen


@pytest.mark.parametrize("mark, mixed, uncut", [(False, "480eaab63121", "f07de9858894"), *((mark, "d14c180b6776", "5eaf93297752") for mark in (True, 2, 3, 4))])
def test_a_set_of_an_older_mark_keeps_the_bytes_of_its_files(mark: object, mixed: str, uncut: str) -> None:
    assert (_files(_mixed(), mark), _files(_uncut(), mark)) == (mixed, uncut)


@pytest.mark.parametrize("name", ["one", "two", "mixed", "uncut"])
def test_a_set_of_the_former_mark_keeps_its_numbers(name: str) -> None:
    document = DOCUMENTS[name]()
    assert section_labels(document, PARTS_SHOWN) == section_labels(document, LINES_COUNTED)  # «select --drop N» reads these


def test_a_set_built_today_has_a_mark_of_its_own() -> None:
    assert PRINTED_NOW == PARTS_SHOWN + 1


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
    assert _head(text) == "№ | значение 1 | значение 2 |"  # the value expected back has its column already
    assert [_cells(row)[1:] for row in variant_rows(text)] == [[mail, name] for mail, name in zip(MAILS, NAMES)]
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
    document = _address()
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


# --- the value expected back, the names of the places -------------------------------------------------------------------------------

def test_a_value_expected_back_has_no_column_of_its_own_in_the_files() -> None:
    text = _md(_data(_expected(grouped(), 0, "Ответ A.", "Ответ B.", "Ответ C."), 1, *(f"Email: {mail}@x.test" for mail in MAILS)))
    assert _head(text) == "№ | значение 1 | значение 2 | Ожидаемый результат |"
    assert [_cells(row)[1:] for row in variant_rows(text)] == [[mail, name, letter] for mail, name, letter in zip(MAILS, NAMES, "ABC")]
    assert "открыта<значение 2>" not in text and "Ответ <Ожидаемый результат>." in text and "<значение 2>" in text.split("**Варианты данных**")[0]


def test_a_slot_of_an_expected_result_is_written_as_the_head_of_its_column() -> None:
    text = _md(_mixed())
    assert _cells(_head(text))[1:] == ["значение 1", "значение 2", "Ожидаемый результат 1", "Ожидаемый результат 2"]
    assert "Ответ <Ожидаемый результат 1>." in text and "Итог <Ожидаемый результат 2>." in text and "<ожидаемый" not in text
    page = _page(_mixed())
    assert "&lt;Ожидаемый результат 1&gt;" in page and "<th>Ожидаемый результат 2</th>" in page and "&lt;ожидаемый" not in page


def test_one_value_and_two_own_expected_results_have_names() -> None:
    document = _expected(_expected(grouped(), 0, "Ответ A.", "Ответ B.", "Ответ C."), 4, "Итог 1.", "Итог 2.", "Итог 3.")
    text = _md(document)
    assert _cells(_head(text))[1:] == ["имя", "Ожидаемый результат 1", "Ожидаемый результат 2"]
    assert "Ответ <Ожидаемый результат 1>." in text and "Итог <Ожидаемый результат 2>." in text


def test_the_view_names_the_slot_of_an_expected_result_of_two_places() -> None:
    text = _view(_mixed())
    assert "Ответ <ожидаемое 1>." in text and "Итог <ожидаемое 2>." in text


def test_the_view_names_the_expected_results_of_one_value() -> None:
    text = _view(_expected(_expected(grouped(), 0, "Ответ A.", "Ответ B.", "Ответ C."), 4, "Итог 1.", "Итог 2.", "Итог 3."))
    assert "Ответ <ожидаемое 1>." in text and "Итог <ожидаемое 2>." in text
    assert _view_table(text)[0] == ["№", "имя", "ожидаемое 1", "ожидаемое 2", "ID кейса"]


def test_the_view_has_no_column_for_a_value_expected_back() -> None:
    table = _view_table(_view(_expected(_two_places(), 0, "Ответ A.", "Ответ B.", "Ответ C.")))
    assert table[0] == ["№", "значение 1", "значение 2", "ожидаемое", "ID кейса"]


def test_an_own_expected_result_equal_to_a_value_sent_in_one_row_is_said_in_it() -> None:
    document = _expected(_two_places(), 0, "Ответ a7.", "Ответ zz.", "Ответ yy.")
    assert [row[3] for row in _view_table(_view(document))[1:]] == ["a7", "zz", "yy"]
    assert [_cells(row)[3] for row in variant_rows(_md(document))] == ["a7", "zz", "yy"]


# --- what cannot be cut apart ---------------------------------------------------------------------------------------------------------

def test_lines_in_different_number_with_two_differing_lines_are_shown_case_by_case() -> None:
    document = _data(grouped(), 1, "A: 1\nB: x", "A: 2\nB: y\nC: z", "A: 3\nB: w")
    assert shown_groups(document, PRINTED_NOW) == [] and "C: z" in _md(document)


def test_an_expected_result_of_one_variant_with_a_line_more_shows_case_by_case() -> None:
    document = _expected(grouped(), 0, "Ответ 1.", "Ответ 2.\nЖурнал записан.", "Ответ 3.")
    assert shown_groups(document, PRINTED_NOW) == [] and "Журнал записан." in _md(document)


# --- how to read a table of several places ----------------------------------------------------------------------------------------------

def test_several_places_have_one_line_on_how_to_read_them() -> None:
    line = "`<значение N>` в шагах — столбец «значение N» своей строки."
    text, page = _md(_two_places()), _page(_two_places())
    assert text.count(line) == 1 and "&lt;значение N&gt;</code> в шагах — столбец «значение N» своей строки." in page
    assert "в шагах — столбец" not in _md(grouped()) + _page(grouped()) + _md(_two_places(), PARTS_SHOWN)


def test_several_expected_places_alone_have_their_line() -> None:
    document = _expected(_expected(grouped(), 0, "Ответ A.", "Ответ B.", "Ответ C."), 4, "Итог 1.", "Итог 2.", "Итог 3.")
    assert "`<Ожидаемый результат N>` в шагах — столбец «Ожидаемый результат N» своей строки." in _md(document)


# --- runs: a set is one with itself and with the build that began it --------------------------------------------------------------------------

def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *extra: str) -> dict[str, Any]:
    """A run whose first batch is the group of ``test_group_own_number``; *extra* goes on a line of its own into the data of the variants, one each."""
    import tests.helpers_canon as canon
    from tests.helpers_run import build_generated_run
    from tests.test_group_own_number import _fragment

    header, grouped_batch = canon.batch_header, _fragment(canon.batch_fragment)

    def made(plan: dict, context: dict, index: int) -> dict:
        fragment = grouped_batch(plan, context, index)
        if not index:
            for case, line in zip(fragment["test_cases"], extra):
                case["steps"][0]["test_data"] += "\n" + line
            canon.refresh_digest(fragment)
        return fragment

    monkeypatch.setattr(canon, "batch_fragment", made)
    monkeypatch.setattr(canon, "batch_header", lambda: {**header(), "schema_version": "1.1.0"})
    return build_generated_run(tmp_path)


def _accept(run: dict, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path]:
    from tests.helpers_review import canary_answer, submit_review
    from tools.pilot_state import read_effective_canonical

    assert submit_review(run, canary_answer(run))["status"] == "EFFECTIVE_SELECTED"
    accepted = read_effective_canonical(run["run_root"], run["attempt_id"])
    return accepted, run["run_root"] / "published"


def test_a_review_opened_by_the_former_mark_is_closed_by_its_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_review import open_with_canaries
    from tools import orchestrate_test_case_revision as revision
    from tools.case_projections import param_groups

    with monkeypatch.context() as former:
        former.setattr(revision, "PRINTED_NOW", PARTS_SHOWN)  # the mark of the build before
        run = _run(tmp_path, former, "код: K1", "код: K2", "код: K3")
        open_with_canaries(run, former)
    candidate = revision.journal_assembly(run["run_root"], run["attempt_id"])[0]
    assert param_groups(candidate) and revision.run_shown(run["run_root"], run["attempt_id"], candidate) == PARTS_SHOWN
    view = next(path for path in (run["run_root"] / "review-views").glob("*.md") if len(path.stem) == 64)
    assert _sum(view.read_bytes()) == "303c1e557940"
    accepted, published = _accept(run, monkeypatch)
    assert accepted["effective_bundle_receipt"]["setup_shown"] == PARTS_SHOWN
    assert _sum((published / "TCDOC-pilot.r1.md").read_bytes(), (published / "TCDOC-pilot.r1.html").read_bytes()) == "15cfa8b48b24"


@pytest.mark.parametrize("mark, numbers", [(PARTS_SHOWN, ["1", "2"]), (PRINTED_NOW, ["1", "2", "3", "4"])], ids=["the former mark", "today"])
def test_the_numbers_of_a_set_are_the_same_wherever_they_are_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mark: int, numbers: list[str]) -> None:
    from tests.helpers_review import open_with_canaries
    from tools import orchestrate_test_case_revision as revision

    with monkeypatch.context() as former:
        former.setattr(revision, "PRINTED_NOW", mark)
        run = _run(tmp_path, former, "код: K1", "код: K2\nещё: да", "код: K3")  # one variant has a line more
        open_with_canaries(run, former)
        accepted, published = _accept(run, former)
    document = accepted["document"]
    assert accepted["effective_bundle_receipt"]["setup_shown"] == mark
    assert re.findall(r"^## ТК-(\d+)\.", (published / "TCDOC-pilot.r1.md").read_text(encoding="utf-8"), re.M) == numbers
    assert re.findall(r"<h2>ТК-(\d+)\.", (published / "TCDOC-pilot.r1.html").read_text(encoding="utf-8")) == numbers
    read = revision.run_shown(run["run_root"], run["attempt_id"], document)  # status, the report and the page ask here
    said = [str(number) for number in dict.fromkeys(section_labels(document, read).values())]
    assert read == mark and said == numbers == [str(number) for number in dict.fromkeys(revision.shown_numbers(run["run_root"], run["attempt_id"], document).values())]
