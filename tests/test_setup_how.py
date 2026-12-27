"""v0.11 В11: what a tester cannot do from the words of a case alone — which of two records of one name, and how to do what only a project action does (№ 160).
Only the files of a set marked ``setup_shown`` and not of mode B; the page keeps its bytes."""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import pytest

from tests.test_request_block import _in
from tests.test_setup_canon import with_setup
from tools.case_projections import (DEFAULT_PROFILE as PROFILE, LINES_COUNTED, PARTS_SHOWN, render_html_preview_validated, render_markdown_validated, render_zephyr_csv_validated,
                                    step_texts)
from tools.carry import new_only_csv
from tools import orchestrate_test_case_revision as orchestrate
from tools.publish_test_case_bundle import build_bundle

LINE = "Записи созданы."
SHOWN = {"setup_shown": True}
BOOK = "POST /appointments; appointment_id — поле id"


def _capability(action: str, *provenance: str) -> dict[str, Any]:
    return {"capability_id": "CAP-B1-" + action, "action": action, "adapter": "junit5", "arguments": [], "results": [], "provenance": list(provenance)}


def _prepare(number: int, action: str, *outputs: str, line: int = 0) -> dict[str, Any]:
    return {"setup_id": f"SETUP-B1-002-{number:02d}", "display_order": number, "precondition_index": line,
            "operation": {"kind": "project_action", "capability_id": "CAP-B1-" + action}, "inputs": [],
            "outputs": [{"display_order": position, "output_id": name, "semantic_type": {"kind": "json", "type": "integer"}, "source": {"kind": "project_result", "name": name}}
                        for position, name in enumerate(outputs, 1)]}


def _document(setup: list[dict[str, Any]], *capabilities: dict[str, Any], lines: tuple[str, ...] = (LINE,)) -> dict[str, Any]:
    """The example with one case whose own preconditions are prepared by *setup*."""
    document = with_setup()
    case = document["test_cases"][1]
    case["preconditions"], case["setup"] = list(lines), setup
    document["operation_capabilities"] = sorted([*document["operation_capabilities"], *capabilities], key=lambda item: item["capability_id"])
    return document


def _asks(document: dict[str, Any], *setup_numbers: int) -> None:
    """The first step takes ``appointment_id`` of each of the setups *setup_numbers* in its address."""
    step = document["test_cases"][1]["steps"][0]
    names = [f"a{position}" for position in range(len(setup_numbers))]
    step["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/x/" + "/".join("{" + name + "}" for name in names),
                         "base_url_source": {"kind": "environment", "name": "URL", "provenance": ["README"]}}
    step["inputs"] = [{**_in(position, {"location": "path", "name": name}, {"kind": "setup_output", "setup_id": f"SETUP-B1-002-{number:02d}", "output_id": "appointment_id"}, "integer"),
                       "input_id": f"INPUT-B1-002-01-{position}"} for position, (name, number) in enumerate(zip(names, setup_numbers), 1)]


def _md(document: dict[str, Any], extras: dict[str, Any] = SHOWN) -> str:
    """Case 2 of the ``.md``: the other cases of the example have project actions of their own."""
    return render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8").split("\n## ТК-2. ")[1].split("\n## ")[0]


def _rows(document: dict[str, Any], **marks: bool) -> list[dict[str, str]]:
    """The rows of case 2 of the CSV alone."""
    data = render_zephyr_csv_validated(document, PROFILE, None, **{"setup_shown": True, **marks}).payload.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(data, newline="")))
    starts = [number for number, row in enumerate(rows) if row["Name"]]
    return rows[starts[1]:starts[2]]


def _cell(document: dict[str, Any]) -> str:
    return _rows(document)[0]["Precondition"]


def _two_books() -> dict[str, Any]:
    document = _document([_prepare(1, "book", "appointment_id"), _prepare(2, "book", "appointment_id")], _capability("book", BOOK))
    _asks(document, 1, 2)
    return document


def test_two_records_of_one_name_are_numbered() -> None:
    text = _md(_two_books())
    assert "\\<appointment_id 1 из 2, из подготовки к предусловию 1>" in text and "\\<appointment_id 2 из 2, из подготовки к предусловию 1>" in text


def test_two_records_are_two_variables() -> None:
    data = _rows(_two_books())[0]["Test Script (Step-by-Step) - Test Data"]
    assert "/x/{{appointment_id_1}}/{{appointment_id_2}}'" in data and "{{appointment_id_2}} — appointment_id 2 из 2, из подготовки к предусловию 1" in data


def _texts(document: dict[str, Any], shown: Any, mode_b: bool) -> dict[str, str]:
    """What a person reads of case 2 in every file of a set."""
    page = render_html_preview_validated(document, PROFILE, {"setup_shown": shown}).payload.decode("utf-8")
    return {"csv": str(_rows(document, setup_shown=shown, mode_b=mode_b)), "md": _md(document, {"setup_shown": shown, **({"setup_by_autotest": True} if mode_b else {})}),
            "html": page.split("<h2>ТК-2. ")[1].split("<section>")[0], "acceptance": str(step_texts(document["test_cases"][1], shown))}


TOLD = [f"appointment_id {number} из 2, из подготовки к предусловию 1" for number in (1, 2)]


@pytest.mark.parametrize("mode_b", [False, True], ids=["cases-only", "with-autotests"])
def test_two_records_are_told_apart_in_every_file(mode_b: bool) -> None:
    texts = _texts(_two_books(), PARTS_SHOWN, mode_b)
    assert {name: [said in text for said in TOLD] for name, text in texts.items()} == {name: [True, True] for name in texts}
    assert "{{appointment_id_1}}/{{appointment_id_2}}" in texts["html"] and "{{appointment_id_1}}/{{appointment_id_2}}" in texts["csv"]


@pytest.mark.parametrize("mode_b, told", [(False, {"csv", "md"}), (True, set())], ids=["cases-only", "with-autotests"])
def test_a_set_built_earlier_numbers_them_where_it_did(mode_b: bool, told: set[str]) -> None:
    assert {name for name, text in _texts(_two_books(), LINES_COUNTED, mode_b).items() if TOLD[0] in text} == told


def test_the_csv_of_a_case_with_a_key_keeps_the_words_of_the_person() -> None:
    document = _two_books()
    document["test_cases"][1]["management"]["external_keys"] = {"zephyr_scale": "PC-T2"}
    assert TOLD[0] not in _texts(document, PARTS_SHOWN, False)["csv"]


def test_records_no_step_takes_have_no_numbers() -> None:
    document = _document([_prepare(1, "book", "appointment_id", "start"), _prepare(2, "book", "appointment_id", "start")], _capability("book", BOOK))
    _asks(document, 2)  # one of the two is taken: both are told apart; «start» is taken by nobody
    assert _cell(document) == LINE + f" Как подготовить: book (appointment_id 1 из 2): {BOOK}; book (appointment_id 2 из 2) — так же."


def test_a_record_another_setup_takes_is_numbered() -> None:
    document = _document([_prepare(1, "book", "appointment_id"), _prepare(2, "book", "appointment_id"), _prepare(3, "cancel")], _capability("book", BOOK), _capability("cancel", "POST /cancel"))
    assert " из 2" not in _cell(document)
    document["test_cases"][1]["setup"][2]["inputs"] = [{**_in(1, {"location": "path", "name": "id"}, {"kind": "setup_output", "setup_id": "SETUP-B1-002-02", "output_id": "appointment_id"}, "integer"), "input_id": "INPUT-B1-002-03-1"}]
    assert "book (appointment_id 2 из 2) — так же" in _cell(document)


def test_one_record_keeps_its_words() -> None:
    document = _document([_prepare(1, "book", "appointment_id")], _capability("book", BOOK))
    _asks(document, 1)
    assert "\\<appointment_id из подготовки к предусловию 1>" in _md(document)


def test_a_project_action_says_how_it_is_done() -> None:
    document = _document([_prepare(1, "book", "appointment_id")], _capability("book", BOOK))
    line = LINE + f" Как подготовить: book: {BOOK}."
    assert _cell(document) == line and f"Как подготовить: book: {BOOK}." in _md(document)


def test_a_line_without_a_full_stop_gets_one_before_how() -> None:
    document = _document([_prepare(1, "book")], _capability("book", BOOK), lines=("Запись есть",))
    assert _cell(document) == f"Запись есть. Как подготовить: book: {BOOK}."


def test_an_action_is_described_once_and_the_second_record_is_still_named() -> None:
    assert _cell(_two_books()) == LINE + f" Как подготовить: book (appointment_id 1 из 2): {BOOK}; book (appointment_id 2 из 2) — так же."


def test_an_action_of_an_earlier_line_is_not_described_again() -> None:
    document = _document([_prepare(1, "book"), _prepare(2, "book", line=1)], _capability("book", BOOK), lines=("Первая.", "Вторая."))
    assert _cell(document) == f"Первая. Как подготовить: book: {BOOK}.\nВторая."


@pytest.mark.parametrize(("provenance", "words"), [
    ("src/a/VisitService.java:33-37 — только через хранилище", "только через хранилище"),
    ("запись через хранилище — src/article.service.ts:25-57", "запись через хранилище"),
    ("AppointmentRepository.java:30 и Appointment.java:43-93 — save напрямую", "save напрямую"),
    ("корень (src/flask/scaffold.py:95-96) временный", "корень временный"),
    ("изоляция как в tests/conftest.py:90-105 (каталог)", "изоляция (каталог)"),
    ("backend/app/crud.py:83-105; backend/app/models.py:69-72 — счётчик ошибок", "счётчик ошибок"),
    ("src/main/resources/openapi.yml — GET /owners", "GET /owners"),
], ids=["ahead", "behind", "two", "aside", "as-in", "list", "no-lines"])
def test_a_place_of_the_code_is_left_out(provenance: str, words: str) -> None:
    assert _cell(_document([_prepare(1, "seed")], _capability("seed", provenance))) == f"{LINE} Как подготовить: seed: {words}."


@pytest.mark.parametrize("provenance", ["src/main/resources/openapi.yml: listPetTypes, addPetToOwner", "openspec/specs/spec.md:21-22"])
def test_places_alone_say_nothing(provenance: str) -> None:
    assert _cell(_document([_prepare(1, "seed")], _capability("seed", provenance))) == LINE


def _words(said: str) -> str:
    return _cell(_document([_prepare(1, "seed")], _capability("seed", said))).removeprefix(f"{LINE} Как подготовить: seed: ")


def test_a_long_action_is_cut() -> None:
    assert _words("ж" * 700) == f"{'ж' * 600}…"


def test_a_cut_keeps_whole_parts() -> None:
    first = "POST /owners " + "ж" * 380
    assert _words(f"{first}; затем POST /vets {'я' * 340}") == first + "…"


def test_a_cut_keeps_whole_words_without_a_part() -> None:
    assert _words("слово " * 120) == ("слово " * 100).rstrip() + "…"


@pytest.mark.parametrize(("tail", "kept"), [
    ("/api/owners/{owner_id}/pets/{pet_id}", ""), ("{name: 'Барсик', birthDate: '2020-01-15'}", ""), ("save(новая Appointment: vetId, petId)", ""),
    ("«Bearer token и ещё»", ""), ("кличка 'Барсик Мурзик Иванов'", " кличка"),
], ids=["address", "braces", "call", "quotes", "apostrophes"])
def test_a_cut_is_not_inside_an_address_or_an_expression(tail: str, kept: str) -> None:
    head = ("слово " * 98).rstrip()  # 587 signs: the tail crosses the limit
    assert _words(f"{head} {tail}") == head + kept + "…"


def test_a_line_of_many_actions_counts_what_did_not_fit() -> None:
    capabilities = [_capability(f"seed{number}", "ж" * 140) for number in range(8)]  # the limit of the line, not of an action
    cell = _cell(_document([_prepare(number + 1, f"seed{number}") for number in range(8)], *capabilities))
    assert cell.endswith(" … ещё 2 действия.") and len(cell) < 1100


def test_an_action_named_of_a_token_keeps_its_recipe() -> None:  # № 169, r15: the name with «:» read as a password hid all of it, and the case could not be done
    cell = _cell(_document([_prepare(1, "issue_reset_token")], _capability("issue_reset_token", "malformed: любая строка; expired: срок в прошлом")))
    assert "expired: срок в прошлом" in cell and "скрыто: похоже" not in cell


@pytest.mark.parametrize("secret", ["пароль: Qw" + "erty123!", "postgres://u:Qw" + "erty123!@host/db"])
def test_a_password_in_the_words_of_an_action_is_in_no_file(secret: str) -> None:
    document = _document([_prepare(1, "seed")], _capability("seed", "вход администратора, " + secret))
    for text in (_md(document), _cell(document)):
        assert "erty123" not in text


def test_a_value_left_beside_a_hidden_word_hides_the_line() -> None:  # the name with «:» hid the word «password» and left the value after it
    document = _document([_prepare(1, "set_password")], _capability("set_password", "password Qw" + "erty123 для администратора"))
    for text in (_md(document), _cell(document)):
        assert "erty123" not in text and "скрыто: похоже на пароль" in text


def _counting(action_text: str) -> dict[str, Any]:
    document = _document([], _capability("count", "items.py:43-71 — подсчёт в хранилище"))
    step = document["test_cases"][1]["steps"][0]
    step["action"], step["test_data"] = action_text, "user_id из шага"
    step["operation"], step["inputs"] = {"kind": "project_action", "capability_id": "CAP-B1-count"}, []
    return document


def test_only_the_recipe_is_shown_not_how_a_machine_reads_the_results() -> None:
    """A live run of 24.12: the second entry spoke of exit_code, stdout and `project_files`, and the tester asked what to do with it."""
    from tools.case_projections import _how

    said = _how({"provenance": ["src/archive.ts:10-20", "Создать пустую папку и выполнить в ней команду archive.", "Результаты: exit_code и output (stdout и stderr); archive_created — есть ли каталог."]})
    assert said == "Создать пустую папку и выполнить в ней команду archive"


def test_a_step_whose_words_name_no_request_says_how() -> None:
    document = _counting("Подсчитать записи")
    how = "Как выполнить: count: подсчёт в хранилище."
    assert _rows(document)[0]["Test Script (Step-by-Step) - Test Data"] == "user_id из шага\n\n" + how
    assert how in _md(document)


def test_a_step_that_names_its_request_takes_none() -> None:
    assert "Как выполнить: count" not in _md(_counting("Отправить GET /items/"))


def test_mode_b_and_an_old_set_keep_their_words() -> None:
    document = _two_books()
    mode_b = {**SHOWN, "setup_by_autotest": True}
    for text in (_md(document, mode_b), _md(document, {}), str(_rows(document, mode_b=True)), str(_rows(document, setup_shown=False))):
        assert "Как " not in text and " из 2" not in text


def test_the_page_keeps_its_words() -> None:
    page = render_html_preview_validated(_two_books(), PROFILE, SHOWN).payload.decode("utf-8")
    assert "Как " not in page and " из 2" not in page


def test_a_case_with_a_key_of_zephyr_is_the_persons() -> None:
    document = _two_books()
    document["test_cases"][1]["management"]["external_keys"] = {"zephyr_scale": "QA-T1"}
    assert "Как " not in str(_rows(document)) and " из 2" not in str(_rows(document))


def test_the_second_file_of_mode_b_says_nothing_new() -> None:
    document = _two_books()
    ids = [case["case_id"] for case in document["test_cases"]]
    assert "Как подготовить" in new_only_csv(document, ids, PROFILE, None, True).decode("utf-8-sig")
    assert "Как подготовить" not in new_only_csv(document, ids, PROFILE, None, True, mode_b=True).decode("utf-8-sig")


@pytest.mark.parametrize("mode_b", [False, True])
def test_the_file_a_receipt_names_is_rebuilt_by_its_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode_b: bool) -> None:
    monkeypatch.setattr(orchestrate, "restored_tail", lambda run_root, attempt_id: b"")  # no run here: nothing of a person to restore
    document = with_setup()  # a set the check accepts; its setup is a project action of the example
    monkeypatch.setattr(orchestrate, "_mode_b", lambda _root, _attempt: mode_b)  # the journal says it: an accepted set keeps no word of the mode
    receipt = {"csv_profile": PROFILE, "setup_shown": True}
    built = build_bundle(document, PROFILE, mode_b=mode_b, setup_shown=True).csv_bytes
    assert ("Как подготовить" in built.decode("utf-8-sig")) is not mode_b
    assert orchestrate.published_csv_of(tmp_path, "attempt-1", document, receipt) == built


@pytest.mark.parametrize("shown", [False, True, 2, 3, 4, 5])
def test_the_file_with_a_run_label_in_an_address_is_rebuilt_by_the_rule_of_its_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shown: Any) -> None:  # № 170, r15
    monkeypatch.setattr(orchestrate, "restored_tail", lambda run_root, attempt_id: b"")
    monkeypatch.setattr(orchestrate, "_mode_b", lambda _root, _attempt: False)
    document = with_setup()
    sent = next(given for case in document["test_cases"] for step in case["steps"] if "params" in (given := {item["target"]["name"]: item["source"] for item in step["inputs"]}))
    sent["method"]["value"], sent["params"]["value"] = "GET", {"lastName": "Pilot<метка прогона>"}  # the values of a GET are in its address
    built = build_bundle(document, PROFILE, setup_shown=shown).csv_bytes
    assert ("%3C%D0" in built.decode("utf-8-sig")) is (shown not in (3, 4, 5))  # the label is in an address, and the rules read it apart
    assert orchestrate.published_csv_of(tmp_path, "attempt-1", document, {"csv_profile": PROFILE, **({"setup_shown": shown} if shown else {})}) == built


def test_a_line_that_says_how_already_gets_no_second() -> None:  # a case that came back through a CSV (В11-У12, Ж31)
    line = f"{LINE} Как подготовить: book: {BOOK}."
    document = _document([_prepare(1, "book")], _capability("book", BOOK), lines=(line,))
    assert _cell(document) == line


def test_a_step_that_says_how_already_gets_no_second() -> None:
    document = _counting("Подсчитать записи")
    data = "user_id из шага. Как выполнить: count: подсчёт в хранилище."
    document["test_cases"][1]["steps"][0]["test_data"] = data
    assert _rows(document)[0]["Test Script (Step-by-Step) - Test Data"] == data


TODAY = {"setup_shown": PARTS_SHOWN}


def _said_today(document: dict[str, Any]) -> tuple[str, str]:
    """The precondition of case 2 as a set built today gives it: the cell of the CSV and the case of the ``.md``."""
    return _rows(document, setup_shown=PARTS_SHOWN)[0]["Precondition"], _md(document, TODAY)


def test_how_to_prepare_names_no_project_action() -> None:  # № 187: «Как подготовить: make_reset_token: …» tells a person nothing
    cell, text = _said_today(_document([_prepare(1, "book", "appointment_id")], _capability("book", BOOK)))
    assert cell == LINE + f" Как подготовить: {BOOK}." and f"Как подготовить: {BOOK}." in text


def test_how_to_do_a_step_names_no_project_action() -> None:
    document = _counting("Подсчитать записи")
    how = "Как выполнить: подсчёт в хранилище."
    assert _rows(document, setup_shown=PARTS_SHOWN)[0]["Test Script (Step-by-Step) - Test Data"] == "user_id из шага\n\n" + how
    assert how in _md(document, TODAY)


def test_a_second_record_of_the_line_points_at_the_first_by_its_number() -> None:
    cell, _text = _said_today(_two_books())
    assert cell == "1. " + LINE + f" Как подготовить: appointment_id 1 из 2: {BOOK}; appointment_id 2 из 2 — так же, как appointment_id 1 из 2."


def test_records_of_a_later_line_point_at_the_precondition_that_says_how() -> None:
    setups = [_prepare(1, "book"), _prepare(2, "book", "appointment_id", line=1), _prepare(3, "book", "appointment_id", line=1)]
    document = _document(setups, _capability("book", BOOK), lines=("Первая.", "Вторая."))
    step = document["test_cases"][1]["steps"][0]
    _asks(document, 2, 3)
    cell, _text = _said_today(document)
    assert cell == (f"1. Первая. Как подготовить: {BOOK}.\n2. Вторая. Как подготовить: appointment_id 1 из 2 — так же, как в предусловии 1; "
                    "appointment_id 2 из 2 — так же, как в предусловии 1."), (cell, step["inputs"])


# --- the numbers in the cell of the preconditions (live review 27.12) ------------------------------------------------------------------

BOOKED = ("Записи созданы.", "Есть второй предмет.")


def _named(lines: tuple[str, ...] = BOOKED) -> dict[str, Any]:
    """Case 2 whose first step takes two values of the setup of its precondition 1: the step names it by its number."""
    document = _two_books()
    document["test_cases"][1]["preconditions"] = list(lines)
    return document


def _numbers(cell: str) -> list[str]:
    return [line.split(" ")[0] for line in cell.split("\n") if line[:1].isdigit()]


def test_the_cell_numbers_the_preconditions_a_step_of_the_case_names() -> None:
    """r24: every case names «предусловию N», and the person had to count the long lines of the cell."""
    cell = _rows(_named(), setup_shown=PARTS_SHOWN)[0]["Precondition"]
    assert cell.startswith("1. Записи созданы.") and "\n2. Есть второй предмет." in cell, cell


def _unnamed() -> dict[str, Any]:
    document = _named()
    document["test_cases"][1]["steps"][0]["inputs"] = []
    document["test_cases"][1]["steps"][0]["operation"] = {"kind": "manual"}
    return document


def _keyed() -> dict[str, Any]:
    document = _named()
    document["test_cases"][1]["management"]["external_keys"] = {"zephyr_scale": "APP-T7"}
    return document


@pytest.mark.parametrize("made, mark", [(_named, LINES_COUNTED), (_unnamed, PARTS_SHOWN), (_keyed, PARTS_SHOWN),
                                        (lambda: _named(("1. Записи созданы.", "Есть второй предмет.")), PARTS_SHOWN),
                                        (lambda: _named(("1) Записи созданы.", "2) Есть второй предмет.")), PARTS_SHOWN),
                                        (lambda: _named(("Записи созданы.\nПо одной на врача.", "Есть второй предмет.")), PARTS_SHOWN)],
                         ids=["a set published before", "no step names one", "a case with a Key", "one line has a number", "every line has one", "an item of two lines"])
def test_the_other_cells_of_the_preconditions_are_as_before(made: Any, mark: int) -> None:
    document = made()
    cell = _rows(document, setup_shown=mark)[0]["Precondition"]
    before = "\n".join(document["test_cases"][1]["preconditions"]).split("\n")
    assert [line.split(" ")[0] for line in cell.split("\n")] == [line.split(" ")[0] for line in before], cell


def test_the_cell_read_back_is_not_numbered_twice() -> None:
    """The CSV given back through --cases: one item of several lines, its numbers already there."""
    from tools.cases_import import read_cases

    data = render_zephyr_csv_validated(_named(), PROFILE, None, setup_shown=PARTS_SHOWN).payload
    second = read_cases(data)[1]
    back = _named((second["preconditions"],))
    assert _rows(back, setup_shown=PARTS_SHOWN)[0]["Precondition"].count("1. ") == 1
    md = _md(back, {"setup_shown": PARTS_SHOWN})
    assert "1. Записи созданы." in md and "1\\. " not in md and "1. 1." not in md, md

