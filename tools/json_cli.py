"""Small shared argparse adapter for deterministic JSON command-line tools."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from tools.fixes import envelope_human, family_of, fix_for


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
