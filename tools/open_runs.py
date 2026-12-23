"""«Продолжай» (v0.11, В14 step 3): which run of a project is unfinished, and what the person is asked where the code cannot choose.

``status`` with no ``--run`` (``run_pipeline``) takes the runs from here and reads each with its own ``status``.  Reading only.  A new run is never the next
command: the scan of the request of the last run is offered under ``after_yes``, and only its document and mode are what the person reads before the yes."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Sequence

from tools.case_projections import visible
from tools.case_selection import shown
from tools.cases_import import hide_text
from tools import run_lock
from tools.execution_gate import LOCAL_PILOT
from tools.fixes import CONTINUE_NOTHING, CONTINUE_OFFER, CONTINUE_SEVERAL, CONTINUE_UNREADABLE, MODE_WORDS
from tools.names import PROFILE_CASES_ONLY
from tools.run_journal import derive_state, is_checked
from tools.run_lock import JournalRefusal
from tools.run_store import read_run, run_roots

RUNS_SHOWN, DOCS_SHOWN, NAME_CHARS = 5, 3, 120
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
    from tools.run_scan import left_mark  # up the layers: the mark of a run left before the review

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
