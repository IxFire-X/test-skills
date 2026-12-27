"""«Продолжай» (v0.11, В14 step 3): which run of a project is unfinished, and what the person is asked where the code cannot choose.

``status`` with no ``--run`` (``run_pipeline``) takes the runs from here and reads each with its own ``status``.  Reading only.  A new run is never the next
command: the scan of the request of the last run is offered under ``after_yes``, and only its document and mode are what the person reads before the yes."""
from __future__ import annotations

from datetime import datetime
import re
import statistics
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Sequence

from tools.case_projections import visible
from tools.names import shown
from tools.cases_import import hide_text
from tools.clock import parse_z
from tools.command_text import HostStop
from tools.doc_sections import is_answers_file
from tools import run_lock
from tools.execution_gate import LOCAL_PILOT
from tools.fixes import CONTINUE_NOTHING, CONTINUE_OFFER, CONTINUE_SEVERAL, CONTINUE_UNREADABLE, MODE_WORDS
from tools.names import PROFILE_CASES_ONLY
from tools.run_journal import derive_state, is_checked, look_aside
from tools.run_lock import JournalRefusal
from tools.run_store import read_run, run_roots
from tools.stages import working_seconds

RUNS_SHOWN, DOCS_SHOWN, NAME_CHARS = 5, 3, 120
USUAL_OF, LOOKED_AT = 5, 20
_ONE_RUN = ("accept_self_review", "no_pause", "pause", "complement")  # the consent and the choices of that run, and what only its source gives: never carried into an offer


class Run(NamedTuple):
    root: Path
    started: str  # the time of the first event of the journal, "" without one
    request: Mapping[str, Any]
    full: bool  # of the profile with the automation: a delivery of cases only does not answer for it
    unfinished: bool  # its context is selected, its attempt is not closed, it is not left nor a closed check
    closed: bool  # its attempt is closed (a left run is neither: nothing of it is left to do)


def found(project: Path) -> tuple[list[Run], list[str]]:
    """``(the runs that read, newest first; the ids of those that do not)``."""
    runs: list[Run] = []
    unreadable: list[str] = []
    for root in run_roots(project):
        if len(root.name) != 32 or root.name.strip("0123456789abcdef"):  # not the name of a run
            continue
        try:
            with run_lock.for_one_read(project, root.resolve()):  # for this look only: the run that is answered for is read again by its own status
                manifest = read_run(root)["manifest"]
                state = derive_state(root)
                left = left_mark(root) is not None
            request = manifest.get("scan_request")
            attempt = state["attempts"][-1] if state["attempts"] else None
            closed = not left and attempt is not None and attempt.get("state") == "TERMINAL"
            unfinished = (not left and not closed and attempt is not None
                          and any(event["event_type"] == "CONTEXT_SELECTED" and event.get("attempt_id") == attempt["attempt_id"] for event in state["events"])
                          and not is_checked(state["events"], str(attempt["attempt_id"])))
            started = str(state["events"][0].get("observed_at") or "") if state["events"] else ""
        except (OSError, KeyError, TypeError, ValueError, IndexError) as error:
            refuse_busy(error)
            unreadable.append(root.name)
            continue
        runs.append(Run(root, started, request if isinstance(request, Mapping) else {}, manifest.get("policy_profile") == LOCAL_PILOT, unfinished, closed))
    return sorted(runs, key=lambda run: run.started, reverse=True), unreadable


def usual_minutes(project: Path, full: bool, skip: str) -> int | None:
    """How long a run of this mode takes here: the median working time of the newest ``USUAL_OF`` runs that reached their end, among the newest ``LOOKED_AT`` folders, in whole
    minutes; None where there is none of a minute.  ``skip``: the run that is answered for.  A look for a hint: a busy run is passed by, not waited for."""
    times: list[float] = []
    for root in sorted(run_roots(project), key=made_at, reverse=True)[:LOOKED_AT]:
        if root.name != skip and (timed := _timed(project, root)) is not None and timed[0] == full:
            times.append(timed[1])
            if len(times) == USUAL_OF:
                break
    return round(statistics.median(times) / 60) or None if times else None


def made_at(root: Path) -> float:
    """When the run was made, by its manifest — written once, at the scan."""
    try:
        return (root / "run-manifest.json").lstat().st_mtime
    except OSError:
        return 0.0


def _timed(project: Path, root: Path) -> tuple[bool, float] | None:
    """``(with the automation, working seconds)`` of a run that reached its end; None for any other, a check, a «дополни набор», a test of one defect and one that does not read
    or is busy."""
    if len(root.name) != 32 or root.name.strip("0123456789abcdef"):
        return None
    try:
        with run_lock.for_one_read(project, root.resolve(), wait=0):
            manifest = read_run(root)["manifest"]
            events = derive_state(root)["events"]
        request = manifest.get("scan_request") or {}
        full = manifest.get("policy_profile") == LOCAL_PILOT
        seconds = None if any(request.get(key) for key in ("check", "complement", "defect")) else _worked(events, full)  # short runs of another kind
    except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError):  # a hint is never a reason to refuse an answer
        return None
    return None if seconds is None else (full, seconds)


def _worked(events: Sequence[Mapping[str, Any]], full: bool) -> float | None:
    """The working time of a closed run that got to the review of its cases — with the automation, to the start of its tests — from its first event to the close, breaks over
    an hour out; None for a run that is open or was ended before that."""
    closed = [at for at, event in enumerate(events) if event["event_type"] == "ATTEMPT_TERMINAL"]
    reached = any(event["event_type"] == "EXECUTION_STARTED" if full else
                  event["event_type"] == "MODEL_RESPONSE_RECEIVED" and str(event.get("stage_instance_id")).startswith("tc-reviewer:") for event in events)
    if not closed or not reached:
        return None
    return working_seconds([parse_z(str(event["observed_at"])).timestamp() for event in events[:closed[-1] + 1]])


def closed_cases(project: Path) -> list[str]:
    """The ids of the closed runs of cases only that are no check, newest first — where ``select`` and ``scan --complement`` given no run look for the last one."""
    with look_aside():  # a copied project reads: what a command refuses of such a run, it says itself
        runs, _unreadable = found(project)
    return [run.root.name for run in runs if run.closed and not run.full and not run.request.get("check")]


def answered(run: Run, runs: list[Run]) -> bool:
    """Whether a later run of the same module took the documents of *run* and the file of answers beside them: the questions *run* stopped at were answered there."""
    mine = set(map(str, run.request.get("docs") or []))
    return any(later.started > run.started and later.request.get("module") == run.request.get("module") and mine < (docs := set(map(str, later.request.get("docs") or [])))
               and all(is_answers_file(doc) for doc in docs - mine) for later in runs)


def sections_beside(project: Path, manifest: Mapping[str, Any]) -> bool:
    """Whether another closed run of cases was led for another section (``path#heading``) of a document the run of *manifest* was led for by a section.  The other runs are
    looked at only where it was; one that another command works with now is no reason to refuse the end of this run: nothing is said of it."""
    mine = [str(doc) for doc in (manifest.get("scan_request") or {}).get("docs") or [] if "#" in str(doc)]
    if not mine:
        return False
    try:
        with look_aside():  # as ``closed_cases``
            others = [run for run in found(project)[0] if run.closed and not run.request.get("check") and run.root.name != manifest.get("run_id")]
    except JournalRefusal:
        return False
    documents = {doc.partition("#")[0] for doc in mine}
    return any("#" in doc and doc not in mine and doc.partition("#")[0] in documents for run in others for doc in map(str, run.request.get("docs") or []))


def refuse_busy(error: BaseException) -> None:
    """A run another command works with is not a broken one: its refusal goes out, the person repeats in a few seconds."""
    if isinstance(error, JournalRefusal) and error.code == "CONCURRENT_WRITER":
        raise error


def shown_name(name: object) -> str:
    """The name of a document as the person reads it: hidden signs out, then passwords hidden, then one line, cut — in that order, so a sign inside a password hides nothing."""
    return shown(hide_text(visible(str(name))), NAME_CHARS)


def _documents(request: Mapping[str, Any]) -> list[str]:
    docs = request.get("docs")  # a run folder may come with somebody's repository: a request of another shape names nothing
    return [shown_name(name) for name in [*(docs if isinstance(docs, list) else []), *(request[key] for key in ("cases", "defect") if request.get(key))]]


def _mode(request: Mapping[str, Any]) -> str:
    if request.get("check"):
        return MODE_WORDS["check"]
    return MODE_WORDS["cases" if request.get("profile") == PROFILE_CASES_ONLY else "autotests"]


def _named(documents: Sequence[str]) -> str:
    more = len(documents) - DOCS_SHOWN
    return ", ".join(documents[:DOCS_SHOWN]) + (f" и ещё {more}" if more > 0 else "")


def _when(started: str) -> str:
    try:
        return datetime.fromisoformat(started.replace("Z", "+00:00")).astimezone().strftime("%d.%m %H:%M")
    except ValueError:
        return ""


def _asked(ask: str, **more: Any) -> dict[str, Any]:
    return {"status": "ok", "stage": "status", "waiting_for": "human", "next": {"verb": None, "stage": None}, "ask": ask, **more}


def several(runs: Sequence[Run], commands: Sequence[str]) -> dict[str, Any]:
    """Several unfinished runs: named by date, mode and documents, each with its ``status``; the person chooses."""
    rows = [{"run_id": run.root.name, "started": _when(run.started), "mode": _mode(run.request), "docs": _documents(run.request)[:DOCS_SHOWN], "command": command}
            for run, command in zip(runs, commands)]
    return _asked(CONTINUE_SEVERAL, runs=rows)


def offered(runs: Sequence[Run]) -> Mapping[str, Any] | None:
    """The request a new run is offered with: of the newest run that is no check, without the choices of that run."""
    for run in runs:
        if run.request and not run.request.get("check"):
            return {key: value for key, value in run.request.items() if key not in _ONE_RUN}
    return None


def no_open(request: Mapping[str, Any] | None, command: str | None) -> dict[str, Any]:
    """No unfinished run: the new scan by the same documents is offered, after the yes; with nothing to offer the document is asked for."""
    if request is None or command is None or not (documents := _documents(request)):
        return _asked(CONTINUE_NOTHING)
    return _asked(CONTINUE_OFFER.format(docs=_named(documents), mode=_mode(request)), after_yes=command)


def with_unreadable(answer: Mapping[str, Any], unreadable: Sequence[str]) -> dict[str, Any]:
    if not unreadable:
        return dict(answer)
    return {**answer, "warnings": [*(answer.get("warnings") or []), CONTINUE_UNREADABLE.format(ids=", ".join(unreadable[:RUNS_SHOWN]))]}


def _left_mark(root: Path) -> str | None:
    """Why the scan skips this run — only when the mark names the run's last attempt (read confined)."""
    from tools.model_records import left_attempt

    try:
        return "оставлен до ревью кейсов (finish --abandon LEFT_BEFORE_REVIEW)" if left_attempt(root) else None
    except (OSError, ValueError):
        return None


def _moved_project_note(project: Path, root: Path) -> dict[str, Any] | None:
    """``None`` when the run was made at ``project``; else what to tell about the moved project (code, paths, fix)."""
    from tools.run_store import run_project_move

    move = run_project_move(project, root)
    if move is None:
        return None
    where = f"прогон создан в {move['recorded']}, сейчас проект в {move['current']}"
    if move["same_structure"]:
        fix = (f"проект перенесён: {where}. status и report работают и здесь (сверка файлов с baseline открытой попытки здесь не делается); "
               "finish, materialize и ingest — только там, где создан прогон, а здесь — новый scan")
    else:
        shown = ", ".join(move["missing"][:5]) + (" и др." if len(move["missing"]) > 5 else "")
        fix = (f"проект перенесён: {where}, но состав файлов другой (нет: {shown or 'опись прогона не читается'}). "
               "Откройте папку, где создан прогон, или начните новый scan здесь")
    return {"code": "PROJECT_MOVED", "recorded": move["recorded"], "current": move["current"],
            "same_structure": move["same_structure"], "fix": fix}


def _read_run_coordinate(project: Path, run_id: str, *, allow_moved: bool = False) -> tuple[Path, Mapping[str, Any], Mapping[str, Any]]:
    from tools.run_journal import derive_state
    from tools.run_store import read_run  # the owner, taken where it is read

    project = Path(project).resolve()
    if not isinstance(run_id, str) or re.fullmatch(r"[0-9a-f]{32}", run_id) is None:
        raise HostStop("EXECUTION_COORDINATES", "run must be one exact durable run ID")
    expected_parent = (project / ".pilot-runs").resolve()
    root = expected_parent / run_id
    try:
        run = read_run(root)
        state = derive_state(root)
    except JournalRefusal:  # a busy run or a damaged journal says so; it is no wrong coordinate
        raise
    except (OSError, ValueError, KeyError) as error:
        note = _moved_project_note(project, root)  # the run is there, but the project is not where it was made
        raise HostStop("EXECUTION_COORDINATES", "pilot run root is unreadable or outside this project",
                       note["fix"] if note else None, "run-record" if not note and root.is_dir() else "") from error
    manifest = run.get("manifest")
    if (
        root.parent != expected_parent
        or not isinstance(manifest, Mapping)
        or (manifest.get("project") != str(project) and not allow_moved)
        or run_id != manifest.get("run_id")
        or root.name != run_id
        or not isinstance(state, Mapping)
    ):
        raise HostStop("EXECUTION_COORDINATES", "run ID and project must agree")
    return root, run, state


# Public names: the same objects under names without an underscore.
left_mark = _left_mark
moved_project_note = _moved_project_note
read_run_coordinate = _read_run_coordinate
