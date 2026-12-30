"""Where a run stands and what is next: from its facts the ``state``, who is waited for, the verb and the command of ``next`` (:func:`durable_status`), the run ``init`` makes,
the run that is still open for the same request, and the answer of ``scan``.

Above ``run_scan``, that computes the inputs, the documents and the context of a run and knows no state.  Nothing here prints or decides an exit code: that is ``run_pipeline``."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import execution_gate
from tools.change_check import START
from tools.command_text import HostStop, printed
from tools.doc_sections import SECTION_JOIN, outside_digest
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT
from tools.project_inventory import LARGE_ADVICE, large_sources_words
from tools.run_facts import durable_status_facts as _durable_status_facts
from tools.open_runs import left_mark as _left_mark
from tools.run_scan import (
    docs_full as _docs_full,
    read_skillsrc_binding as _read_skillsrc_binding,
    scan_cut as _scan_cut,
    secret_warnings,
    twin_heading_warnings,
)
from tools.run_store import run_project_move, scan_command as _scan_command
from tools.stages import next_action, model_id_advice, slot

def _durable_status(project: Path, run_root: Path, *, stage: str, status: str = "ok", **extra: Any) -> dict[str, Any]:
    """The facts of the run and, from them, its ``state``, who is ``waiting_for`` and the ``next`` verb (``tools.stages``)."""
    from tools.run_store import read_run

    result = _durable_status_facts(project, run_root, stage=stage, status=status, **extra)
    cut = left = scope = apart = None
    if result.get("attempt_id") is not None:
        try:  # the scan request of the run, to see a scan that was cut
            request = read_run(Path(run_root))["manifest"].get("scan_request")
        except (KeyError, OSError, TypeError, ValueError):
            request = None
        cut = _scan_cut(Path(run_root), request if isinstance(request, Mapping) else None)
        left = _left_mark(Path(run_root)) is not None  # a left run goes nowhere; the plain scan of its request starts anew
        if result.get("after_marker"):
            state = _state_of(Path(run_root))  # one read for the stop and for the words of the disagreements
            scope = _scope_pause(Path(run_root), str(result["attempt_id"]), state)
            apart = _differences(Path(run_root), str(result["attempt_id"]), state, stopped=scope is not None) if state is not None else None
            if state is not None and isinstance(request, Mapping) and request.get("defect") and (said := _understood(Path(run_root), str(result["attempt_id"]), state)):
                result["defect_text"] = said
        if cut is not None and not left:  # nothing goes on from half a context
            result["scan_incomplete"] = f"scan оборван: записано {cut}; повтори тот же scan (scan_command) — он достроит недостающее в этом прогоне"
        if (left or cut is not None) and isinstance(request, Mapping):  # after /clear the flags of the request are nowhere else
            result["scan_command"] = _scan_command(project, request, extra=("--new-run",) if left else ())  # a left run: the command finish printed
        if left:
            result["attempt_note"] = "прогон оставлен до ревью кейсов: попытка в журнале не закрыта, итога нет — следующий шаг scan_command"
        note = _scope_mismatch(Path(run_root), str(result["attempt_id"]))
        if note:
            result["scope_warning"] = {"code": "SCOPE_DECISION_MISMATCH", "detail": note}
    result.update(next_action({**result, "scan_cut": cut, "left": left, "scope_pause": scope is not None,
                                 "scope_answer": Path((scope or {}).get("answer_slot", "")).is_file()}))
    result.update(scope or {})
    if apart:
        result["differences_text"] = apart  # said once the marking stands, the run does not stop for it
    bare = False  # the stage of next is the role of the table, no step id: prepare and submit refuse it, so no command is printed
    if result["state"] in ("marker", "check", "generator", "review", "automation", "automation_review"):  # the id of the step (with the revision), the slot and the size: from the steps of the stage
        from tools.stage_steps import stage_status

        table = result["next"]
        try:
            result.update(stage_status(Path(run_root), {"marker": "context-marker", "check": "check", "generator": "tc-generator", "review": "tc-reviewer", "automation": "tc-to-autotest",
                                                                  "automation_review": "autotest-reviewer"}[result["state"]]))
        except (OSError, KeyError, TypeError, ValueError):  # a plan that cannot be made leaves the verb of the table
            pass
        bare = result["next"] is table
        if str((result.get("next") or {}).get("stage") or "").endswith(":repair"):  # an attempt left open for the repair: finish closes it by the result of the first run, whenever the person says
            result["close_now"] = next_command(project, Path(run_root), {"verb": "finish", "stage": None})
            if result["next"].get("stage") == "tc-to-autotest:repair" and result["next"].get("verb") == "prepare" and result.get("waiting_for") != "model":  # the question stands and the person has not said yes: the agent does not begin the repair on its own; after the prepare the word is given
                result["waiting_for"] = "human"
    for gone in ("next_step", "after_marker", "last_confirmed_stage", "repair_circle", "repair_files"):  # the state says it
        result.pop(gone, None)
    again = result.get("waiting_for") == "model" and result["next"].get("verb") == "prepare"  # the request is open: its repeat takes no flag of a reuse
    beside = "ready" in result if result["state"] == "marker" else None  # the plan of the parts said it: no command below makes the plan again
    searched: dict[str, Any] = {}  # the earlier runs are searched once for the step of next and the rows of ready
    if not bare and (said := _next_command(project, Path(run_root), result["next"], result.get("abandon"), result.get("reuse"), again, beside, searched)) and (command := said[0]):
        result["next_command"] = command + (" --transport-attempts 2" if result.get("answer_refused") else "")  # the answer before was refused: this one is the retry
        if said[1]:
            result["carry_reason"] = said[1]  # the plan of a repeat is asked in full: why no case is carried
        if said[2]:
            result["reuse_note"] = said[2]  # the run the call is repeated from was left before the review of its cases
        if advice := model_id_advice(result):
            result["next_command_add"] = advice
    if not bare and result.get("ready"):  # limits.parts_at_once above 1: each part that may go now comes with its own command, built as the command of next
        result["ready"] = [{**row, **({"next_command": command + (" --transport-attempts 2" if row.get("answer_refused") else "")}
                                      if (command := _next_command(project, Path(run_root), row, None, result.get("reuse"), beside=beside, searched=searched)[0]) else {})} for row in result["ready"]]
    return result


def next_command(project: Path, run_root: Path, step: Mapping[str, Any], abandon: str | None = None, reuse: Mapping[str, Any] | None = None) -> str | None:
    """The command of ``next`` to copy as it is: prepare and submit live in ``tools.api``, finish and report in ``tools.run_pipeline``.  *reuse*: the suggestion the scan made."""
    return _next_command(project, run_root, step, abandon, reuse)[0]


_MOVED_SOURCE = "папку проекта переносили, кейсы прежнего прогона не переносятся"


def _next_command(project: Path, run_root: Path, step: Mapping[str, Any], abandon: str | None = None,
                  reuse: Mapping[str, Any] | None = None, again: bool = False, beside: bool | None = None,
                  searched: dict[str, Any] | None = None) -> tuple[str | None, str | None, str | None]:
    """:func:`next_command`, for the plan that carries no case from an earlier run the reason, and the words of a source left before its review — one search of the
    earlier runs gives all.  *beside*: whether the step goes beside others, where the caller has the plan (:func:`_beside_others` makes it)."""
    verb, stage = step.get("verb"), step.get("stage")
    if verb in ("prepare", "submit") and stage:
        from tools.carry import reuse_advice

        flag, reason, note = ("", None, None) if again else reuse_advice(run_root, verb, stage, reuse, searched)
        if flag and run_project_move(project, run_root.parent / flag.split()[-1].strip('"')):  # prepare would refuse it: status reads such a run, prepare does not
            flag, reason, note = "", _MOVED_SOURCE if stage == "plan" else None, None
        if verb == "submit" and not (_beside_others(project, run_root, str(stage)) if beside is None else beside):
            flag += " --follow"
        return f"{printed(sys.executable)} -m tools.api {verb} --run-root {printed(run_root)} --stage {printed(stage)}" + flag, reason, note
    if verb in ("finish", "report"):
        return f"{printed(sys.executable)} -m tools.run_pipeline {verb} --project {printed(project)} --run {printed(run_root.name)}" + (f" --abandon {abandon}" if abandon and verb == "finish" else ""), None, None
    return None, None, None


_PARTS = ("context-marker:requirements", "context-marker:batch-", "tc-generator:BATCH-")


def _beside_others(project: Path, run_root: Path, stage: str) -> bool:
    """Whether the answer of *stage* is a part that a subagent takes beside others (``limits.parts_at_once`` above 1; a part of the marker — where its plan names what is ready):
    the steps behind it are the lead's, so its command names no ``--follow``.  A run that does not read says no."""
    if not stage.startswith(_PARTS):
        return False
    from tools.step_limits import run_parts_at_once  # read only for a part of a step, and the budgets load the journal

    state = _state_of(run_root)
    try:
        if stage.startswith("context-marker:"):
            from tools.step_size import plan  # the same: the marker alone

            return "ready" in plan(run_root)
        return state is not None and run_parts_at_once(project, run_root, state, str(state["attempts"][-1]["attempt_id"])) > 1
    except (OSError, KeyError, TypeError, ValueError, IndexError):
        return False


def _scope_mismatch(run_root: Path, attempt_id: str) -> str | None:
    """Once the plan is published the scope is its ``out_of_scope``; a ``scope-decision.json`` that says another thing is named.  Only reads."""
    from tools import scope_pause

    try:
        published = scope_pause.published_scope(run_root, attempt_id)
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return published["note"] if published is not None and published["mismatch"] else None


def _state_of(run_root: Path) -> Mapping[str, Any] | None:
    """The state of the run, or None where it does not read."""
    from tools.run_journal import derive_state  # read at the call, as in every function here

    try:
        return derive_state(run_root)
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def _differences(run_root: Path, attempt_id: str, state: Mapping[str, Any], *, stopped: bool = False) -> str | None:
    """The words said once before the plan: how the file of answers was read (``scope_pause.answers_read``; a run that *stopped* says it in the words of the stop), then the places where the code does
    one thing and the document says another (``scope_pause.differences_of``).  Only reads; a run that does not read says nothing here."""
    from tools import scope_pause  # the words read the documents of the run through the journal: only for a run that has a marking

    try:
        heard = None if stopped else scope_pause.answers_read(run_root, attempt_id, state)
        return "\n".join(filter(None, (heard, scope_pause.differences_of(run_root, attempt_id, state)))) or None
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def _understood(run_root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """«Понял так: …» of a run made from a description of a defect (``defect_source.understood``, mode B).  Only reads; a run that does not read says nothing here."""
    try:
        return execution_gate.from_mode_b("defect_source", "understood")[0](run_root, attempt_id, state)
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def _scope_pause(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """After the marker the plan of the batches waits for the human's answer on the gaps of the marker.  Only reads; ``None`` until the
    marker has gaps, the human has not answered and the run keeps its pause."""
    from tools import scope_pause

    try:
        scope = scope_pause.scope_state(run_root, attempt_id, state)
    except scope_pause.ScopeRefused as error:  # a decision file that is not the human's answer: fail closed, say so
        return {"scope_warning": {"code": error.code, "detail": str(error)}}
    except (OSError, KeyError, TypeError, ValueError):
        return None
    if not scope["pending"]:
        return None
    return {"pause_reasons": scope_pause.reason_texts(scope["reasons"]), **scope_pause.gap_summary(scope["gaps"] if scope.get("fresh") is None else scope["fresh_gaps"]),
            "answer_slot": str(slot(run_root, "scope"))}


def _execution_skipped(project: Path, args: Any) -> dict[str, str] | None:
    """``{"reason", "fix"}`` when the module of a local-pilot request cannot be built and tested by the package (the reasons are those of the plan of ``scan``)."""
    from tools.init_skillsrc import InitError, NeedsInput
    from tools.scan_plan import lowering, mode_stop, run_modules, select_module, skipped_of
    from tools.skillsrc_manifest import SkillsrcError

    try:
        modules = run_modules(project, getattr(args, "module", None))  # the one answer of the plan: the module the file lacks is added
    except (NeedsInput, InitError, SkillsrcError, OSError, ValueError, KeyError, TypeError):
        return None  # .skillsrc and discovery problems are reported by the scan itself
    module, _problem = select_module(modules, getattr(args, "module", None))
    if module is None:
        return None
    if (stop := mode_stop(module, project)) is not None:  # a project of documents, a language with no autotests: refused, not lowered
        raise HostStop(*stop)
    found = lowering(project, module)
    return skipped_of(found) if found else None


def _scan_disposition_policy(project: Path, args: Any) -> str | None:
    """``cleanup`` when this scan asks for the old FAIL cleaning; the flag beats `.skillsrc`, read only here."""
    flag = getattr(args, "disposition_policy", None)
    if flag is not None:
        return "cleanup" if flag == "cleanup" else None
    from tools.skillsrc_manifest import SkillsrcError, load_skillsrc

    try:
        document = load_skillsrc(project / ".skillsrc")  # .skillsrc is a JSON object
    except (OSError, SkillsrcError):
        return None
    return "cleanup" if document.get("disposition_policy") == "cleanup" else None


def _outside_digests(project: Path, docs: list[str] | None) -> dict[str, str]:
    """``{path: the digest of what its sections hide}`` (:func:`outside_digest`) of each file --docs takes by section: a later run carries the cases over an edit inside them only."""
    if not any("#" in doc for doc in docs or ()):
        return {}
    entries, _raw, texts = _docs_full(project, docs)
    found = {row["path"]: outside_digest(texts[row["path"]], row["section"].split(SECTION_JOIN)) for row in entries if "section" in row}
    return {path: digest for path, digest in found.items() if digest is not None}


def _section_reuse_warnings(project: Path, docs: list[str] | None, reuse: Mapping[str, Any]) -> list[str]:
    """One line for the human on a repeat of a document taken by section: whether the cases of the earlier run can go on."""
    cases = reuse.get("cases") or {}
    if cases.get("code") == "SECTION_DOC_EDITED":
        return [str(cases["reason"])]
    if cases.get("code") == "DOC_EDITED_LATER" and _outside_digests(project, docs):
        return ["Правка внутри названных разделов переносу не мешает: кейсы требований, чей текст не менялся, могут перенестись без модели — какие именно, скажет next после разметки."]
    return []


def _init_skillsrc_run(project: Path, args: Any, scan_request: Mapping[str, Any] | None = None) -> tuple[Mapping[str, Any], dict[str, Any]]:
    from tools.init_skillsrc import ensure_skillsrc
    from tools.run_journal import create_lowered_run, create_run
    from tools.skillsrc_manifest import skillsrc_review_self as _skillsrc_review_self

    binding = None
    if (project / ".skillsrc").is_file():
        binding = _read_skillsrc_binding(project / ".skillsrc")[0]  # an input that is refused is refused before the run exists — no orphan run without MODULE_SELECTED
    profile = getattr(args, "profile", PROFILE_LOCAL_PILOT)
    asked = {"autotests": profile == PROFILE_LOCAL_PILOT, "code": getattr(args, "target", None)}  # before the lowering: a request for autotests keeps its questions
    planned = getattr(args, "plan_mode", None)  # the plan of the scan has worked the mode out: the run takes it as it is (a run made without a plan works it out)
    skipped = (planned["skipped"] if planned else _execution_skipped(project, args)) if profile == PROFILE_LOCAL_PILOT else None
    if skipped is not None:
        # no build facts — the cases still run; the run says it is cases-only and what to fix for execution.
        profile = PROFILE_CASES_ONLY
        args.profile = profile
    authorization = {"request_id": f"scan-{uuid.uuid4().hex[:12]}", "execution_requested": profile == PROFILE_LOCAL_PILOT}
    if getattr(args, "accept_self_review", False) or _skillsrc_review_self(project):  # the flag, or .skillsrc review.self: true
        authorization["accept_self_review"] = True
    if _scan_disposition_policy(project, args) == "cleanup":
        authorization["disposition_policy"] = "cleanup"
    if scan_request is not None:
        from tools.run_journal import create_scan_run

        run = create_scan_run(project, profile, authorization, scan_request, skipped, _outside_digests(project, getattr(args, "docs", None)), _places_record(project, args))
    else:
        run = create_run(project, profile, authorization) if skipped is None else create_lowered_run(project, authorization, skipped)
    from tools.init_skillsrc import module_absent  # the init flow is read when a module is named, not at import
    from tools.skillsrc_manifest import mark_module_unasked, module_unasked  # the reader of .skillsrc: loaded where a scan looks at the file, as in every function here

    taken = getattr(args, "module_taken", None)  # by the package, for a run that reads no code
    if taken and not (project / ".skillsrc").is_file():  # before the file is written: the answer to a question of init may write it later
        mark_module_unasked(project, True)

    if (project / ".skillsrc").is_file():
        receipt = {"status": "unchanged"}
        if module_absent(binding, getattr(args, "module", None)):  # the file lacks the module of the task: it is added (a name the project does not know stays MODULE_UNKNOWN)
            added = ensure_skillsrc(project, {}, write=True, selected_module=getattr(args, "module", None), **asked)
            receipt = added if added.get("_appended") else receipt
        elif asked["autotests"]:  # written for cases only: the settings of the autotests are added, and nothing else of the file is touched
            added = ensure_skillsrc(project, {}, write=True, selected_module=getattr(args, "module", None), **asked)
            receipt = added if added.get("_completed") else receipt
    else:
        # ``--target`` is C-lite context scope, not an instruction to mutate .skillsrc: it only answers the question of where the code is, nothing of it is written.
        receipt = ensure_skillsrc(project, {}, write=True, selected_module=getattr(args, "module", None), **asked)
    if not taken and getattr(args, "module", None) and receipt.get("status") in {"unchanged", "created", "updated"} and module_unasked(project):
        mark_module_unasked(project, False)  # the person named it: what the file holds is their choice from here on
    return run, receipt


def _run_in_progress(project: Path, root: Path, request: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from tools.finalize_attempt import finish_closes
    from tools.run_journal import derive_state

    python = f"{printed(sys.executable)} -m tools.run_pipeline"
    try:
        facts = _durable_status(project, root, stage="status")
        where = {key: facts[key] for key in ("state", "waiting_for")}
    except (HostStop, OSError, KeyError, TypeError, ValueError):
        where = {}
    try:
        closes = finish_closes(root, str(derive_state(root)["attempts"][-1]["attempt_id"]))
    except (OSError, KeyError, IndexError, TypeError, ValueError):
        closes = False
    # finish only where it closes the attempt (rework, a refused automation), never as a dead end
    finish = f"закрыть его без продолжения: {python} finish --project {printed(project)} --run {root.name}; " if closes else ""
    look = f"{python} status --project {printed(project)} --run {root.name}"  # only reads: whether to go on or to start anew is the person's
    return {
        "status": "error", "stage": "scan", "reason": "SCAN_RUN_IN_PROGRESS", "run_id": root.name, "run_root": str(root),
        **where, "next": look,
        "message": "для этого проекта, документа и профиля уже есть незавершённый прогон; новый не создан",
        "fix": (f"продолжите его: {look}; "
                f"{finish}нужен ещё один прогон рядом или этот не закрыть — "
                + (_scan_command(project, request, extra=("--new-run",), pause=True) if request is not None else "повторите этот scan с флагом --new-run")),
    }


def _scan_payload(project: Path, run_root: Path, args: Any, module: Mapping[str, Any], scope: Mapping[str, Any],
                  frozen_inventory: Mapping[str, Any], exclusion_receipt: Mapping[str, Any], baseline_digest: str, attempt_id: str,
                  plan: Mapping[str, Any], context_summary: Mapping[str, Any], context_warnings: Sequence[str],
                  abandoned: Sequence[str], **extra: Any) -> dict[str, Any]:
    """The answer of a scan that made (or finished) the run."""
    context_skipped = plan["context_skipped"]
    if plan["large_sources"]:  # a run of cases only went on without them: said by name, not only counted
        context_warnings = [*context_warnings, f"{large_sources_words(plan['large_sources'])}; {LARGE_ADVICE}"]
    unread = plan["own_runs_unread"]
    context_warnings = [*context_warnings, *(text for text in getattr(args, "plan_warnings", ()) if text not in context_warnings)]  # what the plan of scan warns of beside it (the size of the document)
    if getattr(args, "cases_read", None):
        context_warnings = [*context_warnings, f"CSV {args.cases}: кейсов {args.cases_read}", *filter(None, [getattr(args, "cases_hidden", "")])]
    context_warnings = [*context_warnings, *(plan.get("style_samples") or (0, 0, 0, []))[3], *filter(None, [(plan.get("reference") or (0, 0, 0, ""))[3]])]
    context_warnings = [*context_warnings, *secret_warnings(project, args.docs, exclusion_receipt["exclusions"]), *twin_heading_warnings(project, args.docs)]
    if unread:  # the human must see why the input is larger than it was meant to be (a moved project, a damaged run), and which runs
        context_warnings = [*context_warnings, f"OWN_TESTS_UNREAD: прошлых прогонов не прочитано: {len(unread)} ({', '.join(unread[:5])}{f' и ещё {len(unread) - 5}' if len(unread) > 5 else ''}; папка проекта перенесена или скопирована, "
                            "прогон повреждён или занят другой командой); это не ошибка, работу можно продолжать — тесты, записанные ими в проект, остаются во входе модели, вход больше"]
    reuse = {} if getattr(args, "complement", None) or getattr(args, "change", None) else _marker_reuse(run_root, attempt_id)  # a check of a change takes no marking
    context_warnings = [*context_warnings, *_section_reuse_warnings(project, args.docs, reuse)]
    asked = None if any(getattr(args, flag, None) for flag in OF_ITS_OWN) else _fork(project, run_root, reuse)
    said = _durable_status(
        project,
        run_root,
        stage="scan",
        status="ok",
        module_id=module.get("id"),
        scope=scope,
        selected_target=getattr(args, "target", None),
        inventory_digest=frozen_inventory["digest"],
        exclusion_digest=exclusion_receipt["digest"],
        baseline_digest=baseline_digest,
        inventory_file_count=len(frozen_inventory["files"]),
        exclusion_count=len(exclusion_receipt["exclusions"]),
        context_batch_count=len(plan["batches"]),
        context_summary=context_summary,
        **({"context_skipped": context_skipped} if context_skipped["files"] else {}),
        **({"own_files": plan["own_files"]} if plan["own_files"] else {}),
        **({"own_tests": plan["own_tests"]} if plan["own_tests"] else {}),
        **({"own_runs_unread": len(unread)} if unread else {}),
        **({"warnings": list(context_warnings)} if context_warnings else {}),
        **_skillsrc_defaults(project, module),
        **({"abandoned_runs": list(abandoned)} if abandoned else {}),
        **({"plan_notes": list(notes)} if (notes := getattr(args, "plan_notes", None)) else {}),
        **({"human_summary": f"Проверяю ваш набор (кейсов: {args.cases_read}) по документу {', '.join(args.docs)}. Новых кейсов не пишу, ваш файл не меняю. Это займёт несколько минут."}
           if getattr(args, "check", None) == "cases" else {}),
        **({"human_summary": START.format(change) if (change := getattr(args, "change", None)) else
            f"Проверяю документ {', '.join(args.docs)}: что неясно, что противоречит и что нечем проверить. Кейсы не пишу, документ не меняю. Это займёт несколько минут."}
           if getattr(args, "check", None) == "doc" else {}),
        **({"human_summary": asked} if asked else {}),
        **extra,
        **({} if getattr(args, "complement", None) or getattr(args, "defect", None) or getattr(args, "change", None) else {"reuse": reuse}),  # a complement has its source, a defect and a check of a change take none: nothing to suggest
    )
    if unread_places := _places_words(project, args):  # said before the first call of a model, after what else scan has to say
        said["human_summary"] = " ".join(filter(None, (said.get("human_summary"), unread_places)))
    return said


def _places(project: Path, args: Any) -> dict[str, list[tuple[int, str, str]]] | None:
    """The places of the OpenSpec files of --docs that look like a requirement and are not read, of the files as this command has already read them; None: --docs names no file of OpenSpec.
    A run of --defect takes no requirement from its documents and has none."""
    from tools.build_context import OPENSPEC_PATH, openspec_places  # up the layers only inside a function

    entries, _raw, texts = _docs_full(project, args.docs)
    if not any(OPENSPEC_PATH.fullmatch(row["path"]) for row in entries):
        return None
    if getattr(args, "defect", None):
        return {}
    return openspec_places([  # of a file named by its sections: the whole text and where the sections are
        {"path": row["path"], "content": texts[row["path"]], "ranges": [tuple(map(int, part.split("-"))) for part in row["lines"].split(", ")]} if "lines" in row else row for row in entries])


def _places_words(project: Path, args: Any) -> str:
    """``_places`` in the words of the person; a run of ``--check`` writes no case and promises none."""
    from tools.build_context import openspec_places_words  # up the layers only inside a function

    return openspec_places_words(_places(project, args) or {}, cases=not getattr(args, "check", None))


def _places_record(project: Path, args: Any) -> dict[str, list[dict[str, Any]]] | None:
    """``_places`` as the run keeps them in its manifest: path → the line and the kind of each, no text of the document; None — nothing to keep."""
    found = _places(project, args)
    return None if found is None else {path: [{"line": line, "kind": kind} for line, kind, _words in rows] for path, rows in found.items()}


# a run the person has said what to do with the earlier cases in, and one that writes no set by the document
OF_ITS_OWN = ("check", "complement", "change", "defect", "reference", "cases")


def _fork(project: Path, run_root: Path, reuse: Mapping[str, Any]) -> str | None:
    from tools.load_advice import second_run_question  # up the layers only inside a function

    return second_run_question(project, run_root, reuse)


def _marker_reuse(run_root: Path, attempt_id: str) -> dict[str, Any]:
    """The scan suggests an earlier accepted run whose context marker has the very same inputs; the agent decides."""
    from tools.carry_records import reason_for, say  # the table of the reasons: the scan says what ``next`` says
    from tools.carry import marker_reuse_suggestion

    try:
        return marker_reuse_suggestion(run_root, attempt_id)
    except (ValueError, OSError, KeyError, TypeError) as error:  # a suggestion never stops the scan
        return {"run_id": None, "reason": say(reason_for("SEARCH_FAILED", error=error)), "code": "SEARCH_FAILED"}


def _skillsrc_defaults(project: Path, module: Mapping[str, Any]) -> dict[str, Any]:
    """A test framework the build files of the module do not show was taken by default — say so."""
    from tools.discover_project import unproven_framework

    said = unproven_framework(project, module)
    return {} if said is None else {"skillsrc_defaults": [said]}


# Public names for run_pipeline (the commands scan and status): the same objects under names without an underscore (P1).
durable_status = _durable_status
init_skillsrc_run = _init_skillsrc_run
run_in_progress = _run_in_progress
scan_payload = _scan_payload
