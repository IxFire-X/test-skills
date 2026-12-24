"""v0.11: the files of a published set are rebuilt byte for byte by the rule its receipt names (``setup_shown``).  A file of an old rule that comes out otherwise
is «ASSEMBLE_CSV_MISMATCH» for a person whose set is whole.  A red print here is a new rule number (``MARKS_KEPT`` + 1), never a new print."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_canon import document_codes, grouped
from tests.test_request_block import _in
from tools.case_projections import DEFAULT_PROFILE as PROFILE, MARKS_KEPT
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


def test_the_contract_of_the_receipt_knows_the_rule_of_today() -> None:
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "orchestrator-output.schema.json").read_text(encoding="utf-8"))
    assert MARKS_KEPT in schema["$defs"]["receipt"]["properties"]["setup_shown"]["enum"]


def test_the_documents_hold_what_the_rules_print_apart() -> None:
    assert document_codes(_document()) == document_codes(_with_an_imported_variant()) == []
    bundle = build_bundle(_document(), PROFILE, setup_shown=MARKS_KEPT)
    text = bundle.csv_bytes.decode("utf-8-sig")
    assert "Как подготовить" in text and "lastName=Pilot<метка прогона>" in text and "<td>(пусто)</td>" in bundle.preview_bytes.decode("utf-8")
    assert "/owners/{{ownerId}}/pets/{{ownerId_шаг2}}" in text


@pytest.mark.parametrize("document, shown, mode_b, expected", [
    (_document, False, False, "a8b5d918cfd2 fe61e05aee2c"),  # v0.10.1 prints the same
    (_document, 3, False, "bf5894691380 64574d275a29"),
    (_document, 3, True, "dab09963aad2 64574d275a29"),
    (_with_an_imported_variant, False, False, "c24a29951bc6 673ce6bc4919"),  # v0.10.1 too
    (_with_an_imported_variant, 3, False, "d8afdeb13535 3cc683cbc849"),
])
def test_a_set_of_a_rule_keeps_its_bytes(document: Callable[[], dict[str, Any]], shown: Any, mode_b: bool, expected: str) -> None:
    bundle = build_bundle(document(), PROFILE, mode_b=mode_b, setup_shown=shown)
    assert " ".join(hashlib.sha256(payload).hexdigest()[:12] for payload in (bundle.csv_bytes, bundle.preview_bytes)) == expected
