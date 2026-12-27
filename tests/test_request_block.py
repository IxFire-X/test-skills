"""v0.9: the request block «Запрос curl …» of an HTTP step in the v6 CSV and preview — built by the code from the machine layer
(`http`, or a project action of the strict form), texts approved by the user on 26.11 (v09/postman-curl-plan.md §1)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shlex
from pathlib import Path
from typing import Any

import pytest

from tools.case_projections import LINES_COUNTED, PARTS_SHOWN, render_html_preview, render_zephyr_csv, request_block
from tools.zephyr_csv import REQUEST_HEAD

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json"
V5, V6 = "zephyr-scale-step-row-24-v5", "zephyr-scale-step-row-24-v6"
CASE = {"setup": []}


def _in(order: int, target: dict, source: dict, kind: str = "string") -> dict:
    return {"display_order": order, "target": {"sensitive": source["kind"] == "secret_handle", **target}, "source": source,
            "semantic_type": {"kind": "json", "type": kind}}


def _arg(order: int, name: str, value) -> dict:
    return _in(order, {"location": "arg", "name": name}, {"kind": "literal", "value": value})


def _action(*inputs: dict) -> dict:
    return {"operation": {"kind": "project_action", "capability_id": "CAP-web"}, "inputs": list(inputs)}


def test_an_http_step_gives_path_query_header_and_body() -> None:
    step = {"operation": {"kind": "http", "binding_profile": "http-binding-v1", "method": "PUT", "path": "/owners/{ownerId}",
                          "base_url_source": {"kind": "environment", "name": "PETCLINIC_URL", "provenance": ["README"]}},
            "inputs": [_in(1, {"location": "path", "name": "ownerId"}, {"kind": "step_output", "step_id": "STEP-1", "output_id": "ownerId"}),
                       _in(2, {"location": "query", "name": "lang"}, {"kind": "literal", "value": "ru"}),
                       _in(3, {"location": "header", "name": "X-Trace"}, {"kind": "literal", "value": "t1"}),
                       _in(4, {"location": "body", "pointer": "/firstName"}, {"kind": "literal", "value": "Анна"}),
                       _in(5, {"location": "body", "pointer": "/age"}, {"kind": "step_output", "step_id": "STEP-1", "output_id": "age"}, "integer")]}
    assert request_block(step, {"STEP-1": 1}, CASE) == "\n".join((
        REQUEST_HEAD,
        "curl -X PUT '{{PETCLINIC_URL}}/owners/{{ownerId}}?lang=ru' -H 'X-Trace: t1' -H 'Content-Type: application/json' "
        "--data-raw '{\"firstName\":\"Анна\",\"age\":{{age}}}'",
        "{{PETCLINIC_URL}} — адрес стенда (переменная окружения PETCLINIC_URL); {{ownerId}} — ownerId из ответа шага 1; "
        "{{age}} — age из ответа шага 1."))


def test_a_project_action_of_the_strict_form_gives_a_json_body() -> None:
    step = _action(_arg(1, "method", "POST"), _arg(2, "path", "/owners"), _arg(3, "body", {"lastName": "Петрова", "firstName": "Анна"}))
    assert request_block(step, {}, CASE) == "\n".join((
        REQUEST_HEAD,
        "curl -X POST '{{baseUrl}}/owners' -H 'Content-Type: application/json' --data-raw '{\"firstName\":\"Анна\",\"lastName\":\"Петрова\"}'",
        "{{baseUrl}} — адрес стенда."))


def test_params_are_the_query_of_a_get_and_the_form_of_a_post() -> None:
    get = _action(_arg(1, "method", "GET"), _arg(2, "path", "/owners"), _arg(3, "params", {"lastName": "Петрова"}))
    post = _action(_arg(1, "method", "POST"), _arg(2, "path", "/owners/new"), _arg(3, "params", {"city": "Тверь, 1"}))
    assert request_block(get, {}, CASE).splitlines()[1] == "curl -X GET '{{baseUrl}}/owners?lastName=%D0%9F%D0%B5%D1%82%D1%80%D0%BE%D0%B2%D0%B0'"
    assert request_block(post, {}, CASE).splitlines()[1] == "curl -X POST '{{baseUrl}}/owners/new' --data-urlencode 'city=Тверь, 1'"


def test_an_action_whose_helper_builds_the_request_has_no_block() -> None:
    step = _action(_arg(1, "method", "GET"), _arg(2, "path", "/owners"), _arg(3, "ownerId", 7))
    odd = _action(_arg(1, "method", {"verb": "GET"}), _arg(2, "path", "/owners"))
    assert request_block(step, {}, CASE) is None and request_block(odd, {}, CASE) is None


def test_a_secret_is_only_a_variable() -> None:
    http = {"operation": {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/owners",
                          "base_url_source": {"kind": "environment", "name": "BASE", "provenance": ["README"]}},
            "inputs": [_in(1, {"location": "query", "name": "token"}, {"kind": "secret_handle", "handle": "vault://never", "safe_label": "токен API"})]}
    action = _action(_arg(1, "method", "GET"), _arg(2, "path", "/owners"), _arg(3, "headers", {"Authorization": "Basic c2VjcmV0"}))
    blocks = request_block(http, {}, CASE) + request_block(action, {}, CASE)
    assert "vault://" not in blocks and "c2VjcmV0" not in blocks
    assert "{{токен API}} — секрет, в файл не попадает" in blocks and "-H 'Authorization: {{Authorization}}'" in blocks


def _signed(source: dict, action: str = "GET /owners") -> dict:
    return {**_get("/owners", _in(1, {"location": "header", "name": "Authorization"}, source)), "action": action, "test_data": "Тело запроса отсутствует."}


def _legend(step: dict, shown: int = 4) -> str:
    return request_block(step, {"STEP-1": 1}, CASE, shown).splitlines()[2].partition("{{Authorization}} — ")[2]


def test_the_legend_says_what_goes_into_the_header_of_the_token() -> None:
    step = _signed({"kind": "step_output", "step_id": "STEP-1", "output_id": "token"})
    assert _legend(step) == "{{token}} вместе со словом перед ним, если проект его ждёт (например «Bearer »); значение в файл не попадает."
    assert _legend(step, 3) == "секрет, в файл не попадает."  # a set built earlier keeps its words


def test_the_legend_names_no_scheme_the_project_may_not_have() -> None:
    step = _signed({"kind": "step_output", "step_id": "STEP-1", "output_id": "token"})
    assert _legend(step, 5) == "{{token}} вместе со словом перед ним, как в документе (бывает «Bearer » или «Token »); значение в файл не попадает."


def test_a_header_the_step_itself_names_is_no_secret_of_the_legend() -> None:
    assert _legend(_signed({"kind": "literal", "value": "Token broken"}, "GET /owners с заголовком Authorization: Token broken")) == "значение названо в шаге."
    kept = request_block(_signed({"kind": "literal", "value": "Token Zx81qP"}), {}, CASE, 4)
    assert "Zx81qP" not in kept and kept.endswith("{{Authorization}} — секрет, в файл не попадает.")
    assert _legend(_signed({"kind": "literal", "value": "test"}, "GET /tests/latest")) == "секрет, в файл не попадает."  # a part of another word names nothing


def test_a_quote_in_a_value_stays_one_argument() -> None:
    body = {"name": "x'; rm -rf ~; echo '"}
    line = request_block(_action(_arg(1, "method", "POST"), _arg(2, "path", "/owners"), _arg(3, "body", body)), {}, CASE).splitlines()[1]
    assert shlex.split(line)[-2:] == ["--data-raw", json.dumps(body, ensure_ascii=False, separators=(",", ":"))]


def test_the_v5_bytes_stay() -> None:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert [hashlib.sha256(render(document, V5).payload).hexdigest() for render in (render_zephyr_csv, render_html_preview)] == [
        "07f367eb1b84a3d1affe1d5684f3db245baaa252507248fbd53b806f2e0a9905", "c0c3b2c91a788b6ce6020795b5d643c8b3bd51129ccd49d945b3044119835593"]


def test_the_reader_drops_the_block_but_not_an_edited_one() -> None:
    from tools.cases_import import parse_zephyr_csv

    payload = render_zephyr_csv(json.loads(EXAMPLE.read_text(encoding="utf-8")), V6).payload
    assert REQUEST_HEAD.encode() in payload and REQUEST_HEAD not in json.dumps(parse_zephyr_csv(payload), ensure_ascii=False)
    edited = payload.decode("utf-8-sig").replace(REQUEST_HEAD, "Мой запрос:").encode("utf-8-sig")
    assert "Мой запрос:" in json.dumps(parse_zephyr_csv(edited), ensure_ascii=False)


def test_the_preview_shows_the_block_outside_a_group_only() -> None:
    from tests.test_param_groups import grouped
    from tools.canonical_document import param_groups

    document = grouped()
    in_groups = {case["case_id"] for group in param_groups(document) for case in group["cases"]}
    outside = sum(request_block(step, {item["step_id"]: item["display_order"] for item in case["steps"]}, case) is not None
                  for case in document["test_cases"] if case["case_id"] not in in_groups for step in case["steps"])
    assert render_html_preview(document, V6).payload.decode("utf-8").count(REQUEST_HEAD) == outside > 0
    assert REQUEST_HEAD not in render_html_preview(document, V5).payload.decode("utf-8")
    rows = list(csv.reader(io.StringIO(render_zephyr_csv(document, V6).payload.decode("utf-8-sig"), newline="")))
    assert sum(REQUEST_HEAD in cell for row in rows for cell in row) > outside  # the CSV has the block of every variant too


def test_a_name_that_is_no_token_has_no_block() -> None:
    form = _action(_arg(1, "method", "POST"), _arg(2, "path", "/owners/new"), _arg(3, "params", {"@/etc/passwd": "x"}))
    header = _action(_arg(1, "method", "GET"), _arg(2, "path", "/owners"), _arg(3, "headers", {"@headers.txt": "x"}))
    assert request_block(form, {}, CASE) is None and request_block(header, {}, CASE) is None


def test_a_line_break_in_a_header_or_the_path_has_no_block() -> None:
    header = _action(_arg(1, "method", "GET"), _arg(2, "path", "/owners"), _arg(3, "headers", {"X-Trace": "a\r\nX-Evil: 1"}))
    path = _action(_arg(1, "method", "GET"), _arg(2, "path", "/owners\nX"))
    assert request_block(header, {}, CASE) is None and request_block(path, {}, CASE) is None


def test_the_reader_drops_the_block_of_a_crlf_cell() -> None:
    from tools.cases_import import parse_zephyr_csv

    payload = render_zephyr_csv(json.loads(EXAMPLE.read_text(encoding="utf-8")), V6).payload.decode("utf-8-sig")
    crlf = payload.replace("\r\n", "\x00").replace("\n", "\r\n").replace("\x00", "\r\n").encode("utf-8-sig")  # Excel keeps CRLF inside a cell
    assert REQUEST_HEAD.encode() in crlf and REQUEST_HEAD not in json.dumps(parse_zephyr_csv(crlf), ensure_ascii=False)


@pytest.mark.parametrize(("mark", "whole"), [(4, False), (5, True)], ids=["a set built earlier", "now"])
def test_a_step_of_a_case_with_a_key_keeps_the_action_of_the_person_and_its_block_of_curl(mark: int, whole: bool) -> None:  # № 198: a case in the file is a rewritten one
    from tests.test_http_mechanics import _laid, _step
    from tools.cases_import import parse_zephyr_csv
    from tools.publish_test_case_bundle import build_bundle

    document, _summary = _laid(_step("/owners"))
    [case] = [case for case in document["test_cases"] if case["steps"][0]["operation"]["kind"] == "http"]
    case["management"]["external_keys"] = {"zephyr_scale": "PC-T1"}
    [step] = case["steps"]
    step["action"] = "Открыть список владельцев"
    payload = build_bundle(document, setup_shown=mark).csv_bytes
    assert REQUEST_HEAD.encode() in payload  # the package wrote that block into the case itself; the import takes it out, the file gives it back
    [read] = [found["steps"][0] for found in parse_zephyr_csv(payload) if found["key"] == "PC-T1"]
    assert (read["action"] == step["action"]) is whole and read["test_data"] == step["test_data"]


@pytest.mark.parametrize("end", ["\n", "\r\n"], ids=["LF", "the CRLF of Excel"])
def test_the_line_a_tester_wrote_below_the_block_is_read(end: str) -> None:
    from tools.cases_import import _REQUEST_BLOCK

    block = request_block(_action(_arg(1, "method", "GET"), _arg(2, "path", "/owners")), {}, CASE)
    cell = end.join(["Логин anna", "", *block.split("\n"), "", "Важно: перед шагом выключить VPN"])
    assert _REQUEST_BLOCK.sub("", cell) == end.join(["Логин anna", "", "Важно: перед шагом выключить VPN"])


@pytest.mark.parametrize(("shown", "types"), [(4, ["text/plain", "application/json"]), (5, ["text/plain"])], ids=["a set built earlier", "now"])
def test_the_type_a_step_gives_is_the_only_one(shown: int, types: list[str]) -> None:
    step = _action(_arg(1, "method", "POST"), _arg(2, "path", "/a"), _arg(3, "headers", {"content-type": "text/plain"}), _arg(4, "body", {"x": "1"}))
    step["action"] = "Отправить запрос"
    line = request_block(step, {}, CASE, shown).splitlines()[1]
    assert re.findall(r"(?i)content-type: ([a-z/]+)", line) == types


@pytest.mark.parametrize(("shown", "there"), [(4, False), (5, True)], ids=["a set built earlier", "now"])
def test_the_words_of_the_data_of_a_request_done_by_hand_are_in_the_page(shown: int, there: bool) -> None:
    from tools.case_projections import _html_test_data

    step = {"operation": {"kind": "http"}, "manual_only": True, "test_data": "Логин anna, тело как в примере из почты"}
    assert ("Логин anna" in _html_test_data(step, shown >= 5)) is there


def test_a_literal_zero_in_the_body_stays_beside_a_variable() -> None:
    step = {"operation": {"kind": "http", "binding_profile": "http-binding-v1", "method": "POST", "path": "/codes",
                          "base_url_source": {"kind": "environment", "name": "PETCLINIC_URL", "provenance": ["README"]}},
            "inputs": [_in(1, {"location": "body", "pointer": "/code"}, {"kind": "literal", "value": "0"}),
                       _in(2, {"location": "body", "pointer": "/id"}, {"kind": "step_output", "step_id": "STEP-1", "output_id": "id"}, "integer")]}
    assert "--data-raw '{\"code\":\"0\",\"id\":{{id}}}'" in request_block(step, {"STEP-1": 1}, CASE)  # the «0» is a value, not the mark of the variable


def _get(path: str, *inputs: dict) -> dict:
    return {"operation": {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": path,
                          "base_url_source": {"kind": "environment", "name": "BASE", "provenance": ["README"]}}, "inputs": list(inputs)}


def test_two_outputs_of_one_name_are_two_variables() -> None:
    step = _get("/owners/{ownerId}/pets/{petId}",
                _in(1, {"location": "path", "name": "ownerId"}, {"kind": "step_output", "step_id": "STEP-1", "output_id": "id"}),
                _in(2, {"location": "path", "name": "petId"}, {"kind": "step_output", "step_id": "STEP-2", "output_id": "id"}))
    assert request_block(step, {"STEP-1": 1, "STEP-2": 2}, CASE, 3) == "\n".join((
        REQUEST_HEAD,
        "curl -X GET '{{BASE}}/owners/{{id}}/pets/{{id_шаг2}}'",
        "{{BASE}} — адрес стенда (переменная окружения BASE); {{id}} — id из ответа шага 1; {{id_шаг2}} — id из ответа шага 2."))


def test_two_preparations_with_one_output_name_are_two_variables() -> None:
    step = _get("/owners/{ownerId}/pets/{petId}",
                _in(1, {"location": "path", "name": "ownerId"}, {"kind": "setup_output", "setup_id": "SETUP-1", "output_id": "id"}),
                _in(2, {"location": "path", "name": "petId"}, {"kind": "setup_output", "setup_id": "SETUP-2", "output_id": "id"}))
    case = {"setup": [{"setup_id": "SETUP-1", "precondition_index": 0}, {"setup_id": "SETUP-2", "precondition_index": 1}]}
    assert request_block(step, {}, case, 3).splitlines()[1] == "curl -X GET '{{BASE}}/owners/{{id}}/pets/{{id_подготовка2}}'"


def test_one_output_used_twice_is_one_variable() -> None:
    source = {"kind": "step_output", "step_id": "STEP-1", "output_id": "id"}
    step = _get("/owners/{ownerId}", _in(1, {"location": "path", "name": "ownerId"}, source), _in(2, {"location": "query", "name": "owner"}, source))
    assert request_block(step, {"STEP-1": 1}, CASE).splitlines()[1] == "curl -X GET '{{BASE}}/owners/{{id}}?owner={{id}}'"


def test_the_address_of_the_stand_used_as_a_value_is_the_same_variable() -> None:
    step = _get("/owners", _in(1, {"location": "header", "name": "Origin"}, {"kind": "environment", "name": "BASE"}))
    assert request_block(step, {}, CASE).splitlines()[1] == "curl -X GET '{{BASE}}/owners' -H 'Origin: {{BASE}}'"


def _post(*members: tuple[str, Any], said: Any = None) -> dict:
    """A POST with a literal at every pointer; *said* — the body the step shows to the person."""
    step = _get("/articles", *(_in(order, {"location": "body", "pointer": pointer}, value if isinstance(value, dict) and "kind" in value else {"kind": "literal", "value": value})
                               for order, (pointer, value) in enumerate(members, 1)))
    step["operation"]["method"] = "POST"
    return {**step, "action": "Создать статью.", "test_data": "—" if said is None else json.dumps(said, ensure_ascii=False, indent=2)}


def _sent(step: dict, shown: int = PARTS_SHOWN) -> Any:
    block = request_block(step, {"STEP-1": 1}, CASE, shown)
    return None if block is None else shlex.split(block.splitlines()[1])[-1]


@pytest.mark.parametrize("members, body", [
    ([("/a/0", "x"), ("/a/1", "y")], {"a": ["x", "y"]}),
    ([("/a/1", "y"), ("/a/0", "x")], {"a": ["x", "y"]}),
    ([("/n", 1), ("/tags/0/id", 5), ("/tags/0/name", "t")], {"n": 1, "tags": [{"id": 5, "name": "t"}]}),
    ([("/0/id", 1), ("/1/id", 2)], [{"id": 1}, {"id": 2}]),
    ([(f"/a/{number}", number) for number in range(11)], {"a": list(range(11))}),
    ([("/a", []), ("/b/0", {"0": "a key of the model"})], {"a": [], "b": [{"0": "a key of the model"}]}),
], ids=["array", "any-order", "objects", "root", "more-than-ten", "whole-values"])
def test_members_numbered_from_zero_are_an_array(members: list, body: Any) -> None:
    assert json.loads(_sent(_post(*members))) == json.loads(_sent(_post(*members, said=body))) == body


@pytest.mark.parametrize("members, said", [
    ([("/a/0", "x"), ("/a/2", "y")], None),
    ([("/a/0", "x"), ("/a/b", "y")], None),
    ([("/a/01", "x")], None),
    ([("/a/0", "x")], {"a": {"0": "x"}}),
    ([("/a/0", "x")], {"a": ["x", "y"]}),
    ([("/a/0", "x")], {"a": ["x"], "b": 1}),
], ids=["gap", "a-name-beside", "no-number", "an-object-in-the-step", "longer-in-the-step", "more-in-the-step"])
def test_numbers_that_make_no_array_give_no_request(members: list, said: Any) -> None:
    assert _sent(_post(*members, said=said)) is None


def test_a_variable_in_an_array_is_bare_for_a_number_and_quoted_for_a_string() -> None:
    step = _post(("/a/0", {"kind": "step_output", "step_id": "STEP-1", "output_id": "id"}), ("/a/1", {"kind": "step_output", "step_id": "STEP-1", "output_id": "name"}),
                 said={"a": ["<id>", "<name>"]})
    step["inputs"][0]["semantic_type"]["type"] = "integer"
    assert _sent(step) == '{"a":[{{id}},"{{name}}"]}'


def test_a_set_built_earlier_has_no_request_with_an_array() -> None:
    assert _sent(_post(("/a/0", "x")), LINES_COUNTED) is None
    assert _sent(_post(("/a", ["x"])), LINES_COUNTED) == _sent(_post(("/a", ["x"]))) == '{"a":["x"]}'


def _listing_with_a_key() -> tuple[dict[str, Any], dict[str, Any]]:
    """A set whose one HTTP case has a Key of Zephyr: the document and the step of that case."""
    from tests.test_http_mechanics import _laid, _step

    document, _summary = _laid(_step("/owners"))
    [case] = [case for case in document["test_cases"] if case["steps"][0]["operation"]["kind"] == "http"]
    case["management"]["external_keys"] = {"zephyr_scale": "PC-T1"}
    [step] = case["steps"]
    step["action"] = "Открыть список владельцев"
    return document, step


KEPT = f"\n\n{REQUEST_HEAD}\ncurl -X GET '{{{{BASE_URL}}}}/owners' -H 'X-By: hand'\n{{{{BASE_URL}}}} — адрес стенда."


@pytest.mark.parametrize(("of_the_csv", "said"), [
    (lambda step: {(step["action"], step["test_data"]): KEPT}, "kept"),  # the step is as the CSV had it: so is its block
    (lambda step: {("Открыть старый список", step["test_data"]): KEPT}, "built"),  # written anew: the block of the new request
    (lambda step: {(step["action"], step["test_data"]): ""}, "none"),  # the CSV had no block: none is added
    (lambda step: {("Открыть старый список", "—"): ""}, "none"),
], ids=["unchanged", "written anew", "had none", "had none, written anew"])
def test_the_block_of_curl_of_a_case_with_a_key_follows_the_csv(of_the_csv: Any, said: str) -> None:
    from tools.cases_import import parse_zephyr_csv
    from tools.publish_test_case_bundle import build_bundle
    from tools.zephyr_csv import InZephyr

    document, step = _listing_with_a_key()
    built = build_bundle(document, setup_shown=5).csv_bytes.decode("utf-8-sig")
    payload = build_bundle(document, setup_shown=5, stays=InZephyr((), {"PC-T1": of_the_csv(step)})).csv_bytes
    [read] = [found["steps"][0] for found in parse_zephyr_csv(payload, blocks=True) if found["key"] == "PC-T1"]
    [new] = [found["steps"][0] for found in parse_zephyr_csv(built.encode("utf-8-sig"), blocks=True) if found["key"] == "PC-T1"]
    assert read["test_data"] == {"kept": step["test_data"] + KEPT, "built": new["test_data"], "none": step["test_data"]}[said]


def test_the_import_keeps_the_block_of_a_case_with_a_key_with_its_password_hidden() -> None:
    from tools.cases_import import imported_value
    from tools.publish_test_case_bundle import build_bundle

    document, _step = _listing_with_a_key()
    payload = build_bundle(document, setup_shown=5).csv_bytes.decode("utf-8-sig")
    [line] = [line for line in payload.splitlines() if line.startswith("curl -X GET")]
    payload = payload.replace(line, line + """ --data-raw '{""password"":""Zx9-secret-1""}'""")
    value = imported_value("cases.csv", payload.encode("utf-8-sig"))
    [block] = value["blocks"]
    assert "--data-raw" in block["block"] and "<пароль>" in block["block"] and "Zx9-secret-1" not in json.dumps(value, ensure_ascii=False)


def test_a_run_that_recorded_its_skeleton_without_the_blocks_goes_on_with_it(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import cases_import, model_records
    from tools.publish_test_case_bundle import build_bundle

    document, _step = _listing_with_a_key()
    data = build_bundle(document, setup_shown=5).csv_bytes
    before = cases_import.imported_value("cases.csv", data, blocks=False)
    assert "blocks" not in before and "blocks" in cases_import.imported_value("cases.csv", data)
    monkeypatch.setattr(cases_import, "run_csv", lambda root, attempt: ("cases.csv", data))
    monkeypatch.setattr(model_records, "run_csv", lambda root, attempt: ("cases.csv", data), raising=False)
    monkeypatch.setattr(model_records, "docs_run", lambda root: False)
    monkeypatch.setattr(model_records, "_recorded_skeleton", lambda root, attempt_id: before)
    assert model_records.run_skeleton(tmp_path, {"attempt_id": "A"}) == before
