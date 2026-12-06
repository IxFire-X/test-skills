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
