"""Build a 5.0.0 context-marker envelope from authorized docs and source handles."""

from __future__ import annotations

import bisect
import contextlib
import difflib
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from tools import doc_pictures
from tools.command_text import HostStop, printed_or
from tools.doc_sections import is_answers_file
from tools.json_cli import JsonArgumentParser, emit_error
from tools.named_docs import DOCS_MAX_FILE as _DOCS_MAX_FILE, DOCS_MAX_TOTAL as _DOCS_MAX_TOTAL, OPENSPEC_PATH, expand_docs, scan_skill_pack_root, task_doc_cause, task_doc_fix
from tools.openspec_headings import KEPT, LEGACY_0_11, UNCLOSED, UNREAD, block_end, dropped_names, kept_line, left_out, renames, shown_heading, unread_line
from tools.openspec_headings import headings as read_headings
from tools.openspec_scope import SCOPE_HEADS, SHOWN, dropped_line, gone_line
from tools.openspec_scope import lines as scope_lines
from tools.schema_validation import diagnostic, schema_diagnostics
from tools.stack_catalog import inside_unlinked
from tools.step_limits import AUTOTEST_ROLES, FEWER_REQUIREMENT_ROLES, OVER_BUDGET, TOKENS_PER_BYTE

_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA = _ROOT / "schemas" / "context-marker-output.schema.json"

REQ_ID_RE = re.compile(r"\b(?:REQ|AC|US|FR|BR|TR|ТР|ПС)[-_]\d+\b", re.I)
HEADING_RE = re.compile(r"^(?:#{1,6}\s+[^\n]+|(?:[-*]\s+)?(?:REQ|AC|US|FR|BR|TR|ТР|ПС)[-_]\d+\b[^\n]*)", re.M | re.I)
API_PATH_RE = re.compile(r"""['"](/api/[^'"]+)['"]""")
FLASK_ROUTE_RE = re.compile(
    r"""@(?:app|router|bp|api)\.(?:get|post|put|patch|delete|route)\(\s*['"]([^'"]+)['"]""",
    re.I,
)


def _norm(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip().strip(".:")


def _compare_key(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value or "")).strip()


_BUILTIN_ID = r"(?:REQ|AC|US|FR|BR|TR|ТР|ПС)[-_]\d+\b"


_FLAGS_BEFORE = re.compile(r"\(\?([aimsux]{1,6})\)")


def compile_id_pattern(pattern: str | None) -> re.Pattern[str] | None:
    """The project's explicit requirement ID (``.skillsrc`` ``requirements.id_pattern``), or None.

    The pattern marks an ID at the start of a line, exactly like the built-in ``REQ-``/``AC-`` IDs;
    a pattern that does not compile or matches the empty string is rejected.  The flags before it (``(?i)…``) are made its own (``(?i:…)``): the pattern stands inside others.
    """
    if pattern is None:
        return None
    if not isinstance(pattern, str) or not pattern or len(pattern) > 200:
        raise ValueError("requirements.id_pattern must be a non-empty string of at most 200 characters")
    try:
        compiled = re.compile(pattern)
        if flags := _FLAGS_BEFORE.match(pattern):
            compiled = re.compile(f"(?{flags[1]}:{pattern[flags.end():]}" + ("\n)" if "x" in flags[1] else ")"))  # in the verbose form a comment goes to the end of its line
    except re.error as error:
        raise ValueError(f"requirements.id_pattern does not compile: {error}") from error
    if compiled.fullmatch("") is not None or compiled.match("") is not None:
        raise ValueError("requirements.id_pattern must not match the empty string")
    return compiled


def _heading_regex(id_re: re.Pattern[str] | None) -> re.Pattern[str]:
    if id_re is None:
        return HEADING_RE
    return re.compile(r"^(?:#{1,6}\s+[^\n]+|(?:[-*]\s+)?(?:" + _BUILTIN_ID + r"|(?-i:" + id_re.pattern + r"))[^\n]*)", re.M | re.I)


def refuse_id_pattern(settings: Mapping[str, Any]) -> None:
    """``requirements.id_pattern`` of the *settings* just read from ``.skillsrc`` is tried before a run is made, as the split of the documents and the groups of the plan will use it: ``.skillsrc`` cannot be put right in the middle of a run."""
    from tools.skillsrc_manifest import SkillsrcError  # the refusal of the file, as its other keys are refused

    pattern = _id_pattern(settings)
    try:
        _heading_regex(compile_id_pattern(pattern))
        return
    except (re.error, ValueError) as error:
        cause = error if isinstance(error, re.error) else error.__cause__
        at = f", символ {cause.pos + 1}" if isinstance(cause, re.error) and cause.pos is not None else ""
        why = f"не читается как регулярное выражение{at}" if cause is not None else "подходит к пустой строке"
    words = f"requirements.id_pattern {why}"
    raise SkillsrcError("schema_invalid", f".skillsrc: {words}", [{"path": "/requirements/id_pattern", "message": words}],
                        fix="исправьте шаблон в .skillsrc (пример: \"TREB-\\\\d+\") или уберите ключ requirements.id_pattern, затем повторите команду")


def extract_inventory(analytics: str, id_pattern: str | re.Pattern[str] | None = None) -> list[dict[str, Any]]:
    """Partition authorized requirement prose without dropping unlabelled content.

    Semantic classification belongs to context-marker/reviewer, not heading heuristics.  With ``id_pattern``
    (``.skillsrc`` ``requirements.id_pattern``) a line starting with the project's ID opens a requirement
    section like a built-in ``REQ-`` ID does; without it the split is the built-in one.
    """
    text = analytics or ""
    if not text.strip():
        return []
    id_re = id_pattern if isinstance(id_pattern, re.Pattern) else compile_id_pattern(id_pattern)
    found: list[dict[str, Any]] = []
    boundaries = sorted({0, len(text), *(match.start() for match in _heading_regex(id_re).finditer(text))})
    for start, stop in zip(boundaries, boundaries[1:]):
        section = text[start:stop].strip()
        if section:
            title = _norm(section.splitlines()[0].lstrip("# "))
            requirement = REQ_ID_RE.match(title) or (id_re is not None and id_re.match(title))
            found.append({"kind": "requirement" if requirement else "flow", "title": title, "text": section})
    return found


_LABEL = re.compile(r"^ {0,3}(?:[-*]\s+)?(?:([^\W\d_]{1,4}[-_]\d{1,5}(?:\.\d{1,3}){0,2})[.):]?|([^\W\d_]{1,3}\d{1,3})[.):]|(\d{1,3}(?:\.\d{1,3}){1,3})\.?)(?=[ \t])", re.M)  # FR-01 REQ-1001 BR-3.1 FR-12.4. ТР-3: · D01. U12) FR3: · 1.2.3. 2.10; not a heading, not «1.», not a date
# what ``_LABEL`` does not read: a label of capital letters in the first cell of a table row, in bold, in a quote or before a no-break space (``marked_labels``)
_MARKED = re.compile(r"^ {0,3}(?:>[ \t]?)?(?:(?:[-*+]|\d{1,3}[.)])[ \t]+)?(?:\|[ \t]*)?(?:\*\*|__)?([^\W\d_]{1,4}[-_]?\d{1,5}(?:\.\d{1,3}){0,2})[.):]?(?:\*\*|__)?[.):]?(?=[ \t\xa0|]|$)", re.M)
LABELS_MIN = 8
BLOAT_MIN_ROWS = -(-LABELS_MIN * 6 // 5)  # a marker is bloated at 1.2 times the numbers, and documents with fewer than LABELS_MIN numbers have none to count: under this many rows the question is not asked


def document_labels(text: str) -> list[str]:
    """The labels (numbers of statements) at the start of the lines of a plain document, in the order of its lines."""
    return [match.group(1) or match.group(2) or match.group(3) for match in _LABEL.finditer(text)]


_NAME = re.compile(r"[^\W\d_]+")


def counted_labels(text: str) -> list[tuple[int, str]]:
    """``(line, label)`` of the labels that stand for requirements.  A label that another label of the document continues (``1.1`` before ``1.1.1``) is the
    number of a section; a letter prefix and a hyphen with one distinct label in the document (``UTF-8``, ``SHA-256``) is a name, not a numbering (``G01.`` is one)."""
    ends = [match.start() for match in re.finditer("\n", text)]
    found = [(bisect.bisect_left(ends, match.start()) + 1, match.group(1) or match.group(2) or match.group(3)) for match in _LABEL.finditer(text)]
    distinct = {label for _line, label in found}
    parents = {".".join(parts[:cut]) for label in distinct for parts in [label.split(".")] for cut in range(1, len(parts))}
    names = Counter(match.group() for label in distinct if (match := _NAME.match(label)))
    return [(line, label) for line, label in found if label not in parents and not ((match := _NAME.match(label)) and names[match.group()] == 1 and label[len(match.group())] in "-_")]


def label_counts(documents: Mapping[str, str], project: Path) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """``(plain, with the marked)``, each path → the distinct labels of a plain document (OpenSpec paths are no case), ``{}`` where they are fewer than LABELS_MIN; both ``{}`` for a project
    with ``requirements.id_pattern``.  The refusal of a marker counts the first — a table of error codes looks like labels — a warning the second, with those of ``marked_labels``: of
    the series of letters of the plain numbers only (error codes and versions have their own), all of them where the plain numbers have no letters; a plain number of another document is a reference."""
    plain, every = _label_rows(documents, project)
    return _enough(plain), _enough(every)


def label_places(documents: Mapping[str, str], project: Path) -> dict[str, list[tuple[int, str]]]:
    """``(line, label)`` of the labels the second count of ``label_counts`` counts, by path."""
    found = _label_rows(documents, project)[1]
    return {path: found[path] for path in _enough(found)}


def _label_rows(documents: Mapping[str, str], project: Path) -> tuple[dict[str, list[tuple[int, str]]], dict[str, list[tuple[int, str]]]]:
    if _project_id_pattern(project) is not None:
        return {}, {}
    texts = _plain_documents(documents)
    plain = {path: counted_labels(text) for path, text in texts.items()}
    known = {label for found in plain.values() for _line, label in found}
    letters = {match.group() for label in known if (match := _NAME.match(label))}
    every = {path: sorted([*plain[path], *((line, label) for line, label in marked_labels(text) if label not in known and (not letters or _NAME.match(label).group() in letters))])
             for path, text in texts.items()}
    return plain, every


def _enough(found: Mapping[str, list[tuple[int, str]]]) -> dict[str, list[str]]:
    """path → the distinct labels of ``(line, label)``; ``{}`` where all the documents together have fewer than LABELS_MIN."""
    rows = {path: list(dict.fromkeys(label for _line, label in labels)) for path, labels in found.items() if labels}
    return rows if sum(map(len, rows.values())) >= LABELS_MIN else {}


def document_label_counts(documents: dict[str, str], project: Path) -> dict[str, list[str]]:
    """The plain counts of ``label_counts``."""
    return label_counts(documents, project)[0]


def label_refusal(requirements: int, found: dict[str, list[str]]) -> str | None:
    """Why an answer of ``requirements`` rows cannot stand for documents with so many labels: fewer than half as many requirements — the sections of the document were taken for them.
    Only paths, labels and numbers are said."""
    total = sum(len(labels) for labels in found.values())
    if not found or requirements * 2 >= total:
        return None
    where = ", ".join(f"{path}: {len(labels)} ({', '.join(labels[:4])}…)" for path, labels in sorted(found.items()))
    return (f"в документе меток {total} ({where[:300]}), в ответе требований {requirements} — меньше половины; fix: требование — каждое утверждение со своим номером "
            "или меткой, в порядке строк документа (роль разметки, шаг 2), заголовки разделов не требования; если эти метки — не номера требований (нумерованный "
            "список, приложение), проверку снимает человек: requirements.id_pattern в .skillsrc, затем новый scan")


def label_warning(requirements: int, found: dict[str, list[str]], missing: str = "") -> str | None:
    """The warning for fewer requirements than labels (not fewer than half: that is the refusal), or for a number no requirement stands for (*missing*:
    ``requirement_lines.missing_said``: as many requirements as numbers hide one where another is split) — paths and numbers only."""
    total = sum(len(labels) for labels in found.values())
    if not found or requirements >= total and not missing:
        return None
    return f"ВНИМАНИЕ: в документе {', '.join(sorted(found))[:300]} номеров {total}, требований в разметке {requirements}{': ' + missing if missing else ''} — сверьте, что ни одно требование не пропущено и не склеено"


# Measures of the live runs of 16–17.11 (view of the review, B per number of the document; control errors caught of 3); the document of 128 numbers (967 883 B, no review came)
# is a test (``test_c5_size``: the plan says the review will not fit the window):
#   w3-big 967 883 / 128 = 7 562 (no review) · w3-sec 324 685 / 39 = 8 325 (1) · w3-mm 190 851 / 35 = 5 453 (3) · w1-pq1 228 079 / 26 = 8 772 (3) · w1-rw 246 574 / 34 = 7 252 (3)
#   pq1-v06a 252 197 / 33 = 7 642 (2) · pq1-v06a-after 191 442 / 27 = 7 090 (2) · w2-upd 187 557 / 44 = 4 263 (2) · w2-micro 148 674 / 24 = 6 195 (3) · w2-osb 114 751 / 16 = 7 172 (3)
#   input of the autotest review per number: pq1 16 497 · rw 10 442 · micro 10 000 · osb 11 155 · pq1-v06a 12 366 · w3-big (computed) 10 514
REVIEW_PER_NUMBER = 8_000  # B of the review view per number: up to 8.8 KB on the live runs (w3-sec 8.3); the hard bound, so 8 000 and not the mean of 6.5 KB
AUTOTEST_PER_NUMBER = 13_000  # B of the input of the autotest review per number: 10.0–16.5 KB on the live runs; with it w3-sec (39 × 13 000) is over the step, pq1/rw/micro/osb are not
AUTOTEST_CAMPAIGN_PER_NUMBER = {"java": 23_000, "python": 8_000}  # B of the input of the autotest review per number on the campaign of 09.12 (Java up to 22.7 KB, Python 4.2 KB per case): a warning only, beside the stop above
AUTOTEST_CAMPAIGN_ADVICE = "меньше требований за прогон (не больше {cap}): документ по разделам (`--docs путь#раздел`) или требования по файлам, прогоны по очереди"
IMPORT_PER_CASE = 4_500  # B of the review view per case of an imported CSV: w2-upd 187 557 / 44 cases = 4 263 (the case is the human's, not a numbered statement of 8 KB)


NOT_DIVISIBLE = "по заголовкам документ разделить нечем"
NOT_DIVISIBLE_ADVICE = (NOT_DIVISIBLE + "; можно разделить требования по файлам (не больше {cap} на файл, `--docs` — файл на прогон, прогоны по очереди) "
                        "или сузить документ")
AS_IS = " — прогон идёт как есть"  # the end of that advice where the run goes on (the review fits the window); where it will not, the head says the run stops


def _question_per_number(language: str | None) -> int:
    """B of the input of the review of the autotests per requirement that the question of the plan is asked by: the one of the step budget (``AUTOTEST_PER_NUMBER``) for Java and any language
    but Python, the measure of its own campaign for Python.  The campaign's maximum for Java (23 000) is only the warning of the level below: it is no ground to stop a person."""
    return AUTOTEST_CAMPAIGN_PER_NUMBER["python"] if str(language).lower() == "python" else AUTOTEST_PER_NUMBER


def _window_room(window: int, role: str) -> int | None:
    """What the input of the review of *role* may take of a *window*: the share the stop of ``prepare`` keeps to, less the texts of the role and the answer the review is expected to write;
    None where the window is 0 (no stop, no limit)."""
    from tools.step_limits import WINDOW_SHARE, REVIEW_MODES, REVIEW_ANSWER_BYTES, role_files  # at the call: a test replaces the limits there

    return int(window * WINDOW_SHARE) - sum(item.stat().st_size for item in role_files(role, REVIEW_MODES)) - REVIEW_ANSWER_BYTES[role] if window else None


def review_cap(project: Path | None, automation: bool = False, language: str | None = None, *, budget: int | None = None, limits: Mapping[str, Any] | None = None) -> int:
    """How many requirements one run may name so that the review of its set fits the step budget and the window of the model — the one place the advices, the runs by sections and the
    sentences for the tester take their number from (the budget of the project less the texts of the role, over the bytes per requirement; the share of the window the stop of ``prepare``
    keeps to less the role and the expected answer, over the measure of the question of the plan, unless the window is 0); with autotests the lower of the review of the cases and of
    the autotests, and of the measure of the campaign of the language.  ``project`` None: the default budget and window.  *limits*: the ``.skillsrc`` limits the caller has read."""
    from tools.step_limits import DEFAULT_BUDGET, DEFAULT_WINDOW, REVIEW_MODES, live_limits, role_files, step_budget, step_window  # at the call: a test replaces the limits there

    limits = (live_limits(project) if project is not None else {}) if limits is None else limits  # one read of the .skillsrc for the budget and the window
    budget = budget if budget is not None else DEFAULT_BUDGET if project is None else step_budget(project, limits)
    window = DEFAULT_WINDOW if project is None else step_window(project, limits)

    def room(role: str) -> int:
        return budget - sum(item.stat().st_size for item in role_files(role, REVIEW_MODES))

    caps = [room("tc-reviewer") // REVIEW_PER_NUMBER]
    if automation:
        campaign = AUTOTEST_CAMPAIGN_PER_NUMBER.get(str(language).lower(), AUTOTEST_CAMPAIGN_PER_NUMBER["java"])
        caps += [room("autotest-reviewer") // AUTOTEST_PER_NUMBER, room("autotest-reviewer") // campaign]
    if (held := _window_room(window, "tc-reviewer")) is not None:
        caps.append(held // REVIEW_PER_NUMBER)
        if automation:
            caps.append(_window_room(window, "autotest-reviewer") // _question_per_number(language))
    return max(1, min(caps))


def _window_estimate(project: Path, total: int, automation: bool, language: str | None, per_number: int = REVIEW_PER_NUMBER, limits: Mapping[str, Any] | None = None) -> tuple[int, int, str] | None:
    """The third state of the plan: ``(estimated bytes, limit, what is written by then)`` of the first review whose estimated input, role and expected answer are over the share of the window
    the stop of ``prepare`` keeps to (``step_size.window_refusal``); None where all fit, or the project froze a window of 0.  The input is *total* numbers of *per_number* bytes (the review of
    the cases), and with autotests of the measure of the question (``_question_per_number``: the review of the autotests) — in the text and in the comparison alike.  An estimate is no
    proof: the plan does not stop, it asks the human."""
    from tools.step_limits import WINDOW_SHARE, REVIEW_MODES, REVIEW_ANSWER_BYTES, role_files, step_window  # at the call: a test replaces the limits there

    window = step_window(project, limits)
    if not window:
        return None
    limit = int(window * WINDOW_SHARE)
    reviews = [("tc-reviewer", total * per_number, "кейсы")]
    if automation:
        reviews.append(("autotest-reviewer", total * _question_per_number(language), "автотесты"))
    for role, size, written in reviews:
        size += sum(item.stat().st_size for item in role_files(role, REVIEW_MODES)) + REVIEW_ANSWER_BYTES[role]
        if size > limit:
            return size, limit, written
    return None


OPENSPEC_ADVICE = "назовите меньше областей: --docs openspec/specs/<область> по одной-две на прогон (прогоны по очереди одним запросом; где мы и сборка — tools.assemble_sections)"
CHANGE_ADVICE = "изменение берётся целиком; если ревью не поместится, автор делит его на два изменения"  # the spec.md of an area holds the text before the change


def even_runs(leaves: Sequence[tuple[str, str | None, int]], cap: int) -> list[list[tuple[str, str | None, int]]]:
    """The sections (*leaves*: path, heading, numbers) taken into runs, in the order of the document: as many runs as filling them up to *cap* one after another gives, and each run the
    same size as the sections allow — the share is ``ceil(total / runs)``, not above *cap* (39 numbers over a cap of 36: 20 and 19, not 36 and 3); a section over the share stays whole in a run of its own."""
    def pack(limit: int) -> list[list[tuple[str, str | None, int]]]:
        runs: list[list[tuple[str, str | None, int]]] = []
        for leaf in leaves:
            if runs and sum(item[2] for item in runs[-1]) + leaf[2] <= limit:
                runs[-1].append(leaf)
            else:
                runs.append([leaf])
        return runs

    count = len(pack(cap))
    limit = min(cap, -(-sum(item[2] for item in leaves) // max(count, 1)))
    while limit < cap and len(pack(limit)) > count:  # sections that do not fit the share: it grows until the runs are as few as they were
        limit += 1
    return pack(limit)


def large_document(project: Path, documents: Mapping[str, str], named: Mapping[str, Any], automation: bool, requirements: int | None = None,
                   openspec: bool = False, language: str | None = None, requirement_lines: Mapping[str, Sequence[int]] | None = None) -> tuple[bool, str, str] | None:
    """The numbers of the plain documents (*documents*: shown path → text; *named*: path → the headings ``--docs`` names, none for the whole file) against what one review holds,
    before any model: None where the set fits, else ``(False, estimate, advice)`` — a warning, never a stop (the first element stays for the readers of the tuple): the estimate is
    over the step budget, or (autotests) over what the campaigns of the language showed the steps hold; the advice names the runs by sections, taken together up to what
    ``review_cap`` allows, or says that no heading tells the numbers apart; ``say`` joins it to the estimate.
    *requirements*: the plan knows the requirements of the marker — the exact number, whatever the document is (without numbers, OpenSpec, ``id_pattern``): the estimate is theirs,
    the sections still come from the numbers of the document where it has them; *openspec*: the advice is fewer areas, for a change — that it is taken whole; *language*: of the module (a run with autotests: the measure of the campaign
    of that language, a warning beside the stop; python — its own, any other — the Java one); *requirement_lines*: the lines of the requirements of the marker per document (the plan has them): a document with no numbers is told apart by its headings by them."""
    from tools.doc_sections import SectionMissing, find_section, split_sections
    from tools.step_limits import REVIEW_MODES, live_limits, role_files, step_budget  # at the call: a test replaces the limits there

    if requirements is None and _project_id_pattern(project) is not None:
        return None
    marks = {}
    for path, text in documents.items():
        if _OPENSPEC_PATH.fullmatch(path) or path.startswith("openspec/") or _project_id_pattern(project) is not None:
            continue
        try:
            within = [find_section(text, heading, path) for heading in named.get(path) or ()]
        except SectionMissing:
            continue  # the docs row of ready says it
        lines = sorted(line for line, _label in counted_labels(text) if not within or any(item.first <= line <= item.last for item in within))
        if lines:
            marks[path] = (text, lines, within)
    if not marks and requirement_lines:  # no numbers in the documents: the lines of the marker's requirements stand for them, the headings tell the sections apart
        for path, text in documents.items():
            if lines := sorted(set(requirement_lines.get(path) or ())):
                marks[path] = (text, lines, [])
    total = requirements if requirements is not None else sum(len(lines) for _text, lines, _within in marks.values())
    limits = live_limits(project)  # one read of the .skillsrc for the budget and the window
    budget = step_budget(project, limits)
    room = budget - sum(item.stat().st_size for item in role_files("tc-reviewer", REVIEW_MODES))  # no step yet: every insert the review may read
    pairs = [(total * REVIEW_PER_NUMBER, room)]
    if automation:
        pairs.append((total * AUTOTEST_PER_NUMBER, budget - sum(item.stat().st_size for item in role_files("autotest-reviewer", REVIEW_MODES))))
    over = next(((size, limit) for size, limit in pairs if size > limit), None)
    campaign = AUTOTEST_CAMPAIGN_PER_NUMBER.get(str(language).lower(), AUTOTEST_CAMPAIGN_PER_NUMBER["java"]) if automation else 0
    tight = over is None and bool(campaign) and total * campaign > pairs[1][1]  # the second level: the autotest steps do not fit with room to spare, the plan still goes on
    window = _window_estimate(project, total, automation, language, limits=limits)  # the third state: with its role and its answer the review is over the window, the run stops there
    if over is None and not tight and window is None:
        return None
    cap = review_cap(project, automation, language, budget=budget, limits=limits)  # a run with autotests: the runs the advice names are those its plan will not warn of
    leaves: list[tuple[str, str | None, int]] | None = []
    for path, (text, lines, within) in marks.items():
        found = split_sections(text, lines, cap, within) if within or len(lines) > cap else [(None, len(lines))]
        if found is None:
            leaves = None
            break
        leaves += [(path, title, number) for title, number in found]
    runs = even_runs(leaves or [], cap)
    head = (f"документ большой: {total} требований. Ревью, скорее всего, не поместится в окно модели (≈ {window[0] // 1000} КБ из {window[1] // 1000} КБ), "
            f"и прогон остановится после того, как {window[2]} уже написаны. Решите сейчас: вести по разделам или продолжать." if window else
            f"документ большой: {total} требований, вход {'ревью' if over == pairs[0] else 'ревью автотестов'} выйдет примерно {over[0] // 1000} КБ при бюджете шага {over[1] // 1000} КБ. "
            "Это оценка по числу требований; прогон идёт дальше" if over else
            f"по замерам прошлых прогонов вход ревью автотестов ≈ {total * campaign} Б при {total} требованиях — больше бюджета шага {pairs[1][1]} Б: "
            "шаги автотестов могут не уместиться в окно модели; прогон идёт дальше")
    if len(runs) < 2:
        return False, head, (CHANGE_ADVICE if any(path.startswith("openspec/changes/") for path in named) else OPENSPEC_ADVICE) if openspec else AUTOTEST_CAMPAIGN_ADVICE.format(cap=cap) if tight else NOT_DIVISIBLE_ADVICE.format(cap=cap) + ("" if window else AS_IS)

    def argument(path: str, title: str | None) -> str:  # a heading the shell would read otherwise (a quote…) is not printed: the advice says so
        return "--docs " + printed_or(f"{path}#{title}" if title else path, f'"{path}#…" (заголовок «{title}» с символом, который оболочка читает иначе: набери аргумент сам)')

    listed = " | ".join(f"прогон {index} ({sum(item[2] for item in run)} ном.): " + " ".join(argument(item[0], item[1]) for item in run) for index, run in enumerate(runs, start=1))
    return False, head, "по разделам, одним запросом, прогоны по очереди (каждый — от scan до report; где мы и сборка — tools.assemble_sections): " + listed


def bloated_marker(rows: int, found: Mapping[str, list[str]]) -> str | None:
    """The words for a marker with 1.2 times the requirements the document has numbered statements (``found``: ``document_label_counts``) and more: paragraphs
    without a number were taken for requirements — a warning whatever the size of the document (its own size is the other line); None where it is not so.  *rows*: the rows
    of the documents that have numbers — a row of a document with none (a description, a table of the data) is no paragraph taken for a statement."""
    numbers = sum(len(labels) for labels in found.values())
    if not found or rows * 5 < numbers * 6:
        return None
    return (f"разметка дала {rows} требований при {numbers} номерах документа: лишние ряды — со строк без номера (вводная часть, данные, условия работы); "
            "проверьте `requirements.md`: лишние ряды можно исключить на паузе охвата")


def _ranges(numbers: list[int], shown: int = 12) -> str:
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    texts = [str(first) if first == last else f"{first}–{last}" for first, last in runs]
    return ", ".join(texts[:shown]) + (f" и ещё {len(texts) - shown}" if len(texts) > shown else "") if texts else "нет"


def marked_labels(text: str) -> list[tuple[int, str]]:
    """``(line, label)`` of the labels the plain reading (``counted_labels``) does not see and the model takes for requirements all the same: in the first cell of a table row, in bold,
    in a quote, before a no-break space.  A number the plain reading has is a reference to it there (a table of traceability), not another label.  A label alone of its letters is a
    name (``UTF-8``, ``MP3``), not a numbering; so is one of small letters (``int64``)."""
    plain = counted_labels(text)
    known = {label for _line, label in plain}
    ends = [match.start() for match in re.finditer("\n", text)]
    found = []
    for match in _MARKED.finditer(text):
        line, mark = bisect.bisect_left(ends, match.start()) + 1, match.group()
        if match.group(1) not in known and _NAME.match(match.group(1)).group().isupper() and ("|" in mark or "**" in mark or "__" in mark or mark.lstrip().startswith(">") or text[match.end():match.end() + 1] == "\xa0"):
            found.append((line, match.group(1)))
    series = Counter(match.group() for label in {label for _line, label in [*plain, *found]} if (match := _NAME.match(label)))
    return [(line, label) for line, label in found if series[_NAME.match(label).group()] > 1]


def _series(found: list[tuple[int, str]]) -> str:
    """«E-01…E-08, V1…V2»: the labels of ``(line, label)``, a range for each series of letters."""
    rows: dict[str, dict[str, None]] = {}
    for _line, label in found:
        rows.setdefault(_NAME.match(label).group(), {})[label] = None
    return ", ".join(f"{labels[0]}…{labels[-1]}" if len(labels) > 1 else labels[0] for labels in map(list, rows.values()))


def _plain_documents(documents: Mapping[str, str]) -> dict[str, str]:
    return {path: text for path, text in documents.items()
            if not _OPENSPEC_PATH.fullmatch(path) and not path.startswith("openspec/") and not is_answers_file(path)}  # an answer begins with the number it answers


def numbering_view(documents: Mapping[str, str], project: Path) -> str | None:
    """What the step of the marker reads beside the documents, built by code: of each plain document with numbers (``document_label_counts``: LABELS_MIN, no OpenSpec,
    no ``id_pattern``) the numbered statements and the lines without a number — context, not requirements (a statement runs from its label to the next label or heading)."""
    found = document_label_counts(dict(documents), project)
    if not found:
        return None
    rows = ["Номера документа, как их читает код: требование — пункт с номером; строки без номера — контекст, не требования.", ""]
    marked = {path: rows_ for path, text in _plain_documents(documents).items() if (rows_ := marked_labels(text))}
    for path in sorted({*found, *marked}):
        hidden = marked.get(path, [])
        apart = (f"строки {_ranges([line for line, _label in hidden])} — номера в таблице, жирным или с неразрывным пробелом ({_series(hidden)}): "
                 "строка, которая задаёт поведение, — требование; коды ошибок, версии и ссылки на требования — нет") if hidden else ""
        if path not in found:
            rows.append(f"- {path}: {apart}")
            continue
        text = documents[path]
        lines = text.split("\n")
        starts = sorted({text.count("\n", 0, match.start()) + 1 for match in _LABEL.finditer(text)})
        heads = {number for number, line in enumerate(lines, start=1) if line.startswith("#")}
        stops = sorted({*starts, *heads})
        spans = [(start, next((stop for stop in stops if stop > start), len(lines) + 1) - 1) for start in starts]
        outside = [number for number, line in enumerate(lines, start=1)
                   if line.strip() and number not in heads and number not in {line_ for line_, _label in hidden} and not any(first <= number <= last for first, last in spans)]
        labels = found[path]
        rows.append(f"- {path}: пунктов с номерами {len(labels)}: {labels[0]}…{labels[-1]} (строки {starts[0]}–{spans[-1][1]}); строки без номера: {_ranges(outside)}" + (f"; {apart}" if apart else ""))
    return "\n".join(rows) + "\n"


def csv_import_size(project: Path, cases: int) -> tuple[bool, str, str] | None:
    """An import of cases without documents: its requirements are the cases of the CSV (4.3 KB of the view a case on the live run, not the 8 KB of a numbered statement), so
    a warning only, and only where the view of that many cases is over what the step budget leaves the review."""
    from tools.step_limits import REVIEW_MODES, live_limits, role_files, step_budget, step_window  # at the call: a test replaces the limits there

    limits = live_limits(project)  # one read of the .skillsrc for the budget and the window
    room = step_budget(project, limits) - sum(item.stat().st_size for item in role_files("tc-reviewer", REVIEW_MODES))
    held = _window_room(step_window(project, limits), "tc-reviewer")  # what the window holds of the review: the advice names no more cases than that
    fits = max(1, (room if held is None else min(room, held)) // IMPORT_PER_CASE)
    if window := _window_estimate(project, cases, False, None, IMPORT_PER_CASE, limits):
        return (False, f"CSV большой: {cases} кейсов. Ревью, скорее всего, не поместится в окно модели (≈ {window[0] // 1000} КБ из {window[1] // 1000} КБ), и прогон остановится на ревью. "
                       f"Решите сейчас: выгрузить меньше кейсов или продолжать.", f"выгрузите из Zephyr меньше кейсов за раз (до {fits} на прогон)")
    if cases * IMPORT_PER_CASE <= room:
        return None
    return (False, f"CSV большой: {cases} кейсов, вход ревью выйдет примерно {cases * IMPORT_PER_CASE // 1000} КБ при бюджете шага {room // 1000} КБ. Это оценка по числу кейсов; прогон идёт дальше",
            f"выгрузите из Zephyr меньше кейсов за раз (до {fits} на прогон)")


def say(head: str, advice: str | None) -> str:
    """The estimate and the advice in one line: a head that is a sentence ends with its full stop (the question of the plan), any other goes on after «; »."""
    return f"{head}{' ' if head.endswith('.') else '; '}{advice or NOT_DIVISIBLE + AS_IS}"


def _id_pattern(settings: Mapping[str, Any]) -> str | None:
    value = (settings.get("requirements") or {}).get("id_pattern")
    return value if isinstance(value, str) else None


def _project_id_pattern(project: Path) -> str | None:
    """``requirements.id_pattern`` of the project's ``.skillsrc``; None when absent or unreadable."""
    manifest = project / ".skillsrc"
    try:
        if not manifest.is_file():
            return None
        from tools.skillsrc_manifest import load_skillsrc

        return _id_pattern(load_skillsrc(manifest))
    except (OSError, ValueError):
        return None


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def _source_requirement_id(index: int) -> str:
    """Return a controller-owned sequential source ID after stable normalization."""
    return f"SREQ-{index:04d}"


def extract_handles(text: str) -> list[str]:
    paths: list[str] = []
    for match in API_PATH_RE.findall(text):
        paths.append(match.split("?")[0])
    for match in FLASK_ROUTE_RE.findall(text):
        paths.append(match if match.startswith("/") else "/" + match)
    seen: set[str] = set()
    ordered: list[str] = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            ordered.append(path)
    return ordered


class RequirementConflict(ValueError):
    def __init__(self, code: str, message: str, cause: str = ""):
        super().__init__(message)
        self.code, self.cause = code, cause  # cause: the key of its row in ``fixes.OPENSPEC_REASONS``, where the code has several causes


_OPENSPEC_PATH = OPENSPEC_PATH
_OPENSPEC_CHANGE = re.compile(r"^openspec/changes/(?!archive/)([^/]+)/")


def openspec_selected_changes(docs: list[str]) -> set[str]:
    """The live changes the task documents name: any file under ``openspec/changes/<name>/`` selects ``<name>``."""
    return {match.group(1) for doc in docs if (match := _OPENSPEC_CHANGE.match(doc.replace("\\", "/")))}


def openspec_unselected(paths: list[str], docs: list[str]) -> list[str]:
    """The ``paths`` of other live changes and of the archive — no part of the selection the task documents make."""
    selected = openspec_selected_changes(docs)
    named = set(docs)
    return [path for path in paths if path not in named and path.startswith("openspec/changes/")
            and (path.startswith("openspec/changes/archive/") or (m := _OPENSPEC_CHANGE.match(path)) and m.group(1) not in selected)]


_OPENSPEC_CONTEXT = re.compile(r"^openspec/(?:changes/(?!archive/)[^/]+/)?[^/]+$")


def openspec_context_only(path: str) -> bool:
    """A file of the first level of a live change (proposal, design, tasks) or of ``openspec/`` (project): context, never requirement rows.
    Any other file under ``openspec/`` is an ordinary document."""
    return bool(_OPENSPEC_CONTEXT.fullmatch(path))


def openspec_live_changes(paths: list[str]) -> set[str]:
    """The live changes that have a delta ``spec.md`` among ``paths``."""
    return {match.group(3) for path in paths if (match := _OPENSPEC_PATH.fullmatch(path)) and match.group(3)}


def openspec_unnamed_baseline(path: str, docs: list[str]) -> bool:
    """A baseline ``spec.md`` that ``--docs`` does not name: context for the model, no requirements of the run."""
    return (match := _OPENSPEC_PATH.fullmatch(path)) is not None and match.group(1) == "specs" and path not in docs


def openspec_unnamed_deltas(docs: list[str], paths: list[str]) -> list[str]:
    """The deltas (of ``paths``) of the live change ``docs`` selects that ``docs`` does not name."""
    selected = openspec_selected_changes(docs)
    return sorted(path for path in paths if (match := _OPENSPEC_PATH.fullmatch(path)) and match.group(3) in selected and path not in docs)


def openspec_other_names(docs: list[str], paths: list[str]) -> list[str]:
    """The ``.md`` files (of ``paths``) beside the deltas of the selected change that are not named ``spec.md``: no requirement of them is read."""
    folders = tuple(f"openspec/changes/{name}/specs/" for name in openspec_selected_changes(docs))
    return sorted(path for path in paths if folders and path.startswith(folders) and path.lower().endswith(".md") and not path.endswith("/spec.md") and path not in docs)


def openspec_unnamed_areas(docs: list[str], paths: list[str]) -> list[str]:
    """The baseline ``spec.md`` (of ``paths``, the inventory) of the areas any delta of the selected change (named or not) changes, that ``--docs`` does not name."""
    selected = openspec_selected_changes(docs)
    areas = {f"openspec/specs/{match.group(4)}/spec.md" for path in paths if (match := _OPENSPEC_PATH.fullmatch(path)) and match.group(3) in selected}
    return sorted(path for path in areas if path in paths and path not in docs)


def openspec_change_only(docs: list[str], paths: list[str], cases: bool = False) -> list[str]:
    """The baseline ``spec.md`` (of ``paths``) of a run of the change only: the areas of the deltas of the selected change that
    ``docs`` names, whose spec.md ``docs`` does not name — the base of the composition and context, no requirements of the run.
    Only where code writes the requirements (``docs`` OpenSpec alone, no ``--cases``); empty — the run is as before."""
    if cases or not docs or not all(doc.startswith("openspec/") for doc in docs):
        return []
    selected = openspec_selected_changes(docs)
    areas = {f"openspec/specs/{match.group(4)}/spec.md" for doc in docs if (match := _OPENSPEC_PATH.fullmatch(doc)) and match.group(3) in selected}
    return sorted(path for path in areas if path in paths and path not in docs)


def openspec_uncut(docs: list[str], paths: list[str]) -> list[str]:
    """Of ``paths`` (the inventory) what ``--target`` may not cut out of the context: the files of the change ``docs`` selects and ``openspec/specs`` of the areas its deltas change — the cases are written from
    them, ``--target`` narrows the code alone."""
    selected = openspec_selected_changes(docs)
    areas = {match.group(4) for path in paths if (match := _OPENSPEC_PATH.fullmatch(path)) and match.group(3) in selected}
    folders = tuple([f"openspec/changes/{name}/" for name in selected] + [f"openspec/specs/{area}/" for area in areas])
    return sorted(path for path in paths if path.startswith(folders)) if folders else []


def _unread(area: str, path: str) -> "RequirementConflict":
    """A change compared with a specification the run does not read: no fault of its author, and the refusal says which file is not there."""
    return RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"спецификация области {area} не прочитана (openspec/specs/{area}/spec.md): сверить изменение не с чем — {path}", "baseline-unread")


_ARCHIVE_DELTA = re.compile(r"^openspec/changes/archive/([^/]+)/specs/(.+)/spec\.md$")


def openspec_archive_deltas(docs: Sequence[str]) -> list[str]:
    """The files of ``docs`` that are the deltas of an archived change (``openspec/changes/archive/<change>/specs/<area>/spec.md``), in the order they are named."""
    return [doc for doc in docs if _ARCHIVE_DELTA.fullmatch(doc)]


def openspec_partial_archives(docs: list[str], paths: list[str]) -> list[str]:
    """The archived changes (of ``paths``, the inventory) that ``docs`` names by some of their deltas but not all of them."""
    named = {match.group(1) for doc in docs if (match := _ARCHIVE_DELTA.fullmatch(doc))}
    return sorted({match.group(1) for path in paths if (match := _ARCHIVE_DELTA.fullmatch(path)) and match.group(1) in named and path not in docs})


def openspec_unnamed_archive_areas(docs: list[str], paths: list[str]) -> list[str]:
    """The baseline ``spec.md`` (of ``paths``) of the areas an archived delta of ``docs`` changes, that ``docs`` does not name."""
    areas = {f"openspec/specs/{match.group(2)}/spec.md" for doc in docs if (match := _ARCHIVE_DELTA.fullmatch(doc))}
    return sorted(path for path in areas if path in paths and path not in docs)


def _same(first: str, second: str) -> bool:
    """The same words: line ends, indents, spaces and breaks of lines do not tell texts apart."""
    return first.split() == second.split()


def _close_names(baseline: Mapping[tuple[str, str], Any], key: tuple[str, str]) -> list[str]:
    """Up to three requirements of the area of ``key`` in the specification whose names are nearest to the one the delta gave."""
    return difflib.get_close_matches(key[1], [name for capability, name in baseline if capability == key[0] and name != key[1]], n=3, cutoff=0.4)


def _at(baseline: Mapping[tuple[str, str], Any], area: str, name: str) -> str:
    """`` (path:line)`` of a requirement of the specification — the place a tester opens to compare the name (S3 of the campaign of 27.11)."""
    row = baseline[(area, name)]
    return f" ({row['path']}:{row['line']})"


def _close(baseline: Mapping[tuple[str, str], Any], key: tuple[str, str]) -> str:
    """``; ближайшие имена …`` of ``_close_names``, each with its place."""
    names = _close_names(baseline, key)
    return f"; ближайшие имена в spec.md области: {', '.join(shown_heading(name) + _at(baseline, key[0], name) for name in names)}" if names else ""


def _blocks(text: str, section: str = "") -> list[tuple[str, str]]:
    """``(name, block)`` of every «### Requirement:» of a specification (of its ``## <section>`` only, when given)."""
    headings = read_headings(text)
    found, current = [], ""
    for index, heading in enumerate(headings):
        if heading.kind == "section":
            current = heading.name
        elif heading.kind == "requirement" and (not section or current == section):
            found.append((heading.name, text[heading.start:block_end(headings, index, text)].strip()))
    return found


def _scenarios(block: str) -> tuple[list[str], dict[str, list[str]]]:
    """The lines of a requirement before its first scenario, and the lines of each scenario by its title."""
    found = [item for item in read_headings(block) if item.kind in ("scenario", "empty")]
    ends = [item.start for item in found[1:]] + [len(block)]
    said = lambda text: [line.strip() for line in text.splitlines() if line.strip()]
    return (said(block[:found[0].start] if found else block)[1:],
            {item.name: said(block[item.end:end]) for item, end in zip(found, ends) if item.kind == "scenario"})  # an empty scenario is none


def openspec_change_diff(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each MODIFIED of a run of the change only (an entry ``base``) as «было → стало»: the scenarios added, removed and changed
    (their lines before and after) and the changed statement; empty for any other run and for a MODIFIED the base lacks."""
    if not any(entry.get("base") for entry in entries):
        return []
    was: dict[tuple[str, str], str] = {}
    deltas: list[tuple[str, str]] = []
    for entry in entries:
        match = _OPENSPEC_PATH.fullmatch(entry["path"].replace("\\", "/"))
        if match and match.group(1) and not entry.get("context"):
            was.update({(match.group(2), name): block for name, block in _blocks(entry["content"])})
        elif match and match.group(3):
            deltas.append((match.group(4), entry["content"]))
    found = []
    for area, text in sorted(deltas):
        for name, block in _blocks(text, "MODIFIED Requirements"):
            if (area, name) not in was:
                continue
            (old_head, old), (new_head, new) = _scenarios(was[(area, name)]), _scenarios(block)
            row: dict[str, Any] = {"area": area, "name": name, "added": [title for title in new if title not in old],
                                   "removed": [title for title in old if title not in new],
                                   "changed": [{"scenario": title, "was": old[title], "now": new[title]} for title in new if title in old and old[title] != new[title]]}
            if old_head != new_head:
                row["statement"] = {"was": old_head, "now": new_head}
            found.append(row)
    return found


def _has_plain(entries: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a document of requirements beside those of OpenSpec is among *entries*, whole or by a section; the file of answers is none."""
    return any(not (path.startswith("openspec/") or is_answers_file(path)) for path in (str(entry["path"]).replace("\\", "/") for entry in entries))


def _openspec_rows(entries: list[dict[str, Any]], applied: Counter[str] | None = None, shown: int | None = None, legacy: bool | str = False, beside: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """Compose only standard spec documents explicitly present in authorized inputs.  ``applied`` counts, by change, what its delta
    says and the specification already has (ADDED or MODIFIED with the same text, REMOVED gone, RENAMED under the new name).

    Change only (an entry ``base``: the spec.md of an area the run does not name): the requirements of that area the change does
    not touch are context, no rows; a MODIFIED its spec.md lacks and an ADDED it has with another text leave the run as lines
    (``openspec_scope``), not a stop.  Entries ``context`` (the other spec.md, the proposal) give the neighbours only.
    ``shown`` cuts the list of the neighbours in the line (None: all of them).  ``legacy``: the headings as an earlier package read them (``openspec_headings``).
    ``beside``: a change no case comes of is no stop here — the run has a plain document too (``_has_plain``), whose requirements it is of, or the question was settled before the step of the model.
    An entry with ``ranges`` (``path#Section``) gives the requirements that begin on those lines; the whole of it is composed."""
    applied = Counter() if applied is None else applied
    unread: dict[str, list[tuple[int, str, str]]] = {}  # path → ``(line, kind, heading)`` of what is read neither as a requirement nor as a scenario
    baseline: dict[tuple[str, str], dict[str, Any]] = {}
    operations: list[tuple[str, tuple[str, str], dict[str, Any]]] = []
    renames_found: list[tuple[tuple[str, str], str, str, str]] = []
    warnings: list[str] = []
    changes: set[str] = set()
    based: set[str] = set()  # the areas whose spec.md is among the entries, with requirements or without
    based_only: set[str] = set()  # change only: the areas whose spec.md is the base of the change, no requirements of the run
    pool: list[tuple[str, str, str]] = []  # change only: the requirements of the base the change does not touch (neighbours, never rows)
    unknown: list[str] = []  # the lines of a REMOVED that names no requirement of the specification
    kept: dict[str, list[tuple[int, str, str]]] = {}  # the headings that are a part of a requirement, by the file
    dropped: list[tuple[str, list[str]]] = []  # the scenarios of the specification a MODIFIED does not have, by its requirement
    taken_away: list[tuple[str, str, int]] = []  # the requirements a REMOVED took out of the specification
    proposal = ""
    for entry in sorted(entries, key=lambda row: row["path"]):
        path = entry["path"].replace("\\", "/")
        if entry.get("context"):
            if path.endswith("/proposal.md"):
                proposal = entry["content"]
            elif (found := _OPENSPEC_PATH.fullmatch(path)) and found.group(1):
                pool += [(found.group(2), name, block) for name, block in _blocks(entry["content"])]
            continue
        if path.startswith("openspec/changes/archive/"):
            warnings.append(f"{path} — {entry['sha256']}; historical archived context, not reapplied to current requirements")
            continue
        match = _OPENSPEC_PATH.fullmatch(path)
        if not match:
            continue
        if entry["sha256"] != "sha256:" + hashlib.sha256(entry["content"].encode("utf-8")).hexdigest():
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"source digest does not match content: {path}", "source-digest")
        is_baseline, capability, change, delta_capability = match.groups()
        if is_baseline:
            based.add(capability)
            if entry.get("base"):
                based_only.add(capability)
        if change:
            changes.add(change)
        capability = capability or delta_capability
        text = entry["content"]
        headings = read_headings(text, legacy)
        section = "Requirements" if is_baseline else ""
        if not legacy:  # the rows of a warning; a reading of an earlier package is for reconciling alone
            partly = any(map(entry.get, ("base", "ranges", "sectioned")))  # the rest of the base of a change, or of a file named by a section, is none of the run: its words are not said
            unread.setdefault(path, []).extend((line, kind, words) for line, kind, words, like in left_out(text, headings, bool(change))
                                               if kind not in ("removed", "renamed") and (not partly or kind not in ("loose", "named", "orphan") or like and _within(entry, line)))
        for index, heading in enumerate(headings):
            if heading.kind == "section":
                section = heading.name
                if section == "RENAMED Requirements":
                    pairs = renames(text, headings, index, legacy)
                    if not pairs or len(pairs) % 2 or any(pairs[i][0] != "FROM" or pairs[i + 1][0] != "TO" for i in range(0, len(pairs), 2)):
                        raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"unpaired rename: {path}", "unpaired-rename")
                    for position in range(0, len(pairs), 2):
                        renames_found.append(((capability, pairs[position][1]), pairs[position + 1][1], path, entry["sha256"]))
                continue
            if heading.kind != "requirement":
                continue
            name, line = heading.name, heading.line
            stop = block_end(headings, index, text, legacy)
            block = text[heading.start:stop].strip()
            scenarios = [(item.name, item.line) for item in headings[index + 1:] if item.start < stop and item.kind == "scenario"]
            if not any(map(entry.get, ("base", "ranges", "sectioned"))) and (inner := [(item.line, name, item.name) for item in headings[index + 1:] if item.start < stop and item.kind == "inner"]):
                kept.setdefault(path, []).extend(inner)
            row = {"capability": capability, "name": name, "text": block, "path": path, "digest": entry["sha256"], "line": line, "scenarios": scenarios, "rename_provenance": []}
            key = (capability, name)
            if is_baseline:
                if section != "Requirements" or key in baseline:
                    raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"duplicate or misplaced requirement: {path}:{line} — {shown_heading(name)}", "misplaced-requirement")
                baseline[key] = row
            else:
                operation = section.removesuffix(" Requirements")
                if operation not in {"ADDED", "MODIFIED", "REMOVED"}:
                    raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"requirement has no delta operation: {path}:{line} — {shown_heading(name)}", "no-delta-operation")
                operations.append((operation, key, row))
    if len(changes) > 1:
        raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", "authorize one selected OpenSpec change, not multiple pending changes", "several-changes")
    unread = {path: sorted(found) for path, found in unread.items() if found}
    lost = [unread_line(path, found) for path, found in sorted(unread.items())]
    lost_here = [line for line in lost if line.startswith("openspec/changes/")]  # of the change: only these say why nothing of it applies
    if not operations and not renames_found and (others := [unread_line(path, found) for path, found in sorted(unread.items())
                                                            if path.startswith("openspec/changes/") and any(kind == "other" for _line, kind, _heading in found)]):
        raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", "; ".join(others), "unread-headings")  # the delta says nothing the package reads
    if changes and not operations and not renames_found:
        named = ", ".join(sorted(path for path in (entry["path"].replace("\\", "/") for entry in entries) if (delta := _OPENSPEC_PATH.fullmatch(path)) and delta.group(3)))
        if based_only or not baseline:  # nothing to write a case from: said here, not by a step of the model that has no answer to give
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"в дельте нет ни одного раздела «### Requirement: <имя>»: {named}", "no-delta")
        warnings.append(f"{named} — в дельте нет ни одного раздела «### Requirement: <имя>»: взята только спецификация")
    called: dict[tuple[str, str], str] = {}  # the old name of a RENAMED → the new one
    changed: dict[tuple[str, str], tuple[str, str]] = {}  # (operation, text) of the requirements of the change that give cases
    for key, new_name, path, digest in renames_found:
        new_key = (key[0], new_name)
        called[key] = new_name
        if key not in baseline and new_key in baseline:  # the specification already has it under the new name
            applied[path.split("/")[2]] += 1
            changed[new_key] = ("RENAMED", baseline[new_key]["text"])
            continue
        if key[0] not in based:
            raise _unread(key[0], path)
        if key not in baseline or new_key in baseline:
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"rename does not match baseline: {path} — {shown_heading(key[1])} -> {shown_heading(new_name)}{_close(baseline, key)}", "rename-mismatch")
        row = baseline.pop(key)
        row["name"] = new_name
        row["text"] = re.sub(r"^###[ \t]*requirement:[^\n]*", lambda _: "### Requirement: " + new_name, row["text"], count=1, flags=re.IGNORECASE)
        row["rename_provenance"] = [f"{path} — RENAMED Requirement: {key[1]} -> {new_name}", f"{path} — {digest}"]
        baseline[new_key] = row
        changed[new_key] = ("RENAMED", row["text"])
    seen: set[tuple[str, str]] = set()
    disputed: list[tuple[str, str, str, str, str, int, str]] = []  # change only: what did not apply, and why
    for operation, key, row in operations:
        where = f"{row['path']}:{row['line']} — {shown_heading(key[1])}"
        have = baseline.get(key)
        if key in seen:
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"repeats a requirement of this change ({operation}): {where}", "repeated-requirement")
        if operation == "MODIFIED" and have is None and key[0] in based and not any(area == key[0] for area, _name in baseline):  # the spec.md of the area is prose: no name to compare
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"MODIFIED on an unmarked baseline: {where}; в spec.md области {key[0]} нет ни одного «### Requirement:»", "modified-unmarked")
        if operation == "MODIFIED" and have is None and key in called and (key[0], called[key]) in baseline:
            why = f"это же изменение переименовало требование в «{shown_heading(called[key])}», в MODIFIED нужно новое имя"
            if key[0] not in based_only:
                raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"MODIFIED under the old name: {where}; {why}", "modified-renamed")
            disputed.append((operation, *key, row["text"], row["path"], row["line"], f"{why}; пока кейсы на него идут по прежнему тексту"))
            seen.add(key)
            continue
        if operation == "MODIFIED" and have is None and key[0] in based_only:
            names = _close_names(baseline, key)
            disputed.append((operation, *key, row["text"], row["path"], row["line"], f"в spec.md области {key[0]} нет требования с таким именем"
                             + (f"; ближайшие: {', '.join(f'«{shown_heading(name)}»' + _at(baseline, key[0], name) for name in names)}" if names else "")))
            seen.add(key)
            continue
        if operation == "MODIFIED" and have is None and key[0] not in based:
            raise _unread(key[0], row["path"])
        if operation == "MODIFIED" and have is None:
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"MODIFIED is not in the baseline: {where}{_close(baseline, key)}", "modified-missing")
        if operation == "ADDED" and have is not None and not _same(have["text"], row["text"]) and key[0] in based_only:
            disputed.append((operation, *key, row["text"], row["path"], row["line"], f"в spec.md то же требование с другим текстом: {have['path']}:{have['line']}"))
            seen.add(key)
            continue
        if operation == "ADDED" and have is not None and not _same(have["text"], row["text"]):
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"ADDED has another text in the baseline: {where}; в spec.md: {have['path']}:{have['line']}", "added-differs")
        seen.add(key)
        if operation == "REMOVED" and have is None:  # nothing to remove: gone already, or the name does not match — the specification cannot tell, so the line says both
            warnings.append(f"{row['path']}:{row['line']} — REMOVED: требования {shown_heading(key[1])} в spec.md области нет, уже удалено или имя не совпало{_close(baseline, key)}")
            unknown.append(warnings[-1])
        elif operation != "REMOVED" and have is not None and _same(have["text"], row["text"]):  # the specification has it as the change says
            applied[row["path"].split("/")[2]] += 1
        if operation == "REMOVED":
            if baseline.pop(key, None) is not None:
                taken_away.append((key[1], row["path"], row["line"]))
        else:
            if have is not None:
                row["rename_provenance"] = have["rename_provenance"]
                if operation == "MODIFIED" and (left := dropped_names(have["text"], row["text"], [name for name, _line in have["scenarios"]])):
                    dropped.append((key[1], left))
            baseline[key] = row
            changed[key] = (operation, row["text"])
    within = {entry["path"].replace("\\", "/"): entry["ranges"] for entry in entries if entry.get("ranges")}  # ``path#Section``: the lines the run is of
    rows = sorted((row for key, row in baseline.items() if (key[0] not in based_only or key in changed)
                   and (row["path"] not in within or any(first <= row["line"] <= last for first, last in within[row["path"]]))), key=lambda row: (row["path"], row["line"], row["name"]))
    nothing = changes and not rows and not beside
    if nothing and taken_away and not disputed and not lost_here:  # a change no case comes of never reaches the model, whatever the reason.  Here nothing is wrong in the files: what is to be done is said
        raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", "the change only removes requirements: " + gone_line(taken_away), "only-removes")
    if nothing and unknown and not disputed and not lost_here:
        raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", "; ".join(unknown[:SHOWN]) + (f" и ещё {len(unknown) - SHOWN}" if len(unknown) > SHOWN else ""), "modified-missing")
    if nothing:  # no case to write — nothing of the change applied, or it only removes
        said = [f"{operation} {shown_heading(name)} ({path}:{line}) — {cause}" for operation, _area, name, _text, path, line, cause in disputed] + lost_here
        more = f" и ещё {len(said) - SHOWN}" if len(said) > SHOWN else ""
        raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", "no requirement of the change applies: " + ("; ".join(said[:SHOWN]) + more or "the change only removes requirements"))
    for row in rows:
        if not row["scenarios"]:
            warnings.append(f"{row['path']}:{row['line']} — Requirement: {row['name']}; missing: scenario/observable outcome; blocks: complete scenario coverage; question: which conditions and result are required?")
        if len({name for name, _ in row["scenarios"]}) != len(row["scenarios"]):
            raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"duplicate scenario: {row['path']} — {shown_heading(row['name'])}", "duplicate-scenario")
    warnings += [*lost, *(kept_line(path, found) for path, found in sorted(kept.items()))]
    if taken_away:
        warnings.append(gone_line(taken_away))
    if dropped:
        warnings.append(dropped_line(dropped))
    if based_only:
        pool += [(*key, row["text"]) for key, row in baseline.items() if key[0] in based_only and key not in changed]
        warnings += scope_lines(min(changes), sorted(based_only), [(operation, *key, text) for key, (operation, text) in changed.items()],
                                disputed, pool, proposal, shown)
    return rows, warnings


def openspec_unmarked_areas(entries: list[dict[str, str]]) -> list[str]:
    """The areas a delta of ``entries`` changes whose spec.md (among ``entries``) has no «### Requirement:» — no requirement of the area comes from it, so the run has no regression of it."""
    matched = [(match, entry["content"]) for entry in entries if (match := _OPENSPEC_PATH.fullmatch(entry["path"].replace("\\", "/")))]
    bases = {match.group(2): text for match, text in matched if match.group(1)}
    return sorted({match.group(4) for match, _text in matched if match.group(3) and match.group(4) in bases and not any(item.kind == "requirement" for item in read_headings(bases[match.group(4)]))})


def _misread(entries: Sequence[Mapping[str, Any]]) -> None:
    """The stop on what would give a wrong case and no missing one: a removal the package does not read (the case of what is removed), a section of a delta not by the form (a removal read as a change),
    a requirement swallowed by a block of code.  Asked at the scan alone, of the named documents, those of the archive too: before the model there is a way out."""
    for entry in sorted(entries, key=lambda row: row["path"]):
        path = entry["path"].replace("\\", "/")
        delta = path.startswith("openspec/changes/") and "/specs/" in path and path.endswith("/spec.md")
        if entry.get("context") or not (delta or _OPENSPEC_PATH.fullmatch(path)):
            continue
        found = read_headings(entry["content"])
        for cause, places in (
                ("odd-section", [(item.line, item.name) for item in found if item.kind == "operation"] if delta else []),
                ("swallowed", [(item.line, "### Requirement: " + item.name) for item in found if item.kind == "swallowed"]),
                ("removed-unread", [(line, words) for line, kind, words, _like in left_out(entry["content"], found, True) if kind == "removed"] if delta else []),
                ("unpaired-rename", [(line, words) for line, kind, words, _like in left_out(entry["content"], found, True) if kind == "renamed"] if delta else [])):
            if places:
                more = f" и ещё {len(places) - 5}" if len(places) > 5 else ""
                raise RequirementConflict("OPENSPEC_SOURCE_CONFLICT", f"{path} — " + ", ".join(f"строка {line} «{shown_heading(words)}»" for line, words in places[:5]) + more, cause)


def _within(entry: Mapping[str, Any], line: int) -> bool:
    """Whether *line* of the file of *entry* is in the sections ``--docs`` names of it (no section named: it is not)."""
    return any(first <= line <= last for first, last in entry.get("ranges") or ())


def openspec_places(entries: Sequence[Mapping[str, Any]]) -> dict[str, list[tuple[int, str, str]]]:
    """path → ``(line, kind, words)`` of the places that look like a requirement and are of none (``openspec_headings.left_out``) in the documents the run is of: no neighbour, no base of a
    change, no archived delta, and of a file named by its sections only what is in them."""
    found: dict[str, list[tuple[int, str, str]]] = {}
    for entry in entries:
        path = str(entry["path"]).replace("\\", "/")
        match = _OPENSPEC_PATH.fullmatch(path)
        if match and not any(map(entry.get, ("context", "base", "sectioned"))):
            rows = [(line, kind, words) for line, kind, words, like in left_out(entry["content"], read_headings(entry["content"]), bool(match.group(3))) if like and (not entry.get("ranges") or _within(entry, line))]
            if rows:
                found[path] = rows
    return found


def openspec_places_words(found: Mapping[str, Sequence[tuple[int, str, str]]], cases: bool = True) -> str:
    """What the person hears at ``scan`` of ``openspec_places``: how many, and of each file the places and what to write; "" for none."""
    if not found:
        return ""
    count = sum(map(len, found.values()))
    return (f"В файлах OpenSpec не прочитано мест, похожих на требование: {count}{', кейсов по ним не будет' if cases else ''}. "
            + "; ".join(unread_line(path, rows, cases) for path, rows in sorted(found.items())) + ".")


def openspec_applied(entries: list[dict[str, str]]) -> tuple[dict[str, int], list[str]]:
    """By change, how many requirements its delta shows already written in the specification, and the lines of the REMOVED whose name the specification lacks,
    of what is not read (``UNREAD``, ``UNCLOSED``), of what is kept in a requirement (``KEPT``) and of the scope of a change only (whole files only); ``RequirementConflict`` when they do not compose."""
    applied: Counter[str] = Counter()
    _misread([row for row in entries if not row.get("section")])
    warnings = _openspec_rows([row for row in entries if not row.get("section")], applied, SHOWN, beside=_has_plain(entries))[1]
    return dict(applied), [line for line in warnings if " — REMOVED: " in line or UNREAD in line or UNCLOSED in line or KEPT in line or line.startswith(SCOPE_HEADS)]


def openspec_gone_names(entries: list[dict[str, str]]) -> tuple[list[str], int]:
    """The ``capability/name`` the delta of an update of cases touches that no requirement of the composed documents has, and how many it touches."""
    from tools.cases_scope import scope

    touched = scope(entries, [row["path"] for row in entries]).affected
    try:
        have = {(row["capability"], row["name"]) for row in _openspec_rows(entries, beside=True)[0]}
    except RequirementConflict:  # the composition says what is wrong, at its own step
        return [], 0
    return [f"{capability}/{name}" for capability, name in sorted(touched - have)], len(touched)


def _openspec_marks(row: dict[str, Any]) -> list[str]:
    prefix = f"capability={row['capability']}; ### Requirement: {row['name']}"
    marks = [f"{row['path']}:{row['line']} — {prefix}"]
    marks.extend(f"{row['path']}:{line} — {prefix}; #### Scenario: {name}" for name, line in row["scenarios"])
    return marks


def openspec_diagnostics(context: dict[str, Any], docs_snapshot: list[dict[str, str]], *, recorded: bool = False) -> list[dict[str, str]]:
    """Reconcile final identities and origins; semantic body review is still required.  ``recorded``: the answer of the journal is read again, or merged with a requirements
    answer that is — what the headings of an earlier package give passes too, so a run started on them goes on; a new answer is held by the rules of today alone."""
    try:
        found, refused = _differences(context, docs_snapshot, legacy=False), None
    except RequirementConflict as conflict:
        found, refused = [], conflict
    if recorded and (found or refused):
        for legacy in (LEGACY_0_11, True):
            with contextlib.suppress(RequirementConflict):
                if not _differences(context, docs_snapshot, legacy=legacy):
                    return []
    if refused:
        raise refused
    return found


def _differences(context: dict[str, Any], docs_snapshot: list[dict[str, str]], legacy: bool | str) -> list[dict[str, str]]:
    expected, warnings = _openspec_rows(docs_snapshot, legacy=legacy, beside=True)
    marks = {mark: row for row in expected for mark in _openspec_marks(row)}
    actual: set[str] = set()
    diagnostics: list[dict[str, str]] = []
    for warning in warnings:
        if "; missing:" in warning and warning not in (context.get("warnings") or []):
            diagnostics.append(diagnostic(warning.split(" — ")[0], "OPENSPEC_GAP_MISSING", warning))
    for item in (context.get("artifacts") or {}).get("analytics_documentation", {}).get("requirements") or []:
        provenance = item.get("provenance") or []
        identities = [mark for mark in provenance if " — capability=" in mark and "; ### Requirement:" in mark]
        if not identities and any(_OPENSPEC_PATH.fullmatch(mark.split(" — ")[0].split(":")[0]) for mark in provenance):
            diagnostics.append(diagnostic(str(item.get("source_requirement_id", "")), "OPENSPEC_EXTRA", f"{provenance[0]} — normalized OpenSpec row has no requirement/scenario identity"))
        for mark in provenance:
            if " — capability=" not in mark or "; ### Requirement:" not in mark:
                continue
            actual.add(mark)
            row = marks.get(mark)
            if row and (item.get("digest") != row["digest"] or f"{row['path']} — {row['digest']}" not in provenance or not set(row["rename_provenance"]).issubset(provenance)):
                diagnostics.append(diagnostic(mark.split(" — ")[0], "OPENSPEC_SOURCE_MISMATCH", f"{mark} — normalized origin must retain exact source digest and rename provenance"))
    for mark in sorted(marks.keys() - actual):
        diagnostics.append(diagnostic(mark.split(" — ")[0], "OPENSPEC_MISSING", f"{mark} — missing from normalized requirement/scenario set"))
    for mark in sorted(actual - marks.keys()):
        diagnostics.append(diagnostic(mark.split(" — ")[0], "OPENSPEC_EXTRA", f"{mark} — absent from final selected specification"))
    return diagnostics


def build_context(
    project: Path,
    docs: list[Path] | None = None,
    source_files: list[Path] | None = None,
    *,
    docs_snapshot: list[dict[str, str]] | None = None,
    source_snapshot: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    project = project.resolve()
    id_re = compile_id_pattern(_project_id_pattern(project))
    if docs is not None and docs_snapshot is not None:
        raise ValueError("cannot pass docs and docs_snapshot together")
    if source_files and source_snapshot:
        raise ValueError("cannot pass source_files and source_snapshot together")
    requirements: list[dict[str, Any]] = []
    warnings: list[str] = []
    total_docs = 0
    doc_entries: list[dict[str, str]] = []
    if docs_snapshot is None:
        for doc in docs or []:
            confined = inside_unlinked(project, doc)
            if confined is None or not confined.is_file():
                one_each = "; fix: один файл или одна папка OpenSpec на каждый --docs, флаг повторяется (не через запятую)" if "," in str(doc) else ""
                raise ValueError(f"docs path must stay inside the project: {doc}{one_each}" if confined is None else f"INVALID_ARGUMENT: {doc} — нет такого файла; fix: проверьте имя и путь в --docs, от корня проекта{one_each}")
            with confined.open("rb") as stream:
                data = stream.read(_DOCS_MAX_FILE + 1)
            if len(data) > _DOCS_MAX_FILE:
                raise RequirementConflict("NEED_DOCS_LIMIT", f"docs file exceeds 256KiB: {doc}")
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as error:
                if doc_pictures.not_text(data):
                    raise ValueError(f"DOCS_ENCODING: {doc} — не текст (Word, PDF или картинка); fix: {doc_pictures.NOT_TEXT_FIX}") from error
                raise ValueError(f"DOCS_ENCODING: docs file is not UTF-8: {doc}; fix: сохрани документ в UTF-8 и повтори scan") from error
            doc_entries.append(
                {
                    "path": confined.relative_to(project).as_posix(),
                    "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
                    "content": text,
                }
            )
    else:
        doc_entries = docs_snapshot
    normalized_rows: list[tuple[str, str, str, str]] = []
    openspec_entries: list[dict[str, str]] = []
    openspec_provenance: dict[tuple[str, str, str, str], list[str]] = {}
    lines: dict[tuple[str, str, str, str], int] = {}
    for entry in doc_entries:
        rel = entry.get("path")
        digest = entry.get("sha256")
        text = entry.get("content")
        if not isinstance(rel, str) or not isinstance(digest, str) or not isinstance(text, str):
            raise ValueError("docs snapshot row is invalid")
        data = text.encode("utf-8")
        if digest != "sha256:" + hashlib.sha256(data).hexdigest():
            raise ValueError(f"docs snapshot digest does not match content: {rel}")
        if entry.get("context"):  # change only: the other spec.md and the proposal give the neighbours — no document of the run, no size of the documents
            openspec_entries.append(entry)
            continue
        if len(data) > _DOCS_MAX_FILE:
            raise RequirementConflict("NEED_DOCS_LIMIT", f"docs file exceeds 256KiB: {rel}")
        total_docs += len(data)
        if total_docs > _DOCS_MAX_TOTAL:
            raise RequirementConflict("NEED_DOCS_LIMIT", "docs snapshot exceeds 1MiB")
        if _OPENSPEC_PATH.fullmatch(rel.replace("\\", "/")) or rel.replace("\\", "/").startswith("openspec/changes/archive/"):
            openspec_entries.append(entry)
            continue
        if openspec_context_only(rel.replace("\\", "/")):
            warnings.append(f"{rel} — OpenSpec контекст (proposal/design/tasks), не требования: строк требований из него нет")
            continue
        rows = extract_inventory(text, id_re)
        for row in rows:
            snippet = str(row.get("text") or row["title"])
            normalized_rows.append((_compare_key(rel.replace("\\", "/")), digest, snippet, _norm(row["title"])))
            lines[normalized_rows[-1]] = text.count("\n", 0, max(text.find(snippet), 0)) + 1  # the line of the section: the order of a plain document and its provenance ``path:line``

    openspec_rows, openspec_warnings = _openspec_rows(openspec_entries, beside=_has_plain(doc_entries))
    warnings.extend(openspec_warnings)
    at: dict[tuple[str, str, str, str], int] = {}  # the line of an OpenSpec row: it orders the row and is no ``path:line`` mark of its own
    for row in openspec_rows:
        key = (_compare_key(row["path"]), row["digest"], row["text"], row["name"])
        normalized_rows.append(key)
        openspec_provenance[key] = _openspec_marks(row) + row["rename_provenance"]
        at[key] = row["line"]

    # Snapshot order is not provenance. Collect/dedupe/sort the complete normalized set
    # before assigning any generated SREQ ID, so a resumed/controller-provided snapshot
    # has exactly the same identity as an equivalent CLI snapshot.
    deduped_rows = sorted(set(normalized_rows), key=lambda row: (row[0], row[1], lines.get(row, 0) or at.get(row, 0), _compare_key(row[2]), row[2], row[3]))
    for index, (rel, digest, snippet, title) in enumerate(deduped_rows, start=1):
        req_id = _source_requirement_id(index)
        mark = f"{rel} — {_nfc(title)}: {_nfc(snippet)}"
        digest_mark = f"{rel} — {digest}"
        item = {
            "source_requirement_id": req_id,
            "display_order": len(requirements) + 1,
            "text": snippet,
            "provenance": ([f"{rel}:{lines[(rel, digest, snippet, title)]}"] if (rel, digest, snippet, title) in lines else []) + [mark, digest_mark] + openspec_provenance.get((rel, digest, snippet, title), []),
            "digest": digest,
        }
        requirements.append(item)
    sources: list[str] = []
    snapshot_entries = source_snapshot if source_snapshot is not None else None
    if snapshot_entries is None:
        for path in source_files or []:
            confined = inside_unlinked(project, path)
            if confined is None or not confined.is_file():
                continue
            rel = confined.relative_to(project).as_posix()
            text = confined.read_text(encoding="utf-8", errors="replace")
            snapshot_entries = (snapshot_entries or []) + [{"path": rel, "sha256": "", "content": text}]
    for entry in snapshot_entries or []:
        rel = str(entry.get("path") or "")
        text = str(entry.get("content") or "")
        handles = extract_handles(text)
        if not handles:
            sources.append(f"{rel} — source observed")
            continue
        for handle in handles:
            sources.append(f"{rel} — {handle}")
    status = "ok" if requirements else "NEED_DOCS"
    if not requirements:
        warnings.append("no system analytics; pass --docs. Refusing to invent business cases from code. — NEED_DOCS")
    if not sources:
        sources = ["(none) — no authorized source files"]
    else:
        sources = sorted(set(sources))
    warnings = sorted(set(warnings))
    envelope = {
        "schema_version": "5.0.0",
        "stage": "context-marker",
        "artifacts": {
            "analytics_documentation": {"requirements": requirements},
            "source_code_and_diff": {"sources": sources},
        },
        "warnings": warnings,
    }
    envelope["status"] = status
    return envelope


def _skillsrc_preflight(project: Path) -> None:
    """``.skillsrc`` is read as ``scan`` reads it before a run: a directory, a link, an unreadable or a foreign file is ``SKILLSRC_UNREADABLE``, a broken one is its own refusal."""
    from tools.skillsrc_manifest import load_skillsrc, skillsrc_file_problem  # only the command of this module reads the file

    path = project / ".skillsrc"
    if (problem := skillsrc_file_problem(path)) is not None:
        raise HostStop("SKILLSRC_UNREADABLE", problem)
    if path.is_file():
        refuse_id_pattern(load_skillsrc(path))


def _refuse_unreadable_inputs(project: Path, docs: Sequence[Path], sources: Sequence[str]) -> None:
    """The envelope takes what ``scan`` takes (C5): a document the inventory leaves out (a secret file, a folder of output) is ``TASK_DOC_OUTSIDE_CONTEXT`` with ``scan``'s own
    words — the value of the file is never read into the answer; a ``--source`` that lies outside the project or is no file is ``INVALID_ARGUMENT`` (it was left out in silence)."""
    from tools.project_inventory import task_document_problem  # only the command of this module asks the inventory

    pack = scan_skill_pack_root(project)
    for doc in docs:
        confined = inside_unlinked(project, doc)
        if confined is None or not confined.is_file():  # a path outside the project or no file (a comma-joined value, a typo): ``build_context`` names it with its own words
            continue
        relative = confined.relative_to(project.resolve()).as_posix()
        if (problem := task_document_problem(project, relative, skill_pack_root=pack)) is not None:
            raise HostStop("TASK_DOC_OUTSIDE_CONTEXT", f"документ задачи {relative} не может войти в inventory: {problem}", task_doc_fix(relative, problem), cause=task_doc_cause(problem))
    for item in sources:
        found = inside_unlinked(project, item)
        if found is None or not found.is_file():
            raise ValueError(f"INVALID_ARGUMENT: файл {item} из --source вне проекта или не найден; fix: назови файл внутри проекта или не давай флаг")


def measure(project: Path, files: Iterable[Path], role: str | None = None, *, tokens_per_byte: float = TOKENS_PER_BYTE,
            budget: int | None = None, extra_bytes: int = 0, modes: tuple[str, ...] = (),
            language_of: Callable[[], str | None] | None = None, limits: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``extra_bytes``: what a step reads beyond the listed files — bindings inside a carrier, the map of existing
    project tests before its file is written; ``modes``: the inserts of the step's rare modes (``step_modes``), part of the role it reads;
    ``language_of``: the language of the run's autotests, asked only for the number of the hint of an autotest step that does not fit."""
    from tools.step_limits import live_limits, role_files, step_budget  # at the call: a test replaces the limits there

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
        language = language_of() if language_of is not None and role in AUTOTEST_ROLES else None
        hint = (f"вход шага {total} Б больше бюджета {budget_bytes} Б: в следующий раз меньше требований за прогон (не больше {review_cap(project, role in AUTOTEST_ROLES, language, budget=budget_bytes, limits=limits)}) — "
                "документ по разделам (--docs путь#раздел); бюджет — .skillsrc limits.step_input_bytes")
    return {"bytes": total, "input_bytes": input_bytes, "role_bytes": role_bytes, "role": role, "files": len(paths),
            "tokens_est": round(total * tokens_per_byte), "tokens_per_byte": tokens_per_byte, "budget_bytes": budget_bytes,
            "fits": fits, "warning": None if fits else OVER_BUDGET, "hint": hint}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):  # the envelope carries the text of the requirements: UTF-8 like every answer, not the code page of the console (cp1251 has no «→»)
        sys.stdout.reconfigure(encoding="utf-8")
    parser = JsonArgumentParser(description="Build a context-marker envelope from docs and sources.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--docs", action="append", default=[])
    parser.add_argument("--source", action="append", default=[])
    args = parser.parse_args()
    project = Path(args.project)
    if not project.is_dir():
        emit_error(f"project not found: {project}")
        return 2
    try:
        _skillsrc_preflight(project)  # a broken ``.skillsrc`` is refused here as ``scan`` refuses it: its limits and id_pattern shape the envelope
        docs = [Path(item) for item in expand_docs(project, args.docs)]
        _refuse_unreadable_inputs(project, docs, args.source)
        envelope = build_context(project, docs, [Path(item) for item in args.source])
    except HostStop as stop:
        emit_error(f"{stop.code}: {stop}; fix: {stop.fix}")
        return 2
    except ValueError as error:
        emit_error(str(error))
        return 2
    errors = schema_diagnostics(
        {key: value for key, value in envelope.items() if key != "status"},
        _SCHEMA,
        _ROOT,
    )
    if errors and envelope.get("artifacts", {}).get("analytics_documentation", {}).get("requirements"):
        print(json.dumps({"status": "error", "errors": errors}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(envelope, ensure_ascii=False, indent=2))
    return 0 if envelope.get("status") == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
