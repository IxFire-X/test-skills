"""v0.11 В24, G4: a write of the accepted tests cut at its worst moment leaves the temporary file of the package beside the test.  The check of the baseline takes it
for the package's own — a regular file in that folder, under a name the package gives that test, holding the start of the accepted bytes or nothing — names it to
the person and removes nothing.  Anything else under such a name is a change of the project."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_p4_ingest import _materialize, _project
from tools.run_pipeline import main

OLD = f".test_generated.py.{'a' * 32}.tmp"  # the name of the versions before
CUT = """
import os, sys
from types import SimpleNamespace
from tools import confined_output, exec_commands
real = confined_output._install_exclusive
def cut(target, temporary):
    if target.name != "test_generated.py":
        return real(target, temporary)
    if sys.argv[3] == "after":
        real(target, temporary)
    os._exit(77)
confined_output._install_exclusive = cut
exec_commands.cmd_materialize(SimpleNamespace(project=sys.argv[1], run=sys.argv[2], module="python-pytest", language=None, target=None,
                                              reports=None, no_reports=False, reason=None))
"""


def _tests_dir(project: Path) -> Path:
    folder = project / "tests"  # the module of the project is its root
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _status(project: Path, run_root: Path, capsys: pytest.CaptureFixture[str]) -> str:
    capsys.readouterr()
    assert main(["status", "--project", str(project), "--run", run_root.name]) in (0, 2)
    return json.dumps(json.loads(capsys.readouterr().out), ensure_ascii=False)


@pytest.mark.parametrize("moment", ["before", "after"])
def test_a_cut_materialize_is_not_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str], moment: str) -> None:
    project, run_root, _attempt_id = _project(tmp_path)
    cut = subprocess.run([sys.executable, "-B", "-c", CUT, str(project), run_root.name, moment], cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert cut.returncode == 77, cut.stdout + cut.stderr
    assert list(_tests_dir(project).glob(".*.tmp")), "the cut left no temporary file"
    out = _materialize(project, run_root, capsys)
    assert [Path(path).suffix for path in out["left_temporaries"]] == [".tmp"], out


@pytest.mark.parametrize("name", ["old", "new"])
def test_the_leftover_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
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


def _drifts(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, content: bytes | None) -> None:
    """*content* under *name* beside the written test (None: a folder with a file) is a change of the project."""
    project, run_root, _attempt_id = _project(tmp_path)
    _materialize(project, run_root, capsys)
    left = _tests_dir(project) / name
    if content is None:
        left.mkdir()
        (left / "inside.py").write_text("value = 1\n", encoding="utf-8")
    else:
        left.write_bytes(content)
    said = _status(project, run_root, capsys)
    assert name in said and "drift" in said, said[:600]


def test_other_bytes_under_the_temporary_name_are_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _drifts(tmp_path, capsys, OLD, b"import os\n")


def test_a_folder_under_the_temporary_name_is_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _drifts(tmp_path, capsys, OLD, None)


def test_foreign_tmp_is_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _drifts(tmp_path, capsys, f".test_other.py.{'a' * 32}.tmp", b"")
