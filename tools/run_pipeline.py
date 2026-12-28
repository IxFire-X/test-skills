"""Deterministic scan/status/materialize/ingest helpers for the CLI-driven skill pipeline."""

from __future__ import annotations

import contextlib
import functools
import sys
from pathlib import Path
from types import SimpleNamespace

import hashlib
import json
import re
from typing import Any, Mapping, Sequence

from tools import call_trace, change_check, check_run, complement, execution_gate, model_inputs, model_records, open_runs, run_outcome, set_trust
from tools.case_selection import (
    Published, applied, asked_first, cases_word as _cases, csv_path, derive, in_order, keep_every as _keep_all, listed, not_accepted as _not_accepted, of_cases_word as _of_cases, page_numbers,
    previous_choice as _previous, published_set, refuse_moved as _refuse_moved, resolve, restored_words as _restored_words, write_choice,
)
from tools.fixes import COMPLEMENT_ASK, COMPLEMENT_SETTINGS_HUMAN as SETTINGS, COMPLEMENT_UPDATED_HUMAN as UPDATED, LACKING_ASK, RUN_RECORD_FIX, SECTIONS_ASK, envelope_human, family_of, fix_for, named_human, SECOND_PASS as _SECOND_PASS
from tools.carry import choice
from tools.carry_records import changed_by_the_template
from tools.digests import digest_bytes
from tools.json_cli import JsonArgumentParser, emit_json
from tools.model_records import as_recorded
from tools.refusal_log import one_closure
from tools.named_docs import scan_skill_pack_root as _scan_skill_pack_root
from tools.names import VERDICT_ACCEPTED, PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT, profile_named, typed_path
from tools.open_runs import closed_cases, moved_project_note as _moved_project_note, read_run_coordinate, read_run_coordinate as _read_run_coordinate
from tools.run_journal import REPAIR_STAGES, check_kind, closure_cache, derive_state, is_checked, is_closed
from tools.run_receipts import read_attempt_receipt
from tools.run_facts import (
    accepted as _accepted,
    gone_file,
    unread_record,
    human_summary,  # noqa: F401  # the tests of the summary take it from here
    PACK_REPLACED,
    pack_replaced,
    quarantine_summary as _quarantine_summary,
    receipts_warning,
    report_mismatch as _report_mismatch,
    step_line_of,
    style_notes as _style_notes,
)
from tools.run_lock import JournalRefusal
from tools.selection_line import Choice, SelectionRefused, parse_drop, parse_line
from tools.complement import CHANGED, LAST, NOT_ACCEPTED, ONLY_CASES, ComplementRefused, read_source
from tools.stages import RULES_UPDATED, stops_on_drift
from tools.project_inventory import (
    ContextSelectionError,
    ContextStop,
    InventoryError,
    build_inventory,
    taken_digest,
)
from tools.zephyr_csv import STAYED, nothing_to_load
from tools.zephyr_template import ZephyrTemplateError, files_to_load, not_built_words, read_template, template_is_set
from tools.run_status import durable_status as _durable_status, next_command, init_skillsrc_run as _init_skillsrc_run, run_in_progress as _run_in_progress, scan_payload as _scan_payload
from tools.command_text import HostStop, printed
from tools.run_store import run_roots, scan_command as _scan_command
from tools.run_scan import (  # what scan computes (C2); the command scan below prints it
    RUNTIME_GONE,
    baseline_check as _baseline_check,
    check_cases,  # noqa: F401  # the tests of the CSV take it from here
    docs_entries as _docs_entries,  # noqa: F401  # the tests of the documents take it from here
    refuse_long_root as _refuse_long_root,
    inventory_invalid_detail as _inventory_invalid_detail,
    module_warnings as _module_warnings,
    open_run_of as _open_run_of,
    outside_task_files as _outside_task_files,
    publish_context as _publish_context,
    read_skillsrc_binding as _read_skillsrc_binding,
    resolve_scan_module as _resolve_scan_module,
    scan_context_plan as _scan_context_plan,
    scan_cut as _scan_cut,
    scan_execution_baseline as _scan_execution_baseline,
    scan_request as _scan_request,
    task_document_scope as _task_document_scope,
)


_PRINTED: list[dict[str, Any]] = []


_ARGS: list[Any] = []  # the arguments of the running command: the refusal journal needs its run


_READING = ("status", "report")
_BESIDE_THE_JOURNAL = ("select", "triage")  # writes only its own files beside a closed run: its refusals are said, not journalled — the journal stays byte for byte


def _journal_refusal(payload: Mapping[str, Any]) -> None:
    """A refusal of a command that names its run goes to ``<run>/refusals.jsonl`` (code, command, stage — nothing else)."""
    from tools.refusal_log import record_refusal
    from tools.output_guard import local_path_text

    args = _ARGS[0] if _ARGS else None
    if getattr(args, "command", None) in (*_READING, *_BESIDE_THE_JOURNAL):  # a command that only reads leaves the run as it found it, its refusal included
        return
    run, project = getattr(args, "run", None), getattr(args, "project", None)
    run = run if isinstance(run, str) and run else payload.get("run_id")
    if isinstance(run, str) and re.fullmatch(r"[0-9a-f]{32}", run) and project and local_path_text(str(project)):  # a run id, never a path
        rows = payload.get("diagnostics")
        record_refusal(Path(str(project)).resolve() / ".pilot-runs" / run, args.command, payload.get("code") or payload.get("reason"), payload.get("stage"),
                       codes=[row.get("code") for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else (), fix=payload.get("fix"))


def _print(payload: dict[str, Any]) -> None:
    if payload.get("status") == "error":
        payload = _envelope(payload)
        _journal_refusal(payload)
    if payload.get("warnings"):  # the words of the marking among them: a person reads them too
        from tools.cases_import import hide_values  # where an answer has warnings alone

        payload = {**payload, "warnings": hide_values(payload["warnings"])}
    _PRINTED[:] = [payload]
    emit_json(payload, indent=2, sort_keys=False, separators=None)


def _cause_of(error: BaseException) -> dict[str, str]:
    """The ``cause`` of a refusal that has one, for ``_envelope`` — the phrase of the tester is the one of the cause, the field is not printed — and the
    ``rule`` of secrets of a refusal that has one, which is."""
    return {name: value for name in ("cause", "rule") if (value := getattr(error, name, ""))}


def _envelope(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The one refusal envelope {status, code, message, fix, next, family, human}; ``reason`` stays beside ``code``."""
    reason = payload.get("reason") or payload.get("code") or "ERROR"
    code, fix = payload.get("code") or reason, str(payload.get("fix") or "")
    human = named_human(envelope_human(code, fix, str(payload.get("cause") or "")), payload.get("next"))
    if run := str(payload.get("source_run") or "")[:8]:
        human = human.replace("{run}", run) if "{run}" in human else f"Прогон {run}. {human}"
    return {**{key: value for key, value in payload.items() if key != "cause"}, "code": code, "message": payload.get("message") or payload.get("detail") or reason,
            "fix": payload.get("fix"), "next": payload.get("next"), "family": family_of(code, fix), "human": human}


def _skillsrc_stamp(project: Path) -> tuple[str | None, bool]:
    """``(the digest of the bytes of .skillsrc — None where there is none, whether .pilot-runs is there)``: what the inventory of a project depends on that the scan itself changes.  A scan that
    finds the stamp of its plan again takes the inventory of the plan as its first build; the first scan of a project (no .skillsrc, no .pilot-runs yet) builds it again."""
    try:
        written = digest_bytes((project / ".skillsrc").read_bytes())
    except OSError:
        written = None
    return written, (project / ".pilot-runs").is_dir()


def _skillsrc_receipt_exit(project: Path, run_root: Path, receipt: Mapping[str, Any], module: str | None = None, autotests: bool = True, code: str | None = None) -> int | None:
    status = receipt.get("status")
    if status in {"needs_input", "conflict"}:
        from tools.scan_plan import module_choice

        choice = module_choice(project) if module is None else None  # several modules and none named: that is the answer asked for, not a question about one of them
        if choice is None and status == "needs_input" and receipt.get("questions"):
            from tools.init_skillsrc import answers_hint  # the words of the question are init's; loaded only where a scan waits for an answer

            choice = answers_hint(project, receipt["questions"], module, autotests, code)  # what is asked and how to answer it
        _print(_durable_status(project, run_root, stage="skillsrc", status=status, reason=status, **({"fix": choice} if choice else {})))
        return 3
    if status not in {"created", "updated", "unchanged"}:
        reason = status or "error"
        said = {"message": receipt["_message"], "fix": receipt["_fix"]} if receipt.get("_fix") else {}  # init's own words (no module of a supported stack)
        _print(_durable_status(project, run_root, stage="skillsrc", status="error", reason=reason, **said))
        return 2
    return None


def _drift_report(project: Path, manifest: Mapping[str, Any], changed: Sequence[str], closing: bool | str = False, stops: bool | str = True,
                  updated: bool = False) -> dict[str, Any]:
    """The changed paths (never bytes) and what the run does: stops (mode B) or goes on by the snapshot (cases-only); ``closing``: ``finish`` closes the run,
    ``"gate"``: ``materialize`` has closed it."""
    request = manifest.get("scan_request")
    command = _scan_command(project, request, extra=("--new-run",)) if isinstance(request, Mapping) else None
    again = command or "scan с теми же --module, --docs, --profile и флагом --new-run"
    if updated:  # another version of the package froze the run: no word of a file changed by a hand
        fix = ("прогон закрыт: " if closing else "") + RULES_UPDATED + (", начните новый прогон: " if closing or stops else
                                                                          "; этот прогон идёт по снимку на момент scan, чтобы взять новые правила, начните новый прогон: ")
    elif closing:
        fix = ("прогон закрыт: проект изменился после scan; чтобы учесть изменения, начните новый прогон: " if closing == "gate" else
               "прогон закрыт: он шёл по снимку проекта на момент scan; чтобы учесть изменения, начните новый прогон: ")
    elif stops == "files":  # a cases-only run stopped by a file of its context
        fix = "верните эти файлы к состоянию на момент scan — тогда прогон продолжится; или начните новый прогон: "
    elif stops:
        fix = "верните эти файлы к состоянию на момент scan — тогда прогон продолжится; пока они изменены, первый materialize закроет прогон, а ingest после materialize откажет; или начните новый прогон: "
    else:
        fix = "прогон идёт по снимку проекта на момент scan; изменённый файл контекста остановит шаг; чтобы учесть изменения, начните новый прогон: "
    fix += again
    return {"changed": list(changed), "fix": fix, **({"command": command} if command else {}), **({"rules_changed": True} if updated else {})}


def _automation_split(root: Path, attempt_id: str) -> dict[str, Any]:
    """«автоматизировано N из M, вручную K» of a partial automation, for the human — not the whole set."""
    from tools.finalize_attempt import automation_split

    try:
        split = automation_split(root, attempt_id)
    except (KeyError, OSError, TypeError, ValueError):
        split = None
    return {"automation_split": split} if split else {}


def report_next(project: Path, root: Path) -> dict[str, str]:
    """A closed attempt leads to ``report``: its command to copy as it is, so that the agent needs no ``status`` to learn it."""
    try:
        command = next_command(project, root, {"verb": "report"})
    except HostStop:  # a path no shell takes as it is: the answer of the closed attempt goes without it, ``status`` names the step
        return {}
    return {"next_command": command} if command else {}


def _next_run(project: Path, manifest: Mapping[str, Any], reason_code: Any, windowed: bool = False) -> dict[str, Any]:
    """After a closed negative outcome, the scan command of the same request — printed, never run here.  *windowed*: the run was closed by the window stop (``step_size.window_closed``):
    the same request stops at the same place, so the words are those of the new request (fewer requirements), and no command."""
    if windowed:
        from tools.fixes import WINDOW_CLOSED_WHY  # the table of words is read only for this closing

        return {"next_request": WINDOW_CLOSED_WHY}
    if reason_code == "NOTHING_TO_AUTOMATE":  # the same request of the same documents closes the same way: the words of a new request, no command (release code review F2)
        return {"next_request": _SECOND_PASS["NOTHING_TO_AUTOMATE"]}
    request = manifest.get("scan_request")
    if reason_code not in _SECOND_PASS or not isinstance(request, Mapping):
        return {}
    return {"next_run": {"why": _SECOND_PASS[str(reason_code)], "command": _scan_command(project, request)}}


def _window_closed(root: Path, state: Mapping[str, Any], attempt_id: str, reason_code: Any) -> bool:
    """Whether the run was closed by the window stop: the question ``prepare`` asks, for the review the closing leaves (a reason that no window stop leaves is not asked)."""
    from tools.step_size import WINDOW_CLOSES, window_closed  # the steps are read only for the two closings a window stop leaves

    try:
        return str(reason_code) in WINDOW_CLOSES and window_closed(root, state, attempt_id, reason_code)
    except (KeyError, OSError, TypeError, ValueError):  # the field of what next is no ground to refuse a closing already made (status says the same): the old field, the second scan
        return False


def _status_drift(project: Path, root: Path, manifest: Mapping[str, Any], attempt: Mapping[str, Any], closing: bool = False) -> dict[str, Any]:
    """Status of an open attempt names the files changed since the scan — the same check as materialize/ingest."""
    module_root = project if attempt.get("module") == "." else project.joinpath(*str(attempt.get("module")).split("/"))
    try:
        result = _baseline_check(project, root, attempt, module_root, of_status=True)
    except Exception as error:  # not a drift — but said, with its code and fix; the hint never fails status
        from tools.json_cli import error_fields

        fields = error_fields(error, table=False)  # the fix of this place below is more exact than the table's
        return {"drift_check_error": {"code": fields["code"], "message": fields["message"][:500], "fix": fields.get("fix") or (
            "сверка файлов с baseline не прошла — дрейф не проверен; повтори status; если ошибка остаётся, "
            + ("materialize и ingest остановятся на той же сверке: " if stops_on_drift(attempt.get("policy_profile")) else "")
            + "начни новый прогон тем же scan с --new-run (команда — drift.command в status)")}}
    if result.get("status") == "UNCHANGED":
        return {}
    return {"drift": _drift_report(project, manifest, result.get("changed") or [], closing, stops_on_drift(attempt.get("policy_profile")), bool(result.get("rules_changed")))}


def _drift_code(root: Path, state: Mapping[str, Any], attempt_id: str, changed: Sequence[str]) -> str | None:
    """The one code of a project that changed since the scan, by the files that changed: a file of the context is what ``prepare`` and ``submit`` refuse with, the CSV of an
    import is theirs too; of any other file, the code of ``materialize``.  ``None`` instead of that last one while the runtime of the module is not there: ``materialize``
    says the environment first and leaves the run open, so ``finish`` keeps its own words of it."""
    from tools.model_records import read_context_selection  # at the call: a test puts its own in the owner
    from tools.cases_import import cases_path  # asked of an open run with a drift only

    paths = {str(item).replace("\\", "/") for item in changed}
    try:
        digests = dict.fromkeys(str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED")
        if any(str(row["project_path"]).replace("\\", "/") in paths for digest in digests for row in read_context_selection(root, attempt_id, digest, live=False)["files"]):
            return "CONTEXT_DRIFTED"
        if (csv := cases_path(root)) and csv.replace("\\", "/") in paths:
            return "IMPORT_CSV_CHANGED"
    except (KeyError, OSError, TypeError, ValueError):  # what cannot be read is no file of the context to name: the code of the baseline
        pass
    return None if any(path.endswith(RUNTIME_GONE) for path in paths) else "BASELINE_DRIFT"


def moved_since_scan(project: Path, root: Path, manifest: Mapping[str, Any], attempt: Mapping[str, Any]) -> tuple[str | None, str] | None:
    """``(the code, the files)`` of a project that moved since ``scan``, as ``status`` names them; None where no file moved.  For the names alone: the records are read as written
    (the delta that names the tests of the package may stand on a moved file) — no record is checked by this read."""
    with as_recorded(root):
        drift = _status_drift(project, root, manifest, attempt).get("drift") or {}
        changed = [str(path) for path in drift.get("changed") or []]
        if not changed or drift.get("rules_changed"):
            return None
        code = _drift_code(root, derive_state(root), str(attempt["attempt_id"]), changed)
    return code, ", ".join(changed[:5]) + (f" и ещё {len(changed) - 5}" if len(changed) > 5 else "")


def _drift_stop(project: Path, root: Path, abandon: str | None) -> None:
    """``finish`` of an open run whose files changed since the scan: what it cannot do over that is said with the code and the words of ``status``, not as a step that is missing."""
    if abandon is not None:
        return
    try:
        status = _status_result(project, root.name)
    except (HostStop, JournalRefusal, KeyError, OSError, TypeError, ValueError):
        return
    drift = status.get("drift") or {}
    if status.get("state") == "drift" and drift.get("code") and not drift.get("rules_changed"):
        raise HostStop(drift["code"], "файлы проекта изменились после scan, поэтому прогон не закрыт", drift["fix"], cause="open")


@one_closure
def cmd_scan(args: Any) -> int:
    """Scan, then ``run_id: <id>`` as the last line of the output."""
    from tools import scan_plan

    _PRINTED.clear()
    project = Path(args.project).resolve()
    if getattr(args, "complement", None):  # every condition on the source before anything is written; its request is the request of this run
        try:
            adopt(project, args)
        except HostStop as stop:
            _print({**scan_plan.refusal_payload({"code": stop.code, "detail": str(stop), "fix": stop.fix, "cause": stop.cause}), **({"source_run": stop.run} if stop.run else {})})
            return 2
    if getattr(args, "defect", None):
        _refuse_defect_flags(args)
    if kind := getattr(args, "check", None):
        _refuse_check_flags(args, kind)
        args.profile = PROFILE_CASES_ONLY
    # The plan of scan: every refusal that is known before a run is made — the request, .skillsrc, the module, the inventory, the documents, the context, the mode — is said here, by the first stop
    # of the plan, and no run or file of the project is written for it.  The plan reads the files of the request once; the command goes on with what it found.
    plan = scan_plan.build_plan(project, list(getattr(args, "docs", None) or []), profile=getattr(args, "profile", None), module=getattr(args, "module", None),
                                target=getattr(args, "target", None), cases=getattr(args, "cases", None), reference=getattr(args, "reference", None), full=False,
                                accept_self_review=bool(getattr(args, "accept_self_review", False)), defect=getattr(args, "defect", None), check=getattr(args, "check", None))
    if refusals := scan_plan.refusals(plan):
        _print(scan_plan.refusal_payload(refusals[0]))
        return 2
    args.profile, args.docs = plan["profile"], plan["docs"]
    if plan.get("module_taken"):  # a check of a change reads no code: the run goes on with the module the plan took
        args.module = args.module_taken = plan["module_taken"]
    if plan.get("module_by_path"):  # named by the paths of the request: the run records it as a named one, and the answer says which
        args.module, args.target = plan["module_by_path"], plan["target"]
    if getattr(args, "check", None) == "doc":
        try:
            args.change = change_check.of_docs(project, args.docs)  # a check of an OpenSpec change asks of one folder of it alone
        except ValueError as mixed:
            _print(scan_plan.refusal_payload({"code": "INVALID_ARGUMENT", "detail": str(mixed), "fix": "scan --check doc --docs openspec/changes/<имя>"}))
            return 2
    if plan["defect"]:
        if plan["mode"]["profile"] != PROFILE_LOCAL_PILOT:  # a case with no test says nothing about the defect
            raise HostStop("DEFECT_NEEDS_TESTS", "по этому модулю пакет не напишет и не запустит автотест, а без теста дефект не проверить")
        args.defect, args.defect_sha256, args.defect_bytes = plan["defect"]
    if plan["cases"]:
        args.cases, args.cases_read, args.cases_hidden, args.cases_sha256 = plan["cases"]
    args.plan_notes = scan_plan.plan_note_rows(plan)
    args.plan_mode = plan["mode"] if plan["module"] is not None else None  # what the run goes in, worked out by the plan: the run does not work it out again
    args.plan_inventory, args.plan_inventory_key = plan.get("inventory"), plan.get("inventory_key")  # the first build of the scan, when nothing it writes before it changes the tree
    args.plan_skillsrc = _skillsrc_stamp(project)
    args.plan_warnings = [f"{row['message'].rstrip('.')}; {CODE_FOLDER_SAID if row['id'] == 'module:foreign' else row['fix']}" if row["id"] != "docs:size" and row.get("fix") else row["message"]  # the size line holds its advice; the others have their fix beside them
                          for row in plan["verdicts"]
                          if row["id"] in {"docs:size", "docs:section", "docs:fence", "docs:pictures", "build:samples", "context:excludes", "context:root", "module:foreign"} and row["level"] == "WARN"]
    if plan.get("module_by_path"):
        args.plan_warnings += [row["message"] for row in plan["verdicts"] if row["id"] == "module" and row["level"] == "OK"]
    code = _scan(args)
    run_id = _PRINTED[-1].get("run_id") if _PRINTED else None
    if run_id:
        call_trace.note_run(run_id)  # the trace of the campaign (TRASSA_TRACE=1) names the run scan made
        print(f"run_id: {run_id}")
    return code


def _refuse_defect_flags(args: Any) -> None:
    """``--defect`` is a test from a description: it goes with ``--docs`` (to compare) and nothing else that makes another request."""
    other = [f"--{name}" for name in ("cases", "check", "complement", "reference") if getattr(args, name, None)]
    problem = (f"--defect не идёт вместе с {', '.join(other)}" if other else
               "--defect пишет автотест, у прогона только кейсов его нет: --profile cases-and-autotests" if getattr(args, "profile", None) == PROFILE_CASES_ONLY else None)
    if problem:
        raise HostStop("INVALID_ARGUMENT", problem, "тест по дефекту: scan --defect <файл в проекте> --profile cases-and-autotests (документ для сверки — --docs)")


def _refuse_check_flags(args: Any, kind: str) -> None:
    """``--check cases`` takes the CSV and the document, ``--check doc`` the document alone; a check writes no autotest."""
    cases, docs = getattr(args, "cases", None), getattr(args, "docs", None)
    problem = ("--check cases идёт вместе с --cases и --docs" if kind == "cases" and not (cases and docs) else
               "--check doc идёт с --docs и без --cases" if kind == "doc" and (cases or not docs) else
               "у проверки один режим, «Только кейсы»: --profile cases-and-autotests с --check не называют" if getattr(args, "profile", None) == PROFILE_LOCAL_PILOT else None)
    if problem and kind == "cases" and cases and not docs:
        problem += ". Человеку: «Кейсы я сравниваю с документом требований. Назовите файл с требованиями.»"
    if problem:
        raise HostStop("INVALID_ARGUMENT", problem, "проверка набора: scan --check cases --cases <выгрузка.csv> --docs <документ>; проверка документа: scan --check doc --docs <документ>")


def _scan(args: Any) -> int:
    project = Path(args.project).resolve()
    _refuse_long_root(project)  # before the first write: a run below a path too long dies half way
    request = _scan_request(args)
    _scan_command(project, request)  # the commands of this run print every value of the request: refused here, before the run is written
    abandoned: list[str] = []
    if not getattr(args, "new_run", False):
        from tools.project_inventory import inventory_cache

        # one inventory per module for every unfinished run the scan compares.  Only around the comparison: the
        # scan then writes project files (.skillsrc, the cases document) and a rewrite of the same size within one
        # timestamp tick (Windows) keeps the stamp, so the inventory of the new run is never taken from this cache.
        skipped_runs: list[Path] = []
        cut_runs: list[str] = []
        while True:
            with inventory_cache():
                open_root, abandoned = _open_run_of(project, request, skip=skipped_runs)
            if open_root is None:
                abandoned = [*abandoned, *cut_runs]
                break
            if _scan_cut(open_root, request) is None:
                _print(_run_in_progress(project, open_root, request))
                return 2
            # the scan of this run stopped before its last context batch — the same scan finishes it
            outcome = _resume_scan(project, args, open_root, [*abandoned, *cut_runs])
            if isinstance(outcome, int):
                return outcome
            skipped_runs.append(open_root)
            cut_runs.append(f"{open_root.name} ({outcome})")
    run, receipt = _init_skillsrc_run(project, args, request)
    run_root = Path(str(run["run_root"]))
    stopped = _skillsrc_receipt_exit(project, run_root, receipt, getattr(args, "module", None), run["manifest"].get("requested_policy_profile", run["manifest"]["policy_profile"]) != PROFILE_CASES_ONLY, getattr(args, "target", None))
    if stopped is not None:
        return stopped
    if appended := receipt.get("_appended"):  # the file of the person was written to: the answer says it
        from tools.scan_plan import preview_notes  # the plan is read where a scan has written to .skillsrc
        from tools.secret_rules import shown_word  # the one check of a text a person is shown

        autotests = run["manifest"]["policy_profile"] != PROFILE_CASES_ONLY
        args.plan_warnings = [*getattr(args, "plan_warnings", ()), f"в .skillsrc дописан модуль {shown_word(appended, '--module')} по проекту; записанные модули не тронуты",
                              *(text for _level, text in preview_notes(receipt, autotests))]
    if completed := receipt.get("_completed"):
        from tools.scan_plan import preview_notes  # as above: only where a scan has written to .skillsrc
        from tools.secret_rules import shown_word  # the one check of a text a person is shown

        args.plan_warnings = [*getattr(args, "plan_warnings", ()), f"в .skillsrc дописаны настройки автотестов модуля {shown_word(completed, '.skillsrc: id модуля')}; остальное не тронуто",
                              *(text for _level, text in preview_notes(receipt))]
    _keep_defect(project, run_root, args)
    scope: dict[str, Any] = {"module": None, "parent_files": None, "dependency_files": []}
    try:
        from tools.run_journal import (
            append_event,
            create_attempt,
            freeze_phase_two_inputs,
            module_selection_digest,
        )

        skillsrc_document, _skillsrc_digest = _read_skillsrc_binding(project / ".skillsrc")
        module_root, module = _resolve_scan_module(project, getattr(args, "module", None), skillsrc_document)
        module_path = module_root.resolve().relative_to(project).as_posix() or "."
        scope["module"] = module_path
        planned = getattr(args, "plan_inventory_key", None)
        task_files = ([Path(path) for path in planned[1]] if planned and planned[0] == str(module_root.resolve())  # the plan found them for this module: not looked for again
                      else _outside_task_files(project, module_root, getattr(args, "docs", None), getattr(args, "cases", None)))
        append_event(
            run_root,
            "MODULE_SELECTED",
            actor="controller",
            artifact_digest=module_selection_digest(project, module_path),
        )
        pack = _scan_skill_pack_root(project)
        held = getattr(args, "plan_inventory", None)  # the plan built it for this very module and these documents, before .skillsrc was written or kept: the second build below compares it by the bytes
        planned_stamp = getattr(args, "plan_skillsrc", None)
        if (held is not None and planned_stamp is not None and planned_stamp[1] and getattr(args, "plan_inventory_key", None) == (str(module_root.resolve()), tuple(sorted(map(str, task_files))))
                and _skillsrc_stamp(project) == planned_stamp):  # the run folder is a left-out folder of the inventory once it is there: a plan made before it lies elsewhere
            inventory = held
        else:  # the first scan of the project (.skillsrc or .pilot-runs made by this scan), or the module is another one: built again, the secret scanner skips the bytes the plan judged
            inventory = build_inventory(
                project,
                module_root,
                skill_pack_root=pack,
                generated_roots=(project / ".pilot-runs",),
                proved_dependency_files=task_files,
                scanned=(held or {}).get("files") or None,
            )
        prefix = "" if module_path == "." else module_path + "/"
        scope["parent_files"] = [item["project_path"] for item in inventory["files"] if prefix and item.get("origin") != "context" and not item["project_path"].startswith(prefix)]
        baseline = _scan_execution_baseline(project, module_root, module, inventory, args)
        again = build_inventory(project, module_root, skill_pack_root=pack, generated_roots=(project / ".pilot-runs",), proved_dependency_files=task_files,
                                scanned=inventory["files"])  # the second build, by the bytes: what the inventory takes is the same at the freeze (the secret scanner does not run again on bytes it passed)
        if taken_digest(again) != taken_digest(inventory):
            raise ValueError("execution baseline does not bind the current inventory")
        frozen = freeze_phase_two_inputs(run_root, project, module_root, baseline, inventory)
        frozen_inventory = frozen["inventory"]
        exclusion_receipt = frozen["exclusions"]
        task_ids, other_task_ids, context_summary, context_warnings = _task_document_scope(
            frozen_inventory, project, getattr(args, "docs", None), module_root=module_root, cases=bool(getattr(args, "cases", None)))
        context_warnings = [*context_warnings, *_module_warnings(module, getattr(args, "module", None))]
        attempt = create_attempt(
            run_root,
            {"project": str(project), "module": module_path, "policy_profile": run["manifest"]["policy_profile"]},
            baseline,  # the fresh one: what lay in the run root was taken only with these very bytes
        )
        plan = _scan_context_plan(project, args, run_root, frozen_inventory, module_root, (task_ids, other_task_ids, context_summary),
                                  run["manifest"]["policy_profile"] == PROFILE_CASES_ONLY, (module.get("stack") or {}).get("language") == "documents")
        _publish_context(run_root, str(attempt["attempt_id"]), plan)
    except ContextStop as stop:
        _print(_durable_status(project, run_root, stage="scan", status="error", reason=stop.code, detail=stop.detail, fix=stop.fix, scope=scope))
        return 2
    except ContextSelectionError as error:
        _print(_durable_status(project, run_root, stage="scan", status="error", reason="CONTEXT_SELECTION_INVALID", detail=str(error),
                               **({"fix": error.fix} if error.fix else {}), scope=scope))
        return 2
    except HostStop as stop:
        _print(_durable_status(project, run_root, stage="scan", status="error", reason=stop.code, detail=str(stop), scope=scope,
                               **({"fix": stop.fix} if stop.fix else {}), **_cause_of(stop)))
        return 2
    except (InventoryError, ValueError, OSError) as error:
        _print(_durable_status(project, run_root, stage="scan", status="error", reason="INVENTORY_INVALID", detail=_inventory_invalid_detail(error),
                               fix=fix_for("INVENTORY_INVALID"), scope=scope))
        return 2
    _print(_scan_said(project, run_root, _scan_payload(project, run_root, args, module, scope, frozen_inventory, exclusion_receipt, frozen["baseline"]["digest"],
                                                       str(attempt["attempt_id"]), plan, context_summary, context_warnings, abandoned)))
    return 0


def _keep_defect(project: Path, run_root: Path, args: Any) -> None:
    """The copy of the description of ``--defect`` in the run (the steps read it, the slot of the chat is used again)."""
    if getattr(args, "defect", None):
        execution_gate.from_mode_b("defect_source", "keep")[0](project, run_root, args.defect_bytes)


def _resume_scan(project: Path, args: Any, run_root: Path, abandoned: Sequence[str]) -> int | str:
    """The repeat of a scan finishes the run it cut.  The frozen inventory and baseline of the run are read from the
    journal, the batches are made again from the request, the ones the run has must be the same (by digest), the missing ones are
    written.  Returns the exit code of the scan, or why the run cannot be finished: it is then left as it is and a new one is made."""
    from tools import run_journal
    from tools.project_inventory import ContextSelectionError, InventoryError, build_exclusion_receipt

    state = run_journal.derive_state(run_root)
    attempt = state["attempts"][-1]
    attempt_id = str(attempt["attempt_id"])
    scope: dict[str, Any] = {"module": None, "parent_files": None, "dependency_files": []}
    try:
        # the journal's readers only: the baseline is the attempt's (its self-digest is the attempt's baseline_digest), the
        # inventory is the one a baseline the journal froze names
        try:  # the one reader of the attempt's baseline — the file, its self-digest and the journal's EXECUTION_BASELINE_FROZEN
            baseline = run_journal.frozen_baseline(run_root, attempt)
        except run_journal.BaselineUnbound:
            return "baseline не совпал с записанным в попытке"
        frozen_inventory = run_journal.frozen_inventory(project, run_root, str(baseline["inventory_digest"]))
        skillsrc_document, _skillsrc_digest = _read_skillsrc_binding(project / ".skillsrc")
        module_root, module = _resolve_scan_module(project, getattr(args, "module", None), skillsrc_document)
        module_path = module_root.resolve().relative_to(project).as_posix() or "."
        if module_path != attempt.get("module"):
            return "другой модуль"
        scope["module"] = module_path
        prefix = "" if module_path == "." else module_path + "/"
        scope["parent_files"] = [item["project_path"] for item in frozen_inventory["files"]
                                 if prefix and item.get("origin") != "context" and not item["project_path"].startswith(prefix)]
        task_ids, other_task_ids, context_summary, context_warnings = _task_document_scope(
            frozen_inventory, project, getattr(args, "docs", None), module_root=module_root, cases=bool(getattr(args, "cases", None)))
        context_warnings = [*context_warnings, *_module_warnings(module, getattr(args, "module", None))]
        plan = _scan_context_plan(project, args, run_root, frozen_inventory, module_root, (task_ids, other_task_ids, context_summary),
                                  attempt.get("policy_profile") == PROFILE_CASES_ONLY, (module.get("stack") or {}).get("language") == "documents")
        have = {str(event["artifact_digest"]) for event in state["events"]
                if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED"}
        if not have <= {str(batch["receipt"]["digest"]) for batch in plan["batches"]}:
            return "пачки контекста пересчитались иначе, чем записаны"
        _keep_defect(project, run_root, args)
        _publish_context(run_root, attempt_id, plan)
    except (ContextSelectionError, InventoryError, HostStop, ValueError, OSError, KeyError) as error:
        return f"пересчёт пачек не удался ({type(error).__name__})"
    _print(_scan_said(project, run_root, _scan_payload(project, run_root, args, module, scope, frozen_inventory, build_exclusion_receipt(frozen_inventory),
                                                       str(attempt["baseline_digest"]), attempt_id, plan, context_summary, context_warnings, abandoned, resumed=True)))
    return 0


def _with_moved_note(payload: dict[str, Any], project: Path, root: Path) -> dict[str, Any]:
    note = _moved_project_note(project, root)
    if note is None:
        return payload
    return {**payload, "warnings": [*payload.get("warnings", []), f"PROJECT_MOVED: {note['fix']}"], "project_moved": note}


# ingest closes a run whose claim of the start was made and whose receipt was not published; finish does not
_INTERRUPTED_FIX = ("приём отчётов начался, но квитанции исполнения нет (ingest прервался): снова вызови ingest с теми же отчётами или "
                    "`ingest --no-reports --reason RESULT_UNAVAILABLE` — он закроет попытку")


def _leave(root: Path, attempt_id: str) -> dict[str, Any]:
    """The mark «оставлен» of a run stopped before the canonical review — the attempt is not closed;
    only the same-request check of scan skips the run. A decision of the run, so a file and its publication
    (``bind_bytes``, kind ``left-before-review``): written once, a repeat only writes a missing event; a file of other bytes is RECEIPT_FILE_UNBOUND."""
    from tools.review_ledger import LEFT_MARK
    from tools.run_journal import LEFT_KIND  # the owner, taken where it is read
    from tools.run_receipts import bind_bytes  # the owner, taken where it is read

    value = {"attempt_id": attempt_id, "reason": "LEFT_BEFORE_REVIEW"}
    data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    bind_bytes(root, attempt_id, root / LEFT_MARK, data, digest="sha256:" + hashlib.sha256(data).hexdigest(), kind=LEFT_KIND, label="left mark")
    return value


def _before_canonical_review(root: Path, attempt_id: str) -> bool:
    """The attempt has no reviewer session yet — no closing command exists before the canonical review.  Only the absence of the
    ledger says so: a ledger published and then unreadable (damaged, unbound) is a review that began, and its refusal is the finish's own."""
    from tools.run_journal import LEDGER_KIND, derive_state

    return not any(event.get("attempt_id") == attempt_id and event.get("kind") == LEDGER_KIND and event.get("event_type") == "ARTIFACT_PUBLISHED"
                   for event in derive_state(root)["events"])


def _closed_before_review(project: Path, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The honest answer and the next run — this run stays as it is, --new-run starts another."""
    request = manifest.get("scan_request")
    command = (_scan_command(project, request, extra=("--new-run",)) if isinstance(request, Mapping)
               else "scan с теми же --module, --docs и --profile, что у этого прогона, и --new-run")
    return {
        "status": "error", "stage": "finish", "reason": "FINISH_FACT_UNDETERMINED", "run_id": manifest["run_id"],
        "message": "попытку нельзя закрыть до ревью кейсов: ревью не начиналось, а стадии до ревью не дают закрывающего состояния",
        "fix": "если стадия до ревью ещё может ответить — продолжи по run_pipeline status (state, next); если нет — "
               f"{printed(sys.executable)} -m tools.run_pipeline finish --project {printed(project)} --run {printed(manifest['run_id'])} --abandon "
               "LEFT_BEFORE_REVIEW оставит прогон, и простой scan начнёт новый; следующий заход: " + command,
        "next_run": {"why": "попытка остановилась до ревью кейсов: следующий заход — новый прогон того же запроса", "command": command},
    }


def _exact_fix(fix: str, project: Path, root: Path, attempt_id: str) -> str:
    """The fix of finish with this run's own coordinates, a command to copy as it is."""
    return (fix.replace("python -m tools.", f"{printed(sys.executable)} -m tools.").replace("<project>", printed(project))
            .replace("<run_id>", root.name).replace("<run>/tmp/session.json", printed(root / "tmp" / "session.json"))
            .replace("<run>", printed(root)).replace("<attempt_id>", attempt_id))


def _review_step_fix(project: Path, root: Path, fix: str) -> str:
    """The fix of ``finish`` over a review that is not over: the one command ``status`` names — the retry of a refused answer, the next step of the review, and its abort only where status names it
    (the retry spent, the window). The words listed aborts beside the next step, and after a first refused answer they were taken: the review was thrown away with its retry left."""
    try:
        told = _status_result(project, root.name, compare=False)
    except (HostStop, KeyError, OSError, TypeError, ValueError):
        return fix
    command = str(told.get("next_command") or "")
    if "tc-reviewer:" not in command:  # another step stands before the review (the rework): the words of finish are its own
        return fix
    if " --abort " in command:
        return f"ревью ответить уже не может (повтор исчерпан или запрос не помещается в окно модели): закрой стадию без ответа — {command}; затем снова finish"
    mend = f"сначала сессия ревьюера исправляет ответ в файле {told.get('answer_slot')} (замечания покажет та же команда с --dry-run), затем " if told.get("answer_refused") else ""
    window = "REVIEW_CONTEXT_LIMIT — модель не принимает запрос по размеру; " if "tc-reviewer:canonical" in command else ""
    return (f"ревью кейсов ещё может ответить — ничего не отменяй, отмена выбрасывает проверку: {mend}выполни {command}; после принятого ревью снова finish. "
            f"Отмена (submit --abort; {window}REVIEW_UNUSABLE — ответа не получить) только когда ответить нечем, отказ в ответе — не повод")


def _refuse_unrecorded_drift(root: Path, attempt_id: str) -> None:
    """A drift file lying without its publication is a drift an ``ingest`` found and did not record.  ``finish`` does not compare the project
    with the baseline, so it does not close over it: ``ingest`` compares again.  Nothing to ask once the finalization is written, or of a
    rejection before the start."""
    from tools.run_closure import finalization_written
    from tools.run_receipts import is_published, read_attempt_receipt, receipt_target  # the owner, taken where it is read

    if not receipt_target(root, attempt_id, "resume-validation").exists() or is_published(root, attempt_id, "resume-validation") or finalization_written(root, attempt_id):
        return
    try:
        verdict = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["verdict"]
    except (KeyError, OSError, TypeError, ValueError):
        return  # no published result: the closure refuses by itself
    if verdict != "NOT_RUNNABLE":
        raise HostStop("RECEIPT_FILE_UNBOUND", f"RECEIPT_FILE_UNBOUND: файл receipts/{attempt_id}.resume-validation.json лежит без события журнала; ничего не записано",
                       "повтори ingest — он проверит файлы проекта заново")


def _execution_receipt_bound(root: Path, attempt_id: str) -> bool:
    """Whether the attempt has an execution receipt with its publication in the journal (only reads)."""
    from tools.run_receipts import read_attempt_receipt

    try:
        read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")
    except (KeyError, OSError, TypeError, ValueError):
        return False
    return True


def _refuse_run_of_full_delivery(args: Any) -> None:
    """status, report and finish of a run whose profile needs the automation (local-pilot-v1), in a delivery without it:
    refused at once, before any receipt of the automation is read; the refusal is journaled like any other."""
    from tools.run_store import moved_project_allowed, read_run

    run = getattr(args, "run", None)
    if execution_gate.mode_b_available() or not (isinstance(run, str) and re.fullmatch(r"[0-9a-f]{32}", run)):
        return
    try:
        with moved_project_allowed():
            profile = read_run(Path(args.project).resolve() / ".pilot-runs" / run)["manifest"].get("policy_profile")
    except (OSError, ValueError, KeyError, TypeError):
        return  # an unreadable run is the answer of the command itself
    if profile == execution_gate.LOCAL_PILOT:
        raise HostStop("MODE_B_NOT_IN_PACKAGE", f"прогон {run} сделан в режиме «Кейсы и автотесты», а в этой поставке нет режима автотестов")


def _finish_check(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, kind: str, abandon: str | None, manifest: Mapping[str, Any]) -> int:
    """``finish`` of a check run: its mark, never a terminal result (``check_run``) — no CSV, nothing accepted.  A check with no answer of its step is left by ``--abandon``, whatever the
    cause: there is nothing to close it with, and the run stands in the way of the next one."""
    answered = check_run.answered(state, attempt_id, check_run.shape_of(root))
    if abandon is not None and answered:
        raise HostStop("ABANDON_NOT_NEEDED", "прогон проверки закрывает finish без --abandon", _exact_fix("python -m tools.run_pipeline finish --project <project> --run <run_id>", project, root, attempt_id))
    if abandon is not None:
        _print({"status": "ok", "stage": "finish", "run_id": root.name, "left": _leave(root, attempt_id), "message": "прогон проверки оставлен без ответа её шага; простой scan того же запроса начнёт новый",
                "human_summary": check_run.NOT_CHECKED, "next_run": _closed_before_review(project, manifest)["next_run"]})
        return 0
    if not answered:
        raise HostStop("FINISH_FACT_UNDETERMINED", "проверка ещё не сделана: ответа её шага в прогоне нет",
                       _exact_fix("следующий шаг покажет python -m tools.run_pipeline status --project <project> --run <run_id>; если проверка ответить уже не может — оставь её: "
                                  "python -m tools.run_pipeline finish --project <project> --run <run_id> --abandon LEFT_BEFORE_REVIEW", project, root, attempt_id))
    hidden = check_run.restore_text(root, state, attempt_id)[1] if kind == "cases" else 0  # no «ready» without the file of the answer
    said, answers = (check_run.close_cases(root, state, attempt_id, hidden), None) if kind == "cases" else check_run.close_doc(root, state, attempt_id)
    _print({"status": "ok", "stage": "finish", "run_id": root.name, "attempt_id": attempt_id, **check_run.close(root, attempt_id), "exit_code": 0,
            "policy_profile": PROFILE_CASES_ONLY, "human_summary": said, **({"answers_file": answers} if answers else {}), **report_next(project, root)})
    return 0


@one_closure
def cmd_finish(args: Any) -> int:
    """Close the current attempt in one command — the same order and checks as the manual sequence."""
    _refuse_run_of_full_delivery(args)
    from tools.finalize_attempt import FinalizationError, finalize_durable_branch_attempt, finalize_durable_execution_attempt
    from tools.run_journal import derive_state
    from tools.requirements_file import write_requirements_file

    project = Path(args.project).resolve()
    root, run, state = _read_run_coordinate(project, args.run)
    if not state["attempts"]:
        raise HostStop("FINISH_FACT_UNDETERMINED", "the run has no attempt yet")
    attempt = state["attempts"][-1]
    attempt_id = str(attempt["attempt_id"])
    if kind := check_kind(run["manifest"]):
        return _finish_check(project, root, state, attempt_id, kind, getattr(args, "abandon", None), run["manifest"])
    # the branch is the journal's - the start event, or an execution receipt the journal binds (a NOT_RUNNABLE
    # execution has a receipt and no start); a bare file receipts/<attempt>.execution-receipt.json decides nothing
    executed = (any(event.get("attempt_id") == attempt_id and event["event_type"] == "EXECUTION_STARTED" for event in derive_state(root)["events"])
                or _execution_receipt_bound(root, attempt_id))
    refusal = None
    if not executed and attempt.get("state") != "TERMINAL":
        from tools.finalize_attempt import automation_next

        try:
            outcome, detail = automation_next(root, attempt_id)
            refusal = detail if outcome == "AUTOMATION_NOT_MATERIALIZABLE" else None
        except (KeyError, OSError, TypeError, ValueError):
            refusal = None
    abandon = getattr(args, "abandon", None)
    if abandon is not None and (executed or attempt.get("state") == "TERMINAL"):
        from tools import execution_gate

        # ingest only where the attempt is open after an execution start and the package has the execution; a closed
        # attempt is read with report/status
        closes_by_ingest = executed and attempt.get("state") != "TERMINAL" and execution_gate.execution_available()
        raise HostStop("ABANDON_NOT_NEEDED", "попытку закрывает ingest или она уже закрыта: --abandon не нужен",
                       _exact_fix("python -m tools.run_pipeline ingest --project <project> --run <run_id>" if closes_by_ingest else
                                  "попытка закрыта: итог — python -m tools.run_pipeline report --project <project> --run <run_id> "
                                  "(или status); следующий заход — next_run из ответа finish/status", project, root, attempt_id))
    if abandon == "LEFT_BEFORE_REVIEW":  # the run stays as it is; a plain scan of the request starts a new one
        if not _before_canonical_review(root, attempt_id):
            raise HostStop("ABANDON_NOT_NEEDED", "попытка уже дошла до ревью кейсов: LEFT_BEFORE_REVIEW только до него",
                           _exact_fix("python -m tools.run_pipeline finish --project <project> --run <run_id>", project, root, attempt_id))
        closed = _closed_before_review(project, run["manifest"])
        _print({"status": "ok", "stage": "finish", "run_id": run["manifest"]["run_id"], "left": _leave(root, attempt_id),
                "message": "прогон оставлен до ревью кейсов; простой scan того же запроса начнёт новый", "next_run": closed["next_run"],
                **write_requirements_file(root, stopped=True)})
        return 0
    from tools.orchestrate_test_case_revision import published_dir
    from tools.review_steps import close_pending_rework  # the review is loaded only where an attempt is closed

    published_dir(root)  # a published directory that leads out of the run: refused before the attempt is closed
    replaced = attempt.get("state") != "TERMINAL" and pack_replaced(root, attempt_id, state)  # asked while the run goes on: once it is closed only its own records are judged
    if not executed:
        from tools.finalize_attempt import NEW_RUN_FIX, finish_refusal

        try:
            if attempt.get("state") != "TERMINAL":
                finish_refusal(root, attempt_id, abandon)  # judged by the journal, before the write below
            close_pending_rework(root, attempt_id)  # the first review sent cases back and the rework is not over: r2 and the rejected cases are published now, once
        except FinalizationError as error:
            code, fix = str(error).split(":", 1)[0], _exact_fix(error.fix, project, root, attempt_id)
            if code == "FINISH_FACT_UNDETERMINED":  # an abandon that is not needed and a lost receipt keep their own way out
                _drift_stop(project, root, abandon)
                fix = _review_step_fix(project, root, fix)
            raise HostStop(code, str(error), fix) from error
        except (KeyError, TypeError, ValueError) as error:  # a rework that does not read (its receipt is not the answer's): status would lead back here
            _drift_stop(project, root, abandon)
            raise HostStop("FINISH_FACT_UNDETERMINED", f"закрыть доработку не удалось ({str(error).split(':', 1)[0][:80]})", _exact_fix(NEW_RUN_FIX, project, root, attempt_id)) from error
    if executed and attempt.get("state") != "TERMINAL":
        _refuse_unrecorded_drift(root, attempt_id)
    # the drift of the project before the closing: what ``status`` between the last submit and finish said; ingest compares an executed attempt itself
    drift = {} if executed or attempt.get("state") == "TERMINAL" else _status_drift(project, root, run["manifest"], attempt, True)
    try:
        closed = (finalize_durable_execution_attempt(root, attempt_id) if executed
                  else finalize_durable_branch_attempt(root, attempt_id, abandon))
    except FinalizationError as error:
        if not executed and str(error).startswith("FINISH_FACT_UNDETERMINED"):
            _drift_stop(project, root, abandon)
        if not executed and str(error).startswith("FINISH_FACT_UNDETERMINED") and _before_canonical_review(root, attempt_id):
            _print(_closed_before_review(project, run["manifest"]))
            return 2
        code = str(error).split(":", 1)[0] if str(error).startswith(("FINISH_", "ABANDON_")) else "FINALIZATION"
        fix = getattr(error, "fix", None) or (_INTERRUPTED_FIX if executed and not _execution_receipt_bound(root, attempt_id) else None)
        fix = _exact_fix(fix, project, root, attempt_id) if fix else None
        if fix and code == "FINISH_FACT_UNDETERMINED" and not executed:
            fix = _review_step_fix(project, root, fix)
        raise HostStop(code, str(error), fix) from error
    except (KeyError, TypeError, ValueError, OSError) as error:
        if not executed or _execution_receipt_bound(root, attempt_id):  # a file of the run that no event binds is no receipt
            if not executed:
                _drift_stop(project, root, abandon)
            raise
        raise HostStop("FINISH_FACT_UNDETERMINED", f"the started execution has no receipt yet ({error})", _INTERRUPTED_FIX) from error
    result = closed["result"]
    manifest = run["manifest"]
    from tools.run_report import review_notes_summary as _review_notes_summary  # the report is loaded only where a command says its words
    from tools.zephyr_template_export import built_at_finish, run_outcome_facts as _outcome_facts  # the file by the template, built where the set is closed; loaded where it is
    from tools.orchestrate_test_case_revision import close_without_verdict

    unreviewed = close_without_verdict(root, attempt_id)  # a run closed before the verdict leaves the UNREVIEWED file, never a CSV
    said = built_at_finish(project, root, _outcome_facts(project, root, attempt_id, manifest, state, True))  # the journal as ``finish`` read it before the closing
    answer = {
        "status": "ok", "stage": "finish", "run_id": manifest["run_id"], "attempt_id": attempt_id,
        "branch": "execution" if executed else "no-execution", "idempotent": bool(closed.get("idempotent")),
        **{key: result.get(key) for key in ("completion", "verification", "coverage", "accepted", "reason_code")},
        "exit_code": int(closed["exit_code"]), "policy_profile": manifest["policy_profile"],
        **{key: manifest[key] for key in ("requested_policy_profile", "execution_skipped") if key in manifest},
        **({"review_independence": result["review_independence"]} if "review_independence" in result else {}),
        **({"materialization_refusal": refusal} if refusal else {}),
        **({"unreviewed_files": unreviewed} if unreviewed else {}),
        **_quarantine_summary(root, attempt_id),
        **_review_notes_summary(root, attempt_id),
        **said,  # the journal as ``finish`` read it before the closing: its steps are the ones to judge; human_summary (cases only) and zephyr_file (either mode: the fields of Zephyr, the file by the template built here where it is set)
        **_defect_summary(project, root, attempt_id, manifest),
        **_answers_price(root, attempt_id, state, said),
        **_style_notes(project, root, attempt_id),
        **_report_mismatch(root, attempt_id),
        **_automation_split(root, attempt_id),
        **(write_requirements_file(root, stopped=True) if abandon is not None else {}),  # a stop by the agent: the file of the requirements says it
        **({"fix": "только если человек согласен на ревью в той же сессии, повтори scan этого запроса с --accept-self-review: "
                   + (_scan_command(project, manifest["scan_request"], extra=() if manifest["scan_request"].get("accept_self_review")
                                    else ("--accept-self-review",))
                      if isinstance(manifest.get("scan_request"), Mapping)
                      else "scan с теми же --module, --docs и --profile, что у этого прогона, и --accept-self-review")}
           if result.get("reason_code") == "INDEPENDENCE_UNVERIFIED" else {}),
        **_next_run(project, manifest, result.get("reason_code"), _window_closed(root, state, attempt_id, result.get("reason_code"))), **report_next(project, root), **drift,
    }
    if replaced and PACK_REPLACED not in (line := answer.get("human_summary") or ""):  # the last moment it is known: the report of the closed run has no record of it
        answer["human_summary"] = f"{line} {PACK_REPLACED}".strip()
    _print(answer)
    return int(closed["exit_code"])


def _moved_project_read(command: Any) -> Any:
    """A moved project's run is read, never rewritten: the permission covers the block of the command, its final check of the journal too."""
    @functools.wraps(command)
    def wrapper(args: Any) -> int:
        from tools.run_store import moved_project_allowed

        with moved_project_allowed():
            return command(args)
    return wrapper


@_moved_project_read
@one_closure
def cmd_report(args: Any) -> int:
    """Write the run report, the analyst questions and the files beside them (the page, the collection of the accepted set where it is missing); writes nothing in the journal."""
    _refuse_run_of_full_delivery(args)
    from tools.run_report import GUARANTEE, write_report

    project = Path(args.project).resolve()
    root, run, state = _read_run_coordinate(project, args.run, allow_moved=True)
    closed = bool(state["attempts"]) and state["attempts"][-1].get("state") == "TERMINAL"
    made: dict[str, Any] = {}
    lacks = lacking(project, run["manifest"]["run_id"]) if closed else (0, False)  # asked once: the report and the last words offer «дополни набор» by one answer
    written = {Path(path).name: path for path in write_report(project, run["manifest"]["run_id"], made, lacks[1])}
    ask = {"ask": _asked(project, run["manifest"], {key: made.get(key) for key in _OUTCOME}, written["report.md"], lacks)} if closed else {}
    _print(_with_moved_note({"status": "ok", "stage": "report", "run_id": run["manifest"]["run_id"], "report_md": written["report.md"], **ask,
                             "report_json": written["report.json"], "questions": written["questions-for-analyst.md"],
                             "guarantee": GUARANTEE, "warnings": []}, project, root))
    return 0


def cmd_select(args: Any) -> int:
    """v0.11 В1: take cases out of the accepted set of a closed run of cases (``case_selection``); no model, no journal."""
    _refuse_run_of_full_delivery(args)
    project = Path(args.project).resolve()
    with closure_cache():
        result = select(project, args.run, line=args.line, drop=args.drop, keep_all=args.keep_all, yes=args.yes)
    run_id = str(result["run_id"])
    after = report_next(project, project / ".pilot-runs" / run_id) if result.get("written") else {}  # the report and the page of before name the file of before
    if result.get("waiting_for") == "human" and args.line is None:  # the command of the «да» pins the run: «the newest» may be another by then; a line names its own
        again = f"{printed(sys.executable)} -m tools.run_pipeline select --project {printed(project)} --run {printed(run_id)}"
        after = {"after_yes": again + (" --keep-all --yes" if args.keep_all else f" --drop {printed(' '.join(args.drop.split()))} --yes")}
    _print({"status": "ok", "stage": "select", **result, **after})
    return 0


def cmd_triage(args: Any) -> int:
    """V6: the triage of the failed tests of a closed run of autotests (``failure_triage``); the agent makes the one model call, the journal is not touched."""
    _refuse_run_of_full_delivery(args)

    triage = execution_gate.load_mode_b("failure_triage")
    project = Path(args.project).resolve()
    root, run, state = _read_run_coordinate(project, args.run)
    try:
        with closure_cache(), as_recorded(root):
            result = triage.submit(project, root) if args.submit else triage.prepare(project, root)
            said = _defect_summary(project, root, str(state["attempts"][-1]["attempt_id"]), run["manifest"])  # the sides of the triage change the result of a defect
    except triage.TriageRefused as error:
        _print({"status": "error", "reason": error.code, "message": str(error), **({"fix": error.fix} if error.fix else {}), **({"diagnostics": error.rows} if error.rows else {})})
        return 2
    again = {"next_command": f"{printed(sys.executable)} -m tools.run_pipeline triage --project {printed(project)} --run {printed(args.run)} --submit"} if result["triage"] == "asked" else report_next(project, root)
    _print({"status": "ok", "stage": "triage", "run_id": args.run, **result, **said, **again})
    return 0


def cmd_defect_slot(args: Any) -> int:
    """V6: the one place the agent writes the text of a defect from the chat (``defect_source.slot``), and the scan that takes it."""
    project = Path(args.project).resolve()
    target = execution_gate.load_mode_b("defect_source").slot(project)
    named = target.relative_to(project).as_posix()
    _print({"status": "ok", "stage": "defect-slot", "defect_slot": named, "defect_path": str(target),
            "next_command": f"{printed(sys.executable)} -m tools.run_pipeline scan --project {printed(project)} --defect {printed(named)} --profile cases-and-autotests"})
    return 0


def _answers_price(root: Path, attempt_id: str, state: Mapping[str, Any], said: Mapping[str, Any]) -> dict[str, str]:
    """``human_summary`` of ``finish`` of a set built from a document the marking mostly retold: the person is offered the questions of the analyst, and an answer has a price."""
    if "zephyr_file" not in said or "human_summary" not in said:  # no set of cases: nothing to write anew
        return {}
    from tools.carry import paraphrase_counts  # lazy: the carry is loaded where the line is made
    from tools.run_report import rewrite_words  # lazy: the report is loaded where the line is made

    found = paraphrase_counts(root, attempt_id, state)  # the journal as ``finish`` holds it: the receipt is the plan's
    line = found and rewrite_words(found["verbatim"], found["total"])
    return {"human_summary": f"{said['human_summary']} {line}"} if line else {}


def _defect_summary(project: Path, root: Path, attempt_id: str, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """``human_summary`` of ``finish`` of a test from a description of a defect: what the run of the test says of it (``defect_source``, mode B)."""
    if not (manifest.get("scan_request") or {}).get("defect"):
        return {}
    try:
        receipt = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]
        execution, digest = receipt["payload"], receipt.get("digest")
    except (KeyError, OSError, TypeError, ValueError):
        execution, digest = {}, None  # the tests did not run
    lines = execution_gate.from_mode_b("defect_source", "report_lines")[0](project, root, execution, digest)
    if any("ту же команду" in line for line in lines) and (command := execution_gate.load("exec_commands").rerun_line(project, root, attempt_id)):
        lines = [*lines, command]  # the person may have closed the chat by the time the fix is made
    return {"human_summary": "\n".join(lines)}


def cmd_status(args: Any) -> int:
    _refuse_run_of_full_delivery(args)
    from tools.run_store import moved_project_allowed

    project = Path(args.project).resolve()
    # one block, so the run manifest is validated and the journal derived once; the answer is printed after
    # the block's final full journal check.
    with moved_project_allowed(), closure_cache():  # status of a moved project works (the final check of closure_cache too)
        result = _status_result(project, args.run) if args.run else _continue_result(project)
    _print(result if args.run else _with_usual_time(project, result))  # asked about one run, mid-way: the earlier runs are not read for a phrase
    return 0


def _scan_said(project: Path, run_root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """The answer of a scan with its step line: the person hears at once which step is first and how long a run takes here."""
    if line := step_line_of(run_root, payload.get("policy_profile"), payload.get("state"), (payload.get("next") or {}).get("stage")):
        payload["step_line"] = line
    if added := model_records.of_run(run_root):  # given no run, the code took the newest one: the person hears which
        payload["human_summary"] = f"Дополняю набор прогона {str(added['run_id'])[:8]}: допишу только то, чего в нём не хватает."
    return _with_usual_time(project, payload)


def _with_usual_time(project: Path, result: dict[str, Any]) -> dict[str, Any]:
    """Beside the step line of ``status`` and ``scan``: how long a run of this mode usually takes here, from the closed ones."""
    if result.get("step_line") and (minutes := open_runs.usual_minutes(project, result.get("policy_profile") == execution_gate.LOCAL_PILOT, str(result.get("run_id") or ""))):
        word = "минуты" if minutes % 10 == 1 and minutes % 100 != 11 else "минут"
        result["step_line"] += f" Здесь весь прогон обычно около {minutes} {word}."
    return result


def _left(root: Path) -> bool:
    """The run was left before the review, or its check is closed: the project may change after it."""
    from tools.model_records import left_attempt

    try:
        if check_run.kind_of(root):  # the journal is asked once more only of a check run: an ordinary run pays nothing for it
            state = derive_state(root)
            if state["attempts"] and is_checked(state["events"], str(state["attempts"][-1]["attempt_id"])):
                return True
        return bool(left_attempt(root))
    except (OSError, ValueError):
        return False


def _status_repair_files(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any]) -> dict[str, Any]:
    """The files of the tests or of the project that are no longer as the run left them, for an attempt a repair was offered at (its input is published): a person edited a test, the
    project moved.  The repair would work on other bytes and prepare refuses it; status says the way out, the closing.  Nothing for any other run; nothing is written."""
    from tools.run_receipts import publication_in  # only a run that was offered a repair is asked

    if publication_in(state, str(attempt["attempt_id"]), "repair-input") is None:
        return {}
    changed = execution_gate.from_mode_b("repair_circle", "files_changed")[0](project, root, str(attempt["attempt_id"]))
    return {"repair_files": changed} if changed else {}


def _status_result(project: Path, run_id: str, compare: bool = True) -> dict[str, Any]:
    root, run, state = _read_run_coordinate(project, run_id, allow_moved=True)
    attempt = state["attempts"][-1] if state["attempts"] else None
    # the drift of the project is a fact of the run, so it makes the state; a closed or left run is not changed by it (tools.stages)
    open_run = compare and attempt is not None and attempt.get("state") != "TERMINAL" and _moved_project_note(project, root) is None and not _left(root)
    # in a moved project the baseline binds the folder name and path of the scan, so the comparison would report a
    # drift of no file at all; the PROJECT_MOVED note says that the check is not made here

    def since_scan() -> dict[str, Any]:
        drift = _status_drift(project, root, run["manifest"], attempt) if open_run else {}
        drift.update(_status_repair_files(project, root, state, attempt) if open_run else {})
        if "drift" in drift and not drift["drift"].get("rules_changed"):  # of a run another version of the package froze nobody changed a file: no code of a changed file
            if found := _drift_code(root, state, str(attempt["attempt_id"]), drift["drift"]["changed"]):
                drift["drift"]["code"] = found
        return drift

    drift = since_scan()
    if (drift.get("drift") or {}).get("code") == "CONTEXT_DRIFTED":
        with as_recorded(root):  # for the names alone: the delta that names the tests of the package stands on the moved file; every check of the records below stays live
            drift = since_scan()
    code = (drift.get("drift") or {}).get("code")
    result = _durable_status(project, root, stage="status", **drift)  # next_action: mode B stops on any drift of its own, a cases-only run on a file of its context or on its CSV
    if result["state"] == "drift" and "drift" in result and not stops_on_drift(result.get("policy_profile")):
        result["drift"] = {**_drift_report(project, run["manifest"], result["drift"]["changed"], stops="files", updated=bool(result["drift"].get("rules_changed"))), **({"code": code} if code else {})}
    elif result["state"] != "drift" and "drift" in result:
        result["drift"] = {key: value for key, value in result["drift"].items() if key != "code"}  # a note refuses nothing: no code
    if result["state"] == "closure" and result.get("recovery") and "drift" in result:  # the circle answers the drift with the closing: no second way out (a new scan ends the run) beside it
        result["drift"] = {"changed": result["drift"].get("changed", [])}
    if added := model_records.of_run(root):  # «дополни набор»: who accepted what
        closed = attempt is not None and attempt.get("state") == "TERMINAL"
        with as_recorded(root) if closed else contextlib.nullcontext():  # a file edited after the closing is no part of the outcome
            judged = _accepted(root, str(attempt["attempt_id"])) if attempt is not None else None
        result["complement"] = {"from": added["run_id"], "review": complement.review_words(added, judged and judged[0], closed, bool(judged and judged[0]["accepted"] == len(judged[1].get("base_cases") or ())
                                                                                                                                and judged[0]["outcome"] == "PARTIAL"))}
    if attempt is not None:
        from tools.run_report import review_notes_summary as _review_notes_summary  # the report is loaded only where a command says its words
        from tools.zephyr_template_export import run_outcome_facts as _outcome_facts  # the outcome with the file by the template, as ``finish`` says it

        result.update(_review_notes_summary(root, str(attempt["attempt_id"])))
        result.update(_outcome_facts(project, root, str(attempt["attempt_id"]), run["manifest"], state, attempt.get("state") == "TERMINAL"))  # status writes nothing: its journal holds
        from tools.review_canaries import status_fields

        result.update(status_fields(root, str(attempt["attempt_id"]), result))  # the canaries of the review, REVIEW_UNRELIABLE
        from tools.run_report import left_out_named_line  # the report is loaded only where a command says its words

        if line := left_out_named_line(project, root, state, attempt["attempt_id"]):
            result["warnings"] = [*(result.get("warnings") or []), line]
        from tools.stand import drift_warning

        if (drift := drift_warning(project, root, attempt)) is not None:  # the module at a stand, the .skillsrc changed after the scan
            result["warnings"] = [*(result.get("warnings") or []), drift]
    if attempt is not None and attempt.get("state") == "TERMINAL":
        from tools.run_closure import read_terminal_result

        try:
            reason = read_terminal_result(root, str(attempt["attempt_id"])).get("reason_code")
            result.update(_next_run(project, run["manifest"], reason, _window_closed(root, state, str(attempt["attempt_id"]), reason)))
        except (KeyError, OSError, TypeError, ValueError):
            pass
    if result["state"] == "done" and (report := _current_report(root)):  # nothing is left to run: the person opens the report
        result["next"], result["waiting_for"], result["ask"] = {"verb": None, "stage": None}, "human", _asked(project, run["manifest"], _outcome_of(project, root, run["manifest"], state), report, lacking(project, run["manifest"]["run_id"]))
        result.pop("next_command", None)
    if attempt is not None and (line := step_line_of(root, result.get("policy_profile"), result["state"], (result.get("next") or {}).get("stage"), state)):
        result["step_line"] = line
    if open_run and result.get("waiting_for") == "human" and (result.get("next") or {}).get("stage") in REPAIR_STAGES and "repair_files" not in result:
        try:  # the question of the repair, not the command of its «да»: an agent that came back by status would start the repair without the person
            asked = execution_gate.load("exec_commands").repair_asked_again(project, run_id)
        except (HostStop, KeyError, OSError, RuntimeError, TypeError, ValueError):
            asked = None  # status never fails on it
        if asked is not None and "how" in asked:
            result.update(repair=asked, human_summary=asked["text"], next={"verb": None, "stage": None})
            result.pop("next_command", None)
    if attempt is not None:
        with as_recorded(root) if is_closed(state) else contextlib.nullcontext():  # a file edited after the run was closed is no fault of its receipts: as its report reads it
            code = receipts_warning(project, root, str(attempt["attempt_id"]), state)
    if attempt is not None and code:
        from tools.run_report import RECEIPT_WARNINGS

        result["warnings"] = [*result.get("warnings", []), f"{code}: {RECEIPT_WARNINGS[code]}"]
    return _with_moved_note(result, project, root)


def _continue_result(project: Path) -> dict[str, Any]:
    """«Продолжай» (``status`` with no ``--run``): the one unfinished run as its ``status``; several — the person chooses; none — the new scan offered, to run after a yes."""
    runs, unreadable = open_runs.found(project)
    unfinished = [run for run in runs if run.unfinished]
    if not execution_gate.mode_b_available():  # a delivery of cases only answers for no run with the automation
        of_full = [run for run in unfinished if run.full]
        unfinished = [run for run in unfinished if not run.full]
        if of_full and not unfinished:
            _refuse_run_of_full_delivery(SimpleNamespace(project=str(project), run=of_full[0].root.name))
    answers = []
    for run in unfinished[:open_runs.RUNS_SHOWN]:  # a status compares the files of the project: of the newest few only
        try:
            answers.append((run, _status_result(project, run.root.name)))
        except (HostStop, OSError, KeyError, TypeError, ValueError) as error:  # one run that does not answer does not block the others
            open_runs.refuse_busy(error)
            unreadable.append(run.root.name)
    answers = [pair for pair in answers if pair[1]["state"] != "scope_pause" or not open_runs.answered(pair[0], runs)]
    live = [pair for pair in answers if pair[1]["state"] != "drift" and "project_moved" not in pair[1]]
    answers = live or answers  # a run stopped by a changed file, or made in another folder, is no choice beside one that goes on
    if not answers and runs and runs[0].closed and _current_report(runs[0].root) is None:  # the report of the last run is still to be built
        answers = [(runs[0], _status_result(project, runs[0].root.name))]
    if len(answers) == 1 and len(unfinished) <= open_runs.RUNS_SHOWN:  # with more runs than are read, one that answers is still a choice
        return open_runs.with_unreadable(answers[0][1], unreadable)
    if answers:
        named = [run for run, _result in answers]
        commands = [f"{printed(sys.executable)} -m tools.run_pipeline status --project {printed(project)} --run {run.root.name}" for run in named]
        return open_runs.with_unreadable(open_runs.several(named, commands), unreadable)
    request = open_runs.offered([run for run in runs if not run.full or execution_gate.mode_b_available()])  # a delivery of cases has no step for a request with the automation
    try:
        command = _scan_command(project, request, extra=("--new-run",)) if request is not None else None
    except (HostStop, KeyError, TypeError, ValueError, AttributeError):  # a value no shell takes as it is, or a request of another shape: the document is asked for
        command = None
    return open_runs.with_unreadable(open_runs.no_open(request, command), unreadable)


_OUTCOME = ("check", "policy_profile", "acceptance", "execution_stats", "automation_split", "stops", "counts", "moved_run", "run_record_unread", "zephyr_gone", "base_stands", "unread_record", "format_hint")  # what ``status`` reads of the outcome; ``report`` hands the same of the facts it wrote


def _base_stands(project: Path, root: Path, acceptance: Mapping[str, Any] | None, document: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if model_records.of_run(root) is None:
        return None
    from tools.zephyr_template_export import base_stands  # where the file of a set lies is the export's: loaded by a run that complements another

    return base_stands(project, root, acceptance, document)


def _outcome_of(project: Path, root: Path, manifest: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any]:
    """The facts of a closed run ``run_outcome`` tells its outcome by, in the shape of the report: from the journal, never from ``report.json`` (a file anybody edits)."""
    if check_kind(manifest):
        return {"check": True}
    from tools.finalize_attempt import automation_split  # the closing is read only where a run is closed, as in ``status`` above
    from tools.run_closure import read_terminal_result  # the same
    from tools.run_report import moved_facts  # the same

    attempt = state["attempts"][-1]
    attempt_id = str(attempt["attempt_id"])
    ran = any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("kind") == "execution-receipt" and event.get("attempt_id") == attempt_id for event in state["events"])
    with as_recorded(root):  # a file of the project edited since is no part of the outcome
        try:
            terminal = read_terminal_result(root, attempt_id)
        except (KeyError, OSError, TypeError, ValueError):
            terminal = {"completion": "FATAL"}  # a closing that does not read accepts nothing
        try:
            execution = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]
        except (KeyError, OSError, TypeError, ValueError):
            execution = {}
        moved = moved_facts(project, root, attempt, ran, state["events"])
        found, reason, split = _accepted(root, attempt_id), terminal.get("reason_code"), None
        if reason == "AUTOMATION_PARTIAL":
            with contextlib.suppress(KeyError, OSError, TypeError, ValueError):
                split = automation_split(root, attempt_id)
        windowed = _window_closed(root, state, attempt_id, reason)
        evidence = terminal.get("evidence") or {}
        unread = unread_record(root, attempt_id, state) if found is None and evidence.get("authoritative_verdict") == VERDICT_ACCEPTED else None
    return {"policy_profile": manifest["policy_profile"], "acceptance": None if found is None else found[0], "zephyr_gone": None if found is None else gone_file(project, found[2]),
            "unread_record": unread, "base_stands": _base_stands(project, root, *(found or (None, None))[:2]), "execution_stats": execution.get("stats"), "automation_split": split,
            "stops": {"reason_code": reason, "window_closed": windowed}, "moved_run": moved, "run_record_unread": ran and not execution and not (moved and moved["changed"] != 0),
            "format_hint": None if moved and moved["changed"] != 0 else _style_notes(project, root, attempt_id).get("format_hint"),
            "counts": {"completion": terminal.get("completion"), "accepted": terminal.get("accepted"), "execution": execution.get("verdict") or terminal.get("verification"),
                       "automation": evidence.get("automation_accepted"), "review_verdict": evidence.get("authoritative_verdict")}}


def _asked(project: Path, manifest: Mapping[str, Any], outcome: Mapping[str, Any], report: str, lacks: tuple[int, bool]) -> str:
    """The one ask at the end of a finished run: what it came to and where the report is (``run_outcome.ask``), and — where requirements of an accepted set have no case — how many, with the word that writes them
    where it would be taken (*lacks*: ``lacking``); where another section of its document has a run — the word that makes one file of them."""
    count, taken = lacks
    hint = outcome.get("format_hint")  # autotests left in a project that checks the style: its ordinary build may stop on them
    return run_outcome.ask(outcome, report) + (f" {hint}." if hint else "") + (LACKING_ASK.format(count=count) if count else "") + (COMPLEMENT_ASK if taken else "") + (SECTIONS_ASK if open_runs.sections_beside(project, manifest) else "")


def _current_report(root: Path) -> str | None:
    """The report of the run where it is not older than what the run records after it: its journal and the person's choice of cases (``select``)."""
    from tools.case_selection import RECORD  # above this module: up the layers only inside a function

    report = root / "report.md"
    try:
        written = report.lstat().st_mtime_ns
        changed = max(path.lstat().st_mtime_ns for path in (root / "events.jsonl", root / RECORD) if path.exists())
    except (OSError, ValueError):
        return None
    return str(report) if written >= changed else None


status_result = _status_result  # the same facts for the next step of prepare and submit (tools.next_step)


def build_parser() -> JsonArgumentParser:
    parser = JsonArgumentParser(description="Deterministic helpers for the CLI-driven test-skills pack.")
    shared = argparse_parent()
    sub = parser.add_subparsers(dest="command", required=True)
    scan_parser = sub.add_parser("scan", parents=[shared])
    scan_parser.add_argument("--profile", type=profile_named, metavar="{cases-only,cases-and-autotests}", default=None,
                             help="P8a-1: default is what this package can do — cases-and-autotests with its execution files, else cases-only.")
    scan_parser.add_argument("--check", choices=("cases", "doc"),
                             help="v0.11: check a ready set of cases (with --cases and --docs) or a document (--docs); no case for Zephyr is written, nothing is accepted.")
    scan_parser.add_argument("--cases", help="FaT-IMP: a Zephyr CSV of ready test cases inside the project; autotests from them, without --docs")
    scan_parser.add_argument("--accept-self-review", action="store_true",
                             help="FaT-4b: the human accepts a reviewer in the same session, without a fresh context (marked SELF).")
    pause_flags = scan_parser.add_mutually_exclusive_group()
    pause_flags.add_argument("--no-pause", action="store_true",
                             help="FaT-P3: no stop after the context marker for the human to exclude requirements with gaps (kept in the run manifest).")
    pause_flags.add_argument("--pause", action="store_true",
                             help="C12: stop after the context marker to show it, whatever it holds — once, for this run (kept in the run manifest, not in the next scan command).")
    scan_parser.add_argument("--reference", default=None,
                             help="FaT-REF: a Zephyr Scale CSV of reference cases — compared with the new cases as a review hint")
    scan_parser.add_argument("--complement", metavar="RUN", nargs="?", const=complement.LAST,
                             help="«Дополни набор»: an accepted run of cases (without RUN — the newest one); the new run takes its set whole and writes only what it lacks.")
    scan_parser.add_argument("--new-run", action="store_true",
                             help="FaT-G: start a new run although an unfinished run of the same request exists.")
    if execution_gate.mode_b_available():  # a test from a description of a defect is of mode B
        scan_parser.add_argument("--defect", help="V6: a .md/.txt description of a defect inside the project; one case and its autotest from it alone (--docs only to compare)")
    if execution_gate.execution_available():  # the policy of failed generated tests is a flag of mode B, not of a delivery of cases
        scan_parser.add_argument("--disposition-policy", choices=("quarantine", "cleanup"),
                                 help="FaT-8: on FAIL quarantine failed methods (default) or clean every generated file as before.")
    status_parser = sub.add_parser("status", parents=[shared])
    finish_parser = sub.add_parser("finish", parents=[shared], help="Close the current attempt (FaT-4): the branch after ingest or a branch without execution.")
    finish_parser.add_argument("--run", required=True)
    finish_parser.add_argument("--abandon", choices=("STAGE_RETRY_EXHAUSTED", "ASSEMBLY_INVALID", "AUTOMATION_NOT_MATERIALIZABLE",
                                                     "LEFT_BEFORE_REVIEW"),
                               help="FaT-AB: close an automation chain that cannot go on, only where no other command closes it.")
    status_parser.add_argument("--run", help="Exact durable run ID; without it — the unfinished run of the project («продолжай»)")
    execution = execution_gate.load("exec_commands")  # exec (replaced), materialize and ingest exist only where their module does
    if execution is not None:
        execution.add_parsers(sub, shared)
    report_parser = sub.add_parser("report", parents=[shared], help="FaT-6: report.md/report.json and questions-for-analyst.md of the run, without project content.")
    report_parser.add_argument("--run", required=True, help="Exact durable run ID")
    select_parser = sub.add_parser("select", parents=[shared], help="Take cases out of the file of an accepted run of cases; without --yes it only says what it would do.")
    select_parser.add_argument("--run", help="Exact durable run ID; without it — the run the line names, else the newest accepted one")
    chosen = select_parser.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--line", help="The line the page of the acceptance puts together, as it is")
    chosen.add_argument("--drop", help="Numbers of the cases to take out: 25,26 or 25:дубль, 42.2 is a variant")
    chosen.add_argument("--keep-all", action="store_true", help="Return every case of the accepted set into the file")
    select_parser.add_argument("--yes", action="store_true", help="The person said yes to the words of the run without it")
    if execution_gate.mode_b_available():  # the place of a description of a defect taken from the chat, and the triage of failed tests: of mode B
        sub.add_parser("defect-slot", parents=[shared], help="V6: the one place to write the text of a defect from the chat; then scan --defect of it.")
        triage_parser = sub.add_parser("triage", parents=[shared], help="V6: what to read to tell who is at fault for the failed tests and where; --submit takes the answer.")
        triage_parser.add_argument("--run", required=True, help="Exact durable run ID")
        triage_parser.add_argument("--submit", action="store_true", help="Check the answer of the slot and record the verdicts")
    return parser


def argparse_parent():
    shared = JsonArgumentParser(add_help=False)
    shared.add_argument("--project", required=True)
    shared.add_argument("--target", type=typed_path)
    shared.add_argument("--module", help="Exact module ID from inventory/.skillsrc, not its filesystem path")
    shared.add_argument("--docs", type=typed_path, action="append", default=None)
    return shared


def _file_to_load(published: Published) -> tuple[str, str]:
    """``(the file the person loads now, the words of a file by the template that is not there)`` — where the project has a template, the file by it is built
    here, so the person need not ask for it; the decision of the file is ``zephyr_file``'s, as in every place."""
    from tools.zephyr_template_export import export_import_csv, zephyr_file  # the export is loaded only where a file by the template is built or named

    project, root = published.project, published.root
    if template_is_set(project):
        chosen = csv_path(published) if csv_path(published).is_file() else published.full
        try:
            export_import_csv(project, root.name, chosen)
        except (ZephyrTemplateError, KeyError, OSError, TypeError, ValueError):
            pass  # the state below says it is not built and how to build it
    found = zephyr_file(project, root, published.full)
    if found is None:
        return published.full.relative_to(project).as_posix(), ""
    if found.get("in_file") == 0:
        return None, f" {nothing_to_load(found['stayed'])}"
    return files_to_load(found)[0], f" {not_built_words(found, str, found.get('command'))}" if found["state"] == "set" else ""


def _to_load(path: str | None, not_built: str) -> str:
    """The end of the first phrase of ``select``: the file to load; a file by the template that is not there is named and not offered to load; no *path* — nothing is to be loaded."""
    if not path:
        return f".{not_built}"
    return f". Набор для импорта в Zephyr: {path}.{not_built}" if not_built else f" — грузите {path}."


def _said_of_a_repeat(published: Published, manifest: Mapping[str, Any]) -> str | None:
    """The words of ``finish`` and ``status`` after the choice: what to load depends on what was loaded before it; None where they do not read."""
    from tools.zephyr_template_export import run_outcome_facts  # the outcome with the file by the template, as ``finish`` says it

    return run_outcome_facts(published.project, published.root, published.attempt_id, manifest, published.state, True).get("human_summary")


def _unnamed_run(project: Path, choice: Choice | None) -> str:
    """The run of a choice given without one: the run the line of the page names, else the newest closed run of cases with an accepted set."""
    if choice is not None and choice.run is not None:  # the person's own words name the run: nothing is guessed beside them
        named = [root.name for root in run_roots(project) if len(root.name) == 32 and root.name.startswith(choice.run)]
        if len(named) != 1:
            raise SelectionRefused("SELECTION_OTHER_RUN", "прогона из этой строки в проекте нет")
        return named[0]
    for run_id in closed_cases(project):
        _refuse_moved(project, run_id)
        root, _run, state = read_run_coordinate(project, run_id)
        try:
            with as_recorded(root):
                published_set(project, root, state, csv=False)
        except SelectionRefused:
            continue
        return run_id
    raise SelectionRefused("SELECTION_NO_RUN", "в проекте нет закрытого прогона «Только кейсы» с принятым набором")


def select(project: Path, run_id: str | None, *, line: str | None = None, drop: str | None = None, keep_all: bool = False, yes: bool = False) -> dict[str, Any]:
    """``select`` of the pipeline: read the choice (the line of the page, the numbers of a phrase or «keep all»), say what it does and, with ``yes``, write it."""
    choice = None if keep_all else parse_line(line) if line is not None else parse_drop(drop or "")
    run_id = run_id or _unnamed_run(project, choice)
    _refuse_moved(project, run_id)
    root, run, state = read_run_coordinate(project, run_id)
    if check_kind(run["manifest"]):
        raise _not_accepted()  # a check run accepts nothing: it has no set to choose from
    if run["manifest"]["policy_profile"] != PROFILE_CASES_ONLY:
        raise SelectionRefused("SELECTION_MODE", "выбор кейсов пока только для «Только кейсы»")
    if not state["attempts"] or state["attempts"][-1]["state"] != "TERMINAL":
        raise SelectionRefused("SELECTION_NOT_CLOSED", "прогон ещё не закрыт: сначала finish")
    from tools.zephyr_template_export import files_by_template  # the export is loaded only where a file by the template is built or named
    with as_recorded(root):  # a closed run is read as it was recorded, as its export reads it
        published = published_set(project, root, state)._replace(by_template=functools.partial(files_by_template, project, root))
        if choice is None:
            answer = _keep_all(published, yes)
        else:
            labels, mark = page_numbers(published)
            total = len(published.document["test_cases"])
            if choice.run is not None:
                if choice.run != root.name[:8]:
                    raise SelectionRefused("SELECTION_OTHER_RUN", "это строка другого прогона")
                if choice.mark != mark or choice.total != total - len(choice.drop):
                    raise SelectionRefused("SELECTION_OTHER_SET", "набор изменился после того, как открыта страница")
            if choice.run is not None and not choice.drop:  # «весь основной набор» of the page: every case back, as «keep all»
                choice, answer = None, _keep_all(published, yes)
            else:
                dropped = resolve(published.document, labels, choice)
                removed = in_order(published.document, list(dropped))
                answer = {"dropped": [labels[case_id] for case_id in removed], "written": yes}
                if not yes:
                    _record, before, _derived = _previous(published)
                    rows = derive(published, removed)[2]
                    run_said = "" if choice.run is not None else f"Прогон {root.name[:8]}, в наборе {total} {_cases(total)}. "  # a phrase carries no mark of the page: the human sees which run it is
                    return {**answer, "run_id": run_id, "waiting_for": "human", "human_summary": run_said + asked_first(published, labels, dropped, before, rows)}
                write_choice(published, dropped, removed)
    if not answer["written"] and not answer.get("already"):
        if not yes and choice is None and line is None and "Записать?" in answer["human_summary"]:  # «keep all» of a phrase: it asks, and names its run
            answer = {**answer, "waiting_for": "human", "human_summary": f"Прогон {root.name[:8]}. {answer['human_summary']}"}
        return {**answer, "run_id": run_id}
    path, not_built = _file_to_load(published)
    beside = ""
    if published.resaved and path != published.full.relative_to(project).as_posix():
        from tools.zephyr_template_export import resaved_words  # as ``_file_to_load``

        beside = f" {resaved_words([published.full.name])}"
    with as_recorded(root):
        repeat = _said_of_a_repeat(published, run["manifest"])
        found = applied(project, root, state)
    if choice is None:
        left, head = answer.pop("left", None), "Все кейсы и так в файле" if answer.pop("already", False) else "Все кейсы снова в файле"
        kept = f" Изменённые руками файлы не трогаю: {', '.join(left)}." if left else ""
        return {**answer, "run_id": run_id, **({"file": path} if path else {}),
                "human_summary": f"{head}. {repeat}{beside}{kept}" if repeat else f"{head}{_to_load(path, not_built)}{beside}{kept}"}
    if not found or "csv" not in found:
        raise SelectionRefused("SELECTION_FILE_FOREIGN", "файл выбора не записался тем, что собрал пакет")
    if repeat:
        return {**answer, "run_id": run_id, "file": path, "human_summary": f"Готово. {repeat}{beside}"}
    stayed = f" {STAYED.format(count=found['stayed'])}" if found["stayed"] and found["kept"] else ""
    load = (f", в файле {found['kept']} из {found['total']} {_of_cases(found['total'])}{_to_load(path, not_built)}{stayed}" if found["kept"] or not found["stayed"]
            else f". {nothing_to_load(found['stayed'])}")
    return {**answer, "run_id": run_id, "file": path, "human_summary": (f"Готово: сняты {listed(found['dropped'], found.get('titles'))}{load}"
                                                      f"{beside} Набор, принятый ревью, не изменён. Вернуть — «верни все кейсы».{_restored_words(found['restored'], keyed_stay=found['keyed_stay'])}")}


MOVED_ON = "Документ или код изменились после того прогона. Сначала обычный повтор, потом «дополни набор»."
CODE_FOLDER_SAID = "если код для кейсов нужен, назовите папку: «Код: <папка>»"  # the way out of ``module:foreign`` a person can say
TAKEN = ("--docs", "--module", "--profile", "--target", "--cases", "--check", "--reference", "--pause")  # what a complement takes from its source: not given beside --complement


def _named_source(project: Path, run_id: str) -> tuple[str, dict[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    """``(the run, *read_source of it)``; ``LAST``: the newest closed run of cases that is a source."""
    if run_id != LAST:
        return (run_id, *read_source(project, run_id))
    from tools.open_runs import closed_cases  # lazy: up the layers

    for found in closed_cases(project):
        try:
            return (found, *read_source(project, found))
        except ComplementRefused as refused:
            if refused.cause == "export" and refused.has_set:  # the newest set of the person is that one: an older run is not what they ask of
                raise
    raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} В проекте такого прогона нет.")


def _settings_alone(project: Path, source: Mapping[str, Any], changed: set[str]) -> bool:
    """Whether the files *changed* since the scan of *source* are ``.skillsrc`` alone, or it and the template of Zephyr it names, new since then: both put back, the set is taken again."""
    from tools.run_journal import frozen_baseline, frozen_inventory  # as ``changed_by_the_template``

    if changed == {".skillsrc"}:
        return True
    try:
        named = read_template(project, json.loads((project / ".skillsrc").read_bytes())["projection"]["zephyr"]["template"]).path
        files = frozen_inventory(project, source["root"], str(frozen_baseline(source["root"], source["attempt"])["inventory_digest"]))["files"]
        return changed == {named, ".skillsrc"} and all(row["project_path"] != named for row in files)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def _moved_on(project: Path, source: Mapping[str, Any]) -> str | None:
    """Why the set of *source* is not taken as the project is now — the words of the refusal; None where it is taken."""
    from tools.run_scan import baseline_check  # lazy: a command module is a layer above this one

    module = str(source["attempt"].get("module"))
    try:
        found = {} if source["drift"] else baseline_check(project, source["root"], source["attempt"], project if module == "." else project.joinpath(*module.split("/")), of_status=True)
    except (OSError, KeyError, TypeError, ValueError):
        found = {}
    if found.get("rules_changed"):  # a file the rules of this version read otherwise: nobody edited anything
        return UPDATED
    settings = False
    if found.get("status") != "UNCHANGED" and not (found.get("changed") and changed_by_the_template(project, source, found["changed"])):
        settings = _settings_alone(Path(project), source, set(found.get("changed") or ()))
        if not settings:
            return MOVED_ON
    if model_inputs.skill_pack_digest() != source["pack"]:  # before the settings: put back, they would not help
        return UPDATED
    return SETTINGS if settings else None


def adopt(project: Path, args: Any) -> None:
    """``scan --complement RUN``: every condition on the source before a run is made (reads only), then the request of the source as the request of the new run."""
    given = [flag for flag in TAKEN if getattr(args, flag[2:], None)]
    if given:
        raise HostStop("INVALID_ARGUMENT", f"argument error: с --complement не даются {', '.join(given)}: всё берётся из того прогона", "scan --project <проект> --complement <RUN>")
    last = str(args.complement) == LAST  # the run is the package's choice: a refusal names it
    try:
        run_id, source, request, effective = _named_source(project, str(args.complement))
    except ComplementRefused as refused:
        stop = HostStop(refused.code, refused.said, cause=refused.cause)
        stop.run = refused.run
        raise stop from refused
    if why := _moved_on(project, source):
        stop = HostStop(CHANGED, f"Прогон {run_id[:8]}: {why}" if last else why, cause={UPDATED: "updated", SETTINGS: "settings"}.get(why, "moved" if last else ""))
        stop.run = run_id if last else ""
        raise stop
    args.docs, args.module, args.target, args.reference = list(request.get("docs") or []), request.get("module"), request.get("target"), request.get("reference")
    args.profile, args.no_pause = PROFILE_CASES_ONLY, True  # the scope is the source's: nothing to stop for; a consent to a review in the same session is of this run alone
    args.complement = {"run_id": run_id, "base_digest": effective["document_digest"], **_review_of(project, source),
                       **({"rewrite": again} if (again := _rewrites(project, source, effective)) else {})}  # frozen: a choice made while the run goes changes nothing in it


def _rewrites(project: Path, source: Mapping[str, Any], effective: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What the person's choice of the source leaves to be written anew (``complement.rewrites``); nothing where the source has no choice that applies."""
    chosen = applied(project, source["root"]) or {}
    return complement.rewrites(effective["document"], chosen["named"]) if chosen.get("named") else []


def _review_of(project: Path, source: Mapping[str, Any]) -> dict[str, Any]:
    """What the report of the source says of its review, frozen into the manifest: ``base_review`` — ``fresh`` or ``self``, ``self`` where it does not say or does not read; ``base_canaries`` — what
    the planted errors said of it, of the weaker one where the source is a complement itself."""
    from tools.run_report import build_report  # lazy: run_report imports this module

    try:
        with closure_cache(), as_recorded(source["root"]):
            report = build_report(project, str(source["run_id"]))[0]
        said, measured = report["review"], [report.get("review_canaries") or {}, *([report["complement"].get("base_canaries") or {}] if report.get("complement") else [])]
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return {"base_review": "self"}
    weaker = next((row for row in measured if set_trust.weak(row)), measured[0])
    return {"base_review": "fresh" if said and "SELF" not in said else "self", "base_canaries": {"status": str(weaker.get("status") or "NONE"), "seeded": int(weaker.get("seeded") or 0), "caught": int(weaker.get("caught") or 0)}}


def lacking(project: Path, run_id: str) -> tuple[int, bool]:
    """``(how many requirements of the accepted set of the run have no case, whether «дополни набор» would write them now)``; ``(0, False)`` where a run of this kind is no source of it."""
    try:
        source, _request, effective = read_source(project, run_id)
        count = len(choice(effective["document"], _rewrites(project, source, effective))["needs"])
        return count, bool(count) and not _moved_on(project, source)  # the word is offered only where ``adopt`` would not refuse it
    except (OSError, KeyError, TypeError, ValueError):  # ``ComplementRefused`` among them: a run that is no source gets no offer
        return 0, False


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    _ARGS[:] = [args]
    commands = {
        "scan": cmd_scan,
        "status": cmd_status,
        "finish": cmd_finish,
        "report": cmd_report,
        "select": cmd_select,
        "triage": cmd_triage,
        "defect-slot": cmd_defect_slot,
    }
    execution = execution_gate.load("exec_commands")
    if execution is not None:
        commands.update(execution.COMMANDS)
    try:
        from tools.scope_pause import reading_for  # loaded once a command runs, as the modules the commands load

        with reading_for(getattr(args, "project", None)):  # the files of questions of the project tell the package's lines in a file of answers
            return commands[args.command](args)
    except Exception as error:
        from tools.skillsrc_manifest import SkillsrcError

        if isinstance(error, HostStop):
            _print({"status": "error", "reason": error.code, "message": str(error), **({"fix": error.fix} if error.fix else {}), **_cause_of(error)})
            return 2
        if isinstance(error, SkillsrcError):
            _print({"status": "error", "reason": error.code, "message": str(error), **({"fix": error.fix} if error.fix else {})})
            return 2
        if isinstance(error, RuntimeError):
            payload: dict[str, Any] = {"status": "error", "reason": str(error)}
            code = getattr(error, "code", None)
            if isinstance(code, str) and code:
                payload["reason"] = code
                payload["message"] = str(error)
                if isinstance(error, execution_gate.ModeBMissing):
                    payload["fix"] = fix_for(code)
            _print(payload)
            return 2
        if isinstance(error, (FileNotFoundError, ValueError)):
            # the refusal's own code (CODE: prefix) and fix, like the branch below; INPUT_INVALID otherwise
            from tools.json_cli import error_code_prefix, error_fields

            fields = error_fields(error)
            code = getattr(error, "code", None) or error_code_prefix(fields["message"]) or "INPUT_INVALID"
            cause = _cause_of(error)
            if code == "INPUT_INVALID" and args.command in ("report", "status", "finish"):  # they take no file of their own: what cannot be read is the run's
                fields, cause = {**fields, "fix": RUN_RECORD_FIX}, {"cause": "run-record"}
            _print({"status": "error", "reason": code, **fields, "code": code, **cause})
            return 2
        if isinstance(error, (KeyError, TypeError, OSError)):
            # a JSON answer with the code instead of a traceback; an OSError names its file
            from tools.json_cli import error_fields

            fields = error_fields(error)
            _print({"status": "error", "reason": fields["code"], **fields})
            return 2
        # any other error is still a JSON answer, never a traceback the agent cannot read
        # the message is cut: an exception may carry a piece of a file, and the package prints no more than it needs
        _print({"status": "error", "reason": "INTERNAL", "message": f"{type(error).__name__}: {str(error)[:500]}",
                "fix": "сообщите разработчикам пакета вывод этой команды"})
        return 2


# Public names for the execution files: the same objects under names without an underscore; a rename of the private name is then
# a rename here, in one place.
print_payload = _print
drift_report = _drift_report
automation_split_fields = _automation_split
defect_summary = _defect_summary


if __name__ == "__main__":
    # the execution commands and the tests take ``tools.run_pipeline``; run as ``__main__`` this file is a module of its own
    # (its own ``_print``, ``_PRINTED``), so hand over to the imported module — one ``main``
    from tools.run_pipeline import main as _main

    raise SystemExit(call_trace.run("run_pipeline", _main))  # TRASSA_TRACE=1: the line of this command in the trace of its run
