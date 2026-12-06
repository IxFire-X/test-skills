"""The evidence of the reviewer by an absolute path inside the project: the text is brought to the path of the inventory, nothing is opened."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from tests.test_review_stage import _answer, _opened, _submit
from tests.test_sec_c2 import recorded
from tests.test_stage_steps import _events
from tools import fixes, pilot_state
from tools.canonical_document import canonical_bytes

WINDOWS = pytest.mark.skipif(os.name != "nt", reason="a drive path and backslashes are the paths of Windows")
REFUSED = "REVIEWER_EVIDENCE_PATH_UNKNOWN"
BS = "\\"


def _project(run: dict) -> Path:
    return Path(run["run_root"]).parent.parent


def _ledger(run: dict) -> list[dict]:
    return pilot_state.read_reviewer_session_ledger(run["run_root"], run["attempt_id"])["events"]


def _given(run: dict) -> int:
    return [event["event_type"] for event in _ledger(run)].count("EVIDENCE_PROVIDED")


def _give(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, paths) -> tuple[dict, int]:
    run = _opened(tmp_path, monkeypatch, capsys)
    code, _out = _submit(capsys, run, {**_answer(run), "evidence": paths(_project(run))})
    return run, code


@pytest.mark.parametrize("form", [lambda p: str(p / "src" / "extra.py"), lambda p: p.as_posix() + "/src/extra.py"], ids=["native", "slashes"])
def test_an_absolute_path_inside_the_project_is_given_as_the_relative_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, form) -> None:
    run, code = _give(tmp_path, monkeypatch, capsys, lambda p: [form(p)])
    assert code == 0 and _given(run) == 1


def test_the_request_of_the_journal_names_the_relative_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    run, code = _give(tmp_path, monkeypatch, capsys, lambda p: [str(p / "src" / "extra.py")])
    asked = next(event for event in _ledger(run) if event["event_type"] == "EVIDENCE_REQUESTED")
    digest = hashlib.sha256(canonical_bytes({"project_paths": ["src/extra.py"], "byte_budget": asked["byte_count"]})).hexdigest()
    assert code == 0 and asked["request_digest"] == "sha256:" + digest


@WINDOWS
def test_the_drive_and_the_root_in_another_case_are_the_same_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    run, code = _give(tmp_path, monkeypatch, capsys, lambda p: [str(p).swapcase() + BS + "src" + BS + "extra.py"])
    assert code == 0 and _given(run) == 1


def test_the_absolute_and_the_relative_path_of_one_file_are_one_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    run, code = _give(tmp_path, monkeypatch, capsys, lambda p: ["src/extra.py", str(p / "src" / "extra.py")])
    assert code == 0 and _given(run) == 1


def test_the_same_file_by_the_absolute_path_after_the_relative_one_is_no_duplicate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    run, code = _give(tmp_path, monkeypatch, capsys, lambda p: ["src/extra.py"])
    before = _events(run["run_root"])
    again, _out = _submit(capsys, run, {**_answer(run), "evidence": [str(_project(run) / "src" / "extra.py")]})
    assert code == 0 and again == 0 and _given(run) == 1 and _events(run["run_root"])[:len(before)] == before


def test_the_fix_of_the_unknown_path_names_the_form_of_it() -> None:
    assert "относительно корня проекта" in fixes.fix_for(REFUSED)


# the strictness: every path below is refused as today, and the journal stays as it was
def _refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, value) -> None:
    run = _opened(tmp_path, monkeypatch, capsys)
    before = _events(run["run_root"])
    code, out = _submit(capsys, run, {**_answer(run), "evidence": [value(_project(run)) if callable(value) else value]})
    assert code == 2 and out["code"] == REFUSED and _events(run["run_root"]) == before


def _other_drive(project: Path) -> str:
    return "D:" if project.drive.upper() != "D:" else "C:"


@WINDOWS
@pytest.mark.parametrize("make", [
    lambda p: str(p.parent / "outside.txt"),
    lambda p: str(p) + "-other" + BS + "src" + BS + "extra.py",
    lambda p: _other_drive(p) + BS + "src" + BS + "extra.py",
    lambda p: BS * 2 + "?" + BS + str(p / "src" / "extra.py"),
    lambda p: BS * 2 + "host-x" + BS + "share" + BS + "src" + BS + "extra.py",
    lambda p: str(p) + BS.join(["", "src", "..", "..", "x"]),
    lambda p: str(p) + BS.join(["", "..", p.name, "src", "extra.py"]),
    lambda p: "C:src" + BS + "extra.py",
    lambda p: str(p / "SRC" / "extra.py"),
    lambda p: str(p / ".pilot-runs" / "x" / "tmp.json"),
    lambda p: str(p),
], ids=["same-drive", "name-prefix", "other-drive", "device", "share", "dotdot", "dotdot-back-in", "drive-relative", "tail-case", "not-in-inventory", "the-root"])
def test_a_path_that_is_not_a_file_of_the_project_stays_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, make) -> None:
    _refused(tmp_path, monkeypatch, capsys, make)


@pytest.mark.skipif(os.name == "nt", reason="the backslash is a separator on Windows")
def test_a_backslash_is_no_separator_on_posix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    _refused(tmp_path, monkeypatch, capsys, "src" + BS + "extra.py")


@pytest.mark.parametrize("make", [
    lambda p: BS * 2 + "evil-host-c2" + BS + "x",
    lambda p: BS * 2 + "?" + BS + "UNC" + BS + "h" + BS + "x",
    lambda p: str(p) + os.sep + BS.join(["вне", "..", "x"]),
    lambda p: BS * 2 + "?" + BS + str(p) + BS + "вне" + BS + "src" + BS + "extra.py",
    lambda p: (BS.join(["C:", "вне", "x"]) if os.name == "nt" else "/вне/x"),
], ids=["share", "device-unc", "dotdot", "device-inside", "outside"])
def test_a_hostile_path_is_refused_by_its_text_before_the_disk_is_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, make) -> None:
    run = _opened(tmp_path, monkeypatch, capsys)
    value = make(_project(run))
    with recorded(monkeypatch) as calls:
        code, out = _submit(capsys, run, {**_answer(run), "evidence": [value]})
    assert code == 2 and out["code"] == REFUSED and calls == []


# a relative path with a backslash on Windows: the same file of the inventory as the one with a slash
@WINDOWS
@pytest.mark.parametrize("value", ["src" + BS + "extra.py", "src" + BS + BS + "extra.py"], ids=["backslash", "doubled"])
def test_a_relative_path_with_a_backslash_is_the_path_of_the_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, value: str) -> None:
    run, code = _give(tmp_path, monkeypatch, capsys, lambda p: [value])
    assert code == 0 and _given(run) == 1


@WINDOWS
@pytest.mark.parametrize("value", [
    ".." + BS + "outside.txt", "src" + BS + ".." + BS + "extra.py", "C:src" + BS + "extra.py", BS + "src" + BS + "extra.py",
    BS * 2 + "?" + BS + "src" + BS + "extra.py", BS * 2 + "host-x" + BS + "share" + BS + "extra.py", "src" + BS + "EXTRA.py",
], ids=["up", "up-inside", "drive", "root", "device", "share", "tail-case"])
def test_a_relative_path_with_a_backslash_that_leaves_the_project_stays_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, value: str) -> None:
    _refused(tmp_path, monkeypatch, capsys, value)
