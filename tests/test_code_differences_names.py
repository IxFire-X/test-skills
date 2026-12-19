"""The code of the context two runs differ by is named once a file: the settings file the baseline and the inventory both hold is one name, not two."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import carry, model_inputs


def _source() -> dict:
    return {"run_id": "earlier", "root": "theirs", "state": {}, "attempt": {}}


def _frozen(monkeypatch: pytest.MonkeyPatch, mine: dict, theirs: dict, other: list[dict]) -> None:
    monkeypatch.setattr(model_inputs, "input_differences", lambda *_args: other)
    monkeypatch.setattr(carry, "task_documents", lambda *_args: set())
    monkeypatch.setattr(carry, "section_documents", lambda *_args: set())
    monkeypatch.setattr(carry, "_frozen_files", lambda _project, root, _state, _attempt, live: theirs if root == "theirs" else mine)


def test_a_settings_file_the_baseline_and_the_inventory_both_name_is_named_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _frozen(monkeypatch, {".skillsrc": ["a"]}, {".skillsrc": ["b"]}, [{"input": ".skillsrc"}])
    assert carry.code_differences(Path("p"), "mine", {}, {}, _source()) == [".skillsrc"]


def test_the_other_inputs_come_first_and_the_files_after_them(monkeypatch: pytest.MonkeyPatch) -> None:
    _frozen(monkeypatch, {".skillsrc": ["a"], "src/app.py": ["a"]}, {".skillsrc": ["b"], "src/app.py": ["b"]}, [{"input": "profile"}, {"input": ".skillsrc"}])
    assert carry.code_differences(Path("p"), "mine", {}, {}, _source()) == ["profile", ".skillsrc", "src/app.py"]


def test_the_refusal_says_the_name_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _frozen(monkeypatch, {".skillsrc": ["a"]}, {".skillsrc": ["b"]}, [{"input": ".skillsrc"}])
    refused = carry.code_refusal(Path("p"), "mine", {}, {}, _source())
    assert refused.code == "CODE_DIFFERS" and refused.details["files"] == {"count": 1, "paths": [".skillsrc"]} and ".skillsrc, .skillsrc" not in carry.say(refused)
