"""A command of the package in this process: what ``python -m <module> <argv>`` returns and prints, without the start of an interpreter.

A test still starts a process of its own for what only a process shows: the ``__main__`` block of a module, the encoding of a real pipe,
the lock between processes, a fresh interpreter, a copy of the package."""
from __future__ import annotations

import contextlib
import contextvars
import importlib
import io
import os
import subprocess
import sys
import traceback
from collections.abc import Callable, Mapping
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

# What a command keeps in globals of a module: a new process starts without it.  The diagnoses of a document (_VALIDATED) are keyed by its
# bytes but would keep what a patched check answered.  The caches of schemas and source files are keyed by what they read and stay.
_PROCESS_STATE = (
    ("tools.run_pipeline", ("_PRINTED", "_ARGS")),
    ("tools.canonical_document", ("_VALIDATED",)),
    ("tools.call_trace", ("_COUNTS", "_SCANNED")),
)


def reset_process_state() -> None:
    """Empty what the commands left in globals; a module that is not loaded holds nothing (and is not loaded for this)."""
    for name, attributes in _PROCESS_STATE:
        if module := sys.modules.get(name):
            for attribute in attributes:
                getattr(module, attribute).clear()


def run_cli(module: str, *argv: str | Path, cwd: Path | str = ROOT, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """``main`` of *module* as ``python -m module argv`` runs it from *cwd* with *env* (the whole environment, as ``subprocess.run`` takes
    it): the exit code and what it printed (UTF-8, newlines as ``text=True`` reads them); an error it lets out is a traceback on stderr.
    No call is traced and the run lock is off, as in the test process (tests/conftest.py).
    The code that runs is always this repository's: a copy of the package needs a process of its own."""
    cwd = Path(cwd).resolve()
    assert cwd == ROOT or not (cwd / "tools" / "api.py").exists(), f"{cwd} is a copy of the package: only a process imports from it"
    command = importlib.import_module(module)
    arguments = [str(item) for item in argv]
    buffers = io.BytesIO(), io.BytesIO()
    out, err = (io.TextIOWrapper(buffer, encoding="utf-8", newline="\n") for buffer in buffers)
    reset_process_state()
    with contextlib.chdir(cwd), mock.patch.object(sys, "argv", [getattr(command, "__file__", module), *arguments]), \
            mock.patch.dict(os.environ, env or {}, clear=env is not None), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = contextvars.Context().run(_exit_code, command.main)  # no context variable of the caller, as in a new process
    out.flush(), err.flush()
    printed, said = (buffer.getvalue().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n") for buffer in buffers)
    return subprocess.CompletedProcess([sys.executable, "-m", module, *arguments], code, printed, said)


def _exit_code(main: Callable) -> int:
    """The exit code of ``raise SystemExit(main())``, as the ``__main__`` block of a command ends: ``main`` reads ``sys.argv``."""
    try:
        return main() or 0
    except SystemExit as stop:
        if stop.code is None or isinstance(stop.code, int):
            return stop.code or 0
        print(stop.code, file=sys.stderr)
        return 1
    except Exception:
        traceback.print_exc()
        return 1
