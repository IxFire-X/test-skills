"""A Gradle build that names its libraries through ``gradle/libs.versions.toml`` gives its tests what those libraries are: the framework is taken without a question and
``junit-jupiter-params`` is seen.  Only a library the build refers to counts, and the catalog is read as a file of the project, through no link."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import junction
from tools.discover_project import discover_project, junit_params_available, module_test_evidenced

CATALOG = """[versions]
junit = "5.10.2"

[libraries]
junit-jupiter = { module = "org.junit.jupiter:junit-jupiter", version.ref = "junit" }
junit_jupiter-params = "org.junit.jupiter:junit-jupiter-params:5.10.2"
boot-starter = { group = "org.springframework.boot", name = "spring-boot-starter-test" }
junit4 = "junit:junit:4.13.2"
assertj = "org.assertj:assertj-core:3.25.0"

[bundles]
testing = ["assertj", "junit_jupiter-params"]
"""


def _project(tmp_path: Path, dependencies: str, *, catalog: str | None = CATALOG, module: str = "") -> Path:
    """A Gradle project with the catalog at its root; its build lies in the folder ``module``."""
    build = f"plugins {{ java }}\ndependencies {{\n    {dependencies}\n}}\n"
    files = {f"{module}build.gradle.kts": build, f"{module}src/main/java/A.java": "class A {}", f"{module}src/test/java/ATest.java": "class ATest {}"}
    if module:
        files["settings.gradle.kts"] = f'include("{module.strip("/")}")\n'
    if catalog is not None:
        files["gradle/libs.versions.toml"] = catalog
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("dependencies, available", [
    ("testImplementation(libs.junit.jupiter)", True), ("testImplementation(libs.junit.jupiter.params)", True), ("testImplementation(libs.bundles.testing)", True),
    ("testImplementation(libs.boot.starter.get())", True), ("testImplementation(libs.assertj)", False), ("testImplementation(libs.junit4)", False),
    ("testImplementation(libs.no.such)", False),
], ids=["an alias", "an alias with an underscore", "a bundle", "a group and a name", "another library", "junit 4", "no such alias"])
def test_junit_params_are_read_through_the_catalog(tmp_path: Path, dependencies: str, available: bool) -> None:
    assert junit_params_available(_project(tmp_path, dependencies), project_root=tmp_path) is available


def test_a_module_reads_the_catalog_of_the_project(tmp_path: Path) -> None:
    project = _project(tmp_path, "testImplementation(libs.junit.jupiter)", module="core/")
    assert junit_params_available(project / "core", project_root=project) is True


def test_the_framework_of_a_build_with_a_catalog_is_not_asked(tmp_path: Path) -> None:
    report = discover_project(_project(tmp_path, "testImplementation(libs.junit.jupiter)"))
    assert [module["test"]["framework"] for module in report["modules"]] == ["junit5"] and not [q for q in report["questions"] if "framework" in q["field"]], report


def test_junit_4_of_a_catalog_beside_the_starter_is_still_asked(tmp_path: Path) -> None:
    report = discover_project(_project(tmp_path, "testImplementation(libs.boot.starter)\n    testImplementation(libs.junit4)"))
    assert [q for q in report["questions"] if "framework" in q["field"]], report


@pytest.mark.parametrize("catalog", ["[libraries\n", "libraries = 1\n", "[libraries]\njunit-jupiter = 5\n", "[bundles]\ntesting = 1\n"],
                         ids=["no toml", "no table", "no coordinates", "a bundle that is no list"])
def test_a_catalog_that_does_not_read_gives_nothing(tmp_path: Path, catalog: str) -> None:
    assert junit_params_available(_project(tmp_path, "testImplementation(libs.junit.jupiter, libs.bundles.testing)", catalog=catalog), project_root=tmp_path) is False


def test_a_catalog_behind_a_link_is_not_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "libs.versions.toml").write_text(CATALOG, encoding="utf-8")
    project = _project(tmp_path / "project", "testImplementation(libs.junit.jupiter)", catalog=None)
    junction(project / "gradle", outside)
    assert junit_params_available(project, project_root=project) is False


def test_the_framework_of_a_catalog_is_seen_in_the_module_s_build(tmp_path: Path) -> None:
    project = _project(tmp_path, "testImplementation(libs.junit.jupiter)")
    module = {"stack": {"language": "java"}, "test": {"framework": "junit5"}, "detected_from": ["build.gradle.kts"]}
    assert module_test_evidenced(project, module) is True
