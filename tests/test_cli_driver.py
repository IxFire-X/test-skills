"""``tests.helpers_cli.run_cli``: a command of the package in this process, answering as ``python -m`` does."""
from __future__ import annotations

import contextvars
import os
import subprocess
import sys
import types
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.helpers_cli import ROOT, run_cli
from tools import canonical_document

_CALLER: contextvars.ContextVar[str] = contextvars.ContextVar("test_cli_driver_caller", default="fresh")


def _command(monkeypatch: pytest.MonkeyPatch, main: Callable) -> str:
    """The name of a module whose ``main`` is *main*."""
    monkeypatch.setitem(sys.modules, "fake_command", types.SimpleNamespace(main=main))
    return "fake_command"


@pytest.mark.parametrize("argv", [
    ("tools.api", "submit", "--no-such-flag"),  # argparse stops the command
    ("tools.render_contract_docs", "--root", ".", "--check"),  # a main() that reads sys.argv
    ("tools.step_size", "--project", ".", "--files", "pytest.ini"),  # a main(argv)
], ids=lambda argv: argv[0])
def test_a_command_answers_as_its_process_does(argv: tuple[str, ...]) -> None:
    process = subprocess.run([sys.executable, "-m", *argv], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    here = run_cli(*argv)
    assert (here.returncode, here.stdout) == (process.returncode, process.stdout)


def test_a_command_sees_no_context_of_its_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    token = _CALLER.set("of the caller")
    try:
        run_cli(_command(monkeypatch, lambda argv: seen.append(_CALLER.get())))
    finally:
        _CALLER.reset(token)
    assert seen == ["fresh"]


def test_a_command_starts_with_the_process_caches_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []
    canonical_document._VALIDATED[("kind", "left behind")] = ()
    run_cli(_command(monkeypatch, lambda argv: seen.append(len(canonical_document._VALIDATED))))
    assert seen == [0]


@pytest.mark.parametrize("stop,code,said", [
    (SystemExit(3), 3, ""),
    (SystemExit("no run"), 1, "no run\n"),
    (KeyError("run_id"), 1, "KeyError: 'run_id'\n"),
], ids=["exit code", "exit message", "error"])
def test_a_stop_ends_the_command_as_its_process_would(monkeypatch: pytest.MonkeyPatch, stop: BaseException, code: int, said: str) -> None:
    def main(argv: list[str]) -> int:
        raise stop

    done = run_cli(_command(monkeypatch, main))
    assert done.returncode == code and done.stderr.endswith(said), done.stderr


def test_a_copy_of_the_package_is_not_run_in_process(tmp_path: Path) -> None:
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "api.py").write_text("", encoding="utf-8")
    with pytest.raises(AssertionError, match="copy of the package"):
        run_cli("tools.api", "--help", cwd=tmp_path)
