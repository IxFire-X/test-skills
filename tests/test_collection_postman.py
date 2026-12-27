"""В19, step 1: the cases as a collection of Postman v2.1, built by the code from the machine layer.  A literal never becomes a template, a script holds data as literals only,
the address of a stand is a variable, nothing is sent or run by the package."""
from __future__ import annotations

import copy
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.helpers_canon import canonical_fixture
from tools.canonical_document import require_valid_canonical_document
from tools.case_projections import LINES_COUNTED, PARTS_SHOWN, request_block
from tools.collection_postman import build, literal, render, safe_pattern

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json"
OURS = re.compile(r"\{\{(?:base_url\d*|auth_scheme|run_label|(?:env|fix|sec)\d+|tk\d+_[sp]\d+_\d+(?:_u|_j)?)\}\}")
OPENINGS = ("{{", "{%", "{#")
NODE = shutil.which("node")
HOSTILE = ["{{slug}}", "{{$guid}}", "{{vault:x}}", "{% file 'x' %}", "{# x #}"]
PAY = '");alert(1);//`${process.exit()}</script>\u2028\\'


def _in(order: int, target: dict, source: dict, kind: str | None = None) -> dict:
    said = {type(None): "null", bool: "boolean", int: "integer", float: "number", str: "string", list: "array", dict: "object"}
    kind = kind or (said[type(source["value"])] if source["kind"] == "literal" else "string")
    return {"input_id": f"INPUT-{order}", "display_order": order, "target": {"sensitive": source["kind"] == "secret_handle", **target}, "source": source, "semantic_type": {"kind": "json", "type": kind},
            **({"type_provenance": ["a:1"]} if source["kind"] in ("fixture", "environment", "secret_handle") else {})}


def _lit(value) -> dict:
    return {"kind": "literal", "value": value}


def _from(step: str, output: str) -> dict:
    return {"kind": "step_output", "step_id": step, "output_id": output}


def _at(order: int, location: str, name: str, source: dict, kind: str | None = None) -> dict:
    target = {"location": location, "pointer": name} if location == "body" else {"location": location, "name": name}
    return _in(order, target, source, kind)


def _http(method: str, path: str) -> dict:
    return {"kind": "http", "binding_profile": "http-binding-v1", "method": method, "path": path, "base_url_source": {"kind": "environment", "name": "STAND", "provenance": ["README"]}}


def _step(order: int, method: str, path: str, *inputs: dict, action: str = "Шаг", outputs: list | None = None, expect: list | None = None, operation: dict | None = None) -> dict:
    return {"step_id": f"STEP-{order}", "display_order": order, "action": action, "test_data": "—", "manual_only": True, "manual_reason": None, "automation_blockers": [],
            "operation": operation or _http(method, path), "inputs": list(inputs), "outputs": outputs or [],
            "expectations": expect or [{"expectation_id": "EXP-1", "display_order": 1, "text": "Ответ получен.", "assertions": []}]}


def _out(name: str, pointer: str) -> dict:
    return {"output_id": name, "display_order": 1, "source": {"kind": "http_body", "pointer": pointer}, "semantic_type": {"kind": "json", "type": "string"}, "type_provenance": ["a:1"]}


def _result(name: str) -> dict:
    return {"output_id": name, "display_order": 1, "source": {"kind": "project_result", "name": name}, "semantic_type": {"kind": "json", "type": "string"}}


def _check(actual: dict, operator: str, value=None, expected: dict | None = None) -> dict:
    row = {"assertion_id": "ASSERT-1", "display_order": 1, "actual": actual, "operator": operator}
    expected = expected or (None if value is None else _lit(value))
    return {"expectation_id": "EXP-1", "display_order": 1, "text": "Ожидается", "assertions": [{**row, "expected": expected} if expected else row]}


def _regex(pattern: str) -> dict:
    return {"kind": "regex", "dialect": "portable-regex-v1", "pattern": pattern}


def _body(pointer: str, kind: str = "string") -> dict:
    return {"kind": "http_body", "pointer": pointer, "semantic_type": {"kind": "json", "type": kind}, "type_provenance": ["a:1"]}


def _case(order: int, *steps: dict, title: str = "Кейс", setup: list | None = None, preconditions: list | None = None) -> dict:
    return {**canonical_fixture()["test_cases"][0], "case_id": f"TC-{order}", "display_order": order, "title": title, "preconditions": preconditions or [], "steps": list(steps),
            **({"setup": setup} if setup else {})}


def _shaped(pairs: list) -> object:
    """The JSON of ``(pointer, value)`` pairs, as a person writes the body of a request or of an answer."""
    root: dict = {}
    for pointer, value in pairs:
        *head, last = [token.replace("~1", "/").replace("~0", "~") for token in pointer.split("/")[1:]]
        holder = root
        for token in head:
            holder = holder.setdefault(token, {})
        holder[last] = value

    def listed(node: object) -> object:
        if not isinstance(node, dict):
            return node
        return [listed(node[name]) for name in sorted(node, key=int)] if node and all(name.isdigit() for name in node) else {name: listed(value) for name, value in node.items()}

    return listed(root)


def _written(step: dict) -> None:
    """The texts a person reads, as the package's check wants them beside the machine contract: a step with checks is not manual, an HTTP one shows its bodies and its status."""
    checked = any(expectation["assertions"] for expectation in step["expectations"])
    step.update(manual_only=not checked, manual_reason=None if checked else "Проверяет человек.")
    if not checked or step["operation"]["kind"] != "http":
        return
    body = [(item["target"]["pointer"], item["source"].get("value", "<значение>")) for item in step["inputs"] if item["target"]["location"] == "body"]
    step["test_data"] = json.dumps(_shaped(body), ensure_ascii=False, indent=2) if body else "Тело запроса отсутствует."
    for expectation in step["expectations"]:
        answer = [(row["actual"]["pointer"], row["expected"]["value"] if row["operator"] == "equals" and row["expected"]["kind"] == "literal" else "<значение>")
                  for row in expectation["assertions"] if row["actual"]["kind"] == "http_body" and row["operator"] != "not_exists"]
        status = "".join(f"\n\nHTTP {row['expected']['value']} OK" for row in expectation["assertions"] if row["actual"]["kind"] == "http_status")
        expectation["text"] = "Ответ получен." + status + ("\n" + json.dumps(_shaped(answer), ensure_ascii=False, indent=2) if answer else "")


def _doc(*cases: dict, valid: bool = True) -> dict:
    """A canonical document of *cases* that the package's own check takes (``valid=False``: the builder holds on a document the check refuses too).  The ids are made unique in the
    document and every list is numbered in its order, as the check wants."""
    document = {**canonical_fixture(), "test_cases": [copy.deepcopy(case) for case in cases]}
    capabilities = document["operation_capabilities"]
    for case in document["test_cases"]:
        number = case["display_order"]
        steps, setups = case["steps"], case.get("setup", [])
        renamed = {step["step_id"]: f"STEP-{number}-{place}" for place, step in enumerate(steps, 1)}
        renamed |= {setup["setup_id"]: f"SETUP-{number}-{place}" for place, setup in enumerate(setups, 1)}
        for place, step in enumerate([*setups, *steps], 1):
            key = "setup_id" if "setup_id" in step else "step_id"
            step[key], step["display_order"] = renamed[step[key]], int(renamed[step[key]].rsplit("-", 1)[1])
            sources = [item["source"] for item in step["inputs"]] + [row[side] for expectation in step.get("expectations", []) for row in expectation["assertions"] for side in ("actual", "expected") if side in row]
            for source in sources:
                for reference in ("step_id", "setup_id"):
                    if reference in source:
                        source[reference] = renamed[source[reference]]
            for order, item in enumerate(step["inputs"], 1):
                item.update(input_id=f"INPUT-{number}-{place}-{order}", display_order=order)
            for order, expectation in enumerate(step.get("expectations", []), 1):
                expectation.update(expectation_id=f"EXP-{number}-{place}-{order}", display_order=order)
                for rank, row in enumerate(expectation["assertions"], 1):
                    row.update(assertion_id=f"ASSERT-{number}-{place}-{order}-{rank}", display_order=rank)
            if (step["operation"] or {}).get("kind") == "project_action":
                step["operation"]["capability_id"] = f"CAP-{len(capabilities) + 1:03}"
                arguments = sorted(({"name": item["target"]["name"], "semantic_type": item["semantic_type"], "required": True} for item in step["inputs"]), key=lambda row: row["name"])
                capabilities.append({"capability_id": step["operation"]["capability_id"], "adapter": "adapter", "action": f"call_{len(capabilities)}", "provenance": ["a:1"], "arguments": arguments,
                                     "results": [{"name": output["source"]["name"], "semantic_type": output["semantic_type"]} for output in step["outputs"]]})
            if "expectations" in step:
                _written(step)
    if any(case.get("setup") for case in cases):
        document["schema_version"] = "1.2.0"
    if valid:
        require_valid_canonical_document(document)
    return document


def _file(*cases: dict, valid: bool = True, mark: int = 0) -> tuple[dict, str, dict]:
    collection, totals = build(_doc(*cases, valid=valid), mark)
    return collection, render(collection).decode("utf-8"), totals


def _requests(collection: dict) -> list[dict]:
    found, queue = [], list(collection["item"])
    while queue:
        item = queue.pop(0)
        queue[:0] = item.get("item", [])
        found += [item] if "request" in item else []
    return found


def _scripts(collection: dict, listen: str = "test") -> list[str]:
    return ["\n".join(event["script"]["exec"]) for item in _requests(collection) for event in item["event"] if event["listen"] == listen]


def test_a_folder_a_case_in_the_order_of_the_document_with_the_preparations_first() -> None:
    setup = [{"setup_id": "SETUP-1", "display_order": 1, "precondition_index": 0, "operation": _http("POST", "/owners"), "inputs": [], "outputs": []}]
    collection, _text, _totals = _file(_case(1, _step(1, "GET", "/a1"), _step(2, "GET", "/a2"), title="Первый", setup=setup, preconditions=["Есть владелец", "Открыта база"]),
                                       _case(2, _step(1, "GET", "/b"), title="Второй"))
    first, second = collection["item"]
    assert (first["name"], second["name"]) == ("ТК-1 · Первый", "ТК-2 · Второй")
    assert [item["name"] for item in first["item"]] == ["Подготовка", "Шаг 1 · Шаг", "Шаг 2 · Шаг"]
    assert "Открыта база" in first["description"]["content"] and "Есть владелец" not in first["description"]["content"]  # prepared by a request


def test_the_collection_and_the_csv_say_the_same_request() -> None:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    collection, _totals = build(document)
    masked = lambda text: re.sub(r"\{\{[^{}]*\}\}", "*", text)  # noqa: E731 (a short rule of this one test, named where it is used)
    seen = 0
    for number, case in enumerate(sorted(document["test_cases"], key=lambda item: item["display_order"]), 1):
        orders = {step["step_id"]: step["display_order"] for step in case["steps"]}
        built = {item["name"].split(" · ")[0]: item["request"] for item in collection["item"][number - 1]["item"] if "request" in item}
        for step in case["steps"]:
            block = request_block(step, orders, case)
            if block is None:
                continue
            seen += 1
            words = shlex.split(block.splitlines()[1])
            request = built[f"Шаг {step['display_order']}"]
            assert (request["method"], masked(request["url"])) == (words[2], masked(words[3]))
            headers = [word for flag, word in zip(words, words[1:]) if flag == "-H"]
            assert [masked(f"{item['key']}: {item['value']}") for item in request["header"]] == [masked(item) for item in headers]
            data = next((word for flag, word in zip(words, words[1:]) if flag == "--data-raw"), None)
            if data is not None:
                assert json.loads(masked(request["body"]["raw"]).replace("*", "0")) == json.loads(masked(data).replace("*", "0"))
    assert seen == len(_requests(collection)) and seen > 10


def test_no_template_opening_of_a_literal() -> None:
    steps = []
    for order, bad in enumerate(HOSTILE, 1):
        steps.append(_step(order, "POST", "/a/{id}", _at(1, "path", "id", _lit(bad)), _at(2, "query", "q", _lit(bad)), _at(3, "body", "/x", _lit(bad)),
                           action=bad, expect=[_check(_body("/y"), "equals", bad)]))
        steps.append(_step(order + 10, "POST", "/a", _at(1, "header", "X-A", _lit(bad))))
        steps.append(_step(order + 20, "POST", "", operation={"kind": "project_action", "capability_id": "CAP-1"}, action=bad))
        steps[-1]["inputs"] = [_in(1, {"location": "arg", "name": "method"}, _lit("POST")), _in(2, {"location": "arg", "name": "path"}, _lit("/a" + bad.replace(" ", ""))),
                               _in(3, {"location": "arg", "name": "body"}, _lit({"x": bad, bad: 1}))]
        steps.append(copy.deepcopy(steps[-1]) | {"step_id": f"STEP-{order + 30}", "display_order": order + 30})
        steps[-1]["inputs"][1] = _in(2, {"location": "arg", "name": "path"}, _lit("/c"))
    collection, text, _totals = _file(_case(1, *steps, title=" ".join(HOSTILE), preconditions=HOSTILE))
    left = OURS.sub("", text)
    assert [mark for mark in OPENINGS if mark in left] == []
    sent = [item["request"] for item in _requests(collection)]
    assert [json.loads(item["body"]["raw"])["x"] for item in sent if item["url"].startswith("{{base_url}}/a/")] == HOSTILE  # the stand gets the literal as it is
    assert [json.loads(item["body"]["raw"])["x"] for item in sent if item["url"] == "{{base_url2}}/c"] == HOSTILE


def test_a_variable_is_a_name_of_the_code_and_stands_for_one_thing() -> None:
    first = _case(1, _step(1, "POST", "/a", outputs=[_out("id.x", "/id")]), _step(2, "GET", "/a/{id}", _at(1, "path", "id", _from("STEP-1", "id.x")),
                  _at(2, "query", "f", {"kind": "fixture", "name": "x}}{{vault:db"})))
    second = _case(2, _step(1, "POST", "/a", outputs=[_out("id.x", "/id")]), _step(2, "GET", "/a/{id}", _at(1, "path", "id", _from("STEP-1", "id.x"))))
    collection, text, _totals = _file(first, second)
    used = re.findall(r"\{\{([^{}]*)\}\}", "\n".join(item["request"]["url"] for item in _requests(collection)))
    assert all(re.fullmatch(r"[A-Za-z0-9_]+", name) for name in used) and {"tk1_s1_1_u", "tk2_s1_1_u", "fix1"} <= set(used)
    assert "{{vault" not in text


def test_a_literal_with_a_mark_of_the_builder_gives_no_request() -> None:
    collection, _text, totals = _file(_case(1, _step(1, "POST", "/a", _at(1, "body", "/x", _lit("a\ue001b")))))
    assert _requests(collection) == [] and totals["requests"] == 0 and "служебный знак" in collection["item"][0]["description"]["content"]


@pytest.mark.parametrize("path", ["//evil.example/x", "/a/../b", "/a/%2e%2e/b", "/a\\b", "/a b", "/a#f", "/a/{x y}", "/a/{unfilled}", "https://x.example/a", "/a/./b", "/a//b", "a/b", "/a<b", "/a?x=1#y"])
def test_a_path_that_leaves_the_stand_or_its_folder_gives_no_request(path: str) -> None:
    collection, _text, _totals = _file(_case(1, _step(1, "GET", path)), valid=False)
    assert _requests(collection) == []


def test_a_literal_of_a_path_parameter_cannot_leave_the_folder_and_every_address_is_a_variable() -> None:
    steps = [_step(order, "GET", "/a/{id}/b", _at(1, "path", "id", _lit(value))) for order, value in enumerate(("..", ".", "", "../x", "x"), 1)]
    collection, _text, _totals = _file(_case(1, *steps))
    assert [item["request"]["url"] for item in _requests(collection)] == ["{{base_url}}/a/..%2Fx/b", "{{base_url}}/a/x/b"]
    assert [row["value"] for row in collection["variable"] if row["key"] == "base_url"] == ["https://adres-stenda.invalid"]


@pytest.mark.parametrize("name", ["Authorization", "Cookie", "X-Auth", "X-Session-Id", "Ocp-Apim-Subscription-Key", "X-CSRF-Token", "X-Signature", "X-Access-Key", "Api-Key", "X-Secret"])
def test_a_header_of_a_secret_name_holds_a_variable(name: str) -> None:
    collection, text, _totals = _file(_case(1, _step(1, "GET", "/a", _at(1, "header", name, _lit("Zz9-marker-value")))))
    [header] = _requests(collection)[0]["request"]["header"]
    assert header["value"].startswith("{{sec") and "Zz9-marker-value" not in text


@pytest.mark.parametrize("mark, promised", [(PARTS_SHOWN, False), (LINES_COUNTED, True)], ids=["now", "a set built earlier"])
def test_a_variable_in_place_of_a_literal_does_not_promise_that_the_file_lacks_the_value(mark: int, promised: bool) -> None:
    _collection, said, _totals = _file(_case(1, _step(1, "GET", "/a", _at(1, "header", "X-Session-Id", _lit("Zz9-marker-value")))), mark=mark)
    assert "впишите" in said and ("в файл не попадает" in said) is promised


def test_a_literal_that_reads_as_a_secret_is_a_variable_and_a_token_of_a_step_is_behind_the_scheme() -> None:
    jwt = "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + "c2lnbmF0dXJlMTIzNDU2Nzg5"
    collection, text, _totals = _file(_case(1, _step(1, "POST", "/login", outputs=[_out("token", "/token")]), _step(2, "POST", "/a", _at(1, "body", "/t", _lit(jwt)),
                                                                                                              _at(2, "header", "Authorization", _from("STEP-1", "token")))))
    second = _requests(collection)[1]["request"]
    assert jwt not in text and re.fullmatch(r'\{"t":"\{\{sec\d+\}\}"\}', second["body"]["raw"])
    assert second["header"][0] == {"key": "Authorization", "value": "{{auth_scheme}}{{tk1_s1_1}}"}
    assert "auth_scheme" in [row["key"] for row in collection["variable"]]
    assert "как в документе (бывает «Bearer » или «Token »)" in collection["info"]["description"]["content"]


def test_a_preparation_that_deletes_is_left_to_the_person() -> None:
    setup = [{"setup_id": f"SETUP-{n}", "display_order": n, "precondition_index": n - 1, "operation": _http(method, "/a"), "inputs": inputs, "outputs": []}
             for n, method, inputs in ((1, "DELETE", []), (2, "POST", [_at(1, "header", "X-HTTP-Method-Override", _lit("DELETE"))]))]
    action = {"kind": "project_action", "capability_id": "CAP-1"}
    inputs = [_in(n, {"location": "arg", "name": name}, _lit(value)) for n, (name, value) in enumerate((("method", "POST"), ("path", "/a"), ("params", {"_method": "delete"})), 1)]
    setup.append({"setup_id": "SETUP-3", "display_order": 3, "precondition_index": 2, "operation": action, "inputs": inputs, "outputs": []})
    collection, _text, _totals = _file(_case(1, _step(1, "GET", "/a"), setup=setup, preconditions=["Удалить старое", "Подменить метод", "Подменить формой"]))
    [folder] = collection["item"]
    assert [item["name"] for item in folder["item"]] == ["Шаг 1 · Шаг"]
    assert all(text in folder["description"]["content"] for text in ("Удалить старое", "Подменить метод", "Подменить формой"))


def test_each_variant_that_deletes_is_named_by_its_own_number() -> None:
    variants = [{**_case(order, _step(1, "DELETE", "/a/{id}", _at(1, "path", "id", _lit(order)))), "param_group": "PG-1", "design_refs": [{"parameter": "P-id", "class": f"C-{order}", "value": order}]} for order in (1, 2)]
    document = {**_doc(*variants, valid=False), "schema_version": "1.1.0"}
    document["requirements"][0]["design"] = {"parameters": [{"id": "P-id", "name": "номер", "valid": [{"id": "C-1"}, {"id": "C-2"}], "invalid": []}]}
    _collection, totals = build(document, 0)
    assert totals["delete_cases"] == ["ТК-1 (вариант 1)", "ТК-1 (вариант 2)"]


def test_the_requests_that_delete_are_counted_with_their_cases() -> None:
    delete = lambda order, source: _step(order, "DELETE", "/a/{id}", _at(1, "path", "id", source))  # noqa: E731 (a short rule of this one test, named where it is used)
    own = _case(1, _step(1, "POST", "/a", outputs=[_out("id", "/id")]), delete(2, _from("STEP-1", "id")))
    ready = _case(2, delete(1, _lit(5)))
    found = _case(3, _step(1, "GET", "/a", outputs=[_out("id", "/0/id")]), delete(2, _from("STEP-1", "id")))  # an id a search gave is of data that were there
    collection, _text, totals = _file(own, ready, found)
    assert (totals["deletes"], totals["ready_deletes"], totals["delete_cases"]) == (3, 2, ["ТК-1", "ТК-2", "ТК-3"])
    said = collection["info"]["description"]["content"]
    assert "удаляют данные: 3 (ТК-1, ТК-2, ТК-3), из них 2 — по готовому адресу" in said and "только на тестовом стенде" in said and "в своё облако" in said
    assert all("только на тестовом стенде" in folder["description"]["content"] and "просмотри их до запуска" in folder["description"]["content"] for folder in collection["item"])


def test_a_variable_the_person_writes_by_hand_is_named_and_never_unset() -> None:
    manual = _step(1, "POST", "", operation={"kind": "project_action", "capability_id": "CAP-1"}, outputs=[_result("id")])
    collection, _text, _totals = _file(_case(1, manual, _step(2, "GET", "/a/{id}", _at(1, "path", "id", _from("STEP-1", "id")))))
    assert "tk1_s1_1_u" in collection["item"][0]["description"]["content"]
    assert not [script for script in _scripts(collection, "prerequest") if "unset" in script]


def test_the_run_label_is_one_variable_the_collection_makes_itself() -> None:
    expect = [_check(_body("/x"), "equals", "имя-<метка прогона>"), _check(_body("/x"), "matches", expected=_regex("^имя-<метка прогона>$"))]
    collection, text, _totals = _file(_case(1, _step(1, "POST", "/a", _at(1, "body", "/x", _lit("имя-{<метка прогона>")), expect=expect)))
    assert "{{{" not in text and _requests(collection)[0]["request"]["body"]["raw"].endswith('{{run_label}}"}')
    assert 'pm.collectionVariables.set("run_label"' in _scripts(collection, "prerequest")[0]
    assert [line.count('join(pm.collectionVariables.get("run_label"))') for line in _scripts(collection)[0].splitlines() if "pm.test(" in line][-2:] == [1, 1]


def test_the_first_request_of_every_case_makes_a_new_label() -> None:
    """The variables of a collection outlive a run: with the label of the run before the stand says «already exists»."""
    send = _at(1, "body", "/x", _lit("имя-<метка прогона>"))
    cases = [_case(number, _step(1, "POST", "/a", send), _step(2, "POST", "/b", send)) for number in (1, 2)]
    kept = ["if (!pm.collectionVariables" in script for script in _scripts(_file(*cases, mark=PARTS_SHOWN)[0], "prerequest")]
    assert kept == [False, True, False, True]
    assert all("if (!pm.collectionVariables" in script for script in _scripts(_file(*cases, mark=LINES_COUNTED)[0], "prerequest"))


@pytest.mark.skipif(NODE is None, reason="no node")
def test_a_pattern_takes_the_letters_the_document_means(tmp_path: Path) -> None:
    def verdict(pattern: str, value: str) -> list[bool]:
        collection, _text, _totals = _file(_case(1, _step(1, "GET", "/a", expect=[_check(_body("/f"), "matches", expected=_regex(pattern))])), mark=PARTS_SHOWN)
        return _verdicts(tmp_path, _requests(collection)[0], [({"f": value}, {}, {})])[0]

    assert verdict(r"^[\w ]+$", "Иван Петров") == [True] and verdict(r"^\w{,4}$", "Аня") == [True] and verdict(r"^\w+$", "Аня!") == [False]


@pytest.mark.parametrize("pattern", [r"\bАня\b", r"^\W+$"])
def test_a_pattern_javascript_reads_another_way_is_left_to_the_eyes(pattern: str) -> None:
    case = _case(1, _step(1, "GET", "/a", expect=[_check(_body("/f"), "matches", expected=_regex(pattern))]))
    assert "RegExp" not in "".join(_scripts(_file(case, mark=PARTS_SHOWN)[0])) and "RegExp" in "".join(_scripts(_file(case, mark=LINES_COUNTED)[0]))


def test_a_text_of_a_document_is_shown_as_text_and_a_token_in_it_is_not_shown() -> None:
    hostile = "![x](https://evil.example/p.png) <img src=x> a\u202eb"
    jwt = "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + "c2lnbmF0dXJlMTIzNDU2Nzg5"
    step = _step(1, "GET", "/a", action="Вызвать с " + jwt, expect=[_check(_body("/t", "object"), "equals", {"t": jwt})])
    collection, text, _totals = _file(_case(1, step, title=hostile, preconditions=[hostile]))
    said = collection["item"][0]["description"]["content"]
    assert jwt not in text and "\u202e" not in text and not re.search(r"(?<!\\)<img|!\[x\]\(", said)
    assert _scripts(collection) == [] and "Проверить глазами" in _requests(collection)[0]["request"]["description"]["content"]  # no check against a token


@pytest.mark.parametrize("pattern, kept", [("(a+)+$", False), ("(?i)a", False), ("a++", False), ("a\\Z", False), ("(a)\\1", False), ("a*b*c*", False), ("x" * 201, False), ("^[a-z]+$", True),
                                           ("(?:ab){2}", False), ("(?:ab)?c", True), ("\\d{3}-\\d{4}", True)])
def test_a_pattern_that_can_run_for_ever_or_read_otherwise_is_left_to_the_person(pattern: str, kept: bool) -> None:
    collection, text, _totals = _file(_case(1, _step(1, "GET", "/a", expect=[_check(_body("/x"), "matches", expected=_regex(pattern))])))
    script = "".join(_scripts(collection))
    assert "sec1" not in text  # a pattern is not a secret the person writes
    assert safe_pattern(pattern) is kept and ("new RegExp" in script) is kept and ("Проверить глазами" in _requests(collection)[0]["request"].get("description", {}).get("content", "")) is (not kept)


@pytest.mark.parametrize("repeat", ["a?", "a??", "a{0,1}", "a{0,1}?", "a{1,2}", "(?:a)?"])
def test_many_repeats_with_a_choice_are_left_to_the_person(repeat: str) -> None:
    assert not safe_pattern("^" + repeat * 24 + "a$")


@pytest.mark.parametrize("pattern", ["a*b*" + "c?" * 5, "a{0,2000}b{0,2000}c{0,2000}", "a{,99}" * 3])
def test_repeats_with_a_choice_count_together_with_the_open_ones(pattern: str) -> None:
    assert not safe_pattern(pattern)


@pytest.mark.parametrize("sign", ["\\?", "[?]", "\\{0,9}", "[*+{]", "a{}"])
def test_a_sign_of_a_repeat_that_is_text_is_not_counted(sign: str) -> None:
    assert safe_pattern("^" + sign * (150 // len(sign)) + "$")


@pytest.mark.parametrize("pattern", [
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})?$",
    r"^\+?\d{1,3}?[- ]?\(?\d{3}\)?[- ]?\d{3}[- ]?\d{2}[- ]?\d{2}$",
    r"^-?\d+(?:\.\d+)?$", r"^https?://[^ ]+/[^ ]*$", r"^.{1,255}$", r"^.{1,2000}$", r"^owners/\d+$",
])
def test_an_ordinary_pattern_of_a_document_stays_a_check(pattern: str) -> None:
    assert safe_pattern(pattern)


@pytest.mark.parametrize("pattern", [".*.{999}b", "a+a{900}b", "(?:a|a)" * 11, "^" + "(?:a|b|c)" * 7, "((a|b)|(c|d))" * 6, "a.*b.*c", "^a|b.*c.*d"])
def test_a_choice_of_words_and_a_search_without_a_start_are_counted(pattern: str) -> None:
    assert not safe_pattern(pattern)


@pytest.mark.parametrize("pattern", ["^[0-9a-f]{64}$", "^[0-9A-F]{128}$", "^(?:NEW|PAID|SENT|DONE|LOST)$", "(?:owner|visit) \\d+", "id=.*;", "^a.*b.*$", "[|(]" * 20, "\\|" * 20])
def test_a_choice_of_a_few_words_stays_a_check(pattern: str) -> None:
    assert safe_pattern(pattern)


def test_a_check_no_script_reads_is_left_to_the_person_and_makes_no_variable() -> None:
    schema = {"kind": "schema_ref", "uri": "schemas/a.json", "sha256": "sha256:" + "a" * 64, "draft": "2020-12", "provenance": ["a:1"]}
    collection, text, _totals = _file(_case(1, _step(1, "GET", "/a", expect=[_check(_body("/x", "object"), "schema_matches", expected=schema)])))
    assert _scripts(collection) == [] and "Проверить глазами" in _requests(collection)[0]["request"]["description"]["content"] and "sec1" not in text


def test_a_script_holds_the_data_of_a_document_as_literals_only() -> None:
    expect = [_check(_body("/" + PAY), "equals", PAY), _check({"kind": "http_header", "name": PAY}, "contains", PAY), _check({"kind": "http_status"}, "equals", 200)]
    collection, _text, _totals = _file(_case(1, _step(1, "GET", "/a", expect=expect, outputs=[_out("v", "/" + PAY)]),
                                             _step(2, "GET", "/a/{v}", _at(1, "path", "v", _from("STEP-1", "v")), action=PAY), title=PAY))
    lines = [line for script in _scripts(collection) for line in script.splitlines()]
    shapes = [re.sub(r'"(?:[^"\\]|\\.)*"', "S", line) for line in lines]
    assert lines and not [shape for shape in shapes if "alert(1)" in shape or "process.exit" in shape]
    assert not [line for line in lines if any(mark in line for mark in OPENINGS)]


def test_two_builds_of_one_document_are_equal() -> None:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert render(build(document)[0]) == render(build(document)[0])


_FAKE = """
const vars = new Map(); const fails = [];
let response = null;
const pm = { collectionVariables: { get: (k) => vars.get(k), set: (k, v) => vars.set(k, String(v)), unset: (k) => vars.delete(k) },
  response: { json: () => response, get code() { return 200; }, headers: { get: () => undefined } },
  test: (name, fn) => { try { fn(); } catch (error) { fails.push(name); } },
  expect: (value) => ({ to: { eql: (other) => { if (JSON.stringify(value) !== JSON.stringify(other)) { throw new Error("no"); } } } }) };
const subst = (text) => text.replace(/[{][{]([A-Za-z0-9_]+)[}][}]/g, (all, name) => (vars.has(name) ? vars.get(name) : all));
"""


@pytest.mark.skipif(NODE is None, reason="no node")
def test_a_value_of_an_answer_cannot_change_the_next_address_or_body(tmp_path: Path) -> None:
    outputs = [_out("slug", "/article/slug")]
    steps = [_step(1, "POST", "/articles", outputs=outputs),
             _step(2, "DELETE", "/articles/{slug}", _at(1, "path", "slug", _from("STEP-1", "slug")), _at(2, "body", "/note", _from("STEP-1", "slug")))]
    collection, _text, _totals = _file(_case(1, *steps))
    first, second = (item for item in _requests(collection))
    save = next("\n".join(event["script"]["exec"]) for event in first["event"] if event["listen"] == "test")
    url, body = second["request"]["url"], second["request"]["body"]["raw"]
    values = ["{{tk1_p1_token}}", "{% file 'x' %}", "../users/1", "", '","admin":true,"x":"', ".."]
    script = _FAKE + f"""
const values = {json.dumps(values)};
const out = [];
for (const value of values) {{
  vars.clear(); fails.length = 0; response = {{ article: {{ slug: value }} }};
  (() => {{ {save} }})();
  out.push({{ url: subst({json.dumps(url)}), body: subst({json.dumps(body)}), accepted: fails.length === 0 }});
}}
console.log(JSON.stringify(out));
"""
    path = tmp_path / "run.js"
    path.write_text(script, encoding="utf-8")
    done = subprocess.run([NODE, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    answers = json.loads(done.stdout)
    assert [row["accepted"] for row in answers] == [False, False, True, False, True, False]
    assert [row["url"].split("?")[0].split("/")[1:] for row in answers if row["url"] != url] == [["articles", "..%2Fusers%2F1"], ["articles", "%22%2C%22admin%22%3Atrue%2C%22x%22%3A%22"]]
    assert all(json.loads(row["body"]).keys() == {"note"} for row in answers if "{{" not in row["body"])


# A check of a script is run, not read: what chai does on a value of a wrong type is repeated here, the guard against a missing value is the script's own.
_CHECKS = """
const vars = new Map(); let results = []; let answer = undefined; let head = {};
const same = (a, b) => a === b || (a !== undefined && b !== undefined && JSON.stringify(a) === JSON.stringify(b));
const chai = (value, negate) => {
  const check = (ok) => { if (ok === negate) { throw new Error("no"); } };
  const number = () => { if (typeof value !== "number") { throw new Error("type"); } };
  const self = {
    get to() { return self; }, get be() { return self; }, get have() { return self; }, get at() { return self; }, get deep() { return self; },
    get not() { return chai(value, !negate); },
    eql: (other) => check(same(value, other)),
    include: (other) => { if (typeof value !== "string" && !Array.isArray(value)) { throw new Error("type"); } check(value.includes(other)); },
    above: (x) => { number(); check(value > x); }, least: (x) => { number(); check(value >= x); },
    below: (x) => { number(); check(value < x); }, most: (x) => { number(); check(value <= x); },
    lengthOf: (n) => { if (value === null || value === undefined || value.length === undefined) { throw new Error("type"); } check(value.length === n); },
  };
  return self;
};
const pm = { collectionVariables: { get: (k) => vars.get(k), set: (k, v) => vars.set(k, String(v)), unset: (k) => vars.delete(k) },
  response: { json: () => { if (answer === undefined) { throw new Error("not json"); } return answer; }, code: 200, headers: { get: (name) => head[name] } },
  test: (name, fn) => { try { fn(); results.push(true); } catch (error) { results.push(false); } },
  expect: (value) => chai(value, false) };
"""


def _verdicts(tmp_path: Path, item: dict, answers: list[tuple[dict, dict, dict]]) -> list[list[bool]]:
    """What each check of *item* says of each answer ``(body, headers, saved variables)``."""
    [script] = ["\n".join(event["script"]["exec"]) for event in item["event"] if event["listen"] == "test"]
    path = tmp_path / "checks.js"
    path.write_text(_CHECKS + f"""
const out = [];
for (const [body, headers, saved] of {json.dumps(answers)}) {{
  vars.clear(); results = []; answer = body; head = headers;
  for (const [name, value] of Object.entries(saved)) {{ vars.set(name, value); }}
  (() => {{ {script} }})();
  out.push(results);
}}
console.log(JSON.stringify(out));
""", encoding="utf-8")
    return json.loads(subprocess.run([NODE, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout)


@pytest.mark.skipif(NODE is None, reason="no node")
def test_a_text_too_long_for_a_pattern_is_red_and_says_why(tmp_path: Path) -> None:
    collection, _text, _totals = _file(_case(1, _step(1, "GET", "/a", expect=[_check(_body("/f"), "matches", expected=_regex("^a+$"))])))
    [item] = _requests(collection)
    assert _verdicts(tmp_path, item, [({"f": "a" * 2000}, {}, {}), ({"f": "a" * 2001}, {}, {})]) == [[True], [False]]
    assert literal("текст длиннее 2000 знаков, проверить глазами") in "".join(_scripts(collection))


# (the answer as the stand sends it, what «exists», «not exists», «contains b» and «equals b» of the whole body say)
_ANSWERS = [('{"a": "b"}', [True, False, False, False]), ('["b"]', [True, False, True, False]), ("5", [True, False, False, False]), ('"b"', [True, False, True, True]),
            ("b", [True, False, True, True]), ("", [False, True, False, False]), ("<html>b</html>", [True, False, True, False])]


def _raw_verdicts(tmp_path: Path, item: dict, bodies: list[str]) -> list[list[bool]]:
    """What each check of *item* says of each answer by the text of its body."""
    [script] = ["\n".join(event["script"]["exec"]) for event in item["event"] if event["listen"] == "test"]
    path = tmp_path / "raw.js"
    path.write_text(_CHECKS + f"""
const out = [];
for (const text of {json.dumps(bodies)}) {{
  vars.clear(); results = [];
  pm.response = {{ json: () => JSON.parse(text), text: () => text, code: 200, headers: {{ get: () => undefined }} }};
  (() => {{ {script} }})();
  out.push(results);
}}
console.log(JSON.stringify(out));
""", encoding="utf-8")
    return json.loads(subprocess.run([NODE, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout)


def _whole_body(mark: int) -> dict:
    checks = [_check(_body("/x"), "exists"), _check(_body("/x"), "not_exists"), _check(_body("/x"), "contains", "b"), _check(_body("/x"), "equals", "b")]
    document = _doc(_case(1, _step(1, "GET", "/a", expect=checks)), valid=False)
    for expectation in document["test_cases"][0]["steps"][0]["expectations"]:
        expectation["assertions"][0]["actual"]["pointer"] = ""  # the whole body: the words of the helper are of a field
    [item] = _requests(build(document, mark)[0])
    return item


@pytest.mark.skipif(NODE is None, reason="no node")
def test_the_checks_of_the_whole_body_read_an_answer_that_is_no_json(tmp_path: Path) -> None:
    """A stand that answers with plain text: «contains» failed on a right answer and «no body» passed with a body (live review 27.12)."""
    said = _raw_verdicts(tmp_path, _whole_body(PARTS_SHOWN), [body for body, _verdict in _ANSWERS])
    assert said == [verdict for _body_, verdict in _ANSWERS], said


def test_a_set_published_before_keeps_the_script_of_the_body() -> None:
    old, new = ("\n".join(event["script"]["exec"]) for mark in (LINES_COUNTED, PARTS_SHOWN) for event in _whole_body(mark)["event"] if event["listen"] == "test")
    assert "catch (error) { return undefined; }" in old and "pm.response.text()" not in old and "pm.response.text()" in new


@pytest.mark.skipif(NODE is None, reason="no node")
def test_a_check_of_what_an_answer_does_not_have_is_red(tmp_path: Path) -> None:
    field, header = _body("/f"), {"kind": "http_header", "name": "X-F"}
    on_field = [_check(field, "exists"), _check(field, "not_exists"), _check(field, "equals", "abc"), _check(field, "not_equals", "x"), _check(field, "contains", "b"),
                _check(_body("/n", "integer"), "greater_than", 1), _check(field, "length_equals", 3), _check(field, "matches", expected=_regex("^.+$"))]
    on_header = [_check(header, "exists"), _check(header, "not_exists"), _check(header, "equals", "abc"), _check(header, "not_equals", "x"), _check(header, "contains", "b"),
                 _check(header, "matches", expected=_regex(".+"))]
    collection, _text, _totals = _file(_case(1, _step(1, "GET", "/a", expect=[*on_field, *on_header])))
    [item] = _requests(collection)
    absent, null, empty, text = _verdicts(tmp_path, item, [({}, {}, {}), ({"f": None, "n": None}, {}, {}), ({"f": "", "n": 0}, {"X-F": ""}, {}), ({"f": "abc", "n": 2}, {"X-F": "abc"}, {})])
    nothing = [False, True, False, False, False, False]
    assert absent == [False, True, False, False, False, False, False, False, *nothing]
    assert null == [True, False, False, True, False, False, False, False, *nothing]
    assert empty == [True, False, False, True, False, False, False, False, True, False, False, True, False, False]
    assert text == [True, False, True, True, True, True, True, True, True, False, True, True, True, True]


@pytest.mark.skipif(NODE is None, reason="no node")
def test_a_check_against_a_value_no_step_saved_is_red(tmp_path: Path) -> None:
    field = _body("/f")
    checks = [_check(_from("STEP-1", "v"), "not_equals", "x"), _check(_from("STEP-1", "v"), "matches", expected=_regex(".+")),
              _check(field, "not_equals", expected=_from("STEP-1", "v")), _check(field, "contains", expected=_from("STEP-1", "v"))]
    collection, _text, _totals = _file(_case(1, _step(1, "POST", "/a", outputs=[_out("v", "/v")], expect=[_check({"kind": "http_status"}, "equals", 200)]), _step(2, "GET", "/b", expect=checks)))
    second = _requests(collection)[1]
    [variable] = re.findall(r"tk1_s1_\w+", json.dumps(second))[:1]
    nothing, held, missing = _verdicts(tmp_path, second, [({"f": "undefined"}, {}, {}), ({"f": "abc"}, {}, {variable: "b"}), ({}, {}, {variable: "undefined"})])
    assert nothing == [False, False, False, False]
    assert held == [True, True, True, True]
    assert missing[2:] == [False, False]


def _with_arrays() -> dict:
    """A case whose preparation and second step send an array; a member of the second is an output of the first."""
    setup = [{"setup_id": "SETUP-1", "display_order": 1, "precondition_index": 0, "operation": _http("POST", "/tags"), "inputs": [_at(1, "body", "/names/0", _lit("a")), _at(2, "body", "/names/1", _lit("b"))],
              "outputs": []}]
    first = _step(1, "POST", "/users", _at(1, "body", "/name", _lit("Анна")), outputs=[_out("userName", "/name")], expect=[_check({"kind": "http_status"}, "equals", 200)])
    second = _step(2, "POST", "/articles", _at(1, "body", "/title", _lit("Т")), _at(2, "body", "/tagList/0", _lit("{{x}}")), _at(3, "body", "/tagList/1", _from("STEP-1", "userName")),
                   expect=[_check({"kind": "http_status"}, "equals", 200)])
    return _case(1, first, second, setup=setup, preconditions=["Есть метки"])


def test_a_step_and_a_preparation_with_an_array_are_requests() -> None:
    collection, _text, totals = _file(_with_arrays(), mark=PARTS_SHOWN)
    prepared, _first, second = _requests(collection)
    assert json.loads(prepared["request"]["body"]["raw"]) == {"names": ["a", "b"]} and totals["requests"] == 2
    raw = second["request"]["body"]["raw"]
    assert "{{x}}" not in raw and re.search(r'"\{\{tk1_s1_1_j\}\}"\]', raw)
    assert json.loads(raw)["tagList"] == ["{{x}}", "{{tk1_s1_1_j}}"]
    assert "description" not in collection["item"][0]


def test_a_collection_of_an_earlier_rule_leaves_them_to_the_person() -> None:
    collection, _text, totals = _file(_with_arrays(), mark=LINES_COUNTED)
    said = collection["item"][0]["description"]["content"]
    assert totals["requests"] == 1 == len(_requests(collection)) and "Подготовить вручную: предусловие 1" in said and "Шаг 2 — сделайте вручную" in said


def test_two_preparations_of_one_precondition_left_to_the_person_are_one_line() -> None:
    setup = [{"setup_id": f"SETUP-{number}", "display_order": number, "precondition_index": 0, "operation": _http("DELETE", f"/tags/{number}"), "inputs": [], "outputs": []}
             for number in (1, 2)]
    collection, _text, _totals = _file(_case(1, _step(1, "GET", "/tags"), setup=setup, preconditions=["Меток нет"]))
    said = collection["item"][0]["description"]["content"]
    assert said.count("Подготовить вручную: предусловие 1") == 1 and "Меток нет" in said, said
