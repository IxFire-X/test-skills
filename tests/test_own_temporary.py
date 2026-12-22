"""v0.11 В24, G4: a write of the accepted tests cut at its worst moment leaves the temporary file of the package beside the test.  The check of the baseline takes it
for the package's own — a regular file in that folder, under a name the package gives that test, holding the start of the accepted bytes or nothing — names it to
the person and removes nothing.  Anything else under such a name is a change of the project."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_p4_ingest import _materialize, _project
from tools.run_pipeline import main

OLD = f".test_generated.py.{'a' * 32}.tmp"  # the name of the versions before


def _tests_dir(project: Path) -> Path:
    folder = project / "tests"  # the module of the project is its root
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _status(project: Path, run_root: Path, capsys: pytest.CaptureFixture[str]) -> str:
    capsys.readouterr()
    assert main(["status", "--project", str(project), "--run", run_root.name]) in (0, 2)
    return json.dumps(json.loads(capsys.readouterr().out), ensure_ascii=False)


@pytest.mark.parametrize("name", ["old", "new"])
def test_a_cut_materialize_is_not_drift_and_the_leftover_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    from tools import confined_output

    project, run_root, _attempt_id = _project(tmp_path)
    left = _tests_dir(project) / (OLD if name == "old" else confined_output.temporary_name("test_generated.py"))
    left.write_bytes(b"")  # cut before the first byte: the retry finds it beside where the test goes
    out = _materialize(project, run_root, capsys)
    assert out["left_temporaries"] == [left.relative_to(project).as_posix()] and "можно удалить" in out["left_temporaries_note"], out
    assert left.is_file()  # nothing is removed


def test_a_leftover_with_the_start_of_the_accepted_bytes_is_not_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    _materialize(project, run_root, capsys)
    accepted = (_tests_dir(project) / "test_generated.py").read_bytes()
    (_tests_dir(project) / OLD).write_bytes(accepted[: len(accepted) // 2])
    assert OLD not in _status(project, run_root, capsys)


@pytest.mark.parametrize("kind", ["other bytes", "folder", "foreign name"])
def test_anything_else_under_a_temporary_name_is_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    _materialize(project, run_root, capsys)
    name = f".test_other.py.{'a' * 32}.tmp" if kind == "foreign name" else OLD
    left = _tests_dir(project) / name
    if kind == "folder":
        left.mkdir()
        (left / "inside.py").write_text("value = 1\n", encoding="utf-8")
    else:
        left.write_bytes(b"import os\n" if kind == "other bytes" else b"")
    said = _status(project, run_root, capsys)
    assert name in said and "drift" in said, said[:600]
