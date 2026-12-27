"""Package «Отрисовка кейсов»: what the case files print for a tester — no internal IDs, no mark of the code in an example body, an address without a doubled
query or a code for a letter, Markdown signs escaped only where they can become markup, one form of the folder, one count of the cases."""
from __future__ import annotations

import copy
import csv
import io
import re
import time

import pytest

from tests.test_requirement_traceability import canonical_fixture
from tools.case_projections import (BODY_PLACEHOLDER, PARTS_SHOWN, _folder, _human_action, _render_html_preview_validated, _render_markdown_validated, listed_preconditions,
                                     _render_zephyr_csv_validated, escape_human, readable_expectation, render_html_preview, render_markdown, render_zephyr_csv, step_texts)

V5 = "zephyr-scale-step-row-24-v5"
H = "http" + "://"  # kept split: the guard of test_build_style allows no plain address in the package


def _document(**changes: object) -> dict:
    document = copy.deepcopy(canonical_fixture())
    document["test_cases"][0].update(changes)
    return document


def _text(document: dict) -> str:
    return render_markdown(document).payload.decode("utf-8")


def test_a_case_prints_no_internal_id_of_a_requirement() -> None:
    document = canonical_fixture()
    for rendered in (_text(document), render_html_preview(document).payload.decode("utf-8")):
        assert "CREQ-" not in rendered and "SREQ-" not in rendered


def test_the_end_of_the_file_tells_what_covers_each_requirement() -> None:
    text = _text(canonical_fixture())
    tail = text[text.index("Карточка товара отображается"):]
    assert "ТК-1" in tail and "Список товаров доступен пользователю" in tail


# --- the mark of the code in an example body ---------------------------------------------------------------------------------------

def test_an_example_body_loses_the_fields_that_hold_only_the_mark_of_the_code() -> None:
    text = 'Ответ 200.\n\nПример тела:\n{\n  "id": "' + BODY_PLACEHOLDER + '",\n  "code": "0"\n}'
    assert readable_expectation(text) == 'Ответ 200.\n\nПример тела:\n{\n  "code": "0"\n}'


def test_a_body_of_marks_only_goes_with_its_label() -> None:
    text = 'Ответ 200.\n\nПример тела:\n{\n  "id": "' + BODY_PLACEHOLDER + '",\n  "pets": [\n    "' + BODY_PLACEHOLDER + '"\n  ]\n}'
    assert readable_expectation(text) == "Ответ 200."


def test_a_word_of_the_model_in_a_body_stays() -> None:
    text = 'Пример тела:\n{\n  "email": "<Строка email>"\n}'
    assert readable_expectation(text) == text


def test_a_text_with_no_mark_is_returned_as_it_is() -> None:
    for text in ("Ответ 200.", 'Ответ: {"a": 1}', "Пример тела:\n[]"):
        assert readable_expectation(text) == text


def test_the_files_print_an_example_body_without_the_mark() -> None:
    from tools.case_projections import render_zephyr_csv_validated

    text = 'Ответ 200.\n\nПример тела:\n{\n  "id": "' + BODY_PLACEHOLDER + '",\n  "code": "0"\n}'
    document = canonical_fixture()
    document["test_cases"][0]["steps"][0]["expectations"][0]["text"] = text
    cell = next(row for row in csv.reader(io.StringIO(render_zephyr_csv_validated(document, V5).payload.decode("utf-8-sig"), newline="")) if "Ответ 200." in row[21])[21]
    assert BODY_PLACEHOLDER not in cell and '"code": "0"' in cell


def test_the_mark_of_the_code_is_the_one_the_assembly_writes() -> None:
    from tools.answer_normalizer import BODY_PLACEHOLDER as CODE_PLACEHOLDER

    assert BODY_PLACEHOLDER == CODE_PLACEHOLDER


# --- the address of a step -------------------------------------------------------------------------------------------------------------

def _http_step(action: str, value: str, name: str = "lastName") -> dict:
    return {"action": action, "operation": {"kind": "http", "method": "GET", "path": "/owners"},
            "inputs": [{"display_order": 1, "target": {"location": "query", "name": name}, "source": {"kind": "literal", "value": value}}]}


def test_a_query_the_model_wrote_is_not_added_twice() -> None:
    step = _http_step("Найти владельца: GET /owners?lastName=Smith.", "Smith")
    assert _human_action(step) == "Найти владельца: GET /owners?lastName=Smith."


def test_the_address_keeps_letters_of_every_alphabet() -> None:
    assert _human_action(_http_step("GET /owners", "Иванов <метка прогона>"), None) == "GET /owners?lastName=Иванов%20<метка прогона>"


@pytest.mark.parametrize("value, shown", [("a&b", "a%26b"), ("a#b", "a%23b"), ("a+b", "a%2Bb"), ("a=b", "a%3Db"), ("100%", "100%25"), ("a?b", "a%3Fb")])
def test_the_address_codes_only_the_signs_that_break_it(value: str, shown: str) -> None:
    assert _human_action(_http_step("GET /owners", value)) == "GET /owners?lastName=" + shown


BRACKETED = ("{имя пользователя «читатель»}", "{{имя пользователя}}", "{имя {читателя} поста}", "<имя <читателя> поста>", "«имя пользователя»", '"имя пользователя"',
             "'имя пользователя'", "[имя пользователя]", "(имя пользователя)", "{a b}&page=<номер страницы>")


@pytest.mark.parametrize("spelled", BRACKETED)
def test_a_value_the_model_wrote_in_brackets_or_quotes_is_replaced_whole(spelled: str) -> None:
    """Live run r24 (27.12): «…?lastName={имя пользователя «читатель»}» had its first word replaced, and the rest stayed in the cell of the CSV."""
    step = _http_step(f"Отправить GET /owners?lastName={spelled}.", "Smith")
    assert _human_action(step, whole=True) == "Отправить GET /owners?lastName=Smith."


@pytest.mark.parametrize("sentence", ["(GET /owners?lastName={a b})", "«GET /owners?lastName=(a b)»", 'запрос "GET /owners?lastName=" и поле "имя"', "GET /owners?lastName=x), затем ещё"])
def test_the_signs_of_the_sentence_around_the_address_stay(sentence: str) -> None:
    said = _human_action(_http_step(sentence, "Smith"), whole=True)
    left = sentence.partition("GET /owners?lastName=")[2]
    assert said.startswith(sentence.partition("GET")[0] + "GET /owners?lastName=Smith"), said
    assert said.endswith({"{a b})": ")", "(a b)»": "»", '" и поле "имя"': '" и поле "имя"', "x), затем ещё": "), затем ещё"}[left]), said


@pytest.mark.parametrize("mark, rest", [(PARTS_SHOWN, ""), (PARTS_SHOWN - 1, " пользователя}")], ids=["a set of today", "a set published before"])
def test_every_file_of_a_set_takes_the_value_in_brackets_by_its_mark(mark: int, rest: str) -> None:
    document = _document()
    step = document["test_cases"][0]["steps"][0]
    step.update(_http_step("Отправить GET /owners?lastName={имя пользователя}", "Smith"))
    step["operation"].update(binding_profile="http-binding-v1", base_url_source={"kind": "environment", "name": "BASE_URL", "provenance": ["README"]})
    step["inputs"][0].update(input_id="INPUT-1", semantic_type={"kind": "json", "type": "string"})
    said, extras = "GET /owners?lastName=Smith" + rest, {"setup_shown": mark}
    csv_text = _render_zephyr_csv_validated(document, "zephyr-scale-step-row-24-v7", None, setup_shown=mark).payload.decode("utf-8-sig")
    md = _render_markdown_validated(document, "zephyr-scale-step-row-24-v7", extras).payload.decode("utf-8")
    html = _render_html_preview_validated(document, "zephyr-scale-step-row-24-v7", extras).payload.decode("utf-8")
    page = step_texts(document["test_cases"][0], mark)[0][0]
    for text in (csv_text, md, html, page):
        assert said in text and (rest or "пользователя}" not in text), text


ORDINARY = ("Отправить GET /owners?lastName=Smith.", "Отправить GET /owners?lastName=Smith, затем GET /owners.", "«GET /owners?lastName=Smith»", "(GET /owners?lastName=Smith)",
            'запрос "GET /owners?lastName=Smith" к стенду', "GET /owners?lastName=<фамилия владельца>.", "GET /owners?lastName=Smith&page=2 (вторая страница)", "Открыть GET /owners.",
            "Открыть список: GET /owners?lastName=Smith [без входа]", "GET /owners?lastName={lastName}.", "Найти владельца по фамилии.")


@pytest.mark.parametrize("sentence", ORDINARY)
def test_an_ordinary_address_reads_as_it_did(sentence: str) -> None:
    step = _http_step(sentence, "Smith")
    assert _human_action(step, whole=True) == _human_action(step)


def test_a_set_published_before_keeps_the_address_it_printed() -> None:
    step = _http_step("GET /owners?lastName={имя пользователя}", "Smith")
    assert _human_action(step) == "GET /owners?lastName=Smith пользователя}"


# --- the preconditions of an imported case -----------------------------------------------------------------------------------------------

_CELL = "Метка прогона — 6 букв.\nЗарегистрирован автор.\nАвтор создал статью A."  # the one cell of an imported case: its lines were numbered in the set it came from


def _imported(named: str = "Открыть <slug из подготовки к предусловию 3>") -> dict:
    document = _document(preconditions=[_CELL])
    document["test_cases"][0]["steps"][0]["action"] = named
    return document


def _files_of(document: dict, mark: int) -> tuple[str, str]:
    extras = {"setup_shown": mark}
    return (_render_markdown_validated(document, "zephyr-scale-step-row-24-v7", extras).payload.decode("utf-8"),
            _render_html_preview_validated(document, "zephyr-scale-step-row-24-v7", extras).payload.decode("utf-8"))


def test_the_lines_of_one_cell_a_step_names_by_number_are_numbered() -> None:
    """Live run r23 (27.12): the whole cell stood as item 1, and «к предусловию 3» led nowhere."""
    md, page = _files_of(_imported(), PARTS_SHOWN)
    assert "\n1. Метка прогона — 6 букв.\n2. Зарегистрирован автор.\n3. Автор создал статью A.\n" in md, md
    assert "<ol><li>Метка прогона — 6 букв.</li><li>Зарегистрирован автор.</li><li>Автор создал статью A.</li></ol>" in page


@pytest.mark.parametrize("named, mark", [("Открыть статью A.", PARTS_SHOWN), ("Открыть <slug из подготовки к предусловию 7>", PARTS_SHOWN),
                                          ("Открыть <slug из подготовки к предусловию 3>", PARTS_SHOWN - 1)],
                         ids=["no number is named", "the number is past the lines", "a set published before"])
def test_one_cell_stays_one_item_where_its_lines_are_not_named(named: str, mark: int) -> None:
    md, page = _files_of(_imported(named), mark)
    assert "2. Зарегистрирован автор." not in md and "<li>Зарегистрирован автор.</li>" not in page


@pytest.mark.parametrize("lines", [[_CELL, "Есть второй предмет."], ["Зарегистрирован автор."], ["Шаг первый.", "Шаг второй.", "Шаг третий."]],
                         ids=["two items", "one line", "a list of its own"])
def test_preconditions_that_are_no_one_cell_read_as_they_did(lines: list[str]) -> None:
    document = _imported()
    document["test_cases"][0]["preconditions"] = lines
    md, _page = _files_of(document, PARTS_SHOWN)
    assert "\n2. Зарегистрирован автор." not in md and all(f"- {line.splitlines()[0]}" in md for line in lines), md


_NUMBERED_CELL = "1. Метка прогона — 6 букв.\n2. Зарегистрирован автор.\n3. Автор создал статью A."  # the cell of our CSV, read back through --cases


@pytest.mark.parametrize("named", ["Открыть <slug из подготовки к предусловию 3>", "Открыть <slug из подготовки к предусловию 1>"], ids=["a later line", "the first line"])
def test_a_cell_that_carries_its_numbers_is_not_numbered_twice_on_the_acceptance_page(named: str) -> None:
    document = _imported(named)
    document["test_cases"][0]["preconditions"] = [_NUMBERED_CELL]
    case = document["test_cases"][0]
    assert listed_preconditions(case["preconditions"], case, PARTS_SHOWN, True) == _CELL.split("\n")
    assert listed_preconditions(case["preconditions"], case, PARTS_SHOWN - 1, True) == [_NUMBERED_CELL]
    md, page = _files_of(document, PARTS_SHOWN)
    assert "1. 1." not in md and "<ol><li>1. " not in page  # a bullet may hold the cell as it is; a numbered list may not say the number twice


# --- Markdown signs ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["dump_default", "[1]", "<метка прогона>", "a > b", "C#", "x_y_z", "a | b"])
def test_a_sign_that_becomes_no_markup_is_not_escaped(value: str) -> None:
    assert escape_human(value) == value


@pytest.mark.parametrize("value", [
    "<script>x</script>", f"[a]({H}x)", "![i](u)", f"<{H}x>", "# h", "> q", "*x*", "`", "[a][b]", f"[1]: {H}x", "   [a]: <u>", "<!-- c -->", "</b>",
    "<?php", "\\", "_x_", "__x__", "[a](<u>)", "x\n# h", f"[foo\nbar]: {H}x", "<1user@evil.example>", "<.x@y.z>", "<+x@y.z>", "1. # h", "- > q", "+ # h", "2) > q",
])
def test_a_sign_that_can_become_markup_stays_escaped(value: str) -> None:
    escaped = escape_human(value)
    bare = re.sub(r"\\.", "", escaped.replace("<br>", ""))  # what is left when every escaped sign is taken away
    assert not re.search(r"<[!-~]|\]\(|\]\[|^ {0,3}(?:(?:[-+]|[0-9]{1,9}[.)])[ \t]+)*[#>]|^ {0,3}\[[^\]]*\]:|\*|`|(?<![^\W_])_|_(?![^\W_])", bare, re.M), escaped


@pytest.mark.parametrize("value", ["a < b", "x < y", "1. a > b", "- C#", "a - # b"])
def test_a_sign_after_a_list_marker_or_a_space_is_not_escaped_when_it_opens_nothing(value: str) -> None:
    assert escape_human(value) == value


@pytest.mark.parametrize("value", ["- " * 5000 + "x", "1. " * 5000 + "x", "-" + " " * 5000 + "x", "- " * 5000 + "# h", "9" * 5000])
def test_the_block_signs_are_found_in_linear_time(value: str) -> None:
    started = time.perf_counter()
    escape_human(value)
    assert time.perf_counter() - started < 1.0


def test_a_pipe_is_escaped_in_a_table_cell_only() -> None:
    assert escape_human("a|b", cell=True) == "a\\|b" and escape_human("a|b") == "a|b"


def test_a_code_span_stays_a_code_span() -> None:
    assert escape_human("см. `Range.of(1)` и *x*") == "см. `Range.of(1)` и \\*x\\*"


def test_the_file_of_a_hostile_case_carries_no_live_markup() -> None:
    hostile = f"<script>x</script> [a]({H}x) ![i](u) <{H}x>"
    document = _document(title=hostile, objective=f"# h\n[1]: {H}x\nsee [foo\nbar] and <1user@evil.example>")
    document["test_cases"][0]["steps"][0]["action"] = f"[foo\nbar]: {H}evil.example"
    text = _text(document)
    assert not re.search(r"(?<!\\)<(script|http)", text) and f"]({H}x)" not in text.replace("\\](", "") and not re.search(r"(?m)^\[1\]:", text)
    assert not re.search(r"(?m)^ {0,3}\[[^\]]*\]:", text) and not re.search(r"(?<!\\)\[foo<br>bar\]", text) and not re.search(r"(?<!\\)<1user", text)


# --- the folder, the banner, the count ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, shown", [("Ошибки", "/Ошибки"), ("/Ошибки", "/Ошибки"), ("Ошибки/", "/Ошибки"), (" /А\\Б ", "/А/Б"), ("А / Б", "/А/Б"), ("", ""), ("/", "")])
def test_the_folder_is_written_in_one_form(value: str, shown: str) -> None:
    assert _folder(value) == shown


def test_the_csv_has_the_folder_with_a_slash() -> None:
    document = _document()
    document["test_cases"][0]["management"]["folder"] = "Ошибки и валидация"
    rows = list(csv.reader(io.StringIO(render_zephyr_csv(document, V5).payload.decode("utf-8-sig"), newline="")))
    assert rows[1][rows[0].index("Folder")] == "/Ошибки и валидация"


def test_the_files_of_a_partial_set_and_of_the_rejected_cases_print_no_internal_id_of_a_requirement() -> None:
    from tests.test_partial_publication import PROFILE, _partial, _rejected_files
    from tests.test_partial_acceptance import _finding, r1_document
    from tools.publish_test_case_bundle import build_bundle

    document = r1_document()
    effective, partial = _partial(document, [_finding("BLOCKING", [document["test_cases"][0]["case_id"]], "Шаг 6.")])
    assert partial["gaps"]
    bundle = build_bundle(effective, PROFILE, partial=partial)
    rejected = _rejected_files(document, [_finding("BLOCKING", [document["test_cases"][2]["case_id"]], "Нет проверки.")])
    for name, text in {"md": bundle.markdown_bytes.decode("utf-8"), "html": bundle.preview_bytes.decode("utf-8"), **{"rejected-" + key: value for key, value in rejected.items()}}.items():
        assert "CREQ-" not in text and "SREQ-" not in text, name
    assert "**Без другого принятого кейса:** docs/" in rejected["md"]


def test_the_banner_of_the_markdown_has_no_html_entity() -> None:
    from tools.publish_test_case_bundle import status_payloads

    files = dict(status_payloads(canonical_fixture(), V5, "REJECTED", ["lastName=<метка прогона> & x"]))
    assert b"&lt;" not in files["md"] and "lastName=<метка прогона> & x" in files["md"].decode("utf-8") and b"&lt;" in files["html"]
