"""v0.9 fx12: what the runner will collect is judged at ``submit``, not at ``ingest`` — a pair of a relation other than ``setup`` is refused when the code shows a helper
(no annotation or only a non-test one; a function no pytest collection names) and accepted whenever there is a doubt."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers_canon import automated_document
from tests.helpers_mode_b import automation
from tools.run_tests import validate_artifact_runner_compatibility

HEAD = "package sample;\nimport org.junit.jupiter.api.*;\nimport org.junit.jupiter.params.*;\nimport org.junit.jupiter.params.provider.*;\n"


def _java(body: str) -> str:
    return HEAD + "class ProductsTest {\n" + body + "\n}\n"


def _check(tmp_path: Path, language: str, content: str, locator: dict, **kw: Path):
    document = automated_document()
    artifact = automation(document)
    java = language == "java"
    body = artifact["artifacts"]
    body["generated_files"][0].update(path="src/test/java/sample/ProductsTest.java" if java else "tests/test_products.py", language=language,
                                      framework="junit5" if java else "pytest", content=content, content_digest="sha256:" + hashlib.sha256(content.encode()).hexdigest())
    body["generated_symbols"] = [{"file_id": "FILE-products", "symbol_id": "SYMBOL-products", "locator": locator}]
    return validate_artifact_runner_compatibility(tmp_path, language, document, artifact, materialized=False, **kw)


def _method(name: str) -> dict:
    return {"kind": "java_class_method", "class_fqn": "sample.ProductsTest", "method_name": name}


def _function(name: str) -> dict:
    return {"kind": "python_module_function", "function_name": name}


HELPERS = [
    ("java", _java("  @Test void t() { count(); }\n  private static int count() { return 1; }"), _method("count")),
    ("java", _java("  @BeforeEach void count() {}\n  @Test void t() {}"), _method("count")),
    ("java", _java("  @AfterEach void count() {}\n  @Test void t() {}"), _method("count")),
    ("java", _java("  @org.junit.jupiter.api.BeforeEach void count() {}\n  @Test void t() {}"), _method("count")),
    ("java", _java("  @Override public String count() { return \"\"; }\n  @Test void t() {}"), _method("count")),
    ("python", "def test_products():\n    assert True\n\n\ndef tidy():\n    pass\n", _function("tidy")),
]
TESTS = [
    ("java", _java("  int[] a = {1, 2};\n  @ParameterizedTest @CsvSource({\"a\", \"b\"}) void rows(String s) {}"), _method("rows")),
    ("java", _java("  @OwnerTest void m() {}"), _method("m")),
    ("java", _java("  @Test void a() { if (repo.m()) { } }\n  @Test void m() {}"), _method("m")),
    ("python", "class TestOwners:\n    def test_x(self):\n        pass\n", {"kind": "python_class_method", "qualified_class_name": "TestOwners", "method_name": "test_x"}),
    ("python", "import unittest\n\n\nclass OwnerChecks(unittest.TestCase):\n    def test_x(self):\n        pass\n",
     {"kind": "python_class_method", "qualified_class_name": "OwnerChecks", "method_name": "test_x"}),
]


@pytest.mark.parametrize(("language", "content", "locator"), HELPERS)
def test_a_helper_bound_by_an_operation_is_refused_and_named(tmp_path: Path, language: str, content: str, locator: dict) -> None:
    result = _check(tmp_path, language, content, locator)
    rows = [row for row in result.diagnostics if row["code"] == "RUNNER_NOT_A_TEST"]
    name = locator.get("method_name") or locator["function_name"]
    assert result.status == "NOT_RUNNABLE" and len(rows) == 1 and name in rows[0]["message"], result.diagnostics


@pytest.mark.parametrize(("language", "content", "locator"), TESTS)
def test_what_the_runner_may_collect_is_accepted_when_there_is_a_doubt(tmp_path: Path, language: str, content: str, locator: dict) -> None:
    assert _check(tmp_path, language, content, locator).status == "READY"


@pytest.mark.parametrize(("name", "text"), [("pytest.ini", "[pytest]\npython_functions = check_*\n"), ("pyproject.toml", "[tool.pytest.ini_options]\npython_functions = [\"check_*\"]\n")])
def test_a_project_with_its_own_collection_names_is_not_judged_by_the_default_ones(tmp_path: Path, name: str, text: str) -> None:
    (tmp_path / name).write_text(text, encoding="utf-8")
    assert _check(tmp_path, "python", "def check_x():\n    pass\n", _function("check_x")).status == "READY"


def _own(tmp_path: Path, setting: str, content: str, locator: dict, folder: Path | None = None, **kw: Path):
    (tmp_path / "pytest.ini").write_text(setting, encoding="utf-8")
    return _check(folder or tmp_path, "python", content, locator, **kw)


def test_a_class_name_of_a_project_with_its_own_class_patterns_is_not_judged_by_the_default_ones(tmp_path: Path) -> None:
    locator = {"kind": "python_class_method", "qualified_class_name": "CheckOwners", "method_name": "test_x"}
    assert _own(tmp_path, "[pytest]\npython_classes = Check*\n", "class CheckOwners:\n    def test_x(self):\n        pass\n", locator).status == "READY"


def test_a_setting_two_folders_above_the_module_is_read(tmp_path: Path) -> None:
    module = tmp_path / "service" / "module"
    module.mkdir(parents=True)
    assert _own(tmp_path, "[pytest]\npython_functions = check_*\n", "def check_x():\n    pass\n", _function("check_x"), module, project_root=tmp_path).status == "READY"


_CHECKS = "[pytest]\npython_functions = check_*\n"
_CHECK_X = "def check_x():\n    pass\n"


def _scope(tmp_path: Path) -> tuple[Path, Path]:
    """(the project, a module two folders below it); the folder above the project is ``tmp_path``."""
    module = tmp_path / "project" / "service" / "module"
    module.mkdir(parents=True)
    return tmp_path / "project", module


def test_a_setting_above_the_project_is_no_setting_of_it(tmp_path: Path) -> None:
    project, module = _scope(tmp_path)
    result = _own(tmp_path, _CHECKS, _CHECK_X, _function("check_x"), module, project_root=project)
    assert result.status == "NOT_RUNNABLE" and [row["code"] for row in result.diagnostics] == ["RUNNER_NOT_A_TEST"]


def test_a_setting_further_than_three_folders_above_the_module_is_not_read(tmp_path: Path) -> None:
    module = tmp_path / "a" / "b" / "c" / "d"
    module.mkdir(parents=True)
    assert _own(tmp_path, _CHECKS, _CHECK_X, _function("check_x"), module, project_root=tmp_path).status == "NOT_RUNNABLE"
    (tmp_path / "pytest.ini").unlink()
    assert _own(tmp_path / "a", _CHECKS, _CHECK_X, _function("check_x"), module, project_root=tmp_path).status == "READY"


def test_a_setting_in_the_root_of_the_project_is_read(tmp_path: Path) -> None:
    project, module = _scope(tmp_path)
    (project / "pytest.ini").write_text(_CHECKS, encoding="utf-8")
    assert _check(module, "python", _CHECK_X, _function("check_x"), project_root=project).status == "READY"


def test_the_root_of_the_project_is_the_folder_it_names_whatever_the_way_it_is_written(tmp_path: Path) -> None:
    project, module = _scope(tmp_path)
    (project / "pytest.ini").write_text(_CHECKS, encoding="utf-8")
    assert _check(module, "python", _CHECK_X, _function("check_x"), project_root=project / "service" / "..").status == "READY"


def test_a_setting_the_project_is_not_told_is_read_in_the_module_folder_only(tmp_path: Path) -> None:
    project, module = _scope(tmp_path)
    (project / "pytest.ini").write_text(_CHECKS, encoding="utf-8")
    assert _check(module, "python", _CHECK_X, _function("check_x")).status == "NOT_RUNNABLE"
    (module / "pytest.ini").write_text(_CHECKS, encoding="utf-8")
    assert _check(module, "python", _CHECK_X, _function("check_x")).status == "READY"


@pytest.mark.parametrize("folder", ["module", "project"])
def test_a_link_in_the_project_is_no_setting(tmp_path: Path, folder: str) -> None:
    project, module = _scope(tmp_path)
    outside = tmp_path / "outside.ini"
    outside.write_text(_CHECKS, encoding="utf-8")
    try:
        (module.parent.parent if folder == "project" else module).joinpath("pytest.ini").symlink_to(outside)
    except OSError:
        pytest.skip("no symbolic link here")
    assert _check(module, "python", _CHECK_X, _function("check_x"), project_root=project).status == "NOT_RUNNABLE"


def test_every_caller_of_the_runner_check_and_of_the_closed_request_names_the_project() -> None:
    """The settings of pytest are read up to the root of the project, so each caller says where the root is (the checks cannot know it from the module alone)."""
    import ast

    needs = {"validate_artifact_runner_compatibility", "build_closed_execution_request"}
    seen = []
    for path in sorted(Path(validate_artifact_runner_compatibility.__code__.co_filename).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = node.func.id if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else node.func.attr if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) else None
            if name in needs:
                seen.append((path.name, node.lineno, name, "project_root" in {keyword.arg for keyword in node.keywords} or len(node.args) > (5 if name == "build_closed_execution_request" else 4)))
    assert len(seen) == 5 and [row for row in seen if not row[3]] == [], seen


def test_a_setting_too_large_to_read_whole_is_no_evidence(tmp_path: Path) -> None:
    assert _own(tmp_path, "# " + "x" * (1024 * 1024), "def check_x():\n    pass\n", _function("check_x")).status == "READY"


def test_a_setting_that_cannot_be_read_is_no_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_tests

    def locked(*_args: object, **_kw: object) -> None:
        raise OSError("locked")

    monkeypatch.setattr(run_tests, "open", locked, raising=False)
    assert _own(tmp_path, "[pytest]\n", "def check_x():\n    pass\n", _function("check_x")).status == "READY"


def test_a_module_written_with_a_dotdot_segment_is_the_folder_it_names(tmp_path: Path) -> None:
    project, module = _scope(tmp_path)
    (project / "pytest.ini").write_text(_CHECKS, encoding="utf-8")
    assert _check(module / ".." / "module", "python", _CHECK_X, _function("check_x"), project_root=project.resolve()).status == "READY"
