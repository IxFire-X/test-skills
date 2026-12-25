"""Small shared argparse adapter for deterministic JSON command-line tools."""

from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from tools.clock import utc_now_z
from tools.fixes import envelope_human, family_of, fix_for, reviewer_stage


_CODE_PREFIX = re.compile(r"^([A-Z][A-Z0-9_]+)(?::|$)")
_FIX_TAIL = "; fix: "


def error_code_prefix(message: str) -> str | None:
    """The refusal code a message starts with (``CODE: …``), or None."""
    found = _CODE_PREFIX.match(message)
    return found.group(1) if found else None


_PACK_DIRS = ("contracts", "schemas", "skills", "tools")


def _missing_pack_file(error: BaseException) -> str | None:
    """The path, relative to the root of the pack, of a file of the pack that is not there (a delivery that lacks a file); else None."""
    if not isinstance(error, FileNotFoundError) or not error.filename:
        return None
    try:
        relative = Path(os.fsdecode(error.filename)).resolve().relative_to(Path(__file__).resolve().parents[1])
    except (ValueError, OSError):
        return None
    return relative.as_posix() if relative.parts and relative.parts[0] in _PACK_DIRS else None


def error_fields(error: BaseException, table: bool = True) -> dict[str, str]:
    """``{code, message[, fix]}`` of a refusal — the error's own code, else the ``CODE:`` its message starts with,
    else its type; the fix is the error's own, else the ``; fix: …`` tail of the message.  The message stays whole: its
    readers look for the fix text in it, the separate field is for the code.  An OSError names its file — the agent's own
    input, not a secret. With no fix of its own the code's fix is the one of ``tools.fixes`` — unless ``table`` is
    False, for a call site that has a more exact fix of its own to fall back to; the error's own fix is above both."""
    missing = _missing_pack_file(error)
    if missing:
        return {"code": "PACK_INCOMPLETE", "message": f"PACK_INCOMPLETE: поставка неполна: нет файла пакета {missing}", "fix": str(fix_for("PACK_INCOMPLETE"))}
    message = str(error)
    if isinstance(error, OSError):
        message = f"{type(error).__name__}: {error.strerror or 'input/output error'}" + (f": {error.filename}" if error.filename else "")
    # a bare ValueError names no refusal — INPUT_INVALID, as run_pipeline.main says it, with the fix of the table
    code = getattr(error, "code", None) or error_code_prefix(message) or ("INPUT_INVALID" if type(error) is ValueError else type(error).__name__)
    fix = getattr(error, "fix", None) or (message.split(_FIX_TAIL, 1)[1] if _FIX_TAIL in message else None) or (fix_for(str(code), getattr(error, "cause", "")) if table else None)
    return {"code": str(code), "message": message, **({"fix": str(fix)} if fix else {})}


def error_envelope(error: BaseException, next_step: str | None = None) -> dict[str, object]:
    """The one refusal envelope of every CLI — ``{status, code, message, fix, next, family, human}`` (fix/next may be null); ``family`` — what the agent does
    next (``tools.fixes.FAMILIES``); ``human`` — the tester's phrase: of the code, else of its family."""
    fields = error_fields(error)
    fix = str(fields.get("fix") or "")
    return {"status": "error", "code": fields["code"], "message": fields["message"], "fix": fields.get("fix"), "next": next_step,
            "family": family_of(fields["code"], fix), "human": envelope_human(fields["code"], fix, getattr(error, "cause", ""))}


def cli_error(error: BaseException, *, fix: str, code: str = "INVALID_INPUT") -> dict[str, object]:
    """The envelope ``{status, code, message, fix, next, family}`` of a CLI that had printed ``{status, message}`` — the refusal's own
    code and fix when it has them (``CODE: …; fix: …``), else *code* (``FILE_UNREADABLE`` for a file that cannot be read) and the *fix* of
    the CLI.  ``status`` and ``message`` stay as they were."""
    envelope = error_envelope(error)
    if envelope["code"] == type(error).__name__:  # no code of its own: the class of the exception is no code
        envelope["code"] = "FILE_UNREADABLE" if isinstance(error, OSError) else code
        envelope["family"], envelope["human"] = family_of(envelope["code"]), envelope_human(envelope["code"])
    envelope["fix"] = envelope["fix"] or fix
    if isinstance(error, OSError):
        envelope["message"] = str(error)
    return envelope


_MODEL_REQUEST_FLAGS = ("--model-id", "--invocation-id", "--input-digest", "--reuse-from")


_REFUSALS = "refusals.jsonl"
DRY_RUN_REFUSALS = "dry-run-refusals.jsonl"  # the refusals of ``submit --dry-run``: a line each, no event — the journal is not touched by a check
UNTOUCHED_RUN = ("CONCURRENT_WRITER", "JOURNAL_CORRUPT", "RUN_FORMAT_OLD")  # after these refusals no command writes or reads the run again


# --- the trace of the campaign (``tools.call_trace``): what the print of an answer notes for it ---

FLAG = "TRASSA_TRACE"
_ANSWER: dict[str, Any] = {}  # the digest of the answer and whether it named the next command: never its text
ANSWER = _ANSWER  # public name of the same object: ``call_trace`` writes it into the line and clears it


def on() -> bool:
    return os.environ.get(FLAG) == "1"


def note_answer(payload: Any) -> None:
    """The answer a command prints: its 12-sign digest and whether it names the next command (``next_command`` or ``next``)."""
    if on():
        from tools.digests import json_digest  # only with the flag: without it a command loads no more than before

        body = payload.get("result", payload) if isinstance(payload, dict) else None
        with contextlib.suppress(Exception):  # the measure never fails the command
            _ANSWER.update(answer=json_digest(body)[7:19], next_given=isinstance(body, dict) and bool(body.get("next_command") or body.get("next")))


def emit_json(payload: object, *, indent: int | None = None, sort_keys: bool = True, separators: tuple[str, str] | None = (",", ":")) -> None:
    """Print one JSON answer to stdout in UTF-8.  A reader that went away (``| head -c``: BrokenPipeError, on Windows EINVAL) is no
    fault of the command: stdout goes to the null device, so the flush at exit meets the pipe no more."""
    note_answer(payload)  # TRASSA_TRACE=1: the digest of the answer and whether it names the next command, never its text
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=sort_keys, indent=indent, separators=separators))
        sys.stdout.flush()
    except OSError:
        try:
            null = os.open(os.devnull, os.O_WRONLY)
        except OSError:
            return
        try:
            os.dup2(null, sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        finally:
            os.close(null)  # dup2 made its own copy on the descriptor of stdout


def jsonl_rows(path: Path) -> list[object]:
    """The values of the lines of a JSONL file of the run, in order: none when there is no file to read; a line that does not parse is
    skipped, the others still count."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def jsonl_lines(path: Path) -> list[bytes] | None:
    """The raw non-empty lines of a JSONL file, as they are (a line is checked by its sha256); None when there is no file to read."""
    try:
        return [line for line in Path(path).read_bytes().split(b"\n") if line.strip()]
    except OSError:
        return None
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")  # a stage or a batch id; anything else is not a label of the run
_ROW_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")  # a code of a diagnostic row: an identifier, never a text, a path or a message


_FIX_LIMIT = 6000  # the characters of the fix a line of a dry run keeps
_POINTER_ROOTS = frozenset(  # the first segment of a pointer into an answer (the keys of the answer schemas): «/test_cases/0/steps/1» is no path, «/home/alice/x» is
    ("test_cases requirements source_requirements source_to_canonical_mappings operation_capabilities metadata revision document_id schema_version content_locale "
     "parent_sha256 artifacts warnings stage codeword_seen header_digest plan_digest namespace digest batch_id batches order context_receipt context_receipt_digest "
     "context_receipt_digests context_files context_skeleton out_of_scope analyst_questions owned_source_requirements owned_source_requirement_ids "
     "diagnostics failure status requirements_without_case base_cases").split())
_PATH_CHUNK = r"[^\s\"'`;,)»]*"  # a word of a path: up to a blank, a quote or a mark of the text
_ABSOLUTE_PATH = re.compile(  # a quoted path to its closing quote; a drive or UNC path; a POSIX one — a blank goes into a path only before a word that holds a separator
    r"""(?P<q>["'`])(?P<quoted>(?:[A-Za-z]:[\\/]|\\\\|/)[^"'`\r\n]*)(?P=q)"""
    rf"""|(?<![A-Za-z0-9])(?P<win>(?:[A-Za-z]:[\\/]|\\\\){_PATH_CHUNK}(?: (?!/)(?={_PATH_CHUNK}[\\/]){_PATH_CHUNK})*)"""
    rf"""|(?<![\w:/.~%-])(?P<posix>/(?!/){_PATH_CHUNK}(?: (?!/)(?={_PATH_CHUNK}/){_PATH_CHUNK})*)""")


def _path_or_pointer(match: re.Match[str]) -> str:
    """``<path>`` for an absolute path; a pointer into the answer (and a lone «/») stays.  A word that opens with «/» never joins the match before it
    (``(?!/)``), so a chain of pointers and paths is a row of matches — no recursion, no depth by the number of words."""
    text = match.group("quoted") or match.group("posix") or ""
    return match.group(0) if text.startswith("/") and text[1:].split("/", 1)[0] in _POINTER_ROOTS | {""} else "<path>"


def _scrubbed_fix(text: object, *roots: tuple[str, str]) -> str | None:
    """The fix of a refusal as a line of a dry run keeps it: the roots of the run and of the project named ``<run>`` and ``<project>`` (both slashes), any
    other absolute path ``<path>``, at most ``_FIX_LIMIT`` characters.  What stays is the words of the code, the pointers into the answer and the identifiers the code of the check found in the generated code (the name of a method that is no test: without it the agent cannot tell which to mend) — never the values of the answer, never an absolute path or the root of the project or of the run; the relative path of a generated file the answer named may stand (the digest and the portability refusals name it):
    the ``retry_prompt`` a schema refusal carries quotes them («пришло …»), so it is cut off; a test puts a value into an answer and looks for it in the file."""
    if not isinstance(text, str) or not text.strip():
        return None
    text = text.split("retry_prompt:", 1)[0] + "retry_prompt: <не сохранён: он цитирует значения ответа>" if "retry_prompt:" in text else text  # it quotes what the answer held
    for root, name in roots:
        for form in (root, root.replace("\\", "/")):
            text = text.replace(form, name) if form else text
    return _ABSOLUTE_PATH.sub(_path_or_pointer, text)[:_FIX_LIMIT]


def _kept_fix(fix: object, root: Path) -> str | None:
    """``_scrubbed_fix`` of the run, then the rules of the secrets line by line: a line they read as a password or a token is not kept."""
    kept = _scrubbed_fix(fix, (str(root), "<run>"), (str(root.parent.parent), "<project>"))
    if kept is None:
        return None
    from tools.secret_rules import shown_word  # this leaf does not load the rules until a fix is kept

    return "\n".join(shown_word(line, "строка совета") for line in kept.split("\n"))


def _attempt_of(root: Path) -> str | None:
    """The attempt the run is in (the last of its journal), as an identifier: a refusal met in an earlier attempt of the run is not a refusal of this one."""
    try:
        from tools import run_journal

        attempts = run_journal.derive_state(root)["attempts"]
        return str(attempts[-1]["attempt_id"]) if attempts and _LABEL.fullmatch(str(attempts[-1]["attempt_id"])) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def record_refusal(run_root: object, command: str, code: object, stage: object = None, batch: object = None, spent: bool = False,
                   codes: Iterable[object] = (), dry_run: bool = False, fix: object = None, rows: int = 0, answer: bool = False, answer_sha256: object = None) -> None:
    """One line ``{at, command, code, stage, batch}`` in ``<run>/refusals.jsonl`` for a refusal envelope (status error or
    invalid) of a command that names its run; the run report counts the file.  No content, no paths, no messages — the code
    of the refusal, the codes of its rows (``codes``, and ``rows``: how many diagnostics) and where in the run it was met; the line of a dry run and of a
    refused answer also holds the fix, the line of a refused answer the sha256 of its bytes (``answer_sha256``: ``status`` says the refusal, the very same file
    spends no retry) — but of a reviewer's stage neither line holds the fix (``reviewer_stage``) — (``_scrubbed_fix``: the words of the code and an identifier found in the generated code, no absolute path, no root of the project or of the run, no literal of the code; the relative path of a generated file the answer named may stand), because the host cuts the text the agent reads and
    no other place keeps it (campaign v0.8, R4); without a known run nothing is written; a line that cannot be written
    never changes the refusal the agent gets. The line goes with a ``COMMAND_REFUSED`` event of the journal whose digest is the sha256 of
    the line's bytes — the report counts the events, the line only carries the detail.  Both under the lock of the run (2 s at most: a run
    another command keeps longer gets neither), the event first: a journal that takes no event gets no line, so no line is ever alone.
    ``answer``: the refusal of an answer of a model stage — its event names the stage and the call (2 where ``spent``): the retry is counted by
    these events, the line is detail.
    ``dry_run`` (``submit --dry-run``, campaign v0.8 C1): the same line, without ``spent``, into ``DRY_RUN_REFUSALS`` and with no event — a check
    writes neither the answer nor the journal; the report counts these lines apart (``refusals.dry_run``)."""
    from pathlib import Path

    from tools.confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes

    if run_root is None or code in UNTOUCHED_RUN:  # a busy run is written by no one else's command; a journal that fails its checks, or of another format, takes nothing
        return
    try:
        from tools.output_guard import local_path_text

        if not local_path_text(str(run_root)) or re.fullmatch(r"[0-9a-f]{32}", Path(str(run_root)).name) is None:  # a run id, judged by its text first
            return
        root = Path(str(run_root)).resolve()
        if root.parent.name != ".pilot-runs" or not (root / "run-manifest.json").is_file():
            return
        stage = stage if isinstance(stage, str) and _LABEL.fullmatch(stage) else None
        batch = batch if isinstance(batch, str) and _LABEL.fullmatch(batch) else (stage.split(":", 1)[1] if stage and stage.startswith("tc-generator:") else None)
        found = sorted({str(item) for item in codes if isinstance(item, str) and _ROW_CODE.fullmatch(item)})  # the codes of the rows a bag code hides (R&D-29)
        name = str(code or "INVALID")
        told = family_of(name, str(fix or ""))
        row = {"at": utc_now_z(), "command": str(command),
               "code": name, "stage": stage, "batch": batch, **({"attempt": attempt} if stage and (attempt := _attempt_of(root)) else {}),
               **({"spent": True} if spent and not dry_run else {}),  # spent: the one retry of the stage was refused (a bool, no text)
               **({"family": told} if told != family_of(name) and not spent and not dry_run else {}),  # the fix says another family than the code: the report counts it right
               **({"codes": found, "rows": rows} if found and rows > 0 else {"codes": found} if found else {}),
               **({"fix": kept} if (dry_run or answer) and not reviewer_stage(stage) and (kept := _kept_fix(fix, root)) else {}),
               **({"answer_sha256": answer_sha256} if answer and not dry_run and isinstance(answer_sha256, str) else {})}
        path, project = root / (DRY_RUN_REFUSALS if dry_run else _REFUSALS), root.parent.parent  # = run_store.project_of: this leaf does not load run_store
        line = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
        from tools import pilot_state, run_lock

        with run_lock.for_one_read(project, root, wait=2.0):  # the fact is the event, bound to its line by the digest: written first (a check has none)
            if not dry_run:
                of_answer = {"stage_instance_id": stage, "transport_attempts": 2 if spent else 1} if answer and stage and pilot_state.model_transport_attempts_allowed(stage, 1) else {}
                pilot_state.append_event(root, "COMMAND_REFUSED", actor="controller", artifact_digest="sha256:" + hashlib.sha256(line).hexdigest(), **of_answer)
            atomic_write_confined_bytes_at_root(project, root, path, (read_confined_bytes(project, root, path) or b"") + line + b"\n")
    except Exception:  # the line of a refusal never changes the refusal the agent gets: whatever builds or writes it, the command goes on
        return


def dry_run_refusals(root: Path) -> dict[str, Any] | None:
    """``refusals.dry_run`` of report.json: the refusals of ``submit --dry-run`` by their file — ``total``, ``by_code`` and, when a line carries
    them, ``row_codes`` (lines per code).  No event stands behind them: the count is the file's.  None when the run has no such line."""
    rows = [row for row in jsonl_rows(Path(root) / DRY_RUN_REFUSALS) if isinstance(row, dict)]
    if not rows:
        return None
    count = lambda values: {value: values.count(value) for value in sorted(set(values))}  # noqa: E731
    found = [str(code) for row in rows if isinstance(row.get("codes"), list) for code in row["codes"] if isinstance(code, str) and _ROW_CODE.fullmatch(code)]
    return {"total": len(rows), "by_code": count([str(row["code"]) for row in rows if isinstance(row.get("code"), str) and _ROW_CODE.fullmatch(row["code"])]),
            **({"row_codes": count(found), "rows_total": sum(row["rows"] for row in rows if isinstance(row.get("rows"), int))} if found else {})}


def _of_attempt(row: object, attempt: str | None) -> bool:
    """A line counts for ``attempt`` when it names it, or when it names none (a line written before the attempt was written: the old reading) or none is asked."""
    return isinstance(row, dict) and (attempt is None or row.get("attempt") in (None, attempt))


def _refused_answers(run_root: object, attempt: str | None, events: Sequence[Mapping[str, Any]] | None = None) -> list[tuple[str, int]]:
    """``(stage, call)`` of the refused answers the journal holds; with ``attempt``, of the events from its ``ATTEMPT_CREATED`` to the next one.  *events*: the journal as a
    command that has derived it already reads it (no second derivation)."""
    from tools import pilot_state

    current, found = None, []
    for event in events if events is not None else pilot_state.derive_state(Path(str(run_root)))["events"]:
        if event["event_type"] == "ATTEMPT_CREATED":
            current = event["attempt_id"]
        elif event["event_type"] == "COMMAND_REFUSED" and "stage_instance_id" in event and attempt in (None, current):
            found.append((str(event["stage_instance_id"]), int(event["transport_attempts"])))
    return found


def last_answer_refusal(run_root: object, stage: str, attempt: str, events: Sequence[Mapping[str, Any]], printed: bool = False) -> Mapping[str, Any] | None:
    """The line of ``refusals.jsonl`` of the last refused answer of *stage* in *attempt* that the journal confirms — its ``COMMAND_REFUSED`` event names the stage and holds
    the sha256 of the line —; with *printed*, of the last one that holds the sha256 of the answer (a line of 0.10.1 holds none).  None without one."""
    lines = {"sha256:" + hashlib.sha256(line).hexdigest(): line for line in jsonl_lines(Path(str(run_root)) / _REFUSALS) or []}
    current, found = None, None
    for event in events:
        if event["event_type"] == "ATTEMPT_CREATED":
            current = event["attempt_id"]
        elif current == attempt and event["event_type"] == "COMMAND_REFUSED" and event.get("stage_instance_id") == stage:
            try:
                row = json.loads(lines[str(event["artifact_digest"])])
            except (KeyError, ValueError):
                continue
            if isinstance(row, dict) and (not printed or row.get("answer_sha256")):
                found = row
    return found


def stage_refused(run_root: object, stage: str, attempt: str | None = None, checks: bool = True, events: Sequence[Mapping[str, Any]] | None = None) -> bool:
    """Whether an answer of the stage was refused already, in ``attempt`` when it is given — by the journal, or, with ``checks``, by a check (a line
    of ``DRY_RUN_REFUSALS``, which has no event: it can only make the next refusal spend the retry): a refusal of an earlier attempt of the run is no
    refusal of this one.  The one retry of a stage is spent by the refusal of the answer that follows such a refusal; a first answer given with the
    flag is a first answer."""
    return (any(found == stage for found, _call in _refused_answers(run_root, attempt, events))
            or checks and any(_of_attempt(row, attempt) and row.get("command") == "submit" and row.get("stage") == stage
                              for row in jsonl_rows(Path(str(run_root)) / DRY_RUN_REFUSALS)))


def checks_refused(run_root: object, stage: str) -> int:
    """How many times the check of an answer of *stage* refused it with nothing written: what ``submit --follow`` spends no retry on."""
    attempt = _attempt_of(Path(str(run_root)))
    return sum(_of_attempt(row, attempt) and row.get("command") == "submit" and row.get("stage") == stage for row in jsonl_rows(Path(str(run_root)) / DRY_RUN_REFUSALS))


def spent_stages(run_root: object, attempt: str | None = None) -> set[str]:
    """The stages whose one retry was refused, by the journal, in ``attempt`` when it is given: a refusal that said so, or a second refused answer
    whatever flag it came with."""
    refused = _refused_answers(run_root, attempt)
    stages = [stage for stage, _call in refused]
    return {stage for stage, call in refused if call == 2 or stages.count(stage) > 1}


def _module_name(prog: str | None) -> str:
    """The module of the parser that refused: ``python -m tools.api`` as it is, a script name (``run_pipeline.py``) as its module."""
    if not prog:
        return "tools.api"
    if prog.startswith("python -m "):
        return prog.removeprefix("python -m ").strip()
    stem = Path(prog).stem
    return f"tools.{stem}" if stem and stem != "__main__" else "tools.api"


def emit_error(message: str, prog: str | None = None) -> None:
    """Emit the one machine-readable response allowed for usage/input errors."""
    payload: dict[str, object] = {"status": "error", "errors": [{"path": "", "message": message}]}
    if message.startswith("argument error: "):  # the one envelope of every refusal, the old field stays
        flags = [flag for flag in _MODEL_REQUEST_FLAGS if flag in message]
        fix = ("флаги " + ", ".join(flags) + " — у prepare; submit получает только --run-root, --stage, --dry-run, --transport-attempts, --abort; "
               "--attempt у prepare и submit нет") if flags else f"проверь флаги команды: {_module_name(prog)} <команда> --help"
        payload.update(code="INVALID_ARGUMENT", message=message, fix=fix, family=family_of("INVALID_ARGUMENT"), human=envelope_human("INVALID_ARGUMENT"))
    emit_json(payload, separators=None)


def one_closure(command):
    """One ``closure_cache()`` for a command: the journal is checked once, not on every read; what the command prints is let out after the final full check."""
    @functools.wraps(command)
    def wrapper(args):
        from tools.pilot_state import closure_cache  # imported when the command runs: pilot_state is heavy

        held = io.StringIO()
        with contextlib.redirect_stdout(held), closure_cache():
            code = command(args)
        sys.stdout.write(held.getvalue())
        return code
    wrapper.__closure_cached__ = True
    return wrapper


class JsonArgumentParser(argparse.ArgumentParser):
    """Argparse parser that never writes prose usage as the only stdout result."""

    def error(self, message: str) -> None:
        emit_error(f"argument error: {message}", self.prog)
        raise SystemExit(2)

    def parse_known_args(self, args=None, namespace=None):  # type: ignore[override]
        """The arguments as argparse reads them.  Any value of any flag — an item of a list too — that names a share or a device
        (``\\\\…`` or ``//…``) is refused here, before any command reads, resolves or stats it; the subparsers are of this class too."""
        from tools.output_guard import local_path_text

        namespace, extras = super().parse_known_args(args, namespace)
        for name, value in vars(namespace).items():
            for item in value if isinstance(value, (list, tuple)) else (value,):
                if isinstance(item, (str, os.PathLike)) and not local_path_text(os.fspath(item)):
                    self.error(f"--{name.replace('_', '-')}: путь UNC или путь устройства не принимается — нужен локальный путь")
        return namespace, extras
