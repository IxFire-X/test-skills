"""One OS lock per run for every command that touches it, and the typed refusals of the journal.

``pilot_state._run_root`` — the one door to a run — calls ``hold``; the lock lives to the end of the process (the OS frees it when the
process dies, a killed one included), a second call for the same run does nothing.  What is locked is a byte behind the end of the run's
``run-manifest.json`` — a file every run has from its creation and nothing rewrites — opened for reading by the rules of ``confined_output``;
no file is made.  A run without its manifest is no run: nothing is locked and the command refuses it by itself.  The lock is on by default;
only ``tests/conftest.py`` calls ``disable()``."""

from __future__ import annotations

import os
import time
from pathlib import Path

from tools.confined_output import open_confined_lock_descriptor

WAIT_SECONDS = 90.0  # its own run: the parts of a step come at once, up to ten commands in a queue; less than the two minutes the hosts give a command.  A test sets it in its own process; there is no other switch
LOOK_SECONDS = 30.0  # another run, for one read: a busy one is counted unread
_POLL_SECONDS = 0.05
_WINDOWS_LOCK_OFFSET = 1 << 30  # a locked byte cannot be read on Windows: the one that is locked lies far behind the end of the manifest
_ENABLED = True
_HELD: dict[str, int] = {}


class JournalRefusal(ValueError):
    """A refusal of the run journal with its own ``code`` (``CONCURRENT_WRITER``, ``JOURNAL_CORRUPT``, ``PUBLICATION_UNKNOWN``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def disable() -> None:
    global _ENABLED
    _ENABLED = False


def _try_lock(descriptor: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(descriptor, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def hold(project: Path, root: Path) -> None:
    """Take the lock of the run ``root`` for the rest of the process; wait ``WAIT_SECONDS``, then refuse ``CONCURRENT_WRITER``."""
    key = str(root)
    if not _ENABLED or key in _HELD:
        return
    descriptor = _take(project, root)
    if descriptor is not None:
        _HELD[key] = descriptor


def _take(project: Path, root: Path, wait: float | None = None) -> int | None:
    """The locked descriptor of the run, after a wait of up to ``wait`` (``WAIT_SECONDS``); None for a run without its manifest."""
    descriptor = open_confined_lock_descriptor(project, root, Path(root) / "run-manifest.json")
    if descriptor is None:
        return None
    deadline = time.monotonic() + (WAIT_SECONDS if wait is None else wait)
    while not _try_lock(descriptor):
        if time.monotonic() >= deadline:
            os.close(descriptor)
            raise JournalRefusal("CONCURRENT_WRITER", "another command is working with this run")
        time.sleep(_POLL_SECONDS)
    return descriptor


def _unlock(descriptor: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(descriptor, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


class for_one_read:  # noqa: N801 — used as a function: ``with run_lock.for_one_read(project, root):``
    """The lock of another run for one read only (the receipts of the earlier runs of the project): taken as ``hold`` takes it — a short
    command of another process is waited for, a run busy past ``LOOK_SECONDS`` is ``CONCURRENT_WRITER`` and the reader counts it unread
    — and given back after the read, so a scan does not keep every old run of the project.  A run this process already holds stays held
    (``hold`` inside is a no-op).  ``wait`` — shorter for a look that may skip a busy run (a suggestion), None for ``LOOK_SECONDS``."""

    def __init__(self, project: Path, root: Path, wait: float | None = None) -> None:
        self._project, self._key, self._descriptor, self._wait = project, str(root), None, wait

    def __enter__(self) -> None:
        if _ENABLED and self._key not in _HELD:
            self._descriptor = _take(self._project, Path(self._key), LOOK_SECONDS if self._wait is None else self._wait)
            if self._descriptor is not None:
                _HELD[self._key] = self._descriptor

    def __exit__(self, *_exc: object) -> None:
        if self._descriptor is not None:
            del _HELD[self._key]
            _unlock(self._descriptor)
