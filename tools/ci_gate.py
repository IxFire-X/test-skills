#!/usr/bin/env python3
"""Run the deterministic local integrity gate (development tool: no delivery carries it).

Without flags it is the gate of the repository: the contract check, the rendered documents, ruff and the package tests (with the reason of
every skip).  Ruff runs the narrow set of ``ruff.toml`` — rules that name a defect, not a style; the debt that is still there is recorded per
file and rule in ``tests/ruff_debt.json`` and may only fall: more than recorded fails, fewer asks to lower the number.
``--jobs N`` runs the tests in N worker processes (pytest-xdist, installed from ``.github/requirements-ci.txt``): the job of the CI uses it
because one process took close to three hours on Windows.  ``--ruff-only`` runs the ruff check and nothing else, so that a script that wants
only that check calls this one and does not keep a copy of it.
``--pack-only`` is the gate of development for a *pack* — a delivery folder or a ``git archive`` — without pytest and ruff: the same three
checks plus ``doctor``, run with the tools of this repository against the files of ``--root``.

Exit codes: 0 — every check passed; 1 — a check failed; 2 — the gate could not run (a file, ruff or pytest is missing, a child could not
start or ran longer than its limit).
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import NamedTuple, Sequence

from tools.json_cli import JsonArgumentParser

REPOSITORY = Path(__file__).resolve().parents[1]
CHECK_TIMEOUT_SECONDS = 900  # one contract check, the rendering, the manifest, the doctor, ruff
PYTEST_PARALLEL_TIMEOUT_SECONDS = 9000  # the tests in worker processes (--jobs of two or more): under the 180 minutes of the CI job
PYTEST_TIMEOUT_SECONDS = 14400  # the tests in one process: a legal run of the CI took 163 and 176 minutes on Windows
DEBT_RECORD = "tests/ruff_debt.json"
# No tool carries a command that installs a package (``tests/test_sec1.py``): the message names the files that hold the pinned packages
INSTALL = "requirements-dev.txt"
INSTALL_PARALLEL = "requirements-dev.txt and .github/requirements-ci.txt"


class Check(NamedTuple):
    name: str  # what a message names
    path: str | None  # the file or the folder it needs
    module: str | None  # the module it needs
    timeout: int  # seconds
    command: list[str]  # empty for ruff: it is built when it runs
    install: str = INSTALL


def _ruff_command() -> list[str]:
    """Ruff as a file of its own: where pip puts it (the scripts folder of this interpreter, then of the user).  ``python -m ruff`` starts that
    file as a child on Windows, and a child that outlives the parent a cut has killed keeps the pipe of the output open: the run that was cut would
    wait for ruff to finish.  Ruff as the process we start is the one a cut ends.  Not found there — ``python -m ruff``, as before.  No tool
    imports a third-party package (``tests/test_schema_engine.py``), so ruff is looked for in the file system, not asked."""
    name = "ruff" + (sysconfig.get_config_var("EXE") or "")
    for scheme in (sysconfig.get_default_scheme(), sysconfig.get_preferred_scheme("user")):
        path = Path(sysconfig.get_path("scripts", scheme)) / name
        if path.is_file():
            return [str(path)]
    return [sys.executable, "-m", "ruff"]


def _checks(root: Path, pack_only: bool, jobs: int = 0, ruff_only: bool = False) -> tuple[Check, ...]:
    ruff = Check("ruff", "tests", "ruff", CHECK_TIMEOUT_SECONDS, [])
    if ruff_only:
        return (ruff,)
    modules = (
        ("tools/contract_check.py", ["-m", "tools.contract_check", "--root", str(root), "--full"]),
        ("tools/render_contract_docs.py", ["-m", "tools.render_contract_docs", "--root", str(root), "--check"]),
        ("tools/release_manifest.py", ["-m", "tools.release_manifest", "--root", str(root), "--check"]),
        ("tools/doctor.py", ["-m", "tools.doctor", "--root", str(root)]),
    )
    if pack_only:
        return tuple(Check(f"tools.{path[6:-3]}", path, None, CHECK_TIMEOUT_SECONDS, [sys.executable, *arguments]) for path, arguments in modules)
    workers = ["-n", str(jobs), "--dist", "worksteal"] if jobs else []
    pytest = Check("pytest", "tests", "xdist" if jobs else "pytest", PYTEST_PARALLEL_TIMEOUT_SECONDS if jobs > 1 else PYTEST_TIMEOUT_SECONDS,
                   [sys.executable, "-m", "pytest", "-v", "-rs", *workers], INSTALL_PARALLEL if jobs else INSTALL)
    return (*(Check(f"tools.{path[6:-3]}", path, None, CHECK_TIMEOUT_SECONDS, [sys.executable, *arguments]) for path, arguments in modules[:2]), ruff, pytest)


def _relative(name: str, root: Path) -> str:
    try:
        return Path(name).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return name


def _ruff(root: Path, timeout: int) -> int:
    """Run ruff and compare its findings, per file and rule, with the record of the debt: more fails, fewer asks to lower the record."""
    command = [*_ruff_command(), "check", "--no-cache", "--config", str(root / "ruff.toml"), "--output-format", "json", "tools", "tests"]
    done = subprocess.run(command, cwd=root, check=False, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    if done.returncode not in (0, 1):
        print(f"NOT_RUNNABLE: ruff stopped: {(done.stderr or done.stdout or '').strip()[:400]}", file=sys.stderr)
        return 2
    try:
        rows = json.loads(done.stdout or "[]")
        record = json.loads((root / DEBT_RECORD).read_text(encoding="utf-8"))
        known = {(name, code): int(count) for name, codes in record.items() for code, count in codes.items()}
        found: dict[tuple[str, str], list[int]] = {}
        for row in rows:
            found.setdefault((_relative(row["filename"], root), row["code"]), []).append(row["location"]["row"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"NOT_RUNNABLE: the answer of ruff or {DEBT_RECORD} cannot be read: {error}", file=sys.stderr)
        return 2
    failed = False
    for (name, code), places in sorted(found.items()):
        if len(places) > known.get((name, code), 0):
            failed = True
            print(f"RUFF_DEBT_GREW: {name} {code}: {known.get((name, code), 0)} -> {len(places)} (more than {DEBT_RECORD} allows); "
                  f'fix it, or write "# noqa: {code}  # the reason" on its line', file=sys.stderr)
            print("".join(f"  {name}:{row}: {code}\n" for row in places), end="", file=sys.stderr)
    for (name, code), was in sorted(known.items()):
        now = len(found.get((name, code), ()))
        if now < was:
            failed = True
            print(f"RUFF_DEBT_FELL: lower {DEBT_RECORD}: {name} {code}: {was} -> {now}", file=sys.stderr)
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="Portable pack root")
    parser.add_argument("--pack-only", action="store_true", help="Check a pack (delivery or git archive) with this repository's tools; no pytest")
    parser.add_argument("--jobs", type=int, default=0, help="Pytest worker processes (pytest-xdist); 0 runs the tests in one process")
    parser.add_argument("--ruff-only", action="store_true", help="Run the ruff check and nothing else")
    args = parser.parse_args(argv)
    if args.jobs < 0:
        parser.error("--jobs cannot be negative")
    if args.ruff_only and (args.pack_only or args.jobs):
        parser.error("--ruff-only runs the ruff check and nothing else: it takes neither --pack-only nor --jobs")
    root = Path(args.root).resolve()
    # the tools run from this repository (a pack of cases has no ci_gate and no contract_check); --root is only data
    cwd = REPOSITORY if args.pack_only else root
    for check in _checks(root, args.pack_only, args.jobs, args.ruff_only):
        if check.path and not (cwd / check.path).exists():
            print(f"NOT_RUNNABLE: missing {check.path}", file=sys.stderr)
            return 2
        # ``python -m <missing module>`` exits 1, which would read as a failed check
        if check.module and importlib.util.find_spec(check.module) is None:
            print(f"NOT_RUNNABLE: {check.module} is not installed for {sys.executable}; it is in {check.install} (pinned with hashes): install them with the pip of this python and --require-hashes", file=sys.stderr)
            return 2
        try:
            code = _ruff(root, check.timeout) if check.module == "ruff" else subprocess.run(check.command, cwd=cwd, check=False, timeout=check.timeout).returncode
        except subprocess.TimeoutExpired:
            print(f"NOT_RUNNABLE: {check.name} timed out after {check.timeout} seconds", file=sys.stderr)
            return 2
        except OSError as error:
            print(f"NOT_RUNNABLE: {error}", file=sys.stderr)
            return 2
        if code:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
