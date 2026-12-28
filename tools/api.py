"""FaT-10: thin JSON commands over the package functions the Skills tell the agent to call.

One command calls exactly one function and prints what it returned; ``prepare`` and ``submit`` add what comes next (``tools.next_step``,
the rule of ``status``). A refusal of the function is the command's refusal (code 2) with the same code and message; a validator's
diagnostics are ``invalid`` (code 1) with the list unchanged. No command loops or launches a model; only ``submit --follow`` goes on to the steps of the code behind an accepted answer (``_followed_on``), one pass.

python -m tools.api prepare|submit --run-root <run> --stage <id> ...
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import io
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Sequence

from tools import canonical_document, next_step, output_guard, run_store, stage_steps, step_limits, step_size
from tools.fixes import AFTER_A_CHECK, CHECKS_HUMAN, CHECKS_MOST, RETRY_SPENT, after_a_check, named_human, refused_answer
from tools.json_cli import JsonArgumentParser, emit_json, error_envelope
from tools.refusal_log import checks_refused, record_refusal
from tools.run_journal import closure_cache
from tools.schema_validation import StrictJsonError, load_json_strict, loads_json_strict


def plain(value: Any) -> Any:
    """JSON form of a function result without changing its meaning."""
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": len(value), "sha256": "sha256:" + hashlib.sha256(bytes(value)).hexdigest()}
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        if all(isinstance(key, str) for key in value):
            return {key: plain(item) for key, item in value.items()}
        return [{"key": plain(key), "value": plain(item)} for key, item in value.items()]
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


@dataclasses.dataclass(frozen=True)
class _JsonFile:
    path: str

    def __fspath__(self) -> str:  # a path to the parser: a share is refused while the arguments are read
        return self.path


def _json(path: str) -> _JsonFile:
    """A JSON input: read in ``main``, once its path is known to be inside the project (``_read_inputs``)."""
    return _JsonFile(path)


def _input_project(args: argparse.Namespace) -> Path | None:
    """The project an input file must be in — strictly the anchor: the project of ``--run-root`` (a path that is no run is refused);
    None — no anchor at all, the file lies in a run (``run_store.input_file``)."""
    run_root = getattr(args, "run_root", None)
    return run_store.existing_run(run_root)[0] if run_root is not None else None


def _read_inputs(args: argparse.Namespace) -> None:
    """Every JSON input file of the command (``--document``), read only after ``run_store.input_file`` took its path."""
    anchor: list[Path | None] = []

    def project() -> Path | None:
        if not anchor:
            anchor.append(_input_project(args))
        return anchor[0]

    def read(flag: str, value: _JsonFile) -> Any:
        root = project()  # a --run-root that is no run is refused as it is
        try:
            return load_json_strict(run_store.input_file(value.path, root))
        except output_guard.OutputRefused:
            raise
        except Exception as error:
            raise ValueError(f"INVALID_ARGUMENT: argument {flag}: {value.path}: {error}; fix: {flag} — путь к JSON-файлу на диске") from error

    for name, value in list(vars(args).items()):
        if isinstance(value, _JsonFile):
            setattr(args, name, read("--" + name.replace("_", "-"), value))


@dataclasses.dataclass(frozen=True)
class _Answer:
    value: Any
    raw_bytes: int
    sha256: str = ""  # of the bytes read and parsed: the very same file refused again spends no retry


def _load_answer(path: str, project: Path | None = None) -> _Answer:
    """A model answer file — its strict JSON and its raw size. Read in ``main`` and refused with the code of the
    refusal and its fix (a JSON cut in the middle is MODEL_OUTPUT_TRUNCATED), not by argparse as «check the flags»; the
    path inside the project first (``run_store.input_file``)."""
    try:
        raw = run_store.input_file(path, project).read_bytes()
    except OSError as error:
        raise ValueError(f"ANSWER_FILE_UNREADABLE: {path}: {error.strerror or error}; fix: ответ модели — файл в слоте стадии (answer_slot из prepare или status) "
                         "или путь к файлу ответа на диске; запиши ответ в файл и повтори") from error
    digest = hashlib.sha256(raw).hexdigest()
    try:
        return _Answer(loads_json_strict(raw.decode("utf-8-sig")), len(raw), digest)  # a byte order mark of the editor that wrote the file is no part of the JSON
    except (UnicodeDecodeError, StrictJsonError) as error:
        if step_limits.looks_truncated(raw.decode("utf-8-sig", "replace")):
            refused = ValueError(step_limits.truncated_message(len(raw)) + "; fix: " + step_limits.TRUNCATED_FIX)
        else:
            refused = ValueError(f"ANSWER_JSON_INVALID: {path}: {error}; fix: " + step_limits.JSON_INVALID_FIX)
        refused.answer_sha256 = digest  # type: ignore[attr-defined]  # the line of the refusal keeps it
        raise refused from error


def _yes_no(value: str) -> bool:
    """The host's own statement (`--fresh-context yes|no`), never derived by the code."""
    if value not in {"yes", "no"}:
        raise argparse.ArgumentTypeError(f"{value}: expected yes or no")
    return value == "yes"


# --------------------------------------------------------------------------------------
# commands: one package function each
# --------------------------------------------------------------------------------------

def _cmd_prepare(a):
    return stage_steps.prepare(a.run_root, a.stage, model_id=a.model_id, invocation_id=a.invocation_id, reuse_from=a.reuse_from, fresh_context=a.fresh_context,
                               accept_self_review=a.accept_self_review)


def _cmd_submit(a):
    result = stage_steps.submit(a.run_root, a.stage, _load_answer, dry_run=a.dry_run, transport_attempts=a.transport_attempts, abort=a.abort, follow=a.follow)
    a.unwritten = result.pop(stage_steps.UNWRITTEN, False)  # --follow met quality: the agent reads it before the answer is written, as after --dry-run
    return result


def _cmd_validate_canonical(a):
    from tools.revision_selection import candidate_rows

    return candidate_rows(a.document) or canonical_document.validate_canonical_document(a.document)


def _says_next(args: argparse.Namespace) -> bool:
    """Whether the answer or the refusal of the command says what comes next: ``prepare``, and a ``submit`` that records (a check or an interruption does not)."""
    return args.command == "prepare" or (args.command == "submit" and not args.dry_run and args.abort is None and not getattr(args, "unwritten", False))


def _followed(args: argparse.Namespace, result: Any) -> Any:
    """The answer of the command with what comes next."""
    if getattr(args, "unwritten", False):
        return _unwritten(args, result)
    if not _says_next(args):
        return result
    return next_step.after_prepare(args.run_root, args.stage, result, args.model_id) if args.command == "prepare" else next_step.after_submit(args.run_root, result)


UNWRITTEN_NOTE = "ответ не записан: сначала quality и unread_questions (строки вопросов, которых код не прочёл). Исправил ответ — тот же submit с --follow; принять как есть — next_command"


def _unwritten(args: argparse.Namespace, result: Mapping[str, Any]) -> dict[str, Any]:
    command = next_step.step_command(args.run_root, "submit", args.stage)
    return {**result, "next": {"verb": "submit", "stage": args.stage}, **({"next_command": command.removesuffix(" --follow")} if command else {}), "note": UNWRITTEN_NOTE}


# --------------------------------------------------------------------------------------
# submit --follow: the steps of the code behind an accepted answer
# --------------------------------------------------------------------------------------

_NEXT = ("state", "waiting_for", "next", "next_command", "next_command_add")  # the way on is the last step's


def _took(result: Mapping[str, Any], found: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The answer of ``submit`` with the keys of a step run behind it beside its own, where the person and the agent look; a key the answer already
    has with another value stays the answer's and the step's is returned apart, for ``followed``."""
    kept = {key: value for key, value in result.items() if key not in _NEXT}
    apart = {key: value for key, value in found.items() if key == "stage" or (key in kept and key != "step_line" and kept[key] != value)}
    return {**kept, **{key: value for key, value in found.items() if key not in apart and key != "status"}}, apart


def _pipeline(command: str, project: Path, root: Path) -> dict[str, Any]:
    """``finish`` or ``report`` as the command itself runs it (its own checks and refusal journal); its one printed answer."""
    from tools import run_pipeline  # a command beside this one: loaded only for a chain that closes a run

    held = io.StringIO()
    with contextlib.redirect_stdout(held):
        run_pipeline.main([command, "--project", str(project), "--run", root.name])
    return json.loads(held.getvalue())


def _followed_on(args: argparse.Namespace, result: dict[str, Any]) -> dict[str, Any]:
    """The steps of the code the accepted answer leads to, each as its own command runs it: the form of the plan or the pause of the scope; for a run of
    cases only the closing and the report after the last review.  One pass, no step of a model; anything that asks for a choice stops it."""
    if any(key in result for key in ("ready", "recovery", "abandon", "drift")):
        return result
    step = result.get("next") or {}
    verb, stage = step.get("verb"), step.get("stage")
    if verb == "prepare" and stage in ("plan", "scope") and " --reuse-from " not in str(result.get("next_command")):
        return _follow_prepare(args, result, str(stage))
    closing = verb in ("finish", "report") or result.get("state") == "done"  # done: a repeat after the chain — the closing is said again
    if args.stage.startswith("tc-reviewer:") and closing and not next_step.compares_project(args.run_root):
        return _follow_closing(args, result)
    return result


def _follow_prepare(args: argparse.Namespace, result: dict[str, Any], stage: str) -> dict[str, Any]:
    try:
        with closure_cache():
            found = next_step.after_prepare(args.run_root, stage, stage_steps.prepare(args.run_root, stage), None)
    except Exception as error:  # noqa: BLE001 — the answer stands: the refusal is the step's own, in its words
        ran = argparse.Namespace(**{**vars(args), "command": "prepare", "stage": stage})
        envelope = _refusal(ran, error, False)
        return {**result, "follow_refusal": envelope, **({"next_command": envelope["next"]} if envelope.get("next") else {})}
    merged, apart = _took(result, found)
    return {**merged, "followed": {"prepare": apart}}


def _follow_closing(args: argparse.Namespace, result: dict[str, Any]) -> dict[str, Any]:
    project, root = run_store.existing_run(args.run_root)
    merged, ran = dict(result), {}
    for command in ("finish", "report"):
        try:
            found = _pipeline(command, project, root)
        except Exception as error:  # noqa: BLE001 — whatever fails, the answer that was recorded stays a success
            found = {**error_envelope(error), "status": "error"}
        if found.get("status") != "ok":
            refused = {**found, "command": command}
            following = next_step.step_command(root, command, None)
            return {**merged, "followed": ran, "follow_refusal": refused, **({"next_command": following} if following else {})} | {"next": {"verb": command, "stage": None}}
        merged, ran[command] = _took(merged, found)
    merged = {key: value for key, value in merged.items() if key not in _NEXT}
    return {**merged, "state": "done", "waiting_for": "agent", "next": {"verb": None, "stage": None}, "followed": ran}


def _diagnostics(result: Any) -> bool:
    return bool(result)


# name: (handler, options, invalid-when)
COMMANDS: dict[str, tuple[Callable, tuple, Callable | None]] = {
    "prepare": (_cmd_prepare, ("--run-root", "--stage", ("--model-id", str, None), ("--invocation-id", str, None),
                                                 ("--reuse-from", str, None), ("--fresh-context", _yes_no, None), ("--accept-self-review", "flag")), None),
    "submit": (_cmd_submit, ("--run-root", "--stage", ("--transport-attempts", int, 1), ("--dry-run", "flag"), ("--abort", str, None), ("--follow", "flag")), None),
    "validate-canonical": (_cmd_validate_canonical, (("--document", _json),), _diagnostics),
}


_HELP = {  # what ``--help`` says of the flags of the two commands of the cycle (the words of SKILL orchestrate)
    ("prepare", "run_root"): "папка прогона: .pilot-runs/<run_id> (её печатает scan)",
    ("prepare", "stage"): "стадия из next.stage команды status (например tc-generator:<батч>, tc-reviewer:canonical)",
    ("prepare", "model_id"): "модель сессии, которая делает шаг (метка для отчёта)",
    ("prepare", "invocation_id"): "метка сессии, делающей шаг; у ревью не равна метке генератора, если --fresh-context yes",
    ("prepare", "reuse_from"): "run_id из поля reuse вывода scan: стадия отвечается ответом того прогона, submit не нужен; --fresh-context и --invocation-id с ним не давай",
    ("prepare", "fresh_context"): "только у ревью: yes — ревью в свежей сессии, no — в той же (после согласия человека)",
    ("prepare", "accept_self_review"): "согласие человека на ревью в той же сессии; только с --fresh-context no",
    ("submit", "run_root"): "папка прогона: .pilot-runs/<run_id> (её печатает scan)",
    ("submit", "stage"): "стадия, ответ которой лежит в answer_slot после prepare",
    ("submit", "transport_attempts"): "1 (по умолчанию) или 2: единственный повтор стадии после отказа ответа",
    ("submit", "dry_run"): "проверить ответ, не записывая его (отказ попадёт в отчёт)",
    ("submit", "abort"): "завершить стадию без ответа: REVIEW_CONTEXT_LIMIT или REVIEW_UNUSABLE (ревью), REWORK_UNUSABLE (доработка)",
    ("submit", "follow"): "проверить, записать и тут же выполнить шаги кода за ответом: план, пауза, после последнего ревью — finish и report; при quality ничего не пишется",
}


def _parser() -> JsonArgumentParser:
    parser = JsonArgumentParser(prog="python -m tools.api", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_handler, options, _invalid) in COMMANDS.items():
        command = sub.add_parser(name)
        for option in options:
            flag, *rest = option if isinstance(option, tuple) else (option,)
            dest = flag.removeprefix("--").replace("-", "_")
            if rest == ["flag"]:
                command.add_argument(flag, dest=dest, action="store_true")
            elif rest == ["append"]:
                command.add_argument(flag, dest=dest, action="append", required=True)
            elif rest[1:] == ["append", "optional"]:
                command.add_argument(flag, dest=dest, type=rest[0], action="append", default=[])
            elif len(rest) == 2 and rest[1] == "append":
                command.add_argument(flag, dest=dest, type=rest[0], action="append", required=True)
            elif len(rest) == 2:
                command.add_argument(flag, dest=dest, type=rest[0], default=rest[1])
            else:
                command.add_argument(flag, dest=dest, type=(rest[0] if rest else (Path if flag == "--run-root" else str)), required=True)
        for action in command._actions:
            action.help = _HELP.get((name, action.dest), action.help)
        if not any(action.dest == "run_root" for action in command._actions):
            # a command that has no run of its own takes the run as the anchor of its input file and the place of its refusals
            command.add_argument("--run-root", dest="run_root", type=Path, default=None, help="the run: the anchor of the input file; the refusals of the command are journaled there")
    return parser


def _print(payload: Mapping[str, Any]) -> None:
    emit_json(payload)  # a reader that went away is no fault of the command: the refusal is still recorded and returned


def _record_refusal(args: argparse.Namespace, envelope: Mapping[str, Any], row_codes: Sequence[str] = (), dry_run: bool = False, answer_sha256: str | None = None) -> None:
    rows = envelope.get("diagnostics")
    if envelope.get("code") == "SCOPE_PENDING":  # the pause of the human is routine: the report shows it, the refusals do not count it
        return
    code = envelope.get("code") or (rows[0].get("code") if isinstance(rows, list) and rows and isinstance(rows[0], Mapping) else None)
    codes = [*(row.get("code") for row in rows if isinstance(row, Mapping)), *row_codes] if isinstance(rows, list) else list(row_codes)
    answer = args.command == "submit" and refused_answer(code, envelope.get("fix"))  # it counts for the one retry of the stage
    record_refusal(getattr(args, "run_root", None), args.command, code, getattr(args, "stage", None), spent=str(envelope.get("fix") or "").startswith(RETRY_SPENT),
                   codes=codes, dry_run=dry_run, fix=envelope.get("fix"), rows=sum(isinstance(item, str) for item in (row_codes or codes)), answer=answer, answer_sha256=answer_sha256)  # row_codes: a code of every row, the shown ones too


def _refusal(args: argparse.Namespace, error: Exception, dry_run: bool) -> dict[str, Any]:
    """The refusal's own code and fix: the one envelope {status, code, message, fix, next}, recorded in ``<run>/refusals.jsonl`` with its event
    when the command names its run (a dry run: a line of dry-run-refusals.jsonl, no event, no answer written) — before the next step is read:
    a spent retry is in that line."""
    envelope = {**error_envelope(error), "command": args.command,
                **({"diagnostics": [dict(row) for row in error.diagnostics]} if hasattr(error, "diagnostics") else {})}
    checked = getattr(error, "checked_only", False) and refused_answer(envelope.get("code"), envelope.get("fix")) and not str(envelope.get("fix") or "").startswith(RETRY_SPENT)
    _record_refusal(args, envelope, getattr(error, "row_codes", ()), dry_run or checked, getattr(error, "answer_sha256", None))
    if envelope.get("code") in ("CONTEXT_DRIFTED", "IMPORT_CSV_CHANGED"):  # the words of ``status``, with the command of the new run: the reader that refused knows no run to say them of
        drift = next_step.drift_of(args.run_root)
        if drift.get("code") == envelope["code"]:
            envelope["fix"], envelope["drift"] = drift["fix"], drift
    if checked:  # the same call once more, after the answer is mended
        command = next_step.step_command(args.run_root, "submit", args.stage)
        envelope.update(next=command, **({"next_command_add": next_step.RETRY_ADD} if command else {}))
        if command:
            envelope.update(fix=f"{AFTER_A_CHECK} {after_a_check(str(envelope.get('fix') or ''))}", message=after_a_check(str(envelope.get("message") or "")))
        if checks_refused(args.run_root, args.stage) >= CHECKS_MOST:  # a word of the person before the next try: the code ends no run by itself
            envelope.update(waiting_for="human", human=CHECKS_HUMAN)
    elif _says_next(args):
        code, fix = envelope.get("code"), envelope.get("fix")
        envelope["next"] = next_step.of_refusal(args.run_root, args.command, args.stage, code, fix)
        if envelope["next"] and (add := next_step.refusal_add(args.command, args.stage, code, fix, envelope["next"])):
            envelope["next_command_add"] = add
    envelope["human"] = named_human(envelope["human"], envelope.get("next"))
    return envelope


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # ``--help`` prints the Russian descriptions before any answer: UTF-8 like the answers, not the encoding of the pipe
        sys.stdout.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    from tools.scope_pause import reading_for  # loaded once the arguments are read, as the module of a command

    run_root = getattr(args, "run_root", None)
    with reading_for(run_store.project_of(run_root) if run_root is not None else None):  # its files of questions tell the package's lines in a file of answers
        return _run(args)


def _run(args: argparse.Namespace) -> int:
    handler, _options, invalid = COMMANDS[args.command]
    dry_run = bool(getattr(args, "dry_run", False))
    refusal = None
    writes = args.command in ("prepare", "submit") and not dry_run
    with step_size.records_map_sizes(writes):
        try:
            _read_inputs(args)
            with closure_cache():  # the next step reads what the command read: the journal is checked once
                try:
                    result = _followed(args, handler(args))
                except Exception as error:
                    refusal = _refusal(args, error, dry_run)  # in the block: the record and the next step read the journal that is checked once
        except Exception as error:  # an input that does not read, or the final check of the block: outside it, as it always was
            refusal = _refusal(args, error, dry_run)
        if refusal is None and getattr(args, "follow", False) and _says_next(args):
            result = _followed_on(args, result)  # outside the block: each step runs in a cache of its own, as its own command
    if refusal is not None:
        _print(refusal)  # after the final check of the block
        return 2
    status = "invalid" if invalid is not None and invalid(result) else "ok"
    payload: dict[str, Any] = {"status": status, "command": args.command}
    if dry_run or getattr(args, "unwritten", False):
        payload["dry_run"] = True
    payload["result"] = plain(result)
    _print(payload)
    if status == "invalid":
        _record_refusal(args, payload, dry_run=dry_run)
    return 1 if status == "invalid" else 0


if __name__ == "__main__":
    from tools import call_trace

    raise SystemExit(call_trace.run("api", main))  # TRASSA_TRACE=1: the line of this command in the trace of its run
