"""What the human is shown when the run stops after the marking: the questions of the document, one item each, in words a person reads without us.

An item is a line of the user's own document (its place, its start), what the marking found unclear, its question and the place where the answer goes — the end of the line — with the
phrase to put there; ``{…}`` is the human's own word, never a default of ours.  The pool is the gaps and the marks of «unset» the code found, and the questions of the marking (a pair has
its answer in the document: it is no item; a question of the environment — an address, a port, an account — stays in ``questions-for-analyst.md``).  The order is the group (a gap, a mark, a
status, a text, the rest), a status the code answers with 5xx first, then the order of the document; seven items at once and twenty for «покажи все».  Code only: nothing is written, no model is called."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import cases_import
from tools.marker_notes import marker_notes, question_theme, says_5xx
from tools.requirement_lines import document_lines, quoted_place, requirement_source, run_documents
from tools.scope_pause import requirements_of
from tools.secret_rules import quoted_line_rule

AT_ONCE = 7  # items shown at once; the rest by the word «покажи все»
ALL = 20  # items of «покажи все»; the rest are in questions-for-analyst.md
START_LIMIT = 80  # characters of the start of a line
TAIL_LIMIT = 60  # characters of the end of a line the phrase goes after
FIRST = "Прежде чем писать кейсы, есть вопросы к документу."
HOW = "Ответьте на то, что знаете, — парой слов. «Не знаю» — пропуск: кейс проверит только то, что документ называет."
NO_QUESTIONS = "Вопросов к документу нет: скажите «продолжай» или назовите требования, которые исключить."
NOT_AS_IN_CODE = ("Ответ «как в коде» не принимаем: код мог быть неправ. Правку в документ вносит ваш агент с вашего согласия; "
                  "если документ — копия из другой системы, внесите правку и там.")
OR_EXCLUDE = "Если хотите не отвечать, а исключить требования или продолжить как есть — так и скажите."
SECRET_LINE = "(строка не показана: в ней похоже на секрет)"
SECRET_WORDS = "(слова не показаны: в них похоже на секрет)"
NO_PLACE = "Место в документе не названо"
GROUPS = (("gap", "Нет результата, который можно проверить"), ("tbd", "Помечено как неясное"), ("статус", "Статус отказа"), ("текст", "Текст ответа"), ("другое", "Другое"))
PHRASES = {"статус": ("Статус отказа — {…}.", "The rejection status is {…}."), "текст": ("Текст ответа — «{…}».", "The response text is “{…}”.")}
ENVIRONMENT = frozenset({"порт", "порта", "порту", "порте", "порты", "хост", "хоста", "хосту", "хосте", "окружение", "окружения", "окружении", "окружению",
                         "стенд", "стенда", "стенду", "стенде"})  # whole words of a question about the place the run goes in, not the document
ENVIRONMENT_PAIRS = (("адрес", ("сервер", "стенд", "сервис", "хост")), ("учётн", ("запис",)), ("учетн", ("запис",)))  # a word and the word after it: «адрес сервера», «учётная запись»
LINE_STOPS = ".,;:!?()«»\"'"
CODES = ("SREQ-", "CREQ-")
CASES = "TC-B"


def is_russian(text: str) -> bool:
    """The language of a line of the document: Russian where it has a Cyrillic letter, else English."""
    return any("а" <= char <= "я" or char == "ё" for char in text.casefold())


def shown_line(path: str, text: str) -> str | None:
    """The line of a document as a person may be shown it, its blanks folded; ``None`` where the rules read it as a secret."""
    line = " ".join(text.split())
    return None if quoted_line_rule(Path(path).suffix, line) else line


def _words(text: str, own: str) -> str:
    """The marking's words for a person: a number of ours in them becomes «это требование», «другое требование», «один из кейсов»; the words a rule reads as a secret are not shown."""
    said = []
    for word in str(text).split():
        core = word.strip(LINE_STOPS)
        if core.startswith(CODES):
            word = word.replace(core, "это требование" if core == own else "другое требование")
        elif core.startswith(CASES):
            word = word.replace(core, "один из кейсов")
        said.append(word)
    joined = " ".join(said)
    return SECRET_WORDS if quoted_line_rule("", joined) else joined


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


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


def _pool(marker: Mapping[str, Any], gaps: Sequence[Mapping[str, Any]], order: Mapping[str, int]) -> list[dict[str, Any]]:
    """The candidates, each ``{kind, group, five, requirement, unclear, ask}``, in the order of the pause."""
    known = {str(row["source_requirement_id"]) for row in requirements_of(marker)}
    found: list[dict[str, Any]] = []
    for row in gaps:
        if not row.get("theme"):  # a theme row is a question of the marking: it comes below, with its own words
            ids = row.get("source_requirement_ids") or []
            found.append({"kind": "tbd" if row.get("cut") else "gap", "group": "tbd" if row.get("cut") else "gap", "five": False, "requirement": ids[0] if ids else "",
                          "unclear": row["missing"], "ask": row["question"]})
    for note in marker_notes(marker.get("warnings") or [], known):
        if note["kind"] != "question":
            continue
        five = says_5xx(f"{note['topic']} {note['ask']}")
        theme = question_theme(note)
        group = theme if theme in ("статус", "текст") else "статус" if five else "другое"
        if group == "другое" and environment(note):
            continue
        found.append({"kind": "question", "group": group, "five": five, "requirement": note["number"], "unclear": note["topic"], "ask": note["ask"]})
    rank = {code: at for at, (code, _title) in enumerate(GROUPS)}
    return sorted(found, key=lambda item: (rank[item["group"]], not item["five"], order.get(item["requirement"], len(order))))


def _item(at: int, row: Mapping[str, Any], documents: Mapping[str, bytes], unread: Sequence[str], cited: Mapping[str, set[int]], requirement: Mapping[str, Any] | None, csv: str | None) -> dict[str, Any]:
    """One item with the place of its requirement in the document and the phrase of its answer; the place is empty where the document names none."""
    unclear, ask = _words(row["unclear"], row["requirement"]), _words(row["ask"], row["requirement"])
    item: dict[str, Any] = {"n": at, "kind": row["kind"], "group": row["group"], "requirement": row["requirement"], "path": None, "line": None, "last_line": None, "quote": None,
                            "unclear": unclear, "ask": ask, "insert_after": None, "phrase": ""}
    source = requirement_source(requirement, documents, cited, unread, csv) if requirement is not None else None
    if source is None or source["missing"] or source["record"] is not None or source["lines"] is None or source["path"] not in documents:
        return item
    path, (first, last) = source["path"], source["lines"]
    lines = document_lines(documents[path])
    start, end = " ".join(lines[first - 1].split()), " ".join(lines[last - 1].split())
    item.update(path=path, line=first, last_line=last)
    if shown_line(path, str(source["text"])) is not None and shown_line(path, start) is not None and shown_line(path, end) is not None:  # the whole block is judged, not the part shown
        item.update(quote=_start(start), insert_after=_tail(end))
    if row["kind"] != "tbd":
        russian, template = is_russian(end), PHRASES.get(row["group"], ("{…}.", "{…}."))
        item["phrase"] = template[0 if russian else 1]
    return item


def render(items: Sequence[Mapping[str, Any]], reasons: Sequence[str], requirements_file: Path | None, more: int, *, show_all: bool = False) -> str:
    """The text for the human: what stopped the run, how to answer, the items by group, the rest."""
    lines = [FIRST, f"Остановка: {'; '.join(reasons)}."]
    if requirements_file is not None:
        lines.append(f"Что взято в требования — {requirements_file}.")
    if not items:
        return "\n".join([*lines, NO_QUESTIONS])
    lines += [HOW]
    title = {code: name for code, name in GROUPS}
    shown = None
    for item in items:
        if item["group"] != shown:
            shown = item["group"]
            lines += ["", title[shown]]
        place = f"Строка {item['line']}, {item['path']}: " + (f"«{item['quote']}»" if item["quote"] is not None else SECRET_LINE) if item["line"] is not None else NO_PLACE
        said = f"{_capital(str(item['unclear']).rstrip('.'))}. {_capital(str(item['ask']))}" if item["unclear"] else _capital(str(item["ask"]))
        lines += [f"{item['n']}. {place}", f"   {said}"]
        if item["phrase"] and item["line"] is not None:
            after = f", после «{item['insert_after']}»" if item["insert_after"] is not None else ""
            lines.append(f"   Вставить в конец строки {item['last_line']}{after}: «{item['phrase']}»")
    if more:
        lines += ["", f"Ещё {more} — в questions-for-analyst.md." if show_all else f"Ещё {more} — сказать «покажи все» или ответить в документе; остальные — в questions-for-analyst.md."]
    return "\n".join([*lines, "", NOT_AS_IN_CODE, OR_EXCLUDE])


def build(root: Path, attempt_id: str, state: Mapping[str, Any], marker: Mapping[str, Any], reasons: Sequence[str], gaps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """``pause_text`` (seven items at most), ``pause_text_all`` (twenty at most, only where there are more than seven) and ``pause_items`` (for the agent: each item with its requirement
    and its place, as many as the longer text shows)."""
    requirements = sorted(requirements_of(marker), key=lambda row: row.get("display_order") or 0)
    order = {str(row["source_requirement_id"]): at for at, row in enumerate(requirements)}
    found = run_documents(root, attempt_id, state, live=True)  # the receipt the step has just read: the read of the command is kept, no second one
    documents = {path: data for path, data in found.items() if data is not None}
    unread = [path for path, data in found.items() if data is None]
    csv = (cases_import.cases_path(root) or "").replace("\\", "/") or None
    cited: dict[str, set[int]] = {}
    for requirement in requirements:
        place = quoted_place(requirement, documents, csv)
        if place is not None and place[1] is not None:
            cited.setdefault(place[0], set()).add(place[1])
    by_code = {str(row["source_requirement_id"]): row for row in requirements}
    pool = _pool(marker, gaps, order)
    items = [_item(at, row, documents, unread, cited, by_code.get(row["requirement"]), csv) for at, row in enumerate(pool[:ALL], 1)]
    file = root / "requirements.md"
    path = file if file.is_file() else None
    view = {"pause_text": render(items[:AT_ONCE], reasons, path, len(pool) - AT_ONCE if len(pool) > AT_ONCE else 0), "pause_items": items}
    if len(pool) > AT_ONCE:
        view["pause_text_all"] = render(items, reasons, path, len(pool) - len(items), show_all=True)
    return view
