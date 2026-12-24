"""v0.11: the files of a published set are rebuilt byte for byte by the rule its receipt names (``setup_shown``).  A file of an old rule that comes out otherwise
is «ASSEMBLE_CSV_MISMATCH» for a person whose set is whole.  A red print here is a new rule number (``MARKS_KEPT`` + 1), never a new print."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import document_codes, grouped
from tools.case_projections import DEFAULT_PROFILE as PROFILE, MARKS_KEPT
from tools.publish_test_case_bundle import build_bundle


def _document() -> dict[str, Any]:
    """The example with what the rules print apart: a group with an empty variant, a setup by a project action, a run label in the address of a GET."""
    document = grouped(("Anna", "", "Boris"), version="1.2.0")
    case = document["test_cases"][3]  # the second one of the example, after the three variants
    first = case["steps"][0]
    own = case["case_id"].removeprefix("TC-")
    case["setup"] = [{"setup_id": f"SETUP-{own}-01", "display_order": 1, "precondition_index": 0,
                      "operation": copy.deepcopy(first["operation"]), "inputs": [], "outputs": copy.deepcopy(first["outputs"])}]
    sent = next(given for own_case in document["test_cases"][3:] for step in own_case["steps"] if "params" in (given := {item["target"]["name"]: item["source"] for item in step["inputs"]}))
    sent["method"]["value"], sent["params"]["value"] = "GET", {"lastName": "Pilot<метка прогона>"}
    return document


def _print(shown: Any, mode_b: bool) -> str:
    bundle = build_bundle(_document(), PROFILE, mode_b=mode_b, setup_shown=shown)
    return " ".join(hashlib.sha256(payload).hexdigest()[:12] for payload in (bundle.csv_bytes, bundle.preview_bytes))


def test_the_contract_of_the_receipt_knows_the_rule_of_today() -> None:
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "orchestrator-output.schema.json").read_text(encoding="utf-8"))
    assert MARKS_KEPT in schema["$defs"]["receipt"]["properties"]["setup_shown"]["enum"]


def test_the_document_holds_what_the_rules_print_apart() -> None:
    assert document_codes(_document()) == []
    bundle = build_bundle(_document(), PROFILE, setup_shown=MARKS_KEPT)
    text = bundle.csv_bytes.decode("utf-8-sig")
    assert "Как подготовить" in text and "lastName=Pilot<метка прогона>" in text and "<td>(пусто)</td>" in bundle.preview_bytes.decode("utf-8")


@pytest.mark.parametrize("shown, mode_b, expected", [
    (False, False, "f7e8b0dc1c42 04b9f5db2afd"),  # v0.10.1 prints the same
    (3, False, "7c9fbeb24803 2e1980693dfb"),
    (3, True, "3246fd56cf74 2e1980693dfb"),
])
def test_a_set_of_a_rule_keeps_its_bytes(shown: Any, mode_b: bool, expected: str) -> None:
    assert _print(shown, mode_b) == expected
