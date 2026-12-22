"""v0.11 (the first run of a newcomer on OpenSpec): ``--target`` narrows the code, not what the cases are written from — the files of the selected change and the specifications of its areas are context
whatever folder of the code the request names.  A specification the run does not read is no fault of the author of the change, and the refusal says so."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from tests.helpers_project import ADD, BASE, PROPOSAL, openspec_project, write
from tests.test_task_docs_context import _context_paths
from tools import api, run_pipeline, run_scan, scan_plan

CHANGE = "openspec/changes/add-search"
OTHER = "openspec/specs/pets/spec.md"  # an area the change does not touch
MAIN, TEST = "src/main/java/a/App.java", "src/test/java/a/AppTest.java"
POM = "<project><modelVersion>4.0.0</modelVersion><groupId>a</groupId><artifactId>b</artifactId><version>1</version></project>\n"
RENAMED = "## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Facsimile`\n"


def _answer(printed: str) -> dict:
    return json.JSONDecoder().raw_decode(printed[printed.index("{"):])[0]  # a scan prints the id of the run after its answer


def _project(tmp_path: Path, delta: str | None = None) -> Path:
    project = openspec_project(tmp_path)
    write(project, "pom.xml", POM)
    write(project, MAIN, "package a; class App {}\n")
    write(project, TEST, "package a; class AppTest {}\n")
    write(project, OTHER, "## Requirements\n### Requirement: Pet\nKeep a pet.\n#### Scenario: Ok\n- WHEN saved\n- THEN shown\n")
    write(project, f"{CHANGE}/design.md", "# Design\n")
    if delta is not None:
        write(project, ADD, delta)
    return project


def _scan(project: Path, *flags: str, expect: int = 0) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run_pipeline.main(["scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", CHANGE, *flags])
    payload = _answer(out.getvalue())
    assert code == expect, payload
    return payload


def _requirements(payload: dict, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    capsys.readouterr()
    code = api.main(["prepare", "--run-root", payload["run_root"], "--stage", "context-marker:requirements"])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("delta", [None, RENAMED], ids=["added", "renamed"])
def test_a_target_narrows_the_code_not_the_specification_of_the_change(tmp_path: Path, capsys: pytest.CaptureFixture[str], delta: str | None) -> None:
    payload = _scan(_project(tmp_path, delta), "--target", "src/main")
    paths = _context_paths(payload)
    assert {BASE, ADD, PROPOSAL, f"{CHANGE}/design.md", MAIN} <= paths, sorted(paths)
    assert OTHER not in paths and TEST not in paths, sorted(paths)
    code, out = _requirements(payload, capsys)
    assert code == 0, out


def test_a_run_of_no_change_is_cut_by_the_target_as_before(tmp_path: Path) -> None:
    project = _project(tmp_path)
    write(project, "docs/req.md", "Требование.\n")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert run_pipeline.main(["scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", "docs/req.md", "--target", "src/main"]) == 0, out.getvalue()
    paths = _context_paths(_answer(out.getvalue()))
    assert MAIN in paths and BASE not in paths and ADD not in paths, sorted(paths)


def test_a_specification_left_out_by_the_settings_stays_out_and_the_refusal_says_it_was_not_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, RENAMED)
    _scan(project)  # the settings are written by the first scan
    path = project / ".skillsrc"
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["modules"][0].setdefault("paths", {})["exclude"] = ["openspec/specs/owners/*"]
    path.write_text(json.dumps(settings), encoding="utf-8")
    payload = _scan(project, "--target", "src/main", "--new-run")
    assert BASE not in _context_paths(payload)
    code, out = _requirements(payload, capsys)
    assert code != 0 and "openspec/specs/owners/spec.md" in out and "не прочитан" in out and "does not match baseline" not in out, out


def test_a_renamed_requirement_of_an_area_with_no_specification_says_there_is_none(tmp_path: Path) -> None:
    project = _project(tmp_path, RENAMED)
    (project / BASE).unlink()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run_pipeline.main(["scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", CHANGE])
    payload = _answer(out.getvalue())
    assert code != 0 and payload["code"] == "OPENSPEC_SOURCE_CONFLICT", payload
    assert "openspec/specs/owners/spec.md" in payload["message"] and "не прочитан" in payload["message"], payload
    assert "автор" not in payload["fix"] or "не спрашивайте" in payload["fix"], payload


@pytest.mark.parametrize("target", ["../project/src/main", "openspec/../../src"])
def test_a_target_outside_the_module_is_still_refused(tmp_path: Path, target: str) -> None:
    assert _scan(_project(tmp_path), "--target", target, expect=2)["code"] == "SOURCE_TARGET_INVALID"


def test_ready_previews_the_same_context_as_scan_takes(tmp_path: Path) -> None:
    project = _project(tmp_path)
    plan = scan_plan.build_plan(project, [CHANGE], profile="cases-only-v1", target="src/main")
    ids, _skipped, _budget, _templates = run_scan.context_preview(plan["inventory"], project, project, plan["docs"], "src/main")
    by_id = {item["opaque_id"]: item["project_path"] for item in plan["inventory"]["files"]}
    assert BASE in {by_id[opaque] for opaque in ids}


def test_a_file_of_the_change_that_is_no_document_stays_with_a_target(tmp_path: Path) -> None:
    project = _project(tmp_path)
    write(project, f"{CHANGE}/.openspec.yaml", "schema: spec-driven\n")
    assert f"{CHANGE}/.openspec.yaml" in _context_paths(_scan(project, "--target", "src/main"))


def test_a_modified_requirement_of_an_area_with_no_specification_says_there_is_none(tmp_path: Path) -> None:
    project = _project(tmp_path, "## MODIFIED Requirements\n### Requirement: Fax\nKeep a fax twice.\n#### Scenario: Ok\n- WHEN saved\n- THEN shown\n")
    (project / BASE).unlink()
    payload = _scan(project, expect=2)
    assert payload["code"] == "OPENSPEC_SOURCE_CONFLICT" and "не прочитана" in payload["message"] and "MODIFIED is not in the baseline" not in payload["message"], payload

