"""A build file of the project's test data or examples is no build of the project: one that does not read warns and the run goes on; a module of the project still stops it, and a flat
Maven layout (a parent beside its modules) is read."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import ready, run_pipeline
from tools.discover_project import discover_project

POM = '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>g</groupId><artifactId>{name}</artifactId><version>1</version>{more}</project>'
BROKEN = "<project><unclosed"
TWICE = '{"name": "a", "name": "b"}'


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    """A Maven module at the root with a class and a test, and *files* beside them."""
    for rel, text in {"pom.xml": POM.format(name="a", more=""), "src/main/java/A.java": "class A {}", "src/test/java/ATest.java": "class ATest {}", **files}.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def _listing(*modules: str) -> str:
    return POM.format(name="root", more="<packaging>pom</packaging><modules>" + "".join(f"<module>{module}</module>" for module in modules) + "</modules>")


@pytest.mark.parametrize("rel, text", [
    ("src/test/resources/projects/broken/pom.xml", BROKEN), ("src/test/resources/fx/package.json", TWICE), ("testdata/sample/pyproject.toml", "[project\n"),
    ("core/fixtures/pom.xml", "<notAProject/>"), ("examples/demo/pom.xml", BROKEN)], ids=["test resources", "a repeated key", "testdata", "fixtures", "examples"])
def test_a_build_file_of_the_samples_that_does_not_read_warns(tmp_path: Path, rel: str, text: str) -> None:
    report = discover_project(_project(tmp_path, {rel: text}))
    assert report["errors"] == [] and [module["root"] for module in report["modules"]] == ["."], report
    assert [line for line in report["warnings"] if line.startswith(f"{rel}: ")], report["warnings"]


def test_a_broken_module_of_a_sample_warns_too(tmp_path: Path) -> None:
    sample = "src/test/resources/multi"
    report = discover_project(_project(tmp_path, {f"{sample}/pom.xml": _listing("a"), f"{sample}/a/pom.xml": BROKEN}))
    assert report["errors"] == [] and [line for line in report["warnings"] if line.startswith(f"{sample}/a/pom.xml: ")], report


@pytest.mark.parametrize("files", [
    {"pom.xml": BROKEN},
    {"pom.xml": _listing("service"), "service/pom.xml": BROKEN},
    {"pom.xml": _listing("examples/app"), "examples/app/pom.xml": BROKEN},
    {"pom.xml": POM.format(name="a", more=""), "services/pom.xml": BROKEN},
    {"package.json": '{"name": "a", "workspaces": ["examples/*"]}', "examples/web/package.json": TWICE},
    {"pom.xml": _listing("examples/app"), "examples/app/pom.xml": _listing("web"), "examples/app/web/pom.xml": BROKEN},
], ids=["the root", "a listed module", "a listed module among the examples", "a folder of no samples", "a workspace of the examples", "a module of a listed module"])
def test_a_build_file_of_a_module_that_does_not_read_still_stops(tmp_path: Path, files: dict[str, str]) -> None:
    report = discover_project(_project(tmp_path, files))
    assert report["status"] == "error" and report["errors"], report


def test_a_flat_maven_layout_is_read(tmp_path: Path) -> None:
    project = tmp_path
    for rel, text in {"parent/pom.xml": _listing("../core"), "core/pom.xml": POM.format(name="core", more=""), "core/src/main/java/A.java": "class A {}",
                      "core/src/test/java/ATest.java": "class ATest {}"}.items():
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text(text, encoding="utf-8")
    report = discover_project(project)
    assert report["errors"] == [] and [module["root"] for module in report["modules"]] == ["core"], report


@pytest.mark.parametrize("ref", ["../outside", "../../core", "core/../../x", "/abs", "C:/x", "..\\core"], ids=["up from the root", "two up", "up through a folder", "rooted", "drive", "backslash"])
def test_a_module_reference_that_leaves_the_project_is_refused(tmp_path: Path, ref: str) -> None:
    report = discover_project(_project(tmp_path, {"pom.xml": _listing(ref)}))
    assert report["errors"] == ["invalid manifest: pom.xml"], report


def test_ready_names_the_build_file_of_the_samples_it_left_out(tmp_path: Path) -> None:
    project = _project(tmp_path, {"src/test/resources/fx/package.json": TWICE, "docs/r.md": "FR-1. Returns a list.\n"})
    report = ready.check(project, ["docs/r.md"], "cases-only-v1", None)
    said = [row for row in report["checks"] if "src/test/resources/fx/package.json" in row["message"]]
    assert report["status"] == "READY" and [row["level"] for row in said] == ["WARN"], report["checks"]


def test_scan_says_the_build_file_of_the_samples_it_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, {"src/test/resources/fx/package.json": TWICE, "docs/r.md": "FR-1. Returns a list.\n"})
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    code = run_pipeline.main(["scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", "docs/r.md"])
    assert code == 0 and [line for line in printed[-1].get("warnings", []) if "src/test/resources/fx/package.json" in line], printed[-1]
