"""The limits of a step of a model: the budget, the window and the parts at once of ``.skillsrc`` ``limits`` (live, or as the run froze them), the files of a role
and the inserts of its rare modes, the sign of an answer that was cut.  Here only what a limit is; what a step reads and whether it fits is ``step_size``."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from tools import stages
from tools.run_store import CLOSURE_CACHE

PACK = Path(__file__).resolve().parents[1]
DEFAULT_BUDGET = 500_000
AUTOTEST_ROLES = tuple(role for role in stages.ROLES if stages.state_of(role).startswith("automation"))  # the steps of the mode with autotests: their input is the cases and the code of the tests
FEWER_REQUIREMENT_ROLES = ("tc-reviewer", *AUTOTEST_ROLES)  # the input of these steps grows with the requirements of a run (the view of the cases, the code of the tests), not with the code of the module
REVIEW_ANSWER_BYTES = {"tc-reviewer": 40_000, "autotest-reviewer": 70_000}  # the answer a review is expected to write: the largest of 206 and 58 recorded answers (31 923 and 66 715 B), up to 10 KB
DEFAULT_WINDOW = 1_000_000  # the working model: 239k tokens / 0.239 tok/B
OVER_BUDGET = "STEP_OVER_BUDGET"
OUTPUT_TRUNCATED = "MODEL_OUTPUT_TRUNCATED"
TRUNCATED_HINT = ("похоже, ответ упёрся в лимит выхода модели; повтори стадию один раз (как при ошибке схемы) и попроси "
                  "ответить тем же JSON целиком, компактно, без отступов и переносов — так ответ почти вдвое меньше")
JSON_INVALID_FIX = ('ответ целый, но не разбирается как JSON (место ошибки — в сообщении): запиши его заново целиком одним JSON-объектом в UTF-8 — без текста до и после, без комментариев и дублей ключей, кавычки внутри строк экранированы; подай новый файл единственным повтором стадии (--transport-attempts 2)')  # a whole answer that does not read as JSON: not cut, so the repeat asks for it written again, not shortened
TRUNCATED_FIX = ("повтори стадию один раз (--transport-attempts 2) и попроси модель ответить тем же JSON целиком, компактно, без отступов "
                 "и переносов; дальше — finish, если повтор тоже оборван")
TOKENS_PER_BYTE = 0.24
WINDOW_SHARE = 0.85  # input + expected answer of one batch stay under this share of the model window


def whole_limit(value: Any) -> int | None:
    """A ``.skillsrc`` limit as an int: an integer, or a float that is whole (``2000.0``, ``2e3``, ``0.0`` — the schema's ``type: integer`` accepts them,
    JSON Schema says they are integers); None for anything else (missing, boolean, fractional).  The one reader of the limits, so that a limit written
    as ``2e3`` is honoured and never silently replaced by the default."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


LIMITS_DRIFT_NOTE = ".skillsrc изменён после scan: пороги по умолчанию; новый прогон возьмёт новые"


def _live_limits(project: Path) -> Mapping[str, Any]:
    path = Path(project) / ".skillsrc"
    if not path.is_file():
        return {}
    from tools.skillsrc_manifest import load_skillsrc  # at the call, as every reader of the file takes it: a test replaces it there

    return load_skillsrc(path).get("limits") or {}


def live_limits(project: Path) -> Mapping[str, Any]:
    """The ``limits`` of the live ``.skillsrc``, read once: a caller that asks several of them hands the mapping on (``step_budget`` and ``step_window`` take it as *limits*)."""
    return _live_limits(project)


def run_limits(project: Path, root: Path, state: Any, attempt_id: str) -> tuple[Mapping[str, Any], str | None]:
    """The ``limits`` of the ``.skillsrc`` the run froze — ``(limits, note)``.  The baseline keeps the digest of the file's bytes, not its
    values: the live file counts only while its bytes are those of the baseline; edited since the scan it gives ``({}, LIMITS_DRIFT_NOTE)`` — the defaults,
    named.  Warnings and measurements only: the limits that shape a plan are read at plan time, before it is published."""
    from tools.run_journal import frozen_skillsrc_matches  # at the call: a test replaces it there

    try:
        attempt = next(item for item in state["attempts"] if item["attempt_id"] == attempt_id)
    except (KeyError, StopIteration, TypeError):
        return {}, None
    matches = frozen_skillsrc_matches(project, root, attempt)
    if matches is None:
        return {}, None  # no .skillsrc or no frozen baseline to compare with: the defaults, as for a project without the file
    if not matches:
        return {}, LIMITS_DRIFT_NOTE
    try:
        return _live_limits(project), None
    except (OSError, KeyError, TypeError, ValueError):
        return {}, None


def _limit(project: Path, key: str, default: int, *, zero: bool = False, limits: Mapping[str, Any] | None = None) -> int:
    value = whole_limit((_live_limits(project) if limits is None else limits).get(key))
    return value if value is not None and (value > 0 or zero and value == 0) else default


def step_budget(project: Path, limits: Mapping[str, Any] | None = None) -> int:
    return _limit(project, "step_input_bytes", DEFAULT_BUDGET, limits=limits)


def step_window(project: Path, limits: Mapping[str, Any] | None = None) -> int:
    """The model window in bytes (``.skillsrc`` ``limits.step_window_bytes``, or of *limits*); 0 turns off the split of the batches and the stop of the reviews."""
    return _limit(project, "step_window_bytes", DEFAULT_WINDOW, zero=True, limits=limits)


MARKER_PARTS_AT_ONCE = 5  # with no key: the parts of the marker have nothing to agree on; the batches of the generator may name one operation in two wordings and go in turn


def parts_at_once(project: Path, limits: Mapping[str, Any] | None = None, default: int = 1) -> int:
    """How many ready batches of the generator — with *default* ``MARKER_PARTS_AT_ONCE``, parts of the marker — may go at the same time (``.skillsrc`` ``limits.parts_at_once``, or of *limits*).
    The file is read by ``skillsrc_manifest``, which refuses a number outside 1..10: it has no other way in."""
    return _limit(project, "parts_at_once", default, limits=limits)


def run_parts_at_once(project: Path, root: Path, state: Any, attempt_id: str) -> int:
    """``parts_at_once`` of the limits the run froze, read once for a command: ``status``, the steps of the generator and the request of a batch each ask it, inside one
    ``closure_cache`` (the command and the next step it says) they take the first answer.  Outside a closure every ask reads."""
    kept = CLOSURE_CACHE.get()
    key = ("parts-at-once", str(root), attempt_id)
    if kept is not None and key in kept:
        return kept[key]
    value = parts_at_once(project, run_limits(project, root, state, attempt_id)[0])
    if kept is not None:
        kept[key] = value
    return value


class GeneratorContextNotImplemented(ValueError):
    code = "GENERATOR_CONTEXT_NOT_IMPLEMENTED"


def generator_context(project: Path) -> str:
    """``.skillsrc`` ``limits.generator_context`` — ``all`` (default: every generator batch reads the context receipts
    of its plan) or ``own``.  ``own`` (the receipts of the batch's own group plus an index of the others) waits for a
    measurement on a project with known defects and a definition of «own group»; the plan refuses it with a code."""
    path = Path(project) / ".skillsrc"
    if not path.is_file():
        return "all"
    from tools.skillsrc_manifest import load_skillsrc  # at the call, as every reader of the file takes it: a test replaces it there

    value = (load_skillsrc(path).get("limits") or {}).get("generator_context")
    return value if value in {"all", "own"} else "all"


def require_generator_context_all(project: Path) -> None:
    if generator_context(project) == "own":
        raise GeneratorContextNotImplemented(
            "GENERATOR_CONTEXT_NOT_IMPLEMENTED: limits.generator_context: own ещё не реализовано — оно ждёт замера на линейке PQ1 "
            "и определения «своей группы»; fix: убери ключ из .skillsrc или поставь all (по умолчанию), см. plan-new P3")


def looks_truncated(text: str) -> bool:
    """The JSON ends inside a string or with an open bracket and reads as a valid beginning to its end — cut in the middle, not merely malformed."""
    depth, in_string, escape = 0, False, False
    for char in text:
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
    if not (text.strip() and (in_string or depth > 0)):
        return False
    try:  # a cut text is a valid beginning: the parser reaches its end; a mistake in the middle (an unescaped quote, a comma) stops it there, and the answer is whole
        json.loads(text)
    except json.JSONDecodeError as error:
        return error.pos >= len(text.rstrip()) - 6 or error.msg.startswith("Unterminated string")  # 6: a cut inside true, false, null
    except (ValueError, RecursionError):  # a nesting past the recursion limit (RecursionError is no ValueError) and the like: open at the end is cut
        pass
    return True


def truncated_message(byte_count: int) -> str:
    return f"{OUTPUT_TRUNCATED}: ответ модели оборван на {byte_count} Б (JSON не закрыт) — {TRUNCATED_HINT}"


ANSWER_SCHEMAS = frozenset({("autotest-reviewer", "repair")})  # the role and the mode whose answer has its form among the files it reads: a reviewer that was not told to read it answered in another form


def role_files(role: str, modes: tuple[str, ...] = ()) -> list[Path]:
    """The files of a role; ``modes`` adds the insert of a rare mode (``modes/<mode>.md``, W3.2), read only by a run in that mode — and, for the mode of ``ANSWER_SCHEMAS``, the schema of
    its answer before the inserts (the insert of the mode stays the last file)."""
    base = PACK / "skills" / role
    if not (base / "SKILL.md").is_file():
        raise ValueError(f"unknown role: {role}")
    # tc-to-autotest also reads assets/ (the Java/Python conventions)
    return [base / "SKILL.md", *sorted(path for folder in ("references", "assets") for path in (base / folder).rglob("*") if path.is_file()),
            *(schema for mode in modes if (role, mode) in ANSWER_SCHEMAS and (schema := PACK / "schemas" / f"{role}-{mode}-output.schema.json").is_file()),
            *(insert for mode in modes if (insert := base / "modes" / f"{mode}.md").is_file())]


MODES = ("stand", "shared-data", "import", "param-groups", "repair", "complement", "defect")  # one order for every step: a repeat reads the same files in the same order
REVIEW_MODES = tuple(mode for mode in MODES if mode != "repair")  # what a review of the plan may read: the repair of the autotests is a stage of its own, after the run


_SCAN_CONTEXT_BYTE_BUDGET = 256 * 1024  # default of .skillsrc limits.context_batch_bytes


def _scan_context_budget(inventory: Mapping[str, Any], project: Path | None = None) -> int:
    """The byte budget of one context batch: ``.skillsrc limits.context_batch_bytes``, else 256 KiB."""
    del inventory
    path = None if project is None else project / ".skillsrc"
    if path is not None and path.is_file():
        from tools.skillsrc_manifest import load_skillsrc  # at the call, as every reader of the file takes it: a test replaces it there

        value = (load_skillsrc(path).get("limits") or {}).get("context_batch_bytes")
        value = whole_limit(value)
        if value is not None and value > 0:
            return value
    return _SCAN_CONTEXT_BYTE_BUDGET


scan_context_budget = _scan_context_budget
