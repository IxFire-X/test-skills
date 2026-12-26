"""v0.11, the walk of a project: no symbolic link and no junction is followed — a link to a network folder asked Windows to sign in there before the package refused it —, no file is resolved on the way,
and the paths of the flags are looked at through no link either."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import junction, write
from tools import named_docs, stack_catalog
from tools.init_skillsrc import _resolve_explicit_target

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _symlink(link: Path, target: Path) -> bool:
    """A symbolic link where the machine lets one be made (Windows without the right does not)."""
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        return False
    return True


def _tree(tmp_path: Path) -> Path:
    """A project with links of every kind: to a folder and to a file outside, a junction at the root and deeper, one that stays inside, one whose target is gone."""
    project, outside = tmp_path / "project", tmp_path / "outside"
    for name in ("a.py", "src/b.py", "src/deep/c.py"):
        write(project, name, "X = 1\n")
    write(outside, "secret.py", "X = 2\n")
    write(tmp_path, "gone/x.py", "X = 3\n")
    junction(project / "linked", outside)
    junction(project / "src" / "deep" / "linked", outside)
    junction(project / "inside", project / "src")
    junction(project / "broken", tmp_path / "gone")
    (tmp_path / "gone" / "x.py").unlink()
    (tmp_path / "gone").rmdir()
    _symlink(project / "file-link.py", outside / "secret.py")
    _symlink(project / "dir-link", outside)
    return project


FILES = {"a.py", "src/b.py", "src/deep/c.py"}


def test_the_walk_takes_no_link_and_no_junction_at_any_depth(tmp_path: Path) -> None:
    project = _tree(tmp_path)
    found = {path.relative_to(project).as_posix() for path in stack_catalog.confined_files(project)}
    assert found == FILES, sorted(found)


def test_no_file_is_resolved_on_the_walk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _tree(tmp_path)
    resolved: list[str] = []
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: (resolved.append(str(self)), self)[1])
    stack_catalog.confined_files(project)
    assert resolved == []


class _Entry:
    """A record of ``os.scandir`` that notes every call that follows a link, and can refuse to say what it is."""

    def __init__(self, entry: os.DirEntry, followed: list[str], unreadable: str | None) -> None:
        self._entry, self._followed, self._unreadable = entry, followed, unreadable
        self.name, self.path = entry.name, entry.path

    def _is_link(self) -> bool:
        return self._entry.is_symlink() or bool(getattr(self._entry.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400)

    def is_symlink(self) -> bool:
        return self._entry.is_symlink()

    def is_dir(self, follow_symlinks: bool = True) -> bool:
        if follow_symlinks and self._is_link():
            self._followed.append(self.path)
        return self._entry.is_dir(follow_symlinks=follow_symlinks)

    def is_file(self, follow_symlinks: bool = True) -> bool:
        if follow_symlinks and self._is_link():
            self._followed.append(self.path)
        return self._entry.is_file(follow_symlinks=follow_symlinks)

    def stat(self, follow_symlinks: bool = True) -> os.stat_result:
        if self.name == self._unreadable:
            raise OSError("no")
        if follow_symlinks and self._is_link():
            self._followed.append(self.path)
        return self._entry.stat(follow_symlinks=follow_symlinks)


class _Scan:
    def __init__(self, path: Any, followed: list[str], unreadable: str | None, real: Any) -> None:
        self._found = real(path)
        self._followed, self._unreadable = followed, unreadable
        self._records = (_Entry(entry, followed, unreadable) for entry in self._found)

    def __enter__(self):
        self._found.__enter__()
        return self

    def __exit__(self, *error: Any) -> None:
        self._found.__exit__(*error)

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._records)


def _scans(monkeypatch: pytest.MonkeyPatch, unreadable: str | None = None) -> list[str]:
    followed: list[str] = []
    real = os.scandir
    monkeypatch.setattr(os, "scandir", lambda path=".": _Scan(path, followed, unreadable, real))
    return followed


def test_no_link_is_followed_on_the_walk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _tree(tmp_path)
    followed = _scans(monkeypatch)
    assert {path.relative_to(project).as_posix() for path in stack_catalog.confined_files(project)} == FILES
    assert followed == []


def test_an_entry_that_does_not_say_what_it_is_is_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _tree(tmp_path)
    _scans(monkeypatch, unreadable="src")
    assert {path.relative_to(project).as_posix() for path in stack_catalog.confined_files(project)} == {"a.py"}


def test_no_walk_of_the_tools_goes_around_the_one_that_follows_no_link() -> None:
    walking = sorted(path.name for path in TOOLS.glob("*.py") if "os.walk(" in path.read_text(encoding="utf-8"))
    assert walking == []


@pytest.mark.parametrize("path", ["linked/secret.py", "src/deep/linked/secret.py", "linked/../src/b.py"])
def test_a_path_of_a_flag_through_a_link_is_refused_before_anything_follows_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    project = _tree(tmp_path)
    real = Path.resolve

    def resolve(self: Path, strict: bool = False) -> Path:
        assert "linked" not in self.parts, f"resolved through a link: {self}"
        return real(self, strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(ValueError):
        named_docs.confined(project, project / path)
    assert _resolve_explicit_target(project, path) is None
