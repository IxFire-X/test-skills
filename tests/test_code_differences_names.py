"""The code of the context two runs differ by is named once a file: the settings file the baseline and the inventory both hold is one name, not two."""
from __future__ import annotations

import json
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


def _narrowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, was: str | None, now: str | None, edited: bool = False) -> str:
    """The refusal of a run whose «Код:» is *now*, of an earlier run whose was *was*: one read what the other did not, and *edited* — a file read by both was changed."""
    mine = {"src/util.py": [{"content_digest": "a"}, ("read", "a")], "src/app.py": [{"content_digest": "new" if edited else "b"}, ("read", "b")]}
    theirs = {"src/util.py": [{"content_digest": "a"}], "src/app.py": [{"content_digest": "b"}, ("read", "b")]}
    for name, target in (("mine", now), ("theirs", was)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "run-manifest.json").write_text(json.dumps({"scan_request": {"docs": ["d.md"], "target": target}}), encoding="utf-8")
    monkeypatch.setattr(model_inputs, "input_differences", lambda *_args: [])
    monkeypatch.setattr(carry, "task_documents", lambda *_args: set())
    monkeypatch.setattr(carry, "section_documents", lambda *_args: set())
    monkeypatch.setattr(carry, "_frozen_files", lambda _project, root, _state, _attempt, live: theirs if root.name == "theirs" else mine)
    return carry.say(carry.code_refusal(tmp_path, tmp_path / "mine", {}, {}, {**_source(), "root": tmp_path / "theirs"}))


@pytest.mark.parametrize(("was", "now", "words"), [
    (None, "src/main", "; прошлый прогон был без «Код:»: с этими словами не перенесётся ни один прежний кейс. Уберите «Код: src/main» из запроса — сколько перенесётся, станет видно после разметки"),
    ("src/main", None, "; прошлый прогон был с «Код: src/main»: без этих слов не перенесётся ни один прежний кейс. Напишите их в запросе — сколько перенесётся, станет видно после разметки"),
], ids=["was none", "was one"])
def test_a_run_given_another_folder_of_code_says_what_to_put_in_the_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, was: str | None, now: str | None, words: str) -> None:
    """Live repeats (№ 144, r01, r05): the line of QUICKSTART has «Код: src/main», the earlier run had none, and nothing was carried with no word of what to do."""
    assert _narrowed(tmp_path, monkeypatch, was, now).endswith(words)


@pytest.mark.parametrize(("was", "now", "edited"), [("src", "src", True), (None, "src", True)], ids=["the same folder", "a file was edited too"])
def test_no_word_of_the_request_where_the_code_was_edited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, was: str | None, now: str | None, edited: bool) -> None:
    said = _narrowed(tmp_path, monkeypatch, was, now, edited)
    assert said.startswith("код не тот, что у источника: ") and "прошлый прогон" not in said
