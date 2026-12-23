"""v0.11 (№ 155, r07): two variants whose texts are alike and whose path literal differs — the step showed the address of the first, the table the names of the design («C-zero») instead of the values.  The .md
gives the slot where the variants differ and the values they send; the .html and the CSV keep their bytes (the receipt holds the .html)."""
from __future__ import annotations

import copy
import json

from tests.helpers_canon import EXAMPLE, variant_rows
from tools.case_projections import _render_html_preview_validated, _render_markdown_validated

PROFILE = "zephyr-scale-step-row-24-v7"


def _document(*, precondition: tuple[str, str] | None = None) -> dict:
    """The first example case twice: the same texts, the literal of the path differs; the design names the two values only by their classes."""
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    document["schema_version"] = "1.1.0"
    first = document["test_cases"][0]
    requirement = next(item for item in document["requirements"] if item["requirement_id"] == first["requirement_ids"][0])
    requirement["design"] = {"parameters": [{"id": "P-owner", "name": "номер владельца", "valid": [], "invalid": [{"id": "C-zero"}, {"id": "C-neg"}]}]}
    step = first["steps"][0]
    step["operation"] = {"kind": "http", "method": "POST", "path": "/owners/{ownerId}/pets", "binding_profile": "http-binding-v1",
                         "base_url_source": {"kind": "environment", "name": "BASE_URL", "provenance": ["docs/api.md:3"]}}
    step["action"] = "Отправить POST /owners/{ownerId}/pets."
    step["inputs"] = [{"input_id": "INPUT-owner", "display_order": 1, "semantic_type": {"kind": "json", "type": "integer"}, "target": {"location": "path", "name": "ownerId", "sensitive": False},
                       "source": {"kind": "literal", "value": 0}}]
    second = copy.deepcopy(first)
    second["case_id"] = first["case_id"] + "-V1"
    second["steps"][0]["inputs"][0]["source"]["value"] = -1
    for part in second["steps"]:
        part["step_id"] += "-V1"
        for expectation in part["expectations"]:
            expectation["expectation_id"] += "-V1"
            for assertion in expectation["assertions"]:
                assertion["assertion_id"] += "-V1"
                for key in ("actual", "expected"):
                    if assertion.get(key, {}).get("kind") == "step_output":
                        assertion[key]["step_id"] += "-V1"
        for item in part["inputs"]:
            if item["source"]["kind"] == "step_output":
                item["source"]["step_id"] += "-V1"
    for case, kind in ((first, "C-zero"), (second, "C-neg")):
        case["param_group"] = "PG-owner"
        case["design_refs"] = [{"parameter": "P-owner", "class": kind}]
    if precondition:
        first["preconditions"] = [precondition[0], *first["preconditions"]]
        second["preconditions"] = [precondition[1], *second["preconditions"]]
    document["test_cases"] = [first, second, *document["test_cases"][1:]]
    for order, case in enumerate(document["test_cases"], 1):
        case["display_order"] = order
    return document


def _case(document: dict) -> str:
    text = _render_markdown_validated(document, PROFILE).payload.decode("utf-8")  # the rendering alone: the fixture is no whole canonical document
    return text.split("## ТК-1.", 1)[1].split("## ТК-2.", 1)[0]


def test_the_step_shows_a_slot_where_the_variants_send_different_values() -> None:
    case = _case(_document())
    assert "/owners/<номер владельца>/pets" in case and "/owners/0/pets" not in case, case


def test_the_table_gives_the_values_the_variants_send_not_the_names_of_the_design() -> None:
    case = _case(_document())
    rows = variant_rows(case)
    assert [row.split("|")[2].strip() for row in rows] == ["0", "-1"] and "C-zero" not in case, rows


def test_a_precondition_that_differs_has_its_slot_and_its_value_in_the_table() -> None:
    case = _case(_document(precondition=("Есть владелец 0.", "Есть владелец -1.")))
    assert "Есть владелец <номер владельца>." in case and "Есть владелец 0." not in case, case


def test_the_page_of_the_set_is_as_before() -> None:
    page = _render_html_preview_validated(_document(), PROFILE).payload.decode("utf-8")
    assert "/owners/0/pets" in page and "C-zero" in page  # the receipt of the set holds these bytes


def test_a_value_the_texts_already_give_is_not_said_twice() -> None:  # the newcomer sets r01, r09: «01» of the text and «2024-02-01» of the body in one cell
    document = _document()
    for case, day in zip(document["test_cases"][:2], ("01", "29")):
        case["steps"][0]["test_data"] = f"День {day} февраля"
    assert [row.split("|")[2].strip() for row in variant_rows(_case(document))] == ["01", "29"]

