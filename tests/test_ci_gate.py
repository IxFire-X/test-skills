import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools import ci_gate

pytestmark = pytest.mark.contract


RUFF = "ruff-binary"


def _name(command: list[str]) -> str:
    """What a message names: ruff by its file, the others by the module after ``-m``."""
    return "ruff" if command[0] == RUFF else command[2]


@pytest.fixture
def gate_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A root with the two tools, an empty record of the ruff debt and its config; ruff and pytest are taken as installed."""
    (tmp_path / "tools").mkdir()
    for name in ("contract_check", "render_contract_docs"):
        (tmp_path / "tools" / f"{name}.py").write_text("", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "ruff_debt.json").write_text("{}", encoding="utf-8")
    (tmp_path / "ruff.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(ci_gate, "_ruff_command", lambda: [RUFF])
    return tmp_path


def _ruff_row(root: Path, name: str, code: str, row: int = 3) -> dict:
    return {"code": code, "filename": str(root / name), "location": {"row": row, "column": 1}, "message": "found"}


def _runner(calls: list, ruff_rows: list | None = None, statuses: dict | None = None):
    def run(command, **kwargs):
        calls.append((command, kwargs))
        if command[0] == RUFF:
            return subprocess.CompletedProcess(command, 1 if ruff_rows else 0, stdout=json.dumps(ruff_rows or []), stderr="")
        return subprocess.CompletedProcess(command, (statuses or {}).get(_name(command), 0))

    return run


def test_ci_gate_runs_the_required_checks_in_order(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))

    assert ci_gate.main(["--root", str(gate_root)]) == 0
    root = gate_root.resolve()
    assert [_name(command) for command, _ in calls] == ["tools.contract_check", "tools.render_contract_docs", "ruff", "pytest"]
    assert calls[0] == ([sys.executable, "-m", "tools.contract_check", "--root", str(root), "--full"],
                        {"cwd": root, "check": False, "timeout": ci_gate.CHECK_TIMEOUT_SECONDS})
    assert calls[3][1] == {"cwd": root, "check": False, "timeout": ci_gate.PYTEST_TIMEOUT_SECONDS}


def test_ci_gate_stops_after_the_first_failed_check(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls, statuses={"tools.render_contract_docs": 1}))

    assert ci_gate.main(["--root", str(gate_root)]) == 1
    assert [_name(command) for command, _ in calls] == ["tools.contract_check", "tools.render_contract_docs"]


def test_ci_gate_reports_a_missing_runner_as_not_runnable(gate_root: Path, monkeypatch, capsys) -> None:
    def run(command, **kwargs):
        raise OSError("runner unavailable")

    monkeypatch.setattr(ci_gate.subprocess, "run", run)

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    assert "NOT_RUNNABLE: runner unavailable" in capsys.readouterr().err


def test_ci_gate_reports_a_missing_required_tool_as_not_runnable(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ci_gate.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not run")))

    assert ci_gate.main(["--root", str(tmp_path)]) == 2
    assert "NOT_RUNNABLE: missing tools/contract_check.py" in capsys.readouterr().err


def test_ci_gate_reports_a_delivery_copy_without_tests_as_not_runnable(tmp_path: Path, monkeypatch, capsys) -> None:
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "contract_check.py").write_text("", encoding="utf-8")
    (tmp_path / "tools" / "render_contract_docs.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(ci_gate.subprocess, "run",
                        lambda command, **kwargs: subprocess.CompletedProcess(command, 0))

    assert ci_gate.main(["--root", str(tmp_path)]) == 2
    assert "NOT_RUNNABLE: missing tests" in capsys.readouterr().err


def test_the_tests_run_with_the_reasons_of_every_skip(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))
    ci_gate.main(["--root", str(gate_root)])

    assert calls[-1][0] == [sys.executable, "-m", "pytest", "-v", "-rs"]  # -v: after a cut the output says which test it stood on


def test_a_check_that_runs_too_long_is_not_runnable_and_named(gate_root: Path, monkeypatch, capsys) -> None:
    def run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(ci_gate.subprocess, "run", run)

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    assert f"NOT_RUNNABLE: tools.contract_check timed out after {ci_gate.CHECK_TIMEOUT_SECONDS} seconds" in capsys.readouterr().err


def test_the_tests_that_run_too_long_are_named_with_their_own_limit(gate_root: Path, monkeypatch, capsys) -> None:
    def run(command, **kwargs):
        if _name(command) == "pytest":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return _runner([])(command, **kwargs)

    monkeypatch.setattr(ci_gate.subprocess, "run", run)

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    assert f"NOT_RUNNABLE: pytest timed out after {ci_gate.PYTEST_TIMEOUT_SECONDS} seconds" in capsys.readouterr().err


def test_ruff_findings_equal_to_the_record_pass(gate_root: Path, monkeypatch) -> None:
    (gate_root / "tests" / "ruff_debt.json").write_text(json.dumps({"tools/a.py": {"BLE001": 2}}), encoding="utf-8")
    calls = []
    rows = [_ruff_row(gate_root.resolve(), "tools/a.py", "BLE001", 4), _ruff_row(gate_root.resolve(), "tools/a.py", "BLE001", 9)]
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls, rows))

    assert ci_gate.main(["--root", str(gate_root)]) == 0


def test_a_new_ruff_finding_over_the_record_fails_and_names_the_place(gate_root: Path, monkeypatch, capsys) -> None:
    rows = [_ruff_row(gate_root.resolve(), "tools/a.py", "F401", 7)]
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([], rows))

    assert ci_gate.main(["--root", str(gate_root)]) == 1
    error = capsys.readouterr().err
    assert "tools/a.py:7: F401" in error
    assert '# noqa: F401  # the reason' in error  # what to do about it: fix it, or say why it stays


def test_a_ruff_finding_less_than_the_record_asks_to_lower_the_number(gate_root: Path, monkeypatch, capsys) -> None:
    (gate_root / "tests" / "ruff_debt.json").write_text(json.dumps({"tools/a.py": {"F401": 3}}), encoding="utf-8")
    rows = [_ruff_row(gate_root.resolve(), "tools/a.py", "F401")]
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([], rows))

    assert ci_gate.main(["--root", str(gate_root)]) == 1
    assert 'tools/a.py F401: 3 -> 1' in capsys.readouterr().err


def test_without_ruff_the_gate_is_not_runnable_and_says_how_to_install_it(gate_root: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: None if name == "ruff" else object())
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    error = capsys.readouterr().err
    assert "NOT_RUNNABLE: ruff is not installed" in error and "it is in requirements-dev.txt (pinned with hashes)" in error and "--require-hashes" in error


def test_without_pytest_the_gate_is_not_runnable(gate_root: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: None if name == "pytest" else object())
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    assert "NOT_RUNNABLE: pytest is not installed" in capsys.readouterr().err


def test_a_ruff_that_stops_with_an_error_is_not_runnable(gate_root: Path, monkeypatch, capsys) -> None:
    def run(command, **kwargs):
        if command[0] == RUFF:
            return subprocess.CompletedProcess(command, 2, stdout="", stderr="ruff failed: bad config")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(ci_gate.subprocess, "run", run)

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    assert "NOT_RUNNABLE: ruff stopped: ruff failed: bad config" in capsys.readouterr().err


def test_ruff_runs_with_the_config_of_the_root_and_leaves_no_cache_in_it(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))
    ci_gate.main(["--root", str(gate_root)])

    command = next(command for command, _ in calls if command[0] == RUFF)
    assert "--no-cache" in command and command[command.index("--config") + 1] == str(gate_root.resolve() / "ruff.toml")


def test_the_pack_only_gate_has_limits_and_no_ruff(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)) or subprocess.CompletedProcess(command, 0))

    assert ci_gate.main(["--root", str(gate_root), "--pack-only"]) == 0
    assert all(kwargs["timeout"] == ci_gate.CHECK_TIMEOUT_SECONDS for _command, kwargs in calls) and not any("ruff" in command for command, _ in calls)


_real_ruff_command = ci_gate._ruff_command  # the fixture replaces the attribute of the module; this name keeps the real one


def test_ruff_runs_as_its_own_file_so_that_a_cut_leaves_no_child_holding_the_pipe() -> None:
    command = _real_ruff_command()  # pip puts it in the scripts folder of the interpreter, where the gate looks first
    assert len(command) == 1 and Path(command[0]).is_file()


def test_ruff_that_is_not_in_the_scripts_folders_is_run_as_a_module(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ci_gate.sysconfig, "get_path", lambda name, scheme=None: str(tmp_path))
    assert _real_ruff_command() == [sys.executable, "-m", "ruff"]


def test_ruff_that_runs_too_long_is_named_with_the_limit_of_a_check(gate_root: Path, monkeypatch, capsys) -> None:
    def run(command, **kwargs):
        if _name(command) == "ruff":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return _runner([])(command, **kwargs)

    monkeypatch.setattr(ci_gate.subprocess, "run", run)

    assert ci_gate.main(["--root", str(gate_root)]) == 2
    assert f"NOT_RUNNABLE: ruff timed out after {ci_gate.CHECK_TIMEOUT_SECONDS} seconds" in capsys.readouterr().err


def test_the_limits_are_the_two_numbers_of_the_decision() -> None:
    assert (ci_gate.CHECK_TIMEOUT_SECONDS, ci_gate.PYTEST_PARALLEL_TIMEOUT_SECONDS, ci_gate.PYTEST_TIMEOUT_SECONDS) == (900, 9000, 14400)


def test_jobs_run_the_tests_in_worker_processes_with_the_limit_of_a_parallel_run(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))

    assert ci_gate.main(["--root", str(gate_root), "--jobs", "4"]) == 0
    command, kwargs = calls[-1]
    assert command == [sys.executable, "-m", "pytest", "-v", "-rs", "-n", "4", "--dist", "worksteal"]
    assert kwargs["timeout"] == ci_gate.PYTEST_PARALLEL_TIMEOUT_SECONDS


def test_the_tests_in_one_process_have_the_longer_limit(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))

    ci_gate.main(["--root", str(gate_root)])
    assert "-n" not in calls[-1][0] and calls[-1][1]["timeout"] == ci_gate.PYTEST_TIMEOUT_SECONDS


def test_one_worker_is_not_a_parallel_run_and_keeps_the_longer_limit(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))

    ci_gate.main(["--root", str(gate_root), "--jobs", "1"])
    assert calls[-1][0][-4:-2] == ["-n", "1"] and calls[-1][1]["timeout"] == ci_gate.PYTEST_TIMEOUT_SECONDS


def test_jobs_without_xdist_is_not_runnable_and_names_the_file_that_installs_it(gate_root: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: None if name == "xdist" else object())
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    assert ci_gate.main(["--root", str(gate_root), "--jobs", "4"]) == 2
    error = capsys.readouterr().err
    assert "NOT_RUNNABLE: xdist is not installed" in error and "it is in requirements-dev.txt and .github/requirements-ci.txt" in error


def test_the_tests_in_one_process_do_not_need_xdist(gate_root: Path, monkeypatch) -> None:
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: None if name == "xdist" else object())
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    assert ci_gate.main(["--root", str(gate_root)]) == 0


def test_a_negative_number_of_jobs_is_refused(gate_root: Path, monkeypatch) -> None:
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    with pytest.raises(SystemExit) as stop:
        ci_gate.main(["--root", str(gate_root), "--jobs", "-2"])
    assert stop.value.code == 2


def test_ruff_only_runs_the_one_check_and_nothing_else(gate_root: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner(calls))

    assert ci_gate.main(["--root", str(gate_root), "--ruff-only"]) == 0
    assert [_name(command) for command, _ in calls] == ["ruff"]


def test_ruff_only_answers_with_the_code_of_the_check(gate_root: Path, monkeypatch, capsys) -> None:
    rows = [_ruff_row(gate_root.resolve(), "tools/a.py", "F401", 7)]
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([], rows))

    assert ci_gate.main(["--root", str(gate_root), "--ruff-only"]) == 1
    assert "RUFF_DEBT_GREW: tools/a.py F401" in capsys.readouterr().err


def test_ruff_only_without_ruff_is_not_runnable(gate_root: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: None if name == "ruff" else object())
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    assert ci_gate.main(["--root", str(gate_root), "--ruff-only"]) == 2
    assert "NOT_RUNNABLE: ruff is not installed" in capsys.readouterr().err


def test_ruff_only_does_not_need_the_tools_of_the_pack_checks(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "ruff_debt.json").write_text("{}", encoding="utf-8")
    (tmp_path / "ruff.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(ci_gate.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(ci_gate, "_ruff_command", lambda: [RUFF])
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    assert ci_gate.main(["--root", str(tmp_path), "--ruff-only"]) == 0


@pytest.mark.parametrize("other", [["--pack-only"], ["--jobs", "4"]])
def test_ruff_only_is_refused_beside_a_flag_that_changes_the_checks(gate_root: Path, monkeypatch, other: list[str]) -> None:
    monkeypatch.setattr(ci_gate.subprocess, "run", _runner([]))

    with pytest.raises(SystemExit) as stop:
        ci_gate.main(["--root", str(gate_root), "--ruff-only", *other])
    assert stop.value.code == 2
