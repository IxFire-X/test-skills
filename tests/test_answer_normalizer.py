"""v0.9 B4: the mechanics of the form of an answer the code mends before the checks (tools.answer_normalizer) — each rule beside what stays refused."""
from __future__ import annotations

import json
from copy import deepcopy
from http import HTTPStatus
from pathlib import Path

import pytest

from tests.test_api_cli import _api, _marker_run, _marker_value
from tests.test_http_mechanics import _body, _codes, _laid, _step, _text
from tools import api, stage_steps, step_size
from tools.answer_normalizer import with_marker_separators
from tools.batch_assembly import fill_fragment_mechanics, fill_rework_mechanics
from tools.json_cli import jsonl_rows

_INTEGER = {"kind": "json", "type": "integer"}
_NUMBER = {"kind": "json", "type": "number"}


def _sent(pointer: str, source: dict, semantic_type: dict = _INTEGER) -> dict:
    provenance = {} if source["kind"] == "literal" else {"type_provenance": ["test"]}
    return {"target": {"location": "body", "pointer": pointer}, "source": source, "semantic_type": semantic_type, **provenance}


def _request(test_data: str, *inputs: dict, key: str = "") -> tuple[dict, list[str]]:
    return _laid({**_step("/owners", inputs=list(inputs)), "test_data": test_data}, key=key)


def _data(document: dict) -> str:
    return document["test_cases"][0]["steps"][0]["test_data"]


_OWNER = {"kind": "environment", "name": "OWNER_ID"}


def test_a_value_shown_for_a_non_literal_input_becomes_the_name_of_its_field_and_no_other_byte_changes() -> None:
    written = '{\n    "ownerId": 42,\n    "pets": [\n        {\n            "id": "7",\n            "weight": 1.50\n        }\n    ]\n}'
    document, summary = _request(written, _sent("/ownerId", _OWNER), _sent("/pets/0/id", _OWNER),
                                 _sent("/pets/0/weight", {"kind": "literal", "value": 1.5}, _NUMBER))
    assert _data(document) == written.replace("42", '"<ownerId>"').replace('"7"', '"<id>"') and "http_body_placeholder ×1" in summary
    assert not [code for code in _codes(document) if code.startswith("SEMANTIC_HUMAN_BODY")]


def test_a_container_of_a_non_literal_input_stays_refused() -> None:
    written = '{\n  "owner": {\n    "id": 42\n  }\n}'
    document, summary = _request(written, _sent("/owner", _OWNER, {"kind": "json", "type": "object"}))
    assert _data(document) == written and not any(name.startswith("http_body_placeholder") for name in summary)
    assert "SEMANTIC_HUMAN_BODY_OPAQUE_CONTAINER" in _codes(document)


def test_a_literal_that_differs_stays_refused() -> None:
    written = '{\n  "id": 42\n}'
    document, _summary = _request(written, _sent("/id", {"kind": "literal", "value": 7}))
    assert _data(document) == written and "SEMANTIC_HUMAN_BODY_LITERAL_MISMATCH" in _codes(document)


@pytest.mark.parametrize("written", ["Ответ.\nHTTP 200 Ok.", "Ответ.\n\nHTTP 200", "Ответ.", "Ответ.\n\nHTTP/1.1 200 OK"])
def test_the_status_line_is_laid_out_as_the_check_asks(written: str) -> None:
    document, summary = _laid(_step("/owners", text=written))
    assert _text(document) == "Ответ.\n\nHTTP 200 OK" and "http_status_line ×1" in summary and _codes(document) == []


def test_a_missing_status_line_goes_before_the_response_body() -> None:
    document, _summary = _laid(_step("/owners", _body("/id"), text='Ответ.\n\nПример тела:\n{\n  "id": "<id>"\n}'))
    assert _text(document) == 'Ответ.\n\nHTTP 200 OK\n\nПример тела:\n{\n  "id": "<значение присутствующего поля>"\n}' and _codes(document) == []


@pytest.mark.parametrize("written", [
    "Ответ.\n\nHTTP 404 Not Found",  # another code on the line
    "Ответ.\n\nHTTP 200 Created",  # the reason of another code
    "Ответ.\n\nHTTP 200 OK — список возвращён",  # words of the model on the line
    "Ответ.\n\nHTTP 200 OK with the owner list",  # words of the model after the reason, in Latin letters too
    "Вернётся ошибка 404.",  # another code in the prose, no line
    "HTTP 200 OK",  # no observable result
])
def test_a_status_line_the_code_cannot_mend_stays_as_written(written: str) -> None:
    document, summary = _laid(_step("/owners", text=written))
    assert _text(document) == written and not any(name.startswith("http_status_line") for name in summary)
    assert "SEMANTIC_HUMAN_HTTP_RESULT_FORMAT" in _codes(document)


# the codes RFC 9110 gave a new name: the name of Python 3.11 first — the one the package writes itself — then the others
_RENAMED = {413: ("Request Entity Too Large", "Content Too Large", "Payload Too Large"), 414: ("Request-URI Too Long", "URI Too Long"),
            416: ("Requested Range Not Satisfiable", "Range Not Satisfiable"), 422: ("Unprocessable Entity", "Unprocessable Content")}
_NAMES = [(code, name) for code, names in _RENAMED.items() for name in names]


def _status_step(code: int, text: str) -> dict:
    step = _step("/owners", text=text)
    step["expectations"][0]["assertions"][0]["expected"] = {"kind": "literal", "value": code}
    return step


@pytest.fixture(params=[0, 1], ids=["old names", "new names"])
def table_of_python(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """``HTTPStatus`` with the names of Python 3.11, then with those of 3.13."""
    for code, names in _RENAMED.items():
        monkeypatch.setattr(HTTPStatus(code), "phrase", names[request.param])


@pytest.mark.parametrize(("code", "name"), _NAMES)
def test_each_name_of_a_renamed_status_is_accepted_and_kept(table_of_python: None, code: int, name: str) -> None:
    document, summary = _laid(_status_step(code, f"Отказ.\n\nHTTP {code} {name}"))
    assert _text(document) == f"Отказ.\n\nHTTP {code} {name}" and _codes(document) == [] and not any(row.startswith("http_status_line") for row in summary)


@pytest.mark.parametrize(("code", "name"), _NAMES)
def test_a_mended_line_keeps_the_name_the_model_chose(table_of_python: None, code: int, name: str) -> None:
    document, _summary = _laid(_status_step(code, f"Отказ.\nHTTP {code} {name.lower()}."))
    assert _text(document) == f"Отказ.\n\nHTTP {code} {name}" and _codes(document) == []


@pytest.mark.parametrize("written", ["Отказ.", "Отказ.\n\nHTTP {}"])
@pytest.mark.parametrize("code", _RENAMED)
def test_the_name_the_code_writes_itself_is_one_on_every_python(table_of_python: None, code: int, written: str) -> None:
    document, _summary = _laid(_status_step(code, written.format(code)))
    assert _text(document) == f"Отказ.\n\nHTTP {code} {_RENAMED[code][0]}" and _codes(document) == []


@pytest.mark.parametrize(("code", "name"), [(422, "Not Found"), (422, "Content Too Large"), (404, "Unprocessable Content"), (499, "unprocessable content.")])
def test_the_name_of_another_status_stays_refused(table_of_python: None, code: int, name: str) -> None:
    written = f"Отказ.\nHTTP {code} {name}"
    document, _summary = _laid(_status_step(code, written))
    assert _text(document) == written and "SEMANTIC_HUMAN_HTTP_RESULT_FORMAT" in _codes(document)


def test_a_missing_status_line_is_not_appended_where_the_status_is_checked_twice() -> None:
    step = _step("/owners", text="Ответ.")
    step["expectations"][0]["assertions"] *= 2
    document, summary = _laid(step)
    assert _text(document) == "Ответ." and not any(name.startswith("http_status_line") for name in summary)


def _root(operator: str, value: object) -> dict:
    return {"operator": operator, "actual": {"kind": "http_body", "pointer": "", "semantic_type": {"kind": "json", "type": "array"}, "type_provenance": ["test"]},
            "expected": {"kind": "literal", "value": value}}


@pytest.mark.parametrize(("check", "block"), [(_root("equals", ["a"]), '[\n  "a"\n]'), (_root("length_equals", 0), "[]")])
def test_a_body_checked_as_a_whole_gets_its_only_block(check: dict, block: str) -> None:
    document, summary = _laid(_step("/owners", check))
    assert _text(document) == f"Ответ.\n\nHTTP 200 OK\n\nПример тела:\n{block}" and "http_body_template ×1" in summary and _codes(document) == []


def test_a_block_of_the_whole_body_that_passes_its_check_stays_as_written() -> None:
    written = 'Ответ.\n\nHTTP 200 OK\n["a", "b"]'
    document, _summary = _laid(_step("/owners", _root("equals", ["a", "b"]), text=written))
    assert _text(document) == written and _codes(document) == []


def test_a_block_of_the_whole_body_that_contradicts_its_check_is_replaced() -> None:
    document, summary = _laid(_step("/owners", _root("equals", ["a"]), text='Ответ.\n\nHTTP 200 OK\n["x"]'))
    assert _text(document) == 'Ответ.\n\nHTTP 200 OK\n\nПример тела:\n[\n  "a"\n]' and "http_body_replaced ×1" in summary and _codes(document) == []


def test_another_length_of_the_whole_body_stays_refused() -> None:
    document, _summary = _laid(_step("/owners", _root("length_equals", 2)))
    assert _text(document) == "Ответ.\n\nHTTP 200 OK" and "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING" in _codes(document)


def test_a_wrong_display_order_inside_a_case_becomes_the_position() -> None:
    step = _step("/owners")
    step["display_order"], step["expectations"][0]["display_order"] = 5, "1"
    document, summary = _laid(step)
    assert document["test_cases"][0]["steps"][0]["display_order"] == 1 and "display_order_fixed ×2" in summary and _codes(document) == []


def test_a_case_of_the_rework_keeps_its_own_display_order() -> None:
    document, _summary = _laid(_step("/owners"))
    case = {**document["test_cases"][0], "display_order": 7}
    case["steps"][0]["display_order"] = 3
    filled, summary = fill_rework_mechanics({"status": "COMPLETE", "test_cases": [case]})
    assert filled["test_cases"][0]["display_order"] == 7 and filled["test_cases"][0]["steps"][0]["display_order"] == 1 and "display_order_fixed ×1" in summary
    del case["display_order"]
    assert "display_order" not in fill_rework_mechanics({"status": "COMPLETE", "test_cases": [case]})[0]["test_cases"][0]


def test_an_imported_case_keeps_its_texts_and_orders_are_still_the_positions() -> None:
    step = {**_step("/owners", text="Ответ.", inputs=[_sent("/ownerId", _OWNER)]), "test_data": '{\n  "ownerId": 42\n}'}
    document, summary = _laid(step, key="OWN-T1", own=True)
    assert _text(document) == "Ответ." and _data(document) == '{\n  "ownerId": 42\n}' and not any(name.startswith("http_") for name in summary)


def test_a_body_no_check_says_stays_for_the_tester_to_compare() -> None:
    blocked = {"code": "UNRESOLVED_ASSERTION", "field_path": "/expectations/0/assertions"}
    written = 'Заказ создан.\n\nПример тела:\n{\n  "total": 1500,\n  "status": "NEW"\n}\n\nHTTP 200 OK'
    step = _step("/orders", text=written)
    step["expectations"][0]["assertions"] = []
    assert "1500" not in _text(_laid(deepcopy(step))[0])  # nothing says the check was given up: the example is the model's
    document, summary = _laid({**step, "automation_blockers": [blocked]})
    assert _text(document) == written and not any(name.startswith("http_body") for name in summary)


def test_what_the_code_laid_out_comes_again_the_same() -> None:
    document, _summary = _request('{\n  "ownerId": 42\n}', _sent("/ownerId", _OWNER))
    fragment = {"status": "COMPLETE", "requirements": [], "test_cases": [deepcopy(document["test_cases"][0])], "diagnostics": []}
    again, summary = fill_fragment_mechanics(fragment)
    assert again == fragment and summary == []


@pytest.mark.parametrize("dash", ["-", "--", "–"])
def test_the_separator_of_a_marker_warning_is_mended(dash: str) -> None:
    value, summary = with_marker_separators({"warnings": [f"src/a.py {dash} нет проверки - совсем", "src/b.py — уже так - и так"]})
    assert value["warnings"] == ["src/a.py — нет проверки - совсем", "src/b.py — уже так - и так"] and summary == ["warning_separator ×1"]


@pytest.mark.parametrize("note", [
    "SREQ-0001 сценарий (docs/a.md#1) — нет наблюдаемого результата — кейс — что видит человек?",
    "SREQ-0002 вопрос статус (docs/a.md:2) — статус отказа не назван — какой статус?",
    "SREQ-0003 вопрос (docs/a.md:3) — порядок Home — tag — Your Feed не сказан — какой порядок?",
], ids=["gap", "question", "question-with-dashes-of-its-own"])
@pytest.mark.parametrize("dash", ["-", "--", "–"])
def test_every_separator_of_a_note_of_a_requirement_is_mended(dash: str, note: str) -> None:
    value, _summary = with_marker_separators({"warnings": [note.replace(" — ", f" {dash} ")]})
    assert value["warnings"] == [note]


@pytest.mark.parametrize("line", ["SREQ-0001 (docs/a.md:1) - статус - не назван", "src/a.py - нет проверки - что ждать - какой статус?"], ids=["no-question", "no-requirement"])
def test_only_the_first_separator_of_any_other_line_is_mended(line: str) -> None:
    value, _summary = with_marker_separators({"warnings": [line]})
    assert value["warnings"] == [line.replace(" - ", " — ", 1)]


def test_a_warning_with_no_separator_stays_for_the_check() -> None:
    value = {"warnings": ["src/a.py: нет проверки", "src/a-b.py"]}
    assert with_marker_separators(value) == (value, [])


def test_a_marker_answer_with_a_byte_order_mark_and_a_hyphen_is_taken(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt_id, _digests = _marker_run(tmp_path)
    assert _api(["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"], capsys)[0] == 0
    value = _marker_value()
    value["warnings"] = [warning.replace(" — ", " - ") for warning in value["warnings"]]
    stage_steps.slot(root, "context-marker:baseline").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8-sig")
    code, answer = _api(["submit", "--run-root", str(root), "--stage", "context-marker:baseline"], capsys)
    assert code == 0 and "warning_separator ×1" in answer["result"]["filled"], answer
    assert jsonl_rows(root / step_size.OUTPUT_SIZES)[-1]["filled"] == answer["result"]["filled"]  # counted for the measurement


def test_a_json_cut_after_a_byte_order_mark_is_still_named(tmp_path: Path) -> None:
    path = tmp_path / "answer.json"
    path.write_text('{"a": [1, 2', encoding="utf-8-sig")
    with pytest.raises(ValueError, match="MODEL_OUTPUT_TRUNCATED"):
        api._load_answer(str(path), tmp_path)


def _checked(operator: str, expected: dict) -> tuple[dict, list[str]]:
    """The check of a step header as the code lays it out in a fragment, and what it says it changed."""
    assertion = {"actual": {"kind": "http_header", "name": "Location"}, "operator": operator, "expected": dict(expected)}
    step = {**_step("/owners"), "expectations": [{"text": "Адрес карточки.", "assertions": [assertion]}]}
    filled, summary = fill_fragment_mechanics({"status": "COMPLETE", "requirements": [], "test_cases": [{"case_id": "TC-B1-001", "steps": [step]}]})
    return filled["test_cases"][0]["steps"][0]["expectations"][0]["assertions"][0]["expected"], summary


def test_a_string_given_to_matches_is_taken_as_its_pattern() -> None:
    expected, summary = _checked("matches", {"kind": "literal", "value": "^/owners/\\d+$"})
    assert expected == {"kind": "regex", "dialect": "portable-regex-v1", "pattern": "^/owners/\\d+$"} and "matches_pattern ×1" in summary


@pytest.mark.parametrize(("operator", "expected"), [
    ("matches", {"kind": "literal", "value": 7}),
    ("matches", {"kind": "literal", "value": ""}),
    ("matches", {"kind": "environment", "name": "LOCATION"}),
    ("contains", {"kind": "literal", "value": "/owners/"}),
], ids=["a number", "nothing", "no literal", "another operator"])
def test_no_other_expected_value_is_made_a_pattern(operator: str, expected: dict) -> None:
    taken, summary = _checked(operator, expected)
    assert taken == expected and not [item for item in summary if item.startswith("matches_pattern")]
