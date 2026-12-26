"""The kind of a file: a test is told by a word of its name or by its folder, never by letters inside another word; what an earlier run recorded stays as it is."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_accept import cli, flow, java_answer, java_run
from tools import model_inputs, project_inventory
from tools.project_inventory import java_classes


def _before(project_path: str, path: Path) -> str:
    """The rule of 0.11.0: the letters ``test`` anywhere in the name, a folder of tests anywhere on the way."""
    name, parts = path.name.casefold(), {part.casefold() for part in Path(project_path).parts}
    if name == ".skillsrc" or name in project_inventory._CLOSED_MANIFESTS or path.suffix in {".json", ".toml", ".yaml", ".yml", ".xml", ".ini", ".cfg"}:
        return "config"
    if "test" in name or {"tests", "test", "spec", "specs"} & parts:
        return "test"
    if {"fixture", "fixtures", "resource", "resources"} & parts:
        return "fixture"
    return "source" if path.suffix in {".py", ".java", ".kt", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".cs"} else "resource"


@pytest.mark.parametrize("path", [
    "src/main/java/x/ContestService.java", "src/main/java/x/LatestPrice.java", "src/main/java/x/spec/OrderSpec.java", "src/main/java/x/test/Plan.java",
    "src/main/java/x/TestDrive.java", "src/main/java/x/AuditIT.java", "shop/src/main/kotlin/x/tests/Lab.kt", "app/attestation.py", "app/latest.py", "src/protest.ts",
    "src/x/ContestService.java", "src/x/ITService.java",
])
def test_code_of_the_application_is_a_source(path: str) -> None:
    assert project_inventory._kind(path, Path(path)) == "source"


@pytest.mark.parametrize("path", [
    "src/test/java/x/Helper.java", "src/test/java/x/OrderSpec.java", "tests/helper.py", "spec/order.rb", "tests/app/src/main/java/x/App.java",
    "src/it/java/x/OrderTest.java", "src/it/java/x/OrderTests.java", "src/it/java/x/TestOrder.java", "src/it/java/x/OrderIT.java", "src/it/java/x/OrderTestBase.java",
    "src/it/java/x/ORDERTest2.java", "app/test_order.py", "app/order_test.py", "app/order_tests.py", "app/conftest.py", "conftest.py", "src/order.test.ts",
])
def test_a_test_is_told_by_a_word_of_its_name_or_by_its_folder(path: str) -> None:
    assert project_inventory._kind(path, Path(path)) == "test" == _before(path, Path(path)) or path.endswith("OrderIT.java")
    assert project_inventory._kind(path, Path(path)) == "test"


def _run_of_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    held = {"src/main/java/x/ContestService.java": "package x;\npublic class ContestService {}\n", "src/main/java/x/spec/Rule.java": "package x.spec;\npublic class Rule {}\n"}
    with monkeypatch.context() as earlier:
        earlier.setattr(project_inventory, "_kind", _before)
        return java_run(tmp_path / "project", "maven", held)


def test_a_class_of_the_application_with_these_letters_is_main_code(tmp_path: Path) -> None:
    (tmp_path / "src/main/java/x").mkdir(parents=True)
    (tmp_path / "src/main/java/x/ContestService.java").write_text("package x;\npublic class ContestService {}\n", encoding="utf-8")
    assert java_classes(project_inventory.build_inventory(tmp_path, tmp_path)) == (frozenset({"x.ContestService"}), frozenset())


def test_a_run_begun_by_the_earlier_rule_goes_on_with_no_changed_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run_of_before(tmp_path, monkeypatch)
    status = ("status", "--project", str(run["project"]), "--run", run["root"].name)
    said = cli(*status)[1]
    assert not said.get("changed_files") and not said.get("evidence_errors") and said["state"] != "drift", said
    log = flow(run, java_answer(run))
    assert log[-1][:2] == ("materialize", 0), log[-1]
    said = cli(*status)[1]
    assert said["state"] == "human_run" and not said.get("evidence_errors"), said


def test_the_same_files_by_the_earlier_rule_are_the_same_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _run_of_before(tmp_path, monkeypatch)["project"]

    def build() -> dict:
        return project_inventory.build_inventory(project, project, generated_roots=(project / ".pilot-runs",))

    now = build()
    monkeypatch.setattr(project_inventory, "_kind", _before)
    before = build()
    monkeypatch.undo()
    assert before["digest"] != now["digest"]
    assert model_inputs.comparable_inventory(project, before) == model_inputs.comparable_inventory(project, now)
