"""A ``finish`` cut between a closure file and its event: the published closure decides the outcome, a file without its publication is no damage."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_cut_review import _crash_event
from tests.test_finish import _automation_chain
from tools import pilot_state
from tools.run_pipeline import main

ABANDON = "STAGE_RETRY_EXHAUSTED"


def _cli(capsys: pytest.CaptureFixture[str], tmp_path: Path, root: Path, *argv: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = main(["finish", "--project", str(tmp_path), "--run", root.name, *argv])
    return code, json.loads(capsys.readouterr().out)


def _cut_abandon(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Path:
    """An automation chain whose ``finish --abandon`` published the terminal file and was cut before ``ATTEMPT_TERMINAL``."""
    root, _attempt_id = _automation_chain(tmp_path, [None])
    with monkeypatch.context() as patch:
        _crash_event(patch, "ATTEMPT_TERMINAL", None)
        _cli(capsys, tmp_path, root, "--abandon", ABANDON)
    assert pilot_state.is_published(root, _attempt_id, "terminal")
    return root


@pytest.mark.slow
def test_a_plain_finish_closes_what_a_cut_abandon_published(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = _cut_abandon(tmp_path, capsys, monkeypatch)
    code, closed = _cli(capsys, tmp_path, root)
    assert code != 2 and closed["status"] == "ok" and closed["reason_code"] == ABANDON, closed


@pytest.mark.slow
def test_another_abandon_code_is_refused_by_the_published_one(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = _cut_abandon(tmp_path, capsys, monkeypatch)
    code, refused = _cli(capsys, tmp_path, root, "--abandon", "ASSEMBLY_INVALID")
    assert code == 2 and refused["reason"] == "ABANDON_NOT_NEEDED" and ABANDON in refused["message"], refused
    assert not any(row["event_type"] == "ATTEMPT_TERMINAL" for row in pilot_state.derive_state(root)["events"])


@pytest.mark.slow
def test_a_changed_published_terminal_file_is_not_closed_by_finish(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root = _cut_abandon(tmp_path, capsys, monkeypatch)
    terminal = next(root.glob("closure/*/terminal.json"))
    terminal.write_bytes(terminal.read_bytes() + b" ")
    code, refused = _cli(capsys, tmp_path, root)
    assert code == 2 and refused["status"] == "error", refused
    assert not any(row["event_type"] == "ATTEMPT_TERMINAL" for row in pilot_state.derive_state(root)["events"])
