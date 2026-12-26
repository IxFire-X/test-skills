"""C16b, «Третье»: a carried case whose step is a direct request that a changed line names, and checks a value the line no longer names, is not carried.

Live: the line «DELETE /api/articles/:slug … 204 без тела» became «… 200 и тело»; 28 carried cases kept the cleanup step «DELETE /api/articles/{slug}» that waits for 204, two of
them passed the review into the set.  The step is a direct request, not a capability, and the marks of the places (``provenance``) have no status.  A step rests on a changed line
where the line names its method and its path (a parameter is one whatever its brackets, segment by segment); of those, one that checks (status, ``equals``, ``length_equals``)
or sends (a key of the query or of the body) a value the old line named and the new one does not is stale; the others are carried and the reviewer is told."""
from __future__ import annotations

from typing import Any

import pytest

from tests.test_carry import _document
from tests.test_review_view_carried import _example, _hints
from tools.carry import carry_plan
from tools.review_view import render

CLEANUP = "DELETE /api/articles/{slug}"


def _call(method: str, path: str, status: int | None = None, *, length: tuple[str, int] | None = None, query: tuple[str, ...] = (), body: tuple[str, ...] = ()) -> dict[str, Any]:
    """A step that is a direct request, checking the *status* and the *length* of a body list, sending the keys *query* and *body*."""
    assertions = [{"actual": {"kind": "http_status"}, "operator": "equals", "expected": {"kind": "literal", "value": status}}] if status is not None else []
    if length is not None:
        assertions.append({"actual": {"kind": "http_body", "pointer": length[0]}, "operator": "length_equals", "expected": {"kind": "literal", "value": length[1]}})
    inputs = [{"target": {"location": "query", "name": name, "sensitive": False}, "source": {"kind": "literal", "value": "x"}} for name in query]
    inputs += [{"target": {"location": "body", "pointer": "/article/" + name, "sensitive": False}, "source": {"kind": "literal", "value": "x"}} for name in body]
    return {"operation": {"kind": "http", "method": method, "path": path}, "inputs": inputs, "expectations": [{"assertions": assertions}]}


def _source(line: str, *steps: dict[str, Any], **groups: str) -> dict[str, Any]:
    """The first requirement is *line*; the second is checked by TC-2, whose steps are *steps*; six more are checked by a plain case each (TC-3 and on)."""
    plain = [f"Правило {number}." for number in range(3, 9)]
    source = _document([line, "Создание статьи.", *plain], [(number,) for number in range(1, 9)], **groups)
    source["test_cases"][1]["steps"] = list(steps)
    return source


def _edited(source: dict[str, Any], text: str | None) -> dict[str, Any]:
    """The plan of a repeat whose first requirement says *text* (None: it is removed)."""
    rows = [row if row["source_requirement_id"] != "SREQ-0001" else {**row, "text": text} for row in source["source_requirements"] if text is not None or row["source_requirement_id"] != "SREQ-0001"]
    return carry_plan(source, rows)


def _carried(plan: dict[str, Any]) -> list[str]:
    return [case for group in plan["carried"] for case in group["case_ids"]]


def _left(plan: dict[str, Any]) -> dict[str, str]:
    return {row["case_id"]: row["code"] for row in plan["items"] if not row["taken"]}


OLD = "T05. `DELETE /api/articles/:slug` удаляет статью и возвращает 204 без тела; чужая статья — 403."
NEW = "T05. `DELETE /api/articles/:slug` удаляет статью и возвращает 200 и тело с удалённой статьёй; чужая статья — 403."


@pytest.mark.parametrize("row", ["| DELETE | /orders/{id} | %s |", "|DELETE|/orders/{id}|%s|", "| T05 | `DELETE` | `/orders/{id}` | %s |"])
def test_a_request_named_in_the_cells_of_a_table_is_a_request_of_the_line(row: str) -> None:
    plan = _edited(_source(row % 204, _call("DELETE", "/orders/{id}", 204)), row % 200)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK"}


def test_a_cleanup_that_waits_for_the_status_the_changed_line_no_longer_names_is_not_carried() -> None:
    plan = _edited(_source(OLD, _call("DELETE", "/api/articles/{slug}", 204)), NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK"} and "TC-3" in _carried(plan) and "SREQ-0002" in plan["affected"]


@pytest.mark.parametrize("mark", [":slug", "{slug}", "<slug>"])
def test_a_parameter_is_one_whatever_its_brackets(mark: str) -> None:
    plan = _edited(_source(OLD.replace(":slug", mark), _call("DELETE", "/api/articles/{slug}", 204)), NEW.replace(":slug", mark))
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK"}


def test_a_step_that_waits_for_a_value_the_line_still_names_is_carried_and_the_reviewer_is_told() -> None:
    plan = _edited(_source(OLD, _call("DELETE", "/api/articles/{slug}", 403)), NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {CLEANUP: ["TC-2"]}
    assert plan["operation_requirements"] == {CLEANUP: ["SREQ-0001"]}


def test_the_line_changed_but_the_value_stayed_the_case_is_carried_and_the_reviewer_is_told() -> None:
    plan = _edited(_source(OLD, _call("DELETE", "/api/articles/{slug}", 204)), OLD + " Иначе сказано.")
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {CLEANUP: ["TC-2"]}


def test_a_path_of_other_segments_is_another_request() -> None:
    plan = _edited(_source(OLD, _call("DELETE", "/api/articles/{slug}/comments/{id}", 204)), NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {}


def test_another_method_is_another_request() -> None:
    plan = _edited(_source(OLD, _call("PUT", "/api/articles/{slug}", 204)), NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {}


def test_a_query_of_the_path_is_not_part_of_the_path_a_line_names() -> None:
    plan = _edited(_source("L09. `GET /api/tags?limit=5` отдаёт 200 и список.", _call("GET", "/api/tags", 200)), "L09. `GET /api/tags?limit=5` отдаёт 201 и список.")
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK"}


def test_a_length_the_line_no_longer_names_is_a_stale_check() -> None:
    old, new = "L03. `GET /api/articles` отдаёт по умолчанию 20 записей, `?limit=5` — 5.", "L03. `GET /api/articles` отдаёт по умолчанию 10 записей, `?limit=5` — 5."
    plan = _edited(_source(old, _call("GET", "/api/articles", 200, length=("/articles", 20))), new)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK"}
    plan = _edited(_source(old, _call("GET", "/api/articles", 200, length=("/articles", 5), query=("limit",))), new)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {"GET /api/articles": ["TC-2"]}


def test_a_key_of_the_query_the_line_no_longer_names_is_a_stale_check() -> None:
    old, new = "L02. `GET /api/articles` принимает `tag` и `author`.", "L02. `GET /api/articles` принимает `tags` и `author`."
    assert _left(_edited(_source(old, _call("GET", "/api/articles", 200, query=("tag",))), new))["TC-2"] == "CASE_STALE_CHECK"
    assert "TC-2" not in _left(_edited(_source(old, _call("GET", "/api/articles", 200, query=("author",))), new))


def test_a_key_of_the_body_the_line_no_longer_names_is_a_stale_check() -> None:
    old, new = "A01. `POST /api/articles` принимает `title` и `body`.", "A01. `POST /api/articles` принимает `name` и `body`."
    assert _left(_edited(_source(old, _call("POST", "/api/articles", 201, body=("title",))), new))["TC-2"] == "CASE_STALE_CHECK"
    assert "TC-2" not in _left(_edited(_source(old, _call("POST", "/api/articles", 201, body=("body",))), new))


def test_a_line_that_is_removed_leaves_no_new_text_to_read_and_the_case_is_carried_as_before() -> None:
    plan = _edited(_source(OLD, _call("DELETE", "/api/articles/{slug}", 204)), None)
    assert "TC-2" not in _left(plan) and plan["operations_to_check"] == {}


def test_a_case_that_is_stale_takes_its_group_of_parameters_with_it() -> None:
    source = _source(OLD, _call("DELETE", "/api/articles/{slug}", 204), TC2="PG-1", TC3="PG-1")
    source["test_cases"][2]["requirement_ids"] = ["CREQ-0002"]  # the third case is the second variant of the group of the second
    source["test_cases"][2]["steps"] = [_call("DELETE", "/api/articles/{slug}", 403)]
    assert _left(_edited(source, NEW)) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK", "TC-3": "CASE_VARIANT"}


def _deletes(step: dict[str, Any]) -> None:
    """The step becomes a direct request that deletes (the last step of a case, whose later steps read no output of it)."""
    step["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "DELETE", "path": "/api/articles",
                         "base_url_source": {"kind": "environment", "name": "BASE_URL", "provenance": ["x"]}}
    step["inputs"], step["outputs"], step["test_data"] = [], [], "Тело запроса отсутствует."
    for expectation in step["expectations"]:
        expectation["text"] = "Статья удалена.\n\nHTTP 200 OK"
        expectation["assertions"] = [{"assertion_id": expectation["assertions"][0]["assertion_id"], "display_order": 1, "actual": {"kind": "http_status"}, "operator": "equals",
                                      "expected": {"kind": "literal", "value": 200}}]


def test_the_reviewer_view_names_a_direct_request_as_an_operation_and_the_cases_that_send_it() -> None:
    document = _example()
    first, second = (case["case_id"] for case in document["test_cases"][:2])
    for case in document["test_cases"][:2]:
        _deletes(case["steps"][-1])
    told = [row for row in _hints(render(document, carried={"DELETE /api/articles": [first]}, carry={"requirements": {"DELETE /api/articles": ["SREQ-0001"]}}))
            if "CV_CARRIED_OPERATION" in row]
    assert told == [f"- CV_CARRIED_OPERATION: операция DELETE /api/articles описана по строке требования SREQ-0001, которую правка изменила; её зовут перенесённые кейсы (1): {first} "
                    f"— и новые (1): {second}. Проверь, что они ещё верны: перенесённые остались как были."]


# ---- the same of an operation of the project (a capability), no HTTP in the case ------------------------------------------------------------------

def _capability_step(value: int | str) -> dict[str, Any]:
    """A step that calls the operation OP-1 and expects the result ``count`` to equal *value*."""
    return {"operation": {"kind": "project_action", "capability_id": "OP-1"}, "inputs": [],
            "expectations": [{"assertions": [{"actual": {"kind": "step_output", "name": "count"}, "operator": "equals", "expected": {"kind": "literal", "value": value}}]}]}


def _on_lines(line: str, step: dict[str, Any], *, cited: int) -> dict[str, Any]:
    """The first requirement is *line*, TC-2 calls OP-1 by *step*; the requirements stand on the lines 1, 3, 5, … of a document and the description of OP-1 cites the line *cited*."""
    source = _source(line, step)
    for number, row in enumerate(source["source_requirements"], start=1):
        row["provenance"] = [f"docs/spec.md:{2 * number - 1} — x"]
    source["operation_capabilities"] = [{"capability_id": "OP-1", "provenance": [f"docs/spec.md:{cited} — x"]}]
    return source


COUNT_OLD, COUNT_NEW = "L03. Список отдаёт по умолчанию 17 записей.", "L03. Список отдаёт по умолчанию 18 записей."


def test_a_case_that_calls_an_operation_of_the_changed_line_and_waits_for_a_value_it_no_longer_names_is_not_carried() -> None:
    plan = _edited(_on_lines(COUNT_OLD, _capability_step(17), cited=2), COUNT_NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_STALE_CHECK"} and plan["operations_to_check"] == {}


def test_a_string_the_changed_line_no_longer_names_is_a_stale_check_of_an_operation_too() -> None:
    old, new = "L03. Код приглашения — abcd.", "L03. Код приглашения — wxyz."
    assert _left(_edited(_on_lines(old, _capability_step("abcd"), cited=2), new))["TC-2"] == "CASE_STALE_CHECK"


def test_a_case_of_an_operation_whose_value_stays_on_the_changed_line_is_carried_and_the_reviewer_is_told() -> None:
    plan = _edited(_on_lines(COUNT_OLD, _capability_step(17), cited=2), "L03. Список отдаёт по умолчанию 17 записей, не более 50.")
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {"OP-1": ["TC-2"]}


def test_a_case_of_an_operation_described_on_another_line_is_carried_whatever_the_changed_line_says() -> None:
    """OP-1 is cited at the line 9, in the block of the fifth requirement; the first requirement changed and lost the value: that is not the place of the operation."""
    plan = _edited(_on_lines(COUNT_OLD, _capability_step(17), cited=9), COUNT_NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {}


def test_a_value_of_an_operation_that_no_line_named_is_no_stale_check() -> None:
    plan = _edited(_on_lines(COUNT_OLD, _capability_step(99), cited=2), COUNT_NEW)
    assert _left(plan) == {"TC-1": "CASE_REQ_CHANGED"} and plan["operations_to_check"] == {"OP-1": ["TC-2"]}


def test_an_operation_on_a_removed_line_has_no_rule() -> None:
    assert _left(_edited(_on_lines(COUNT_OLD, _capability_step(17), cited=2), None)) == {"TC-1": "CASE_REQ_REMOVED"}


def test_an_operation_whose_place_the_receipt_does_not_know_is_only_told_to_the_reviewer() -> None:
    """The source carried the case itself and its receipt records no place of the operation: the code cannot tell that the line is the operation's, so it does not say stale."""
    from tests.test_c16_round2 import _recorded

    source = _on_lines(COUNT_OLD, _capability_step(17), cited=2)
    rows = [{**row, "text": COUNT_NEW} if row["source_requirement_id"] == "SREQ-0001" else row for row in source["source_requirements"]]
    plan = carry_plan(source, rows, earlier=_recorded(source, {"cases": {"TC-2": []}}, only=("TC-2",)))
    assert "TC-2" not in _left(plan) and plan["operations_to_check"] == {"OP-1": ["TC-2"]}
