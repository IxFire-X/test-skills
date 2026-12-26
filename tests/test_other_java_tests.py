"""A Java module whose tests import JUnit 4 or TestNG: the person is told, and the run goes in cases only.  Where that is not certain the package asks, and the word of the person wins."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tools import ready
from tools.init_skillsrc import ensure_skillsrc

DEPENDENCY = "<dependency><groupId>{0}</groupId><artifactId>{1}</artifactId><version>1</version></dependency>"
JUNIT4, TESTNG = DEPENDENCY.format("junit", "junit"), DEPENDENCY.format("org.testng", "testng")
JUPITER = DEPENDENCY.format("org.junit.jupiter", "junit-jupiter")
CORPORATE = DEPENDENCY.format("com.corp", "corp-starter-test")
PARENT = "<parent><groupId>com.corp</groupId><artifactId>corp-spring-parent</artifactId><version>7</version></parent>"
EXCLUDED = ("<dependency><groupId>org.testcontainers</groupId><artifactId>kafka</artifactId><exclusions><exclusion><groupId>junit</groupId><artifactId>junit</artifactId></exclusion></exclusions></dependency>")
QUARKUS = DEPENDENCY.format("io.quarkus", "quarkus-junit5")
IMPORTS = {"junit4": "import org.junit.Test;\n", "testng": "import org.testng.annotations.Test;\n", "jupiter": "import org.junit.jupiter.api.Test;\n", "none": ""}
ANSWER = {"module:root:test.framework": "junit5"}
STARTER = DEPENDENCY.format("org.springframework.boot", "spring-boot-starter-test")


def _project(tmp_path: Path, *dependencies: str, tests: str = "junit4", parent: str = "") -> Path:
    write(tmp_path, "docs/r.md", "FR-1. Returns a list.\n")
    write(tmp_path, "pom.xml", f"<project>{parent}<groupId>g</groupId><artifactId>a</artifactId><version>1</version><dependencies>{''.join(dependencies)}</dependencies></project>")
    write(tmp_path, "mvnw", "x")
    (tmp_path / "mvnw").chmod(0o755)
    write(tmp_path, "mvnw.cmd", "x")
    write(tmp_path, "src/main/java/A.java", "class A {}\n")
    write(tmp_path, "src/test/java/ATest.java", IMPORTS[tests] + "class ATest {}\n")
    return tmp_path


def _rows(project: Path, profile: str = "local-pilot-v1") -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in ready.check(project, ["docs/r.md"], profile)["checks"]}


@pytest.mark.parametrize("dependency, tests, name", [(JUNIT4, "junit4", "JUnit 4 (pom.xml)"), (TESTNG, "testng", "TestNG (pom.xml)"), (CORPORATE, "junit4", "JUnit 4 (src/test/java/ATest.java)")],
                         ids=["junit 4", "testng", "of the parent"])
def test_the_framework_is_named_and_the_run_goes_in_cases_only(tmp_path: Path, dependency: str, tests: str, name: str) -> None:
    rows = _rows(_project(tmp_path, dependency, tests=tests))
    assert rows["skillsrc"]["level"] == rows["module"]["level"] == "OK", rows
    assert rows["execution:build"]["level"] == "WARN" and name in rows["execution:build"]["message"] and "Только кейсы" in rows["execution:build"]["message"], rows


@pytest.mark.parametrize("dependencies, parent, tests", [((CORPORATE, EXCLUDED), PARENT, "jupiter"), ((JUNIT4,), PARENT, "jupiter"), ((QUARKUS, EXCLUDED), "", "jupiter"), ((JUNIT4,), "", "none"),
                                                         ((EXCLUDED,), "", "none")], ids=["excluded", "beside the parent", "quarkus", "no tests", "excluded, no tests"])
def test_what_is_not_certain_is_asked_with_an_honest_way_out(tmp_path: Path, dependencies: tuple[str, ...], parent: str, tests: str) -> None:
    project = _project(tmp_path, *dependencies, tests=tests, parent=parent)
    row = _rows(project)["skillsrc"]
    assert row["level"] == "STOP" and "junit5" in row["message"] and "Если JUnit 5 в модуле нет, скажите «Только кейсы»" in row["message"] and "--profile" in row["fix"], row
    assert ensure_skillsrc(project, ANSWER, True)["status"] == "created"
    rows = _rows(project)
    assert rows["execution:build"]["level"] == "OK" and "test:framework" not in rows, rows


def test_a_catalog_of_versions_the_project_does_not_hold_is_asked(tmp_path: Path) -> None:
    project = _project(tmp_path, tests="jupiter")
    (project / "pom.xml").unlink()
    write(project, "build.gradle", "dependencies { testImplementation libs.junit.jupiter\n testImplementation 'junit:junit:4.13' }\n")
    write(project, "gradlew.bat", "x")
    write(project, "gradlew", "x")
    assert "junit5" in _rows(project)["skillsrc"]["message"]


@pytest.mark.parametrize("written", [False, True], ids=["answered", "written before"])
def test_the_word_of_the_person_is_stronger_than_the_look(tmp_path: Path, written: bool) -> None:
    project = _project(tmp_path, JUPITER if written else JUNIT4, tests="junit4")
    assert ensure_skillsrc(project, {} if written else ANSWER, True)["status"] == "created"
    _project(tmp_path, JUNIT4, tests="junit4")
    rows = _rows(project)
    assert rows["skillsrc"]["level"] == rows["execution:build"]["level"] == "OK", rows
    assert rows["test:framework"]["level"] == "WARN" and "проверьте, что тесты модуля на junit5" in rows["test:framework"]["message"], rows


@pytest.mark.parametrize("dependencies", [(JUNIT4, JUPITER), (STARTER,)], ids=["both", "the starter"])
def test_a_build_with_junit_5_is_ready_as_before(tmp_path: Path, dependencies: tuple[str, ...]) -> None:
    assert _rows(_project(tmp_path, *dependencies))["execution:build"]["level"] == "OK"


def test_junit_5_of_the_parent_is_seen(tmp_path: Path) -> None:
    project = _project(tmp_path / "p", JUNIT4)
    (project / "pom.xml").rename(project / "own.xml")
    write(project, "pom.xml", f"<project><groupId>g</groupId><artifactId>p</artifactId><version>1</version><modules><module>core</module></modules><dependencies>{JUPITER}</dependencies></project>")
    write(project, "core/pom.xml", f"<project><parent><groupId>g</groupId><artifactId>p</artifactId><version>1</version></parent><artifactId>core</artifactId><dependencies>{JUNIT4}</dependencies></project>")
    from tools.discover_project import other_java_tests

    assert other_java_tests(project / "core", project) is None


def test_cases_only_says_nothing_of_the_tests(tmp_path: Path) -> None:
    assert "JUnit" not in " ".join(row["message"] for row in _rows(_project(tmp_path, JUNIT4), "cases-only-v1").values())
