"""The checks of tools.confined_output one by one: a swap of a directory of the chain or of the leaf (a link, or another object) is told to the checks
by ``os.stat`` at each moment of an operation; nothing is written after it, and a swap after the file was opened is refused.  The Windows branch of the module
(a swap is told by full path); a POSIX run skips the file."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import confined_output as co
from tools.confined_output import OutputConfinementError

pytestmark = pytest.mark.skipif(os.name != "nt", reason="the swaps are told by full path: the Windows branch of the module")

MUTATING = ("_open_windows_temporary_descriptor", "_install_exclusive", "_replace_output", "_mark_windows_delete")
ACTIONS = ("_acquire_confined_native_output", "_open_native_descriptor", *MUTATING)
KINDS = ("project_link", "project_other", "root_link", "root_other", "mid_link", "mid_other", "leaf_link", "leaf_other")


class World:
    def __init__(self, tmp_path: Path) -> None:
        base = tmp_path.resolve()
        self.project = base / "project"
        self.root = self.project / "root"
        self.mid = self.root / "mid"
        self.mid.mkdir(parents=True)
        self.leaf = self.mid / "leaf.json"
        self.leaf.write_bytes(b"old")
        self.fresh = self.mid / "fresh.json"  # does not exist: what create makes

    def operation(self, name: str):
        project, root = self.project, self.root
        return {
            "write": lambda: co.atomic_write_confined_bytes_at_root(project, root, self.leaf, b"new"),
            "create": lambda: co.create_confined_bytes_exclusive(project, root, self.fresh, b"new"),
            "read": lambda: co.read_confined_bytes(project, root, self.leaf),
            "remove": lambda: co.remove_confined_bytes_if_equal(project, root, self.leaf, b"old"),
            "lock": lambda: os.close(co.open_confined_lock_descriptor(project, root, self.leaf)),
        }[name]

    def victim(self, kind: str, name: str) -> Path:
        place = kind.split("_")[0]
        return {"project": self.project, "root": self.root, "mid": self.mid, "leaf": self.fresh if name == "create" else self.leaf}[place]


def _tampered(details: os.stat_result, kind: str) -> SimpleNamespace:
    attributes = getattr(details, "st_file_attributes", 0)
    ino = details.st_ino
    if kind.endswith("_link"):
        attributes |= 0x400
    else:
        ino += 1
    return SimpleNamespace(st_dev=details.st_dev, st_ino=ino, st_mode=details.st_mode, st_file_attributes=attributes, st_size=details.st_size)


class Sweep:
    """Hooks the actions of the module and ``os.stat``; the swap is switched on after the ``stop_at``-th action of the first acquire's operation."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, kind: str, victim: Path | None, stop_at: int | None) -> None:
        self.kind, self.victim, self.stop_at = kind, victim, stop_at
        self.on = False
        self.acquires = 0
        self.count = 0
        self.names: list[str] = []
        self.violations: list[str] = []
        real_stat = os.stat

        def stat_hook(path, *args, **kwargs):
            details = real_stat(path, *args, **kwargs)
            if self.on and self.victim is not None and not isinstance(path, int) and Path(os.fspath(path)) == self.victim:
                return _tampered(details, self.kind)
            return details

        monkeypatch.setattr(os, "stat", stat_hook)
        for name in ACTIONS:
            self._hook(monkeypatch, name)

    def _hook(self, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
        real = getattr(co, name)

        def hooked(*args, **kwargs):
            if name == "_acquire_confined_native_output":
                self.acquires += 1  # a second acquire is a new operation (the clean-up of a temporary file) with its own baseline
            elif self.on and self.acquires == 1 and name in MUTATING:
                self.violations.append(f"{name} ran")
            result = real(*args, **kwargs)
            if self.acquires == 1:
                self.names.append(name)
                if self.stop_at is not None and self.count == self.stop_at:
                    self.on = True
                self.count += 1
            return result

        monkeypatch.setattr(co, name, hooked)


def _moments(tmp_path: Path, name: str) -> list[str]:
    with pytest.MonkeyPatch.context() as patch:
        sweep = Sweep(patch, "leaf_link", None, None)
        World(tmp_path).operation(name)()
    return sweep.names


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", ["write", "create", "remove"])
def test_no_write_after_a_swap(tmp_path: Path, name: str, kind: str) -> None:
    if kind == "leaf_other" and name == "write":
        pytest.skip("a write replaces whatever stands at the leaf: that is what it is for")
    if kind.startswith("leaf") and name == "create":
        pytest.skip("the leaf of a create does not exist before the hard link: the swap is told by stat, so there is nothing to tell")
    moments = _moments(tmp_path / "clean", name)
    missed = []
    for index in range(len(moments)):
        with pytest.MonkeyPatch.context() as patch:
            world = World(tmp_path / f"m{index}")
            sweep = Sweep(patch, kind, world.victim(kind, name), index)
            try:
                world.operation(name)()
            except (OutputConfinementError, OSError):
                pass
            if sweep.violations:
                missed.append(f"after action {index} ({moments[index]}): {', '.join(sorted(set(sweep.violations)))}")
    assert not missed, f"{name}/{kind}: " + "; ".join(missed)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", ["create", "read", "remove", "lock"])
def test_a_swap_after_the_open_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, kind: str) -> None:
    moments = _moments(tmp_path / "clean", name)
    last_open = max(index for index, action in enumerate(moments) if action == "_open_native_descriptor")
    world = World(tmp_path / "run")
    Sweep(monkeypatch, kind, world.victim(kind, name), last_open)
    with pytest.raises(OutputConfinementError):
        world.operation(name)()
