"""v0.9 p7, one read per command: the same bytes are read and checked once in one command and the result is passed on; nothing outlives the command."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_doc_sections import DOCS, FUNCTIONAL, SPEC, _project_with_sections
from tests.test_scan_guard import _scan

PASSWORD = "Qwerty123"


def test_a_section_view_is_never_written_from_bytes_the_inventory_did_not_bind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The document is changed after the inventory is frozen and before the views are written: the changed bytes (a password line) reach no file of the run."""
    from tools import run_pipeline

    project = _project_with_sections(tmp_path)
    plan = run_pipeline._scan_context_plan

    def changed_after_the_freeze(*args, **kwargs):
        (project / DOCS).write_text(SPEC.replace("REQ-1 Оплата картой.", f"REQ-1 Оплата картой.\npassword: {PASSWORD}"), encoding="utf-8")
        return plan(*args, **kwargs)

    monkeypatch.setattr(run_pipeline, "_scan_context_plan", changed_after_the_freeze)
    code, scan = _scan(project, monkeypatch, docs=[f"{DOCS}#{FUNCTIONAL}"])
    held = [path for path in (project / ".pilot-runs").rglob("*") if path.is_file() and PASSWORD.encode() in path.read_bytes()]
    assert held == [], (code, scan.get("reason"), [path.name for path in held])


def _generated(tmp_path: Path) -> Path:
    from tests.test_review_requested import _generated_run

    return Path(_generated_run(tmp_path)["run_root"])


def _count_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    from tools import run_store

    seen: list[str] = []
    original = run_store._read_artifact

    def counted(project, root, target, name):
        seen.append(name)
        return original(project, root, target, name)

    monkeypatch.setattr(run_store, "_read_artifact", counted)
    return seen


def test_the_manifest_of_a_run_is_read_once_in_a_command_and_once_on_leaving_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state

    root = _generated(tmp_path)
    seen = _count_reads(monkeypatch)
    with pilot_state.closure_cache():
        for _ in range(20):
            pilot_state.read_run(root)
    assert seen.count("run manifest") == 2 and seen.count("authorization receipt") == 2, seen


def test_a_manifest_changed_inside_a_command_is_refused_on_leaving_it(tmp_path: Path) -> None:
    from tools import pilot_state

    root = _generated(tmp_path)
    with pytest.raises(ValueError), pilot_state.closure_cache():
        pilot_state.read_run(root)
        path = root / "run-manifest.json"
        data = bytearray(path.read_bytes())
        at = bytes(data).index(b"sha256:") + len(b"sha256:")
        data[at] = ord("0") if data[at] != ord("0") else ord("1")
        path.write_bytes(bytes(data))  # no read after this one: only the check on leaving can meet it


def test_one_prepare_of_an_import_runs_the_secret_scanner_once_and_reads_the_csv_twice_at_most(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import pathlib

    from tests.test_secret_replace_run import _prepare, _scanned
    from tools import cases_import

    _project, root = _scanned(tmp_path, monkeypatch)
    scanned, reads = [], []
    refuse, read_bytes = cases_import.refuse_secrets, pathlib.Path.read_bytes
    monkeypatch.setattr(cases_import, "refuse_secrets", lambda *args, **kwargs: scanned.append(1) or refuse(*args, **kwargs))
    monkeypatch.setattr(pathlib.Path, "read_bytes", lambda self: reads.append(self.name) or read_bytes(self))
    code, said = _prepare(root, capsys)
    assert code == 0, said
    assert len(scanned) == 1 and reads.count("zephyr.csv") <= 2, (len(scanned), reads.count("zephyr.csv"))  # the scan of the run, the bytes the command works on, the inventory's own read


def test_the_requirements_file_reads_a_document_once_for_its_two_readers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import pathlib

    from tests.test_requirements_file import DOC, _marked
    from tools import pilot_state, requirements_file

    root, _said = _marked(tmp_path, monkeypatch, capsys)
    reads, read_bytes = [], pathlib.Path.read_bytes
    monkeypatch.setattr(pathlib.Path, "read_bytes", lambda self: reads.append(self.as_posix()) or read_bytes(self))
    with pilot_state.closure_cache():
        assert requirements_file.write_requirements_file(root).get("requirements_file")
    assert len([path for path in reads if path.endswith(DOC)]) == 2, reads  # the binding check of the context receipt (its own read) and one for the lines and the scope


def test_a_verdict_of_the_secret_scanner_is_kept_for_the_bytes_it_saw_and_only_in_the_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import csv_project, csv_row
    from tools import cases_import, pilot_state

    clean = (csv_project(tmp_path, csv_row(data="—")) / "cases" / "zephyr.csv").read_bytes()
    (tmp_path / "other").mkdir()
    secret = (csv_project(tmp_path / "other", csv_row(data="ghp_" + "a1B2" * 9)) / "cases" / "zephyr.csv").read_bytes()
    scanned, refuse = [], cases_import.refuse_secrets
    monkeypatch.setattr(cases_import, "refuse_secrets", lambda *args, **kwargs: scanned.append(1) or refuse(*args, **kwargs))
    project, rel = tmp_path, "cases/zephyr.csv"
    with pilot_state.closure_cache():
        cases_import.scanned_cases(project, rel, clean)
        cases_import.scanned_cases(project, rel, clean)
        assert len(scanned) == 1  # the same bytes: the verdict of the first scan
        with pytest.raises(cases_import.CasesImportError):
            cases_import.scanned_cases(project, rel, secret)  # other bytes under the same path: scanned, and stopped
    cases_import.scanned_cases(project, rel, clean)
    assert len(scanned) == 3  # nothing outlives the command


def test_a_scan_with_documents_reads_each_document_once_for_its_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_scan

    project = _project_with_sections(tmp_path)
    read, original = [], run_scan._input_files
    monkeypatch.setattr(run_scan, "_input_files", lambda project, paths, flag, **kwargs: read.append((flag, tuple(paths))) or original(project, paths, flag, **kwargs))
    code, scan = _scan(project, monkeypatch, docs=[DOCS])
    assert code == 0, scan
    assert read.count(("--docs", (DOCS,))) == 1, read


def test_a_document_changed_after_the_inventory_and_before_the_baseline_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The one read of the documents of a command is compared with the inventory: a document written after the inventory stops the scan, and no file of the run holds the new line."""
    from tools import run_pipeline

    project = _project_with_sections(tmp_path)
    baseline = run_pipeline._scan_execution_baseline

    def changed_after_the_inventory(*args, **kwargs):
        (project / DOCS).write_text(SPEC.replace("REQ-1 Оплата картой.", f"REQ-1 Оплата картой.\npassword: {PASSWORD}"), encoding="utf-8")
        return baseline(*args, **kwargs)

    monkeypatch.setattr(run_pipeline, "_scan_execution_baseline", changed_after_the_inventory)
    code, scan = _scan(project, monkeypatch, docs=[f"{DOCS}#{FUNCTIONAL}"])
    held = [path for path in (project / ".pilot-runs").rglob("*") if path.is_file() and PASSWORD.encode() in path.read_bytes()]
    assert code == 2 and held == [], (code, scan.get("reason"), [path.name for path in held])


def _inventory_of(project: Path, digest: str | None = None) -> dict:
    import hashlib

    real = "sha256:" + hashlib.sha256((project / DOCS).read_bytes()).hexdigest()
    return {"module": ".", "files": [{"project_path": ".skillsrc", "opaque_id": "a", "content_digest": real},
                                     {"project_path": DOCS, "opaque_id": "b", "content_digest": digest or real, "size": 1}]}


def test_the_section_views_are_not_written_for_a_document_that_is_not_the_one_the_inventory_binds(tmp_path: Path) -> None:
    """Outside any closure (no remembered read to lean on): the writer itself compares the raw digest with the frozen inventory before the first view."""
    from tools import run_scan

    project = _project_with_sections(tmp_path)
    inventory = _inventory_of(project)
    (project / DOCS).write_text(SPEC + f"\npassword: {PASSWORD}\n", encoding="utf-8")  # changed after the inventory was frozen
    run_root = project / ".pilot-runs" / "r"
    run_root.mkdir(parents=True)
    with pytest.raises(ValueError, match="does not bind"):
        run_scan._write_section_views(project, run_root, [f"{DOCS}#{FUNCTIONAL}"], inventory)
    assert not (run_root / "doc-sections").exists()


def test_the_baseline_compares_the_documents_with_the_inventory_before_anything_is_frozen(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from tools import run_scan

    project = _project_with_sections(tmp_path)
    args = SimpleNamespace(docs=[DOCS], profile="cases-only-v1", target=None, cases=None)
    with pytest.raises(ValueError, match="does not bind"):
        run_scan._scan_execution_baseline(project, project, {"id": "m"}, _inventory_of(project, "sha256:" + "0" * 64), args)


def test_the_task_document_scope_compares_the_documents_with_the_inventory(tmp_path: Path) -> None:
    from tools import run_scan

    project = _project_with_sections(tmp_path)
    with pytest.raises(ValueError, match="does not bind"):
        run_scan._task_document_scope(_inventory_of(project, "sha256:" + "0" * 64), project, [DOCS])
    assert run_scan._task_document_scope(_inventory_of(project), project, [DOCS])[0] == ["b"]
