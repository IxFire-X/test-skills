"""The documents of a run and the places in them a requirement of the markup cites: ``<path>:<line>`` of a ``provenance`` mark, ``<csv>#строка N`` for a
case of ``--cases``.  The bytes are the user's files, each only where it still is the one the journal holds; a mark of the model is a key into them and
opens nothing."""
from __future__ import annotations

import bisect
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Collection, Mapping, Sequence

from tools.build_context import counted_labels
from tools.cases_import import OUTSIDE, cases_path, hidden_bytes, read_cases, run_csv
from tools.doc_sections import headings, is_answers_file, resolve_spec, text_lines, view_name
from tools.names import DEFECT_COPY
from tools.model_records import named_docs, read_context_selection
from tools.openspec_headings import headings as openspec_headings, renames
from tools.run_store import bound_bytes, project_of, read_run, relative_to_project
from tools.scan_rules import is_source
from tools.secret_rules import quoted_line_rule

_PLACE = re.compile(r"(?P<path>.+?):(?P<line>\d+)")
_RECORD = re.compile(r"(?P<path>.+)#строка (?P<row>\d+)")
_ITEM = re.compile(r"^\s*(?:[-*+]\s|\d{1,3}[.)]\s|\|)")  # a new item of a list or a row of a table
_FENCE = ("```", "~~~")
_SCENARIO = "#### Scenario:"  # a mark of a scenario of OpenSpec: the requirement itself is cited by another one
_UNREAD = (KeyError, OSError, RuntimeError, StopIteration, TypeError, ValueError)
CHANGED_LINE = "Документ {path} изменён после начала прогона или не читается: номера требований и пометки о неясном в его строках не сверены."


def _selected(root: Path, project: Path, named: Collection[str], attempt_id: str, state: Mapping[str, Any], live: bool = False) -> dict[str, Mapping[str, Any]]:
    """Path -> the row of the context receipt of the attempt for each document of the run (the files ``--docs`` names; under ``openspec/``, or, of a run without
    ``--docs``, every file that is no source code); the first receipt that holds a path keeps it."""
    found: dict[str, Mapping[str, Any]] = {}
    for digest in dict.fromkeys(str(event["artifact_digest"]) for event in state["events"]
                                if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED"):
        try:  # as recorded: the event, the digest and the frozen inventory bind the receipt; each file is compared on its own by the caller
            rows = read_context_selection(root, attempt_id, digest, live=live)["files"]
        except _UNREAD:
            continue
        for row in rows:
            path = str(row["project_path"]).replace("\\", "/")
            if path not in found and (path in named or (path.startswith("openspec/") if named else not is_source(path))):
                found[path] = row
    return found


def run_documents(root: Path, attempt_id: str, state: Mapping[str, Any], *, live: bool = False) -> dict[str, bytes | None]:
    """Path from the project root (forward slashes) -> the bytes of each document of the run: the files ``--docs`` names, the files under ``openspec/`` of the
    context receipts — of a run without ``--docs`` (the documents of ``to_do`` go to the model) every file of them that is no source code — and the CSV of
    ``--cases`` (a value read as a password hidden in it: its lines are quoted); ``None`` for one that changed or is gone since the run started.  No file of the disk makes it raise; ``state`` is the journal's own
    (``derive_state``).  *live*: the receipt is read as the command that has just checked it read it (its read of the same command is kept): a step that checked the receipt takes it
    without the second read of the journal and the inventory; a report of a run that was edited since reads it as recorded (the default)."""
    found: dict[str, bytes | None] = {}
    try:
        root = Path(root).resolve()
        project = project_of(root)
        named, csv = set(named_docs(project, root)), cases_path(root)
        request = read_run(root)["manifest"].get("scan_request") or {}
    except _UNREAD:
        return found
    for path, row in _selected(root, project, named, attempt_id, state, live).items():
        found[path] = _bound(project, path, str(row["content_digest"]))
    if request.get("defect"):  # the description of ``--defect``: the run's copy, by the digest the manifest pins
        copy = (root / DEFECT_COPY).relative_to(project).as_posix()
        found[copy] = _bound(project, copy, str(request.get("defect_sha256")))
    if csv is not None:
        try:
            found[csv.replace("\\", "/")] = hidden_bytes(run_csv(root, next(item for item in state["attempts"] if str(item["attempt_id"]) == attempt_id))[1])
        except _UNREAD:
            found[csv.replace("\\", "/")] = None
    return found


def document_digests(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, str]:
    """Path -> the digest of the bytes each document of the run had when the run read it (the receipt's own, no file of the project is opened): the files
    :func:`run_documents` names, without the CSV of ``--cases``.  Empty where the receipts cannot be read."""
    try:
        root = Path(root).resolve()
        project = project_of(root)
        named = set(named_docs(project, root))
    except _UNREAD:
        return {}
    return {path: str(row["content_digest"]) for path, row in _selected(root, project, named, attempt_id, state).items()}


def receipt_documents(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, bytes]:
    """:func:`run_documents` without the changed and the gone ones."""
    return {path: data for path, data in run_documents(root, attempt_id, state).items() if data is not None}


def changed_documents(root: Path, attempt_id: str, state: Mapping[str, Any]) -> list[str]:
    """The files ``--docs`` names that changed or are gone since the run read them."""
    found = run_documents(root, attempt_id, state)
    if None not in found.values():
        return []
    root = Path(root).resolve()
    named = set(named_docs(project_of(root), root))  # run_documents has just read it
    return sorted(path for path, data in found.items() if data is None and path in named)


def changed_document_lines(paths: Sequence[str]) -> list[str]:
    """«Предупреждения» of the report of a closed run: a line for each document it counts no number in and reads no mark of."""
    from tools.case_projections import escape_human

    return [f"- {CHANGED_LINE.format(path=escape_human(' '.join(str(path).split())))}" for path in paths]


def _bound(project: Path, path: str, digest: str) -> bytes | None:
    try:
        return bound_bytes(project, path, digest)
    except (OSError, ValueError):
        return None


def document_lines(data: bytes) -> list[str]:
    """The lines of a document as ``<path>:<line>`` numbers them (``lines[0]`` is line 1)."""
    return text_lines(data.decode("utf-8", errors="replace").removeprefix("\ufeff"))


def section_views(project: Path, docs: Sequence[str]) -> dict[str, str]:
    """``{file name of a view: the path of its file}`` of the files *docs* (the ``--docs`` of a run) name by a section: the views ``scan`` writes in ``<run>/doc-sections``, one a file
    (``view_name``: the path and every heading named of it).  The one place that tells a view of a run from the file it is a part of."""
    specs: dict[str, list[str]] = {}
    for raw in docs:
        path, heading = resolve_spec(project, raw)
        heads = specs.setdefault(relative_to_project(Path(project).resolve(), path), [])
        if heading is not None and heading not in heads:
            heads.append(heading)
    return {view_name(path, heads): path for path, heads in specs.items() if heads}


def run_views(root: Path) -> dict[str, str]:
    """:func:`section_views` of the run in *root* by its request as the manifest holds it; empty where it names no section or does not read.  Never raises."""
    try:
        root = Path(root).resolve()
        request = read_run(root)["manifest"].get("scan_request") or {}
        return section_views(project_of(root), request.get("docs") or []) if isinstance(request, Mapping) else {}
    except (*_UNREAD, AttributeError):
        return {}


def _view_name(path: str) -> str | None:
    """The file name of *path* where it stands in a folder ``doc-sections``, else None."""
    folder, _, name = path.rpartition("/")
    return name if folder.rpartition("/")[2] == "doc-sections" else None


def place_path(path: str, views: Mapping[str, str] | None) -> str:
    """The file a path cites: where it is a view of a section this run built (a file of ``doc-sections`` that *views* names) the file of the document, else the path itself — what no
    view of the run explains is no file of a document (a view of another run, of a section the run did not take)."""
    name = _view_name(path)
    return (views or {}).get(name, path) if name is not None else path


def mark_place(mark: object, views: Mapping[str, str] | None = None) -> tuple[str, int | None]:
    """``(path, line)`` of a ``provenance`` mark — its part before « — »; the line is ``None`` where the mark names none (the path is then that whole part).  A mark of the view of a
    section (``<run>/doc-sections/<name>``, the lines are the file's) names the file of the document where *views* (:func:`run_views`) knows the view: the one translation of every reader."""
    head = str(mark).split(" — ", 1)[0].strip().replace("\\", "/")
    found = _PLACE.match(head)
    return (place_path(found["path"], views), int(found["line"])) if found else (place_path(head, views), None)


def placed(requirements: Sequence[Mapping[str, Any]], views: Mapping[str, str] | None) -> list[Mapping[str, Any]]:
    """*requirements* with each mark of a view that *views* knows written as the mark of its file (:func:`mark_place`; the words after « — » stay): a copy of a row that has one, the row itself
    otherwise; a path with backslashes gets slashes.  For a reader that takes the rows of a run as they are — the marker, the document of the plan — and asks nothing of the views."""
    rows: list[Mapping[str, Any]] = []
    for row in requirements:
        marks = row.get("provenance")
        fixed = [_placed_mark(mark, views) for mark in marks] if isinstance(marks, list) else marks
        rows.append(row if fixed == marks else {**row, "provenance": fixed})
    return rows


def _placed_mark(mark: object, views: Mapping[str, str] | None) -> object:
    text = str(mark)
    head, split, rest = text.lstrip().partition(" — ")
    plain = head.strip().replace("\\", "/")
    found = _PLACE.match(plain)
    if found is None:
        return mark
    path = place_path(found["path"], views)
    return mark if path == found["path"] and plain == head.strip() else path + plain[len(found["path"]):] + split + rest


MISSING_SHOWN = 5
_WRITTEN = re.compile(r"\w+(?:[-_]\w+)*(?:\.\d+)*")  # a word as a number of a statement is written: «O06», «FR-12.4», «1.2.3»


def missing_numbers(rows: Sequence[Mapping[str, Any]], places: Mapping[str, Sequence[tuple[int, str]]], texts: Mapping[str, str],
                    views: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """``{path, label, line}`` of the numbered statements of *places* (``build_context.label_places``) that no requirement of *rows* stands for: none cites a line of the statement
    (from its label to the next label or heading), or the heading that is its own line, and none writes its number.  A row that cites headings alone and writes no number stands
    for every statement down to the next heading (which of them, it does not say); a row that names words or a number takes no section.  Empty where the rows cannot be matched with the numbers — a row that cites neither words nor a heading and writes no number: a number is named only where the
    matching holds, never guessed."""
    lines = {path: text.split("\n") for path, text in texts.items()}
    words = {path: {number for number, line in enumerate(found, start=1) if line.strip() and not line.startswith("#")} for path, found in lines.items()}
    heads = {path: [number for number, line in enumerate(found, start=1) if line.startswith("#")] for path, found in lines.items()}
    titles = {(path, number) for path, found in heads.items() for number in found}
    first: dict[tuple[str, str], int] = {}  # (path, label) → its first line
    owners: dict[tuple[str, int], tuple[str, str]] = {}  # a line with words → the statement it is of
    for path, found in places.items():
        stops = sorted({*(line for line, _label in found), *heads[path], len(lines[path]) + 1})
        for line, label in sorted(found):
            first.setdefault((path, label), line)
            owners.update({(path, number): (path, label) for number in range(line, stops[bisect.bisect_right(stops, line)]) if number in words[path]})
    known = {label for _path, label in first}
    cited, named, own, under = set(), set(), set(), set()  # own: the headings cited; under: those whose whole section a row stands for
    for row in rows:
        marks = [mark_place(mark, views) for mark in row.get("provenance") or ()]
        places_cited = [(path, line) for path, line in marks if line in words.get(path, ())]
        headed = {place for place in marks if place in titles}
        written = known.intersection(_WRITTEN.findall(str(row.get("text") or "")))
        if not places_cited and not headed and not written:
            return []
        cited.update(owners[place] for place in places_cited if place in owners)
        named |= written
        own |= headed
        if not places_cited and not written:
            under |= headed
    for path, found in places.items():  # one pass over the statements, however many rows cite a heading
        for line, label in found:
            at = bisect.bisect_right(heads[path], line)
            if (path, line) in own or at and (path, heads[path][at - 1]) in under:
                cited.add((path, label))
    if not cited and not named:
        return []
    return [{"path": path, "label": label, "line": line} for (path, label), line in first.items() if (path, label) not in cited and label not in named]


def missing_said(missing: Sequence[Mapping[str, Any]], documents: int = 1) -> str:
    """«нет O06 (строка 25)», the file named where the run has more than one document with numbers; at most ``MISSING_SHOWN``; "" for none."""
    shown = [f"{row['label']} (строка {row['line']}{', ' + str(row['path']).rsplit('/', 1)[-1] if documents > 1 and row['path'] else ''})" for row in missing[:MISSING_SHOWN]]
    more = len(missing) - len(shown)
    return ("нет " + ", ".join(shown) + (f" и ещё {more}" if more else "")) if shown else ""


def words_about(warnings: Sequence[Any], missing: Sequence[Mapping[str, Any]]) -> list[str]:
    """The warnings of a reviewer that write a number of *missing*, as a person reads the words of a reviewer (``canonical_document.dispute_words``); at most three."""
    from tools.canonical_document import dispute_words  # up the layers only inside a function

    numbers = {row["label"] for row in missing}
    return [dispute_words([{"message": text}]) for text in warnings if isinstance(text, str) and numbers.intersection(_WRITTEN.findall(text))][:3]


_CITED = re.compile(r"(?P<path>.+?):(?P<line>\d+)(?=\s|$)")  # a place of one line, no range
_NAMED_WORDS = 4  # the first words of a statement that tell its line, where the statement goes on under it
_BESIDE = 2  # lines from an empty line or a heading to the statement the model meant


def cited_right(requirements: Sequence[Mapping[str, Any]], lines: Mapping[str, Sequence[str]]) -> list[Mapping[str, Any]]:
    """*requirements* (their marks placed) with the wrong number of a line put right: the one line of a document a requirement cites says none of its words, and exactly one line of that document
    (*lines*, by path) has the whole of its first line.  A heading, a blank line, a range and words the marking wrote in its own way stay as they are: nothing is guessed."""
    held: dict[str, tuple[list[str], dict[str, list[int]]]] = {}  # of a document: the words of each line, and the lines each word stands on

    def words(text: str) -> str:
        return " " + " ".join(re.findall(r"[^\W_]+", text.casefold())) + " "

    def having(path: str, lead: str) -> list[int]:
        """The lines of *path* that hold *lead*, two at most: looked for among the lines of its rarest word."""
        if path not in held:
            read, stand = [words(line) for line in lines[path]], {}
            for number, line in enumerate(read, start=1):
                for word in dict.fromkeys(line.split()):
                    stand.setdefault(word, []).append(number)
            held[path] = read, stand
        read, stand = held[path]
        among = min((stand.get(word, []) for word in lead.split()), key=len)
        return [number for number in among if lead in read[number - 1]][:2]

    def right(row: Mapping[str, Any]) -> Mapping[str, Any]:
        marks = row.get("provenance")
        cited = [(at, found) for at, mark in enumerate(marks) if (found := _CITED.match(str(mark))) and found["path"] in lines and not is_answers_file(found["path"])] if isinstance(marks, list) else []
        lead = words(next((line for line in str(row.get("text") or "").splitlines() if line.strip()), ""))
        if len(cited) != 1 or lead.count(" ") < 3 or len(lead) < 10:  # two words at least
            return row
        (at, found), document = cited[0], lines[cited[0][1]["path"]]
        number = int(found["line"])
        here = document[number - 1] if 0 < number <= len(document) else ""
        said, heading = words(here), here.lstrip().startswith("#")
        beside = heading or not said.strip()  # an empty line or a heading: no statement of its own, the model may have missed by a line
        if beside:
            if said.strip() and ("Requirement:" in here or lead in said):  # the heading of a requirement is its place, and so is one that says the words
                return row
        elif said in words(str(row["text"])) or lead in said or " ".join(lead.split(" ")[:_NAMED_WORDS + 1]) + " " in said:
            return row
        there = having(found["path"], lead)
        if beside:
            there = [at for at in there if abs(at - number) <= _BESIDE] if len(there) == 1 else []
        return {**row, "provenance": [*marks[:at], f"{found['path']}:{there[0]}{str(marks[at])[found.end():]}", *marks[at + 1:]]} if len(there) == 1 else row

    return [right(row) for row in requirements]


def placed_answer(root: Path, value: Any, attempt_id: str, state: Mapping[str, Any] | None) -> Any:
    """The answer of the marker as it is recorded: each mark of the requirements written as :func:`placed` writes it (the view of a section is its file, a path with backslashes has slashes) and
    its line put right (:func:`cited_right`; not without *state*), so the run, the published set and the check of the sections read the file.  Another shape stays as it is."""
    views = run_views(root)
    try:
        documentation = value["artifacts"]["analytics_documentation"]
        rows = documentation["requirements"]
    except (KeyError, TypeError):
        return value
    if not isinstance(rows, list) or not all(isinstance(row, Mapping) for row in rows):
        return value
    fixed = placed(rows, views)
    cited = {found["path"] for row in fixed if isinstance(row.get("provenance"), list) for mark in row["provenance"] if (found := _CITED.match(str(mark)))}
    if state is not None and any(not is_answers_file(path) for path in cited):  # the documents are read again only where a line of one is cited, by the receipt the command has just checked
        fixed = cited_right(fixed, {path: document_lines(data) for path, data in run_documents(root, attempt_id, state, live=True).items() if data is not None})
    return {**value, "artifacts": {**value["artifacts"], "analytics_documentation": {**documentation, "requirements": fixed}}}


def requirement_marks(requirement: Mapping[str, Any], documents: Collection[str], views: Mapping[str, str] | None = None) -> list[tuple[str, int]]:
    """Every ``(path, line)`` the ``provenance`` of a requirement cites in one of ``documents``, in its order, each once."""
    places = (mark_place(mark, views) for mark in requirement.get("provenance") or [])
    return list(dict.fromkeys((path, line) for path, line in places if line is not None and path in documents))


def mark_lines(requirements: Sequence[Mapping[str, Any]], documents: Collection[str], views: Mapping[str, str] | None = None) -> tuple[dict[str, list[int]], bool]:
    """``(path -> the lines (sorted, each once) the marks of the requirements cite in the documents, loose)``: the places the markup took something from.  A mark of the view of a
    named section (``<run>/doc-sections/<name>``, the lines are the source's) counts for its file: *views* is file name -> path.  ``loose``: a mark cites a line of a view
    that is none of *views* — what it is taken from is not known.  A pass over the marks, no document is read."""
    lines: dict[str, set[int]] = {}
    loose = False
    for requirement in requirements:
        for path, line in (mark_place(mark, views) for mark in requirement.get("provenance") or []):
            if line is None:
                continue
            loose = loose or (path not in documents and "/doc-sections/" in path)
            if path in documents:
                lines.setdefault(path, set()).add(line)
    return {path: sorted(found) for path, found in lines.items()}, loose


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[*`]", "", unicodedata.normalize("NFC", text)).split())


def recorded_from_line(text: str, lines: Sequence[str], number: int) -> bool:
    """Whether ``text`` — the wording the markup recorded — stands in the document word for word and begins on line ``number`` (of a heading: on it or on
    the first line with text after it).  Compared as NFC, without ``*`` and backquotes, runs of blanks as one."""
    if not 0 < number <= len(lines):
        return False
    last = number
    if headings(lines[number - 1]):
        last = next((at for at in range(number + 1, len(lines) + 1) if lines[at - 1].strip()), number)
    wanted, pieces, size, reach = _plain(text), [], 0, 0
    for at in range(number, len(lines) + 1):
        piece = _plain(lines[at - 1])
        if piece:
            size += len(piece) + bool(pieces)
            pieces.append(piece)
        if at <= last:
            reach = size
        elif size >= reach + len(wanted):
            break
    return bool(wanted) and 0 <= " ".join(pieces).find(wanted) < reach


def same_words(first: str, second: str) -> bool:
    """Whether two records say a requirement in the same words, as the words of a document are compared (``recorded_from_line``)."""
    return _plain(first) == _plain(second)


def holds_words(whole: str, part: str) -> bool:
    """Whether *part* stands in *whole* word for word."""
    return _plain(part) in _plain(whole)


def stands_in(text: str, documents: Mapping[str, bytes]) -> bool:
    """Whether *text* stands word for word in one of *documents* (``run_documents``)."""
    pages = [document_lines(data) for data in documents.values()]
    return any(recorded_from_line(text, page, at) for page in pages for at in range(1, len(page) + 1))


def still_written(root: Path, attempt_id: str, state: Mapping[str, Any], texts: Mapping[Any, str], records: Sequence[Mapping[str, Any]],
                  documents: Mapping[str, bytes | None] | None = None, by_number: bool = True) -> set[Any] | None:
    """Which of *texts* — requirements a run names no more — a document of that run still holds on lines none of *records*, the requirements it names, cites: word for word, or by
    the number they start with, where a line is numbered so (``counted_labels``) and no record wears the number — a record may say a requirement in other words than its line, and a
    line may be edited.  The marking did not write them down, they are not removed.  A record that cites those lines has them, in other words or in parts.  *by_number* False: those
    alone whose words stand.  None where a document of the run does not read."""
    if not texts:
        return set()
    try:
        documents = run_documents(root, attempt_id, state) if documents is None else documents
        if not documents or None in documents.values():
            return None
        pages = {path: document_lines(data) for path, data in documents.items()}
        cited, _loose = mark_lines(records, pages, run_views(root))
    except (KeyError, OSError, TypeError, ValueError):
        return None

    from tools.build_context import counted_labels  # the context is not above this module: the reader of the numbers of a document is taken where it is asked

    worn = {number_of(str(row.get("text") or "")) for row in records}
    numbered = {label for path, page in pages.items() for line, label in counted_labels("\n".join(map(unmarked, page))) if by_number and line not in cited.get(path, ())} - worn

    def unwritten(text: str) -> bool:
        found = [(path, at, next(end for end in range(at, len(page) + 1) if recorded_from_line(text, page[:end], at)))
                 for path, page in pages.items() for at in range(1, len(page) + 1) if recorded_from_line(text, page, at)]
        return bool(found) and not any(at <= line <= end for path, at, end in found for line in cited.get(path, ()))

    return {key for key, text in texts.items() if unwritten(text) or number_of(text) in numbered}


def number_of(text: str) -> str | None:
    """The number the first line of *text* starts with, as the build reads it (``document_labels``)."""
    from tools.build_context import document_labels  # as ``counted_labels`` in ``still_written``

    return next(iter(document_labels(unmarked(next(iter(text.strip().splitlines()), "")))), None)


def held_by_place(sought: Mapping[Any, str], orders: Sequence[Sequence[tuple[str, Any]]], records: Sequence[tuple[Any, Mapping[str, Any]]], documents: Mapping[str, bytes | None],
                  views: Mapping[str, str], aside: Mapping[str, Collection[int]]) -> set[Any]:
    """Which of *sought* — requirements of earlier sets a run names no more, ``{(file, number or text): text}`` — may still be in a document of *documents*, so the package calls none of
    them gone or replaced.  One with a number: a line holds that number — at its start, or as a word anywhere: in a cell of a table, within a sentence.  One whose number no line
    holds is looked for as one without a number.  One without: from the first line cited for the nearest requirement before it that this run names
    too to the last line cited for the nearest one after —
    *orders*, each earlier set as ``[(its file then, requirement)]`` in the order of its document — stands a line none of *records*, ``(requirement, record)`` of this run, says
    (``_unsaid``; *aside* — lines that are no rules of the product), or those two changed places.  Of one no set orders nothing is told.  Where a document does not read — the person
    edited or removed it after the run — every one of *sought* may still be there."""
    if not documents or None in documents.values():
        return set(sought)
    pages = {path: document_lines(data) for path, data in documents.items()}
    free = {path: _unsaid(page, path, [record for _key, record in records], views) - set(aside.get(path, ())) for path, page in pages.items()}
    at: dict[Any, dict[str, list[int]]] = {}
    for key, record in records:
        for path, line in requirement_marks(record, pages, views):
            at.setdefault(key, {}).setdefault(path, []).append(line)
    held = set()
    for key, text in sought.items():
        paths = [key[0]] if key[0] in pages else list(pages)  # a renamed file is the one there is
        if number := number_of(text):
            word = re.compile(rf"(?<![\w.-]){re.escape(number)}(?![\w-]|\.\d)")  # «FR-6» is no part of «FR-60», «FR-6.1» or «BR-FR-6»
            if any(number == number_of(line) or word.search(unmarked(line)) for path in paths for line in pages[path]):
                held.add(key)
                continue
        order = next((one for one in orders if any(name == key for _file, name in one)), [])
        for place, (file, _name) in ((place, row) for place, row in enumerate(order) if row[1] == key):
            for path in paths:
                before, after = (next((at[name][path] for theirs, name in side if theirs == file and path in at.get(name, ())), None) for side in (reversed(order[:place]), order[place + 1:]))
                first, last = min(before) if before else 0, max(after) if after else len(pages[path]) + 1  # a record may cite lines that do not stand together
                if before and after and min(after) < max(before) or any(first < line < last for line in free[path]):
                    held.add(key)
    return held


def _unsaid(page: Sequence[str], path: str, records: Sequence[Mapping[str, Any]], views: Mapping[str, str]) -> set[int]:
    """The lines of *page* that may hold a requirement none of *records* says: not one of a record — the line it cites, those its words run on to, the section of a cited requirement
    of OpenSpec —, nor blank or a ruler, a heading or the head of a table.  A line set under a cited one is a record's only where its words hold it, the mark of its item aside: a point
    of a list may be a requirement of its own."""
    titles = {at: level for at, level, _title in headings("\n".join(page))}
    said: set[int] = set()
    for record in records:
        for mark_path, line in requirement_marks(record, {path: page}, views):
            if not 0 < line <= len(page):
                continue
            last = line
            if recorded_from_line(str(record.get("text") or ""), page, line):
                last = next(end for end in range(line, len(page) + 1) if recorded_from_line(str(record.get("text") or ""), page[:end], line))
            if _HEADED.match(page[line - 1].strip()):
                last = max(last, next((at for at, level in titles.items() if at > line and level <= titles.get(line, 3)), len(page) + 1) - 1)
            said.update(range(line, last + 1))
            deeper = len(page[line - 1]) - len(page[line - 1].lstrip())
            while last < len(page) and (not page[last].strip() or len(page[last]) - len(page[last].lstrip()) > deeper):
                if holds_words(str(record.get("text") or ""), item_words(page[last])):
                    said.add(last + 1)
                last += 1

    def ruled(at: int) -> bool:  # the line under the head of a table
        row = page[at].strip() if at < len(page) else ""
        return row.startswith("|") and "-" in row and not set(row) - set("|-: ")

    return {at for at, line in enumerate(page, 1) if at not in said and at not in titles and any(map(str.isalnum, line)) and not (line.strip().startswith("|") and ruled(at))}


def item_words(line: str) -> str:
    """The words of a line of a list, without the mark of its item: «-», «*», «+», «2.», «1.1.», «3)»."""
    mark, _space, words = line.lstrip(" \t>").partition(" ")
    return words if mark in ("-", "*", "+") or mark.endswith((".", ")")) and mark[:-1].replace(".", "").isdigit() else line


def unmarked(line: str) -> str:
    """*line* without the marks of markdown before it and the stars in it: the number of a requirement is read from such a line."""
    return line.lstrip(" \t>#*-").replace("*", "")


_HEADED = re.compile(r"### Requirement: ([^\n]+)")


def text_before_rename(requirement: Mapping[str, Any], texts: Mapping[str, Sequence[str]]) -> str | None:
    """The wording of a requirement of OpenSpec under the name its specification still has, where the change renames it: the code puts the new name into the heading, so the record
    itself stands on no line of the specification.  Only a rename written in a delta of *texts* counts, as the composition reads it; None for any other requirement."""
    headed = _HEADED.match(str(requirement["text"]))
    if headed is None:
        return None
    new = headed.group(1)
    for mark in map(str, requirement.get("provenance") or []):
        path, found, names = mark.partition(" — RENAMED Requirement: ")
        if not found or path not in texts or not names.endswith(f" -> {new}"):
            continue
        old, delta = names.removesuffix(f" -> {new}"), "\n".join(texts[path])
        found_here = openspec_headings(delta)
        listed = [pair for index, item in enumerate(found_here) if item.kind == "section" and item.name == "RENAMED Requirements" for pair in renames(delta, found_here, index)]
        if (("FROM", old), ("TO", new)) in zip(listed, listed[1:]):
            return f"### Requirement: {old}" + str(requirement["text"])[headed.end():]
    return None


def quoted_place(requirement: Mapping[str, Any], known: Collection[str], csv: str | None = None) -> tuple[str, int | None, int | None] | None:
    """``(path, line, record)`` of the mark :func:`requirement_source` quotes — the first that cites a line or a record of a document of ``known`` (of
    OpenSpec: the first that is no scenario; of ``csv``, the CSV of cases this run imports: a record only, never a line of the file — any other document, a table
    of ``--docs`` in ``.csv`` too, is quoted by its line); ``None`` where no mark does."""
    places = []
    for mark in map(str, requirement.get("provenance") or []):
        path, line = mark_place(mark)
        record = _RECORD.fullmatch(path) if line is None else None
        if record and record["path"] in known:
            places.append((_SCENARIO in mark, record["path"], None, int(record["row"])))
        elif line is not None and path in known and path != csv:  # a line of the CSV of cases is never quoted: only the cells the package reads are (a record)
            places.append((_SCENARIO in mark, path, line, None))
    return next((place for place in places if not place[0]), places[0])[1:] if places else None


def line_key(source: Mapping[str, Any]) -> tuple[str, int] | None:
    """The line of a document a requirement stands on, by its ``requirement_source``: what a person counts as one requirement (the page has one row and one number «№ n» a line), however many
    rows the marking made of it; None where it cites no line — such a row is a requirement by itself."""
    line = source["lines"][0] if source["lines"] else None
    return (str(source["path"]), line) if line and source["path"] else None


def holds_mark(text: str, mark: str) -> bool:
    """Whether *text* holds *mark* as a whole word: not as a part of a longer word or of a longer mark (``U01`` in «U01-2»)."""
    at = 0
    while (start := text.find(mark, at)) >= 0:
        end = start + len(mark)
        if not (start and (text[start - 1].isalnum() or text[start - 1] in "_-")) and not (end < len(text) and (text[end].isalnum() or text[end] in "_-")):
            return True
        at = start + 1
    return False


def counted_pairs(pairs: Sequence[Mapping[str, Any]], requirements: Sequence[Mapping[str, Any]], documents: Mapping[str, bytes | None], csv: str | None = None) -> tuple[int, int, int]:
    """The one count of the disagreements of the code and the document of a run, for the pause, the file of questions and the report: ``(disagreements, requirements of the document they stand
    on, requirements of the document)``, a requirement being a line (:func:`line_key`).  *pairs*: the notes of kind ``pair``; *requirements*: the rows of the marking, the ones left out of the
    plan among them; *documents*: path -> bytes, None for a document that is no longer there.  A number of a pair that is no row is the rows whose words hold it, else itself.  A requirement of
    an export (``OUTSIDE``) is one of the count only where a disagreement stands on it, as in the report."""
    found = {path: data for path, data in documents.items() if data is not None}
    unread = [path for path in documents if path not in found]
    place = {str(row["source_requirement_id"]): line_key(requirement_source(row, found, unread=unread, csv=csv)) or str(row["source_requirement_id"]) for row in requirements}

    def held(token: str) -> list[Any]:
        rows = [token] if token in place else [str(row["source_requirement_id"]) for row in requirements if token and holds_mark(str(row.get("text") or ""), token)]
        return [place[sid] for sid in rows] or [token]

    on = {at for pair in pairs for token in dict.fromkeys(pair.get("numbers") or [pair.get("number")]) for at in held(str(token or ""))}
    own = {at for sid, at in place.items() if not sid.startswith(OUTSIDE)}
    return len(pairs), len(on), len(own | on) if own else len(set(place.values()) | on)


def requirement_source(requirement: Mapping[str, Any], documents: Mapping[str, bytes], other_lines: Mapping[str, Collection[int]] | None = None,
                       unread: Collection[str] = (), csv: str | None = None) -> dict[str, Any]:
    """What of the user's documents a requirement was taken from: ``{path, lines: (first, last) | None, record: N | None, text: str | None,
    missing: None | "no_line" | "csv_line" | "empty" | "unreadable"}``.  The first mark that cites a document of the run (of OpenSpec: the first that is no scenario).
    ``text`` is the document's own, whole — no cut, no escaping, and a password of a cell of a CSV of cases stands as ``<пароль>`` there
    (``read_cases``; a document the secret rules read as one is no document of the run): the paragraph from the cited line (of a heading: its title, « — »
    and the next paragraph), of a record of the CSV its objective, else its name.  ``other_lines`` (path -> lines other requirements cite) also ends the
    paragraph; ``unread`` — documents of the run whose bytes are no longer there; ``csv`` — the CSV of cases the run imports (``cases_path``), whose line is no place.
    Nothing of the markup but the marks is read; never raises."""
    known = {*documents, *unread}
    place = quoted_place(requirement, known, csv)
    if place is None:
        cited = [(path, line) for path, line in map(mark_place, requirement.get("provenance") or []) if path in known]
        csv_line = next((path for path, line in cited if line is not None and path == csv), None)
        return _source(csv_line or next((path for path, _line in cited), None), missing="no_line" if csv_line is None else "csv_line")
    path, line, row = place
    if path not in documents:
        return _source(path, lines=None if line is None else (line, line), record=row, missing="unreadable")
    if row is not None:
        return _record(path, documents[path], row)
    lines = document_lines(documents[path])
    if not 0 < line <= len(lines) or not lines[line - 1].strip():
        return _source(path, lines=(line, line), missing="empty")
    last, text = _block(lines, line, set((other_lines or {}).get(path, ())) - {line})
    return _source(path, lines=(line, last), text=text)


def _source(path: str | None, *, lines: tuple[int, int] | None = None, record: int | None = None, text: str | None = None,
            missing: str | None = None) -> dict[str, Any]:
    return {"path": path, "lines": lines, "record": record, "text": text, "missing": missing}


def _record(path: str, data: bytes, row: int) -> dict[str, Any]:
    try:
        case = next((item for item in read_cases(data) if item["row"] == row), None)
    except _UNREAD:
        return _source(path, record=row, missing="unreadable")
    text = "" if case is None else case["objective"] if case["objective"].strip() else case["title"]  # the rule of the requirements code makes of a CSV
    text = " ".join(line.strip() for line in text.splitlines() if line.strip())
    return _source(path, record=row, text=text) if text else _source(path, record=row, missing="empty")


@lru_cache(maxsize=16)
def _breaks(text: str) -> tuple[list[tuple[int, int, str]], list[tuple[int, str]]]:
    """The headings and the numbered requirements of a document — found once a document, not once a requirement."""
    return headings(text), counted_labels(text)


def _block(lines: Sequence[str], number: int, stop: set[int]) -> tuple[int, str]:
    """``(last line, text)`` of what starts at line ``number``."""
    found, labels = _breaks("\n".join(lines))
    titles = {at: title for at, _level, title in found}
    stop = stop | set(titles) | {at for at, _label in labels}
    if number not in titles:
        return _paragraph(lines, number, stop)
    start = next((at for at in range(number + 1, len(lines) + 1) if lines[at - 1].strip()), None)
    if start is None or start in titles or lines[start - 1].lstrip().startswith(_FENCE):
        return number, titles[number]
    last, body = _paragraph(lines, start, stop)
    return last, f"{titles[number]} — {body}"


def _paragraph(lines: Sequence[str], number: int, stop: set[int]) -> tuple[int, str]:
    """The lines from ``number`` up to a blank one, a line of ``stop`` (a heading, a numbered requirement), a new item or row, or a code fence."""
    last = number
    while last < len(lines):
        later = lines[last]
        if not later.strip() or last + 1 in stop or _ITEM.match(later) or later.lstrip().startswith(_FENCE):
            break
        last += 1
    return last, " ".join(line.strip() for line in lines[number - 1:last])


# Where a mark of an unclear place stands: in the line of the document the requirement was taken from, only in the record the marker made of it, or in a line that cannot be read.
ORIGIN_MARKER, ORIGIN_UNSEEN = "marker", "unseen"  # the third origin, the document's own, is the absence of a key: reports that name none say «в тексте», as they always did


def _flat(text: object) -> str:
    return " ".join(str(text).split()).casefold()


def mark_origins(requirements: Sequence[Mapping[str, Any]], marks: Mapping[str, str], texts: Mapping[str, str]) -> dict[str, str]:
    """``{requirement: "document" | "marker" | "unseen"}`` for each requirement of *marks* (requirement -> the mark found): ``document`` where the mark stands in the lines the requirement was
    taken from (the paragraph of its cited line, not the heading above it), ``marker`` where those lines are read and have not the words, ``unseen`` where they cannot be read.  *texts*: path -> the
    text of the document as the receipts hold it.  The words of the mark are compared as one run of words in either case of the letters."""
    if not marks:
        return {}
    documents = {path: text.encode("utf-8") for path, text in texts.items()}
    cited: dict[str, set[int]] = {}
    for row in requirements:
        place = quoted_place(row, documents)
        if place is not None and place[1] is not None:
            cited.setdefault(place[0], set()).add(place[1])
    found = {}
    for row in requirements:
        sid = str(row["source_requirement_id"])
        if sid in marks:
            text = requirement_source(row, documents, cited)["text"]
            found[sid] = ORIGIN_UNSEEN if text is None else "document" if _flat(marks[sid]) in _flat(text) else ORIGIN_MARKER
    return found


def mark_said(mark: str, origin: str | None = None, many: bool = False) -> str:
    """Where a mark of unset stands, in the words of the pause, the report and the page: the document's own mark «в тексте «X»», the one only the marker wrote — named as the marker's, with what
    the line of the document lacks, the one of a line that cannot be read — as the record's.  *many*: the words over a group of requirements (the lines of the document, not the line)."""
    lines = "в строках документа" if many else "в строке документа"
    if origin == ORIGIN_MARKER:
        return f"разметка пометила неясным («{mark}»; {lines} этих слов нет)" if many else f"разметка пометила неясным: «{mark}» ({lines} этих слов нет)"
    if origin == ORIGIN_UNSEEN:
        return f"в записи разметки «{mark}» ({'строки документа не прочитаны' if many else 'строка документа не прочитана'})"
    return f"в тексте «{mark}»" if mark else "в тексте помечено неясным"


def doubt_said(row: Mapping[str, Any]) -> str:
    """The words of a doubt of the marker's text (a row of ``unclear_of`` with a ``mark``) for the questions and the page: the mark of the document as it was said, the marker's own named."""
    mark, origin = row["mark"], row.get("origin")
    if origin == ORIGIN_MARKER:
        return mark_said(mark, origin)
    return f"в записи разметки отмечена неясность («{mark}»)" if origin == ORIGIN_UNSEEN else f"в тексте требования отмечена неясность («{mark}»)"


def named_line(row: Mapping[str, Any]) -> str:
    """«From the section (the file) … no requirement was taken»; a name of a section the rules read as a secret is not shown."""
    if not row["section"]:
        return f"Из файла {row['path']} не взято ни одного требования."
    title = "названного раздела" if quoted_line_rule(Path(str(row["path"])).suffix, str(row["heading"])) else f"раздела «{row['heading']}»"
    return f"Из {title} файла {row['path']} не взято ни одного требования."
