"""A command of the package in this process: what ``python -m <module> <argv>`` returns and prints, without the start of an interpreter.

A test still starts a process of its own for what only a process shows: the ``__main__`` block of a module, the encoding of a real pipe,
the lock between processes, a fresh interpreter, a copy of the package."""
from __future__ import annotations

import contextlib
import contextvars
import importlib
import inspect
import io
import os
import subprocess
import sys
import traceback
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# What a command keeps in globals of a module: a new process starts without it.  A cache keyed by the content of what it read stays:
# it answers the same for the same bytes.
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
    The code that runs is always this repository's: a copy of the package needs a process of its own."""
    cwd = Path(cwd).resolve()
    assert cwd == ROOT or not (cwd / "tools" / "api.py").exists(), f"{cwd} is a copy of the package: only a process imports from it"
    command = importlib.import_module(module)
    arguments = [str(item) for item in argv]
    buffers = io.BytesIO(), io.BytesIO()
    out, err = (io.TextIOWrapper(buffer, encoding="utf-8", newline="\n") for buffer in buffers)
    reset_process_state()
    with contextlib.chdir(cwd), _process([getattr(command, "__file__", module), *arguments], env), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = contextvars.Context().run(_exit_code, command.main, arguments)  # no context variable of the caller, as in a new process
    out.flush(), err.flush()
    printed, said = (buffer.getvalue().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n") for buffer in buffers)
    return subprocess.CompletedProcess([sys.executable, "-m", module, *arguments], code, printed, said)


@contextlib.contextmanager
def _process(argv: list[str], env: Mapping[str, str] | None) -> Iterator[None]:
    """``sys.argv`` and, when given, the environment of the command; both as they were afterwards."""
    saved_argv, saved_env = sys.argv, dict(os.environ)
    sys.argv = argv
    try:
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        yield
    finally:
        sys.argv = saved_argv
        if env is not None:
            os.environ.clear()
            os.environ.update(saved_env)


def _exit_code(main: Callable, arguments: list[str]) -> int:
    """The exit code of ``raise SystemExit(main())``: *arguments* are passed to a ``main`` that takes them, the others read ``sys.argv``."""
    try:
        return (main(arguments) if inspect.signature(main).parameters else main()) or 0
    except SystemExit as stop:
        if stop.code is None or isinstance(stop.code, int):
            return stop.code or 0
        print(stop.code, file=sys.stderr)
        return 1
    except Exception:
        traceback.print_exc()
        return 1
