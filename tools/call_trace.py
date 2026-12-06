"""The calls of a run, for the campaign: with ``TRASSA_TRACE=1`` each command of the package the agent runs leaves one line in
``<project>/.pilot-runs/.trace/<run_id>.jsonl`` — its name, stage, return code, time and how many inventories it built, journals it read
whole and walks of the pack it made — and ``report.json`` sums them under ``calls``.  Without the flag nothing runs and nothing is written:
the commands are byte for byte as before.  The file is outside the folder of the run (the journal and the receipts are not touched); a line
holds ids, codes and numbers only — no path, text or message.  The trace is a measure, never a refusal: a line that cannot be written is
skipped.  A line is added by a read and an atomic rewrite of the file, not an append: two commands of one run at once may lose one line —
enough for the measure of a campaign (the commands of a run take its lock one at a time anyway).  The three counters wrap functions of their modules for the life of the command (``COUNTED``), so those modules carry no line of it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

FLAG = "TRASSA_TRACE"
COUNTED = (("inventory", "project_inventory", "_build_inventory"), ("journal_full", "run_journal", "_events_full"), ("scan_disk", "pack_registry", "scan_disk"))
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")  # a stage id as json_cli reads it: any other text of --stage is not kept
_COUNTS: dict[str, int] = {}
_SCANNED: list[str] = []  # the run a scan made: it is in no argument (run_pipeline notes it)
_JOURNALS: set[str] = set()  # the journals one command read whole: the number is kept, never the path
_ANSWER: dict[str, Any] = {}  # the digest of the answer and whether it named the next command: never its text


def on() -> bool:
    return os.environ.get(FLAG) == "1"


def note_run(run_id: Any) -> None:
    """The run ``scan`` made or took: the command names it only in its answer."""
    if on() and run_id:
        _SCANNED[:] = [str(run_id)]


def note_answer(payload: Any) -> None:
    """The answer a command prints: its 12-sign digest and whether it names the next command (``next_command`` or ``next``)."""
    if on():
        from tools.digests import json_digest

        body = payload.get("result", payload) if isinstance(payload, dict) else None
        with contextlib.suppress(Exception):  # the measure never fails the command
            _ANSWER.update(answer=json_digest(body)[7:19], next_given=isinstance(body, dict) and bool(body.get("next_command") or body.get("next")))


def _seq(project: Path | None, run_id: str | None) -> int | None:
    """The lines of the journal of the run (the length ``seq`` counts), read as bytes and never checked; None when there is no journal."""
    from tools.confined_output import read_confined_bytes

    if project is None or run_id is None or not _RUN_ID.fullmatch(run_id):
        return None
    root = project / ".pilot-runs" / run_id
    with contextlib.suppress(Exception):
        data = read_confined_bytes(project, root, root / "events.jsonl")
        return None if data is None else data.count(b"\n")
    return None


def _counting(name: str, function: Callable[..., Any]) -> Callable[..., Any]:
    def counted(*args: Any, **kwargs: Any) -> Any:
        _COUNTS[name] = _COUNTS.get(name, 0) + 1
        if name == "journal_full" and len(args) > 1:
            _JOURNALS.add(str(args[1]))
        return function(*args, **kwargs)
    counted.__counted__ = True  # type: ignore[attr-defined]
    return counted


def _count_calls() -> None:
    # named here: importlib is the gate's alone (test_exec_split)
    from tools import pack_registry, project_inventory, run_journal

    owners = {"project_inventory": project_inventory, "run_journal": run_journal, "pack_registry": pack_registry}
    for name, module, attribute in COUNTED:
        owner = owners[module]
        if not getattr(getattr(owner, attribute), "__counted__", False):
            setattr(owner, attribute, _counting(name, getattr(owner, attribute)))


def _value(argv: list[str], flag: str) -> str | None:
    for index, item in enumerate(argv):
        if item == flag and index + 1 < len(argv):
            return argv[index + 1]
        if item.startswith(flag + "="):
            return item.split("=", 1)[1]
    return None


def _where(argv: list[str]) -> tuple[Path | None, str | None]:
    """The project and the run a command names: ``--run-root <project>/.pilot-runs/<run>``, or ``--project`` with ``--run`` (or the run a scan noted).
    The values are the raw arguments, also of a command the parser refused: a share or a device is judged by its text, as the parser does,
    and gives no place — nothing resolves or opens it."""
    from tools.output_guard import local_path_text

    run_root, project = _value(argv, "--run-root"), _value(argv, "--project")
    if not all(local_path_text(value) for value in (run_root, project) if value):
        return None, None
    if run_root:
        root = Path(run_root).resolve()
        return root.parents[1], root.name
    return (Path(project).resolve() if project else None), (_value(argv, "--run") or (_SCANNED[0] if _SCANNED else None))


def _name(module: str, argv: list[str]) -> str:
    command = argv[0] if argv and not argv[0].startswith("-") else None
    return " ".join([module, *([command] if command else []), *(["--dry-run"] if "--dry-run" in argv else [])])


def _write(module: str, argv: list[str], code: int, ms: int, seq_before: int | None) -> None:
    from tools.clock import utc_now_z
    from tools.confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes

    project, run_id = _where(argv)
    if project is None or run_id is None or not _RUN_ID.fullmatch(run_id):
        return
    row = {"command": _name(module, argv), "stage": stage if (stage := _value(argv, "--stage")) and _LABEL.fullmatch(stage) else None, "dry_run": "--dry-run" in argv, "rc": code, "ms": ms,
           **{name: _COUNTS.get(name, 0) for name, _module, _attribute in COUNTED}, "seq_before": seq_before, "seq_after": _seq(project, run_id),
           "answer": _ANSWER.get("answer"), "next_given": _ANSWER.get("next_given"), "journals": len(_JOURNALS), "at": utc_now_z()}
    confined, target = project / ".pilot-runs", project / ".pilot-runs" / ".trace" / f"{run_id}.jsonl"
    old = read_confined_bytes(project, confined, target) or b""
    atomic_write_confined_bytes_at_root(project, confined, target, old + json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n")


def run(module: str, main: Callable[[], int]) -> int:
    """``main`` of a command of ``module``; with the flag, timed and counted, and its line written after it."""
    if not on():
        return main()
    argv = sys.argv[1:]
    _count_calls()
    _COUNTS.clear()
    _JOURNALS.clear()
    _ANSWER.clear()
    before = None
    with contextlib.suppress(Exception):  # the measure never fails the command
        before = _seq(*_where(argv))
    start = time.perf_counter()
    try:
        code = main()
    except SystemExit as stop:
        code = 0 if stop.code is None else stop.code if isinstance(stop.code, int) else 1  # as Python exits: None is success, a message is 1
    with contextlib.suppress(Exception):  # the trace is a measure: a line that cannot be written (a link in its place, a full disk) is skipped
        _write(module, argv, int(code or 0), round((time.perf_counter() - start) * 1000), before)
    return code


def summary(project: Path, run_id: str) -> dict[str, Any] | None:
    """``calls`` of ``report.json``: per command its count and time, the totals of the counters and ``idle_status`` — a ``status`` right
    after a ``submit`` (not a dry run), the turn the answer of ``submit`` could have given; None without a trace of the run."""
    from tools.confined_output import read_confined_bytes

    project = Path(project).resolve()
    try:
        data = read_confined_bytes(project, project / ".pilot-runs", project / ".pilot-runs" / ".trace" / f"{run_id}.jsonl")
        rows = [json.loads(line) for line in (data or b"").decode("utf-8").splitlines() if line.strip()]
    except Exception:  # noqa: BLE001 - an unreadable trace gives no summary, never a failed report
        return None
    if not rows:
        return None
    try:  # a line that is no row of the trace gives no summary either
        commands: dict[str, dict[str, int]] = {}
        for row in rows:
            seen = commands.setdefault(str(row.get("command")), {"count": 0, "ms": 0})
            seen["count"] += 1
            seen["ms"] += int(row.get("ms") or 0)
        idle = sum(1 for before, row in pairwise(rows) if str(before.get("command")).endswith("api submit") and str(row.get("command")).endswith(" status"))
        return {"commands": commands, **{name: sum(int(row.get(name) or 0) for row in rows) for name, _module, _attribute in COUNTED}, "idle_status": idle}
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
