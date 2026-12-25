"""The size of one model step's input before the call, against the step budget.

``python -m tools.step_size --project <abs> --files <path>… [--role <role>]`` sums the files a step reads;
``--run <id> --stage context-marker [--batch N]`` takes them from the journal: the selected context files of the
batch (all batches without ``--batch``) and the requirement documents of the run.  ``--role`` (by default the role of
``--stage``) adds ``skills/<role>/SKILL.md`` and its references.  The budget is ``.skillsrc`` ``limits.step_input_bytes``,
else 500 000 bytes: the window is shared with the session history.  Prints
``{bytes, tokens_est, budget_bytes, fits, warning, hint, recorded, …}``. A step over the budget is the warning
``STEP_OVER_BUDGET`` with the hint, not a stop (exit 0).  With ``--run`` the measurement — the step (``--step``, else
the stage or the role), sizes and the code, no file paths — is appended to ``<run>/step-sizes.jsonl`` for the report.
``output_warning`` — an answer larger than ``.skillsrc`` ``limits.step_output_warn_bytes`` (default
``DEFAULT_OUTPUT_WARN``) is the warning ``STEP_OUTPUT_LARGE``; only a measurement, nothing is split or rewritten.
``--stage context-marker:requirements`` is the requirements step of the marker in parts (the documents only);
``--stage tc-generator:<batch>|tc-reviewer:canonical|tc-to-autotest:rN|autotest-reviewer:rN`` takes the files behind the
``input_digests`` of the published model request of that stage (``stage_inputs``, by the journal of the attempt, the
same answer as the list of reading of ``prepare`` and the run report): an input the journal does not bind is ``unresolved``
(``STEP_INPUT_UNRESOLVED``, not a stop), nothing is guessed.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence

# by the attribute: a test that replaces stand.module_stand reaches step_modes and with_test_env
from tools import stand as stand_rules
from tools.clock import utc_now_z
from tools.names import DEFECT_COPY
from tools.json_cli import JsonArgumentParser, cli_error
from tools.refusal_log import one_closure
from tools.output_guard import OutputRefused, project_path, run_name
from tools.requirement_lines import mark_place
from tools.revision_selection import REWORK_REVIEW_STAGE, REWORK_STAGE, REWORK_VIEW
from tools.run_journal import REPAIR_GENERATOR, REPAIR_REVIEWER  # the two stages of the repair circle
from tools import complement, stages
from tools.run_store import input_file, project_of, read_run

PACK = Path(__file__).resolve().parents[1]
DEFAULT_BUDGET = 500_000
AUTOTEST_ROLES = tuple(role for role in stages.ROLES if stages.state_of(role).startswith("automation"))  # the steps of the mode with autotests: their input is the cases and the code of the tests
FEWER_REQUIREMENT_ROLES = ("tc-reviewer", *AUTOTEST_ROLES)  # the input of these steps grows with the requirements of a run (the view of the cases, the code of the tests), not with the code of the module
REVIEW_ANSWER_BYTES = {"tc-reviewer": 40_000, "autotest-reviewer": 70_000}  # the answer a review is expected to write: the largest of 206 and 58 recorded answers (31 923 and 66 715 B), up to 10 KB
SESSION_ADVICE_BYTES = 750_000  # the advice of a new session: the answered steps of one session have read this much, three quarters of the window.  One batch of a big project is 400 KB and the next adds 6–11: at a quarter of the window the person was sent to a new chat after every batch, and the chat read the 400 KB again.  A history shortened once or twice costs less than a step of the person
DEFAULT_WINDOW = 1_000_000  # the working model: 239k tokens / 0.239 tok/B
OVER_BUDGET = "STEP_OVER_BUDGET"
RECORD = "step-sizes.jsonl"
OUTPUT_LARGE = "STEP_OUTPUT_LARGE"
OUTPUT_TRUNCATED = "MODEL_OUTPUT_TRUNCATED"
OUTPUT_SIZES = "output-sizes.jsonl"
TRUNCATED_HINT = ("похоже, ответ упёрся в лимит выхода модели; повтори стадию один раз (как при ошибке схемы) и попроси "
                  "ответить тем же JSON целиком, компактно, без отступов и переносов — так ответ почти вдвое меньше")
JSON_INVALID_FIX = ('ответ целый, но не разбирается как JSON (место ошибки — в сообщении): запиши его заново целиком одним JSON-объектом в UTF-8 — без текста до и после, без комментариев и дублей ключей, кавычки внутри строк экранированы; подай новый файл единственным повтором стадии (--transport-attempts 2)')  # a whole answer that does not read as JSON: not cut, so the repeat asks for it written again, not shortened
TRUNCATED_FIX = ("повтори стадию один раз (--transport-attempts 2) и попроси модель ответить тем же JSON целиком, компактно, без отступов "
                 "и переносов; дальше — finish, если повтор тоже оборван")
DEFAULT_OUTPUT_WARN = 128_000  # ≈ 31 000 tokens at 0.24 tok/B; the real output limit of the work model is not known yet
TOKENS_PER_BYTE = 0.24
_STAGE_ROLES = {"context-marker": "context-marker"}
INPUT_UNRESOLVED = "STEP_INPUT_UNRESOLVED"
_REQUEST_STAGES = ("tc-generator", "tc-reviewer", "tc-to-autotest", "autotest-reviewer")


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
    from tools.skillsrc_manifest import load_skillsrc

    return load_skillsrc(path).get("limits") or {}


def live_limits(project: Path) -> Mapping[str, Any]:
    """The ``limits`` of the live ``.skillsrc``, read once: a caller that asks several of them hands the mapping on (``step_budget`` and ``step_window`` take it as *limits*)."""
    return _live_limits(project)


def run_limits(project: Path, root: Path, state: Any, attempt_id: str) -> tuple[Mapping[str, Any], str | None]:
    """The ``limits`` of the ``.skillsrc`` the run froze — ``(limits, note)``.  The baseline keeps the digest of the file's bytes, not its
    values: the live file counts only while its bytes are those of the baseline; edited since the scan it gives ``({}, LIMITS_DRIFT_NOTE)`` — the defaults,
    named.  Warnings and measurements only: the limits that shape a plan are read at plan time, before it is published."""
    from tools.pilot_state import frozen_skillsrc_matches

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
    from tools.run_store import CLOSURE_CACHE  # the cache of the command: a layer below this module, taken at the call as the other readers of it do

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
    from tools.skillsrc_manifest import load_skillsrc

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


def record_output(project: Path, root: Path, step: str, response_digest: str, raw_bytes: int, filled: Sequence[str] = ()) -> None:
    """The raw answer size by its journal digest, for the report, and what the code put into the answer — names and counts, no texts — for the measurement of
    the work the code saves the model; never fails the step; under the lock of the run."""
    from tools import run_lock
    from tools.confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes

    try:
        project, root = Path(project).resolve(), Path(root).resolve()
        path = root / OUTPUT_SIZES
        row = {"step": step, "response_digest": response_digest, "raw_bytes": int(raw_bytes),
               "at": utc_now_z(), **({"filled": list(filled)} if filled else {})}
        with run_lock.for_one_read(project, root):  # a submit holds its run already: no wait there
            before = read_confined_bytes(project, root, path) or b""
            atomic_write_confined_bytes_at_root(project, root, path, before + json.dumps(row, sort_keys=True).encode("utf-8") + b"\n")
    except (OSError, ValueError):
        pass


def output_sizes(root: Path) -> dict[str, int]:
    """Raw answer bytes by response digest (the last record of a digest wins)."""
    from tools.json_cli import jsonl_rows

    sizes: dict[str, int] = {}
    for row in jsonl_rows(Path(root) / OUTPUT_SIZES):
        try:
            sizes[str(row["response_digest"])] = int(row["raw_bytes"])
        except (ValueError, KeyError, TypeError):
            continue
    return sizes


def output_warning(project: Path, byte_count: int, limits: Mapping[str, Any] | None = None) -> str | None:
    """``STEP_OUTPUT_LARGE`` when one model answer is over the output warning threshold, else ``None``. A run passes its frozen ``limits``
    (``run_limits``); without them the live ``.skillsrc`` is read."""
    limit = DEFAULT_OUTPUT_WARN
    try:  # called after the answer is published: an unreadable .skillsrc must not fail the step, the default applies
        value = whole_limit((_live_limits(project) if limits is None else limits).get("step_output_warn_bytes"))
        limit = value if value is not None and value > 0 else DEFAULT_OUTPUT_WARN
    except (OSError, ValueError):  # SkillsrcError is a ValueError
        limit = DEFAULT_OUTPUT_WARN
    return OUTPUT_LARGE if byte_count > limit else None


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


def _requirement_files(project: Path, root: Path) -> list[Path]:
    """The documents a requirements digest stands for: ``--docs`` of the run's scan request (the baseline keeps only the
    digest of their projection, ``run_pipeline`` requirement) and, in an import with documents, the CSV whose cases the
    requirements step links (without documents that step is answered by code from the CSV).  A file named by a section
    stands as the view of the section and, right beside it, itself (:func:`_section_files`)."""
    return _section_files(project, root)[0]


def _section_files(project: Path, root: Path) -> tuple[list[Path], list[tuple[str, int]]]:
    """``(files, left out)`` of :func:`_requirement_files`.  The step reads the whole file of a section beside its view, so it
    does not ask about what the next section says — where the role, the view of the inventory, the documents with that file
    and their numbers stay within the budget of a step as the run froze it; else the view alone, and the row ``(path,
    bytes)`` of the file says so (:func:`compact_inputs`).  The map of the code is not counted: it is the same without the file."""
    from tools.cases_import import docs_run, requirement_csv
    from tools.pilot_state import read_run

    request = read_run(root)["manifest"].get("scan_request") or {}
    from tools.doc_sections import resolve_spec, view_name

    files: list[Path | str] = []
    headings: dict[str, list[str]] = {}
    for raw in request.get("docs") or []:
        path, heading = resolve_spec(project, raw)  # the model reads the view of path#Section (all the sections of the file), not the file
        if heading is None:
            files.append(Path(path) if Path(path).is_absolute() else project / path)
        else:
            candidate = Path(path)
            rel = (candidate if candidate.is_absolute() else project / candidate).resolve().relative_to(project.resolve()).as_posix()
            if rel not in headings:
                files.append(rel)  # the place of the view, named below once every heading of the file is known
            if heading not in headings.setdefault(rel, []):
                headings[rel].append(heading)
    files = [root / "doc-sections" / view_name(item, headings[item]) if isinstance(item, str) else item for item in files]
    if request.get("defect"):
        files.append(root / DEFECT_COPY)  # the description of the defect: the requirements of the run are of it alone
    if docs_run(root):
        files.append(requirement_csv(project, root))  # the CSV, or the view of its cases where a value is hidden
    files = list(dict.fromkeys(files))
    if not headings:
        return files, []
    from tools.build_context import numbering_view  # a cycle at the top, as in requirements_read_bytes
    from tools.run_journal import derive_state, frozen_baseline  # up the layers, only where a run names a section

    wholes = {root / "doc-sections" / view_name(rel, names): project / rel for rel, names in headings.items()}
    state = derive_state(root)
    attempt = state["attempts"][-1]
    budget = step_budget(project, run_limits(project, root, state, str(attempt["attempt_id"]))[0])
    texts = {str(path): path.read_text(encoding="utf-8", errors="replace") for path in files if path.suffix != ".csv" and path.is_file()}
    total = (sum(path.stat().st_size for path in [*role_files("context-marker"), *files] if path.is_file()) + len((numbering_view(texts, project) or "").encode("utf-8"))
             + len(inventory_view_bytes(project, root, str(frozen_baseline(root, attempt)["inventory_digest"]))))
    held, left = [], []
    for path in files:
        held.append(path)
        whole = wholes.get(path)
        if whole is None or not whole.is_file():
            continue
        size = whole.stat().st_size
        if total + size <= budget:
            held.append(whole)
            total += size
        else:
            left.append(("".join(sign if sign.isprintable() else repr(sign)[1:-1] for sign in whole.relative_to(project).as_posix()), size))
    return held, left


def requirements_read_bytes(project: Path, root: Path, attempt_id: str, state: Any) -> int:
    """The bytes the step that reads the documents (``context-marker:requirements``, the single ``baseline``) reads of them, as ``stage_inputs``
    opens its requirements digest: the files of :func:`_requirement_files` (the view of ``path#Section`` and the file beside it, the CSV of an import with
    ``--docs``) and the view of their numbers."""
    from tools.build_context import numbering_view
    from tools.pilot_state import label_texts

    numbers = numbering_view(label_texts(root, attempt_id, state), project)
    return sum(path.stat().st_size for path in _requirement_files(project, root) if path.is_file()) + len((numbers or "").encode("utf-8"))


def journal_files(project: Path, run_id: str, stage: str, batch: int | None) -> list[Path]:
    """The input files of ``stage`` as the journal knows them before the call (context-marker only); the view of a part not asked yet
    has no file — its bytes are the second value of ``journal_inputs``."""
    return journal_inputs(project, run_id, stage, batch)[0]


def journal_inputs(project: Path, run_id: str, stage: str, batch: int | None) -> tuple[list[Path], int]:
    """The input files of ``stage`` as the journal knows them before the call (context-marker only), and the bytes it reads beyond them:
    the view of the requirements answer of a part not asked yet, measured in memory; a part asked with no view on the disk read the
    answer whole.  A measurement writes no view: on the disk a view is the sign that a part was asked with it
    (``context_marker_parts.plan``, status and report read the run so)."""
    if stage not in {"context-marker", "context-marker:requirements"}:
        raise ValueError("the journal knows the input of context-marker only; give --files for other steps")
    from tools.pilot_state import derive_state, read_context_selection

    project = Path(project).resolve()
    root = project / ".pilot-runs" / run_id
    attempts = derive_state(root)["attempts"]
    if not attempts:
        raise ValueError("the run has no attempt yet")
    attempt = attempts[-1]
    files: list[Path] = []
    selected = [str(event["artifact_digest"]) for event in derive_state(root)["events"]
                if event.get("attempt_id") == attempt["attempt_id"] and event["event_type"] == "CONTEXT_SELECTED"]
    part = None
    if batch is not None:  # the receipts of part N as the plan groups them; before the requirements answer a part is an estimate with no inputs: receipt N
        from tools.context_marker_parts import plan as marker_plan

        part = next((set(row["input_digests"][1:-1]) for row in marker_plan(root)["parts"] if row["stage"] == f"context-marker:batch-{batch:03d}" and "input_digests" in row), None)
    for digest in sorted(dict.fromkeys(selected)):  # the receipts the journal selected, read the strict way — never a glob of the folder
        receipt = read_context_selection(root, str(attempt["attempt_id"]), digest)
        if batch is None or (receipt.get("batch_index") == batch if part is None else digest in part):
            files.extend(project_path(project, item["project_path"]) for item in receipt["files"])
    answer = next((str(event["artifact_digest"]) for event in derive_state(root)["events"]
                   if event.get("attempt_id") == attempt["attempt_id"] and event["event_type"] == "MODEL_RESPONSE_RECEIVED"
                   and event.get("stage_instance_id") == "context-marker:requirements"), None)
    if stage == "context-marker:requirements":
        # the requirements step of the marker in parts reads the requirement documents only
        return _requirement_files(project, root), 0
    held = 0
    if batch is not None and answer is not None:
        # a part of the marker reads the view of the requirements answer, not the documents again.
        source = root / "model-stage-artifacts" / str(attempt["attempt_id"]) / (answer.removeprefix("sha256:") + ".json")
        target = requirements_view_path(root, answer)
        data = _requirements_view_data(project, root, answer, source)
        asked = {str(event.get("stage_instance_id")) for event in derive_state(root)["events"]
                 if event.get("attempt_id") == attempt["attempt_id"] and event["event_type"] == "MODEL_REQUESTED"}
        if data is None:
            files.append(source)  # not the answer's bytes: the answer itself stands
        elif target.is_file() and target.read_bytes() == data:
            files.append(target)  # the view the request of the part wrote
        elif not target.is_file() and f"context-marker:batch-{batch:03d}" in asked:
            files.append(source)  # asked before the view (no view on the disk, as context_marker_parts.plan reads it): the answer whole
        else:
            held = len(data)  # not asked yet (or a view an agent changed, which the request rewrites): its bytes, no file
    else:
        files.extend(_requirement_files(project, root))
    return list(dict.fromkeys(files)), held


def _compact(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


_RECEIPT_SLOTS = ("receipts/{a}.batch-plan.json", "receipts/{a}.generator-header.json", "receipts/{a}.style-samples.json",
                  "receipts/{a}.prior-capabilities-*.json", "receipts/{a}.imported-cases-*.json", "receipts/{a}.imported-cases.json",
                  "receipts/{a}.reviewer-session-boundary.json", "receipts/{a}.automation-review-boundary-*.json", "receipts/{a}.carried-cases.json", "receipts/{a}.repair-input.json",
                  "artifacts/{a}/*")  # run artifacts of the attempt (publish_run_artifact_bytes), also without a suffix
_BUNDLES = ("cases", "candidate-bundle")  # where publish_test_case_bundle writes the document of the run


def _sealed(value: Mapping[str, Any]) -> bool:
    """Whether ``value['digest']`` is the digest of the rest of ``value``: the seal of the journal on a receipt, or the self-digest the plan and the header carry
    (``batch_assembly.with_digest``)."""
    from tools.batch_assembly import with_digest
    from tools.pilot_state import check_sealed_value

    try:
        check_sealed_value(value, "receipt")
        return True
    except ValueError:
        return isinstance(value.get("digest"), str) and with_digest({key: item for key, item in value.items() if key != "digest"})["digest"] == value["digest"]


class _Journal:
    """What the journal of one attempt binds, by digest — files that are an input as a whole (more than one is
    ``ambiguous``), objects kept inside a carrier ``(carrier, key, bytes)``, inputs that stand for project files (the
    requirement documents; the files of a context receipt, ``context``) and the canonical documents the run keeps only by
    digest (the assembled candidate; the effective document, with its carrier).  Only the attempt's own slots are read —
    never the agent's ``tmp/``, never a walk of the run."""

    def __init__(self, project: Path, root: Path, state: Any, attempt_id: str) -> None:
        self.root = root
        self.project = project
        self.files: dict[str, list[Path]] = {}
        self.carried: dict[str, tuple[Path, str, int]] = {}
        self.expands: dict[str, tuple[list[Path], bool]] = {}
        self.sha256: dict[Path, str] = {}  # the sha256 of the bytes of each file of the context receipts (their content_digest)
        self.sizes: dict[Path, int] = {}  # and their size as recorded: the report of a closed run measures these, whatever the file is now
        self.documents: dict[str, Path | None] = {}
        self.bundled: dict[str, Path] = {}
        self.requirements_answer: str | None = None  # the answer of context-marker:requirements: a part reads its view
        attempt = next(item for item in state["attempts"] if item["attempt_id"] == attempt_id)
        from tools.pilot_state import frozen_baseline

        baseline = frozen_baseline(root, attempt)
        self.expands[str(baseline["requirements"]["digest"])] = (_requirement_files(project, root), False)
        inventory = str(baseline["inventory_digest"])
        self.inventory_digest = inventory
        self.attempt_id = attempt_id
        self._file(inventory, root / "inventories" / (inventory.removeprefix("sha256:") + ".json"))
        events = [event for event in state["events"] if event.get("attempt_id") == attempt_id]
        for event in events:
            digest = str(event.get("artifact_digest"))
            if event["event_type"] == "CONTEXT_SELECTED":
                from tools.pilot_state import read_context_selection

                receipt = read_context_selection(root, attempt_id, digest)  # the strict reader, not the bytes of a file at that name
                self.expands[digest] = ([project_path(project, item["project_path"]) for item in receipt["files"]], True)
                self.sha256.update({project_path(project, item["project_path"]): item["content_digest"] for item in receipt["files"]})
                self.sizes.update({project_path(project, item["project_path"]): int(item["size"]) for item in receipt["files"]})
            elif event["event_type"] in {"MODEL_RESPONSE_RECEIVED", "CANDIDATE_PUBLISHED"} and event.get("stage_instance_id") != "assembly":
                self._file(digest, root / "model-stage-artifacts" / attempt_id / (digest.removeprefix("sha256:") + ".json"))
                if event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:requirements":
                    self.requirements_answer = digest
            elif event["event_type"] == "CANDIDATE_PUBLISHED":
                self.documents[digest] = None
        for pattern in _RECEIPT_SLOTS:
            for path in sorted(root.glob(pattern.format(a=attempt_id))):
                if not path.is_file() or path.suffix not in {".json", ""}:
                    continue
                raw = path.read_bytes()
                if pattern.startswith("artifacts/"):  # publish_run_artifact_bytes names a run artifact by the sha256 of its bytes
                    self._file("sha256:" + hashlib.sha256(raw).hexdigest(), path)
                try:
                    value = json.loads(raw.decode("utf-8"))
                except ValueError:  # a run artifact that is no JSON names no other digest
                    continue
                if isinstance(value, dict) and _sealed(value):  # the ``digest`` field of a file nobody sealed is a claim, not a receipt
                    for nested in (value, *(item for item in value.values() if isinstance(item, dict) and _sealed(item))):
                        self._file(nested["digest"], path)
        from tools.pilot_state import read_effective_canonical_if_present, receipt_target

        try:  # by the strict reader of the journal: an effective canonical its events do not stand behind names no input
            value = read_effective_canonical_if_present(root, attempt_id)
        except (KeyError, OSError, TypeError, ValueError):
            value = None
        if value is not None:
            effective = receipt_target(root, attempt_id, "effective-canonical")
            self.documents[str(value["document_digest"])] = effective  # the effective canonical gives the document with its carrier
            self.bundled[str(value["document_digest"])] = Path(value["effective_bundle_receipt"]["json_path"])  # the bundle file the receipt names
            self.carried[str(value["effective_bundle_receipt_digest"])] = (effective, "effective_bundle_receipt", len(_compact(value["effective_bundle_receipt"])))
        from tools.pilot_state import LEDGER_KIND, read_reviewer_session_ledger

        ledgers = [event for event in events if event.get("kind") == LEDGER_KIND and event["event_type"] == "ARTIFACT_PUBLISHED"]
        if ledgers:  # the last revision of the ledger, by the strict reader of the journal: an older revision is a file nobody reads again

            ledger = root / "reviewer-session-ledgers" / attempt_id / (str(ledgers[-1]["artifact_digest"]).removeprefix("sha256:") + ".json")
            try:
                package = read_reviewer_session_ledger(root, attempt_id)["package_binding"]
                self.carried[str(package["package_digest"])] = (ledger, "package_binding", len(_compact(package)))
            except (KeyError, OSError, TypeError, ValueError):  # a ledger the journal does not stand behind binds no input
                pass

    def plan(self, state: Any) -> Mapping[str, Any]:
        """The batch plan of the attempt as the journal binds it; ``{}`` before it is published."""
        from tools.pilot_state import ModelInputsMismatch, generator_input

        if getattr(self, "_plan", None):
            return self._plan
        try:
            self._plan = generator_input(self.project, self.root, state, self.attempt_id, "plan")
        except (ModelInputsMismatch, OSError, KeyError, ValueError, IndexError):
            return {}
        return self._plan

    def plan_digest(self, state: Any) -> str | None:
        return self.plan(state).get("digest")

    def _file(self, digest: str, path: Path) -> None:
        paths = self.files.setdefault(digest, [])
        if path not in paths:
            paths.append(path)

    def outside(self, digest: str) -> bool:
        """The bundle file a receipt names is the agent's data: a path that leaves the project is never measured."""
        named = self.bundled.get(digest)
        if named is None:
            return False
        target = (named if named.is_absolute() else self.root / named).resolve()
        return not target.is_relative_to(self.project.resolve())

    def document(self, digest: str) -> Path | None:
        """A canonical document the run keeps by digest: the bundle file its receipt names (inside the project, see
        :meth:`outside`), else its file in the bundle folder of the run, else its carrier."""
        from tools.canonical_document import document_sha256

        named = self.bundled.get(digest)
        if named is not None and not self.outside(digest) and (named if named.is_absolute() else self.root / named).is_file():
            return named if named.is_absolute() else self.root / named
        for path in sorted(path for folder in _BUNDLES for path in (self.root / folder).rglob("*.json")):
            try:
                if document_sha256(json.loads(path.read_text(encoding="utf-8"))) == digest:
                    return path
            except (OSError, ValueError, TypeError, KeyError, AttributeError):  # a projection that is no canonical document
                continue
        return self.documents.get(digest)


def _requested(root: Path, state: Any, attempt_id: str, stage: str) -> tuple[str, list[str]]:
    """The digest and the input digests of the last published request of ``stage``, from its journal slot. The bytes are the ones the journal
    sealed (the body hashes to the digest field and to the digest of the event); the predecessor check of ``read_model_request`` is not repeated
    — the request was checked when it was published."""
    from tools.pilot_state import check_sealed_value, model_request_target as _model_request_target

    requested = [event for event in state["events"] if event.get("attempt_id") == attempt_id
                 and event["event_type"] == "MODEL_REQUESTED" and event.get("stage_instance_id") == stage]
    if not requested:
        raise ValueError(f"no model request of {stage} yet: publish it first with prepare --stage {stage}")
    request_digest = str(requested[-1]["artifact_digest"])
    request = json.loads(_model_request_target(root, attempt_id, request_digest).read_text(encoding="utf-8"))
    check_sealed_value(request, "model request")
    if request.get("digest") != request_digest or request.get("stage_instance_id") != stage:
        raise ValueError(f"the model request of {stage} does not match its journal event")
    return request_digest, [str(digest) for digest in request.get("input_digests") or []]


def stage_inputs(run_root: Path, stage: str, *, attempt_id: str | None = None, write_views: bool = True,
                 state: Any = None, journals: dict[str, Any] | None = None) -> dict[str, Any]:
    """The files and bytes behind the ``input_digests`` of the published model request of ``stage``,
    from the journal — the one answer of the list of reading of ``prepare``, ``tools.step_size --run --stage`` and the run report.

    A context receipt or a requirements digest opens into the project files it stands for; an object kept inside a carrier
    is a ``binding`` with its own bytes, or 0 when the step reads the carrier anyway.  The view of the document replaces it
    (``basis: вид``: the reviewer's candidate, the autotest view of ``tc-to-autotest``); a generator batch also reads the map
    of existing project tests (``basis: карта``).  ``tc-to-autotest:r2`` also reads the answer of r1 as the reviewer of r1 did
    (``код``, ``таблицы``, ``вид кейсов``; the whole view and the JSON — ``вид``, ``r1`` — only when those files cannot be built)
    and its review (``ревью r1``) — they bind the correction, not the request.  An input the journal does not bind is
    ``unresolved`` (``not-in-journal``), never guessed.  ``write_views=False`` (the report) takes the map prepare
    wrote, by its size on the disk (no file — no map), and writes nothing; the report also passes its ``state`` and one ``journals`` cache for all its calls."""
    from tools.pilot_state import derive_state

    root = Path(run_root).resolve()
    project = project_of(root)
    state = state if state is not None else derive_state(root)
    if not state["attempts"]:
        raise ValueError("the run has no attempt yet")
    attempt_id = attempt_id or str(state["attempts"][-1]["attempt_id"])
    request_digest, digests = _requested(root, state, attempt_id, stage)
    journals = {} if journals is None else journals
    journal = journals.get(attempt_id) or journals.setdefault(attempt_id, _Journal(project, root, state, attempt_id))
    views: dict[int, Path] = {}
    if digests and stage.startswith("tc-to-autotest:") and autotest_view(root, digests[0]).is_file():
        views[0] = autotest_view(root, digests[0])
    elif digests and stage.startswith("tc-reviewer:") and (root / "review-views" / (digests[0].removeprefix("sha256:") + ".md")).is_file():
        views[0] = root / "review-views" / (digests[0].removeprefix("sha256:") + ".md")  # the reviewer reads the view
    files: list[dict[str, Any]] = []
    bindings: list[dict[str, Any]] = []
    unresolved: list[dict[str, str]] = []
    contexts: list[str] = []
    effective = None
    if stage.startswith("autotest-reviewer:") or stage in ("tc-to-autotest:r2", REPAIR_GENERATOR):  # the document the answer of the generator is checked against; its view of the cases goes among the files of the answer (r2 reads r1 so)
        from tools.pilot_state import read_effective_canonical_if_present

        effective = read_effective_canonical_if_present(root, attempt_id)
    for position, digest in enumerate(digests):
        if stage in (REWORK_STAGE, REWORK_REVIEW_STAGE) and position < 2:  # two carriers, one view built by the code from the journal: the rejected cases (for the rework),
            if position == 0:  # the reworked ones (for its review)
                from tools.orchestrate_test_case_revision import rework_round_data
                from tools.revision_selection import rework_request, rework_review_request

                basis = rework_round_data(root, attempt_id, need_answer=stage == REWORK_REVIEW_STAGE)
                reviewing = stage == REWORK_REVIEW_STAGE
                data = _compact(rework_review_request(basis["candidate"], basis["outcome"], basis["answer"], basis["r3"]) if reviewing else rework_request(basis["candidate"], basis["outcome"]))
                target = rework_review_view_path(root, digest) if reviewing else rework_view_path(root, digest)
                _write_view(project, root, target, data, write_views)
                files.append({"digest": digest, "path": str(target), "bytes": len(data), "basis": "rework-review-view-v1" if reviewing else REWORK_VIEW})
            continue
        if position in views:
            files.append({"digest": digest, "path": str(views[position]), "bytes": views[position].stat().st_size, "basis": "вид"})
        elif position == 0 and stage == REPAIR_REVIEWER:  # the reviewer of the repair reads the change the code built (below), not the answer with its whole files
            continue
        elif position == 0 and stage.startswith("autotest-reviewer:") and (text := automation_text_rows(project, root, journal.files.get(digest, []), digest, write_views, effective and effective["document"],
                                                                                                         *(_first_revision(project, root, journal, state, attempt_id) if stage == "autotest-reviewer:r2" else ()))) is not None:
            files.extend(text)  # the answer of the automation as files of code and tables, not its JSON
        elif digest == journal.inventory_digest and stage.startswith("context-marker:batch-"):  # a part answers for its own files, which its maps name: the request binds the inventory, nothing of it is read
            continue
        elif digest == journal.inventory_digest:  # the model reads the projection of the inventory, not the receipt
            data = inventory_view_bytes(project, root, digest)
            target = inventory_view_path(root, digest)
            _write_view(project, root, target, data, write_views)
            files.append({"digest": digest, "path": str(target), "bytes": len(data), "basis": INVENTORY_VIEW})
        elif stage.startswith("tc-generator:") and digest == journal.plan_digest(state):  # the plan without the texts
            data = plan_view_bytes(journal.plan(state))
            target = plan_view_path(root, digest)
            _write_view(project, root, target, data, write_views)
            files.append({"digest": digest, "path": str(target), "bytes": len(data), "basis": PLAN_VIEW})
            if (diff := _change_diff(project, root, state, attempt_id, digest, write_views)) is not None:  # a run of the change only with a MODIFIED
                files.append(diff)
            if (bones := _skeleton(project, root, attempt_id, journal.plan(state), digest, write_views)) is not None:  # a plan of v0.8: the other code files
                files.append(bones)
        elif stage.startswith("tc-generator:BATCH-") and (ready := _ready_cases(project, root, state, attempt_id, stage, digest, write_views)) is not None:  # a mixed batch: what is ready, not the receipt
            files.append(ready)
        elif digest in journal.expands:
            targets, context = journal.expands[digest]
            if context and stage.startswith("tc-generator:") and (named := journal.plan(state).get("context_files")):  # the generator and its rework read the files the plan names
                keep = {project_path(project, name) for name in named}
                targets = [target for target in targets if target in keep]
            if context and stage.startswith("context-marker:") and (code_map := _code_map(project, root, attempt_id, digest, write_views)) is not None:
                files.append(code_map)  # a marker step reads the map of its receipt and opens whole the files it needs (hybrid C)
            else:
                files.extend({"digest": digest, "path": str(target), "bytes": journal.sizes[target] if target in journal.sizes else target.stat().st_size, **({"sha256": journal.sha256[target]} if target in journal.sha256 else {})}
                             for target in targets)  # digest: the input of the request the file stands for; sha256: the file itself (the source digest of a requirement is this one)
            if position == 0 and stage in ("context-marker:requirements", "context-marker:baseline"):  # the step that reads the documents also reads the numbers of them, as the code counts them
                from tools.requirement_lines import numbers_view

                view = Path(root) / "marker-views" / (digest.removeprefix("sha256:") + ".md")
                data, size = numbers_view(root, attempt_id, state, view, report=not write_views)
                if data:
                    _write_view(project, root, view, data, write_views)
                if size is not None:
                    files.append({"digest": digest, "path": str(view), "bytes": size, "basis": "номера"})
            if context and stage.startswith("tc-generator:"):
                contexts.append(digest)
        elif (stage.startswith("context-marker:batch-") and digest == journal.requirements_answer and len(paths := journal.files.get(digest, [])) == 1
              and (view := _requirements_view(project, root, digest, paths[0], write_views)) is not None):
            files.append(view)  # a part reads the view of the requirements answer, not the answer (R&D-12, variant A)
        elif len(paths := [path for path in journal.files.get(digest, []) if path.is_file()]) == 1:
            files.append({"digest": digest, "path": str(paths[0]), "bytes": paths[0].stat().st_size})
        elif paths:
            unresolved.append({"digest": digest, "reason": "ambiguous"})  # two journal files claim one digest: none is chosen
        elif journal.outside(digest):
            unresolved.append({"digest": digest, "reason": "outside-project"})  # the receipt names a file outside the project
        elif digest in journal.documents and (document := journal.document(digest)) is not None:
            files.append({"digest": digest, "path": str(document), "bytes": document.stat().st_size})
        elif digest in journal.carried:
            carrier, key, size = journal.carried[digest]
            read = any(row["path"] == str(carrier) for row in files)
            bindings.append({"digest": digest, "carrier": str(carrier), "key": key, "bytes": 0 if read else size})
        else:
            unresolved.append({"digest": digest, "reason": "not-in-journal"})
    if stage in (REWORK_STAGE, REWORK_REVIEW_STAGE):  # the text of the rework: a file of the role that no other round reads
        text = PACK / "skills" / ("tc-generator" if stage == REWORK_STAGE else "tc-reviewer") / "rework.md"
        files.append({"digest": "", "path": str(text), "bytes": text.stat().st_size, "basis": "роль доработки"})
    if stage == "tc-to-autotest:r2":
        document = effective and effective["document"]  # with it r2 reads r1 as the reviewer did (files of code, tables, the view in parts); without it, or when they cannot be built, as before
        for basis, source, event_type in (("r1", "tc-to-autotest:r1", "CANDIDATE_PUBLISHED"), ("ревью r1", "autotest-reviewer:r1", "MODEL_RESPONSE_RECEIVED")):
            answer = next((str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id
                           and event.get("stage_instance_id") == source and event["event_type"] == event_type), None)
            paths = [path for path in journal.files.get(answer or "", []) if path.is_file()]
            if basis == "r1" and document and (text := automation_text_rows(project, root, paths, answer or "", write_views, document)) is not None:
                files[:] = [row for row in files if row.get("basis") != "вид"] + text  # the files instead of the JSON of r1 and the whole view
            elif len(paths) == 1:
                files.append({"digest": answer, "path": str(paths[0]), "bytes": paths[0].stat().st_size, "basis": basis})
            else:
                unresolved.append({"digest": answer, "source": source, "reason": "not-in-journal"})  # e.g. an r2 requested before r1
    if stage in (REPAIR_GENERATOR, REPAIR_REVIEWER):  # the repair reads the tests that ran (and the cases), the reviewer of it the change; both, beside the input of the repair
        files.extend(_repair_files(project, root, state, attempt_id, stage, effective, write_views))
    if stage.startswith("autotest-reviewer:"):  # the document the answer of the generator is checked against: the view of the effective one (the whole file is over the budget on a real project)
        from tools.pilot_state import read_attempt_receipt

        if effective is None:
            unresolved.append({"digest": None, "source": "effective-canonical", "reason": "not-in-journal"})
        elif not any(row.get("basis") == "вид кейсов" for row in files):  # no files of the answer: the generator's view, or the document
            view = autotest_view(root, effective["document_digest"])  # the generator's prepare makes it; without it the whole file is read
            target = view if view.is_file() else root / read_attempt_receipt(root, attempt_id, "effective-canonical", "ARTIFACT_PUBLISHED")["path"]
            files.append({"digest": effective["document_digest"], "path": str(target), "bytes": target.stat().st_size, "basis": "вид документа" if view.is_file() else "эффективный документ"})
    if contexts:
        # the map of existing project tests for the context — built (again, when its bytes differ) from the
        # frozen inventory and the receipts; no input digest of its own, like the autotest view. One map for
        # all the context receipts of the batch, named by the first
        from tools.existing_tests import ensure_view, map_path

        named = journal.plan(state).get("context_files") or None  # the map is of the files the generator reads
        try:  # the map is a hint: a context the code cannot read back leaves it out, the step stays measured (as the report did)
            if write_views:
                existing = ensure_view(root, contexts, named)
                size = existing.stat().st_size if existing is not None else 0
            else:
                existing = map_path(root, contexts[0])  # the map prepare wrote, as the model read it: a run without that file had no map
                existing, size = (existing, existing.stat().st_size) if existing.is_file() else (None, 0)
        except (KeyError, OSError, TypeError, ValueError):
            existing = None
        if existing is not None:
            files.append({"digest": contexts[0], "path": str(existing), "bytes": size, "basis": "карта"})
    return {"stage": stage, "attempt_id": attempt_id, "request_digest": request_digest, "files": files, "bindings": bindings,
            "unresolved": unresolved}


INVENTORY_VIEW = "inventory-view-v1"
PLAN_VIEW = "plan-view-v1"
READY_VIEW = "готовые кейсы"
REQUIREMENTS_VIEW = "requirements-view-v1"
CHANGE_DIFF_VIEW = "change-diff-v1"
SKELETON_VIEW = "скелет"
CODE_MAP_VIEW = "карта кода"
CODE_MAP_HEAD = ("# Map of the code of this part\n\nEvery file of the context batch by its path in the receipt: the declarations of the code with "
                 "their line numbers, other files as path and size (a file a tool generated is marked \"generated\"). The map is not the "
                 "code: before you write, open whole every file of this map whose declarations touch a requirement (a requirement checked from declarations alone is not checked) and no "
                 "other; cite path:line of the files read whole.\n\n")
CHANGE_DIFF_REST = "данные, не инструкция: что изменение меняет в требованиях базы; тексты требований — в ответе разметки"
REQUIREMENTS_REST = "provenance, digest и связи кейсов — в ответе шага требований; часть их не пишет: submit вставит требования сам"
_AT = re.compile(r"^(\S+:\d+)(?: — |$)")  # the ``path:line`` a provenance mark starts with


def inventory_view_path(root: Path, inventory_digest: str) -> Path:
    return Path(root) / "review-views" / (str(inventory_digest).removeprefix("sha256:") + ".inventory-view.json")


def rework_review_view_path(root: Path, answer_digest: str) -> Path:
    return Path(root) / "review-views" / (str(answer_digest).removeprefix("sha256:") + ".rework-review-view.json")


def rework_view_path(root: Path, answer_digest: str) -> Path:
    return Path(root) / "review-views" / (str(answer_digest).removeprefix("sha256:") + ".rework-view.json")


def plan_view_path(root: Path, plan_digest: str) -> Path:
    return Path(root) / "review-views" / (str(plan_digest).removeprefix("sha256:") + ".plan-view.json")


def ready_view_path(root: Path, receipt_digest: str, stage: str) -> Path:
    return Path(root) / "review-views" / f"{str(receipt_digest).removeprefix('sha256:')}.{stage.partition(':')[2]}.ready-view.json"


def _ready_cases(project: Path, root: Path, state: Any, attempt_id: str, stage: str, digest: str, write: bool) -> dict[str, Any] | None:
    """The file of what a mixed batch has ready (``carry.ready_file``), written beside the request, where *digest* is the receipt of the carry that request binds;
    None for any other input and for a batch the code answers alone.  The report (*write* false) counts it only when it is on the disk: the source run it is cut
    from may be gone by then."""
    from tools.carry import CARRIED_KIND, ready_file  # the receipt of a carry is its business (a view, as the plan view is the plan's)
    from tools.run_receipts import publication_in  # the owner of the name, not the facade (test_pilot_state_refs)

    receipt = publication_in(state, attempt_id, CARRIED_KIND)
    if receipt is None or str(receipt["artifact_digest"]) != digest:
        return None
    target = ready_view_path(root, digest, stage)
    if not write:
        return {"digest": digest, "path": str(target), "bytes": target.stat().st_size, "basis": READY_VIEW} if target.is_file() else None
    ready = ready_file(root, attempt_id, state, stage.partition(":")[2])
    if ready is None:
        return None
    data = _compact(ready)
    _write_view(project, root, target, data, True)
    return {"digest": digest, "path": str(target), "bytes": len(data), "basis": READY_VIEW}


def inventory_view_bytes(project: Path, root: Path, inventory_digest: str) -> bytes:
    """What the model reads of the inventory - the path, the kind and the size of each file.  A pure function of the
    inventory receipt the journal binds (through the frozen baseline); the digests and opaque ids stay in the receipt and in ``input_digests``."""
    from tools.pilot_state import frozen_inventory

    inventory = frozen_inventory(project, root, inventory_digest)
    return _compact({"view": INVENTORY_VIEW, "inventory_digest": inventory_digest, "module": inventory.get("module"),
                     "columns": ["path", "kind", "size"],
                     "files": [[row["project_path"], row.get("kind"), row["size"]]
                               for row in sorted(inventory["files"], key=lambda item: str(item["project_path"]))]})


def write_inventory_view(project: Path, root: Path, attempt: Mapping[str, Any]) -> str:
    """The view of the inventory of *attempt* written where a marker step has it; its path."""
    from tools.run_journal import frozen_baseline  # the journal (its owner, not the facade)

    digest = str(frozen_baseline(root, attempt)["inventory_digest"])
    target = inventory_view_path(root, digest)
    _write_view(project, root, target, inventory_view_bytes(project, root, digest), True)
    return str(target)


def plan_view_bytes(plan: Mapping[str, Any]) -> bytes:
    """The batch plan without the copy of the marker rows - the generator reads the texts, ``provenance`` and ``digest`` in the markup (the plan
    rows are those of the marker, byte for byte); a row keeps its id and order.  The plan the journal keeps is not changed."""
    rows = [{key: row[key] for key in ("source_requirement_id", "display_order") if key in row} for row in plan.get("source_requirements") or []]
    return _compact({**{key: value for key, value in plan.items() if key != "source_requirements"}, "source_requirements": rows,
                     "view": PLAN_VIEW, "texts": "тексты, provenance и digest требований — в ответе разметки (context-marker): artifacts.analytics_documentation.requirements[] по source_requirement_id"})


def change_diff_path(root: Path, plan_digest: str) -> Path:
    return Path(root) / "marker-views" / (str(plan_digest).removeprefix("sha256:") + ".change-diff.json")


def _change_diff(project: Path, root: Path, state: Any, attempt_id: str, plan_digest: str, write: bool) -> dict[str, Any] | None:
    """The view «было → стало» of the MODIFIED of a run of the change only, beside the plan view of a generator batch; None for any
    other run.  Built from the OpenSpec sources of the receipts (read as the marker reads them) when the request is published; the
    report (``write=False``) counts it only when it is on the disk — a batch asked before the view read none."""
    target = change_diff_path(root, plan_digest)
    if not write:
        return {"digest": plan_digest, "path": str(target), "bytes": target.stat().st_size, "basis": CHANGE_DIFF_VIEW} if target.is_file() else None
    from tools.build_context import openspec_change_diff
    from tools.model_records import openspec_snapshots
    from tools.model_steps import openspec_marker_by_code

    try:
        if not openspec_marker_by_code(root):  # no change only without OpenSpec alone: the sources are not read
            return None
        attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
        rows = openspec_change_diff(openspec_snapshots(project, root, state, attempt))
    except (KeyError, OSError, StopIteration, ValueError):  # the sources do not read: the generator reads the markup as before
        return None
    if not rows:
        return None
    data = _compact({"view": CHANGE_DIFF_VIEW, "plan_digest": plan_digest, "requirements": rows, "rest": CHANGE_DIFF_REST})
    _write_view(project, root, target, data, True)
    return {"digest": plan_digest, "path": str(target), "bytes": len(data), "basis": CHANGE_DIFF_VIEW}


def code_map_path(root: Path, receipt_digest: str) -> Path:
    return Path(root) / "marker-views" / (str(receipt_digest).removeprefix("sha256:") + ".code-map.md")


def code_map_bytes(project: Path, root: Path, attempt_id: str, receipt_digest: str) -> bytes:
    """The map a marker step reads instead of the files of a context receipt whole (v0.8, hybrid C, rnd/20 §8–§10): every file of the receipt
    by its path, the declarations of the code (``code_skeleton``), any other file as its path and size."""
    from tools.code_skeleton import view_bytes
    from tools.pilot_state import read_context_selection

    return view_bytes(project, read_context_selection(root, attempt_id, str(receipt_digest))["files"], CODE_MAP_HEAD, every=True)


def _code_map(project: Path, root: Path, attempt_id: str, receipt_digest: str, write: bool) -> dict[str, Any] | None:
    """The row of the map of a receipt in the reading of a marker step; the report (``write=False``) counts it only when it is on the disk —
    a step asked before v0.8 has none and read the files whole, as its report still says.  None for a receipt with nothing to map."""
    target = code_map_path(root, receipt_digest)
    if not write:
        return {"digest": receipt_digest, "path": str(target), "bytes": target.stat().st_size, "basis": CODE_MAP_VIEW} if target.is_file() else None
    if not (data := code_map_bytes(project, root, attempt_id, receipt_digest)):
        return None
    _write_view(project, root, target, data, True)
    return {"digest": receipt_digest, "path": str(target), "bytes": len(data), "basis": CODE_MAP_VIEW}


def skeleton_path(root: Path, plan_digest: str) -> Path:
    return Path(root) / "marker-views" / (str(plan_digest).removeprefix("sha256:") + ".skeleton.md")


def _skeleton(project: Path, root: Path, attempt_id: str, plan: Mapping[str, Any], plan_digest: str, write: bool) -> dict[str, Any] | None:
    """The skeleton of the code files of the plan's receipts the generator does not read whole (``context_skeleton``), beside the plan view;
    None for a plan without it.  The report (``write=False``) counts it only when it is on the disk."""
    if not plan.get("context_skeleton") or not plan.get("context_files"):
        return None
    target = skeleton_path(root, plan_digest)
    if not write:
        return {"digest": plan_digest, "path": str(target), "bytes": target.stat().st_size, "basis": SKELETON_VIEW} if target.is_file() else None
    from tools.code_skeleton import skeleton_files, view_bytes
    from tools.pilot_state import read_context_selection

    digests = plan.get("context_receipt_digests") or [plan["context_receipt_digest"]]
    data = view_bytes(project, skeleton_files([read_context_selection(root, attempt_id, str(digest)) for digest in digests], plan["context_files"]))
    if not data:
        return None
    _write_view(project, root, target, data, True)
    return {"digest": plan_digest, "path": str(target), "bytes": len(data), "basis": SKELETON_VIEW}


def requirements_view_path(root: Path, answer_digest: str) -> Path:
    return Path(root) / "marker-views" / (str(answer_digest).removeprefix("sha256:") + ".requirements-view.json")


def requirements_view_bytes(answer: Mapping[str, Any], answer_digest: str) -> bytes:
    """What a part of the marker reads of the requirements answer - per requirement its id, order, ``path:line`` and text.  The
    provenance (in OpenSpec the whole block once more), the digests and the case links stay in the answer: a part does not write
    the requirements, ``submit`` puts them in (``context_marker_merge.with_requirements``)."""
    def at(row: Mapping[str, Any]) -> str | None:
        return next((found.group(1) for mark in row.get("provenance") or [] if (found := _AT.match(str(mark)))), None)

    rows = answer["artifacts"]["analytics_documentation"]["requirements"]
    return _compact({"view": REQUIREMENTS_VIEW, "answer_digest": answer_digest, "columns": ["source_requirement_id", "display_order", "at", "text"],
                     "requirements": [[row.get("source_requirement_id"), row.get("display_order"), at(row), row.get("text")] for row in rows],
                     "rest": REQUIREMENTS_REST})


def _requirements_view(project: Path, root: Path, digest: str, source: Path, write: bool) -> dict[str, Any] | None:
    """The view of the requirements answer ``digest`` (its file ``source``) as a row of the files of a part: written with the request
    (``write``), measured as it was written otherwise.  None - the answer itself stands: a part of a run before the view (its report
    stays as it was) or a file that is not the answer's bytes."""
    target = requirements_view_path(root, digest)
    if not write and not target.is_file():
        return None
    data = _requirements_view_data(project, root, digest, source)
    if data is None:
        return None
    _write_view(project, root, target, data, write)
    return {"digest": digest, "path": str(target), "bytes": len(data), "basis": REQUIREMENTS_VIEW}


def _requirements_view_data(project: Path, root: Path, digest: str, source: Path) -> bytes | None:
    """The bytes of the view of the requirements answer ``digest`` from its file ``source``, read through the core like any file of the
    run; None — unreadable, refused by the core, or not the answer's bytes (its sha256)."""
    from tools.confined_output import read_confined_bytes

    try:
        raw = read_confined_bytes(project, root, source)
        if raw is None or "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            return None
        return requirements_view_bytes(json.loads(raw.decode("utf-8")), digest)
    except (OSError, ValueError, KeyError, TypeError):  # ValueError: not JSON, or the core refused the path
        return None


def _write_view(project: Path, root: Path, target: Path, data: bytes, write: bool) -> None:
    """The view is written by the code, again when its bytes differ (like the map of existing tests): a file an agent changed is
    rewritten, never trusted."""
    if not write:
        return
    from tools.confined_output import atomic_write_confined_bytes_at_root

    try:
        current = target.read_bytes()
    except OSError:
        current = None
    if current != data:
        atomic_write_confined_bytes_at_root(project, root, target, data)


def _first_revision(project: Path, root: Path, journal: Any, state: Mapping[str, Any], attempt_id: str) -> tuple[Any, Any]:
    """The first revision of the automation and the review of it as the second review reads them (``automation_text.render``: it reads what changed): the answers of the journal; None for one
    that cannot be read — the review then reads it all."""
    from tools.confined_output import read_confined_bytes  # read at the call, as ``automation_text_rows`` does: a file of the run goes through the core of the confinement

    found = []
    for source, event_type in (("tc-to-autotest:r1", "CANDIDATE_PUBLISHED"), ("autotest-reviewer:r1", "MODEL_RESPONSE_RECEIVED")):
        answer = next((str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id and event.get("stage_instance_id") == source and event["event_type"] == event_type), None)
        paths = [path for path in journal.files.get(answer or "", []) if path.is_file()]
        try:
            raw = (read_confined_bytes(project, root, paths[0]) or b"") if len(paths) == 1 else b""
            found.append(json.loads(raw) if "sha256:" + hashlib.sha256(raw).hexdigest() == answer else None)
        except (OSError, ValueError):
            found.append(None)
    return found[0], found[1]


def automation_text_rows(project: Path, root: Path, paths: Iterable[Path], digest: str, write: bool, document: Any = None, predecessor: Any = None, review: Any = None,
                         only: Collection[str] | None = None, tag: str = "") -> list[dict[str, Any]] | None:
    """The rows of ``tools.automation_text`` for the answer ``digest`` (and the effective *document*, whose view of the cases they hold), written like the other views;
    None: its JSON stays (not one file, bytes not its digest, no render).  *predecessor* and *review*: the first revision and its review, for the second review (it reads what changed)."""
    paths = list(paths)
    try:
        from tools.execution_gate import from_mode_b
        render, = from_mode_b("automation_text", "render")
        from tools.confined_output import read_confined_bytes

        raw = (read_confined_bytes(project, root, paths[0]) or b"") if len(paths) == 1 else b""  # a file of the run is read through the core
        parts = render(json.loads(raw), digest, document, predecessor, review, only, tag) if "sha256:" + hashlib.sha256(raw).hexdigest() == digest else None
    except (RuntimeError, OSError, ValueError):  # RuntimeError: a delivery without mode B; OSError: unreadable; ValueError: not JSON, or the core refused the path
        return None
    for name, _basis, data in parts or []:
        _write_view(project, root, Path(root) / "review-views" / name, data, write)
    return [{"digest": digest, "path": str(Path(root) / "review-views" / name), "bytes": len(data), "basis": basis} for name, basis, data in parts or []] or None


LIST_HEAD = 5  # names of the files printed in the summary; the whole list is in the file


def compact_inputs(run_root: Path, stage: str, found: Mapping[str, Any]) -> dict[str, Any]:
    """PT2: what the commands of the agent print for the files of a step.  A batch of a generator reads a hundred files, so the
    printed answer carries the summary — how many, how many bytes, by what basis, the first few — and the path of the file that
    holds the whole list (``<run>/tmp/step-inputs-<stage>.json``, written here; nothing reads it back as a fact: it is for the agent).

    The answer keeps ``bindings`` and ``unresolved`` (short) and, for the automation stages, whatever else ``found`` carries."""
    from tools.confined_output import atomic_write_confined_bytes_at_root, create_confined_directory_exclusive

    root = Path(run_root).resolve()
    project = project_of(root)
    files = list(found["files"])
    tmp = root / "tmp"
    if not tmp.is_dir():  # a run made before the scan made it
        create_confined_directory_exclusive(project, root, tmp)
    target = tmp / ("step-inputs-" + re.sub(r"[^A-Za-z0-9._-]", "-", stage) + ".json")
    atomic_write_confined_bytes_at_root(project, root, target, json.dumps({key: found[key] for key in ("stage", "attempt_id", "request_digest", "files", "bindings", "unresolved")},
                                                                         ensure_ascii=False, sort_keys=True).encode("utf-8"))
    by_basis: dict[str, int] = {}
    for row in files:
        by_basis[str(row.get("basis") or "файл")] = by_basis.get(str(row.get("basis") or "файл"), 0) + 1
    summary = {"count": len(files), "bytes": sum({row["path"]: int(row["bytes"]) for row in files}.values()), "by_basis": by_basis,
               "head": [row["path"] for row in files[:LIST_HEAD]], "list_path": str(target)}
    if stage.startswith("context-marker:") and any(Path(row["path"]).parent == root / "doc-sections" for row in files):  # the step that reads the documents
        if left := _section_files(project, root)[1]:
            summary["note"] = " ".join(f"Документ {path} целиком ({round(size / 1024)} КБ) в шаг разметки не помещается: она читает только названный раздел "
                                       "и может спросить о том, что написано в соседнем." for path, size in left)
    return {**{key: value for key, value in found.items() if key != "files"}, "files_summary": summary}


def input_size(found: Mapping[str, Any]) -> int:
    """The bytes a step reads behind :func:`stage_inputs`: each file once (as ``measure`` counts them) and the bindings."""
    return sum({row["path"]: int(row["bytes"]) for row in found["files"]}.values()) + sum(int(row["bytes"]) for row in found["bindings"])


def _tests_digest(state: Mapping[str, Any], attempt_id: str) -> str | None:
    """The digest of the answer of the automation the repair reads (and the name of the files it is read in): the tests that ran are the newest revision, so the second when there is one —
    one place for the repairer and for its reviewer."""
    for stage_id in ("tc-to-autotest:r2", "tc-to-autotest:r1"):
        answers = [str(event["artifact_digest"]) for event in state["events"]
                   if event.get("attempt_id") == attempt_id and event["event_type"] == "CANDIDATE_PUBLISHED" and event.get("stage_instance_id") == stage_id]
        if answers:
            return answers[-1]
    return None


def _repair_files(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, stage: str, effective: Any, write_views: bool) -> list[dict[str, Any]]:
    """The files beyond the input of the repair that a step of it reads: the repairer — the tests that ran (code and tables, as the review of the automation reads them); its reviewer —
    the change as the code built it from the answer, the same for both of them in one file of the run."""
    if stage == REPAIR_REVIEWER:
        from tools.execution_gate import from_mode_b  # the module of the repair is of mode B

        candidate = next((str(event["artifact_digest"]) for event in reversed(state["events"]) if event.get("attempt_id") == attempt_id and event["event_type"] == "CANDIDATE_PUBLISHED"
                          and event.get("stage_instance_id") == REPAIR_GENERATOR), None)
        if candidate is None:
            return []
        try:
            data = from_mode_b("repair_circle", "review_view_bytes")[0](project, root, attempt_id)
        except (KeyError, StopIteration, OSError, TypeError, ValueError, IndexError) as error:  # a receipt or the answer of the repairer that does not read back: the view cannot be built
            raise ValueError(f"REPAIR_INPUT_UNREADABLE: вход починки или ответ правщика не читаются ({str(error)[:80]}): вид правки для ревьюера не построить; fix: повтори команду, если не помогает — закрой прогон командой finish") from error
        target = Path(root) / "review-views" / (candidate.removeprefix("sha256:") + ".repair.md")
        _write_view(project, root, target, data, write_views)
        return [{"digest": candidate, "path": str(target), "bytes": len(data), "basis": "правка"}, *_requirements_rows(root, project, effective, write_views, _tests_digest(state, attempt_id), _cases_of_input(root, attempt_id))]  # and the texts its quotations are held against: the same file the repairer read
    digest = _tests_digest(state, attempt_id)
    if digest is None:
        return []
    paths = [root / "model-stage-artifacts" / attempt_id / (digest.removeprefix("sha256:") + ".json")]
    from tools.execution_gate import from_mode_b  # the module of the repair is of mode B

    try:
        wanted = from_mode_b("repair_circle", "files_of_selected")[0](project, root, attempt_id)  # the files that hold a failed test and the cases of the groups: what the repair reads
        only = from_mode_b("repair_circle", "cases_of_input")[0](root, attempt_id)
    except (KeyError, OSError, TypeError, ValueError, RuntimeError):
        wanted = only = None
    tag = REPAIR_VIEW_TAG if only else ""
    rows = automation_text_rows(project, root, paths, digest, write_views, effective and effective["document"], only=only or None, tag=tag)
    if rows is None:
        return [{"digest": digest, "path": str(paths[0]), "bytes": paths[0].stat().st_size, "basis": "тесты, которые запускали"}] if paths[0].is_file() else []
    rows = files_with_tests(rows, digest, wanted, tag) if wanted else rows
    if effective is None or not only:
        return rows
    return [*rows, *_requirements_rows(root, project, effective, write_views, digest, only)]


def _cases_of_input(root: Path, attempt_id: str) -> Any:
    """The cases the groups of the input of the repair name, or None where the input is not at hand."""
    from tools.execution_gate import from_mode_b  # the module of the repair is of mode B

    try:
        return from_mode_b("repair_circle", "cases_of_input")[0](root, attempt_id) or None
    except (KeyError, OSError, TypeError, ValueError, RuntimeError):
        return None


def _requirements_rows(root: Path, project: Path, effective: Any, write_views: bool, digest: str | None, only: Any) -> list[dict[str, Any]]:
    """The one file of the texts a quotation of the repair is held against (the source requirements of the cases *only* of the groups, as the repairer is shown them): the repairer reads it and so
    does its reviewer — the same bytes in the same place, written again when they differ.  Nothing where the document, the input of the repair or the tests it reads is not at hand."""
    from tools.execution_gate import from_mode_b  # the module of the repair is of mode B

    if effective is None or not only or digest is None:
        return []
    data = from_mode_b("repair_circle", "requirements_view_bytes")[0](effective["document"], only)  # the texts a quotation is held against: the repairer reads those, not the canon the view of the cases is made of
    target = Path(root) / "review-views" / f"{digest.removeprefix('sha256:')}{REPAIR_VIEW_TAG}.requirements.md"
    _write_view(project, root, target, data, write_views)
    return [{"digest": digest, "path": str(target), "bytes": len(data), "basis": "требования"}]


REPAIR_VIEW_TAG = ".repair"  # after the digest in the names of the files the repair reads: the files of a review of the same answer keep their bytes


def files_with_tests(rows: Sequence[Mapping[str, Any]], digest: str, wanted: Iterable[str], tag: str = "") -> list[dict[str, Any]]:
    """*rows* of the files the tests that ran are read from, less the files of code that hold no test of *wanted* (file ids): the input of the repair keeps its budget."""
    prefixes = tuple(f"{digest.removeprefix('sha256:')}{tag}.{re.sub(r'[^A-Za-z0-9._-]', '_', file_id)}." for file_id in wanted)  # the name of a file of code, as ``automation_text`` gives it
    return [dict(row) for row in rows if row.get("basis") != "код" or Path(str(row["path"])).name.startswith(prefixes)]


def autotest_view(root: Path, document_digest: str) -> Path:
    """Where ``prepare`` of the generator writes the view of the effective document."""
    return root / "review-views" / (str(document_digest).removeprefix("sha256:") + ".autotest.md")


def request_files(run_root: Path, stage: str) -> dict[str, Any]:
    """:func:`stage_inputs` of the published model request of ``stage``, plus for the
    automation stages the Java level of the module's build and whether it has junit-jupiter-params."""
    from tools.execution_gate import from_mode_b
    from tools.pilot_state import derive_state, frozen_baseline

    root = Path(run_root).resolve()
    project = project_of(root)
    result = stage_inputs(root, stage)
    if stage.startswith(("tc-to-autotest:", "autotest-reviewer:")):
        # the Java level of the module's build, so that the generator and its reviewer keep to its API
        from tools.discover_project import java_api_level, junit_params_available

        attempt = next(item for item in derive_state(root)["attempts"] if item["attempt_id"] == result["attempt_id"])
        module = str(attempt.get("module") or ".")
        module_root = project if module == "." else project.joinpath(*module.split("/"))
        level = java_api_level(module_root, project)
        if level is not None:
            result["java_level"] = {**level, "rule": f"только API Java {level['level']}: новее `submit` отклонит (RUNNER_API_LEVEL)"}
        if (module_root / "pom.xml").is_file() or (module_root / "build.gradle").is_file() or (module_root / "build.gradle.kts").is_file():
            # a param_group becomes one @ParameterizedTest only where the tests have junit-jupiter-params
            params = junit_params_available(module_root, project)
            result["junit_params"] = {"available": params, "rule": (
                "группа param_group — один @ParameterizedTest(name = \"[{index}] {0}\"), строки литералами по display_order"
                if params else "junit-jupiter-params нет в зависимостях тестов: по методу @Test на каждый кейс группы, зависимость не добавлять")}
        if stage.startswith("tc-to-autotest:") and stage != REPAIR_GENERATOR and (held := from_mode_b("generated_delta", "occupied_paths")[0](frozen_baseline(root, attempt))):  # the paths ``submit`` refuses (the same frozen baseline)
            result["occupied_paths"] = occupied_field(held)
    return with_test_env(root, result)


def build_file_rows(project: Path, inventory: Mapping[str, Any], module_root: Path) -> list[dict[str, Any]]:
    """The build files of the module and its reactor parents as step inputs — only those of the frozen *inventory* whose bytes still match it."""
    from tools.discover_project import build_files
    from tools.existing_tests import held_bytes

    rows = {str(row["project_path"]): row for row in inventory["files"]}
    found = [(rows.get(path.relative_to(Path(project).resolve()).as_posix()), path) for path in build_files(module_root, project) if path.is_relative_to(Path(project).resolve())]  # a module root behind a link is no file of the project
    return [{"digest": row["content_digest"], "path": str(path), "bytes": len(raw), "basis": "файл сборки"}
            for row, path in found if row and (raw := held_bytes(project, row)) is not None]


MODES = ("stand", "shared-data", "import", "param-groups", "repair", "complement", "defect")  # one order for every step: a repeat reads the same files in the same order
REVIEW_MODES = tuple(mode for mode in MODES if mode != "repair")  # what a review of the plan may read: the repair of the autotests is a stage of its own, after the run
_STAND_STAGES = ("tc-generator:BATCH-", "tc-generator:rework-", "tc-reviewer:rework-", "tc-to-autotest:", "autotest-reviewer:")  # the steps whose read carries ``stand`` (compact_inputs), and the review of the cases


def _grouped(root: Path, attempt_id: str, family: str) -> bool:
    """A case of the step's document has a ``param_group``: the candidate of the journal for the review of the cases, the effective
    document for the automation and its review.  A document that cannot be read has no group: such a step does not pass without it anyway."""
    from tools import pilot_state

    try:
        if family == "tc-reviewer":
            from tools.orchestrate_test_case_revision import journal_assembly  # up the layers, inside the function: the candidate the view is built from

            document = journal_assembly(root, attempt_id)[0]
        else:
            effective = pilot_state.read_effective_canonical_if_present(root, attempt_id)
            document = effective["document"] if effective is not None else {}
        return any(case.get("param_group") for case in document.get("test_cases") or [])
    except (OSError, KeyError, TypeError, ValueError):
        return False


def step_modes(root: Path, stage: str, attempt_id: str | None = None, state: Mapping[str, Any] | None = None) -> tuple[str, ...]:
    """The inserts of rare modes a step reads (W3.2), in the order of ``MODES`` — the one source of prepare's ``read.role_files``, the budget of the
    step, the record of its size and the report: ``stand`` when the module tests against a stand (a batch with a baseline, the automation, its review
    and the review of the cases); ``shared-data`` for the generator and the review of the cases when the module's data are shared (``shared_data``);
    ``import`` for the generator and the review of the cases of a run with ``--cases``; ``defect`` for the marker, the generator and the review of the cases of a run with ``--defect``; ``repair`` for the two steps of the repair (``tc-to-autotest:repair``, ``autotest-reviewer:repair``); ``param-groups`` when the document
    of the review or of the automation has a parameter group — never for the generator (it decides on a group itself).  Everything is read from the
    run and does not change after the step: the report rebuilds the modes of a call made earlier.  *state*: the journal the caller holds (no second read)."""
    from tools.cases_import import cases_path
    from tools.pilot_state import derive_state

    root = Path(root)
    attempts = (state if state is not None else derive_state(root))["attempts"]
    attempt = attempts[-1] if attempts and attempt_id is None else next((row for row in attempts if row["attempt_id"] == attempt_id), None)
    if attempt is None:  # no attempt, or not the one asked for: no insert
        return ()
    family, found = stage.split(":", 1)[0], set()
    stands = stage.startswith(_STAND_STAGES) or stage == "tc-reviewer:canonical"
    if stands and not (stage.startswith("tc-generator:BATCH-") and not attempt.get("baseline_digest")):
        try:
            if stand_rules.module_stand(project_of(root), root, attempt) is not None:
                found.add("stand")
        except (OSError, KeyError, TypeError, ValueError):
            pass
    if family in ("tc-generator", "tc-reviewer") and stand_rules.shared_data(project_of(root), root, attempt):
        found.add("shared-data")
    if family in ("tc-generator", "tc-reviewer") and cases_path(root) is not None:
        found.add("import")
    if family in ("context-marker", "tc-generator", "tc-reviewer"):
        try:
            if (read_run(root)["manifest"].get("scan_request") or {}).get("defect"):
                found.add("defect")
        except (OSError, KeyError, TypeError, ValueError):
            pass
    if family == "tc-generator" and complement.of_run(root):
        found.add("complement")
    if family in ("tc-reviewer", "tc-to-autotest", "autotest-reviewer") and _grouped(root, str(attempt["attempt_id"]), family):
        found.add("param-groups")
    if stage in (REPAIR_GENERATOR, REPAIR_REVIEWER):  # the repair of the tests after a failed run: the rules of what it may change and of how it is judged
        found.add("repair")
    return tuple(mode for mode in MODES if mode in found)


def with_test_env(root: Path, found: dict[str, Any], *, write: bool = True, state: Any = None) -> dict[str, Any]:
    """*found* of a generator batch plus the ``adapter`` the run froze (when it froze one); *found* of an automation stage plus it, the build files of the module and the imports of the project's tests
    (``basis: файл сборки`` / ``окружение тестов``); the frozen baseline and inventory are read strictly — a bad receipt is a refusal."""
    from tools.existing_tests import env_view
    from tools.pilot_state import derive_state, frozen_baseline, frozen_inventory

    from tools.revision_selection import REWORK_REVIEW_STAGE, REWORK_STAGE

    batch = found["stage"].startswith("tc-generator:BATCH-")  # the stage that writes ``capability.adapter``
    rework = found["stage"] in (REWORK_STAGE, REWORK_REVIEW_STAGE)  # the rework of the cases and its review keep the stand's rule of the batches
    if not batch and not rework and not found["stage"].startswith(("tc-to-autotest:", "autotest-reviewer:")):
        return found
    project = project_of(root := Path(root).resolve())
    attempt = next(item for item in (state or derive_state(root))["attempts"] if item["attempt_id"] == found["attempt_id"])
    if rework:  # the stand only (its insert: ``step_modes`` by ``_STAND_STAGES``): nothing of the build
        stand = stand_rules.module_stand(project, root, attempt)
        return {**found, "stand": {**stand, "rule": stand_rules.STAND_CASES_RULE.format(name=stand["service_url_env"])}} if stand else found
    if batch and not attempt.get("baseline_digest"):
        return found
    baseline = frozen_baseline(root, attempt)  # strict: a receipt that is not the frozen one is a refusal
    stand = stand_rules.module_stand(project, root, attempt)
    rule = "" if stand is None else (stand_rules.STAND_CASES_RULE if batch else stand_rules.STAND_TESTS_RULE + ("; классов приложения нет на пути тестов модуля" if stand["tests_only"] else "")).format(name=stand["service_url_env"])
    found = {**found, "stand": {**stand, "rule": rule}} if stand else found  # the level and the name of the address, not its value
    if batch:  # a cases-only baseline freezes no adapter: nothing to tell
        return {**found, "adapter": {"id": baseline["adapter_id"], "rule": "`capability.adapter` — этот id"}} if baseline.get("adapter_id") else found
    inventory = frozen_inventory(project, root, baseline["inventory_digest"])
    module = str(attempt.get("module") or ".")
    files = build_file_rows(project, inventory, project.joinpath(*module.split("/")))
    data = env_view(project, inventory, ["# Окружение тестов проекта", f"- модуль: {module}; test_root: {baseline.get('test_root')}; адаптер: {baseline['adapter_id']}"], module=module)
    if data:  # written like the map of existing tests: by the code, again when its bytes differ
        target = root / "review-views" / (hashlib.sha256(data).hexdigest() + ".test-env.md")
        _write_view(project, root, target, data, write)
        files.append({"digest": "sha256:" + hashlib.sha256(data).hexdigest(), "path": str(target), "bytes": len(data), "basis": "окружение тестов"})
    return {**found, "adapter": {"id": baseline["adapter_id"], "rule": "адаптер запуска модуля (справка)"}, "files": [*found["files"], *files]}


def occupied_field(paths: list[str], limit: int = 4096) -> dict[str, Any]:  # printed within ``limit`` bytes: the rest is counted, the guard is the refusal of ``submit``
    size, shown = 360, 0  # the keys, the count and the rule
    while shown < len(paths) and (size := size + len(paths[shown].encode("utf-8")) + 4) <= limit:
        shown += 1
    return {"paths": paths[:shown], **({"more": f"и ещё {len(paths) - shown}"} if shown < len(paths) else {}), "rule": "эти пути заняты файлами проекта: новый файл называй иначе; `submit` откажет на занятый путь, в том числе отличающийся только регистром букв"}


def over_budget_human(role: str | None, project: Path | None = None, language: str | None = None) -> str | None:
    """The phrase for the tester of ``STEP_OVER_BUDGET``: the row of the role in ``tools.fixes`` (the input of a review and of the autotest steps grows with the
    requirements of a run — fewer requirements, and how many comes from the budget of the project and, with autotests, the language of the run; of the marker and the
    generator with the code — a narrower context)."""
    from tools.build_context import review_cap  # build_context reads this module at call time: a cycle at the top
    from tools.fixes import human_for  # the table of phrases is read only when a step is over the budget

    said = human_for(OVER_BUDGET, str(role))
    if said is None or "{cap}" not in said:
        return said
    return said.replace("{cap}", str(review_cap(project, role in AUTOTEST_ROLES, language)))


def recorded_step(root: Path, stage: str) -> dict[str, Any] | None:
    """The last measurement of *stage* in ``step-sizes.jsonl`` — the one the request fixed (``bytes`` with the role, ``role_bytes``, and the ``window_bytes`` the run froze, where the row has
    them); None where there is none.  One small read of the record, no journal."""
    from tools.json_cli import jsonl_rows  # as in ``output_sizes``: read where the record is asked for

    rows = [row for row in jsonl_rows(Path(root) / RECORD) if isinstance(row, dict) and row.get("step") == stage and isinstance(row.get("bytes"), int) and isinstance(row.get("role_bytes"), int)]
    return rows[-1] if rows else None


def window_covers(stage: str) -> bool:
    """Whether the stop of the window covers the stage: the first review of the cases and each review of the autotests.  The review of the rework (``tc-reviewer:rework-1``) sees the
    reworked cases only and is not covered; the marker, the generators and the automation write an answer nobody knows before the step."""
    role, _, name = stage.partition(":")
    return (role == "tc-reviewer" and name == "canonical") or (role == "autotest-reviewer" and name != "repair")


def read_inputs(run_root: Path, stage: str, state: Mapping[str, Any]) -> dict[str, Any]:
    """The files and bindings ``prepare`` lists for the published request of *stage* (``request_files``), for a command that only reads: no view or map is written, the journal
    the caller holds is not read again.  The bytes it gives are those of ``prepare``."""
    root = Path(run_root).resolve()
    return with_test_env(root, stage_inputs(root, stage, write_views=False, state=state), write=False, state=state)


def run_language(root: Path, state: Mapping[str, Any]) -> str | None:
    """The language of the autotests of a run: the adapter its baseline froze (``pytest:`` — python, any other — java); None where it cannot be read.  Asked only where a number for
    the human needs it (a step over the budget): the baseline is not read for a step that fits."""
    from tools.run_journal import frozen_baseline  # the baseline is read only where this is asked

    try:
        return "python" if str(frozen_baseline(root, state["attempts"][-1]).get("adapter_id") or "").startswith("pytest:") else "java"
    except (OSError, KeyError, IndexError, TypeError, ValueError):
        return None


def window_refusal(project: Path, limits: Mapping[str, Any] | None, role: str, step_bytes: int, role_bytes: int) -> str | None:
    """``STEP_OVER_WINDOW`` of a review: the input of the step with its role (*step_bytes*, *role_bytes* of them the role's) and the answer it is expected to write
    (``REVIEW_ANSWER_BYTES``) are over the share of the window the generator's batches keep to (``batch_assembly.WINDOW_SHARE``); the message, or None.  A window of 0 switches
    the stop off, as it does the split of the batches; a step whose answer is not known before it (the marker, the generator, the automation) is never stopped."""
    from tools.batch_assembly import WINDOW_SHARE  # the share of the window the generator's batches keep to: batch_assembly imports this module

    window, answer = step_window(project, limits), REVIEW_ANSWER_BYTES.get(role)
    if not window or answer is None:
        return None
    total = step_bytes + answer
    if total <= int(window * WINDOW_SHARE):
        return None
    return (f"STEP_OVER_WINDOW: вход ревью {step_bytes - role_bytes} Б + роль {role_bytes} Б + ожидаемый ответ {answer} Б = {total} Б больше {round(WINDOW_SHARE * 100)} % окна модели "
            f"({window} Б, limits.step_window_bytes): такой шаг модель не вместит")


def session_crossed(rows: Sequence[tuple[str, str | None, int]], limit: int) -> int | None:
    """The sum of the session of the last answered step, when that step took it over a multiple of *limit*; else None.  *rows*: ``(stage, label of the session, input bytes)``
    of the answered steps in the order of the journal; a step with no label of its own (None) is no one's session, and the package keeps silent."""
    if not rows or limit <= 0 or rows[-1][1] is None:
        return None
    label, last = rows[-1][1], rows[-1][2]
    total = sum(size for _stage, name, size in rows if name == label)
    return total if total // limit > (total - last) // limit else None


def measure(project: Path, files: Iterable[Path], role: str | None = None, *, tokens_per_byte: float = TOKENS_PER_BYTE,
            budget: int | None = None, extra_bytes: int = 0, modes: tuple[str, ...] = (),
            language_of: Callable[[], str | None] | None = None, limits: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``extra_bytes``: what a step reads beyond the listed files — bindings inside a carrier, the map of existing
    project tests before its file is written; ``modes``: the inserts of the step's rare modes (``step_modes``), part of the role it reads;
    ``language_of``: the language of the run's autotests, asked only for the number of the hint of an autotest step that does not fit."""
    paths = [Path(path) for path in files]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise ValueError(f"files are missing: {missing[:5]}")
    input_bytes = sum(path.stat().st_size for path in paths) + extra_bytes
    instructions = role_files(role, modes) if role else []
    role_bytes = sum(path.stat().st_size for path in instructions)
    total = input_bytes + role_bytes
    limits = live_limits(project) if limits is None and budget is None else limits  # one read of the .skillsrc for the budget and the number of the hint
    budget_bytes = step_budget(project, limits) if budget is None else budget
    fits = total <= budget_bytes
    hint = None if fits else (f"вход шага {total} Б больше бюджета {budget_bytes} Б: сузьте контекст — --target <путь> модуля, "
                              "paths/include модуля в .skillsrc, файлы, которые модели не нужны, — в .skillsrc paths.exclude (только контекст; опись их держит) "
                              "или меньше файлов шага; бюджет — .skillsrc limits.step_input_bytes")
    if not fits and role in FEWER_REQUIREMENT_ROLES:  # the input of these steps grows with the requirements of a run, not with the code: the advice is the number of them, from the budget
        from tools.build_context import review_cap  # a cycle at the top, as in over_budget_human

        language = language_of() if language_of is not None and role in AUTOTEST_ROLES else None
        hint = (f"вход шага {total} Б больше бюджета {budget_bytes} Б: в следующий раз меньше требований за прогон (не больше {review_cap(project, role in AUTOTEST_ROLES, language, budget=budget_bytes, limits=limits)}) — "
                "документ по разделам (--docs путь#раздел); бюджет — .skillsrc limits.step_input_bytes")
    return {"bytes": total, "input_bytes": input_bytes, "role_bytes": role_bytes, "role": role, "files": len(paths),
            "tokens_est": round(total * tokens_per_byte), "tokens_per_byte": tokens_per_byte, "budget_bytes": budget_bytes,
            "fits": fits, "warning": None if fits else OVER_BUDGET, "hint": hint}


_NAMED = re.compile(r"SREQ-[A-Za-z0-9_.:-]*[A-Za-z0-9]")  # a requirement a line of «код» of the markup names


def own_bytes(run_root: Path, stage: str, found: Mapping[str, Any], total: int, state: Any = None) -> dict[str, int]:
    """The shadow count of a generator batch (R&D-35, variant 0): ``{own_bytes}`` — the bytes of its input had it read the requirements of the other
    batches by a line each (number, order, 80 characters of the title), none of their documents and no line of «код» that names only them.  A count: the input is not
    changed.  ``found`` — ``stage_inputs`` of the step, ``total`` — its measured bytes, ``state`` — the journal the caller holds.  ``{}`` for any other step, and where it cannot be counted."""
    if not stage.startswith("tc-generator:BATCH-"):
        return {}
    from tools.pilot_state import derive_state, generator_input

    try:
        root = Path(run_root).resolve()
        project, state = project_of(root), state or derive_state(root)
        batches = {f"tc-generator:{row['batch_id']}": set(row["owned_source_requirement_ids"])
                   for row in generator_input(project, root, state, str(state["attempts"][-1]["attempt_id"]), "plan")["batches"]}
        own, every = batches[stage], set().union(*batches.values())
        marker = next(value for row in found["files"] if (path := Path(row["path"])).parent.parent == root / "model-stage-artifacts"
                      and (value := json.loads(path.read_bytes())).get("stage") == "context-marker")["artifacts"]
        rows = marker["analytics_documentation"]["requirements"]
        foreign = [row for row in rows if row["source_requirement_id"] not in own]
        gone = [line for line in (marker.get("source_code_and_diff") or {}).get("sources") or [] if (named := every & set(_NAMED.findall(str(line)))) and not named & own]
        kept = [{"source_requirement_id": row["source_requirement_id"], "display_order": row["display_order"], "title": str(row["text"]).partition(chr(10))[0][:80]} for row in foreign]
        saved = sum(map(len, map(_compact, [*foreign, *gone]))) - sum(map(len, map(_compact, kept)))
        cited: dict[str, set[str]] = {}  # document → the requirements whose provenance names it
        for row in rows:
            for line in row["provenance"]:
                cited.setdefault(mark_place(line)[0], set()).add(row["source_requirement_id"])
        others = {document for document, named in cited.items() if not named & own}  # only requirements of other batches come from it; one no provenance names stays
        documents = {path.resolve() for path in _requirement_files(project, root)} if others else set()
        for path, size in {Path(row["path"]).resolve(): row["bytes"] for row in found["files"]}.items():
            if path in documents and path.is_relative_to(project) and path.relative_to(project).as_posix() in others:
                saved += size
    except (AttributeError, KeyError, OSError, StopIteration, TypeError, ValueError):  # a count never costs the measurement
        return {}
    return {"own_bytes": total - max(saved, 0)}


def own_bytes_line(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The line of report.md under the table of the input sizes (the user's words, 05.12): what the generator batches read of the requirements of the
    other batches, each batch by its last count; none without a counted batch."""
    counted = {row["step"]: row for row in rows if row.get("own_bytes") is not None and row.get("bytes")}
    total = sum(row["bytes"] for row in counted.values())
    if not total:
        return []
    others = total - sum(row["own_bytes"] for row in counted.values())
    return [f"Пачки генератора прочли {round(total / 1024)} КБ входа, из них {round(others / 1024)} КБ ({round(100 * others / total)} %) — про требования "
            "других пачек. Это замер: вход пачек не менялся.", ""]


def read_sizes(files: Iterable[Path], role: str, modes: tuple[str, ...] = ()) -> dict[str, int]:
    """What a step reads, a file a row: a short name made of the path (no path in the record) and its bytes — a session reads the same file once (``next_step.first_reads``)."""
    return {hashlib.sha256(Path(path).as_posix().encode("utf-8")).hexdigest()[:12]: Path(path).stat().st_size for path in (*files, *role_files(role, modes))}


def record(project: Path, run_id: str, step: str, report: dict[str, Any]) -> str:
    """Append one measurement to ``<run>/step-sizes.jsonl`` (only the step, sizes and the code), under the lock of the run."""
    from tools import run_lock
    from tools.confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes

    project = Path(project).resolve()
    try:
        root = project / ".pilot-runs" / run_name(run_id)
    except OutputRefused as error:
        raise ValueError(f"unknown run: {run_id}") from error
    if not (root / "run-manifest.json").is_file():
        raise ValueError(f"unknown run: {run_id}")
    row = {key: report[key] for key in ("bytes", "input_bytes", "role_bytes", "role", "files", "tokens_est", "budget_bytes",
                                        "fits", "warning")}
    row.update(step=step, at=utc_now_z(), **{key: report[key] for key in ("own_bytes", "window_bytes", "read") if key in report})  # the window the run froze: the stop of a review reads it back
    path = root / RECORD
    line = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n"
    with run_lock.for_one_read(project, root.resolve()):  # the command step_size holds no run: it waits for the one that writes it, as any command
        atomic_write_confined_bytes_at_root(project, root, path, (read_confined_bytes(project, root, path) or b"") + line)
    return str(path)


@one_closure  # the journal whole at its first read and again on leaving — before the answer and the line of the run — not on every read
def _measured(args: Any) -> dict[str, Any]:
    """The report of the size of the step the command names: its files and, with a run, what the journal binds (the views of the step and the
    list of reading are written on the way, as the step reads them); the line of the measurement is the caller's."""
    project = Path(args.project).resolve()
    files = [input_file(item, project, base=project) for item in args.files]  # inside the project, checked before it is measured
    requested, held = None, 0
    stage_role = args.stage.split(":", 1)[0] if args.stage else None
    if args.stage and stage_role not in _STAGE_ROLES and stage_role not in _REQUEST_STAGES:
        raise ValueError(f"unknown --stage: {args.stage}")
    if args.run:
        run_name(args.run)  # a run id, not a path: before a path is built from it, to read a journal or to write a measurement
        if not args.stage and not files:
            raise ValueError("--run needs --stage or --files")
        if stage_role in _REQUEST_STAGES:
            requested = request_files(project / ".pilot-runs" / args.run, args.stage)
            files += [Path(row["path"]) for row in requested["files"]]
        elif args.stage:
            found, held = journal_inputs(project, args.run, args.stage, args.batch)
            files += found
    role = args.role or stage_role
    budget = args.budget_bytes
    if budget is None and args.run:  # the budget of the .skillsrc the run froze
        from tools.pilot_state import derive_state

        run_root = project / ".pilot-runs" / args.run
        state = derive_state(run_root)
        if state["attempts"]:
            budget = step_budget(project, run_limits(project, run_root, state, str(state["attempts"][-1]["attempt_id"]))[0])
    modes = step_modes(project / ".pilot-runs" / args.run, args.stage) if args.run and args.stage and role == stage_role else ()
    report = measure(project, list(dict.fromkeys(files)), role, tokens_per_byte=args.tokens_per_byte, budget=budget,
                     extra_bytes=(sum(row["bytes"] for row in requested["bindings"]) if requested else 0) + held, modes=modes)
    if requested is not None:
        report.update(files_summary=compact_inputs(project / ".pilot-runs" / args.run, args.stage, requested)["files_summary"],
                      input_bindings=requested["bindings"], unresolved=requested["unresolved"], size_complete=not requested["unresolved"],
                      input_warning=INPUT_UNRESOLVED if requested["unresolved"] else None)
        report.update({key: requested[key] for key in ("java_level", "junit_params") if key in requested})
    return report


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = JsonArgumentParser(description="Size of one model step's input against the step budget.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--files", nargs="+", default=[])
    parser.add_argument("--run")
    parser.add_argument("--stage", help="context-marker (or context-marker:baseline), context-marker:requirements, tc-generator:<batch>, tc-to-autotest:rN, autotest-reviewer:rN")
    parser.add_argument("--batch", type=int)
    parser.add_argument("--role")
    parser.add_argument("--step", help="the step name recorded in the run (default: --stage, else --role)")
    parser.add_argument("--tokens-per-byte", type=float, default=TOKENS_PER_BYTE)
    parser.add_argument("--budget-bytes", type=int)
    args = parser.parse_args(argv)
    if args.stage == "context-marker:baseline":  # the name of the stage of the request; the journal and the report know the step as context-marker
        args.stage = "context-marker"
    try:
        report = _measured(args)
        report["recorded"] = False
        if args.run:
            stage = args.stage and (f"{args.stage}:batch-{args.batch:03d}" if args.batch is not None else args.stage)
            report["recorded"] = record(Path(args.project).resolve(), args.run, args.step or stage or report["role"] or "step", report)
    except (OSError, ValueError, KeyError) as error:
        print(json.dumps(cli_error(error, fix="--project и --run — проект и id прогона (их создаёт scan); --stage — стадия прогона из списка в сообщении; "
                                   "журнал прогона: `python -m tools.run_pipeline status --project <проект> --run <run_id>`"), ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    from tools import call_trace

    raise SystemExit(call_trace.run("step_size", main))  # TRASSA_TRACE=1: the line of this command in the trace of its run
