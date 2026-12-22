"""FaT-EC: the map of what the project's own tests already call — code reads the scanned test files, never runs them."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

OWNER_CONTROLLER = """package org.example.owner;

public class OwnerController {
    public String show(int id) { return "owners/ownerDetails"; }
}
"""

OWNER_TESTS = """package org.example.owner;

import org.junit.jupiter.api.Test;

class OwnerControllerTests {
    @Test
    void showsOwner() throws Exception {
        mockMvc.perform(get("/api/owners/{ownerId}", 1).param("lastName", "Franklin"))
            .andExpect(status().isOk())
            .andExpect(view().name("owners/ownerDetails"));
    }

    @Test
    void rejectsEmptyForm() throws Exception {
        // a comment with get("/hidden")
        mockMvc.perform(post("/api/owners/new").param("firstName", "George")).andExpect(status().isBadRequest());
    }

    @Test
    void refusesNegativeId() {
        OwnerController controller = new OwnerController();
        assertThrows(IllegalArgumentException.class, () -> controller.show(-1));
    }
}
"""

PY_TESTS = """import pytest
from app import create_app


def test_missing_item(client):
    response = client.get("/items/17")
    assert response.status_code == 404


def test_bad_value():
    with pytest.raises(ValueError):
        create_app("Secret-Value-123")
"""


def _write(root: Path, relative: str, text: str) -> dict:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return {"project_path": relative, "kind": "test" if "test" in relative.lower() else "source",
            "content_digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}


def _project(tmp_path: Path) -> tuple[Path, dict, list[str]]:
    rows = [_write(tmp_path, "src/main/java/org/example/owner/OwnerController.java", OWNER_CONTROLLER),
            _write(tmp_path, "src/test/java/org/example/owner/OwnerControllerTests.java", OWNER_TESTS),
            _write(tmp_path, "app.py", "def create_app(value=None):\n    return value\n"),
            _write(tmp_path, "tests/test_items.py", PY_TESTS)]
    return tmp_path, {"files": rows}, ["src/main/java/org/example/owner/OwnerController.java", "app.py"]


def test_the_map_names_endpoints_classes_and_outcomes_without_code_or_data(tmp_path: Path) -> None:
    from tools.existing_tests import build_map, render_map

    project, inventory, context = _project(tmp_path)
    value = build_map(project, inventory, context)
    assert value["GET /api/owners/{}"] == {"OwnerControllerTests": {"showsOwner": ["200", "view owners/ownerDetails"]}}
    assert value["POST /api/owners/new"] == {"OwnerControllerTests": {"rejectsEmptyForm": ["400"]}}
    assert value["OwnerController"]["OwnerControllerTests"]["refusesNegativeId"] == ["IllegalArgumentException"]
    assert value["GET /items/{}"] == {"test_items": {"test_missing_item": ["404"]}}
    assert value["app"]["test_items"]["test_bad_value"] == ["ValueError"]
    assert "GET /hidden" not in value  # a commented-out call is not a call
    text = render_map(value).decode("utf-8")
    for code in ("mockMvc", "perform", "param(", "Franklin", "George", "Secret-Value-123", "assertThrows", "{", "->"):
        assert code not in text.replace("{}", ""), code
    assert render_map(value) == render_map(copy.deepcopy(value))


def test_the_maps_of_one_reading_of_the_tests_are_the_maps_of_separate_readings(tmp_path: Path) -> None:
    from tools.existing_tests import build_map
    from tools.run_journal import closure_cache

    project, inventory, context = _project(tmp_path)
    inventory = {**inventory, "digest": "sha256:" + "a" * 64}
    alone = [build_map(project, inventory, context), build_map(project, inventory, context, file_level=True)]
    with closure_cache():  # the report: the map of the generator's context, then the map of the coverage
        together = [build_map(project, inventory, context), build_map(project, inventory, context, file_level=True)]
    assert together == alone


def test_inside_one_closure_the_tests_of_an_inventory_are_read_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import existing_tests
    from tools.run_journal import closure_cache

    project, inventory, context = _project(tmp_path)
    inventory = {**inventory, "digest": "sha256:" + "a" * 64}
    reads = []
    own_files = existing_tests.own_files
    monkeypatch.setattr(existing_tests, "own_files", lambda *args: reads.append(1) or own_files(*args))
    with closure_cache():
        existing_tests.build_map(project, inventory, context)
        existing_tests.build_map(project, inventory, context[:1], file_level=True)
    assert len(reads) == 1


KOTLIN_TESTS = """package org.example.owner

class OwnerServiceTest {
    @Test
    fun `adds an owner`() {
        assertThrows<IllegalStateException> { OwnerService().add("") }
    }

    @Test
    fun rejectsNegativeId() {
        val expected = IllegalArgumentException::class
        OwnerService().find(-1)
    }
}
"""


def _kotlin(tmp_path: Path) -> dict:
    from tools.existing_tests import build_map

    rows = [_write(tmp_path, "src/main/kotlin/org/example/owner/OwnerService.kt", "class OwnerService\n"),
            _write(tmp_path, "src/test/kotlin/org/example/owner/OwnerServiceTest.kt", KOTLIN_TESTS)]
    return build_map(tmp_path, {"files": rows}, ["src/main/kotlin/org/example/owner/OwnerService.kt"])


def test_a_kotlin_class_a_test_names_is_a_key(tmp_path: Path) -> None:
    assert set(_kotlin(tmp_path)) == {"OwnerService"}


def test_a_kotlin_test_named_in_backticks_is_in_the_map(tmp_path: Path) -> None:
    assert "adds an owner" in _kotlin(tmp_path)["OwnerService"]["OwnerServiceTest"]


def test_kotlin_exception_checks_are_outcomes(tmp_path: Path) -> None:
    assert _kotlin(tmp_path)["OwnerService"]["OwnerServiceTest"] == {"adds an owner": ["IllegalStateException"],
                                                                      "rejectsNegativeId": ["IllegalArgumentException"]}


def test_a_python_test_importing_a_class_from_the_package_root_names_its_module(tmp_path: Path) -> None:
    from tools.existing_tests import build_map

    rows = [_write(tmp_path, "src/marshmallow/schema.py", "class Schema:\n    pass\n"),
            _write(tmp_path, "src/marshmallow/__init__.py", "from marshmallow.schema import Schema\n"),
            _write(tmp_path, "tests/test_schema.py", "from marshmallow import Schema\n\n\ndef test_dump():\n    assert Schema()\n")]
    value = build_map(tmp_path, {"files": rows}, ["src/marshmallow/schema.py", "src/marshmallow/__init__.py"])
    assert value["schema"] == {"test_schema": {"test_dump": []}}


def test_a_python_import_in_parentheses_over_lines_names_its_module(tmp_path: Path) -> None:
    from tools.existing_tests import build_map

    rows = [_write(tmp_path, "src/marshmallow/decorators.py", "def post_load(fn):\n    return fn\n"),
            _write(tmp_path, "tests/test_hooks.py", "from marshmallow import (\n    Schema,\n    post_load as after,  # a hook\n)\n\n\n"
                                                    "def test_hook():\n    assert after\n")]
    assert "decorators" in build_map(tmp_path, {"files": rows}, ["src/marshmallow/decorators.py"])


def test_a_test_file_changed_after_the_scan_and_a_generated_one_are_not_in_the_map(tmp_path: Path) -> None:
    from tools.existing_tests import build_map

    project, inventory, context = _project(tmp_path)
    (project / "tests" / "test_items.py").write_text(PY_TESTS + "\n# changed\n", encoding="utf-8")
    run = project / ".pilot-runs" / ("a" * 32) / "materialization-ownership"  # tails10: a folder is a run only by the name of a run id
    run.mkdir(parents=True)
    (run / "a.json").write_text(json.dumps({"payload": {"files": [{"path": "src/test/java/org/example/owner/OwnerControllerTests.java"}]}}),
                                encoding="utf-8")
    assert build_map(project, inventory, context) != {}  # V9a: a receipt no journal binds excludes nothing
    from tools import pilot_state

    java = next(row for row in inventory["files"] if row["project_path"].endswith("OwnerControllerTests.java"))
    with pytest.MonkeyPatch.context() as journal:  # what a run wrote, as its reader says: the same path and digest
        journal.setattr(pilot_state, "written_files", lambda root: {java["project_path"]: {java["content_digest"]}})
        assert build_map(project, inventory, context) == {}


def test_the_map_is_cut_at_its_limit_with_a_line_for_the_rest() -> None:
    from tools.existing_tests import LIMIT, render_map

    value = {f"GET /resource{index:04d}/{{}}": {"ResourceTests": {f"case{index}": ["200"]}} for index in range(2000)}
    data = render_map(value)
    assert len(data) <= LIMIT + 100 and data.decode("utf-8").splitlines()[-1].startswith("- ещё ")
    many = {"Owner": {"OwnerTests": {f"m{index}": ["200", "404"] for index in range(9)}}}
    assert render_map(many).decode("utf-8") == "- Owner: OwnerTests (9 тестов; исходы: 200, 404)\n"


def _case(path: str, status: int, method: str = "GET") -> dict:
    return {"case_id": f"TC-{method}-{path}", "steps": [{
        "inputs": [{"target": {"name": "method"}, "source": {"kind": "literal", "value": method}},
                   {"target": {"name": "path"}, "source": {"kind": "literal", "value": path}}],
        "operation": {"kind": "project_action", "capability_id": "CAP-x"},
        "expectations": [{"assertions": [{"actual": {"kind": "project_result", "name": "status"}, "operator": "equals",
                                          "expected": {"kind": "literal", "value": status}}]}]}]}


@pytest.mark.parametrize(("path", "status", "method", "repeated"), [
    ("/owners/{ownerId}", 200, "GET", True),     # /api prefix of the project tests: whole segments from the end
    ("/owners/7", 200, "GET", True),
    ("/petowners/{id}", 200, "GET", False),      # not a substring match
    ("/owners/{ownerId}", 404, "GET", False),    # another outcome is a new condition
    ("/owners/{ownerId}", 200, "DELETE", False),
    ("/owners/new", 400, "POST", True),
])
def test_a_repeat_is_the_same_endpoint_by_whole_segments_and_the_same_outcome(tmp_path: Path, path: str, status: int, method: str, repeated: bool) -> None:
    from tools.existing_tests import build_map, repeats

    project, inventory, context = _project(tmp_path)
    case = _case(path, status, method)
    assert repeats({"test_cases": [case]}, build_map(project, inventory, context)) == ([case["case_id"]] if repeated else [])


def test_a_setup_step_alone_does_not_make_a_repeat_and_field_errors_are_an_outcome(tmp_path: Path) -> None:
    from tools.existing_tests import build_map, repeats

    form = OWNER_TESTS.replace('.andExpect(status().isBadRequest());',
                               '.andExpect(model().attributeHasFieldErrors("owner", "address", "telephone"));')
    (tmp_path / "src/test/java/org/example/owner").mkdir(parents=True)
    rows = [_write(tmp_path, "src/test/java/org/example/owner/OwnerControllerTests.java", form)]
    value = build_map(tmp_path, {"files": rows}, [])
    assert value["POST /api/owners/new"]["OwnerControllerTests"]["rejectsEmptyForm"] == ["field address", "field telephone"]
    case = _case("/owners/{ownerId}", 200)
    new = copy.deepcopy(case["steps"][0])
    new["inputs"][1]["source"]["value"], new["inputs"][0]["source"]["value"] = "/owners/new", "POST"
    new["expectations"][0]["assertions"][0] = {"actual": {"kind": "project_result", "name": "error_fields"}, "operator": "equals",
                                               "expected": {"kind": "literal", "value": ["lastName"]}}
    case["steps"].append(new)  # a tested setup step and a field the project tests never check
    assert repeats({"test_cases": [case]}, value) == []
    new["expectations"][0]["assertions"][0]["expected"]["value"] = ["telephone"]
    assert repeats({"test_cases": [case]}, value) == [case["case_id"]]


def test_the_review_view_adds_the_hint_and_the_map_only_with_a_map(tmp_path: Path) -> None:
    from tools.existing_tests import render_map
    from tools.review_view import render

    document = json.loads((Path(__file__).resolve().parents[1] / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json").read_text(encoding="utf-8"))
    assert render(document) == render(document, existing={}) == render(document, existing=None)
    value = {"Owner": {"OwnerTests": {"createsOwner": ["201"]}}}
    view = render(document, existing=value).decode("utf-8")
    hints = view.split("## Подсказки кода\n", 1)[1].split("\n## ", 1)[0]
    assert "Существующие тесты проекта" in hints and render_map(value).decode("utf-8").strip() in hints


def _generator_run_with_tests(tmp_path: Path, with_tests: bool):
    from tests.test_step_inputs import _generator_run, _request

    tmp_path.mkdir(parents=True, exist_ok=True)
    if with_tests:
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_part0.py").write_text("from part0 import X\n\n\ndef test_x():\n    assert X == 1\n", encoding="utf-8")
    root, attempt_id, _baseline, receipts, marker, plan, header, _plan_path, _header_path = _generator_run(tmp_path)
    _request(root, attempt_id, "tc-generator:BATCH-fixture", [marker["content_digest"], receipts[0]["digest"], plan["digest"], header["digest"]])
    return root, receipts[0]["digest"]


def test_step_inputs_give_the_generator_the_map_and_rebuild_a_changed_one(tmp_path: Path) -> None:
    from tools.existing_tests import map_path
    from tools.step_size import request_files

    root, context = _generator_run_with_tests(tmp_path, with_tests=True)
    found = request_files(root, "tc-generator:BATCH-fixture")
    rows = [row for row in found["files"] if row.get("basis") == "карта"]
    target = map_path(root, context)
    assert rows == [{"digest": context, "path": str(target), "bytes": target.stat().st_size, "basis": "карта"}], found
    original = target.read_bytes()
    assert b"- part0: test_part0 (test_x)" in original
    target.write_bytes(original.replace(b"test_x", b"test_y"))  # a changed map is built again from the frozen inputs
    request_files(root, "tc-generator:BATCH-fixture")
    assert target.read_bytes() == original


def test_without_project_tests_the_generator_inputs_are_the_ones_before(tmp_path: Path) -> None:
    from tools.step_size import request_files

    root, _context = _generator_run_with_tests(tmp_path, with_tests=False)
    found = request_files(root, "tc-generator:BATCH-fixture")
    assert not [row for row in found["files"] if row.get("basis")] and not list((root / "review-views").glob("*.existing-tests.md"))


WINDOW_TOKENS = 239_000
WORST_BATCH_TOKENS = 201_000  # FaT-BO: the worst batch estimate of the campaign plans (Petclinic and rest)


def test_the_map_of_a_big_project_keeps_the_worst_batch_in_the_window(tmp_path: Path) -> None:
    """Held before by six projects of a campaign of 28.10, which is on one machine only: a project of 700 classes with a test each, cut at the limit."""
    from tools.existing_tests import build_map, view_bytes
    from tools.step_size import TOKENS_PER_BYTE

    rows = [_write(tmp_path, f"src/mod{index}.py", "X = 1\n") for index in range(700)]
    rows += [_write(tmp_path, f"tests/test_mod{index}.py", f"from mod{index} import X\n\n\ndef test_x{index}():\n    assert X == 1\n") for index in range(700)]
    value = build_map(tmp_path, {"files": rows}, [f"src/mod{index}.py" for index in range(700)])
    data = view_bytes(value)
    assert len(value) == 700 and "- ещё ".encode("utf-8") in data  # the map of the whole project would not fit: it is cut with a line for the rest
    assert len(data) <= 16_500 and WORST_BATCH_TOKENS + len(data) * TOKENS_PER_BYTE <= WINDOW_TOKENS


@pytest.mark.parametrize("with_tests", [True, False])
def test_the_report_counts_the_map_in_the_generator_input_as_step_inputs_do(tmp_path: Path, with_tests: bool) -> None:
    """FaT-RE (hunt 3, 3.12): the report measured the batch input without the map that the list of reading of prepare gives the generator."""
    from tools.run_report import build_report
    from tools.step_size import request_files

    root, _context = _generator_run_with_tests(tmp_path, with_tests=with_tests)
    found = request_files(root, "tc-generator:BATCH-fixture")
    report, _rest = build_report(root.parent.parent, root.name)
    [call] = [row for row in report["model_calls"] if row["stage"] == "tc-generator:BATCH-fixture"]
    maps = sum(row["bytes"] for row in found["files"] if row.get("basis") == "карта")
    assert (maps > 0) is with_tests
    assert call["input_bytes"] == sum(row["bytes"] for row in found["files"]) + sum(row["bytes"] for row in found["bindings"]), (call, found)


def test_the_report_takes_the_map_prepare_wrote_and_none_without_its_file(tmp_path: Path) -> None:
    """A report of an old run is not measured by the map of a newer package: no map file, no map."""
    from tools.existing_tests import map_path
    from tools.step_size import request_files, stage_inputs

    root, context = _generator_run_with_tests(tmp_path, with_tests=True)
    maps = lambda found: [row for row in found["files"] if row.get("basis") == "карта"]  # noqa: E731
    map_path(root, context).unlink(missing_ok=True)  # an old run: the package that ran it wrote no map
    assert maps(stage_inputs(root, "tc-generator:BATCH-fixture", write_views=False)) == []
    written = maps(request_files(root, "tc-generator:BATCH-fixture"))
    assert written and maps(stage_inputs(root, "tc-generator:BATCH-fixture", write_views=False)) == written


PY_CLASSES = """import unittest
from app import create_app


class TestItems:
    def test_missing_item(self, client):
        assert client.get("/items/17").status_code == 404


class ItemsCase(unittest.TestCase):
    def test_missing_item(self):
        def test_helper():
            pass
        self.assertIsNone(create_app())
"""


def test_python_tests_in_classes_are_in_the_map_by_their_node_names(tmp_path: Path) -> None:  # review 9b2e8a65 M2
    from tools.existing_tests import build_map

    rows = [_write(tmp_path, "app.py", "def create_app(value=None):\n    return value\n"), _write(tmp_path, "tests/test_classes.py", PY_CLASSES)]
    found = build_map(tmp_path, {"files": rows}, ["app.py"])
    assert set(found["app"]["test_classes"]) == {"TestItems::test_missing_item", "ItemsCase::test_missing_item"}


def test_a_kotlin_name_in_backticks_may_hold_a_quote(tmp_path: Path) -> None:  # review 9b2e8a65 M3
    from tools.existing_tests import build_map

    text = KOTLIN_TESTS.replace("`adds an owner`", "`doesn't add an owner`")
    rows = [_write(tmp_path, "src/main/kotlin/org/example/owner/OwnerService.kt", "class OwnerService\n"),
            _write(tmp_path, "src/test/kotlin/org/example/owner/OwnerServiceTest.kt", text)]
    found = build_map(tmp_path, {"files": rows}, ["src/main/kotlin/org/example/owner/OwnerService.kt"])
    assert set(found["OwnerService"]["OwnerServiceTest"]) == {"doesn't add an owner", "rejectsNegativeId"}


def _map_of(tmp_path: Path, relative: str, text: str) -> dict:
    from tools.existing_tests import build_map

    rows = [_write(tmp_path, "src/main/java/Owner.java", "class Owner {}\n"), _write(tmp_path, relative, text)]
    return build_map(tmp_path, {"files": rows}, ["src/main/java/Owner.java"])


@pytest.mark.parametrize("head", [
    '@ParameterizedTest\n  @ValueSource(strings = {"a", "b"})\n  void rejects(String value) {',
    '@ParameterizedTest\n  @CsvSource({"a,1", "b,2"})\n  void rejects(String value, int age) {',
    '@Test\n  void rejects(@ConvertWith(Upper.class) String value) {',
    '@Test\n  @Tags({@Tag("a"), @Tag("b")})\n  public void rejects() throws Exception {',
], ids=["an array of values", "rows of values", "an annotation of a parameter", "nested annotations"])
def test_a_java_test_is_named_by_its_method(tmp_path: Path, head: str) -> None:
    text = "class OwnerTest {\n  " + head + "\n    new Owner();\n  }\n}\n"
    assert list(_map_of(tmp_path, "src/test/java/OwnerTest.java", text)["Owner"]["OwnerTest"]) == ["rejects"]


@pytest.mark.parametrize("call, key", [
    ("client.get('/users')", "GET /users"), ('client.get(f"/users/{uid}")', "GET /users/{}"), ("client.get(f'/users/{user[\"id\"]}')", "GET /users/{}"),
    ('client.post(f"{settings.API_V1_STR}/items/", json={})', "POST /items"),
], ids=["single quotes", "an f-string", "quotes inside an f-string", "a prefix in an f-string"])
def test_a_python_call_in_any_quotes_is_an_endpoint(tmp_path: Path, call: str, key: str) -> None:
    value = _map_of(tmp_path, "tests/test_users.py", f"def test_users(client):\n    response = {call}\n    assert response.status_code == 200\n")
    assert value == {key: {"test_users": {"test_users": ["200"]}}}


def test_a_python_path_joined_by_plus_is_one_endpoint() -> None:
    from tools.existing_tests import _calls

    [(endpoint, _outcomes, _codes)] = _calls("client.delete('/users/' + uid + '/roles')", python=True)
    assert endpoint == "DELETE /users/{}/roles"


@pytest.mark.parametrize("status", ["isUnprocessableEntity()", "is(HttpStatus.UNPROCESSABLE_ENTITY)"])
def test_the_status_422_is_an_outcome(tmp_path: Path, status: str) -> None:
    text = f'class OwnerTest {{\n  @Test\n  void rejects() throws Exception {{\n    mockMvc.perform(post("/owners")).andExpect(status().{status});\n  }}\n}}\n'
    assert _map_of(tmp_path, "src/test/java/OwnerTest.java", text)["POST /owners"]["OwnerTest"]["rejects"] == ["422"]


def test_a_java_character_is_no_path_of_a_call(tmp_path: Path) -> None:
    text = "class OwnerTest {\n  @Test\n  void counts() {\n    new Owner();\n    counts.get('/');\n  }\n}\n"
    assert set(_map_of(tmp_path, "src/test/java/OwnerTest.java", text)) == {"Owner"}


def test_the_coverage_reads_a_python_call_in_single_quotes(tmp_path: Path) -> None:
    from tools.existing_tests import call_pairs

    rows = [_write(tmp_path, "tests/test_users.py", "def test_users(client):\n    r = client.get('/users')\n    assert r.status_code == 200\n")]
    assert list(call_pairs(tmp_path, {"files": rows})) == ["GET /users"]
