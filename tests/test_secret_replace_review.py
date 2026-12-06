"""What the review of security found in the replacement of a password in a cell of a CSV of cases (`Security/security-review-test-skills-bd7419b4.md`):
a signature of a token in a ``{…}`` is no parameter of Zephyr (1); the requirement file quotes no raw line of the CSV (2); the step of the requirements reads the
bytes the run pins, not the file as it is now (3)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import csv_project, csv_row
from tests.helpers_run import csv_scan
from tests.test_secret_replace import V, _holders

TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0"  # invented: the shape of a token of GitHub
IN_BRACES = f"заголовок {{{TOKEN}}}"


def _said(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def test_a_scan_refuses_a_csv_with_a_signature_of_a_token_in_braces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=IN_BRACES)), monkeypatch)
    assert code != 0 and "IMPORT_CSV_SECRET" in _said(scan) and TOKEN not in _said(scan), scan
    assert _holders(tmp_path / "project" / ".pilot-runs", TOKEN) == []


def test_a_scan_with_documents_refuses_it_too_the_model_reads_no_raw_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=IN_BRACES)), monkeypatch, docs=["docs/req.md"])
    assert code != 0 and "IMPORT_CSV_SECRET" in _said(scan), scan
    assert _holders(tmp_path / "project" / ".pilot-runs", TOKEN) == []


def test_the_style_samples_and_the_reference_with_it_are_refused_and_reach_no_file_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_first_run import _python_project
    from tests.test_scan_guard import _scan
    from tests.test_style_samples import SAMPLES_PATH, _with_style

    project = _python_project(tmp_path, runtime=False)
    _with_style(project)
    (project / SAMPLES_PATH).write_bytes(csv_row(data=IN_BRACES).encode("utf-8"))
    code, scan = _scan(project, monkeypatch)
    assert code != 0 and TOKEN not in _said(scan), scan
    (project / SAMPLES_PATH).unlink()
    (project / "services/api/docs/reference.csv").write_bytes(csv_row(data=IN_BRACES).encode("utf-8"))
    code, scan = _scan(project, monkeypatch, reference="services/api/docs/reference.csv")
    assert code != 0 and TOKEN not in _said(scan), scan
    assert _holders(project / ".pilot-runs", TOKEN) == []
