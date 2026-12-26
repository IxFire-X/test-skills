"""A Java module whose tests are JUnit 4 or TestNG: the person is told, and the run goes in cases only; no question whose one answer is junit5, no word that the build is ready."""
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
STARTER = DEPENDENCY.format("org.springframework.boot", "spring-boot-starter-test")


def _project(tmp_path: Path, *dependencies: str) -> Path:
    write(tmp_path, "docs/r.md", "FR-1. Returns a list.\n")
    write(tmp_path, "pom.xml", f"<project><groupId>g</groupId><artifactId>a</artifactId><version>1</version><dependencies>{''.join(dependencies)}</dependencies></project>")
    write(tmp_path, "mvnw", "x")
    (tmp_path / "mvnw").chmod(0o755)
    write(tmp_path, "mvnw.cmd", "x")
    write(tmp_path, "src/main/java/A.java", "class A {}\n")
    write(tmp_path, "src/test/java/ATest.java", "class ATest {}\n")
    return tmp_path


def _rows(project: Path, profile: str = "local-pilot-v1") -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in ready.check(project, ["docs/r.md"], profile)["checks"]}


@pytest.mark.parametrize("dependency, name", [(JUNIT4, "JUnit 4"), (TESTNG, "TestNG")], ids=["junit 4", "testng"])
def test_the_framework_is_named_and_the_run_goes_in_cases_only(tmp_path: Path, dependency: str, name: str) -> None:
    rows = _rows(_project(tmp_path, dependency))
    assert rows["skillsrc"]["level"] == rows["module"]["level"] == "OK", rows
    assert rows["execution:build"]["level"] == "WARN" and name in rows["execution:build"]["message"] and "Только кейсы" in rows["execution:build"]["message"], rows


def test_an_answer_junit5_does_not_make_the_build_ready(tmp_path: Path) -> None:
    project = _project(tmp_path, JUPITER)
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    assert _rows(project)["execution:build"]["level"] == "OK"
    _project(tmp_path, JUNIT4)
    assert "JUnit 4" in _rows(project)["execution:build"]["message"]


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
