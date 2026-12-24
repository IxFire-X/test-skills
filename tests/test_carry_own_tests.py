"""v0.10, С15 (№ 100, В1): the tests the package wrote in earlier runs lie in the project beside the new ones; the scan and ``materialize`` name them and the human decides —
the package deletes and replaces nothing.  Only the receipts of the run itself are read (what the scan hid from the context), never an earlier run."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.test_own_tests import _prior, _scan
from tools import carry, exec_commands, run_pipeline, run_report


def _skipped(count: int) -> list[dict[str, Any]]:
    own = [{"project_path": f"tests/test_old_{number:02d}.py", "size": 10, "reason": "CONTEXT_OWN_TEST", "rule": "записан пакетом"} for number in range(count)]
    return [{"project_path": "assets/logo.png", "size": 5, "reason": "CONTEXT_ASSET", "rule": "бинарный файл"}, *own]


def test_own_tests_are_listed_from_this_run_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run_root, _attempt_id, path = _prior(tmp_path)
    code, scan = _scan(tmp_path, monkeypatch)
    assert code == 0 and scan["own_tests"] == {"files": [path], "total": 1}, scan
    assert carry.own_tests_left(Path(scan["run_root"]), scan["attempt_id"]) == {"files": [path], "total": 1}
    assert (tmp_path / path).is_file()  # nothing is deleted or replaced: the human decides


def test_a_run_without_own_tests_names_none() -> None:
    assert carry.own_tests_from(_skipped(0)) == {}


def test_the_list_of_own_tests_is_cut_at_twenty_paths() -> None:
    said = carry.own_tests_from(_skipped(25))
    assert said["total"] == 25 and len(said["files"]) == 20 and said["files"] == sorted(said["files"]) and "assets/logo.png" not in said["files"]


def test_materialize_names_the_tests_of_earlier_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    printed: list[dict[str, Any]] = []
    monkeypatch.setattr(exec_commands, "_print", printed.append)
    monkeypatch.setattr(exec_commands, "printed_forms", lambda *_args: ("run tests", "run tests"))
    coordinates = {"run_root": tmp_path / "run", "attempt": {"attempt_id": "a1"}, "module_root": tmp_path, "manifest": {"run_id": "run"}}
    row = {"files": [], "command": ["pytest"], "working_directory": str(tmp_path), "report_location": "report", "challenge": {"kind": "word"}}
    monkeypatch.setattr(carry, "own_tests_left", lambda _root, _attempt: {})
    assert exec_commands._materialize_answer(tmp_path, coordinates, row, repeated=False) == 0 and "own_tests_left" not in printed[-1]
    monkeypatch.setattr(carry, "own_tests_left", lambda _root, _attempt: {"files": ["tests/test_old.py"], "total": 1})
    assert exec_commands._materialize_answer(tmp_path, coordinates, row, repeated=False) == 0
    said = printed[-1]["own_tests_left"]
    assert (said["files"], said["total"]) == (["tests/test_old.py"], 1) and "удалите, когда этот прогон закрыт, и начните новый scan" in said["note"] and "до следующего scan" not in said["note"]


def _report_lines(project: Path, scan: dict[str, Any]) -> list[str]:
    return run_report.render_markdown(run_report.build_report(project, Path(scan["run_root"]).name)[0]).splitlines()


def test_the_report_of_an_autotest_run_names_the_tests_of_earlier_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _prior(tmp_path)
    _code, scan = _scan(tmp_path, monkeypatch)
    assert ("- В проекте с прошлых прогонов лежат тесты пакета: 1 — обычная сборка запустит их вместе с новыми, счёт пакета — только новые."
            in _report_lines(tmp_path, scan))


def test_the_report_of_a_run_of_cases_says_nothing_of_tests_of_earlier_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _prior(tmp_path)
    _code, scan = _scan(tmp_path, monkeypatch, "--profile", "cases-only-v1")
    assert not [row for row in _report_lines(tmp_path, scan) if "тесты пакета" in row]


def test_deleting_the_tests_of_earlier_runs_before_the_run_is_closed_is_drift_and_after_a_new_scan_is_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The advice, as written: the list is there after the scan, so the deletion waits for the close of this run — and a new scan follows it."""
    _run_root, _attempt_id, path = _prior(tmp_path)
    code, scan = _scan(tmp_path, monkeypatch)
    assert code == 0 and scan["own_tests"]["files"] == [path], scan
    (tmp_path / path).unlink()  # at once, in the run that named it
    drift = run_pipeline.status_result(tmp_path, Path(scan["run_root"]).name).get("drift")
    assert drift and path in drift["changed"], drift
    code, again = _scan(tmp_path, monkeypatch)  # the run is left, a new scan
    assert code == 0 and again["run_id"] != scan["run_id"] and "own_tests" not in again, again


@pytest.mark.parametrize("name", ["HOW-TO-USE-AUTOTESTS.md", "skills/orchestrate/references/mode-b.md"])
def test_the_guides_say_when_the_tests_of_earlier_runs_are_deleted(name: str) -> None:
    text = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
    assert "когда этот прогон закрыт" in text or "when this run is closed" in text
    assert "до `scan`" not in text and "до следующего scan" not in text
