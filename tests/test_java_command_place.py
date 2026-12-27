"""Where the printed Maven command runs: from the root of a build that takes the module, else from the module itself; and what a report of Gradle can be matched to."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_accept import flow, java_answer, java_run
from tests.test_p4_ingest import _write
from tools import exec_commands
from tools.execution_adapters import MAVEN, ExecutionRequest, command_for


def _command(project: Path, module: str, profile: str = "default") -> tuple[str, list[str]]:
    (project / module).mkdir(parents=True, exist_ok=True)
    selectors, tool = ("org.demo.ApiTest#works",), str(project / module / "mvnw")
    reports, argv = command_for(MAVEN, tool, profile, selectors)
    request = ExecutionRequest(MAVEN, tool, argv, str(project / module), selectors, 600, reports, ("PROJECT_NATIVE_ENV",), profile, ())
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


LISTS = "<modules><module>api</module></modules>"
ALWAYS = "<activation><activeByDefault>true</activeByDefault></activation>"


@pytest.mark.parametrize(("root", "profile", "from_root"), [
    (f"<profiles><profile><id>all</id>{ALWAYS}{LISTS}</profile></profiles>", "default", True),
    (f"<profiles><profile><id>ci</id>{LISTS}</profile></profiles>", "ci", True),
    ("<properties><m>api</m></properties><modules><module>${m}</module></modules>", "default", True),
    (f"<profiles><profile><id>ci</id><properties><m>api</m></properties><modules><module>${{m}}</module></modules></profile></profiles>", "ci", True),
    (f"<profiles><profile><id>it</id>{LISTS}</profile></profiles>", "default", False),
    (f"<profiles><profile><id>all</id>{ALWAYS}{LISTS}</profile><profile><id>ci</id></profile></profiles>", "ci", False),
    ("<modules><module>${unknown}</module></modules>", "default", False),
], ids=["a profile that is on by itself", "the named profile", "a name from a property", "a property of the named profile", "a profile nobody named",
        "a profile the named one turns off", "a property nobody set"])
def test_a_module_a_profile_of_the_root_takes_runs_from_the_root(tmp_path: Path, root: str, profile: str, from_root: bool) -> None:
    _write(tmp_path / "pom.xml", f"<project>{root}</project>")
    _pom(tmp_path / "api")
    working, command = _command(tmp_path, "api", profile)
    assert (working, "-pl" in command) == ((".", True) if from_root else ("api", False))


def test_poms_that_list_each_other_end(tmp_path: Path) -> None:
    _pom(tmp_path, "a")
    _pom(tmp_path / "a", "..", "../a")
    assert _command(tmp_path, "b")[0] == "b"


def _profiles_named(command: list[str]) -> list[str]:
    return [token for token in command if token.startswith("-P")]


@pytest.mark.parametrize("pom", ["<project/>", "<project><build><plugins><plugin><executions><execution><id>default</id></execution></executions></plugin></plugins></build></project>",
                                 "<project><!-- <profiles><profile><id>default</id></profile></profiles> --></project>"], ids=["no profiles", "an execution of that id", "commented out"])
def test_the_profile_no_one_named_is_not_named_to_maven(tmp_path: Path, pom: str) -> None:
    _write(tmp_path / "pom.xml", pom)
    assert _profiles_named(_command(tmp_path, ".")[1]) == []


@pytest.mark.parametrize("where", ["pom.xml", "services/pom.xml"], ids=["in the root pom", "in the pom of the module"])
def test_a_declared_profile_called_default_is_still_named(tmp_path: Path, where: str) -> None:
    _pom(tmp_path, "services")
    _pom(tmp_path / "services")
    _write(tmp_path / where, "<project><profiles><profile>\n  <id> default </id>\n</profile></profiles><modules><module>services</module></modules></project>")
    assert _profiles_named(_command(tmp_path, "services")[1]) == ["-Pdefault"]


def test_a_profile_of_another_name_is_named_as_it_is(tmp_path: Path) -> None:
    _pom(tmp_path)
    assert _profiles_named(_command(tmp_path, ".", "ci")[1]) == ["-Pci"]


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
