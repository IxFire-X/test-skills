"""Small things a person sees on a first run: each behaviour, one test."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_foreign_modules import _module
from tests.test_scan_plan_table import _scan
from tools import init_skillsrc, ready, run_report


def test_a_fresh_review_is_said_as_the_agents_claim() -> None:
    line = run_report._review_line({"acceptance": {"outcome": "PARTIAL"}, "reviewer_isolation_state": "verified"})
    assert line is not None and "заявил агент" in line and "INDEPENDENT" not in line


def _rows(report: dict, check_id: str) -> list[dict]:
    return [row for row in report["checks"] if row["id"] == check_id]


def _two_modules(tmp_path: Path) -> Path:
    """``app`` is written into .skillsrc; ``lib`` is not: a request for it appends it."""
    _module(tmp_path, "app")
    _module(tmp_path, "lib")
    (tmp_path / "lib" / "docs").mkdir()
    (tmp_path / "lib" / "docs" / "req.md").write_text("Поле «Имя» обязательно.\n", encoding="utf-8")
    assert init_skillsrc.ensure_skillsrc(tmp_path, {}, True, selected_module="app", autotests=False)["status"] == "created"
    manifest = json.loads((tmp_path / ".skillsrc").read_text(encoding="utf-8"))
    manifest["modules"] = [module for module in manifest["modules"] if module["id"] == "app"]
    (tmp_path / ".skillsrc").write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


def test_ready_shows_what_the_first_write_of_skillsrc_would_say(tmp_path: Path, monkeypatch) -> None:
    project = _two_modules(tmp_path)
    monkeypatch.setattr(init_skillsrc, "_open_runs", lambda _root: ["run-1"])
    report = ready.check(project, ["lib/docs/req.md"], "cases-only-v1", "lib")
    [note] = [row for row in _rows(report, "skillsrc:note") if "run-1" in row["message"]]
    assert note["level"] == "WARN" and "OPEN_RUN" not in note["message"], note
    assert "lib" not in (project / ".skillsrc").read_text(encoding="utf-8")


def test_scan_says_what_it_added_to_skillsrc(tmp_path: Path, monkeypatch) -> None:
    project = _two_modules(tmp_path)
    code, answer = _scan(project, monkeypatch, docs=["lib/docs/req.md"], module="lib")
    assert code == 0 and any("дописан модуль lib" in line for line in answer["warnings"]), answer


@pytest.mark.parametrize(("value", "said"), [("1", True), (None, False)])
def test_ready_warns_that_the_bytecode_cache_is_off(tmp_path: Path, monkeypatch, value: str | None, said: bool) -> None:
    monkeypatch.setattr(ready, "_compiled", lambda: False)
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    if value:
        monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", value)
    _module(tmp_path, "app")
    assert bool(_rows(ready.check(tmp_path, [], "cases-only-v1"), "python:bytecode")) is said


def test_ready_says_the_code_of_a_foreign_stack_is_not_read(tmp_path: Path) -> None:
    for name, text in (("Cargo.toml", "[package]\nname = \"x\"\n"), ("src/main.rs", "fn main() {}\n"), ("docs/req.md", "Поле «Имя» обязательно.\n")):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    [row] = _rows(ready.check(tmp_path, ["docs/req.md"], "cases-only-v1"), "module:foreign")
    assert row["level"] == "WARN" and "Rust (Cargo.toml)" in row["message"], row
    (tmp_path / "Cargo.toml").unlink()
    assert not _rows(ready.check(tmp_path, ["docs/req.md"], "cases-only-v1"), "module:foreign")
