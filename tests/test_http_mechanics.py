"""q2: what the code lays out for an HTTP step — the response template, the type of a path value — and what it still leaves to the check."""
from __future__ import annotations

import json
from typing import Any

import pytest

from tests.test_automation_revision_budget import automated_document
from tools.answer_normalizer import body_rows, http_body_template
from tools.batch_assembly import fill_fragment_mechanics
from tools.canonical_document import _human_http_alignment, validate_canonical_document

_BASE = {"kind": "environment", "name": "BASE_URL", "provenance": ["test"]}
_STATUS = {"operator": "equals", "actual": {"kind": "http_status"}, "expected": {"kind": "literal", "value": 200}}


def _body(pointer: str, operator: str = "exists", expected: Any = None) -> dict:
    row = {"operator": operator, "actual": {"kind": "http_body", "pointer": pointer, "semantic_type": {"kind": "json", "type": "string"}, "type_provenance": ["test"]}}
    return {**row, "expected": {"kind": "literal", "value": expected}} if operator == "equals" else row


def _step(path: str, *assertions: dict, inputs: list | None = None, outputs: list | None = None, text: str = "Ответ.\n\nHTTP 200 OK") -> dict:
    return {"action": f"GET {path}", "test_data": "Тело запроса отсутствует.",
            "operation": {"kind": "http", "binding_profile": "http-binding-v1", "base_url_source": _BASE, "method": "GET", "path": path},
            "inputs": inputs or [], "outputs": outputs or [], "expectations": [{"text": text, "assertions": [dict(_STATUS), *assertions]}]}


def _path_input(source: dict) -> list:
    return [{"target": {"location": "path", "name": "ownerId"}, "source": source}]


def _laid(*steps: dict, key: str = "", own: bool = False) -> tuple[dict, list[str]]:
    """A document whose one case has the lean steps, laid out by the code as submit does."""
    document = automated_document()
    case = document["test_cases"][0]
    case["steps"] = list(steps)
    case["management"]["external_keys"] = {"zephyr_scale": key} if key else {}
    laid, summary = fill_fragment_mechanics({"status": "COMPLETE", "requirements": [], "test_cases": [case]}, own={case["case_id"]} if own else ())
    document["test_cases"][0] = laid["test_cases"][0]
    return document, summary


def _text(document: dict) -> str:
    return document["test_cases"][0]["steps"][0]["expectations"][0]["text"]


def _codes(document: dict) -> list[str]:
    return [item["code"] for item in validate_canonical_document(document)]


def test_an_integer_literal_may_stand_in_a_path() -> None:
    document, _summary = _laid(_step("/owners/{ownerId}", inputs=_path_input({"kind": "literal", "value": 7})))
    assert _codes(document) == []


def test_an_integer_output_of_an_earlier_step_may_stand_in_a_path_with_its_type_unchanged() -> None:
    created = {"output_id": "ownerId", "source": {"kind": "http_body", "pointer": "/id"}, "semantic_type": {"kind": "json", "type": "integer"}, "type_provenance": ["test"]}
    document, _summary = _laid(_step("/owners", outputs=[created]),
                               _step("/owners/{ownerId}", inputs=_path_input({"kind": "step_output", "step_id": "STEP-batch-a-001-01", "output_id": "ownerId"})))
    assert _codes(document) == []
    assert document["test_cases"][0]["steps"][1]["inputs"][0]["semantic_type"] == {"kind": "json", "type": "integer"}


def test_an_object_may_not_stand_in_a_path() -> None:
    document, _summary = _laid(_step("/owners/{ownerId}", inputs=_path_input({"kind": "literal", "value": {"id": 7}})))
    assert _codes(document) == ["SEMANTIC_TARGET_TYPE"]


def test_the_code_lays_out_the_response_template_from_the_assertions() -> None:
    document, summary = _laid(_step("/owners", _body("/lastName", "equals", "Davis"), _body("/id")))
    assert "http_body_template ×1" in summary
    assert _text(document) == 'Ответ.\n\nHTTP 200 OK\n\nПример тела:\n{\n  "lastName": "Davis",\n  "id": "<значение присутствующего поля>"\n}'
    assert _codes(document) == []


def test_an_array_of_the_assertions_becomes_a_json_array() -> None:
    document, _summary = _laid(_step("/owners", _body("/items/0/name"), _body("/items/1/name")))
    assert _text(document).endswith('"items": [\n    {\n      "name": "<значение присутствующего поля>"\n    },\n    {\n      "name": "<значение присутствующего поля>"\n    }\n  ]\n}')
    assert _codes(document) == []


def test_the_block_the_model_wrote_is_replaced_by_the_one_of_the_checks() -> None:
    written = 'Ответ.\n\nHTTP 200 OK\n{\n  "id": "<идентификатор>",\n  "name": "Davis",\n  "city": "Madison"\n}'
    document, summary = _laid(_step("/owners", _body("/name", "equals", "Davis"), text=written))
    assert _text(document) == 'Ответ.\n\nHTTP 200 OK\n\nПример тела:\n{\n  "name": "Davis"\n}' and "http_body_replaced ×1" in summary
    assert _codes(document) == []


def test_an_expectation_with_no_check_of_the_body_has_no_block() -> None:
    document, summary = _laid(_step("/owners", text='Владелец удалён.\n\nHTTP 200 OK\n{\n  "id": "<идентификатор>"\n}'))
    assert _text(document) == "Владелец удалён.\n\nHTTP 200 OK" and "http_body_removed ×1" in summary


def test_two_blocks_the_model_wrote_become_the_one_of_the_checks() -> None:
    block = 'Пример тела:\n{\n  "id": "<значение присутствующего поля>"\n}'
    document, _summary = _laid(_step("/owners", _body("/id"), text=f"Ответ.\n\nHTTP 200 OK\n\n{block}\n\n{block}"))
    assert _text(document) == f"Ответ.\n\nHTTP 200 OK\n\n{block}" and _codes(document) == []


def test_the_label_of_the_exact_body_goes_with_the_block_the_model_wrote() -> None:
    written = 'Ответ.\n\nHTTP 200 OK\n\nОжидаемое тело:\n{\n  "id": "<идентификатор>"\n}'
    document, _summary = _laid(_step("/owners", _body("/id"), text=written))
    assert _text(document) == 'Ответ.\n\nHTTP 200 OK\n\nПример тела:\n{\n  "id": "<значение присутствующего поля>"\n}'


def test_a_pointer_the_step_takes_into_an_output_stays_in_the_block() -> None:
    taken = {"output_id": "ownerId", "source": {"kind": "http_body", "pointer": "/id"}, "semantic_type": {"kind": "json", "type": "string"}, "type_provenance": ["test"]}
    document, _summary = _laid(_step("/owners", _body("/name", "equals", "Davis"), outputs=[taken], text='Ответ.\n\nHTTP 200 OK\n{"name": "Davis", "city": "Madison"}'))
    assert _text(document).endswith('{\n  "name": "Davis",\n  "id": "<значение присутствующего поля>"\n}')


def test_a_row_the_descendants_imply_is_not_shown() -> None:
    length = {"operator": "length_equals", "actual": {"kind": "http_body", "pointer": "/items"}, "expected": {"kind": "literal", "value": 2}}
    template = http_body_template(body_rows({}, [_body("/items", "exists"), length, _body("/items/0/name"), _body("/items/1/name")]))
    assert template is not None and template.count("<значение присутствующего поля>") == 2


def test_a_length_the_indexes_below_do_not_give_is_left_to_the_check() -> None:
    length = {"operator": "length_equals", "actual": {"kind": "http_body", "pointer": "/items"}, "expected": {"kind": "literal", "value": 3}}
    assert http_body_template(body_rows({}, [length, _body("/items/0/name"), _body("/items/1/name")])) is None


def test_the_text_the_code_cannot_lay_out_stays_as_the_model_wrote_it() -> None:
    written = 'Ответ.\n\nHTTP 200 OK\n[\n  "a"\n]'
    document, summary = _laid(_step("/owners", _body("", "exists"), text=written))
    assert _text(document) == written and not any("http_body" in name for name in summary)


def test_a_bracket_line_that_is_no_json_leaves_the_text_alone() -> None:
    written = 'Ответ.\n\nHTTP 200 OK\n{ "id": 1'
    document, summary = _laid(_step("/owners", _body("/id"), text=written))
    assert _text(document) == written and not any("http_body" in name for name in summary)


def test_the_example_of_a_text_the_code_laid_out_comes_again_the_same() -> None:
    first, _summary = _laid(_step("/owners", _body("/lastName", "equals", "Davis"), _body("/id")))
    again, summary = _laid(first["test_cases"][0]["steps"][0])
    assert _text(again) == _text(first) and not any("http_body" in name for name in summary)


@pytest.mark.parametrize("pointers", [[""], ["/items/1"]])
def test_a_shape_that_is_not_the_only_one_is_left_to_the_check(pointers: list[str]) -> None:
    document, summary = _laid(_step("/owners", *[_body(pointer) for pointer in pointers]))
    assert _text(document) == "Ответ.\n\nHTTP 200 OK" and "http_body_template ×1" not in summary
    assert _codes(document) == ["SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING"]


@pytest.mark.parametrize("value", [None, "Davis"])
@pytest.mark.parametrize("turn", [1, -1])
def test_a_field_that_is_there_and_equals_a_value_is_shown_by_the_value(value: Any, turn: int) -> None:
    document, _summary = _laid(_step("/owners", *[_body("/bio"), _body("/bio", "equals", value)][::turn]))
    assert _text(document).endswith('Пример тела:\n{\n  "bio": ' + ("null" if value is None else f'"{value}"') + "\n}")
    assert not [code for code in _codes(document) if code.startswith("SEMANTIC_HUMAN")]


@pytest.mark.parametrize(("pointer", "literal"), [("/bio", None), ("", {"bio": None}), ("/bio", "Davis")])
def test_a_field_another_check_gives_a_value_needs_no_placeholder(pointer: str, literal: Any) -> None:
    shown = literal if isinstance(literal, dict) else {"bio": literal}
    text = "Ответ.\n\nHTTP 200 OK\n\n" + json.dumps(shown, ensure_ascii=False, indent=2)
    document, _summary = _laid(_step("/owners", _body("/bio"), _body(pointer, "equals", literal), text=text), own=True)
    assert _text(document) == text and "SEMANTIC_HUMAN_EXPECTATION_PLACEHOLDER" not in _codes(document)


def test_two_values_of_one_field_are_left_to_the_check() -> None:
    assert http_body_template(body_rows({}, [_body("/bio", "equals", "a"), _body("/bio", "equals", "b")])) is None


@pytest.mark.parametrize("key", ["PC-T7", ""], ids=["a Key", "no Key yet"])
def test_the_text_of_an_imported_case_stays_as_the_human_wrote_it(key: str) -> None:
    written = 'Ответ.\n\nHTTP 200 OK\n{\n  "id": 1,\n  "city": "Madison"\n}'
    document, summary = _laid(_step("/owners", _body("/id"), text=written), key=key, own=True)
    assert _text(document) == written and not any("http_body" in name for name in summary)


def test_a_second_json_block_in_an_http_expectation_is_refused() -> None:
    block = 'Пример тела:\n{\n  "id": "<значение присутствующего поля>"\n}'
    step = {"operation": {"kind": "http"}, "manual_only": False, "inputs": [], "automation_blockers": [], "test_data": "Тело запроса отсутствует.",
            "expectations": [{"text": f"Ответ.\n\n{block}\n\n{block}", "assertions": [_body("/id")]}]}
    diagnostics: list[dict] = []
    _human_http_alignment(step, (), diagnostics)
    assert [item["code"] for item in diagnostics] == ["SEMANTIC_HUMAN_EXPECTATION_BODY_DUPLICATE"]


# A response body can be one value — the number of the articles a delete removed, ``true``, ``null``: the code lays it out under the label, and the check reads it.


def _one(operator: str, expected: Any, kind: str = "integer") -> dict:
    row = _body("", "equals", expected)
    row["actual"]["semantic_type"] = {"kind": "json", "type": kind}
    return {**row, "operator": operator}


def _example(value: str, prose: str = "Ответ.\n\nHTTP 200 OK") -> str:
    return f"{prose}\n\nПример тела:\n{value}"


@pytest.mark.parametrize(("value", "kind"), [(1, "integer"), ("ok", "string"), (True, "boolean"), (False, "boolean"), (None, "null")])
def test_a_body_of_one_value_is_laid_out_and_accepted(value: Any, kind: str) -> None:
    document, _summary = _laid(_step("/articles", _one("equals", value, kind)))
    assert _codes(document) == [] and _text(document) == _example(json.dumps(value))


def test_a_body_that_contains_a_string_is_laid_out_as_that_string() -> None:
    document, _summary = _laid(_step("/pets", _one("contains", "Pet deleted", "string")))
    assert _codes(document) == [] and _text(document) == _example('"Pet deleted"')


@pytest.mark.parametrize("operator", ["matches", "exists", "length_equals"])
def test_no_example_is_made_up_from_another_check_of_the_body(operator: str) -> None:
    text = "Ответ.\n\nHTTP 200 OK"
    document, _summary = _laid(_step("/pets", _one(operator, 1, "string"), text=text))
    assert _text(document) == text


def test_a_contains_of_a_variable_is_not_laid_out() -> None:
    row = _one("contains", "", "string")
    row["expected"] = {"kind": "environment", "name": "MESSAGE"}
    document, _summary = _laid(_step("/pets", row))
    assert _text(document) == "Ответ.\n\nHTTP 200 OK"


def test_a_fuller_string_that_holds_the_literal_stays() -> None:
    text = _example('"Pet deleted: 7"')
    document, summary = _laid(_step("/pets", _one("contains", "Pet deleted", "string"), text=text))
    assert _text(document) == text and _codes(document) == [] and not any("http_body" in name for name in summary)


@pytest.mark.parametrize("written", ['"Pet removed"', "Pet deleted", "Pet removed", '{\n  "message": "Pet deleted"\n}'])
def test_a_block_that_does_not_pass_contains_is_replaced(written: str) -> None:
    document, summary = _laid(_step("/pets", _one("contains", "Pet deleted", "string"), text=_example(written)))
    assert _text(document) == _example('"Pet deleted"') and _codes(document) == [] and "http_body_replaced ×1" in summary


@pytest.mark.parametrize("tail", ["Пример тела:", "Пример тела: Pet deleted", "Ожидаемое тело:\nPet deleted"])
def test_a_label_with_no_json_does_not_stay_beside_the_block_of_the_code(tail: str) -> None:
    document, _summary = _laid(_step("/pets", _one("contains", "Pet deleted", "string"), text=f"Ответ.\n\nHTTP 200 OK\n\n{tail}"))
    assert _text(document) == _example('"Pet deleted"') and _codes(document) == []


def test_the_line_after_a_label_with_its_value_is_an_expectation_and_stays() -> None:
    document, _summary = _laid(_step("/pets", _one("contains", "Pet deleted", "string"), text="Ответ.\n\nHTTP 200 OK\n\nПример тела: Pet deleted\nСписок питомцев стал короче."))
    assert "Список питомцев стал короче." in _text(document) and _text(document).endswith('Пример тела:\n"Pet deleted"') and _codes(document) == []


def test_the_one_value_the_model_wrote_stays() -> None:
    document, summary = _laid(_step("/articles", _one("equals", 1), text=_example("1")))
    assert _text(document) == _example("1") and not any("http_body" in name for name in summary)


def test_another_value_the_model_wrote_is_replaced() -> None:
    document, _summary = _laid(_step("/articles", _one("equals", 1), text=_example("2")))
    assert _codes(document) == [] and _text(document) == _example("1")


def test_the_status_line_goes_above_the_one_value() -> None:
    document, _summary = _laid(_step("/articles", _one("equals", 1), text="Ответ.\n\nПример тела:\n1"))
    assert _codes(document) == [] and _text(document) == _example("1")


def test_a_body_checked_otherwise_takes_the_value_the_model_wrote() -> None:
    document, _summary = _laid(_step("/articles", _one("greater_than", 0), text=_example("2")))
    assert _codes(document) == [] and _text(document) == _example("2")


def test_a_value_without_the_label_is_no_body() -> None:
    document, _summary = _laid(_step("/articles", _one("greater_than", 0), text="Ответ.\n\nHTTP 200 OK\n\n2"))
    assert "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING" in _codes(document)


@pytest.mark.parametrize("text", ["Ответ.\n\nHTTP 200 OK", _example('""')])
def test_an_empty_string_is_no_body(text: str) -> None:  # an empty body is said by not_exists: the code writes nothing, and a written "" is not read
    document, _summary = _laid(_step("/articles", _one("equals", "", "string"), text=text))
    assert "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING" in _codes(document) and _text(document) == text


@pytest.mark.parametrize("first", ['{\n  "a": 1\n}', "Пример тела:\n3"])
def test_a_second_body_before_the_one_value_is_refused(first: str) -> None:
    document, _summary = _laid(_step("/articles", _one("greater_than", 0), text=_example("2", f"Ответ.\n\nHTTP 200 OK\n\n{first}")))
    assert "SEMANTIC_HUMAN_EXPECTATION_BODY_DUPLICATE" in _codes(document)


def _blocked(test_data: str, *inputs: dict, blocked: bool = True) -> list[str]:
    """The codes of a step that sends *test_data*, its status known, with the blocker of its inputs or without."""
    step = _step("/confirm", inputs=list(inputs))
    step["operation"]["method"], step["action"], step["test_data"] = "POST", "POST /confirm", test_data
    document, _summary = _laid(step)
    laid = document["test_cases"][0]["steps"][0]
    if blocked:
        laid["automation_blockers"] = [{"blocker_id": "BLOCK-batch-a-1", "code": "UNRESOLVED_INPUT_BINDING", "field_path": "/inputs", "reason": "Код приходит письмом.", "provenance": ["test"]}]
    return _codes(document)


_NAME = {"target": {"location": "body", "pointer": "/name"}, "source": {"kind": "literal", "value": "Ann"}}


def test_a_field_of_the_body_whose_source_is_unknown_is_blocked_honestly() -> None:
    both = '{\n  "name": "Ann",\n  "token": "<код из письма>"\n}'
    assert _blocked(both, _NAME) == []
    assert _blocked(both, _NAME, blocked=False) == ["SEMANTIC_HUMAN_BODY_UNBOUND"]


def test_a_field_with_a_known_value_is_not_hidden_behind_the_blocker() -> None:
    assert "SEMANTIC_SPURIOUS_BLOCKER" in _blocked('{\n  "name": "Ann",\n  "token": "<код из письма>"\n}')
    assert "SEMANTIC_SPURIOUS_BLOCKER" in _blocked('{\n  "name": "Ann"\n}', _NAME)
