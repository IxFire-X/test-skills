"""v0.11: the files of a published set are rebuilt byte for byte by the rule its receipt names (``setup_shown``).  A file of an old rule that comes out otherwise
is «ASSEMBLE_CSV_MISMATCH» for a person whose set is whole.  A red print here is a new rule number (``PRINTED_NOW`` + 1), never a new print."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_canon import document_codes, grouped
from tests.test_request_block import _in
from tools.case_projections import DEFAULT_PROFILE as PROFILE, PRINTED_NOW, _render_markdown_validated
from tools.publish_test_case_bundle import build_bundle


def _document() -> dict[str, Any]:
    """The example with what the rules print apart: a group with an empty variant, a setup by a project action, a run label in the address of a GET, two outputs of one
    name in one request."""
    document = grouped(("Anna", "", "Boris"), version="1.2.0")
    case = document["test_cases"][3]  # the second one of the example, after the three variants
    first = case["steps"][0]
    own = case["case_id"].removeprefix("TC-")
    case["setup"] = [{"setup_id": f"SETUP-{own}-01", "display_order": 1, "precondition_index": 0,
                      "operation": copy.deepcopy(first["operation"]), "inputs": [], "outputs": copy.deepcopy(first["outputs"])}]
    sent = next(given for own_case in document["test_cases"][3:] for step in own_case["steps"] if "params" in (given := {item["target"]["name"]: item["source"] for item in step["inputs"]}))
    sent["method"]["value"], sent["params"]["value"] = "GET", {"lastName": "Pilot<метка прогона>"}
    twice = next(item for item in document["test_cases"] if item["case_id"] == "TC-B1-053")["steps"]
    twice[1]["outputs"][1]["output_id"] = "ownerId"
    twice[3]["expectations"][0]["assertions"][1]["expected"]["output_id"] = "ownerId"
    twice[2]["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/owners/{a}/pets/{b}",
                             "base_url_source": {"kind": "environment", "name": "URL", "provenance": ["README"]}}
    twice[2]["inputs"] = [{**_in(order, {"location": "path", "name": name}, {"kind": "step_output", "step_id": step["step_id"], "output_id": "ownerId"}, "integer"),
                           "input_id": f"INPUT-B1-053-03-{order}"} for order, (name, step) in enumerate(zip("ab", twice), 1)]
    twice[2]["test_data"], [answer] = "Тело запроса отсутствует.", twice[2]["expectations"]
    answer["text"] = "Ответ получен.\n\nHTTP 200 OK"
    answer["assertions"] = [{**answer["assertions"][0], "actual": {"kind": "http_status"}, "expected": {"kind": "literal", "value": 200}}]
    return document


def _with_an_imported_variant() -> dict[str, Any]:
    """The group of the example with one case of a person's CSV: its own key, preconditions, priority and folder."""
    document = grouped(("Anna", "Boris", "Olga"))
    own = document["test_cases"][1]
    own["management"]["external_keys"], own["preconditions"], own["priority"] = {"zephyr_scale": "PC-T2"}, ["Своя строка из CSV."], "LOW"
    return document


def _with_a_common_line() -> dict[str, Any]:
    """The same with one precondition of every case; a request takes its address from a setup of that line and of an own line of its case, and its token from the second."""
    document = _document()
    counted = document["test_cases"][3]["setup"][0]
    named = next(step for own in document["test_cases"] for step in own["steps"] for output in step["outputs"] if output["semantic_type"].get("type") == "string")
    text = next(output for output in named["outputs"] if output["semantic_type"].get("type") == "string")
    for own in document["test_cases"]:
        own["preconditions"] = ["Стенд поднят.", *own["preconditions"]]
    counted["precondition_index"] = 1
    case = next(item for item in document["test_cases"] if item["case_id"] == "TC-B1-053")
    case["preconditions"].append("Есть визит.")
    case["setup"] = [{**copy.deepcopy(counted), "setup_id": "SETUP-B1-053-01", "precondition_index": 0},
                     {**copy.deepcopy(counted), "setup_id": "SETUP-B1-053-02", "display_order": 2, "precondition_index": len(case["preconditions"]) - 1, "operation": copy.deepcopy(named["operation"]), "outputs": [{**copy.deepcopy(text), "display_order": 1}]}]
    taken = [{"kind": "setup_output", "setup_id": "SETUP-B1-053-02", "output_id": text["output_id"]} for _ in range(2)]
    case["steps"][2]["inputs"] = [
        {**_in(1, {"location": "path", "name": "a"}, {"kind": "setup_output", "setup_id": "SETUP-B1-053-01", "output_id": "count"}, "integer"), "input_id": "INPUT-B1-053-03-1"},
        {**_in(2, {"location": "path", "name": "b"}, taken[0]), "input_id": "INPUT-B1-053-03-2"},
        {**_in(3, {"location": "header", "name": "Authorization"}, taken[1]), "input_id": "INPUT-B1-053-03-3"}]
    return document


def test_the_contract_of_the_receipt_knows_the_rule_of_today() -> None:
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "orchestrator-output.schema.json").read_text(encoding="utf-8"))
    assert PRINTED_NOW in schema["$defs"]["receipt"]["properties"]["setup_shown"]["enum"]


def test_the_documents_hold_what_the_rules_print_apart() -> None:
    assert document_codes(_document()) == document_codes(_with_an_imported_variant()) == document_codes(_with_a_common_line()) == []
    bundle = build_bundle(_document(), PROFILE, setup_shown=PRINTED_NOW)
    text = bundle.csv_bytes.decode("utf-8-sig")
    assert "Как подготовить" in text and "lastName=Pilot<метка прогона>" in text and "<td>(пусто)</td>" in bundle.preview_bytes.decode("utf-8")
    assert "/owners/{{ownerId}}/pets/{{ownerId_шаг2}}" in text


def _named(text: str) -> list[str]:
    return sorted(set(re.findall(r"подготовки к предусловию (\d)", text)))


def test_a_precondition_has_one_number_in_every_file() -> None:
    document = _with_a_common_line()
    [pre] = [case["preconditions"] for case in document["test_cases"] if case["case_id"] == "TC-B1-053"]
    bundle = build_bundle(document, PROFILE, setup_shown=PRINTED_NOW)
    page, csv = bundle.preview_bytes.decode("utf-8"), bundle.csv_bytes.decode("utf-8-sig")
    text = _render_markdown_validated(document, PROFILE, {"setup_shown": PRINTED_NOW, "setup_by_autotest": True}).payload.decode("utf-8")
    assert _named(page) == _named(csv) == _named(text) == ["1", "3"] and pre[2] == "Есть визит."
    assert "<ol><li>Стенд поднят." in page and "\n1. Стенд поднят." in text and "\n3. Есть визит." in text
    assert "Общие предусловия" not in page + text


def test_a_set_built_earlier_keeps_the_common_lines_apart() -> None:
    page = build_bundle(_with_a_common_line(), PROFILE, setup_shown=3).preview_bytes.decode("utf-8")
    assert "<h2>Общие предусловия</h2><ul><li>Стенд поднят.</li>" in page and "<ol>" not in page


@pytest.mark.parametrize("document, shown, mode_b, expected", [
    (_document, False, False, "a8b5d918cfd2 fe61e05aee2c"),  # v0.10.1 prints the same
    (_document, 3, False, "307c5993fda2 64574d275a29"),
    (_document, 3, True, "dab09963aad2 64574d275a29"),
    (_with_an_imported_variant, False, False, "c24a29951bc6 673ce6bc4919"),  # v0.10.1 too
    (_with_an_imported_variant, 3, False, "58e1fc4962f3 3cc683cbc849"),
    (_with_a_common_line, 3, False, "28edcb74621d 113900d39290"),
    (_document, 4, False, "307c5993fda2 1ad0e9bc6bd5"),  # v0.11.0 and the cut of v0.12 print the same
    (_document, 4, True, "dab09963aad2 05036907810a"),
    (_with_an_imported_variant, 4, False, "58e1fc4962f3 3cc683cbc849"),
    (_with_a_common_line, 4, False, "fa2d32670db2 8de63de2dca8"),
    (_with_a_common_line, 4, True, "dd886d0889cd ebcb6a8c0930"),
])
def test_a_set_of_a_rule_keeps_its_bytes(document: Callable[[], dict[str, Any]], shown: Any, mode_b: bool, expected: str) -> None:
    bundle = build_bundle(document(), PROFILE, mode_b=mode_b, setup_shown=shown)
    assert " ".join(hashlib.sha256(payload).hexdigest()[:12] for payload in (bundle.csv_bytes, bundle.preview_bytes)) == expected
