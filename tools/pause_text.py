"""What the human is shown when the run stops after the marking: the questions of the document, one item each, in words a person reads without us.

An item is a line of the user's own document (its place, its start), what the marking found unclear and its question: two lines.  The place where the answer goes — the end of the line — and
the phrase to put there are the agent's (``pause_items``), not the human's reading; ``{…}`` is the human's own word, never a default of ours, and a phrase is only for a status and a text: any other
answer is a sentence the agent writes from the question and the answer.  The pool is the gaps and the marks of «unset» the code found, and the questions of the marking (a pair has
its answer in the document: it is no item; a question of the environment — an address, a port, an account — stays in ``questions-for-analyst.md``).  The order is the group (a gap, a mark, a
status, a text, the rest), a status the code answers with 5xx first, then the order of the document; seven items at once and twenty for «покажи все».  Code only: nothing is written, no model is called."""
from __future__ import annotations

import functools
import os
import re
import stat
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

from tools.confined_output import is_reparse
from tools.doc_sections import ANSWERS_NAME, code_blocks, is_answers_file
from tools.marker_notes import marker_notes, question_theme, says_5xx
from tools.names import disagreements_said, one_line, plural
from tools.requirement_lines import counted_pairs, document_lines, quoted_place, requirement_source
from tools.secret_rules import quoted_line_rule, shown_words
from tools.stack_catalog import through_link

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
DRAFT_COPY = "questions-draft-{}.md"  # the draft as it was written, beside FILE: the report writes FILE anew, the person may have copied the draft
NO_CASE_ASKED = " Кейс на это требование не написан."  # after the question of a mark of an unset result: words of the package, never of the person
NO_QUESTIONS = "Вопросов к документу нет: скажите «продолжай» или назовите требования, которые исключить."
AGAIN_ASK = "В прошлый раз (прогон {run}) вы исключили: {what}. Исключить снова?"  # what the human left out before and the document still holds: one question for all
AGAIN_UNASKED = "В прошлый раз (прогон {run}) вы исключили: {what}. В этом прогоне вы просили не останавливаться, поэтому вопрос не задан и из кейсов это не убрано — проверьте."
AGAIN_ANSWER = "Вопросов к документу нет. Скажите «да» — исключу, «нет» — возьму в кейсы."
AGAIN_GAP = "Пробел у {who} разметка называет и сейчас. {what}"  # beside AGAIN_ASK: the question stands, the person decides knowing what is still open
AGAIN_GAP_ANSWER = "Других вопросов к документу нет. Скажите «да» — исключу, «нет» — возьму в кейсы."
NOT_AS_IN_CODE = ("Ответ «как в коде» не принимаем: код мог быть неправ. Правку в документ вносит ваш агент с вашего согласия; "
                  "если документ — копия из другой системы, внесите правку и там.")
OR_EXCLUDE = "Если хотите не отвечать, а исключить требования или продолжить как есть — так и скажите."
ANSWERS_OFFER = "Не хотите править документ — запишу ответы в {path} рядом с ним, пакет прочитает их вместе с документом."
ANSWERS_LINKED = "Файл ответов рядом с документом не предлагаю: на его месте или на пути к нему ссылка — ответы внесём в сам документ."
ANSWERS_AGAIN = "Если понято не так, поправьте файл — разберу требования заново (новый прогон)."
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
CAUSES = 10  # causes named in ``differences``; the rest are in questions-for-analyst.md
FIELD_LIMIT = 300  # characters of a field of a disagreement: a place, a topic, one half
DIFFERENCES = "Код расходится с документом{} (по чтению кода, тесты не запускались). Прогон из-за этого не останавливается."
TOGETHER = " Расхождения с одной причиной стоят ниже вместе."  # said where a cause joins disagreements: the list is shorter than their count
REST = "Ещё {} — в начале " + FILE + "."
ALSO = 3  # topics of the other disagreements of a cause named in «там же»
ALSO_LINE = "   там же: {}"
ALSO_REST = " и ещё {} — в " + FILE


def is_russian(text: str) -> bool:
    """The language of a line of the document: Russian where it has a Cyrillic letter, else English."""
    return any("а" <= char <= "я" or char == "ё" for char in text.casefold())


def shown_line(path: str, text: str) -> str | None:
    """The line of a document as a person may be shown it, its blanks folded; ``None`` where the rules read it as a secret."""
    line = " ".join(text.split())
    return None if quoted_line_rule(Path(path).suffix, line) else line


# the file of questions, as a person may copy it into the file of answers: what the package wrote in it is no answer
ANSWER_HERE = "Чтобы ответить здесь: скопируйте этот файл в otvety.md рядом с документом и впишите ответ после «Ответ к …:»."
NO_ANSWERS_HERE = "Ответов в файле нет: впишите их после «Ответ к …:» под вопросами."


NO_ANSWERS = "Ответов в файле нет."
# a copy of a file of questions the project has not: the package does not guess there, it says the contract once, and how many it counted where it counted none
FOREIGN_COPY = ("Это копия файла вопросов, которого в проекте нет: пакет не отличает в ней ваши слова от своих. Засчитаны только строки «Ответ к …:», строки, начинающиеся с номера требования, "
                "и строки отдельно под вопросом; ответы в других местах перенесите в такие строки.")
NONE_COUNTED = "Засчитано ответов: 0."


def label_of(line: str) -> str:
    """The mark a document puts at the start of a requirement («O07.», «FR-02:», «2.2.4.») — its first word, where it is short and has a digit; empty where there is none, and for a bare
    number of the text («5 % скидки», a cell «1000»): a mark of digits alone has a stop after it."""
    words = line.lstrip(LABEL_SKIPS).split(None, 1)
    first = words[0].strip(LABEL_STOPS) if words else ""
    if first.isdigit() and words[0] == first or not first.isprintable():  # a sign that hides in a mark: the head of an answer would carry it
        return ""
    return first if first and len(first) <= LABEL_LIMIT and any(char.isdigit() for char in first) else ""


WORDS_LIMIT = 40  # characters of the words that name a requirement without a mark
EMPHASIS = re.compile(r"(?<!\w)_+|(?<!_)_+(?!\w)")  # the underscores of the markup, not those of ``order_id``


def plain_words(line: str, marks: Collection[str] | None = None) -> str:
    """The words of a line of a document without its markup, its hidden signs and the mark of the requirement: the mark stands in the head of an answer by itself.  *marks*: the marks there are — in the
    words of an answer «30-дневный» is no mark."""
    text = " ".join(EMPHASIS.sub("", one_line(line).translate({ord(char): None for char in "«»*`"})).lstrip(LABEL_SKIPS).split())
    label = label_of(text)
    return (text.split(None, 1) + [""])[1] if label and (marks is None or label in marks) else text


def first_words(line: str) -> str:
    """The first of ``plain_words``: what tells a requirement with no mark from another, wherever its line has moved to."""
    text = plain_words(line)
    if len(text) <= WORDS_LIMIT:
        return text
    words = text[:WORDS_LIMIT].rsplit(" ", 1)[0]
    return words if len(words) >= WORDS_LIMIT // 2 else text[:WORDS_LIMIT]  # a long path after the first word: «DELETE» alone would fit every such line


def answer_head(path: str, number: int, line: str) -> str:
    """The words an answer of the file of answers begins with: the mark of the requirement and its first words — the number of a line goes away with the next edit of the document and the mark of an
    item moves to another one, the words stay with the requirement.  A line that may not be shown gives neither."""
    shown = shown_line(path, line) is not None
    label, words = (label_of(line), first_words(line)) if shown else ("", "")
    return f"Ответ{' к ' + label if label else ''} ({path}, строка {number}{f', «{words}»' if words else ''}): "


def place_words(label: str, line: int, path: str, here: str) -> str:
    """A requirement the person can find: «O07 (строка 25)», without a mark «строка 25»; of another document the path goes first.  It is no case: it does not bend."""
    where = f"строка {line}" if path == here else f"{path}, строка {line}"
    return f"{label} ({where})" if label else where


def requirements_count(count: int) -> str:
    """«3 требования с вопросами»: what the list leaves out is counted in requirements (an item is one requirement), in the right case."""
    last, tens = count % 10, count % 100
    return f"{count} " + ("требование" if last == 1 and tens != 11 else "требования" if 2 <= last <= 4 and not 12 <= tens <= 14 else "требований") + " с вопросами"


def _cut(text: str) -> str:
    return text if len(text) <= FIELD_LIMIT else text[:FIELD_LIMIT - 1] + "…"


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
                          "unclear": row["missing"], "ask": row["question"], "code": False,
                          **({"requirements": [str(sid) for sid in ids]} if row.get("cut") and len(ids) > 1 else {})})  # one line, several requirements: one item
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
        merged.append({**main, "five": any(row["five"] for row in rows),
                       "also": [(row["unclear"], row["ask"]) for row in rows if row is not main and (row["unclear"], row["ask"]) != (main["unclear"], main["ask"])]})  # the same words are said once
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
                            "unclear": unclear, "ask": ask, "also": also, "insert_after": None, "after_block": False, "phrase": "", **({"requirements": row["requirements"]} if row.get("requirements") else {})}
    if not _located(source, documents):
        return item
    path, (first, last) = source["path"], source["lines"]
    lines = document_lines(documents[path])
    start, end = " ".join(lines[first - 1].split()), " ".join(lines[last - 1].split())
    item.update(path=path, line=first, last_line=last)
    if shown_line(path, str(source["text"])) is not None and shown_line(path, start) is not None and shown_line(path, end) is not None:  # the whole block is judged, not the part shown
        item.update(quote=_start(one_line(start)), insert_after=_tail(end))
    block = _block_end(lines, first, last)
    if block is not None:  # the end of a row of a table, of a line of a block of code is no place for a phrase: a line of its own after the block, the words of the line are not quoted
        item.update(last_line=block, insert_after=None, after_block=True)
    if row["group"] in PHRASES:  # a gap, a mark and any other question have no phrase: an answer «да» would go into the document as the word «да.»
        item["phrase"] = PHRASES[row["group"]][0 if is_russian(" ".join(lines[max(0, first - 6):last]) if block is not None else end) else 1]  # a line of code has no language of its own: the lines above it
    return item


@functools.lru_cache(maxsize=8)
def _blocks(lines: tuple[str, ...]) -> list[tuple[int, int]]:
    """``code_blocks`` of a document, read once for all the questions about it."""
    return code_blocks(lines)[0]


def _block_end(lines: Sequence[str], first: int, last: int) -> int | None:
    """The last line of the block of code (between two fences) or of the table (rows that begin with ``|``) that the lines *first*–*last* touch; None for a line of plain text."""
    if (touched := next((closing for opening, closing in _blocks(tuple(lines)) if opening <= last and closing >= first), None)) is not None:
        return touched
    end = last
    if lines[end - 1].lstrip().startswith("|"):
        while end < len(lines) and lines[end].lstrip().startswith("|"):
            end += 1
        return end
    return None


def _left_named(mark: str, words: str) -> str:
    return " ".join(filter(None, (mark, f"«{_start(shown_words(one_line(words)))}»")))


def _left_listed(said: Sequence[str]) -> str:
    return "; ".join(said[:ALL]) + (f"; ещё {len(said) - ALL}" if len(said) > ALL else "")


def again_lost(rows: Sequence[Sequence[str]], asked: bool) -> str:
    """``AGAIN_LOST``: what was left out before and is not recognised in the documents now; *rows* — ``(the mark, the words)``; *asked* — others of them are asked about."""
    many = len(rows) > 1
    return (f"В прошлый раз вы исключали {'ещё ' if asked else ''}{len(rows)} {plural(len(rows), 'требование', 'требования', 'требований')}, в документе "
            f"{'они не узнаны' if many else 'оно не узнано'}: {_left_listed([_left_named(mark, words) for mark, words in rows])}; "
            f"проверьте, {'не вернулись ли они' if many else 'не вернулось ли оно'}.")


def again_unasked(run: str, rows: Sequence[Sequence[str]]) -> str:
    """What a run told not to stop says of what was left out before; *rows* — ``(the mark, the words)``."""
    return AGAIN_UNASKED.format(run=run[:8], what=_left_listed([_left_named(mark, words) for mark, words in rows]))


def again_said(run: str, rows: Sequence[Sequence[str]]) -> str:
    """The question of ``AGAIN_ASK``; *rows* — ``(the mark of the requirement, its words, the reason of the human)``, twenty at most.  The reason is said once: after all that was left out,
    where that is more than one requirement."""
    named = [_left_named(mark, words) for mark, words, _reason in rows]
    said = [f"«{shown_words(reason)}»" for reason in dict.fromkeys(reason for _mark, _words, reason in rows)]
    what = f"{named[0]} — {said[0]}" if len(rows) == 1 else f"{_left_listed(named)}. Ваши слова тогда: {'; '.join(said)}"
    return AGAIN_ASK.format(run=run[:8], what=what)


def again_gaps(rows: Sequence[Sequence[str]]) -> str:
    """The lines ``AGAIN_GAP``; *rows* — ``(the mark of the requirement, its words, what is missing, the question)`` of the gaps the marking names on what is asked about, twenty at most."""
    return "\n".join(AGAIN_GAP.format(who=mark or _left_named("", words), what=_said(missing, question)) for mark, words, missing, question in rows[:ALL])


def render(items: Sequence[Mapping[str, Any]], reasons: Sequence[str], requirements_file: str | None, more: int, *, show_all: bool = False, in_file: bool = True,
           named: Sequence[str] = (), answers: str | None = None, heard: str | None = None, again: str = "", lost: str = "", still: str = "") -> str:
    """The text for the human: what stopped the run, how to answer, the items by group (each is two lines), the rest.  *in_file*: ``questions-for-analyst.md`` holds the rest; *heard*: how
    the file of answers was read (``answers_said``)."""
    lines = [FIRST if items else FIRST_NONE, *([heard] if heard else []), *([f"Остановка: {'; '.join(reasons)}."] if reasons else []), *([again] if again else []), *([still] if still else []), *([lost] if lost else [])]
    if requirements_file is not None:
        lines.append(f"Что взято в требования — {requirements_file}.")
    if named:  # the sections the human named and nothing was taken from: a line each, and what to do about it
        lines += [*named, NAMED_DO]
    if not items:
        return "\n".join(lines if named else [*lines, (AGAIN_GAP_ANSWER if still else AGAIN_ANSWER) if again else NO_QUESTIONS])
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
    offered = [ANSWERS_OFFER.format(path=answers)] if answers else [ANSWERS_LINKED] if answers == "" else []  # "" a link stands where the file would
    return "\n".join([*lines, "", NOT_AS_IN_CODE, *offered, OR_EXCLUDE])


def answers_said(path: str, heard: Sequence[tuple[str, str]], skipped: Sequence[str], refused: Sequence[tuple[int, str, str]],
                 several: Sequence[tuple[str, Sequence[int]]] = (), titles: Sequence[str] = (), questions: Sequence[str] = (), notes: Sequence[str] = ()) -> str:
    """How the file of answers *path* was read, before the plan: ``(the requirement, the words)`` of each answer taken, the requirements the person left without one, ``(line, the words, why)`` of each
    line not taken, ``(the requirement, the lines)`` of the *several* answers taken for one, the *titles* and the *questions* of the file.  An answer only the person can tell for no answer («спрошу у Ивана») is seen here by its words."""
    def words(text: str) -> str:
        return _start(shown_words(one_line(text)))

    def some(rows: Sequence[str], limit: int) -> str:
        return "; ".join(rows[:limit]) + (f"; ещё {len(rows) - limit}" if len(rows) > limit else "")

    lines = [f"Ваши ответы из {path}:"]
    if heard:
        lines.append(f"Засчитано: {some([f'{whose} — «{words(said)}»' for whose, said in heard], AT_ONCE)}.")
    for whose, at in several[:ALL]:
        on = "строку" + whose.removeprefix("строка") if whose.startswith("строка ") else whose
        count = "два ответа" if len(at) == 2 else f"ответов: {len(at)}"
        shown = ", ".join(map(str, at[:-1])) + f" и {at[-1]}" if len(at) <= ALL else some([str(line) for line in at], ALL)
        lines.append(f"На {on} {count} (строки {shown}): если они об одном и том же, оставьте один.")
    if len(several) > ALL:
        lines.append(f"Требований с несколькими ответами ещё: {len(several) - ALL}.")
    if skipped:
        lines.append(f"Без ответа: {some(skipped, ALL)}.")
    for what, rows in (("Заголовки", titles), ("Вопросы", questions)):
        if rows:
            named, more = ", ".join(f"«{words(row)}»" for row in rows[:ALL]), f", ещё {len(rows) - ALL}" if len(rows) > ALL else ""
            lines.append(f"{what} ответами не считаю: {named}{more}.")
    lines += notes
    lines += [f"Не засчитано: строка {line} «{words(said)}» — {why}." for line, said, why in refused[:ALL]]
    if len(refused) > ALL:
        lines.append(f"Не засчитано ещё строк: {len(refused) - ALL}.")
    return "\n".join([*lines, ANSWERS_AGAIN])


def no_stop(drafted: bool) -> str:
    """What ``prepare --stage scope`` says where no stop is in force (no reason, ``--no-pause``, or a round that lifted it): the next step is the plan; *drafted* — the questions are in the file."""
    return NO_STOP + (f" Вопросы к документу — в {FILE}." if drafted else "")


def answers_slot(project: Path, documents: Sequence[str]) -> str | None:
    """The file of answers the agent may append to: ``otvety.md`` beside the first plain document of *documents* (paths from the root of the project), where the folder is a plain folder of
    the project and the name is free or a plain file.  ``""`` where a link stands in the way (nothing is followed); None where no document can have one (OpenSpec, none)."""
    project = Path(project)
    for document in documents:
        if document.startswith("openspec/") or is_answers_file(document):
            continue
        folder = document.rsplit("/", 1)[0] + "/" if "/" in document else ""
        try:
            if through_link(project, project / folder) or through_link(project.resolve(), (project / folder)):
                return ""
            details = os.lstat(project / folder / ANSWERS_NAME)
        except FileNotFoundError:
            return folder + ANSWERS_NAME
        except OSError:
            return ""
        return folder + ANSWERS_NAME if stat.S_ISREG(details.st_mode) and not is_reparse(project / folder / ANSWERS_NAME) else ""
    return None


def _namer(marker: Mapping[str, Any], documents: Mapping[str, bytes], unread: Sequence[str], csv: str | None):
    """The requirements of *marker* in the order of the document, ``{number: place in that order}``, the lines of the documents the requirements cite, ``{number: row}`` and
    ``named(number, here)``: the place of a requirement as a person finds it (its mark — the first word of its line — and the line), None where it is not known."""
    requirements = sorted(requirements_of(marker), key=lambda row: row.get("display_order") or 0)
    order = {str(row["source_requirement_id"]): at for at, row in enumerate(requirements)}
    cited: dict[str, set[int]] = {}
    for requirement in requirements:
        place = quoted_place(requirement, documents, csv)
        if place is not None and place[1] is not None:
            cited.setdefault(place[0], set()).add(place[1])
    by_code = {str(row["source_requirement_id"]): row for row in requirements}

    def named(code: str, here: str) -> str | None:
        requirement = by_code.get(code)
        source = requirement_source(requirement, documents, cited, unread, csv) if requirement is not None else None
        if not _located(source, documents):
            return None
        path, line = str(source["path"]), source["lines"][0]
        text = " ".join(document_lines(documents[path])[line - 1].split())
        return place_words(label_of(text) if shown_line(path, text) is not None else "", line, path, here)

    return requirements, order, cited, by_code, named


def _spans(places: Sequence[str]) -> list[tuple[str, int, int]]:
    """``path:line`` and ``path:first-last`` of a pair as (path, first, last); a place of another form joins nothing."""
    found = []
    for place in places:
        path, _, lines = place.rpartition(":")
        first, _, last = lines.partition("-")
        if first.isdigit() and (not last or last.isdigit()):
            found.append((path, int(first), int(last or first)))
    return found


def _causes(pairs: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    """The pairs of one cause together: they name lines of one file that overlap, or the same «почему» word for word — and so on along the chain."""
    spans = [_spans(pair["places"]) for pair in pairs]
    parent = list(range(len(pairs)))

    def root(at: int) -> int:
        while parent[at] != at:
            parent[at] = parent[parent[at]]
            at = parent[at]
        return at

    for first in range(len(pairs)):
        for second in range(first + 1, len(pairs)):
            why = pairs[first]["why"]
            if why and why == pairs[second]["why"] or any(a[0] == b[0] and a[1] <= b[2] and b[1] <= a[2] for a in spans[first] for b in spans[second]):
                parent[root(second)] = root(first)
    found: dict[int, list[Mapping[str, Any]]] = {}
    for at, pair in enumerate(pairs):
        found.setdefault(root(at), []).append(pair)
    return list(found.values())


def differences(marker: Mapping[str, Any], documents: Mapping[str, bytes], unread: Sequence[str], csv: str | None) -> str | None:
    """What the person hears once the marking stands about the places where the code does one thing and the document says another, a cause a line, the cause of the most requirements
    first, ``CAUSES`` of them; None where there is no such pair.  Every word of the document and of the marking is one visible line, cut, under the rule of the secrets."""
    pairs = [note for note in marker_notes(marker.get("warnings") or []) if note["kind"] == "pair"]
    if not pairs:
        return None
    requirements, order, _cited, _by_code, named = _namer(marker, documents, unread, csv)
    here = next((path for requirement in requirements if (place := quoted_place(requirement, documents, csv)) is not None and (path := place[0])), "")
    last = len(order)

    def number_of(code: str) -> tuple[int, str]:
        return order.get(code, last), code

    causes = []
    for at, group in enumerate(_causes(pairs)):
        numbers = sorted({str(code) for pair in group for code in pair["numbers"]}, key=number_of)
        causes.append((-len(numbers), number_of(numbers[0])[0], at, numbers, sorted(group, key=lambda pair: number_of(str(pair["number"])))))
    found = {**dict.fromkeys(unread), **documents}
    counted = _counted(*counted_pairs(pairs, requirements, found, csv))
    lines = [DIFFERENCES.format(counted) + (TOGETHER if len(causes) != len(pairs) else "")]
    def field(pair: Mapping[str, Any], key: str) -> str:  # a word of the marking: one visible line, the numbers of ours said, under the rule of the secrets, cut
        return _cut(_words(one_line(pair[key]), str(pair["number"]), lambda other: named(other, here)))

    for at, (_count, _first, _at, numbers, (pair, *others)) in enumerate(sorted(causes, key=lambda cause: cause[:3])[:CAUSES], 1):
        found = [named(code, here) or ("" if code.startswith(CODES) else one_line(code)) for code in numbers]
        heading = _cut(shown_words(", ".join(dict.fromkeys(filter(None, found)))))
        topic, doc, code = (field(pair, key) for key in ("topic", "doc", "code"))
        places = [one_line(place).replace("\\", "/").rsplit("/", 1)[-1] for place in pair["places"][:1]]
        lines += [f"{at}. {heading}: {topic}" if heading else f"{at}. {topic}", f"   по документу: {doc}", f"   по коду: {code}" + (f" ({_cut(shown_words(places[0]))})" if places else "")]
        if also := [name for name in dict.fromkeys(field(other, "topic") for other in others) if name != topic]:  # one place of the code, more than one disagreement: none is silent
            lines.append(ALSO_LINE.format("; ".join(also[:ALSO])) + (ALSO_REST.format(len(also) - ALSO) if len(also) > ALSO else ""))
    if len(causes) > CAUSES:
        lines.append(REST.format(len(causes) - CAUSES))
    return "\n".join(lines)


def _counted(pairs: int, held: int, of: int) -> str:
    """What the head of ``differences`` counts (``requirement_lines.counted_pairs``): the requirements and, where the disagreements are another number, the whole phrase of the run.  The items
    listed below are numbered themselves."""
    return f": {disagreements_said(pairs, held, of)}" if pairs != held else f" в {held} {plural(held, 'требовании', 'требованиях', 'требованиях')}"


def requirements_of(marker: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return list(marker["artifacts"]["analytics_documentation"]["requirements"])


# Public names for the pause (``scope_pause``): the same objects under names without an underscore.
item_of, namer, pool = _item, _namer, _pool
