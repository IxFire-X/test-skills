"""A run of cases read in another folder compares the files of its inventory (J4): it wrote no test, which is no reason to say the files cannot be read back."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.test_context_filter import MODULE, _project, _scan
from tools import run_pipeline


def _moved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """A colleague's copy of a project with a scanned run of cases."""
    project = _project(tmp_path)
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    monkeypatch.undo()  # the answers of the commands below are read as they are printed
    target = tmp_path / "colleague" / "copy"
    target.parent.mkdir()
    shutil.copytree(project, target)
    return target, Path(scan["run_root"]).name


def _report(target: Path, run_id: str, capsys: pytest.CaptureFixture[str]) -> tuple[dict, str]:
    assert run_pipeline.main(["report", "--project", str(target), "--run", run_id]) == 0, capsys.readouterr().out
    root = target / ".pilot-runs" / run_id
    return json.loads((root / "report.json").read_text(encoding="utf-8")), (root / "report.md").read_text(encoding="utf-8")


def test_a_moved_run_of_cases_says_its_files_are_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    report, text = _report(*_moved(tmp_path, monkeypatch), capsys)
    assert report["moved_run"] == {"changed": 0, "ran": False}
    assert "**Прогон сделан в другой папке.** Файлы проекта здесь те же." in text, text[:600]


def test_a_moved_run_of_cases_counts_a_changed_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    target, run_id = _moved(tmp_path, monkeypatch)
    source = next((target / MODULE / "src").glob("*.py"))
    source.write_bytes(source.read_bytes() + b"\n# changed here\n")
    report, text = _report(target, run_id, capsys)
    assert report["moved_run"] == {"changed": 1, "ran": False}
    assert "здесь файлы другие (изменено 1)" in text, text[:600]
