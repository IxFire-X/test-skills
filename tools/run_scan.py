"""What ``scan`` computes (v0.8, C2): the inputs and documents of the request, the choice of the run, its context and baseline, and
from the facts of a run its ``state`` and ``next`` (``_durable_status``, for scan and status).  Nothing here prints or decides an exit
code: the command ``scan`` is ``run_pipeline``.  ``HostStop`` and the printing of a value into a command for a human live here, the
lowest module of the commands."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import difflib
import json
import os
import re
import stat
import uuid
from typing import Any, Mapping, Sequence

from tools import doc_pictures, execution_gate, run_lock
from tools.confined_output import WINDOWS_PATH_ROOM, is_reparse as _is_reparse, is_temporary_of, path_room_exceeded, read_confined_bytes
from tools.stack_catalog import through_link, walk_confined
from tools.doc_sections import ANSWERS_NAME, SECTION_JOIN, headings, is_answers_file, outside_digest
from tools.digests import digest_bytes as _digest_bytes, json_digest
from tools.drift_scan import scanner_digest
from tools.existing_tests import own_tests
from tools.fixes import fix_for
from tools.carry import own_tests_from
from tools.change_check import START
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT, profile_word
from tools.scan_rules import CONTENT_RULES, SECRET_DIRS
from tools.secret_rules import header_lines, secret_lines, secret_rule, shown_word
from tools.run_facts import durable_status_facts as _durable_status_facts
from tools.run_store import CLOSURE_CACHE, earlier_run_note, read_run, run_roots
from tools.project_inventory import (
    ContextSelectionError,
    InventoryError,
    holds_digest,
    plain_file,
    read_inventory_receipt,
    LARGE_ADVICE,
    context_filter,
    large_sources,
    large_sources_words,
    select_context_batches,
    skillsrc_exclude,
    skillsrc_include,
    skipped_summary,
    taken_digest,
    template_refs,
)

ROOT = Path(__file__).resolve().parents[1]

_SCAN_CONTEXT_BYTE_BUDGET = 256 * 1024  # default of .skillsrc limits.context_batch_bytes


def project_not_found(project: Path) -> "HostStop | None":
    """``PROJECT_NOT_FOUND`` when ``--project`` is no folder — said first, before any reader of the request names a file of the project."""
    return None if Path(project).is_dir() else HostStop("PROJECT_NOT_FOUND", f"проект не найден: {project} — такой папки нет")


class HostStop(RuntimeError):
    rule = ""  # the rule of secrets that left a file out, when the refusal is of one: a field of the answer, not of its words

    def __init__(self, code: str, message: str = "", fix: str | None = None, cause: str = ""):
        super().__init__(message or code)
        self.code, self.cause = code, cause  # cause: the key of its row in ``fixes.OPENSPEC_REASONS``, where the code has several causes
        self.fix = fix or fix_for(code, cause)  # the table has a way out for the codes without a fix at their raise site (for the cause, when it is named)


# the text a human pastes into cmd.exe, PowerShell or sh.  One form for the three: a plain token as it is; a token with a space, a bracket
# or a backslash in double quotes (the same in all three); any other token is not printed.  What quotes cannot hold: ``"`` closes them, ``%``
# and ``!`` are expanded by cmd.exe inside them, ``^`` escapes there, ``$`` and the back quote are expanded by sh and PowerShell inside them, and
# ``& | < > ; ' *`` and the line breaks are not worth the doubt for a path; a backslash at the end of a token escapes the closing quote.  The
# dashes, « », № and ``?`` of a Russian heading are plain text inside double quotes to all three (“ ” „ ‘ ’ are quotes to PowerShell).
_BARE_TOKEN = re.compile(r"[A-Za-z0-9_./:=,#+\-]+")
_QUOTABLE_MARKS = " _./:=,#@+-\\()[]{}~—–«»№?"


def command_token(token: str) -> str:
    """The token as it is printed - plain, or in double quotes - or ``HostStop COMMAND_NOT_PRINTABLE`` naming what cannot be printed."""
    if _BARE_TOKEN.fullmatch(token):
        return token
    if all(char.isalnum() or char in _QUOTABLE_MARKS for char in token) and not token.endswith("\\") and "\\\\" not in token:
        return '"' + token + '"'
    bad = sorted({char for char in token if not (char.isalnum() or char in _QUOTABLE_MARKS)} | ({"\\"} if token.endswith("\\") or "\\\\" in token else set()))
    shown = " ".join(repr(char)[1:-1] if not char.isprintable() else char for char in bad)
    raise HostStop("COMMAND_NOT_PRINTABLE", f"в команде для человека есть символ(ы) {shown}: cmd.exe, PowerShell или sh прочтут их как подстановку, экранирование или кавычку "
                   f"(в «{shown_word(token, 'значение для команды')[:80]}»)",
                   f"переименуйте или переместите проект (или интерпретатор, модуль, документ) в каталог, в имени которого нет {shown}, и начните прогон заново "
                   "(scan --new-run): путь входит в напечатанную команду; для --docs файл#Раздел — раздел без этих символов в заголовке "
                   "или документ целиком")


def printed(value: object) -> str:
    """A value the code puts into a command the agent runs as it is: in double quotes, once ``command_token`` said it prints."""
    command_token(str(value))
    return '"' + str(value) + '"'


def printed_or(value: object, template: str) -> str:
    """``command_token`` for a value in a text that is only advice: the template when no shell takes the value as it is (the advice is not worth a refusal)."""
    try:
        return command_token(str(value))
    except HostStop:
        return template


def _slug(target: str | None, docs: list[str] | None) -> str:
    if target:
        stem = Path(str(target).replace("\\", "/")).stem
        return re.sub(r"[^A-Za-z0-9._-]+", "-", stem) or "feature"
    if docs and len(docs) == 1:
        return re.sub(r"[^A-Za-z0-9._-]+", "-", Path(docs[0]).stem).strip("-") or "project"
    return "project"


def _confined(project: Path, candidate: Path) -> Path:
    if through_link(project, candidate) or through_link(project.resolve(), candidate):  # before anything follows it: a link to a share asks to sign in there
        raise ValueError("a link on the way")
    resolved = candidate.resolve()
    resolved.relative_to(project.resolve())
    return resolved


def _durable_status(project: Path, run_root: Path, *, stage: str, status: str = "ok", **extra: Any) -> dict[str, Any]:
    """The facts of the run and, from them, its ``state``, who is ``waiting_for`` and the ``next`` verb (``tools.stages``)."""
    from tools.pilot_state import read_run
    from tools.stages import next_action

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
            apart = _differences(Path(run_root), str(result["attempt_id"]), state) if state is not None else None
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
        from tools.next_step import model_id_advice  # up the layers

        if advice := model_id_advice(result):
            result["next_command_add"] = advice
    if not bare and result.get("ready"):  # limits.parts_at_once above 1: each part that may go now comes with its own command, built as the command of next
        result["ready"] = [{**row, **({"next_command": command + (" --transport-attempts 2" if row.get("answer_refused") else "")}
                                      if (command := _next_command(project, Path(run_root), row, None, result.get("reuse"), beside=beside, searched=searched)[0]) else {})} for row in result["ready"]]
    return result


def next_command(project: Path, run_root: Path, step: Mapping[str, Any], abandon: str | None = None, reuse: Mapping[str, Any] | None = None) -> str | None:
    """The command of ``next`` to copy as it is: prepare and submit live in ``tools.api``, finish and report in ``tools.run_pipeline``.  *reuse*: the suggestion the scan made."""
    return _next_command(project, run_root, step, abandon, reuse)[0]


def _next_command(project: Path, run_root: Path, step: Mapping[str, Any], abandon: str | None = None,
                  reuse: Mapping[str, Any] | None = None, again: bool = False, beside: bool | None = None,
                  searched: dict[str, Any] | None = None) -> tuple[str | None, str | None, str | None]:
    """:func:`next_command`, for the plan that carries no case from an earlier run the reason, and the words of a source left before its review — one search of the
    earlier runs gives all.  *beside*: whether the step goes beside others, where the caller has the plan (:func:`_beside_others` makes it)."""
    verb, stage = step.get("verb"), step.get("stage")
    if verb in ("prepare", "submit") and stage:
        from tools.carry import reuse_advice

        flag, reason, note = ("", None, None) if again else reuse_advice(run_root, verb, stage, reuse, searched)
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
    from tools.step_size import run_parts_at_once  # read only for a part of a step, and the budgets load the journal

    state = _state_of(run_root)
    try:
        if stage.startswith("context-marker:"):
            from tools.context_marker_parts import plan  # the same: the marker alone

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
    from tools.run_journal import derive_state  # the journal takes this module: up the layers only inside a function

    try:
        return derive_state(run_root)
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def _differences(run_root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """The words of the places where the code does one thing and the document says another (``pause_text.differences_of``).  Only reads; a run that does not read says nothing here."""
    from tools import pause_text  # the words read the documents of the run through the journal: up the layers only inside a function

    try:
        return pause_text.differences_of(run_root, attempt_id, state)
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
    from tools.stage_steps import slot

    return {"pause_reasons": scope_pause.reason_texts(scope["reasons"]), **scope_pause.gap_summary(scope["gaps"] if scope.get("fresh") is None else scope["fresh_gaps"]),
            "answer_slot": str(slot(run_root, "scope"))}


def _read_skillsrc_binding(path: Path) -> tuple[dict[str, Any], str]:
    from tools.skillsrc_manifest import parse_skillsrc_bytes

    data = path.read_bytes()
    return parse_skillsrc_bytes(data, project=path.parent), _digest_bytes(data)


def _local_input(raw: str, flag: str) -> None:
    """A path of a scan flag on a share or a device is refused by its text, before anything resolves or opens it."""
    from tools.output_guard import local_path_text

    if not local_path_text(str(raw)):
        raise HostStop("SNAPSHOT_DOCS", f"{raw}: не локальный путь (UNC или устройство)" if flag == "--docs" else f"{flag.removeprefix('--')} path is not a local path: {raw}",
                       fix=f"укажите {flag} путём внутри проекта, не UNC и не путём устройства")


def _missing_path_fix(project: Path, missing: Path, flag: str) -> str:
    """The way out for a path that is not there: the names of its nearest existing folder that are close to it (at most three)."""
    root, parent = project.resolve(), missing.parent
    while parent != root and not parent.is_dir():
        parent = parent.parent
    try:
        names = sorted(entry.name for entry in os.scandir(parent))
    except OSError:
        names = []
    near = [(parent / name).relative_to(root).as_posix() for name in difflib.get_close_matches(missing.name, names, n=3)]
    return ("такого файла или папки в проекте нет: проверьте имя" + (f"; ближайшие: {', '.join(near)}" if near else "")
            + ("; новая область OpenSpec ещё не существует — назовите только папку изменения openspec/changes/<имя>" if flag == "--docs" else ""))


def _archived(project: Path, missing: Path) -> str | None:
    """The folder of the archive a live change that is not there any more went to: ``openspec/changes/archive/<date>-<name>``."""
    parts = missing.relative_to(project.resolve()).parts
    archive = project.resolve() / "openspec" / "changes" / "archive"
    if len(parts) < 3 or parts[:2] != ("openspec", "changes") or parts[2] == "archive" or through_link(project.resolve(), archive):  # a link leads out of the project: nothing behind it is looked at
        return None
    try:
        names = sorted(entry.name for entry in os.scandir(archive) if re.fullmatch(r"\d{4}-\d{2}-\d{2}-" + re.escape(parts[2]), entry.name))
    except OSError:
        return None
    return f"openspec/changes/archive/{names[-1]}" if names else None


def _input_files(project: Path, paths: Sequence[str] | None, flag: str, *, outside_fix: str | None = None) -> list[tuple[str, bytes]]:
    """The files a scan flag names (``--docs``, ``--reference``, ``--cases``): inside the project, no reparse point, each
    path once. A path outside the project is the refusal ``SNAPSHOT_DOCS`` with *outside_fix*."""
    files: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for raw in paths or []:
        _local_input(raw, flag)
        candidate = Path(raw)
        absolute = candidate if candidate.is_absolute() else project / candidate
        try:
            confined = _confined(project, absolute)
        except ValueError:
            linked = " или путь идёт через ссылку" if through_link(project, absolute) else ""
            raise HostStop("SNAPSHOT_DOCS", f"{raw} вне проекта{linked}" if flag == "--docs" else f"{flag.removeprefix('--')} path is outside the project: {raw}",
                           fix=outside_fix or ("положите документ внутрь проекта и укажите путь от его корня" if flag == "--docs" else f"укажите {flag} путём внутри проекта")) from None
        if flag == "--docs" and not os.path.lexists(confined) and (archived := _archived(project, confined)):
            raise HostStop("OPENSPEC_SOURCE_CONFLICT", f"{raw}: изменение уже в архиве — {archived}", cause="archived")
        if not os.path.lexists(confined):  # no such path: a typo, or an area a change only adds — not the link the table's fix is about
            raise HostStop("SNAPSHOT_DOCS", f"{raw} не найден" if flag == "--docs" else f"{flag.removeprefix('--')} path does not exist: {raw}", fix=_missing_path_fix(project, confined, flag))
        if _is_reparse(confined) or not confined.is_file():
            raise HostStop("SNAPSHOT_DOCS", f"{flag.removeprefix('--')} path is missing or a reparse point: {raw}")
        rel = confined.relative_to(project.resolve()).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        try:
            files.append((rel, confined.read_bytes()))
        except OSError as error:  # no right to read it, or it is gone: a refusal with the path, not a traceback
            raise HostStop("SNAPSHOT_DOCS", f"{rel}: не читается ({error.strerror or type(error).__name__})",
                           fix="проверьте, что файл есть и его может читать тот, кто запускает scan, и повторите команду") from error
    return files


input_files = _input_files  # defect_source reads the file of --defect by the same rules


def _is_zephyr_csv(data: bytes) -> bool:
    """The file is a Zephyr Scale test-case CSV — the shared reader knows its columns (rows may still be wrong)."""
    from tools.zephyr_csv import ZephyrCsvError, parse_zephyr_csv

    try:
        parse_zephyr_csv(data)
    except ZephyrCsvError as error:
        return error.code == "ZEPHYR_CSV_ROWS"
    return True


UNMARKED_BASELINE = 'в базе области {area} нет размеченных требований: кейсы будут только по изменению, регресс области не построится'  # the warning of scan and the row of ready


def expand_docs(project: Path, docs: list[str] | None) -> list[str]:
    """``--docs`` with each folder replaced by the files it stands for (``build_context.openspec_dir_files``), once at the start of a scan;
    every reader of the request then sees files.  The walk is of the one named folder: no link, no reparse point (checked before it is
    entered or listed), inside the project; the bytes are read later by ``_input_files`` and every file must be of the inventory."""
    from tools.build_context import docs_over_limit, openspec_dir_files

    root, expanded, sized, named = project.resolve(), [], {}, []
    for raw in docs or []:
        _local_input(raw, "--docs")  # a share or a device is never looked at
        candidate = Path(raw)
        path = candidate if candidate.is_absolute() else project / candidate
        try:
            confined = _confined(project, path)  # first: a path outside the project is not looked at (no type, no size), _input_files refuses it
        except ValueError:
            expanded.append(raw)
            continue
        if not path.is_dir():  # a file (maybe path#Section): _docs_entries reads it
            expanded.append(raw)
            if "#" not in raw and path.is_file() and not _is_reparse(path):  # a section is counted later, by what it holds; a link is refused by _input_files
                named.append(confined)
            continue
        found: list[str] = []
        files = None
        folder = confined.relative_to(root).as_posix()
        if openspec_dir_files(folder, []) is not None and not _is_reparse(path):  # the rule of the folder and the link first: no walk of what is no folder of OpenSpec
            for current, dirs, names, _links in walk_confined(confined):
                dirs[:] = sorted(dirs)
                found += [(current / name).relative_to(root).as_posix() for name in sorted(names)]
            files = openspec_dir_files(folder, found)
        if not files:
            raise HostStop("SNAPSHOT_DOCS", f"в папке {raw} нет файлов OpenSpec для прогона (или это не папка, которую код раскрывает)",
                           fix="папкой в --docs можно назвать openspec/specs, openspec/specs/<область>, openspec/changes/<имя> или openspec/changes/archive/<имя>; остальное — файлами")
        sized.update((str(root / name), (root / name).stat().st_size) for name in files)
        expanded += files
    if sized:  # the total is for the files a folder brings, with the files named beside it: a large document without a folder has its own stop (CONTEXT_TASK_DOCUMENT_TOO_LARGE)
        rest = [item.stat().st_size for item in dict.fromkeys(named) if str(item) not in sized]
        if docs_over_limit(list(sized.values()), rest):
            raise HostStop("NEED_DOCS_LIMIT", f"документы --docs: {len(sized) + len(rest)} файл(ов), {sum(sized.values()) + sum(rest)} байт — предел 256 КиБ на файл папки и 1 МиБ на все")
    return list(dict.fromkeys(expanded))


def _docs_entries(project: Path, docs: list[str] | None) -> list[dict[str, str]]:
    return _docs_read(project, docs)[0]


def _docs_full(project: Path, docs: list[str] | None) -> tuple[list[dict[str, str]], dict[str, str], dict[str, str]]:
    """``(the entries of --docs, the sha256 of the raw bytes of each file by its path, the whole text of each file by its path)`` — the second is what the inventory binds
    a document by, the third what a sectioned entry leaves out (the size of a document is judged by the whole of it).  The files are read once for the same ``docs`` in one
    command (the closure keeps the result, never a refusal); each reader that holds an inventory compares the raw digests with it (``_bound_docs``)."""
    cache = CLOSURE_CACHE.get()
    key = ("docs", str(project), tuple(docs or ()))
    if cache is None:
        return _read_docs(project, docs)
    if key not in cache:
        cache[key] = _read_docs(project, docs)
    entries, raw, texts = cache[key]
    return [dict(row) for row in entries], dict(raw), dict(texts)


def _docs_read(project: Path, docs: list[str] | None) -> tuple[list[dict[str, str]], dict[str, str]]:
    """``(the entries of --docs, the sha256 of the raw bytes of each file by its path)``: ``_docs_full`` without the whole texts."""
    entries, raw, _texts = _docs_full(project, docs)
    return entries, raw


def _read_docs(project: Path, docs: list[str] | None) -> tuple[list[dict[str, str]], dict[str, str], dict[str, str]]:
    from tools.doc_sections import resolve_spec

    entries: list[dict[str, str]] = []
    texts: dict[str, str] = {}
    sections: dict[str, list[str] | None] = {}  # --docs path#Section — the sections of the file, their headings by path (None: the whole file)
    files: list[tuple[str, bytes]] = []
    for raw in docs or []:
        _local_input(raw, "--docs")  # before resolve_spec looks for a file named with its #
        path, heading = resolve_spec(project, raw)
        for rel, data in _input_files(project, [path], "--docs"):
            if rel in sections:
                if (sections[rel] is None) != (heading is None):
                    raise HostStop("TASK_DOC_SECTION_CONFLICT", f"{rel} указан целиком и разделом",
                                   fix="файл — целиком (--docs путь) или разделами (--docs путь#Раздел, по одному на раздел), не вместе")
                if heading is not None and heading not in (sections[rel] or []):
                    sections[rel].append(heading)  # type: ignore[union-attr]
                continue
            sections[rel] = None if heading is None else [heading]
            files.append((rel, data))
    for rel, data in files:
        if _is_zephyr_csv(data):  # an export of cases is not a requirements document
            raise HostStop("DOCS_ZEPHYR_CSV", f"{rel} — выгрузка тест-кейсов Zephyr, а не документ требований",
                           fix=f"подайте её через scan --reference {printed_or(rel, '<файл>')} (эталон для сравнения), а в --docs — документ требований")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            if doc_pictures.not_text(data):
                raise ValueError(f"DOCS_ENCODING: {rel} — не текст (Word, PDF или картинка); fix: {doc_pictures.NOT_TEXT_FIX}") from error
            raise ValueError(f"DOCS_ENCODING: {rel} не в UTF-8; fix: сохраните документ в кодировке UTF-8 и повторите команду") from error
        texts[rel] = text
        entry = {"path": rel, "sha256": _digest_bytes(data), "content": text}
        if sections[rel] is not None:
            entry.update(_section_entry(rel, text, list(sections[rel] or [])))
            entry["sha256"] = _digest_bytes(entry["content"].encode("utf-8"))  # what the code's inventory is built from
        entries.append(entry)
    entries.sort(key=lambda row: row["path"])
    from tools.build_context import openspec_selected_changes

    if len(named := sorted(openspec_selected_changes([row["path"] for row in entries]))) > 1:  # one change per run; before any run exists
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "в --docs названы файлы нескольких живых изменений OpenSpec: " + ", ".join(named), cause="several-changes")
    return entries, {rel: _digest_bytes(data) for rel, data in files}, texts


def _bound_docs(inventory: Mapping[str, Any], raw: Mapping[str, str]) -> None:
    """Every document read for --docs that the inventory holds is the file it binds: the raw sha256 is the ``content_digest`` of its row — else the bytes are not those the
    secret scan saw.  A document the inventory does not hold is no concern here: ``_task_document_scope`` stops the scan on it."""
    rows = {str(item["project_path"]): item for item in inventory.get("files", []) if isinstance(item, Mapping)}
    if any(rel in rows and rows[rel].get("content_digest") != digest for rel, digest in raw.items()):
        raise ValueError("execution baseline does not bind the current inventory")


def _cases_scope_files(entries: list[dict[str, str]], cases: str | None) -> None:
    """An update of cases (``--cases`` with ``--docs``) reads the scope of the documents' OpenSpec change: a named archive file that is no delta, or a change without an operation, stops the scan."""
    from tools.cases_scope import ScopeSourceError, scope

    try:
        if cases:
            if any(row.get("section") and row["path"].startswith("openspec/changes/archive/") for row in entries):  # a section is no context file: its names are never judged
                raise HostStop("SNAPSHOT_DOCS", "дельта архивного изменения названа разделом (путь#Раздел)", fix="назовите файл дельты целиком, без #Раздел")
            scope(entries, [row["path"] for row in entries])
    except ScopeSourceError as error:
        raise HostStop("SNAPSHOT_DOCS", str(error), fix=scope_fix(error)) from None


def scope_fix(error: Exception) -> str:
    """The way out of a delta file the scope cannot read (``ScopeSourceError``): the fix of the scan and of ``ready``."""
    return ("в дельте нет ## ADDED/MODIFIED/REMOVED/RENAMED Requirements: допишите операции или не называйте файл" if "нет операций" in str(error)
            else "архивное изменение называют файлом его дельты openspec/changes/archive/<имя>/specs/<область>/spec.md "
            "или папкой openspec/changes/archive/<имя>; живое — папкой openspec/changes/<имя>")


def _section_entry(rel: str, text: str, headings: list[str]) -> dict[str, str]:
    """The entry of ``path#Section`` (one or several sections of the file): ``content`` is the sections at their source line numbers (the rest of the lines
    empty), ``view`` the same with the note the model reads.  The digest is that of ``content`` and the requirement digest also
    binds the headings, joined by ``SECTION_JOIN`` in the order given (``_docs_projection``); a change of the file is drift of the inventory as before."""
    from tools.doc_sections import SECTION_JOIN, SectionMissing, find_section, view

    try:
        found = [find_section(text, heading, rel) for heading in headings]
    except SectionMissing as error:
        message, _, fix = str(error).partition("; fix: ")
        raise HostStop("TASK_DOC_SECTION_MISSING", message.removeprefix("TASK_DOC_SECTION_MISSING: "), fix=fix or None) from None
    return {"content": view(text, found, rel, note=False), "view": view(text, found, rel), "section": SECTION_JOIN.join(item.heading for item in found),
            "lines": ", ".join(f"{item.first}-{item.last}" for item in sorted(found, key=lambda item: item.first))}


def _style_samples(project: Path) -> tuple[str, bytes, list[dict[str, Any]], list[str]] | None:
    """``.skillsrc`` ``style.samples`` (v0.9): ``(path, bytes, samples, warnings of the scan)``; None when the project names none.
    The CSV is a file of the project as ``--reference`` (inside it, no link), refused above ``FILE_BYTES`` before the parse and with a
    secret as ``--cases`` before a sample is taken."""
    from tools.skillsrc_manifest import load_skillsrc
    from tools.style_samples import FILE_BYTES, select
    from tools.zephyr_csv import ZephyrCsvError, parse_zephyr_csv, require_human_csv

    manifest = project / ".skillsrc"
    named = (load_skillsrc(manifest).get("style") or {}).get("samples") if manifest.is_file() else None
    if not named:
        return None
    from tools.cases_import import CasesImportError, refuse_secrets

    rel, data = _input_files(project, [named], "style.samples", outside_fix="укажите в .skillsrc style.samples путём внутри проекта")[0]
    if len(data) > FILE_BYTES:
        raise HostStop("ZEPHYR_CSV_ROWS", f"{rel}: образцы стиля — {len(data)} Б, больше {FILE_BYTES} Б",
                       fix="положите в style.samples до трёх коротких кейсов команды — экспорт Zephyr в CSV")
    try:
        cases = parse_zephyr_csv(data)
        require_human_csv(cases)
        cases, note = refuse_secrets(project, rel, data, cases, "style.samples ")  # its passwords hidden, as in --cases
    except ZephyrCsvError as error:
        raise HostStop(error.code, f"{rel}: {error}", fix="style.samples — экспорт тест-кейсов Zephyr Scale в CSV (профиль v5 или v6)") from error
    except CasesImportError as error:  # the fix of the code names the command of --cases: here it is the scan itself
        raise HostStop(error.code, str(error), fix=error.fix.replace("scan --cases", "scan")) from error
    samples, warnings = select(cases, rel)
    return (rel, data, samples, [*warnings, *([note] if note else [])]) if samples else None


def _reference_cases(project: Path, reference: str | None) -> tuple[str, bytes, list[dict[str, Any]], str] | None:
    """``scan --reference <csv>`` by the shared reader (its refusal is the scan's), its passwords hidden as in ``--cases``: ``(path, bytes, cases, note)``."""
    if not reference:
        return None
    from tools.cases_import import CasesImportError, refuse_secrets
    from tools.zephyr_csv import ZephyrCsvError, parse_zephyr_csv, require_human_csv

    rel, data = _input_files(project, [reference], "--reference")[0]
    try:
        cases = parse_zephyr_csv(data)
    except ZephyrCsvError as error:
        raise HostStop(error.code, f"{rel}: {error}", fix="--reference — экспорт тест-кейсов Zephyr Scale в CSV") from error
    try:
        require_human_csv(cases)  # the v4 Test Data holds the machine model, not the human data of a case
        cases, note = refuse_secrets(project, rel, data, cases, "--reference ")
    except ZephyrCsvError as error:
        raise HostStop(error.code, f"{rel}: {error}", fix="выгрузите кейсы в профиле v5 (по умолчанию) или экспортом из Zephyr — "
                                                        "в Test Data должен быть текст человека") from error
    except CasesImportError as error:
        raise HostStop(error.code, str(error), fix=error.fix.replace("scan --cases", "scan")) from error
    return rel, data, cases, note


def _docs_projection(snapshot: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"path": row["path"], "sha256": row["sha256"], **({"section": row["section"]} if "section" in row else {})} for row in snapshot]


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
    if (stop := mode_stop(module)) is not None:  # a project of documents, a language with no autotests: refused, not lowered
        raise HostStop(stop[0], stop[1], stop[2])
    found = lowering(project, module)
    return skipped_of(found) if found else None


def _baseline_blockers(project: Path, module: Mapping[str, Any]) -> list[dict[str, str]]:
    from tools.project_inventory import InventoryError, baseline_blockers, build_inventory

    root = Path(project).resolve()
    module_root = (root / str(module.get("root") or ".")).resolve()
    try:
        inventory = build_inventory(root, module_root, skill_pack_root=_scan_skill_pack_root(root), generated_roots=(root / ".pilot-runs",))
    except (InventoryError, OSError, ValueError):
        return []  # the scan itself reports an inventory problem
    return baseline_blockers(root, inventory, module, PROFILE_LOCAL_PILOT)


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
        return ["Правка внутри названных разделов переносу не мешает: кейсы требований, чей текст не менялся, перенесутся без модели — какие именно, скажет next после разметки."]
    return []


def _init_skillsrc_run(project: Path, args: Any, scan_request: Mapping[str, Any] | None = None) -> tuple[Mapping[str, Any], dict[str, Any]]:
    from tools.init_skillsrc import ensure_skillsrc
    from tools.pilot_state import create_lowered_run, create_run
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
        from tools.pilot_state import create_scan_run

        run = create_scan_run(project, profile, authorization, scan_request, skipped, _outside_digests(project, getattr(args, "docs", None)))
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
    else:
        # ``--target`` is C-lite context scope, not an instruction to mutate .skillsrc: it only answers the question of where the code is, nothing of it is written.
        receipt = ensure_skillsrc(project, {}, write=True, selected_module=getattr(args, "module", None), **asked)
    if not taken and getattr(args, "module", None) and receipt.get("status") in {"unchanged", "created", "updated"} and module_unasked(project):
        mark_module_unasked(project, False)  # the person named it: what the file holds is their choice from here on
    return run, receipt


def _resolve_scan_module(project: Path, module_id: str | None, skillsrc_document: Mapping[str, Any]) -> tuple[Path, dict[str, Any]]:
    """Select one exact existing module without constructing an execution adapter."""
    from tools.skillsrc_manifest import normalize_skillsrc, resolve_module_root, select_module

    from tools.skillsrc_manifest import SkillsrcError

    normalized = normalize_skillsrc(skillsrc_document)
    try:
        module = select_module(normalized, module_id)
    except SkillsrcError as error:
        if error.code != "module_unknown":
            raise
        from tools.scan_plan import module_unknown  # --module takes the id of .skillsrc, or the folder of that module (the id of a plain folder is its path)

        detail, fix = module_unknown(normalized["modules"], module_id)
        raise HostStop("MODULE_UNKNOWN", detail, fix) from error
    return resolve_module_root(project, module), module


def _scan_skill_pack_root(project: Path) -> Path | None:
    try:
        ROOT.resolve().relative_to(project.resolve())
    except ValueError:
        return None
    return ROOT


def _context_scope_ids(inventory: Mapping[str, Any], project: Path, module_root: Path, target: str | None) -> list[str]:
    files = inventory.get("files")
    if not isinstance(files, list):
        raise HostStop("INVENTORY_INVALID", "inventory files are invalid")
    if target is None:
        return [str(item["opaque_id"]) for item in files if isinstance(item, Mapping) and isinstance(item.get("opaque_id"), str)]
    raw = str(target).replace("\\", "/").strip()
    candidate = Path(raw)
    if not raw or candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts) or ":" in raw:
        raise HostStop("SOURCE_TARGET_INVALID", f"--target {printed(target)}: target must stay inside selected module")
    target_path = module_root / Path(*candidate.parts)
    if through_link(module_root, target_path) or not target_path.exists():
        raise HostStop("SOURCE_TARGET_INVALID", f"--target {printed(target)}: target is missing or a reparse point")
    try:
        target_rel = target_path.resolve().relative_to(project.resolve()).as_posix()
        target_path.resolve().relative_to(module_root.resolve())
    except ValueError as error:
        raise HostStop("SOURCE_TARGET_INVALID", f"--target {printed(target)}: target escapes selected module") from error
    prefix = target_rel + "/"
    selected = [
        str(item["opaque_id"])
        for item in files
        if isinstance(item, Mapping)
        and isinstance(item.get("opaque_id"), str)
        and isinstance(item.get("project_path"), str)
        and (item["project_path"] == target_rel or item["project_path"].startswith(prefix))
    ]
    if not selected:
        raise HostStop("SOURCE_TARGET_INVALID", f"--target {printed(target)}: target contains no eligible inventory file")
    return selected


def _filtered_context(inventory: Mapping[str, Any], project: Path, module_root: Path, selected_ids: list[str],
                      task_ids: list[str], budget: int, own: Mapping[str, str], cases_only: bool = False,
                      target: str | None = None) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """Assets, user excludes, large non-sources and the tests of earlier runs (``own``) stay out of the model context, always listed (scan and ready); then the templates ``--target`` cut off that the code names.
    The plan of a scan and the run ask it of the same inventory and the same request: the closure of the command keeps the answer, by everything it is the answer for (the bytes the inventory takes included)."""
    named = None if not cases_only or target is None else (module_root / str(target).replace("\\", "/").strip()).resolve().relative_to(project.resolve()).as_posix()
    rules = {"excludes": skillsrc_exclude(project, module_root), "task_ids": task_ids, "includes": skillsrc_include(project, module_root), "own": own,
             "skip_large_sources": cases_only, "named": named}
    cache = CLOSURE_CACHE.get()
    key = ("context-filter", str(project), str(module_root), taken_digest(inventory), tuple(selected_ids), tuple(task_ids), budget, tuple(sorted(own.items())),
           tuple(rules["excludes"]), tuple(rules["includes"]), cases_only, named) if cache is not None else None
    if key in (cache or {}):
        return copy.deepcopy(cache[key])  # the callers go on to change what they were given
    if key is not None:
        cache[key] = copy.deepcopy(_filter_context(inventory, project, selected_ids, task_ids, budget, rules))
        return copy.deepcopy(cache[key])
    return _filter_context(inventory, project, selected_ids, task_ids, budget, rules)


def _filter_context(inventory: Mapping[str, Any], project: Path, selected_ids: list[str], task_ids: list[str], budget: int,
                    rules: Mapping[str, Any]) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """``_filtered_context`` without the closure."""
    kept, skipped = context_filter(inventory, project, selected_ids, byte_budget=budget, **rules)
    found = template_refs(inventory, project, kept, set(selected_ids), budget)
    if found["items"]:  # the templates come with the same rules as the code
        kept, skipped = context_filter(inventory, project, [*selected_ids, *(item["opaque_id"] for item in found["items"])], byte_budget=budget, **rules)
    came = [item for item in found["items"] if item["opaque_id"] in set(kept)]
    return kept, sorted([*skipped, *found["over"]], key=lambda row: row["project_path"]), {
        "ids": [item["opaque_id"] for item in came], "paths": [item["project_path"] for item in came], "bytes": sum(int(item["size"]) for item in came), "unfound": found["unfound"]}


def _uncut_ids(inventory: Mapping[str, Any], documents: Sequence[str], target: str | None) -> list[str]:
    """The ids of the change and its specifications that ``--target`` has cut off (``build_context.openspec_uncut``); none without ``--target``: the whole module is there."""
    if target is None:
        return []
    from tools.build_context import openspec_uncut  # the context module is above scan's helpers: read only where --target cuts

    by_path = {str(item["project_path"]): str(item["opaque_id"]) for item in inventory["files"]}
    return [by_path[path] for path in openspec_uncut(list(documents), list(by_path))]


def _without_cases_csv(ids: list[str], inventory: Mapping[str, Any], *paths: str | None) -> list[str]:
    """The CSV of ``--cases`` (the model gets its skeleton), of ``--reference`` (a hint) and the description of ``--defect`` (the steps read its copy) are never context of a model;
    the inventory keeps them."""
    named = {str(item["opaque_id"]) for item in inventory["files"] if item["project_path"] in paths and item["project_path"]}
    return [opaque for opaque in ids if opaque not in named]


def context_preview(inventory: Mapping[str, Any], project: Path, module_root: Path, docs: list[str] | None,
                    target: str | None = None, cases: str | None = None, cases_only: bool = False) -> tuple[list[str], list[dict[str, Any]], int, dict[str, Any]]:
    """What the scan would hand the model, without a run: ``(ids, skipped, batch budget, the templates the code names)``; only reads."""
    task_ids, other_task_ids, _summary, _warnings = _task_document_scope(inventory, project, docs, module_root=module_root, cases=bool(cases))
    selected = [opaque for opaque in _context_scope_ids(inventory, project, module_root, target) if opaque not in other_task_ids]
    selected += [opaque for opaque in task_ids if opaque not in selected]
    selected += [opaque for opaque in _uncut_ids(inventory, _summary.get("task_documents", []), target) if opaque not in selected]
    selected = _without_cases_csv(selected, inventory, cases and relative_to_project(project.resolve(), cases))
    budget = _scan_context_budget(inventory, project)
    kept, skipped, templates = _filtered_context(inventory, project, module_root, selected, task_ids, budget, own_tests(project, inventory)[0], cases_only, target)
    return kept, skipped, budget, templates


def _write_section_views(project: Path, run_root: Path, docs: list[str] | None, inventory: Mapping[str, Any]) -> list[dict[str, str]]:
    """``<run>/doc-sections/<name>.md`` — the view of each ``path#Section`` (the lines of the section at their source
    numbers); the rows tell the agent which file the model reads instead of the document."""
    from tools.confined_output import atomic_write_confined_bytes_at_root
    from tools.doc_sections import SECTION_JOIN, view_name

    rows = []
    entries, raw = _docs_read(project, docs)
    _bound_docs(inventory, raw)  # before the first view is written: a document changed since the freeze never reaches the run folder
    for entry in entries:
        if "section" not in entry:
            continue
        name = view_name(entry["path"], entry["section"].split(SECTION_JOIN))
        target = run_root / "doc-sections" / name
        atomic_write_confined_bytes_at_root(project, run_root, target, entry["view"].encode("utf-8"))
        rows.append({"path": entry["path"], "section": entry["section"], "lines": entry["lines"],
                     "view": target.relative_to(project).as_posix()})
    return rows


def _scan_context_budget(inventory: Mapping[str, Any], project: Path | None = None) -> int:
    """The byte budget of one context batch: ``.skillsrc limits.context_batch_bytes``, else 256 KiB."""
    del inventory
    path = None if project is None else project / ".skillsrc"
    if path is not None and path.is_file():
        from tools.skillsrc_manifest import load_skillsrc

        value = (load_skillsrc(path).get("limits") or {}).get("context_batch_bytes")
        from tools.step_size import whole_limit

        value = whole_limit(value)
        if value is not None and value > 0:
            return value
    return _SCAN_CONTEXT_BYTE_BUDGET


def _scan_execution_baseline(
    project: Path,
    module_root: Path,
    module: Mapping[str, Any],
    inventory: Mapping[str, Any],
    args: Any,
) -> Mapping[str, Any]:
    from tools.project_inventory import (
        InventoryError,
        build_execution_baseline,
        build_skillsrc_authority_receipt,
        runtime_identity,
        system_maven_path,
    )

    files = inventory.get("files")
    if not isinstance(files, list):
        raise InventoryError("inventory files are invalid")
    skillsrc = next((item for item in files if item.get("project_path") == ".skillsrc"), None)
    if not isinstance(skillsrc, Mapping):
        raise InventoryError("execution baseline lacks .skillsrc")
    module_path = str(inventory.get("module"))
    prefix = "" if module_path == "." else module_path.rstrip("/") + "/"
    # a file the flags name (a task document, the CSV of cases) or a change brings with it (``_openspec_beside``) outside the module is a proved dependency file of the baseline, not a parent build manifest
    named = _flag_files(project, getattr(args, "docs", None), getattr(args, "cases", None)) if prefix else []
    outside_docs = {*named, *_openspec_beside(project, named)}
    dependency_ids = [
        str(item["opaque_id"]) for item in files
        if isinstance(item, Mapping) and item.get("origin") != "context" and item.get("project_path") in outside_docs
        and not str(item.get("project_path", "")).startswith(prefix)
    ]
    parent_ids = [
        str(item["opaque_id"])
        for item in files
        if isinstance(item, Mapping)
        and item.get("opaque_id") != skillsrc.get("opaque_id")
        and item.get("origin") != "context"
        and prefix
        and not str(item.get("project_path", "")).startswith(prefix)
        and item.get("opaque_id") not in dependency_ids
    ]
    context_ids = [str(item["opaque_id"]) for item in files if isinstance(item, Mapping) and item.get("origin") == "context"]
    execution_ids = [
        str(item["opaque_id"])
        for item in files
        if isinstance(item, Mapping)
        and item.get("opaque_id") != skillsrc.get("opaque_id")
        and item.get("opaque_id") not in parent_ids
        and item.get("opaque_id") not in dependency_ids
        and item.get("opaque_id") not in context_ids
    ]
    policy_profile = getattr(args, "profile", PROFILE_LOCAL_PILOT)
    runtime_facts: dict[str, Any] = {}
    if policy_profile == PROFILE_LOCAL_PILOT:
        test = module.get("test")
        if not isinstance(test, Mapping):
            raise InventoryError("selected module test configuration is invalid")
        adapter_id = str(test.get("adapter_id"))
        runtime_facts.update(adapter_id=adapter_id, build_profile=str(test.get("build_profile")), adapter_parameters=dict(test.get("adapter_parameters") or {}))
        if adapter_id == "maven:selected-symbols-v1":
            executable = str(system_maven_path(test.get("executable")))
            runtime_facts.update(executable_path=executable, executable_identity=runtime_identity(module_root, executable, adapter_id=adapter_id))
        else:
            interpreter = str(test["interpreter"]) if isinstance(test.get("interpreter"), str) else None
            wrapper = str(test["wrapper"]) if isinstance(test.get("wrapper"), str) else None
            runtime_facts.update(interpreter_path=interpreter, wrapper_path=wrapper,
                interpreter_identity=runtime_identity(module_root, interpreter) if interpreter is not None else None,
                wrapper_identity=runtime_identity(module_root, wrapper) if wrapper is not None else None)
    docs_read, docs_raw = _docs_read(project, getattr(args, "docs", None))
    _bound_docs(inventory, docs_raw)  # the one read of the documents is of the bytes the inventory binds
    requirement = {
        "module_id": module.get("id"),
        "selected_target": getattr(args, "target", None),
        "docs": _docs_projection(docs_read),
        # the CSV of --cases is the requirement document of an import; its bytes bind the requirement digest
        **({"cases": [{"path": rel, "sha256": _digest_bytes(data)} for rel, data in _input_files(project, [args.cases], "--cases")]}
           if getattr(args, "cases", None) else {}),
        **({"defect": {"path": args.defect, "sha256": args.defect_sha256}} if getattr(args, "defect", None) else {}),  # the requirement document of a defect run
    }
    requirement_digest = _digest_bytes(
        json.dumps(requirement, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    return build_execution_baseline(
        inventory,
        project_root=project,
        requirements={"requirement_id": f"scan-{_slug(getattr(args, 'target', None), getattr(args, 'docs', None))[:48]}", "digest": requirement_digest},
        skillsrc_file_id=str(skillsrc["opaque_id"]),
        skillsrc_authority=build_skillsrc_authority_receipt((project / ".skillsrc").read_bytes()),
        execution_file_ids=execution_ids,
        parent_build_file_ids=parent_ids,
        proved_dependency_file_ids=dependency_ids,
        context_file_ids=context_ids,
        policy_profile=policy_profile,
        **runtime_facts,
    )


def _scan_request(args: Any) -> dict[str, Any]:
    """The scan flags as given (the requested profile before any lowering) — kept in the run manifest."""
    cases = getattr(args, "cases", None)
    return {
        "module": getattr(args, "module", None), "docs": [str(doc) for doc in (getattr(args, "docs", None) or [])],
        "target": getattr(args, "target", None), "profile": getattr(args, "profile", PROFILE_LOCAL_PILOT),
        "accept_self_review": bool(getattr(args, "accept_self_review", False)),
        "disposition_policy": getattr(args, "disposition_policy", None),
        **({"no_pause": True} if getattr(args, "no_pause", False) else {}),  # a run without the pause after the marker
        **({"pause": True} if getattr(args, "pause", False) else {}),  # the human's own request of the pause after the marker: of this run only, the scan command does not repeat it
        **({"reference": str(args.reference)} if getattr(args, "reference", None) else {}),
        **({"defect": str(args.defect)} if getattr(args, "defect", None) else {}), **({"defect_sha256": args.defect_sha256} if getattr(args, "defect_sha256", None) else {}),
        **({"cases": str(cases)} if cases else {}), **({"cases_sha256": args.cases_sha256} if getattr(args, "cases_sha256", None) else {}),
        **({"check": args.check} if getattr(args, "check", None) else {}),  # scan --check: a check run, nothing for Zephyr
        **({"complement": args.complement} if isinstance(getattr(args, "complement", None), Mapping) else {}),
    }


def relative_to_project(project: Path, raw: Any) -> str:
    """A path as the person typed it (relative or absolute), as the path inside the project with posix separators — the form the context and the inventory know."""
    from tools.output_guard import local_path_text

    if not local_path_text(str(raw)):  # a share or a device is never looked at: not even by resolve()
        return str(raw).replace("\\", "/")
    path = Path(str(raw))
    try:
        return (path if path.is_absolute() else project / path).resolve().relative_to(project).as_posix()
    except (OSError, ValueError):
        return str(raw).replace("\\", "/")


def _request_key(project: Path, request: Mapping[str, Any]) -> tuple[Any, ...]:
    """The same request: the module (resolved by .skillsrc when not given), the --docs paths, the requested profile, the
    --reference and the --cases CSV; a request without --cases (and every journal of an earlier version) has ``None``."""
    module = request.get("module")
    if module is None:
        try:
            from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc

            modules = normalize_skillsrc(load_skillsrc(project / ".skillsrc"))["modules"]
            module = modules[0].get("id") if len(modules) == 1 else None
        except Exception:  # an unreadable .skillsrc: the scan itself will say so
            module = None
    docs = [relative_to_project(project, raw) for raw in request.get("docs") or []]
    cases = relative_to_project(project, request["cases"]) if request.get("cases") else None
    check = (request["check"],) if request.get("check") else ()  # a check is another request than the generation from the same files
    of_complement = (request["complement"].get("run_id"),) if request.get("complement") else ()  # and a complement of another run
    of_defect = (relative_to_project(project, request["defect"]), request.get("defect_sha256")) if request.get("defect") else ()  # the same slot, other words: another request
    return module, tuple(sorted(docs)), request.get("profile"), request.get("reference"), cases, *check, *of_complement, *of_defect


def _open_run_of(project: Path, request: Mapping[str, Any], skip: Sequence[Path] = ()) -> tuple[Path | None, list[str]]:
    """An unfinished run of the same request — its scan selected the context (CONTEXT_SELECTED) and its last
    attempt has no ATTEMPT_TERMINAL.  A run whose scan failed earlier never blocks; runs without ``scan_request``
    (created by an earlier version) are never compared.

    ``(the live run that blocks, the abandoned ones)``.  An unfinished run whose baseline check finds
    drift or fails is abandoned: it cannot go on, so it never blocks; the scan names it and leaves it as it is."""
    from tools import pilot_state as pilot
    from tools.run_journal import is_checked  # the journal takes this module: up the layers only inside a function

    roots = run_roots(project)
    abandoned: list[str] = []
    if not roots:
        return None, abandoned
    key = _request_key(project, request)
    for root in roots:
        if root in skip:  # a cut run the scan could not finish - the caller named it
            continue
        try:  # the manifest is never rewritten: its request is read without the lock, so only a run of the same request is taken (and waited for)
            manifest = json.loads(read_confined_bytes(project, root, root / "run-manifest.json") or b"{}")
            stored = manifest.get("scan_request") if isinstance(manifest, dict) else None
            if not isinstance(stored, Mapping) or _request_key(project, stored) != key:
                continue
            with run_lock.for_one_read(project, root.resolve()):  # for this look only, not to the end of the scan (the journal checks the manifest)
                state = pilot.derive_state(root)
                if not state["attempts"]:
                    continue
                attempt = state["attempts"][-1]
                selected = any(event["event_type"] == "CONTEXT_SELECTED" and event.get("attempt_id") == attempt["attempt_id"]
                               for event in state["events"])
                if not selected and attempt.get("state") != "TERMINAL":  # a scan cut before its first context batch
                    abandoned.append(f"{root.name} (scan оборван до первой пачки контекста)")
                if selected and attempt.get("state") != "TERMINAL" and not is_checked(state["events"], str(attempt["attempt_id"])):  # a closed check is closed
                    why = _left_mark(root) or _abandoned(project, root, attempt)
                    if why is None:
                        return root, abandoned
                    abandoned.append(f"{root.name} ({why})")
        except (OSError, KeyError, TypeError, ValueError) as error:
            abandoned += earlier_run_note(root, error)
            continue
    return None, abandoned


def _abandoned(project: Path, root: Path, attempt: Mapping[str, Any]) -> str | None:
    """Why an unfinished run cannot go on — the same baseline check as materialize/ingest and status; None when it can."""
    module_root = project if attempt.get("module") == "." else project.joinpath(*str(attempt.get("module")).split("/"))
    try:
        result = _baseline_check(project, root, attempt, module_root)
    except Exception:  # an unreadable baseline: the run cannot resume
        return "сверка baseline не прошла"
    if result.get("status") == "UNCHANGED":
        return None
    changed = result.get("changed") or []
    return f"дрейф: {len(changed)} файл(ов); этот прогон остаётся открытым по своему снимку, новый начат по текущим файлам" if changed else "сверка baseline не прошла"


def _run_in_progress(project: Path, root: Path, request: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from tools.finalize_attempt import finish_closes
    from tools.pilot_state import derive_state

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


def _scan_command(project: Path, request: Mapping[str, Any], *, extra: Sequence[str] = (), pause: bool = False) -> str:
    """The scan of the same request, its flags as given — printed for the human; the code never runs it.  Every value through
    ``printed`` (``COMMAND_NOT_PRINTABLE`` for one that cmd.exe, PowerShell or sh would read otherwise).  *pause*: the request of the human to stop after the marking is kept — for
    the request that was refused just now, not for the scan of the next run after one that was left (it is of one run)."""
    from tools.skillsrc_manifest import module_unasked  # the reader of .skillsrc: loaded where a scan looks at the file, as in every function here

    parts = [f"{printed(sys.executable)} -m tools.run_pipeline scan --project {printed(project)}"]
    if added := request.get("complement"):  # everything else is the source's
        return " ".join([*parts, f"--complement {printed(added['run_id'])}", *extra])
    if request.get("module") and not (request.get("check") and module_unasked(project)):  # a module the package took for a check is no word of a person
        parts.append(f"--module {printed(request['module'])}")
    parts += [f"--docs {printed(doc)}" for doc in request.get("docs") or []]
    if request.get("defect"):
        parts.append(f"--defect {printed(request['defect'])}")
    if not request.get("docs") and not request.get("cases") and not request.get("defect"):  # a scan with none is DOCS_REQUIRED: the command says where the document goes
        parts.append("--docs <документ>")
    if request.get("target"):
        parts.append(f"--target {printed(request['target'])}")
    parts.append(f"--profile {command_token(profile_word(request.get('profile') or PROFILE_LOCAL_PILOT))}")
    if request.get("accept_self_review"):
        parts.append("--accept-self-review")
    if request.get("no_pause"):
        parts.append("--no-pause")
    if pause and request.get("pause"):
        parts.append("--pause")
    if request.get("disposition_policy"):
        parts.append(f"--disposition-policy {command_token(request['disposition_policy'])}")
    if request.get("reference"):
        parts.append(f"--reference {printed(request['reference'])}")
    if request.get("cases"):  # the import of the same CSV, never a run of cases from code
        parts.append(f"--cases {printed(request['cases'])}")
    if request.get("check"):
        parts.append(f"--check {command_token(request['check'])}")
    return " ".join([*parts, *extra])


def left_temporaries(project: Path, root: Path, attempt: Mapping[str, Any], rows: Sequence[Mapping[str, Any]] | None = None) -> list[str]:
    """The temporary files of the package that a cut write of the accepted tests left beside them: a regular file in the folder of a file of the accepted delta (*rows*,
    read here when not given), under a name the package gives that file, holding the start of the accepted bytes or nothing.  Nothing is removed; anything else under
    such a name is a change of the project."""
    from tools.run_receipts import read_attempt_receipt, read_execution_inputs  # the receipts of the attempt are read by their owner, only in mode B

    attempt_id = str(attempt["attempt_id"])
    try:
        if rows is None:
            rows = read_attempt_receipt(root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")["record"]["delta"]["files"]
        module_root = project if attempt.get("module") == "." else project.joinpath(*str(attempt.get("module")).split("/"))
        named = []
        for row in rows:
            target = module_root / str(row["path"])
            if target.parent.is_dir():
                named += [(row, target, name) for name in os.listdir(target.parent) if is_temporary_of(name, target.name)]
        if not named:
            return []
        artifacts = read_execution_inputs(root, attempt_id)["automation_artifact"]["artifacts"]  # the accepted bytes, read only where such a name is met
        accepted = {item["path"]: str(item["content"]).encode("utf-8") for item in artifacts["generated_files"]}
    except (KeyError, OSError, TypeError, ValueError):
        return []
    found = set()
    for row, target, name in named:
        data = accepted.get(row["path"])
        if data is None or _digest_bytes(data) != row["content_digest"]:
            continue
        try:
            content = read_confined_bytes(project, target.parent, target.parent / name)  # a link or a folder under the name is refused
        except (OSError, ValueError):
            continue
        if content is not None and data.startswith(content):
            found.add((target.parent / name).relative_to(project).as_posix())
    return sorted(found)


RUNTIME_GONE = " (runtime недоступен)"  # the mark of a runtime that is not there now, among the changed files of status


def _baseline_check(project: Path, root: Path, attempt: Mapping[str, Any], module_root: Path, request: Any = None, *, of_status: bool = False) -> Mapping[str, Any]:
    """The one baseline check of materialize/ingest (with the request), scan and status (from the baseline alone); only reads.  ``of_status``:
    status alone does not judge again the bytes the scanner passed at ``scan`` (``drift_scan``)."""
    from tools.drift_scan import passed_inputs
    from tools.project_inventory import (
        baseline_external_input_paths,
        build_inventory,
        runtime_identity,
        validate_execution_baseline,
    )
    from tools.pilot_state import frozen_baseline, read_attempt_receipt

    baseline = frozen_baseline(root, attempt)
    try:
        durable_delta = read_attempt_receipt(root, str(attempt["attempt_id"]), "generated-delta", "ARTIFACT_PUBLISHED")["record"]["delta"]
    except (KeyError, OSError, TypeError, ValueError):
        if request is not None:
            raise
        durable_delta = {"files": []}
    module_prefix = "" if attempt["module"] == "." else str(attempt["module"]).rstrip("/") + "/"
    generated_paths = {module_prefix + str(row["path"]) for row in durable_delta["files"] if isinstance(row, Mapping)}
    current = build_inventory(
        project, module_root, skill_pack_root=ROOT, generated_roots=(root.parent,),
        proved_dependency_files=baseline_external_input_paths(project, baseline),
        scanned=passed_inputs(baseline) if of_status else None,
        of_baseline=True,
    )
    if left := set(left_temporaries(project, root, attempt, durable_delta["files"])):  # the package's own leftover is no change; one of the scan is in the baseline and stays
        from tools.run_journal import frozen_inventory  # the inventory the baseline names

        generated_paths |= left - {row.get("project_path") for row in frozen_inventory(project, root, str(baseline["inventory_digest"]))["files"]}
    current["files"] = [row for row in current["files"] if row.get("project_path") not in generated_paths]
    current["exclusions"] = [row for row in current["exclusions"] if row.get("project_path") not in generated_paths]  # the same set: a test of the package with a password is not a new secret input
    body = {key: value for key, value in current.items() if key != "digest"}
    current["digest"] = json_digest(body)
    if request is not None:
        # materialize/ingest: always against local-pilot-v1 with the runtime identity — never the baseline's own profile
        policy, adapter_id, build_profile, parameters = PROFILE_LOCAL_PILOT, request.adapter_id, request.build_profile, dict(request.typed_parameters)
        executable = request.executable if request.adapter_id == "maven:selected-symbols-v1" else None
    else:
        # status: the baseline's own profile, so that a cases-only attempt also names its changed files
        policy, adapter_id, build_profile = str(baseline.get("policy_profile")), baseline.get("adapter_id"), baseline.get("build_profile")
        parameters = baseline.get("adapter_parameters") if policy == PROFILE_LOCAL_PILOT else None
        executable = baseline.get("executable_path") if adapter_id == "maven:selected-symbols-v1" else None
    runtime = executable or str(baseline.get("interpreter_path") or baseline.get("wrapper_path"))
    vanished = None
    try:
        identity = runtime_identity(module_root, runtime, adapter_id=baseline.get("adapter_id")) if policy == PROFILE_LOCAL_PILOT else None
    except (OSError, ValueError):
        if request is not None:
            raise
        # status names the vanished runtime and still compares the files against the scan
        vanished = (runtime if adapter_id == "maven:selected-symbols-v1" else module_prefix + runtime) + RUNTIME_GONE
        identity_key = ("interpreter_identity" if baseline.get("adapter_id") == "pytest:selected-symbols-v1"
                        else "executable_identity" if baseline.get("adapter_id") == "maven:selected-symbols-v1" else "wrapper_identity")
        identity = baseline.get(identity_key)
    result = validate_execution_baseline(
        baseline, current, requirements=baseline["requirements"], adapter_id=adapter_id, build_profile=build_profile,
        adapter_parameters=parameters, runtime_identity_value=identity, policy_profile=policy, project_root=project,
    )
    pinned = read_run(root)["manifest"].get("scan_request") or {}
    if pinned.get("defect") and (moved := execution_gate.from_mode_b("defect_source", "drift_of")[0](project, pinned)) is not None:
        rest = [path for path in result.get("changed") or [] if path != moved]  # a file of the module is in the list already
        result = {**result, "status": "DECLARED_INPUT_DRIFT", "changed": [moved, *rest]}
    if vanished is None:
        return _of_the_rules(project, root, baseline, current, result)
    return {**result, "status": "DECLARED_INPUT_DRIFT", "changed": [vanished, *(result.get("changed") or [])]}


def _of_the_rules(project: Path, run_root: Path, baseline: Mapping[str, Any], current: Mapping[str, Any], result: Mapping[str, Any]) -> Mapping[str, Any]:
    """``result`` with ``rules_changed`` where the drift is of another version of the package: another scanner froze the baseline, and no file that differs
    was changed by a hand — each is as ``scan`` froze it, or one the rules of this version take and ``scan`` left out for a secret in its content."""
    if result.get("status") == "UNCHANGED" or not result.get("changed") or baseline.get("scanner_digest") == scanner_digest():
        return result
    frozen = {str(row["project_path"]): row["content_digest"] for key in ("inputs", "secret_inputs", "binary_inputs") for row in baseline.get(key) or []}
    receipt = read_inventory_receipt(project, run_root, run_root / "inventories" / (str(baseline["inventory_digest"]).removeprefix("sha256:") + ".json"))
    left = {str(row["project_path"]) for row in receipt["exclusions"] if str(row.get("scanner_rule_id")) in CONTENT_RULES}
    taken = {str(row["project_path"]) for row in current["files"]} & left
    root = project.resolve()
    for path in map(str, result["changed"]):
        if not holds_digest(root, path, frozen[path]) if path in frozen else path not in taken:
            return result
    return {**result, "rules_changed": True}


def check_cases(project: Path, cases: str) -> tuple[str, int, str, str | None]:
    """``(path, number of cases, the sentence of the values hidden, the sha256 the manifest pins or None)`` of the CSV of ``--cases`` — only reads; a refusal is ``HostStop`` or ``CasesImportError``."""
    from tools.cases_import import pinned_digest, read_cases, refuse_repeated_keys, refuse_secrets

    [(rel, data)] = _input_files(project, [cases], "--cases",
                                 outside_fix="CSV кейсов должен лежать внутри проекта: укажите --cases путём от корня проекта")
    skipped: list[str] = []
    cases = read_cases(data, hide=False, notes=skipped)
    hidden, note = refuse_secrets(project, rel, data, cases)
    refuse_repeated_keys(cases)  # after the rule of secrets: a Key that is a secret is refused there, never quoted here
    return rel, len(hidden), " ".join(filter(None, [note, *skipped])), pinned_digest(project, rel, data)


def _module_warnings(module: Mapping[str, Any], given: str | None) -> list[str]:
    """The warnings of the selected module: ``--module`` in the old hex form, a derived level of the autotests."""
    from tools.module_ids import legacy_warning
    from tools.skillsrc_manifest import level_derived_note

    note = level_derived_note(module) if execution_gate.execution_available() else None  # no execution in the delivery: no level to speak of
    found = [legacy_warning(module, given), f"TEST_LEVEL_DERIVED: {note[0]}; fix: {note[1]}" if note else None]
    return [item for item in found if item]


def refuse_long_root(project: Path) -> None:
    """A project too deep for this Windows: refused before the first write of a run, with the numbers and no path."""
    found = path_room_exceeded(project)
    if found:
        raise HostStop("PROJECT_PATH_TOO_LONG", f"путь к проекту — {found[0]} знаков, а Windows здесь пишет файлы с путём до {WINDOWS_PATH_ROOM}: "
                                               f"пакету хватает места, пока путь к проекту не длиннее {found[1]}", cause=f"{found[0]}:{found[1]}")


def preflight_skillsrc(project: Path) -> None:
    """``.skillsrc`` is read before a run is created — a directory, a link, an unreadable or a foreign file is a refusal
    with its fix and no run behind it (the run_id line of a scan means a run exists)."""
    from tools.skillsrc_manifest import load_skillsrc, skillsrc_file_problem

    refuse_long_root(project)  # first: no run can be written below a path too long
    path = project / ".skillsrc"
    problem = skillsrc_file_problem(path)
    if problem is not None:
        raise HostStop("SKILLSRC_UNREADABLE", problem)
    if path.is_file():
        load_skillsrc(path)


def scan_preflight(project: Path, docs: list[str] | None, cases: str | None, reference: str | None) -> None:
    """Every refusal of ``scan`` that comes before a run is created, in one place: ``scan`` and ``ready`` both call it, so ``ready`` stops where
    ``scan`` stops.  Raises ``HostStop`` or ``SkillsrcError``; reads only."""
    preflight_skillsrc(project)
    _cases_scope_files(_docs_entries(project, docs), cases)
    _reference_cases(project, reference)
    _style_samples(project)


_SCHEMA_CAUSE = re.compile(r"schema validation failed: [a-z0-9.-]+\.schema\.json")


def _inventory_invalid_detail(error: BaseException) -> str:
    """The cause of INVENTORY_INVALID — the kind of error and the schema or the module it names, never a text of the project."""
    from tools.pilot_state import ModulePathError

    if isinstance(error, InventoryError):
        return str(error)
    if isinstance(error, OSError):
        return "scan input is unreadable"
    if isinstance(error, ModulePathError):
        return f"scan input or receipt is invalid: {error}"
    if isinstance(error, ValueError) and _SCHEMA_CAUSE.fullmatch(str(error)):
        return f"scan input or receipt is invalid: {error}"
    return "scan input or receipt is invalid"


def _scan_context_plan(project: Path, args: Any, run_root: Path, frozen_inventory: Mapping[str, Any], module_root: Path,
                       task_info: tuple[list[str], set[str], dict[str, Any]], cases_only: bool = False) -> dict[str, Any]:
    """The context batches of the scan from the frozen inventory and the request (one function for a scan and for the repeat
    that finishes it); ``task_info`` is the result of ``_task_document_scope`` — its summary is filled in place.  Writes only the
    views of the document sections of the run."""
    task_ids, other_task_ids, context_summary = task_info
    selected_ids = _context_scope_ids(frozen_inventory, project, module_root, getattr(args, "target", None))
    # the task document of --docs always goes to the model; the other tasks of to_do do not.
    selected_ids = [opaque for opaque in selected_ids if opaque not in other_task_ids]
    selected_ids += [opaque for opaque in task_ids if opaque not in selected_ids]
    selected_ids += [opaque for opaque in _uncut_ids(frozen_inventory, context_summary.get("task_documents", []), getattr(args, "target", None)) if opaque not in selected_ids]
    context_summary["document_sections"] = _write_section_views(project, run_root, getattr(args, "docs", None), frozen_inventory)
    by_id = {str(item["opaque_id"]): str(item["project_path"]) for item in frozen_inventory["files"]}
    reference = _reference_cases(project, getattr(args, "reference", None))
    samples = _style_samples(project)  # the form of the team's cases: a receipt, an input of the generator, never context
    selected_ids = _without_cases_csv(selected_ids, frozen_inventory, getattr(args, "cases", None), reference and reference[0], samples and samples[0], getattr(args, "defect", None))
    context_summary["code_files"] = sum(1 for opaque in selected_ids if opaque not in task_ids and "to_do" not in by_id[opaque].split("/"))
    budget = _scan_context_budget(frozen_inventory, project)
    own, unread = own_tests(project, frozen_inventory)
    selected_ids, skipped, templates = _filtered_context(frozen_inventory, project, module_root, selected_ids, task_ids, budget, own,
                                                         cases_only, getattr(args, "target", None))
    context_skipped = skipped_summary(skipped)
    if templates["paths"]:
        context_summary["resource_files"] = {"files": len(templates["paths"]), "bytes": templates["bytes"], "paths": templates["paths"][:10]}
    batches = select_context_batches(
        frozen_inventory,
        project,
        selected_ids,
        byte_budget=budget,
        skipped=skipped,
        front=templates["ids"],
    )
    if reference is not None:
        context_summary["reference_cases"] = len(reference[2])
    if not batches:  # the closed manifest .skillsrc is always in the context, so this is not an honest run: nothing to cut or finish
        raise ContextSelectionError("the scan selected no context batch")
    return {"batches": batches, "context_skipped": context_skipped, "large_sources": large_sources(skipped), "reference": reference, "own_runs_unread": unread,
            "own_files": sum(row["reason"] == "CONTEXT_OWN_TEST" for row in skipped),  # the files hidden, not the files that are own
            "own_tests": own_tests_from(skipped),  # the same, named: the paths and the total
            **({"style_samples": samples} if samples else {})}


def _publish_context(run_root: Path, attempt_id: str, plan: Mapping[str, Any]) -> None:
    """The receipts of the plan the attempt has no event for, in batch order, then the reference receipt (all idempotent)."""
    from tools import pilot_state as pilot

    if plan.get("style_samples"):  # an input of every batch of the generator; first, so a scan cut after it still has batches to write (the repeat finishes it)
        pilot.publish_style_samples(run_root, attempt_id, *plan["style_samples"][:3])
    have = {str(event["artifact_digest"]) for event in pilot.derive_state(run_root)["events"]
            if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED"}
    for batch in plan["batches"]:
        if str(batch["receipt"]["digest"]) not in have:
            pilot.publish_context_selection(run_root, attempt_id, batch["receipt"])
    reference = plan["reference"]
    if reference is not None:  # a receipt for the review hint; never context or generator input
        pilot.publish_reference_cases(run_root, attempt_id, *reference[:3])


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
    return _durable_status(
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
        **extra,
        **({} if getattr(args, "complement", None) or getattr(args, "defect", None) or getattr(args, "change", None) else {"reuse": reuse}),  # a complement has its source, a defect and a check of a change take none: nothing to suggest
    )


def _scan_cut(run_root: Path, request: Mapping[str, Any] | None = None) -> str | None:
    """Why the scan of the run stopped before it was done - the context batches written against the count the
    receipts carry, or the reference receipt of ``--reference`` - else None.  Only reads."""
    from tools import pilot_state as pilot

    try:
        state = pilot.derive_state(run_root)
        attempt_id = str(state["attempts"][-1]["attempt_id"])
        if state["attempts"][-1].get("state") == "TERMINAL":
            return None
        unfinished = pilot.context_incomplete(run_root, attempt_id, state)
        if unfinished is not None:
            return f"{unfinished[0]} из {unfinished[1]} пачек контекста"
        if isinstance(request, Mapping) and request.get("reference") and pilot.read_reference_cases(run_root, attempt_id) is None:
            return "нет квитанции --reference"
    except (OSError, KeyError, IndexError, TypeError, ValueError):
        return None
    return None


def _marker_reuse(run_root: Path, attempt_id: str) -> dict[str, Any]:
    """The scan suggests an earlier accepted run whose context marker has the very same inputs; the agent decides."""
    from tools.carry import reason_for, say  # the table of the reasons: the scan says what ``next`` says
    from tools.pilot_state import marker_reuse_suggestion

    try:
        return marker_reuse_suggestion(run_root, attempt_id)
    except (ValueError, OSError, KeyError, TypeError) as error:  # a suggestion never stops the scan
        return {"run_id": None, "reason": say(reason_for("SEARCH_FAILED", error=error)), "code": "SEARCH_FAILED"}


def _skillsrc_defaults(project: Path, module: Mapping[str, Any]) -> dict[str, Any]:
    """A test framework the build files of the module do not show was taken by default — say so."""
    from tools.discover_project import module_test_evidenced

    framework = (module.get("test") or {}).get("framework") if isinstance(module.get("test"), Mapping) else None
    if framework is None or module_test_evidenced(project, module):
        return {}
    return {"skillsrc_defaults": [
        f"{shown_word(module.get('id'), '.skillsrc: id модуля')}: test.framework={shown_word(framework, '.skillsrc: test.framework')} указан в .skillsrc, а в сборке модуля нет признака тестового "
        f"фреймворка; проверьте, что тесты модуля на {shown_word(framework, '.skillsrc: test.framework')}, иначе исправьте .skillsrc"]}


TASK_DOC_FIX = ("документ задачи должен лежать внутри проекта, вне исключённых папок (.git, build, node_modules и т. п.), "
                "быть текстом без секретов и не лежать в самом пакете: перенесите его или уберите названную причину")


_NAME_RULES = {"secret-filename-v1": "secret-filename", "secret-directory-v1": "secret-directory", "filename-dotenv-v1": "dotenv-name", "private-extension-v1": "private-extension"}


def _secret_word(stem: str) -> str:
    """The word of a file name the rule ``secret-filename-v1`` takes for a secret, as it stands in the name: one part, else two joined by their own separator
    (cut at «. _ -»), that the rule alone refuses — asked of the rule itself, so the words are never listed here twice."""
    parts = list(re.finditer(r"[^._-]+", stem))
    for size in (1, 2):  # a single part first: «auth-credentials» is «credentials», «api_key» only as two
        for start in range(len(parts) - size + 1):
            word = stem[parts[start].start():parts[start + size - 1].end()]
            if (found := secret_rule(Path(word + ".md"), b"")) and found[0] == "secret-filename-v1":
                return word
    return "secret"


def _name_fix(cause: str, path: str) -> str:
    """The way out for a document the inventory leaves out by the name or the place of its file (the rule is the inventory's, the words are the same rule's)."""
    if cause == "secret-filename":
        word = _secret_word(Path(path).stem)
        return (f"в имени файла слово «{word}»: оно похоже на файл с секретами, и такие файлы пакет модели не отдаёт; переименуйте документ без этого слова, "
                "содержимое пакет проверяет отдельно")
    if cause == "secret-directory":
        folder = next((part for part in path.split("/")[:-1] if part.casefold() in SECRET_DIRS), "")
        return f"документ лежит в папке «{folder}», которую пакет считает хранилищем секретов и модели не отдаёт: перенесите документ из этой папки"
    if cause == "dotenv-name":
        return "имя файла начинается или кончается на .env, как у файла настроек, и пакет модели такие файлы не отдаёт: переименуйте документ (например, requirements.md)"
    return "расширение файла такое же, как у ключей и сертификатов, и пакет модели такие файлы не отдаёт: сохраните документ как .md или .txt"


def task_doc_cause(note: str) -> str:
    """The cause of a refusal by the name or the place of the file (the key of ``fixes.TASK_DOC_REASONS``) out of the text that names the rule, or ""."""
    found = re.search(r"правилом ([a-z0-9-]+)", note)
    return _NAME_RULES.get(found.group(1), "") if found else ""


def task_doc_fix(path: str, note: str = "") -> str:
    """The fix of TASK_DOC_OUTSIDE_CONTEXT; ``note`` is the text of the refusal, that names the rule the inventory left the document out by."""
    cause = task_doc_cause(note)
    fix = _name_fix(cause, path) if cause else TASK_DOC_FIX
    return fix + ("; файл взят из папки в --docs? назовите области файлами, без этого" if path.startswith("openspec/") else "")


def _under_to_do(project_path: str) -> bool:
    return "to_do" in project_path.split("/")[:-1]


def _flag_files(project: Path, docs: list[str] | None, cases: str | None) -> list[str]:
    """The files the flags of the scan name — the documents of --docs, the CSV of --cases: the one list of what joins the inventory from outside the module."""
    named = [row["path"] for row in _docs_entries(project, docs)]
    return [*named, *([cases] if cases and cases not in named else [])]


_OPENSPEC_DELTA = re.compile(r"^openspec/changes/((?:archive/)?[^/]+)/specs/.+/spec\.md$")


def _openspec_beside(project: Path, named: Sequence[str]) -> list[str]:
    """What the walk of a module at the root of the project takes for a change ``--docs`` names by a delta, and a module in a folder of its own does not: the spec.md of every area
    (the base of the comparison and the neighbours) and the files of that change.  No link is followed; what the rules of the inventory leave out stays out, with no stop of its own."""
    changes = sorted({match.group(1) for path in named if (match := _OPENSPEC_DELTA.match(path))})
    root, found = project.resolve(), []
    for top, name in [*([("openspec/specs", "spec.md")] if changes else []), *((f"openspec/changes/{change}", "") for change in changes)]:
        if through_link(root, root / top):
            continue
        for folder, _folders, files, _links in walk_confined(root / top):
            found += [(folder / file).relative_to(root).as_posix() for file in files if (file == name if name else file.endswith(".md"))]
    return sorted(set(found) - set(named))


def _secret_numbers(project: Path, path: str) -> list[int]:
    """The lines of the secret of a file of the project that the inventory leaves out, a plain file with no link on the way; empty where none can be told."""
    try:
        file = plain_file(project.resolve(), path)
        return [] if file is None else secret_lines(file, file.read_bytes(), path)
    except (OSError, ValueError):
        return []


def _lines_said(numbers: Sequence[int]) -> str:
    """«3», «3 и 5», «3, 5 и 9»."""
    said = [str(number) for number in numbers]
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} и {said[-1]}"


def _said_path(path: str) -> str:
    """A path of the project as a message carries it: one visible line, and never a name that reads as a password."""
    return shown_word("".join(sign if sign.isprintable() else " " for sign in path), "имя файла")


def _outside_stop(project: Path | None, path: str, note: str, said: str) -> HostStop:
    """TASK_DOC_OUTSIDE_CONTEXT of a document the inventory does not hold.  ``note`` names the rule that left it out; of a secret in its content the
    words name the lines and the rule stands in the field ``rule``."""
    found = re.search(r"правилом ([a-z0-9-]+)", note)
    rule = found.group(1) if found else ""
    if rule in CONTENT_RULES:
        numbers = _secret_numbers(project, path) if project else []
        where = f"в {'строках' if len(numbers) > 1 else 'строке'} {_lines_said(numbers)} " if numbers else ""
        said = (f"Документ задачи {_said_path(path)} модель не получит: {where}значение похоже на пароль или токен. "
                f"Уберите {'значения' if len(numbers) > 1 else 'значение'} и повторите команду")
    stop = HostStop("TASK_DOC_OUTSIDE_CONTEXT", said, task_doc_fix(path, note), cause=task_doc_cause(note))
    stop.rule = rule
    return stop


_NAMED_SECRETS = frozenset({"secret-filename-v1", "secret-directory-v1"})  # beside the content rules; a .env and a key are left out as expected
_FILES_SAID = 3


def secret_warnings(project: Path, docs: list[str] | None, exclusions: Sequence[Mapping[str, Any]]) -> list[str]:
    """What the answer of scan warns of: the files the model does not get for a secret, and a token of a header in a document of the task."""
    said = []
    rows = sorted((row for row in exclusions if str(row.get("scanner_rule_id")) in CONTENT_RULES | _NAMED_SECRETS),
                  key=lambda row: (str(row["scanner_rule_id"]) in _NAMED_SECRETS, str(row["project_path"])))
    if rows:
        names = []
        for row in rows[:_FILES_SAID]:
            numbers = _secret_numbers(project, str(row["project_path"])) if row["scanner_rule_id"] in CONTENT_RULES else []
            lines = f" ({'строки' if len(numbers) > 1 else 'строка'} {_lines_said(numbers)})" if numbers else ""
            names.append(_said_path(str(row["project_path"])) + lines)
        more = f", ещё {len(rows) - _FILES_SAID}" if len(rows) > _FILES_SAID else ""
        said.append(f"Модели не пойдут файлы, где значение похоже на пароль или токен: {len(rows)} — {', '.join(names)}{more}. "
                    "Нужен такой файл — уберите из него значение.")
    if docs:
        entries, _raw, texts = _docs_full(project, docs)
        for entry in entries:
            if numbers := header_lines(texts[entry["path"]], entry["content"]):
                said.append(f"В документе {_said_path(entry['path'])}, {'строки' if len(numbers) > 1 else 'строка'} {_lines_said(numbers)}, значение заголовка "
                            "похоже на настоящий токен; модель его увидит. Если он настоящий — замените заглушкой и повторите команду")
    return said


def twin_heading_warnings(project: Path, docs: list[str] | None) -> list[str]:
    """``--docs path#Section`` takes the first heading of that title: said where the file has more than one, so the person knows which section the run reads."""
    if not docs:
        return []
    entries, _raw, texts = _docs_full(project, docs)
    said = []
    for entry in (row for row in entries if "section" in row):
        rows = headings(texts[entry["path"]])
        for name in entry["section"].split(SECTION_JOIN):
            lines = [line for line, _level, title in rows if title == name]
            if len(lines) > 1:
                said.append(f"В документе {_said_path(entry['path'])} несколько заголовков «{shown_word(name, 'заголовок')}», строки {_lines_said(lines)}: "
                            f"взят раздел со строки {lines[0]}. Нужен другой — сделайте названия разными.")
    return said


def outside_task_problems(project: Path, module_root: Path, docs: list[str] | None, cases: str | None) -> tuple[list[Path], list[tuple[str, HostStop]]]:
    """``(the files the flags of the scan name that lie in the project outside the module, [(path, the stop of each document the rules of the inventory leave out)])``.
    A CSV of --cases they leave out is not a stop of a document here: it is the stop ``CASES_CSV_NOT_IN_INVENTORY`` of ``cases_left_out``, said by the plan once the inventory is built,
    for the CSV inside the module and outside it alike.  ``scan`` stops on the first of the stops, ``ready`` says them all."""
    from tools.project_inventory import outside_task_documents

    named = _flag_files(project, docs, cases)
    files, problems = outside_task_documents(project, module_root, [*named, *_openspec_beside(project, named)], skill_pack_root=_scan_skill_pack_root(project))
    stops = [(path, _outside_stop(project, path, problem, f"документ задачи {path} не может войти в inventory: {problem} — модель его не получит"))
             for path, problem in problems.items() if path in named and not (path == cases and path not in [row["path"] for row in _docs_entries(project, docs)])]
    return files, stops


def csv_place_reason(project: Path, path: str) -> str | None:
    """Why the CSV of ``--cases`` cannot join the inventory by its place or its name (a folder the rules leave out, a secret in the name) — never by what it holds: a cell that looks like a
    password is hidden on scan and the CSV is taken, as it always was."""
    from tools.project_inventory import task_document_problem  # as ``outside_task_problems`` takes it: asked only for a CSV the inventory lacks

    return task_document_problem(project, path, skill_pack_root=_scan_skill_pack_root(project), contents=b"")


def cases_csv_stop(path: str, reason: str) -> HostStop:
    """``CASES_CSV_NOT_IN_INVENTORY``: the CSV of ``--cases`` is a file the run binds by the digest of its inventory; one the inventory leaves out cannot be told changed after ``scan``."""
    return HostStop("CASES_CSV_NOT_IN_INVENTORY", f"CSV кейсов {path} не войдёт в опись прогона: {reason}; такой прогон не сможет проверить, что CSV не менялся после scan")


def cases_left_out(project: Path, inventory: Mapping[str, Any], cases: str | None) -> HostStop | None:
    """The stop for the CSV of ``--cases`` the built inventory does not hold — a folder the rules leave out in the module, the module itself at ``.`` included — with the reason a document
    of ``--docs`` in the same place gets (``csv_place_reason``, else the rule that excluded the folder); None where the inventory holds it, or leaves it out for what it holds (a cell like a password: hidden on scan, the CSV is taken; outside the module the inventory has no row for it)."""
    if not cases or any(isinstance(item, Mapping) and str(item["project_path"]) == cases for item in inventory.get("files", [])):
        return None
    reason, rows = csv_place_reason(project, cases), [row for row in inventory.get("exclusions", []) if row.get("project_path") == cases]
    if reason is None and (not rows or any(row.get("scanner_rule_id") in CONTENT_RULES for row in rows)):  # by its content only, or outside the module where the inventory says nothing of it
        return None
    return cases_csv_stop(cases, reason or _exclusion_note(inventory, cases).strip(" ()"))


def skillsrc_left_out(project: Path, inventory: Mapping[str, Any]) -> HostStop | None:
    """The stop for the ``.skillsrc`` the built inventory does not hold: the file is on the disk, and the run binds its baseline to it, so without it the run cannot begin.  The reason is the rule that
    left it out, in its words — a value like a password: the line that holds it, never the value."""
    from tools.secret_rules import quoted_line_rule  # as the inventory takes the rules of the secrets: judged here only for the file it has left out

    path = project / ".skillsrc"
    if not path.is_file() or any(isinstance(item, Mapping) and item.get("project_path") == ".skillsrc" for item in inventory.get("files", [])):
        return None
    rule = next((str(row.get("scanner_rule_id")) for row in inventory.get("exclusions", []) if row.get("project_path") == ".skillsrc"), "")
    if rule in CONTENT_RULES:
        text = path.read_bytes().decode("utf-8", "replace").splitlines()
        line = next((number for number, each in enumerate(text, start=1) if quoted_line_rule(path.suffix, each) is not None), None)
        return HostStop("SKILLSRC_NOT_IN_INVENTORY", f"в .skillsrc, {f'строка {line}, ' if line else ''}значение похоже на пароль: файл не войдёт в прогон",
                        "уберите его или впишите имя переменной окружения и повторите команду")
    return HostStop("SKILLSRC_NOT_IN_INVENTORY", f".skillsrc исключён правилом {rule}: файл не войдёт в прогон" if rule else "в описи прогона нет .skillsrc: файл не войдёт в прогон")


def _outside_task_files(project: Path, module_root: Path, docs: list[str] | None, cases: str | None) -> list[Path]:
    """The files the flags of the scan name (--docs, --cases) that lie in the project outside the module (the root of a multi-module project):
    they join the inventory as parent files, bound by its digest, and are read as documents only.  A document the rules of the
    inventory leave out stops the scan with its rule."""
    files, stops = outside_task_problems(project, module_root, docs, cases)
    if stops:
        raise stops[0][1]
    return files


def archive_without_cases(task_paths: Sequence[str], cases: bool) -> HostStop | None:
    """The stop for an archived OpenSpec change named in ``--docs`` without ``--cases``: the archive is the change of the cases a CSV holds already — it is judged against them, never alone.
    One function for the plan (the request, before any inventory) and for the scope of the task documents (``scan`` and the envelope)."""
    from tools.build_context import openspec_archive_deltas  # a cycle at the top: build_context takes ``printed_or`` back from here
    from tools.doc_sections import split_spec  # as ``_read_docs`` takes it: the section of a document is read only where documents are

    archived = [] if cases else openspec_archive_deltas([split_spec(path)[0] for path in task_paths])
    if not archived:
        return None
    shown = ", ".join(archived[:3]) + (f" и ещё {len(archived) - 3}" if len(archived) > 3 else "")
    return HostStop("OPENSPEC_SOURCE_CONFLICT", f"в --docs назван архив OpenSpec ({shown}), а CSV кейсов не указан: архив идёт только вместе с CSV", cause="archive-without-cases")


def left_out_documents(inventory: Mapping[str, Any], entries: Sequence[Mapping[str, str]], project: Path | None = None) -> list[tuple[str, HostStop]]:
    """``[(path, stop)]`` for each document of --docs (``entries``) that the inventory of the module does not hold — the stop ``scan`` raises on the first of them."""
    by_path = {str(item["project_path"]) for item in inventory.get("files", []) if isinstance(item, Mapping)}
    left: list[tuple[str, HostStop]] = []
    for row in entries:
        path = str(row["path"])
        if path not in by_path:
            note = _exclusion_note(inventory, path)
            left.append((path, _outside_stop(project, path, note, f"документ задачи {path} не входит в inventory выбранного модуля{note} — модель его не получит")))
    return left


ANSWERS_BESIDE = "Рядом с документом лежит {path}, а в --docs его нет: ответы не учтены. Повторите тот же scan с --docs {flag} и --new-run."
ANSWERS_BESIDE_LINK = "Рядом с документом лежит ссылка {path}: пакет по ней не ходит, ответы из неё не учтены."


def _answers_left(project: Path, task_paths: Sequence[str]) -> list[str]:
    """What ``scan`` says of a file of answers that stands beside a document of --docs and is not named: ``otvety.md``, and ``<name>.otvety.md`` only beside ``<name>.*`` of --docs —
    the numbers of two documents often coincide.  Told by its record alone (``os.scandir``): a link is named and never followed."""
    from tools.case_selection import shown  # it takes the writer of the run: up the layers only inside a function

    found: dict[str, str] = {}
    own = {path.rsplit(".", 1)[0] + "." + ANSWERS_NAME for path in task_paths}  # the answers named after a document of --docs
    for folder in {path.rsplit("/", 1)[0] + "/" if "/" in path else "" for path in task_paths if not path.startswith("openspec/")}:
        if through_link(project, project / folder):
            continue
        try:
            with os.scandir(project / folder) as entries:
                for entry in entries:
                    path = folder + entry.name
                    if path in task_paths or not is_answers_file(path) or (entry.name != ANSWERS_NAME and path not in own):
                        continue
                    details = entry.stat(follow_symlinks=False)
                    if entry.is_symlink() or getattr(details, "st_file_attributes", 0) & 0x400:
                        found[path] = ANSWERS_BESIDE_LINK.format(path=shown(path, 200))
                    elif stat.S_ISREG(details.st_mode):
                        found[path] = ANSWERS_BESIDE.format(path=shown(path, 200), flag=printed_or(path, "<путь к файлу ответов>"))
        except OSError:
            continue
    return [found[path] for path in sorted(found)]


def _task_document_scope(inventory: Mapping[str, Any], project: Path, docs: list[str] | None, module_root: Path | None = None,
                         cases: bool = False) -> tuple[list[str], set[str], dict[str, Any], list[str]]:
    """``(ids of the task documents, ids of other tasks' files in to_do, summary, warnings)``.

    A document of --docs must be a file of the module's inventory (its bytes are bound by the inventory digest);
    otherwise the scan stops with TASK_DOC_OUTSIDE_CONTEXT — cases without their requirements are no cases.
    """
    files = [item for item in inventory.get("files", []) if isinstance(item, Mapping)]
    by_path = {str(item["project_path"]): item for item in files}
    to_do = [item for item in files if _under_to_do(str(item["project_path"]))]
    from tools.build_context import (OPENSPEC_PATH, RequirementConflict, openspec_applied, openspec_change_only, openspec_unmarked_areas, openspec_context_only, openspec_gone_names, openspec_live_changes,
                                     openspec_partial_archives, openspec_selected_changes, openspec_unnamed_archive_areas, openspec_unnamed_areas, openspec_unnamed_baseline,
                                     openspec_unselected)
    from tools.scan_rules import include_mode

    if not docs:
        excludes = skillsrc_exclude(project, module_root) if module_root else ()  # the filter of the context leaves these out: the model does not get them
        if len(live := sorted(openspec_live_changes([path for path in by_path if include_mode(path, excludes) != "full"]))) > 1:  # no answer of the model can compose two
            raise HostStop("OPENSPEC_SOURCE_CONFLICT", "в проекте несколько живых изменений OpenSpec, а --docs не задан: " + ", ".join(live),
                           fix="повторите scan с --docs: папка одного изменения (openspec/changes/<имя>) и папки или spec.md его областей (openspec/specs/<область>) — --new-run не нужен", cause="several-changes-without-docs")
        warnings = []
        if to_do:
            size = sum(int(item.get("size") or 0) for item in to_do)
            warnings.append(f"модели уйдут все документы из to_do — {len(to_do)} файл(ов), {size} байт; укажите --docs документа задачи")
        return [], set(), {"task_documents": [], "other_tasks_skipped": 0}, warnings
    entries, raw = _docs_read(project, docs)
    task_paths = [row["path"] for row in entries]
    if (left := left_out_documents(inventory, entries, project)):
        raise left[0][1]
    if (archive := archive_without_cases(task_paths, bool(cases))) is not None:
        raise archive
    task_ids = [str(by_path[path]["opaque_id"]) for path in task_paths]
    _bound_docs(inventory, raw)
    others = {str(item["opaque_id"]) for item in to_do if str(item["project_path"]) not in task_paths}
    task_count = len(others)
    sectioned = [row["path"] for row in entries if row.get("section") and OPENSPEC_PATH.fullmatch(row["path"])]  # ``path#Section`` of a file of OpenSpec
    if deltas := [path for path in sectioned if not path.startswith("openspec/specs/")]:
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "дельта OpenSpec названа разделом (путь#Раздел): " + ", ".join(deltas), cause="delta-section")
    base = openspec_change_only(task_paths, list(by_path), bool(cases))
    if unnamed := [path for path in openspec_unnamed_areas(task_paths, list(by_path)) if path not in base]:  # a change of an area whose spec.md is no requirements of the run
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "изменение OpenSpec меняет область, чей spec.md не назван в --docs: " + ", ".join(unnamed),
                       fix="назовите spec.md области изменения: " + " ".join(f"--docs {printed(path)}" for path in unnamed))
    composed = [row for row in entries if row["path"] not in sectioned] + (_docs_entries(project, sectioned) if sectioned else [])  # a change is compared with the whole spec.md of an area
    if base:  # change only (25.11): the spec.md of its areas is the base, the other spec.md and the proposal give the neighbours — as the marker composes them
        excludes = skillsrc_exclude(project, module_root) if module_root else ()
        areas = [path for path in by_path if openspec_unnamed_baseline(path, task_paths) and path not in base and include_mode(path, excludes) != "full"]
        proposals = [path for name in sorted(openspec_selected_changes(task_paths)) if (path := f"openspec/changes/{name}/proposal.md") in by_path]
        context = []
        for path in [*areas, *proposals]:  # files the person did not name: one that does not read gives no neighbours, never a stop
            try:
                context += _docs_entries(project, [path])
            except (HostStop, ValueError):
                continue
        composed += [{**row, "base": True} for row in _docs_entries(project, base)] + [{**row, "context": True} for row in context]
    try:  # what the delta says, composed with the specification: a real difference stops the scan here, not after the step of the model
        applied, removed = openspec_applied(composed)
    except RequirementConflict as conflict:
        raise HostStop(conflict.code, str(conflict), cause=conflict.cause) from conflict
    if cases and (partial := openspec_partial_archives(task_paths, list(by_path))):  # an update of cases judges the whole archived change: no delta is left out silently
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "названы не все дельты архивного изменения: " + ", ".join(partial),
                       fix="назовите архивное изменение папкой: " + " ".join(f"--docs {printed('openspec/changes/archive/' + name)}" for name in partial))
    if cases and (unnamed := openspec_unnamed_archive_areas(task_paths, list(by_path))):  # the cases of an area whose spec.md is not named would stay unjudged
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "архивное изменение меняет область, чей spec.md не назван в --docs: " + ", ".join(unnamed),
                       fix="назовите spec.md области изменения: " + " ".join(f"--docs {printed(path)}" for path in unnamed))
    gone, touched = openspec_gone_names(entries) if cases else ([], 0)
    if gone and len(gone) == touched:  # no name of the delta is a requirement now: no row would be judged, and no answer of the model can change that
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "имена дельты не найдены среди нынешних требований: " + ", ".join(gone[:5]),
                       fix="назовите в --docs spec.md области, где эти требования есть сейчас, или дельту, которая их меняет", cause="gone-names")
    if not cases and task_paths and any(map(openspec_context_only, task_paths)) and all(openspec_context_only(path) or is_answers_file(path) for path in task_paths):
        raise HostStop("OPENSPEC_SOURCE_CONFLICT", "в изменении нет ни одного требования, есть только " + ", ".join(path for path in task_paths if openspec_context_only(path)), cause="no-delta")
    skipped = openspec_unselected(list(by_path), task_paths)  # the other live changes and the archive: not selected by --docs, no context
    others |= {str(by_path[path]["opaque_id"]) for path in skipped}
    warnings = [f"{path} — OpenSpec контекст (proposal/design/tasks), не требования: строк требований из него нет" for path in task_paths if openspec_context_only(path)]
    warnings += [f"имена дельты не найдены среди нынешних требований, их кейсы не судятся: {', '.join(gone[:5])}"] * bool(gone)
    warnings += [f"изменение {name}: уже вписано в спецификацию, требований: {count}; они берутся из изменения, как обычно" for name, count in sorted(applied.items())]
    warnings += removed  # a REMOVED whose name the specification lacks: gone already, or a name that does not match
    warnings += [UNMARKED_BASELINE.format(area=area) for area in openspec_unmarked_areas([row for row in entries if not row.get("section")])]  # a prose spec.md: no regression of the area
    if skipped:
        names = sorted({path.split("/")[2] for path in skipped if not path.startswith("openspec/changes/archive/")})
        archive = sum(path.startswith("openspec/changes/archive/") for path in skipped)
        size = sum(int(by_path[path].get("size") or 0) for path in skipped)
        warnings.append("OpenSpec: не применяются и в модель не идут: " + ", ".join(names + ([f"архив ({archive} файл(ов))"] if archive else []))
                        + f" — {len(skipped)} файл(ов), {size} байт; изменение выбирают файлы в --docs")
    warnings += _answers_left(project, task_paths)
    return task_ids, others, {"task_documents": task_paths, "other_tasks_skipped": task_count}, warnings


def _exclusion_note(inventory: Mapping[str, Any], path: str) -> str:
    for row in inventory.get("exclusions", []):
        excluded = str(row.get("project_path"))
        if path == excluded or path.startswith(excluded + "/"):
            return f" (исключён правилом {row.get('scanner_rule_id')}: {excluded})"
    return " (он вне корня модуля)"


def _left_mark(root: Path) -> str | None:
    """Why the scan skips this run — only when the mark names the run's last attempt (read confined)."""
    from tools.pilot_state import left_attempt

    try:
        return "оставлен до ревью кейсов (finish --abandon LEFT_BEFORE_REVIEW)" if left_attempt(root) else None
    except (OSError, ValueError):
        return None


# Public names for run_pipeline (the command scan and status) and the modules that take them: the same objects under names
# without an underscore (P1).
baseline_check = _baseline_check
durable_status = _durable_status
read_skillsrc_binding = _read_skillsrc_binding
docs_entries = _docs_entries
docs_full = _docs_full
init_skillsrc_run = _init_skillsrc_run
resolve_scan_module = _resolve_scan_module
scan_skill_pack_root = _scan_skill_pack_root
scan_execution_baseline = _scan_execution_baseline
scan_request = _scan_request
open_run_of = _open_run_of
run_in_progress = _run_in_progress
scan_command = _scan_command
left_mark = _left_mark
module_warnings = _module_warnings
inventory_invalid_detail = _inventory_invalid_detail
scan_context_plan = _scan_context_plan
publish_context = _publish_context
scan_payload = _scan_payload
scan_cut = _scan_cut
outside_task_files = _outside_task_files
task_document_scope = _task_document_scope
scan_baseline_blockers = _baseline_blockers
exclusion_note = _exclusion_note
scan_context_budget = _scan_context_budget
