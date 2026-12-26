"""Where the printed Maven command runs: from the root of a build that takes the module, else from the module itself; and what a report of Gradle can be matched to."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_accept import flow, java_answer, java_run
from tests.test_p4_ingest import _write
from tools import exec_commands
from tools.execution_adapters import MAVEN, ExecutionRequest, command_for


def _command(project: Path, module: str) -> tuple[str, list[str]]:
    (project / module).mkdir(parents=True, exist_ok=True)
    selectors, tool = ("org.demo.ApiTest#works",), str(project / module / "mvnw")
    reports, argv = command_for(MAVEN, tool, "default", selectors)
    request = ExecutionRequest(MAVEN, tool, argv, str(project / module), selectors, 600, reports, ("PROJECT_NATIVE_ENV",), "default", ())
    return exec_commands._human_command(project, project / module, module, request, {"value": "0" * 16})


def _pom(folder: Path, *modules: str) -> None:
    _write(folder / "pom.xml", f"<project><modules>{''.join(f'<module>{name}</module>' for name in modules)}</modules></project>" if modules else "<project/>")


def test_a_module_the_root_pom_does_not_list_runs_from_its_own_folder(tmp_path: Path) -> None:
    _pom(tmp_path)
    _pom(tmp_path / "backend")
    working, command = _command(tmp_path, "backend")
    assert working == "backend" and "-pl" not in command and "-am" not in command


@pytest.mark.parametrize("listed", [("services/api",), ("services",), ("services/api/pom.xml",)], ids=["by the root", "by a module of the root", "by its pom"])
def test_a_module_of_the_reactor_runs_from_the_root(tmp_path: Path, listed: tuple[str, ...]) -> None:
    _pom(tmp_path, *listed)
    _pom(tmp_path / "services", "api")
    _pom(tmp_path / "services/api")
    working, command = _command(tmp_path, "services/api")
    assert working == "." and command[command.index("-pl") + 1] == "services/api"


def test_poms_that_list_each_other_end(tmp_path: Path) -> None:
    _pom(tmp_path, "a")
    _pom(tmp_path / "a", "..", "../a")
    assert _command(tmp_path, "b")[0] == "b"


PARAMETERIZED = '''package sample;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
class ProductsTest {
  @ParameterizedTest @ValueSource(strings = {"x", "y"}) void products(String value) { }
}
'''


@pytest.mark.parametrize("tool", ["gradle", "maven"])
def test_a_parameterized_test_outside_a_group_is_refused_for_gradle_while_it_can_be_mended(tmp_path: Path, tool: str) -> None:
    run = java_run(tmp_path / "project", tool)
    log = flow(run, java_answer(run, [("src/test/java/sample/ProductsTest.java", PARAMETERIZED, "sample.ProductsTest")]))
    if tool == "maven":  # Surefire writes the name of the method
        assert log[-1][:2] == ("materialize", 0), log[-1]
    else:
        assert log[-1][0] == "submit generator" and log[-1][1] == 2 and "@ParameterizedTest вне группы param_group — тоже на @Test" in str(log[-1][2]), log[-1]
