"""A parameter group is folded into one section only where one slot can tell the truth: at most one value of the inputs varies between its cases
(C3 of v0.8: a unique last name beside the field under test swallowed that field in the case file).  The same value in two steps (a body, then a query)
is one value; in two places of one step it is two.  The reviewer's view names a body input by its pointer and keeps the method and the path whole."""
from __future__ import annotations

import copy
import json

from tests.test_param_groups import grouped
from tools.canonical_document import param_groups
from tests.test_partial_acceptance import _finding, _grouped, _group_ids, _outcome
from tools.publish_test_case_bundle import build_bundle, partial_context
from tools.review_view import _group_lines, render
from tools.test_case_projections import render_html_preview, render_markdown, shown_groups

PROFILE = "zephyr-scale-step-row-24-v5"


def _members(document: dict) -> list[dict]:
    return [case for case in document["test_cases"] if "param_group" in case]


def _rename(document: dict, old: str, new: str, *numbers: int) -> dict:
    """The variants *numbers* of the group with *old* written as *new* + number, in every field of the case."""
    for number in numbers:
        case = _members(document)[number]
        case.update(json.loads(json.dumps(case, ensure_ascii=False).replace(old, f"{new}{number}")))
    return document


def _two_values() -> dict:
    return _rename(grouped(), "PilotLifecycle", "PilotOwner", 1, 2)


def _one_value_in_two_fields() -> dict:
    document = grouped()
    for case in _members(document):
        step = case["steps"][2]
        params = next(item["source"]["value"] for item in step["inputs"] if item["target"]["name"] == "params")
        params["address"] = params["firstName"]
        step["test_data"] = step["test_data"].replace("10 Test Street", params["firstName"])
    return document


def _md(document: dict) -> str:
    return render_markdown(document).payload.decode("utf-8")


def _view(document: dict) -> str:
    return render(document).decode("utf-8")


def _sections(text: str, mark: str = "## ТК-") -> int:
    return sum(line.startswith(mark) for line in text.splitlines())


def test_a_group_that_varies_one_value_is_one_section() -> None:
    document = grouped()
    assert [group["group_id"] for group in shown_groups(document)] == ["PG-first-name"]
    assert _sections(_md(document)) == len(document["test_cases"]) - 2 and "### PG-first-name" in _view(document)


def test_a_group_that_varies_two_values_is_shown_case_by_case() -> None:
    document = _two_values()
    text = _md(document)
    assert shown_groups(document) == [] and _sections(text) == len(document["test_cases"]) and "**Варианты данных**" not in text
    assert 'lastName="PilotOwner1"' in text and 'lastName="PilotOwner2"' in text and 'firstName="Boris"' in text
    assert "<h2>ТК-3. " in render_html_preview(document).payload.decode("utf-8")
    view = _view(document)
    assert "### PG-first-name" not in view and all(f"### {case['case_id']} " in view for case in _members(document))


def test_one_value_in_two_fields_of_one_step_is_shown_case_by_case() -> None:
    document = _one_value_in_two_fields()
    text = _md(document)
    assert shown_groups(document) == [] and 'firstName="Clara"; lastName="PilotLifecycle"; address="Clara"' in text


def _same_value_in(case: dict, step: int, name: str) -> None:
    case["steps"][step]["inputs"].append({"input_id": f"{case['case_id']}-extra-{step}", "display_order": 9, "target": {"location": "query", "name": "lastName", "sensitive": False},
                                          "source": {"kind": "literal", "value": name}, "semantic_type": {"kind": "json", "type": "string"}})


def test_one_value_sent_again_by_a_later_step_stays_one_value() -> None:
    document = grouped()
    for number, case in enumerate(_members(document)):
        _same_value_in(case, 3, ("Anna", "Boris", "Clara")[number])
    assert len(shown_groups(document)) == 1


def test_a_body_given_as_one_json_string_is_read_by_its_fields() -> None:
    document = grouped()
    bodies = ('{"username": "a", "email": "a@x"}', '{"username": "b"}', '{"email": "c@x"}')
    for case, body in zip(_members(document), bodies):
        case["steps"][0]["inputs"] = [{"input_id": f"{case['case_id']}-body", "display_order": 1, "target": {"location": "arg", "name": "body", "sensitive": False},
                                       "source": {"kind": "literal", "value": body}, "semantic_type": {"kind": "json", "type": "string"}}]
    assert shown_groups(document) == []


def test_a_literal_that_only_looks_like_json_or_is_very_deep_is_compared_as_it_is() -> None:
    deep: list = []
    for _ in range(400):
        deep = [deep]
    document = grouped()
    for case, value in zip(_members(document), ("{not json", "[" * 100_000, deep)):
        case["steps"][0]["inputs"] = [{"input_id": f"{case['case_id']}-body", "display_order": 1, "target": {"location": "arg", "name": "body", "sensitive": False},
                                       "source": {"kind": "literal", "value": value}, "semantic_type": {"kind": "json", "type": "string"}}]
    assert isinstance(shown_groups(document), list)


def _blank_edges() -> dict:
    """The variants differ in a blank at an edge of the value only: «Anna», « Anna», «Anna »."""
    document = grouped()
    for case, value in zip(_members(document)[1:], (" Anna", "Anna ")):
        case.update(json.loads(json.dumps(case, ensure_ascii=False).replace(("Boris" if value[0] == " " else "Clara"), value)))
    return document


def test_a_blank_at_an_edge_of_a_value_is_shown_by_its_quotes() -> None:
    document = _blank_edges()
    table = _md(document).split("**Варианты данных**")[1].split("\n---\n")[0]
    assert [line.split("|")[2].strip() for line in table.splitlines() if line.startswith(("| 1 |", "| 2 |", "| 3 |"))] == ["Anna", '" Anna"', '"Anna "']
    section = _view(document).split("### PG-first-name")[1].split("\n### ")[0]
    cells = [line.split("|")[2].strip() for line in section.splitlines() if line.startswith(("| 1 |", "| 2 |", "| 3 |"))]
    assert len(set(cells)) == 3 and '" Anna"' in cells[1] and '"Anna "' in cells[2]


# --- the reviewer's view ---------------------------------------------------------------------------------------------------------------

def _http_group() -> str:
    """The lines of the group whose third step, in every variant, is an HTTP step that sends the first name in its body; only the machine part is changed,
    and the lines of a group are built from the group alone."""
    document = grouped()
    for case in _members(document):
        step = case["steps"][2]
        name = next(item["source"]["value"] for item in step["inputs"] if item["target"]["name"] == "params")["firstName"]
        step["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "POST", "path": "/owners",
                             "base_url_source": {"kind": "environment", "name": "PETCLINIC_URL", "provenance": ["petclinic/src/test/java/" + "a/" * 80 + "Smoke.java:1-1"]}}
        step["inputs"] = [{"input_id": f"INPUT-{case['case_id']}-1", "display_order": 1, "target": {"location": "body", "pointer": "/firstName", "sensitive": False},
                           "source": {"kind": "literal", "value": name}, "semantic_type": {"kind": "json", "type": "string"}}]
    return "\n".join(_group_lines(param_groups(document)[0], {row["capability_id"]: row["action"] for row in document["operation_capabilities"]}))


def test_the_line_of_an_http_operation_has_the_method_and_the_path_and_names_a_body_input_by_its_field() -> None:
    line = next(line for line in _http_group().splitlines() if line.strip().startswith("Операция: http"))
    assert line.strip().startswith("Операция: http POST /owners, адрес environment PETCLINIC_URL | входы: /firstName=")
    assert "Smoke.java" not in line and "binding_profile" not in line


def test_the_table_of_an_http_group_holds_the_values_and_not_the_operation() -> None:
    section = _http_group()
    rows = [line for line in section.splitlines() if line.startswith("| 1 |") or line.startswith("| 2 |")]
    assert len(rows) == 2 and not any("INPUT-" in row or "PETCLINIC_URL" in row or "POST" in row for row in rows)
    assert 'входы: /firstName="<имя>"' in section


# --- the numbers of a partial set ------------------------------------------------------------------------------------------------------

def _partial(document: dict, rejected: list[str]) -> dict:
    outcome = _outcome(document, [_finding("BLOCKING", rejected)])
    return partial_context(document, outcome)


def test_the_cases_of_a_group_shown_case_by_case_are_named_by_their_own_numbers() -> None:
    document = _rename(_grouped(), "PilotLifecycle", "PilotOwner", 1, 2)
    partial = _partial(document, _group_ids(document)[:2])
    assert [row["label"] for row in partial["rejected"]] == [1, 2, 3]  # the third goes out with its group: one variant is no group


def test_a_group_that_would_fold_only_after_the_subtraction_keeps_the_numbers_of_the_reviewed_set() -> None:
    document = _rename(_grouped(), "PilotLifecycle", "PilotOwner", 2)
    outcome = _outcome(document, [_finding("BLOCKING", [_group_ids(document)[2]])])
    partial = partial_context(document, outcome)
    text = build_bundle(outcome["effective"], PROFILE, partial=partial).markdown_bytes.decode("utf-8")
    assert "## ТК-1. " in text and "## ТК-2. " in text and "**Варианты данных**" not in text


def test_a_group_the_rework_made_vary_two_values_is_numbered_by_the_place_of_the_variant() -> None:
    document = _grouped()
    effective = _rename(copy.deepcopy(document), "PilotLifecycle", "PilotOwner", 1)
    effective["revision"] = 3
    effective["test_cases"] = effective["test_cases"][:-1]
    outcome = {"kind": "PARTIAL", "rejected": [document["test_cases"][-1]["case_id"]], "with_group": [], "effective": effective, "said": {}}
    partial = partial_context(document, outcome)
    assert [partial["labels"][case_id] for case_id in _group_ids(document)] == ["1 (вариант 1)", "1 (вариант 2)", "1 (вариант 3)"]
