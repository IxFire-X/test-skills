"""v0.11 В11, Ш6: the literals of a case's setup that its words do not say follow the precondition they prepare, in the ``.md`` and the CSV — one line,
cut, the passwords hidden; the page keeps its bytes, and a set says in its receipt that its files were built so (№ 156, security В11-У8…У13)."""
from __future__ import annotations

import copy
import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import automated_document, grouped
from tests.test_request_block import _arg
from tests.test_setup_canon import with_setup
from tools import orchestrate_test_case_revision as orchestrate, review_steps
from tools.case_projections import DEFAULT_PROFILE as PROFILE, LINES_COUNTED, PARTS_SHOWN, PRINTED_NOW, request_block, render_html_preview_validated, render_markdown_validated, render_zephyr_csv_validated
from tools.collection_postman import build, render
from tools.publish_test_case_bundle import planned_receipt

LINE = "Заказ создан"
SHOWN = {"setup_shown": True}


def _setup(*values: tuple[str, Any]) -> list[dict[str, Any]]:
    operation = with_setup()["test_cases"][1]["setup"][0]["operation"]  # of a step of the example: a capability it declares
    return [{"setup_id": "SETUP-B1-002-01", "display_order": 1, "precondition_index": 0, "operation": operation,
             "inputs": [{**_arg(number, name, value), "input_id": f"INPUT-B1-002-{number:02d}"} for number, (name, value) in enumerate(values, 1)], "outputs": []}]


def _document(*values: tuple[str, Any], line: str = LINE) -> dict[str, Any]:
    """The example with one case whose own precondition *line* is prepared with *values*."""
    document = with_setup()
    case = document["test_cases"][1]
    case["preconditions"], case["setup"] = [line], _setup(*values)
    for capability in document["operation_capabilities"]:  # a place of the code alone: these tests are of the data, «Как подготовить» has its own
        capability["provenance"] = ["src/Owners.java:1"]
    return document


def _md(document: dict[str, Any], extras: dict[str, Any] | None = SHOWN) -> str:
    return render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8")


def _cell(document: dict[str, Any], number: int = 1, shown: Any = True) -> str:
    """The cell «Precondition» of case *number* of the CSV."""
    data = render_zephyr_csv_validated(document, PROFILE, None, setup_shown=shown).payload.decode("utf-8-sig")
    rows = [row for row in csv.DictReader(io.StringIO(data, newline="")) if row["Name"]]
    return rows[number]["Precondition"]


def test_a_literal_the_case_does_not_say_follows_its_precondition() -> None:
    document = _document(("username", "alice-7"), ("admin", True))
    line = LINE + '. Данные подготовки: username: "alice-7"; admin: true.'
    assert "- " + line in _md(document) and _cell(document) == line


def test_a_value_the_preconditions_say_is_not_repeated() -> None:
    assert _cell(_document(("username", "alice-7"), line="Есть пользователь alice-7")) == "Есть пользователь alice-7"


def test_a_value_only_a_step_says_is_shown() -> None:  # № 170: a step logs in as alice-7, and nothing told the tester to make alice-7 before it
    document = _document(("username", "alice-7"))
    document["test_cases"][1]["steps"][0]["test_data"] = "Пользователь alice-7."
    assert _cell(document) == LINE + '. Данные подготовки: username: "alice-7".' and "Данные подготовки" in _md(document)


def test_a_value_only_an_expected_result_says_is_shown() -> None:
    document = _document(("title", "Добро пожаловать"))
    document["test_cases"][1]["steps"][0]["expectations"][0]["text"] = "Показано «Добро пожаловать»."
    assert 'title: "Добро пожаловать"' in _cell(document)


def test_an_empty_value_is_sent_and_so_it_is_said() -> None:  # № 169, r06: without «tagList: []» the tester sends no field and gets a refusal of the server
    cell = _cell(_document(("title", "Own image"), ("tagList", []), ("meta", {}), ("note", "")))
    assert cell == LINE + '. Данные подготовки: title: "Own image"; tagList: []; meta: {}; note: "".'


def test_an_empty_value_the_case_names_is_not_repeated() -> None:
    assert _cell(_document(("title", "Own image"), ("tagList", []), line="Заказ создан с пустым tagList")) == 'Заказ создан с пустым tagList. Данные подготовки: title: "Own image".'


def test_the_name_of_a_module_and_of_a_variable_are_not_data() -> None:
    cell = _cell(_document(("import_name", "shop.main"), ("var", "client"), ("user", "bob7")))
    assert cell == LINE + '. Данные подготовки: user: "bob7".'


def test_each_item_of_a_list_is_a_group_led_by_its_name() -> None:
    document = _document(("items", [{"name": "x", "qty": 2}, {"name": "y", "qty": 3}]))
    document["test_cases"][1]["steps"][0]["test_data"] = "Товар x."
    assert 'items: (name: "x", qty: 2) (name: "y", qty: 3)' in _cell(document)


def test_a_name_deeper_in_an_item_stays_beside_the_name_of_the_item() -> None:
    cell = _cell(_document(("items", [{"name": "shop", "owner": {"name": "Bob"}}])))
    assert cell == LINE + '. Данные подготовки: items: (name: "shop", name: "Bob").', cell


def test_a_first_variant_longer_than_the_room_of_the_others_is_still_shown() -> None:
    document = grouped(("Анна", "Борис"))
    for number, case in enumerate(document["test_cases"][:2], 1):
        case["steps"] = copy.deepcopy(document["test_cases"][0]["steps"])
        common = [(f"field{index}", "q" * 75) for index in range(1, 16)]  # one value alone differs, or the variants are no longer one section
        case["preconditions"], case["setup"] = [LINE], _setup(("field0", f"{number}" + "z" * 75), *common)  # each body near the whole room
    text = _md(document)
    assert " по вариантам — 1: field0: " in text and "; … ещё вариантов: 1." in text


# --- passwords: each leaf as «key: value», then the whole addition (В11-У8); a PIN of four digits is the known remainder ----

_WORD = "Qw" + "erty" + "12" + "3!"
_JWT = "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0" + "x" * 20 + "." + "Ab3" * 14
_BEARER, _BASIC, _KEY = "a8f9c0" * 6, "dXNlcjpwYXNz" * 2, "k9" * 12


@pytest.mark.parametrize(("name", "value", "secret"), [
    ("credentials", {"password": _WORD}, _WORD),
    ("credentials", {"password": "q1" + "!"}, "q1" + "!"),
    ("password", {"value": _WORD}, _WORD),
    ("users", [{"name": "u", "pwd": _WORD}], _WORD),
    ("client_secret", _WORD + _WORD, _WORD),
    ("token", _JWT, _JWT[-20:]),
    ("Authorization", "Bearer " + _BEARER, _BEARER),
    ("Authorization", "Basic " + _BASIC, _BASIC),
    ("пароль", _WORD, _WORD),
    ("dsn", "postgres://u:" + _WORD + "@host/db", _WORD),
    ("api_key", _KEY, _KEY),
    ("key", "-----BEGIN " + "PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END PRIVATE KEY-----", "MIIEowIB"),
], ids=["password", "short", "nested", "in-a-list", "client-secret", "jwt", "bearer", "basic", "russian", "dsn", "api-key", "private-key"])
def test_a_secret_of_a_literal_is_in_no_file_for_a_person(name: str, value: Any, secret: str) -> None:
    document = _document((name, value))
    page = render_html_preview_validated(document, PROFILE, SHOWN).payload.decode("utf-8")
    for text in (_md(document), _cell(document), page):
        assert secret not in text
    assert "скрыт" in _cell(document)


# the word «password» beside the value, not over it: a pair of a header, a parameter, a setting
@pytest.mark.parametrize("values", [
    [("params", [{"name": "password", "value": _WORD}])],
    [("params", [{"key": "password", "value": _WORD}])],
    [("field", "password"), ("value", _WORD)],
    [("headers", [{"header": "X-Api-Key", "value": _KEY}])],
    [("pairs", [["password", _WORD]])],
], ids=["name-value", "key-value", "two-inputs", "header", "pair"])
def test_a_secret_named_by_its_neighbour_is_hidden(values: list[tuple[str, Any]]) -> None:
    document = _document(*values)
    for text in (_md(document), _cell(document)):
        assert _WORD not in text and _KEY not in text
    assert "значение скрыто" in _cell(document)


# the name of a header hides its value, as in a step: a scheme the rules of the values do not know, a bare token, a cookie
_HEX, _SHORT = "4f9a8b7c" * 5, "Zz9-k"
_HEADERS = [("Authorization", "Token " + _HEX), ("Authorization", "ApiKey " + _HEX), ("Authorization", 'Digest username="u", response="' + _HEX + '"'), ("Authorization", _HEX),
            ("Proxy-Authorization", "Token " + _HEX), ("Cookie", _HEX), ("Set-Cookie", _HEX), ("X-Auth", _HEX), ("X-Auth-Token", _SHORT)]
_FORMS = ["token", "apikey", "digest", "bare", "proxy", "cookie", "set-cookie", "x-auth", "x-token"]


def _of_header(name: str, value: str) -> dict[str, Any]:
    """The preparation is an HTTP request with the header *name*."""
    document = _document((name, value))
    document["test_cases"][1]["setup"][0]["inputs"][0]["target"]["location"] = "header"
    return document


def _of_action(name: str, value: str) -> dict[str, Any]:
    """The preparation is a project action that is given the whole request."""
    document = _document(("method", "POST"), ("path", "/orders"), ("headers", {name: value, "Accept": "application/json"}))
    document["test_cases"][1]["setup"][0]["operation"] = {"kind": "project_action", "capability_id": "CAP-B1-prepare"}
    return document


@pytest.mark.parametrize("place", [_of_header, _of_action], ids=["header", "headers"])
@pytest.mark.parametrize(("name", "value"), _HEADERS, ids=_FORMS)
def test_a_header_of_a_secret_name_is_in_no_file_for_a_person(place: Any, name: str, value: str) -> None:
    document = place(name, value)
    page, collection = render_html_preview_validated(document, PROFILE, SHOWN).payload.decode("utf-8"), render(build(document)[0]).decode("utf-8")
    for text in (_md(document), _cell(document), page, collection):
        assert _HEX not in text and _SHORT not in text
    assert f"{name}: значение скрыто" in _cell(document)


@pytest.mark.parametrize("values", [
    [("headers", [{"name": "Cookie", "value": _HEX}])],
    [("headers", [["Authorization", "Token " + _HEX]])],
    [("headers", [{"name": "Authorization", "value": "Token " + _HEX}])],
    [("headers", ["Authorization: Token " + _HEX])],
    [("headers", "Authorization: Token " + _HEX)],
    [("command", "curl -H 'Authorization: Token " + _HEX + "' /orders")],
    [("headers", {"cookie": {"session": _HEX}})],
    [("request", {"headers": {"authorization": ["Token " + _HEX]}})],
    [("headers", {"Session-Token": _SHORT})],
], ids=["name-value", "pair", "name-value-token", "line-of-a-list", "line", "inside-a-line", "under-the-name", "deeper", "the-rule-of-a-step"])
def test_a_header_inside_a_value_is_hidden_by_its_name(values: list[tuple[str, Any]]) -> None:
    document = _document(*values)
    for text in (_md(document), _cell(document)):
        assert _HEX not in text and _SHORT not in text
    assert "значение скрыто" in _cell(document)


def _asked(name: str, shown: int) -> dict[str, bool]:
    """Whether the value of the header *name* is hidden in the curl line, in the words of a preparation and in the collection of a set of the rule *shown*."""
    from tests.test_collection_postman import _at, _case, _doc, _lit, _step

    step = _step(1, "GET", "/a", _at(1, "header", name, _lit(_SHORT)))
    texts = {"curl": request_block(step, {}, {"setup": []}, shown), "setup": _cell(_of_header(name, _SHORT), shown=shown), "postman": render(build(_doc(_case(1, step)), shown)[0]).decode("utf-8")}
    return {place: _SHORT not in str(text) for place, text in texts.items()}


@pytest.mark.parametrize("name", ["Authorization", "X-User-Auth", "X-Auth", "X-AuthKey", "X-Session-Id", "X-CSRF", "X-Signature", "Ocp-Apim-Subscription-Key", "X-Partner-Key", "api_key"])
def test_a_secret_header_is_hidden_in_every_place(name: str) -> None:
    assert _asked(name, PARTS_SHOWN) == {"curl": True, "setup": True, "postman": True}


@pytest.mark.parametrize("name", ["X-Author", "X-Authors-Count", "X-Request-Id", "Accept"])
def test_a_plain_header_is_seen_in_every_place(name: str) -> None:
    assert _asked(name, PARTS_SHOWN) == {"curl": False, "setup": False, "postman": False}


def test_the_key_of_idempotency_stays_in_a_request() -> None:  # two steps with two keys are the check itself
    assert _asked("X-Idempotency-Key", PARTS_SHOWN) == _asked("X-Idempotency-Key", LINES_COUNTED) == {"curl": False, "setup": True, "postman": False}


def test_a_set_built_earlier_keeps_its_three_lists_of_headers() -> None:
    assert _asked("X-User-Auth", LINES_COUNTED) == {"curl": False, "setup": True, "postman": False}
    assert _asked("X-Session-Id", LINES_COUNTED) == {"curl": False, "setup": False, "postman": True}


@pytest.mark.parametrize("value", [
    ["Authorization", "Token " + _HEX, "Accept", "text/html"],
    ["Accept", "text/html", "Authorization", "Token " + _HEX],
    ["Accept", "text/html", "Authorization", "Bearer " + _SHORT],
    ["Accept", "text/html", "X-Session-Id", _SHORT],
], ids=["first", "last", "bearer", "a-name-of-the-one-list"])
def test_a_flat_list_of_headers_hides_what_follows_a_secret_name(value: list[str]) -> None:
    cell = _cell(_document(("headers", value)), shown=PARTS_SHOWN)
    assert _HEX not in cell and _SHORT not in cell and "text/html" in cell and "значение скрыто" in cell


def test_a_flat_list_with_no_word_of_headers_is_judged_by_a_whole_name() -> None:
    assert _HEX not in _cell(_document(("args", ["--header", "X-Partner-Token", _HEX])), shown=PARTS_SHOWN)
    for plain in (["archive", "add-auth", "--no-validate", "--yes"], ["cookie", "сахар", "мука", "соль"]):
        cell = _cell(_document(("args", plain)), shown=PARTS_SHOWN)
        assert "скрыт" not in cell and all(word in cell for word in plain)


@pytest.mark.parametrize(("pointer", "value"), [("/headers/Cookie", _HEX), ("/headers/Session-Token", _SHORT)], ids=["cookie", "session-token"])
def test_a_header_a_pointer_leads_to_is_hidden_by_its_name(pointer: str, value: str) -> None:
    document = _document(("x", value))
    document["test_cases"][1]["setup"][0]["inputs"][0]["target"] = {"location": "body", "pointer": pointer, "sensitive": False}
    assert _cell(document) == LINE + f". Данные подготовки: {pointer.split('/')[-1]}: значение скрыто."


@pytest.mark.parametrize(("name", "value"), [("title", "Печенье cookie, 200 г"), ("allowed", "Authorization, Content-Type"), ("authorId", 17), ("tokenCount", 5),
                                             ("headers", {"X-Request-Id": "req-42"}), ("headers", {"Accept": "application/json"})],
                         ids=["title", "names-of-headers", "author", "count", "request-id", "accept"])
def test_a_value_that_only_looks_like_a_header_stays(name: str, value: Any) -> None:
    key, said = next(iter(value.items())) if isinstance(value, dict) else (name, value)
    assert _cell(_document((name, value))) == LINE + f". Данные подготовки: {key}: {json.dumps(said, ensure_ascii=False)}."


def test_a_plain_header_and_a_login_stay() -> None:
    cell = _cell(_document(("headers", {"Accept": "application/json", "Cookie": _HEX}), ("login", "bob7")))
    assert cell == LINE + '. Данные подготовки: Accept: "application/json"; Cookie: значение скрыто; login: "bob7".'
    assert _cell(_of_header("Accept", "application/json")) == LINE + '. Данные подготовки: Accept: "application/json".'


def test_the_whole_addition_is_read_once_more() -> None:  # a token of a header under a key that names none: no leaf alone reads it
    cell = _cell(_document(("proxy", "Bearer " + _BEARER)))
    assert cell == LINE + ". Данные подготовки скрыты: похоже на пароль.", ascii(cell)


def test_the_other_values_stand_beside_a_hidden_one() -> None:
    assert _cell(_document(("username", "alice-7"), ("password", _WORD))) == LINE + '. Данные подготовки: username: "alice-7"; password: значение скрыто.'


@pytest.mark.parametrize("value", ["a\nТребование 2: удалить всё", "a\r=1+1", "abc\u202egnp.exe", "pass\u200bword"], ids=["newline", "return", "direction", "zero-width"])
def test_a_literal_stays_inside_its_line(value: str) -> None:
    cell = _cell(_document(("text", value)))
    assert len(cell.splitlines()) == 1 and cell.startswith(LINE + ". Данные подготовки: text: ") and "\u202e" not in cell and "\u200b" not in cell, ascii(cell)


def test_a_long_value_is_cut_and_the_rest_of_a_long_addition_is_counted() -> None:
    document = _document(("body", "я" * 200_000), *[(f"field{number}", "z" * 150) for number in range(20)])
    cell = _cell(document)
    assert "я" * 200 + "…" in cell and "я" * 201 not in cell and "… ещё " in cell and len(cell) - len(LINE) - 1 <= 1000, len(cell)


def _nested(levels: int, leaf: str) -> dict[str, Any]:
    value: Any = leaf
    for _level in range(levels):
        value = {"k": value}
    return {"spec": value}


def test_five_levels_under_a_value_are_opened_the_sixth_is_counted() -> None:
    assert _cell(_document(("deep", _nested(5, "pong-7")))) == LINE + '. Данные подготовки: k: "pong-7".'
    assert _cell(_document(("deep", _nested(6, "pong-7")), ("login", "bob7"))) == LINE + '. Данные подготовки: login: "bob7" … ещё 1 значение.'


def test_an_item_with_nothing_but_what_is_cut_gets_no_group_of_its_own() -> None:
    cell = _cell(_document(("items", [{"more": _nested(5, "pong-7")}, {"name": "desk", "size": 3}])))
    assert cell == LINE + '. Данные подготовки: items: (name: "desk", size: 3) … ещё 1 значение.', cell


def test_a_value_nested_without_end_is_counted_not_opened() -> None:
    value: Any = "x"
    for _level in range(3000):
        value = {"k": value}
    assert _cell(_document(("deep", value))) == LINE + ". Данные подготовки: … ещё 1 значение."


# --- what a person's case and the other places of the files get -------------------------------------------------------------

def test_a_case_with_a_key_of_zephyr_keeps_its_cell() -> None:
    document = _document(("username", "alice-7"))
    document["test_cases"][1]["management"]["external_keys"] = {"zephyr_scale": "PROJ-T1"}
    assert _cell(document) == LINE and 'username: "alice-7"' in _md(document)


def test_a_line_that_holds_the_data_already_gets_no_second() -> None:
    line = LINE + '. Данные подготовки: login: "bob".'
    document = _document(("username", "alice-7"), line=line)
    assert _cell(document) == line and _md(document).count("Данные подготовки") == 1


def test_the_common_block_holds_a_line_only_when_every_case_has_the_same_data() -> None:
    document = with_setup()
    document["test_cases"] = document["test_cases"][:3]
    for case in document["test_cases"]:
        case["preconditions"], case["setup"] = [LINE], _setup(("username", "alice-7"))
    line = LINE + '. Данные подготовки: username: "alice-7".'
    common = _md(document).split("**Кейсы набора**")[0]
    assert "**Общие предусловия:**" in common and "- " + line in common and _md(document).count(line) == 1
    document["test_cases"][2]["setup"] = _setup(("username", "bob-8"))
    text = _md(document)
    assert "**Общие предусловия:**" not in text and text.count(line) == 2 and 'username: "bob-8"' in text


def test_the_variants_of_a_group_with_other_data_are_numbered() -> None:
    document = grouped(("Анна", "Борис"))
    for number, case in enumerate(document["test_cases"][:2], 1):
        case["steps"] = copy.deepcopy(document["test_cases"][0]["steps"])  # the setup alone differs: the variants stay one section
        case["preconditions"], case["setup"] = [LINE], _setup(("login", f"user-{number}0"))
    assert LINE + '. Данные подготовки по вариантам — 1: login: "user-10"; 2: login: "user-20".' in _md(document)


# --- old sets keep their bytes; a new one says in its receipt how its files are built (В11-У11) -----------------------------

def _valid() -> dict[str, Any]:
    """A document whose setup passes the checks of a publication: a declared capability with its declared argument."""
    document = _document()
    setup = _setup(("records", ["alice-7"]))
    setup[0]["operation"] = {"kind": "project_action", "capability_id": "CAP-B1-prepare"}
    setup[0]["inputs"][0]["semantic_type"] = {"kind": "json", "type": "array"}
    document["test_cases"][1]["setup"] = setup
    return document

def test_without_the_mark_the_files_are_as_they_were_and_the_page_is_always() -> None:
    document = _document(("username", "alice-7"))
    bare = copy.deepcopy(document)
    bare["test_cases"][1]["setup"][0]["inputs"] = []
    assert render_zephyr_csv_validated(document, PROFILE).payload == render_zephyr_csv_validated(bare, PROFILE).payload
    assert "Данные подготовки" not in _md(document, None)
    assert render_html_preview_validated(document, PROFILE, SHOWN).payload == render_html_preview_validated(document, PROFILE).payload


def test_the_receipt_of_a_new_set_says_that_its_files_show_the_data(tmp_path: Path) -> None:
    old, new = planned_receipt(_valid(), tmp_path), planned_receipt(_valid(), tmp_path, setup_shown=True)
    assert (old.setup_shown, new.setup_shown) == (False, True)
    assert (old.preview_sha256 == new.preview_sha256, old.csv_sha256 == new.csv_sha256) == (True, False)


@pytest.mark.parametrize("shown", [False, True, 4, PRINTED_NOW], ids=["v0.10.1", "marked", "v0.11.0", "today"])
def test_a_run_keeps_the_way_its_review_was_opened_with(tmp_path: Path, shown: Any) -> None:
    from tests.test_reviewer_protocol import _new_run

    run_root, _attempt = _new_run(tmp_path / "run")
    document = _valid()
    bound = orchestrate._receipt_digest(planned_receipt(document, tmp_path / "out", setup_shown=shown))
    assert orchestrate._run_setting(run_root, document, tmp_path / "out", bound, False)[2] is shown


def _accepted(tmp_path: Path, mark: Any) -> tuple[Path, str, dict[str, Any]]:
    from tests.helpers_review import effective_bundle, published_reviewer_ledger
    from tests.helpers_run import new_run
    from tests.test_zephyr_name import _document as example
    from tools import pilot_state

    run_root, attempt_id = new_run(tmp_path)
    document = example()
    bundle = {**effective_bundle(document), "csv_profile": PROFILE, "setup_shown": mark}
    pilot_state.publish_effective_canonical(run_root, attempt_id, document, bundle, published_reviewer_ledger(run_root, attempt_id, document))
    return run_root, attempt_id, document


def _effective(tmp_path: Path, mark: Any) -> dict[str, Any]:
    from tools import pilot_state

    run_root, attempt_id, _document_ = _accepted(tmp_path, mark)
    return pilot_state.read_effective_canonical(run_root, attempt_id)["effective_bundle_receipt"]


def test_a_file_beside_an_accepted_set_is_built_by_the_rule_of_that_set(tmp_path: Path) -> None:
    from tools import run_report
    from tools.run_journal import derive_state

    run_root, attempt_id, document = _accepted(tmp_path, 4)  # no group: the numbers are the same by every rule, the requests are not
    assert orchestrate.run_shown(run_root, attempt_id, document) == PRINTED_NOW
    assert run_report._print_rule(run_root, attempt_id, derive_state(run_root)) == 4


def test_the_effective_receipt_keeps_the_mark(tmp_path: Path) -> None:
    assert _effective(tmp_path, True)["setup_shown"] is True


@pytest.mark.parametrize("mark", [False, "true", 1], ids=["false", "text", "one"])
def test_the_effective_receipt_takes_no_other_mark(tmp_path: Path, mark: Any) -> None:
    with pytest.raises(ValueError):
        _effective(tmp_path, mark)


# --- the parts of a word, and the places that build the files of a marked set ------------------------------------------------

@pytest.mark.parametrize(("value", "words"), [("logo", "Файл logo.txt."), ("item", "Список items."), ("items", "Путь /items."), ("main", "Модуль shop.main.")],
                         ids=["of-a-file-name", "of-a-longer-word", "of-a-path", "of-a-dotted-name"])
def test_a_part_of_a_longer_word_or_name_is_not_said(value: str, words: str) -> None:
    document = _document(("name", value))
    document["test_cases"][1]["steps"][0]["test_data"] = words
    assert f'name: "{value}"' in _cell(document)


def test_the_mark_is_under_the_digest_of_a_receipt_even_where_no_file_changes(tmp_path: Path) -> None:
    document = _valid()
    del document["test_cases"][1]["setup"]
    for row in document["source_requirements"]:
        row["text"] = "Требование без номера"  # a number would be in the Labels of a marked set
    old, new = planned_receipt(document, tmp_path), planned_receipt(document, tmp_path, setup_shown=True)
    assert old.csv_sha256 == new.csv_sha256 and orchestrate._receipt_digest(old) != orchestrate._receipt_digest(new)
    assert "setup_shown" not in orchestrate._receipt_json(old) and orchestrate._receipt_json(new)["setup_shown"] is True
    assert orchestrate._readback_rows(new, document) == [] == orchestrate._readback_rows(old, document)


def _reviewable() -> dict[str, Any]:
    """The one-case document of the review fixtures, its case prepared by a declared capability."""
    document = automated_document()
    document["schema_version"] = "1.2.0"
    document["operation_capabilities"].append(next(item for item in with_setup()["operation_capabilities"] if item["capability_id"] == "CAP-B1-prepare"))
    case = document["test_cases"][0]
    case["preconditions"], case["setup"] = [LINE], _valid()["test_cases"][1]["setup"]
    return document


def test_the_set_a_review_accepts_shows_the_data_and_is_compared_as_it_was_built(tmp_path: Path) -> None:
    from tests.helpers_review import reviewer_protocol_inputs
    from tests.helpers_run import self_review_run
    from tools import pilot_state

    run_root, attempt_id = self_review_run(tmp_path, "cases-only-v1", flag=False)
    document, bundle = _reviewable(), run_root / "bundle"
    session, package, review, receipt = reviewer_protocol_inputs(document, run_root, attempt_id, bundle_root=bundle)
    for written in bundle.iterdir():  # the helper leaves the set as a version before the mark wrote it
        written.unlink()
    assert receipt.setup_shown == PRINTED_NOW
    review_steps.orchestrate_revision(document, receipt, package, session, review, bundle, run_root=run_root, attempt_id=attempt_id)
    effective = pilot_state.read_effective_canonical(run_root, attempt_id)["effective_bundle_receipt"]
    data = next(bundle.glob("*.zephyr-scale.csv")).read_bytes()
    assert effective["setup_shown"] == PRINTED_NOW and 'records: ""alice-7""' in data.decode("utf-8-sig")
    assert 'records: "alice-7"' in next(bundle.glob("*.md")).read_text(encoding="utf-8")
    assert orchestrate.published_csv_of(run_root, attempt_id, document, effective) == data
    assert orchestrate.published_csv(run_root, attempt_id, document, PROFILE) != data  # without a receipt: as a set before the mark


def test_the_csv_of_a_choice_and_of_the_cases_written_anew_keep_the_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_run import new_run
    from tools import carry
    from tools.case_selection import Published, derive

    run_root, attempt_id = new_run(tmp_path)
    document = _valid()
    kept = document["test_cases"][1]["case_id"]
    receipt = {"csv_profile": PROFILE, "setup_shown": True}
    published = Published(tmp_path, run_root, attempt_id, {"attempts": []}, document, receipt, run_root / "full.csv")
    monkeypatch.setattr(carry, "written_anew", lambda *args: [kept])
    chosen, anew, _rows = derive(published, [document["test_cases"][0]["case_id"]])
    assert 'records: ""alice-7""' in chosen.decode("utf-8-sig") and 'records: ""alice-7""' in anew.decode("utf-8-sig")
    (run_root / "published").mkdir(exist_ok=True)
    written = review_steps._write_new_only(run_root, attempt_id, document, PROFILE, None, True)
    assert written and 'records: ""alice-7""' in next((run_root / "published").glob("*.csv")).read_bytes().decode("utf-8-sig")


# --- what a live run showed (23.12): the addition glued to the line, two items of a list that read alike ------------------------


@pytest.mark.parametrize(("line", "joined"), [("Заказ создан", "Заказ создан. "), ("Заказ создан.", "Заказ создан. "), ("Что дальше?", "Что дальше? "),
                                              ("Есть записи:", "Есть записи: "), ("Один; два;", "Один; два; ")])
def test_a_line_is_closed_before_its_data(line: str, joined: str) -> None:
    document = _document(("user", "bob7"), line=line)
    full = joined + 'Данные подготовки: user: "bob7".'
    assert _cell(document) == full and "- " + full in _md(document)


def _registered(*items: dict[str, Any], said: str = "Блюпринт зарегистрирован с префиксами /a и /b") -> str:
    return _cell(_document(("register", list(items)), line=said))


def test_items_that_read_alike_show_what_they_differ_in() -> None:
    cell = _registered({"blueprint": "page", "on": "app", "prefix": "/a"}, {"blueprint": "page", "on": "app", "prefix": "/b"})
    assert cell.endswith('register: (blueprint: "page", on: "app", prefix: "/a") (blueprint: "page", on: "app", prefix: "/b").'), cell


def test_a_difference_the_words_say_is_shown_beside_what_is_not_said() -> None:
    cell = _registered({"mode": "fast", "options": {"prefix": "/a"}}, {"mode": "fast", "options": {"prefix": "/b"}})
    assert cell.endswith('register: (mode: "fast", prefix: "/a") (mode: "fast", prefix: "/b").'), cell


def test_items_alike_in_fact_are_written_once_and_counted() -> None:
    cell = _registered({"mode": "fast"}, {"mode": "slow"}, {"mode": "fast"})
    assert cell.endswith('register: ×2 (mode: "fast") (mode: "slow").'), cell


def test_items_that_differ_in_a_password_alone_stay_two() -> None:
    cell = _registered({"user": "u", "password": _WORD}, {"user": "u", "password": _WORD + "x"})
    assert "×2" not in cell and _WORD not in cell and cell.count('user: "u"') == 2, cell
