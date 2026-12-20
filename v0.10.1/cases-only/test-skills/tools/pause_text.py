"""What the human is shown when the run stops after the marking: the questions of the document, one item each, in words a person reads without us.

An item is a line of the user's own document (its place, its start), what the marking found unclear and its question: two lines.  The place where the answer goes — the end of the line — and
the phrase to put there are the agent's (``pause_items``), not the human's reading; ``{…}`` is the human's own word, never a default of ours, and a phrase is only for a status and a text: any other
answer is a sentence the agent writes from the question and the answer.  The pool is the gaps and the marks of «unset» the code found, and the questions of the marking (a pair has
its answer in the document: it is no item; a question of the environment — an address, a port, an account — stays in ``questions-for-analyst.md``).  The order is the group (a gap, a mark, a
status, a text, the rest), a status the code answers with 5xx first, then the order of the document; seven items at once and twenty for «покажи все».  Code only: nothing is written, no model is called."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

from tools import cases_import
from tools.marker_notes import marker_notes, question_theme, says_5xx
from tools.requirement_lines import document_lines, quoted_place, requirement_source, run_documents
from tools.requirements_file import named_line
from tools.run_store import project_of
from tools.scope_pause import gap_rows, requirements_of, unclear_of
from tools.secret_rules import quoted_line_rule

AT_ONCE = 7  # items shown at once; the rest by the word «покажи все»
ALL = 20  # items of «покажи все»; the rest are in questions-for-analyst.md
START_LIMIT = 80  # characters of the start of a line
TAIL_LIMIT = 60  # characters of the end of a line the phrase goes after
FIRST = "Прежде чем писать кейсы, есть вопросы к документу."
FIRST_NONE = "Разметка готова: посмотрите, что взято в требования."  # a pause with no question does not open with «есть вопросы»
NO_STOP = "Остановки нет: дальше — план."
NAMED_DO = "Добавьте требования в раздел или скажите «продолжай»."  # a stop with no question: what to do is said in a line
HOW = "Ответьте на то, что знаете, — парой слов. «Не знаю» — пропуск: кейс проверит только то, что документ называет."
BY_NUMBERS = "Можно по номерам: „1 — 409, 2 — не знаю“."
FILE = "questions-for-analyst.md"
NO_QUESTIONS = "Вопросов к документу нет: скажите «продолжай» или назовите требования, которые исключить."
NOT_AS_IN_CODE = ("Ответ «как в коде» не принимаем: код мог быть неправ. Правку в документ вносит ваш агент с вашего согласия; "
                  "если документ — копия из другой системы, внесите правку и там.")
OR_EXCLUDE = "Если хотите не отвечать, а исключить требования или продолжить как есть — так и скажите."
SECRET_LINE = "(строка не показана: в ней похоже на секрет)"
NO_PLACE = "Место в документе не названо"
GROUPS = (("gap", "Нет результата, который можно проверить"), ("tbd", "Помечено как неясное"), ("статус", "Каким статусом отвечать"), ("текст", "Каким текстом отвечать"), ("другое", "Другое"))
PHRASES = {"статус": ("Статус ответа — {…}.", "The response status is {…}."), "текст": ("Текст ответа — «{…}».", "The response text is “{…}”.")}  # «ответа», not «отказа»: a repeated call may answer 200
ENVIRONMENT = frozenset({"порт", "порта", "порту", "порте", "порты", "хост", "хоста", "хосту", "хосте", "окружение", "окружения", "окружении", "окружению",
                         "стенд", "стенда", "стенду", "стенде"})  # whole words of a question about the place the run goes in, not the document
ENVIRONMENT_PAIRS = (("адрес", ("сервер", "стенд", "сервис", "хост")), ("учётн", ("запис",)), ("учетн", ("запис",)))  # a word and the word after it: «адрес сервера», «учётная запись»
LINE_STOPS = ".,;:!?()«»\"'"
LABEL_SKIPS = " -*+#>|"  # what stands before the mark of a requirement in a list, a table, a heading
LABEL_STOPS = ".:;)(|*_`"
LABEL_LIMIT = 12  # characters of a mark: «FR-02», «O07», «2.2.4»
NAME_CHARS = "_=/()[]{}<>@#"  # a word with one of these is a name of the code or of a field, not a word of a sentence
CODES = ("SREQ-", "CREQ-")
CASES = "TC-B"
MORE = "Ещё:"  # the line of the other questions of the requirement an item is


def is_russian(text: str) -> bool:
    """The language of a line of the document: Russian where it has a Cyrillic letter, else English."""
    return any("а" <= char <= "я" or char == "ё" for char in text.casefold())


def shown_line(path: str, text: str) -> str | None:
    """The line of a document as a person may be shown it, its blanks folded; ``None`` where the rules read it as a secret."""
    line = " ".join(text.split())
    return None if quoted_line_rule(Path(path).suffix, line) else line


def label_of(line: str) -> str:
    """The mark a document puts at the start of a requirement («O07.», «FR-02:», «2.2.4.») — its first word, where it is short and has a digit; empty where there is none."""
    words = line.lstrip(LABEL_SKIPS).split(None, 1)
    first = words[0].strip(LABEL_STOPS) if words else ""
    return first if first and len(first) <= LABEL_LIMIT and any(char.isdigit() for char in first) else ""


def place_words(label: str, line: int, path: str, here: str) -> str:
    """A requirement the person can find: «O07 (строка 25)», without a mark «строка 25»; of another document the path goes first.  It is no case: it does not bend."""
    where = f"строка {line}" if path == here else f"{path}, строка {line}"
    return f"{label} ({where})" if label else where


def requirements_count(count: int) -> str:
    """«3 требования с вопросами»: what the list leaves out is counted in requirements (an item is one requirement), in the right case."""
    last, tens = count % 10, count % 100
    return f"{count} " + ("требование" if last == 1 and tens != 11 else "требования" if 2 <= last <= 4 and not 12 <= tens <= 14 else "требований") + " с вопросами"


SECRET_WORDS = "(слова не показаны: в них похоже на секрет)"


def shown_words(text: Any) -> str:
    """The words of a note of the marking as they leave it — the pause, the JSON of ``status`` and ``prepare``, the draft and the report of the questions: the one rule of the secrets
    (``quoted_line_rule``) is asked of the words, and the words it reads as a secret are not shown."""
    said = str(text)
    return SECRET_WORDS if quoted_line_rule("", said) else said


def _words(text: str, own: str, named: Callable[[str], str | None]) -> str:
    """The marking's words for a person: a number of ours in them becomes «это требование», the mark and the line of the other requirement (*named*; «другое требование» where its place is
    not known), «один из кейсов»; the words a rule reads as a secret are not shown."""
    said = []
    for word in str(text).split():
        core = word.strip(LINE_STOPS)
        if core.startswith(CODES):
            word = word.replace(core, "это требование" if core == own else named(core) or "другое требование")
        elif core.startswith(CASES):
            word = word.replace(core, "один из кейсов")
        said.append(word)
    return shown_words(" ".join(said))


def _capital(text: str) -> str:
    """The text with a capital first letter — but not where it starts with the name of a field or of a thing of the code (``createdAt``, ``unique_author_slug``, ``limit=0``), or with a
    Latin word in a Russian sentence (``tag, author``): the capital would make another name of it."""
    first = (text.split(None, 1) or [""])[0]
    named = any(char.isupper() for char in first[1:]) or any(char in first for char in NAME_CHARS) or (first[:1].isascii() and is_russian(text))
    return text if named else text[:1].upper() + text[1:]


def _stop(text: str) -> str:
    """The first half of an item ends its sentence: a full stop, unless the words end with «?» or «!» already."""
    said = text.rstrip()
    return said if said.endswith(("?", "!")) else said.rstrip(".") + "."


def _said(unclear: str, ask: str) -> str:
    """What is unclear and the question, as one run of words: the sentence of the first, then the second."""
    return f"{_stop(_capital(unclear))} {_capital(ask)}" if unclear else _capital(ask)


def _start(text: str) -> str:
    return text if len(text) <= START_LIMIT else text[:START_LIMIT].rsplit(" ", 1)[0].rstrip(" ,;:—-") + "…"


def _tail(text: str) -> str:
    if len(text) <= TAIL_LIMIT:
        return text
    cut = text[-TAIL_LIMIT:]
    return "…" + (cut.split(" ", 1)[1] if " " in cut and not text[-TAIL_LIMIT - 1].isspace() else cut)


def environment(note: Mapping[str, Any]) -> bool:
    """A question of the marking about the place the run goes in — a server address, a port, a host, an account to enter with, the stand — and not about what the product does: it stays in
    the file.  Whole words (a field «адрес владельца», a «портал», the length of a password are the document's)."""
    words = [word.strip(LINE_STOPS) for word in f"{note['topic']} {note['ask']}".casefold().split()]
    return any(word in ENVIRONMENT or any(word.startswith(first) and at + 1 < len(words) and words[at + 1].startswith(after) for first, after in ENVIRONMENT_PAIRS)
               for at, word in enumerate(words))


def _from_code(source: str, local: Collection[str]) -> bool:
    """A question of the marking is bound to the place it was asked about, ``SREQ-0001 (path:line)``: a file the run does not hold as a document of the human is code (a file with a
    mark ``#section`` is its path before the mark); a question that names no place is the human's own words."""
    path = source.rpartition("(")[2].rstrip(")").rpartition(":")[0].split("#", 1)[0]
    return bool(path) and path not in local


def _pool(marker: Mapping[str, Any], gaps: Sequence[Mapping[str, Any]], order: Mapping[str, int], local: Collection[str] = (), only: Collection[str] | None = None) -> list[dict[str, Any]]:
    """The candidates, one for a requirement, each ``{kind, group, five, requirement, unclear, ask, also}``, in the order of the pause: the question in the words of the document
    first (a gap, a mark, then the questions that stand on a document of the human), the others of the requirement — what the code says — in ``also``.  *only*: the requirements a
    round shows (the new ones): the questions of no other are in the pool; the rows of *gaps* are the round's own."""
    known = {str(row["source_requirement_id"]) for row in requirements_of(marker)}
    found: list[dict[str, Any]] = []
    for row in gaps:
        if not row.get("theme"):  # a theme row is a question of the marking: it comes below, with its own words
            ids = row.get("source_requirement_ids") or []
            found.append({"kind": "tbd" if row.get("cut") else "gap", "group": "tbd" if row.get("cut") else "gap", "five": False, "requirement": ids[0] if ids else "",
                          "unclear": row["missing"], "ask": row["question"], "code": False})
    for note in marker_notes(marker.get("warnings") or [], known):
        if note["kind"] != "question":
            continue
        five = says_5xx(f"{note['topic']} {note['ask']}")
        theme = question_theme(note)
        group = theme if theme in ("статус", "текст") else "статус" if five else "другое"
        if (group == "другое" and environment(note)) or (only is not None and note["number"] not in only):
            continue
        found.append({"kind": "question", "group": group, "five": five, "requirement": note["number"], "unclear": note["topic"], "ask": note["ask"], "code": _from_code(note["source"], local)})
    rank = {code: at for at, (code, _title) in enumerate(GROUPS)}
    by_requirement: dict[str, list[dict[str, Any]]] = {}
    for row in found:
        by_requirement.setdefault(row["requirement"] or f"#{len(by_requirement)}", []).append(row)  # a row that names no requirement stands alone
    merged = []
    for rows in by_requirement.values():
        rows = sorted(rows, key=lambda row: (rank[row["group"]], not row["five"]))  # the order of the marking stays inside a group
        main = next((row for row in rows if not row["code"]), rows[0])
        merged.append({**main, "five": any(row["five"] for row in rows), "also": [(row["unclear"], row["ask"]) for row in rows if row is not main]})
    return sorted(merged, key=lambda item: (rank[item["group"]], not item["five"], order.get(item["requirement"], len(order))))


def shown_requirements(marker: Mapping[str, Any], gaps: Sequence[Mapping[str, Any]], local: Collection[str] = ()) -> set[str]:
    """The requirements whose items stand among the twenty the longest text of the pause shows (``ALL``) for *marker* and the rows *gaps*: what the human could see.  The rest
    are only in ``questions-for-analyst.md``; a row that names no requirement is ``""``."""
    order = {str(row["source_requirement_id"]): at for at, row in enumerate(sorted(requirements_of(marker), key=lambda row: row.get("display_order") or 0))}
    return {str(item["requirement"]) for item in _pool(marker, gaps, order, local)[:ALL]}


def _located(source: Mapping[str, Any] | None, documents: Mapping[str, bytes]) -> bool:
    """The requirement stands on a line of a document of the run that can be read."""
    return not (source is None or source["missing"] or source["record"] is not None or source["lines"] is None or source["path"] not in documents)


def _item(at: int, row: Mapping[str, Any], documents: Mapping[str, bytes], unread: Sequence[str], cited: Mapping[str, set[int]], requirement: Mapping[str, Any] | None, csv: str | None,
          named: Callable[[str, str], str | None]) -> dict[str, Any]:
    """One item with the place of its requirement in the document and the phrase of its answer; the place is empty where the document names none.  *named*: the place of another
    requirement for a word of the marking, as seen from the path given."""
    source = requirement_source(requirement, documents, cited, unread, csv) if requirement is not None else None
    here = str(source["path"]) if source is not None and source["path"] else ""
    unclear, ask = (_words(row[key], row["requirement"], lambda code: named(code, here)) for key in ("unclear", "ask"))
    also = [_said(*(_words(text, row["requirement"], lambda code: named(code, here)) for text in pair)) for pair in row.get("also") or []]
    item: dict[str, Any] = {"n": at, "kind": row["kind"], "group": row["group"], "requirement": row["requirement"], "path": None, "line": None, "last_line": None, "quote": None,
                            "unclear": unclear, "ask": ask, "also": also, "insert_after": None, "after_block": False, "phrase": ""}
    if not _located(source, documents):
        return item
    path, (first, last) = source["path"], source["lines"]
    lines = document_lines(documents[path])
    start, end = " ".join(lines[first - 1].split()), " ".join(lines[last - 1].split())
    item.update(path=path, line=first, last_line=last)
    if shown_line(path, str(source["text"])) is not None and shown_line(path, start) is not None and shown_line(path, end) is not None:  # the whole block is judged, not the part shown
        item.update(quote=_start(start), insert_after=_tail(end))
    block = _block_end(lines, first, last)
    if block is not None:  # the end of a row of a table, of a line of a block of code is no place for a phrase: a line of its own after the block, the words of the line are not quoted
        item.update(last_line=block, insert_after=None, after_block=True)
    if row["group"] in PHRASES:  # a gap, a mark and any other question have no phrase: an answer «да» would go into the document as the word «да.»
        item["phrase"] = PHRASES[row["group"]][0 if is_russian(" ".join(lines[max(0, first - 6):last]) if block is not None else end) else 1]  # a line of code has no language of its own: the lines above it
    return item


def _block_end(lines: Sequence[str], first: int, last: int) -> int | None:
    """The last line of the block of code (between two fences) or of the table (rows that begin with ``|``) that the lines *first*–*last* touch; None for a line of plain text.  One pass
    over the lines up to *last*; a block of code that is not closed goes to the end of the document."""
    fence: tuple[str, int] | None = None
    for number, line in enumerate(lines, start=1):
        if fence is None and number > last:
            break
        word = line.strip()
        if fence is None:
            if word[:3] in ("```", "~~~"):
                fence = (word[0], len(word) - len(word.lstrip(word[0])))
        elif word.startswith(fence[0] * fence[1]) and not word.strip(fence[0]):
            if number >= first:  # the fence was opened at *last* or before: the block is touched
                return number
            fence = None
    if fence is not None:
        return len(lines)
    end = last
    if lines[end - 1].lstrip().startswith("|"):
        while end < len(lines) and lines[end].lstrip().startswith("|"):
            end += 1
        return end
    return None


def render(items: Sequence[Mapping[str, Any]], reasons: Sequence[str], requirements_file: str | None, more: int, *, show_all: bool = False, in_file: bool = True,
           named: Sequence[str] = ()) -> str:
    """The text for the human: what stopped the run, how to answer, the items by group (each is two lines), the rest.  *in_file*: ``questions-for-analyst.md`` holds the rest."""
    lines = [FIRST if items else FIRST_NONE, *([f"Остановка: {'; '.join(reasons)}."] if reasons else [])]
    if requirements_file is not None:
        lines.append(f"Что взято в требования — {requirements_file}.")
    if named:  # the sections the human named and nothing was taken from: a line each, and what to do about it
        lines += [*named, NAMED_DO]
    if not items:
        return "\n".join(lines if named else [*lines, NO_QUESTIONS])
    lines += [HOW, BY_NUMBERS]
    title = {code: name for code, name in GROUPS}
    shown = None
    for item in items:
        if item["group"] != shown:
            shown = item["group"]
            lines += ["", title[shown]]
        place = f"Строка {item['line']}, {item['path']}: " + (f"«{item['quote']}»" if item["quote"] is not None else SECRET_LINE) if item["line"] is not None else NO_PLACE
        lines += [f"{item['n']}. {place}", f"   {_said(str(item['unclear']), str(item['ask']))}", *([f"   {MORE} {' '.join(item['also'])}"] if item.get("also") else [])]
    if more:
        rest = f"Ещё {requirements_count(more)}"
        lines += ["", (f"{rest}: откройте {FILE}." if in_file else f"{rest} не показаны.") if show_all
                  else (f"{rest}: скажите «покажи все» или откройте {FILE}." if in_file else f"{rest}: скажите «покажи все».")]
    return "\n".join([*lines, "", NOT_AS_IN_CODE, OR_EXCLUDE])


def no_stop(drafted: bool) -> str:
    """What ``prepare --stage scope`` says where no stop is in force (no reason, ``--no-pause``, or a round that lifted it): the next step is the plan; *drafted* — the questions are in the file."""
    return NO_STOP + (f" Вопросы к документу — в {FILE}." if drafted else "")


def build(root: Path, attempt_id: str, state: Mapping[str, Any], marker: Mapping[str, Any], reasons: Sequence[str], gaps: Sequence[Mapping[str, Any]], drafted: bool = False,
          empty: Sequence[Mapping[str, Any]] = (), only: Collection[str] | None = None) -> dict[str, Any]:
    """The words of the stop of the run in *root*: its documents as the receipts of the run hold them (``run_documents``), then ``compose``.  *drafted*: ``questions-for-analyst.md`` was
    written; the texts name it where it holds what they leave out.  *only*: the requirements whose questions a round shows (the others were seen); None — all."""
    found = run_documents(root, attempt_id, state, live=True)  # the receipt the step has just read: the read of the command is kept, no second one
    csv = (cases_import.cases_path(root) or "").replace("\\", "/") or None
    file = root / "requirements.md"
    try:
        shown = file.relative_to(Path(project_of(root)).resolve()).as_posix() if file.is_file() else None  # from the root of the project: no path of the machine
    except ValueError:
        shown = file.name if file.is_file() else None
    return compose(marker, reasons, gaps, {path: data for path, data in found.items() if data is not None}, [path for path, data in found.items() if data is None], csv, shown, drafted, empty, only)


def compose(marker: Mapping[str, Any], reasons: Sequence[str], gaps: Sequence[Mapping[str, Any]], documents: Mapping[str, bytes], unread: Sequence[str], csv: str | None, shown: str | None,
            drafted: bool = False, empty: Sequence[Mapping[str, Any]] = (), only: Collection[str] | None = None) -> dict[str, Any]:
    """``pause_text`` (seven items at most), ``pause_text_all`` (twenty at most, only where there are more than seven) and ``pause_items`` (for the agent: each item with its requirement,
    its place and its phrase, as many as the longer text shows).  *documents*: path -> bytes of the documents of the run; *shown*: the path of the file of the requirements as the human sees it."""
    requirements = sorted(requirements_of(marker), key=lambda row: row.get("display_order") or 0)
    order = {str(row["source_requirement_id"]): at for at, row in enumerate(requirements)}
    cited: dict[str, set[int]] = {}
    for requirement in requirements:
        place = quoted_place(requirement, documents, csv)
        if place is not None and place[1] is not None:
            cited.setdefault(place[0], set()).add(place[1])
    by_code = {str(row["source_requirement_id"]): row for row in requirements}

    def named(code: str, here: str) -> str | None:
        """The place of another requirement: its mark (the first word of its line) and the line."""
        requirement = by_code.get(code)
        source = requirement_source(requirement, documents, cited, unread, csv) if requirement is not None else None
        if not _located(source, documents):
            return None
        path, line = str(source["path"]), source["lines"][0]
        text = " ".join(document_lines(documents[path])[line - 1].split())
        return place_words(label_of(text) if shown_line(path, text) is not None else "", line, path, here)

    pool = _pool(marker, gaps, order, {*documents, *unread}, only)
    items = [_item(at, row, documents, unread, cited, by_code.get(row["requirement"]), csv, named) for at, row in enumerate(pool[:ALL], 1)]
    listed = {str(row["source_requirement_id"]) for row in unclear_of(marker)} | {str(sid) for row in gap_rows(marker) for sid in row["source_requirement_ids"]}  # what the file holds

    def in_file(left: Sequence[Mapping[str, Any]]) -> bool:
        return drafted and all(row["requirement"] in listed for row in left)

    lines = [named_line(row) for row in empty if row["section"]]  # the sections named and nothing taken from
    view = {"pause_text": render(items[:AT_ONCE], reasons, shown, max(len(pool) - AT_ONCE, 0), in_file=in_file(pool[AT_ONCE:]), named=lines), "pause_items": items}
    if len(pool) > AT_ONCE:
        view["pause_text_all"] = render(items, reasons, shown, len(pool) - len(items), show_all=True, in_file=in_file(pool[ALL:]), named=lines)
    return view
