"""v0.9 calls: a ``scan`` builds the inventory of the module once; the file edited in the window between the baseline and its freeze is
named later, by ``status``, as any other drift."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.test_p6a_multimodule import DOC, FIXTURE
from tools import project_inventory, run_journal, run_pipeline, run_scan

MODULE = "api"
SOURCE = "api/src/main/java/demo/api/Greeter.java"


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "fx-multi"
    shutil.copytree(FIXTURE, project)
    return project


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, *, expect: int = 0) -> dict:
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = ["scan", "--project", str(project), "--profile", "cases-only-v1", "--new-run", "--module", MODULE, "--docs", DOC]
    assert run_pipeline.main(args) == expect, json.dumps(printed[-1], ensure_ascii=False)[:900]
    return json.loads(json.dumps(printed[-1], ensure_ascii=False))


def _digests(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    real = project_inventory._build_inventory

    def counted(*args, **kwargs):
        built = real(*args, **kwargs)
        seen.append(built["digest"])
        return built

    monkeypatch.setattr(project_inventory, "_build_inventory", counted)
    return seen


def test_a_scan_builds_the_inventory_once_with_a_document_outside_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    seen = _digests(monkeypatch)
    _scan(project, monkeypatch)
    assert len(seen) == 1, seen


def test_a_scan_builds_the_inventory_once_with_the_package_inside_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    pack = project / "pack"
    (pack / "tools").mkdir(parents=True)
    (pack / "tools" / "x.py").write_text("X = 1\n", encoding="utf-8")
    monkeypatch.setattr(run_scan, "ROOT", pack)
    monkeypatch.setattr(run_journal, "_PACK_ROOT", pack)
    seen = _digests(monkeypatch)
    _scan(project, monkeypatch)
    assert len(seen) == 1, seen


def test_a_file_edited_between_the_baseline_and_its_freeze_is_named_by_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    real = run_pipeline._scan_execution_baseline

    def edited(*args, **kwargs):
        baseline = real(*args, **kwargs)
        (project / SOURCE).write_text("package demo.api;\npublic class Greeter { int late; }\n", encoding="utf-8")
        return baseline

    monkeypatch.setattr(run_pipeline, "_scan_execution_baseline", edited)
    scan = _scan(project, monkeypatch)
    monkeypatch.setattr(run_pipeline, "_scan_execution_baseline", real)
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    assert run_pipeline.main(["status", "--project", str(project), "--run", scan["run_id"]]) == 0
    assert printed[-1]["state"] == "drift" and printed[-1]["drift"]["changed"] == [SOURCE], printed[-1]
