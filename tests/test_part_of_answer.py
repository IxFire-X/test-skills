"""The label over the body of a response: «Пример тела:» where the checks hold the whole of it, «Часть ответа:» where they hold some of its fields."""
from __future__ import annotations

import copy
import csv
import io
from typing import Any

import pytest

from tests.helpers_canon import document_codes
from tests.test_print_rule import _document as with_a_request
from tools.answer_normalizer import lay_out_http_step
from tools.canonical_document import _scalar_block
from tools.case_projections import DEFAULT_PROFILE as PROFILE, PRINTED_NOW, _render_markdown_validated, readable_expectation, step_texts
from tools.publish_test_case_bundle import build_bundle

WHOLE, PART = "Пример тела:", "Часть ответа:"


def _check(pointer: str, operator: str, value: Any = None) -> dict[str, Any]:
    return {"assertion_id": f"ASSERT-{pointer}-{operator}", "actual": {"kind": "http_body", "pointer": pointer}, "operator": operator,
            **({"expected": {"kind": "literal", "value": value}} if operator != "exists" else {})}


def _case(body: str, *checks: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    return {"steps": [{"step_id": "STEP-1", "display_order": 1, "action": "Отправить запрос", "test_data": "—", "operation": {"kind": "project_action"}, "inputs": [], "outputs": [],
                       "expectations": [{"expectation_id": "E", "text": f"Ответ получен.\n\n{WHOLE}\n{body}", "assertions": list(checks)}]}],
            "management": {"external_keys": {"zephyr_scale": key} if key else {}}}


def _said(case: dict[str, Any], mark: Any = PRINTED_NOW) -> str:
    return step_texts(case, mark)[0][2]


@pytest.mark.parametrize(("body", "checks", "label"), [
    ('{"id": 1}', [_check("/id", "equals", 1)], PART),
    ('{"id": 1}', [_check("", "equals", {"id": 1})], WHOLE),
    ("[]", [_check("", "length_equals", 0)], WHOLE),
    ('"Pet deleted"', [_check("", "equals", "Pet deleted")], WHOLE),
    ('"deleted"', [_check("", "contains", "deleted")], PART),
    ('[{"id": 1}]', [_check("", "length_equals", 1), _check("/0/id", "equals", 1)], PART),
], ids=["a-field", "the-whole", "empty-list", "one-word", "a-word-of-it", "a-field-of-a-list"])
def test_the_label_says_whether_the_checks_hold_the_whole_answer(body: str, checks: list[dict[str, Any]], label: str) -> None:
    assert _said(_case(body, *checks)) == f"Ответ получен.\n\n{label}\n{body}"


@pytest.mark.parametrize("mark", [False, 3, 4])
def test_a_set_built_earlier_keeps_the_label(mark: Any) -> None:
    assert WHOLE in _said(_case('{"id": 1}', _check("/id", "equals", 1)), mark)


def test_a_case_of_the_person_keeps_its_words() -> None:
    assert WHOLE in _said(_case('{"id": 1}', _check("/id", "equals", 1), key="PC-T1"))


def test_a_text_without_a_body_is_as_it_was() -> None:
    case = _case("", _check("/id", "exists"))
    case["steps"][0]["expectations"][0]["text"] = "HTTP 200 OK"
    assert _said(case) == "HTTP 200 OK"


def _document() -> dict[str, Any]:
    """The example of the print rules with a step whose answer is checked by one field; the text of it is the one the code lays out."""
    document = with_a_request()
    [step] = [step for case in document["test_cases"] for step in case["steps"] if step["operation"].get("kind") == "http"]
    [answer] = step["expectations"]
    field = {**copy.deepcopy(answer["assertions"][0]), "assertion_id": answer["assertions"][0]["assertion_id"][:-1] + "9", "actual": {"kind": "http_body", "pointer": "/id", "semantic_type": {"kind": "json", "type": "integer"}, "type_provenance": ["test"]}, "expected": {"kind": "literal", "value": 1}}
    answer["assertions"].append({**field, "display_order": 2} if "display_order" in field else field)
    lay_out_http_step(step, {})
    return document


def test_every_file_of_a_set_says_the_same_label() -> None:
    document = _document()
    assert document_codes(document) == [] and any(WHOLE in item["text"] for case in document["test_cases"] for step in case["steps"] for item in step["expectations"])
    bundle = build_bundle(document, PROFILE, setup_shown=PRINTED_NOW)
    text = _render_markdown_validated(document, PROFILE, {"setup_shown": PRINTED_NOW}).payload.decode("utf-8")
    files = [bundle.csv_bytes.decode("utf-8-sig"), bundle.preview_bytes.decode("utf-8"), text]
    assert [(PART in said, WHOLE in said) for said in files] == [(True, False)] * 3


def test_a_printed_answer_read_back_has_one_label_and_prints_the_same() -> None:
    document = _document()
    printed = build_bundle(document, PROFILE, setup_shown=PRINTED_NOW).csv_bytes
    cells = [row[-3] for row in csv.reader(io.StringIO(printed.decode("utf-8-sig")))][1:]
    again, at = copy.deepcopy(document), iter(cells)
    for case in again["test_cases"]:
        for step in case["steps"]:
            cell = next(at)
            if step["operation"].get("kind") == "http":
                step["expectations"][0]["text"] = cell
                lay_out_http_step(step, {})
    texts = [item["text"] for case in again["test_cases"] for step in case["steps"] for item in step["expectations"]]
    assert max(text.count(WHOLE) + text.count(PART) for text in texts) == 1
    assert build_bundle(again, PROFILE, setup_shown=PRINTED_NOW).csv_bytes == printed


def test_the_readers_know_the_label() -> None:
    assert _scalar_block(f"Ответ получен.\n\n{PART}\n\"deleted\"") is not None
    marked = f'Ответ.\n\n{PART}\n{{\n  "id": "<значение присутствующего поля>"\n}}'
    assert readable_expectation(marked, PRINTED_NOW) == "Ответ."


def test_the_words_of_a_case_with_a_key_come_back_as_they_were_printed() -> None:
    document = _document()
    [(case, step)] = [(case, step) for case in document["test_cases"] for step in case["steps"] if step["operation"].get("kind") == "http"]
    case["management"]["external_keys"]["zephyr_scale"] = "PC-T1"
    [answer] = step["expectations"]
    answer["text"] = answer["text"].replace(WHOLE, PART)  # our file of the last run, loaded into Zephyr and exported from it
    lay_out_http_step(step, {})
    assert PART in answer["text"] and WHOLE not in answer["text"] and PART in step_texts(case, PRINTED_NOW)[case["steps"].index(step)][2]


@pytest.mark.parametrize(("mark", "label"), [(PRINTED_NOW, PART), (4, WHOLE)])
def test_the_file_of_postman_says_the_label_of_its_set(mark: int, label: str) -> None:
    from tools.collection_postman import build, render

    document = _document()
    [step] = [step for case in document["test_cases"] for step in case["steps"] if step["operation"].get("kind") == "http"]
    step["expectations"][0]["assertions"][-1]["operator"] = "exists"  # nothing a script compares: the text is for the eye
    step["expectations"][0]["assertions"][-1].pop("expected")
    step["expectations"][0]["assertions"][0]["actual"] = {"kind": "http_body", "pointer": "/x", "semantic_type": {"kind": "json", "type": "integer"}, "type_provenance": ["test"]}
    step["expectations"][0]["assertions"][0].update(operator="matches", expected={"kind": "regex", "pattern": "(a+)+$"})
    text = render(build(document, mark)[0]).decode("utf-8")
    assert label in text and ({PART, WHOLE} - {label}).pop() not in text
