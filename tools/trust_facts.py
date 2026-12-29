"""The facts ``set_trust`` judges an accepted set by, read from the journal and the records of the run once, for the report, ``status`` and ``finish``.

Reads, never writes; the words are ``set_trust``'s.  Stands above the readers of the records and below the report and the export, so that both take it at the top."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from tools import complement
from tools.fixes import fix_for
from tools.names import VERDICT_ACCEPTED
from tools.openspec_scope import SCOPE_HEADS
from tools.run_facts import unread_record
from tools.run_store import project_of

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")


def openspec_scope_lines(warnings: Iterable[Any]) -> list[str]:
    """The lines of the scope of a run of the change only among the marker warnings, in the order of their heads (scope, neighbours,
    incomplete, each not applied)."""
    found = [str(line) for line in warnings if str(line).startswith(SCOPE_HEADS)]
    return sorted(found, key=lambda line: next(index for index, head in enumerate(SCOPE_HEADS) if line.startswith(head)))


def _identifier(value: Any) -> str | None:
    """A command, code, stage or batch name; anything else (a path, a message) is dropped — the report never copies text."""
    return value if isinstance(value, str) and _IDENTIFIER.fullmatch(value) else None


def _plain_path(value: Any) -> str | None:
    """The path of a file of the project as the inventory has it; one with a control character (a line break in a file name) is dropped."""
    return value if isinstance(value, str) and re.fullmatch(r"[^\x00-\x1f\x7f-\x9f]+", value) else None


def _plan_lost_with_receipts(root: Path, state: Mapping[str, Any], attempt_id: str) -> bool:
    """The plan file is not there while the journal bound a receipt of the attempt that no file carries (the plan is one of them: the
    lost digests are listed without their kinds, so this is the closest it says)."""
    from tools import run_receipts  # only where the plan does not read

    return not run_receipts.receipt_target(root, attempt_id, "batch-plan").is_file() and bool(run_receipts.lost_attempt_receipts(root, state, attempt_id))


def _scope(root: Path, attempt_id: str | None, state: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the human decided on the gaps of the marker — the requirements left out of the batches, each with the
    reason the human gave; None for a run whose marker has no gaps and whose human excluded nothing (nothing was asked, nothing left out)."""
    if not attempt_id:
        return None
    from tools.scope_pause import ROUND_LINE, UNASKED, ScopeRefused, asked, published_scope, scope_state  # the records of the pause: read for a set that stands

    # once the plan is published its out_of_scope is the scope; the decision file (no journal event) is only compared with it
    try:
        published = published_scope(root, attempt_id, state)
    except (KeyError, OSError, TypeError, ValueError):
        published = None
    if published is None and _plan_lost_with_receipts(root, state, attempt_id):
        # the journal binds a plan (the generator was asked with it) that cannot be read now: the decision file has no event — it is not the scope
        return {"refused": {"code": "SCOPE_PLAN_UNREADABLE", "fix": fix_for("SCOPE_PLAN_UNREADABLE")}}
    try:
        scope = scope_state(root, attempt_id, state, round_after_plan=True)
    except ScopeRefused as error:  # a decision file that is not the human's answer: the report says so (a ScopeRefused is a ValueError, below)
        if published is None:
            fix = str(error).split("fix: ", 1)[1] if "fix: " in str(error) else fix_for(error.code)  # the text the status prints; the table when it has none
            return {"refused": {"code": error.code, "fix": fix}}
        scope = {"gaps": [], "decision": None, "pending": False}
    except (KeyError, OSError, TypeError, ValueError):
        return None
    decision = scope["decision"]
    excluded = published["out_of_scope"] if published is not None else [dict(row) for row in (decision or {}).get("excluded") or []]
    if not scope["gaps"] and not (scope.get("again") or {}).get("rows") and not excluded and not (decision and decision.get("keep")) and not (published and published["mismatch"]):  # an exclusion needs no gap: the human may leave a requirement out of a marker without any
        return None
    answer = "пауза не снималась: ответа человека нет" if scope["pending"] and published is None else (
        "решение не подтверждено журналом (файл без событий)" if published is not None and published.get("unbound") and decision is None and not excluded else (
            ("без остановки (scan --no-pause)" if scope.get("no_pause") else ROUND_LINE.format(run=str(scope["round"])[:8]) if scope.get("round")
             else "пауза не ставилась: план опубликован до обновления пакета") if decision is None and not excluded
            else ("исключены" if excluded else "продолжить как есть" + (f"; слово продукта, кейс нужен: {', '.join(decision['keep'])}" if decision and decision.get("keep") else ""))))
    result = {"gaps": len(scope["gaps"]), "answer": answer, "out_of_scope": excluded}
    try:
        unasked = bool(excluded) and not asked(root, attempt_id, state)
    except (KeyError, OSError, TypeError, ValueError):  # records that do not read tell nothing of a stop: the words stay
        unasked = False
    if unasked:
        result.update(answer=f"нет{' (scan --no-pause)' if scope.get('no_pause') else ''} — {UNASKED}", unasked=True)
    if published is not None and published["mismatch"]:
        result["mismatch"] = published["note"]
    return result


def _unconfirmed(root: Path, attempt_id: str | None, state: Mapping[str, Any]) -> dict[str, Any]:
    """``{"unconfirmed": {"count", "requirements"}}`` of the requirements the marker asks about (``scope_pause.unclear_rows``); nothing when none."""
    from tools.scope_pause import cut_marks, cut_origins, unclear_rows  # as in ``_scope``

    rows = unclear_rows(root, attempt_id, state) if attempt_id else []
    ids = sorted({row["source_requirement_id"] for row in rows})
    cut = sorted({row["source_requirement_id"] for row in rows if row.get("no_case")})  # the requirements left without a case: no expected result
    marks = cut_marks(root, str(attempt_id), state) if cut else {}  # the words of the text that left each out: the first line of the report says them
    origins = {item: origin for sid, origin in (cut_origins(root, str(attempt_id), state) if cut else {}).items() if origin != "document" and (item := _identifier(sid))}  # whose words they are: the document's own is no key
    return {"unconfirmed": {"count": len(ids), "requirements": [item for item in map(_identifier, ids) if item],
                            **({"without_case": [item for item in map(_identifier, cut) if item],
                                "cut_marks": {item: marks.get(sid, "") for sid in cut if (item := _identifier(sid))},
                                **({"cut_origin": origins} if origins else {})} if cut else {})}} if ids else {}


def _closing(root: Path, attempt: Mapping[str, Any] | None, state: Mapping[str, Any]) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    """``(the terminal result, its evidence with the word of the ledger about the reviewer's session)`` of the attempt."""
    from tools import accepted_set, run_closure  # the closing: read where a run has one

    terminal: Mapping[str, Any] = {}
    if attempt and attempt["state"] == "TERMINAL":
        try:
            terminal = run_closure.read_terminal_result(root, attempt["attempt_id"], state)
        except (OSError, KeyError, TypeError, ValueError):
            terminal = {"completion": "FATAL"}  # as ``status`` reads it: a closed run is never said to go on
    evidence = terminal.get("evidence") or {}
    if attempt and "reviewer_isolation_state" not in evidence:  # a run with no finish (an ingest that refused) has no terminal result: its ledger says
        try:
            evidence = {**evidence, "reviewer_isolation_state": accepted_set.terminal_reviewer_evidence_with_state(project_of(root), root, state, attempt["attempt_id"]).get("isolation")}
        except (OSError, KeyError, TypeError, ValueError):
            pass
    return terminal, evidence


def _marked_requirements(root: Path, state: Mapping[str, Any]) -> tuple[int | None, dict[str, Any] | None]:
    """``(the requirements of the marking, the numbers of the documents it has fewer of)``: the second as the warning of the submit of the marker counts them, None where there are none."""
    from tools import model_records, model_steps  # the answer of the marker: read where it was given

    marker = next((event for event in state["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"), None)
    if marker is None:
        return None, None
    try:
        rows = model_records.read_model_stage_artifact(root, marker["attempt_id"], "context-marker:baseline", marker["artifact_digest"], state)["artifact"]["artifacts"]["analytics_documentation"]["requirements"]
        count = len(rows)
    except (KeyError, OSError, TypeError, ValueError):
        return None, None
    try:
        labels = model_steps.requirement_label_counts(root, marker["attempt_id"], count, rows, state)
        return count, labels and {**labels, **{key: [{**row, "path": _plain_path(row["path"])} for row in labels[key]] for key in ("documents", "missing") if key in labels}}  # the name of a file is no text for the report unless it is one plain line
    except (KeyError, OSError, TypeError, ValueError):
        return count, None


def _measured(root: Path, attempt_id: str, state: Mapping[str, Any]) -> tuple[Mapping[str, Any] | None, dict[str, Any] | None]:
    """``(the answer of the review, what the planted errors say of it)``."""
    from tools import review_canaries  # the measure of the review: the same

    try:
        answer = review_canaries.recorded_answer(root, attempt_id, state)
    except (OSError, KeyError, TypeError, ValueError):
        answer = None
    canaries = review_canaries.summary(root, attempt_id, answer, state)
    return answer, None if answer is None and canaries["status"] != "MISMATCH" else canaries  # before the answer only a map that does not match is news


def collect(root: Path, attempt: Mapping[str, Any] | None, state: Mapping[str, Any], acceptance: Mapping[str, Any] | None, document: Mapping[str, Any] | None,
            read: tuple[Any, ...] | None = None) -> dict[str, Any]:
    """The facts ``set_trust.reasons`` judges a set by, under the keys of the report: the one reading of them for the report, ``status`` and ``finish``.  *document*: the accepted set, None for a
    candidate; *read* — ``(evidence, labels, answer, canaries, terminal)`` where the caller has read them already."""
    from tools import model_steps  # as in ``_marked_requirements``

    if attempt is None:
        return {"scope": None, "openspec_scope": []}
    attempt_id = str(attempt["attempt_id"])
    if read is None:
        terminal, evidence = _closing(root, attempt, state)
        read = (evidence, _marked_requirements(root, state)[1], *_measured(root, attempt_id, state), terminal)
    evidence, labels, answer, canaries, terminal = read
    added = complement.report_facts(root, attempt_id, document, answer, acceptance, attempt["state"] == "TERMINAL")
    places = sum(map(len, model_steps.openspec_unread_places(root, attempt_id, state).values()))  # of a specification of OpenSpec: what was not read as a requirement
    unread = unread_record(root, attempt_id, state) if acceptance is None and evidence.get("authoritative_verdict") == VERDICT_ACCEPTED and terminal.get("reason_code") != "INDEPENDENCE_UNVERIFIED" else None
    return {"acceptance": acceptance, "reviewer_isolation_state": evidence.get("reviewer_isolation_state"), "review_canaries": canaries, "scope": _scope(root, attempt_id, state),
            "openspec_scope": openspec_scope_lines(model_steps.openspec_code_lines(root, attempt_id, state)), **_unconfirmed(root, attempt_id, state),
            "counts": {"completion": terminal.get("completion"), "review_verdict": evidence.get("authoritative_verdict")}, "stops": {"reason_code": terminal.get("reason_code")},
            **({"requirement_labels": labels} if labels else {}), **({"complement": added} if added else {}), **({"unread_record": unread} if unread else {}), **({"openspec_unread": places} if places else {})}


identifier, plain_path, closing, marked_requirements, measured = _identifier, _plain_path, _closing, _marked_requirements, _measured
