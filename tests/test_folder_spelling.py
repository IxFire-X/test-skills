"""С19, круг 2: a folder written two ways (``tests/Api`` and ``tests/api``), a folder written otherwise than the project writes it, a path under a file of the project — ``materialize`` writes none of them
(the folder is one on Windows, the file is no folder), so ``submit`` refuses them with the way the folder is written already."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_accept import GENERATOR, python_answer, python_run
from tests.test_stage_steps import _events
from tools import execution_gate
from tools.confined_output import OutputConfinementError

HELD = {"tests/api/test_old.py": "def test_old():\n    pass\n", "tests/test_held.py": "def test_held():\n    pass\n", "tests/Test_Mixed.py": "def test_mixed():\n    pass\n"}


def _refused(tmp_path: Path, paths: tuple[str, ...], later: dict[str, str] | None = None) -> tuple[int, dict, list]:
    run = python_run(tmp_path, HELD)
    for path, text in (later or {}).items():  # a file that came after the scan: the frozen inventory does not hold it
        (tmp_path / path).write_text(text, encoding="utf-8")
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, python_answer(run, paths), "--dry-run")
    assert _events(run["root"]) == before
    return code, out, before


@pytest.mark.parametrize("paths", [("tests/Sub/test_a.py", "tests/sub/test_b.py"), ("tests/sub/test_b.py", "tests/Sub/test_a.py")], ids=["upper-first", "lower-first"])
def test_a_folder_written_two_ways_in_one_answer_is_refused_with_the_first_writing(tmp_path: Path, paths: tuple[str, str]) -> None:
    code, out, _ = _refused(tmp_path, paths)
    assert code == 2 and "MATERIALIZATION_CONFLICT" in out["message"], out
    assert paths[0] in out["fix"] and "одинаково" in out["fix"], out["fix"]


def test_a_folder_written_otherwise_than_the_project_writes_it_is_refused_with_its_writing(tmp_path: Path) -> None:
    code, out, _ = _refused(tmp_path, ("tests/Api/test_new.py",))
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out
    assert "tests/api" in out["fix"] and "tests/Api" not in out["fix"].replace("tests/api", ""), out["fix"]


def test_the_folder_of_the_project_written_as_the_project_writes_it_is_taken(tmp_path: Path) -> None:
    assert _refused(tmp_path, ("tests/api/test_new.py",))[0] == 0


@pytest.mark.parametrize("path, held", [("tests/test_held.py/test_new.py", "tests/test_held.py"), ("tests/Test_Held.py/test_new.py", "tests/test_held.py"),
                                         ("tests/test_mixed.py/test_new.py", "tests/Test_Mixed.py")], ids=["same-case", "other-case", "file-of-the-project-with-capitals"])
def test_a_path_under_a_file_of_the_project_is_refused_with_the_file(tmp_path: Path, path: str, held: str) -> None:
    code, out, _ = _refused(tmp_path, (path,))
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out
    assert held in out["fix"] and "файл" in out["fix"], out["fix"]


def test_the_pairs_of_folders_written_two_ways() -> None:
    clashes = execution_gate.load_mode_b("generated_delta").spelling_clashes
    assert clashes(["tests/Sub/a.py", "tests/sub/b.py"]) == [(0, 1)] and clashes(["tests/sub/a.py", "tests/sub/b.py"]) == []
    assert clashes(["tests/a.py", "tests/A.py"]) == []  # the same file twice is its own refusal
    assert clashes(["Tests/x/a.py", "tests/x/b.py", "tests/X/c.py"]) == [(0, 1), (0, 2)]


def _linux_says_not_a_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    """What ``os.open(O_DIRECTORY)`` of Linux does over a file: ``NotADirectoryError``, so ``read_confined_bytes`` refuses where Windows says "no such file" and gives ``None``."""
    delta = execution_gate.load_mode_b("generated_delta")
    real = delta.read_confined_bytes

    def read(project: Path, root: Path, target: Path) -> bytes | None:
        if any(parent.is_file() for parent in target.parents):
            raise OutputConfinementError("target must be below exact confined root") from NotADirectoryError(20, "Not a directory")
        return real(project, root, target)

    monkeypatch.setattr(delta, "read_confined_bytes", read)


@pytest.mark.parametrize("path, held", [("tests/test_held.py/test_new.py", "tests/test_held.py"), ("tests/Test_Held.py/test_new.py", "tests/test_held.py"),
                                         ("tests/test_mixed.py/test_new.py", "tests/Test_Mixed.py")], ids=["same-case", "other-case", "file-of-the-project-with-capitals"])
def test_a_path_under_a_file_of_the_project_names_the_file_where_the_system_says_not_a_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, held: str) -> None:
    _linux_says_not_a_directory(monkeypatch)
    code, out, _ = _refused(tmp_path, (path,))
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out
    assert held in out["fix"] and "файл" in out["fix"], out["fix"]


def test_a_path_under_a_file_no_run_owns_stays_unwritable_where_the_system_says_not_a_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _linux_says_not_a_directory(monkeypatch)
    code, out, _ = _refused(tmp_path, ("tests/test_stray.py/test_new.py",), later={"tests/test_stray.py": "def test_stray():\n    pass\n"})
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out
    assert "не запишет" in out["fix"] and "вне описи прогона" in out["fix"] and "test_stray" not in out["fix"], out["fix"]
