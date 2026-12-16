"""FaT-3 item 5: the task document of --docs always reaches the model, the documents of other tasks in to_do do not.

Facts of 455ef01 before FaT-3 (handoff/fat-3-plan-20261026.md): without --target every task of to_do reached the model;
with --target, and for a document outside the module, the task document did not reach it at all.  Now the document of
--docs is added to the selection whatever --target says; a document outside the project, or one the inventory rules leave out, stops the scan (P6a: outside the module is no longer one).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_phase2_scan import _args, _project
from tests.test_scan_exclusions import _write
from tools import run_pipeline
from tools.ready import check


def _context_paths(payload: dict) -> set[str]:
    run_root = Path(payload["run_root"])
    inventory = json.loads(next((run_root / "inventories").glob("*.json")).read_text(encoding="utf-8"))
    by_id = {item["opaque_id"]: item["project_path"] for item in inventory["files"]}
    selected: set[str] = set()
    for path in (run_root / "context-selections" / payload["attempt_id"]).glob("*.json"):
        text = path.read_text(encoding="utf-8")
        selected |= {project_path for opaque, project_path in by_id.items() if opaque in text}
    return selected


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, docs: list[str] | None, target: str | None = None, expect: int = 0, cases: str | None = None) -> dict:
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = _args(project, target)
    args.docs = docs
    args.cases = cases
    args.profile = "cases-only-v1"
    assert run_pipeline.cmd_scan(args) == expect, payloads[-1]
    return payloads[-1]


def _two_tasks(tmp_path: Path) -> tuple[Path, Path]:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, "docs/to_do/T1/spec.md", "Задача 1.\n")
    _write(module, "docs/to_do/T1/notes.md", "Заметки к задаче 1.\n")
    _write(module, "docs/to_do/T2/spec.md", "Задача 2.\n")
    return project, module


def test_the_task_document_goes_and_other_tasks_stay_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, _module = _two_tasks(tmp_path)
    scan = _scan(project, monkeypatch, ["services/api/docs/to_do/T1/spec.md"])
    context = _context_paths(scan)
    assert {"services/api/src/app.py", "services/api/docs/to_do/T1/spec.md"} <= context
    assert not {"services/api/docs/to_do/T2/spec.md", "services/api/docs/to_do/T1/notes.md"} & context
    summary = scan["context_summary"]
    assert summary["task_documents"] == ["services/api/docs/to_do/T1/spec.md"] and summary["other_tasks_skipped"] == 2
    assert summary["code_files"] >= 1


def test_with_target_the_task_document_still_goes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, _module = _two_tasks(tmp_path)
    context = _context_paths(_scan(project, monkeypatch, ["services/api/docs/to_do/T1/spec.md"], target="src"))
    assert {"services/api/src/app.py", "services/api/docs/to_do/T1/spec.md"} <= context
    assert "services/api/docs/to_do/T2/spec.md" not in context


def test_a_task_document_outside_the_module_joins_the_inventory_as_a_parent_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P6a (B-2): a document of the project outside the module is read as the task document — and is not code."""
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(project, "docs/to_do/T1/spec.md", "Задача 1.\n")
    scan = _scan(project, monkeypatch, ["docs/to_do/T1/spec.md"])
    assert {"services/api/src/app.py", "docs/to_do/T1/spec.md"} <= _context_paths(scan)
    summary = scan["context_summary"]
    assert summary["task_documents"] == ["docs/to_do/T1/spec.md"]
    assert summary["code_files"] == len(_context_paths(scan)) - 1  # the document is the task, not code


def test_a_task_document_outside_the_project_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(tmp_path, "outside/spec.md", "Задача 1.\n")
    scan = _scan(project, monkeypatch, ["../outside/spec.md"], expect=2)
    assert scan["status"] == "error" and "outside" in json.dumps(scan, ensure_ascii=False)


def test_ready_passes_a_task_document_outside_the_module(tmp_path: Path) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(project, "docs/to_do/T1/spec.md", "Задача 1.\n")
    report = check(project, ["docs/to_do/T1/spec.md"], profile="cases-only-v1", module="nested")
    row = next(item for item in report["checks"] if item["id"] == "docs:docs/to_do/T1/spec.md")
    assert row["level"] == "OK", row


def test_a_secret_task_document_is_out_of_the_inventory_and_stops_with_its_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, "docs/to_do/T1/spec.md", 'Задача. password="secret123456"\n')
    scan = _scan(project, monkeypatch, ["services/api/docs/to_do/T1/spec.md"], expect=2)
    assert scan["reason"] == "TASK_DOC_OUTSIDE_CONTEXT" and "token-assignment-v1" in scan["detail"]


def test_without_docs_the_selection_is_unchanged_and_warns_about_to_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import CSV

    project, _module = _two_tasks(tmp_path)
    _write(project, "cases/zephyr.csv", CSV)  # a scan without --docs is refused (DOCS_REQUIRED); the CSV of --cases is the requirement document of the run
    scan = _scan(project, monkeypatch, None, cases="cases/zephyr.csv")
    context = _context_paths(scan)
    assert {"services/api/docs/to_do/T1/spec.md", "services/api/docs/to_do/T2/spec.md"} <= context
    warning = next(item for item in scan["warnings"] if "to_do" in str(item))
    assert "3 файл" in str(warning) and "--docs" in str(warning)


def _outside_doc_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(project, "docs/to_do/T1/spec.md", "Задача 1.\n")
    scan = _scan(project, monkeypatch, ["docs/to_do/T1/spec.md"])
    return project, Path(scan["run_root"]), project / "docs/to_do/T1/spec.md"


def test_a_task_document_outside_the_module_deleted_after_the_scan_is_named_as_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, doc = _outside_doc_run(tmp_path, monkeypatch)
    doc.unlink()
    status = run_pipeline.status_result(project, root.name)
    assert status["drift"]["changed"] == ["docs/to_do/T1/spec.md"] and "drift_check_error" not in status


def test_a_task_document_outside_the_module_replaced_by_a_link_still_stops_as_a_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import junction

    project, root, doc = _outside_doc_run(tmp_path, monkeypatch)
    folder = doc.parent
    folder.rename(tmp_path / "moved")
    junction(folder, tmp_path / "moved")
    assert "reparse" in json.dumps(run_pipeline.status_result(project, root.name)["drift_check_error"])


def test_a_context_root_that_is_gone_is_not_called_a_link(tmp_path: Path) -> None:
    from tools.project_inventory import context_root_problem

    project, module = _project(tmp_path)
    assert context_root_problem(project, module, "shared") == "shared: нет такого каталога"


def test_a_context_root_that_is_a_link_is_still_called_a_link(tmp_path: Path) -> None:
    from tests.helpers_project import junction
    from tools.project_inventory import context_root_problem

    project, module = _project(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    junction(project / "shared", tmp_path / "elsewhere")
    assert context_root_problem(project, module, "shared") == "shared: симлинк или reparse-точка"

