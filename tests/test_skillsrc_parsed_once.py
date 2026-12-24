"""A command parses the bytes of one ``.skillsrc`` once; the bytes are still read from the disk, so a changed file is seen."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import skillsrc_manifest

DOCUMENT = {"schema_version": "5.0.0", "version": "3.0", "project": {"name": "p"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
            "modules": [{"id": "root", "root": ".", "stack": {"language": "python", "build_tool": "pytest", "framework": "unknown"}, "detected_from": ["a"],
                         "paths": {"source": ["src"], "tests": ["test"]}}]}


def _manifest(tmp_path: Path, name: str = "p") -> Path:
    path = tmp_path / ".skillsrc"
    path.write_text(json.dumps({**DOCUMENT, "project": {"name": name}}), encoding="utf-8")
    return path


def test_the_same_bytes_are_parsed_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, parsed, real = _manifest(tmp_path, "once"), [], skillsrc_manifest.loads_json_strict
    monkeypatch.setattr(skillsrc_manifest, "loads_json_strict", lambda text: parsed.append(1) or real(text))
    skillsrc_manifest.load_skillsrc(path)
    skillsrc_manifest.load_skillsrc(path)
    assert len(parsed) == 1


def test_a_changed_file_is_parsed_anew(tmp_path: Path) -> None:
    skillsrc_manifest.load_skillsrc(_manifest(tmp_path, "before"))
    assert skillsrc_manifest.load_skillsrc(_manifest(tmp_path, "after"))["project"]["name"] == "after"


def test_a_caller_cannot_change_what_the_next_one_gets(tmp_path: Path) -> None:
    path = _manifest(tmp_path, "kept")
    skillsrc_manifest.load_skillsrc(path)["modules"].clear()
    assert skillsrc_manifest.load_skillsrc(path)["modules"]
