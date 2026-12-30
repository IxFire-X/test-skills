"""The notes of the context marker, read one way (``warnings`` of ``context-marker``; the forms are in ``context-artifact-contract.md``).

One note is one line, and the marker writes four kinds of it:

- ``gap`` — four fields joined by « — »: ``REQ-x сценарий (path#anchor) — чего нет — что блокирует — вопрос?``.  A result nothing observes: it stops the run.
- ``question`` — three fields, the last ends with «?», the first is ``SREQ-0007 вопрос[ тема] (path:line)``: a place the document leaves open.  No stop.  Such a line is told by its first
  field (``asks_a_record``), not by the count of the dashes: the first « — » ends the record, the last one begins the question, every dash between them is the model's own.
- ``pair`` — a disagreement of the code and the document, both halves about one subject:
  ``SREQ-0024: о чём — по документу: …; по коду: … (почему: причина; path:line, path:line)``.  The parts are told by their labels, not by the dashes:
  a dash inside a half is the model's own, and it must not make a gap of a pair.
- ``sentence`` — any other line, and the old disagreement ``SREQ-0003: код отвечает 200 — требование ждёт 201`` (its two halves are read, nothing else).

A line of no known form is shown as it is — there is no refusal here.  The model writes these lines, so the reading is linear (the notes are taken apart by string operations; only the
theme of a question without the word of the marker is read by three expressions of bounded words, over not more than ``LINE_LIMIT`` characters) and a pair longer than
``LINE_LIMIT`` or with more than ``PLACES_LIMIT`` places is not taken apart.  Pure: no journal, no file.
"""
from __future__ import annotations

import re
from typing import Any, Collection, Iterable

SEPARATOR = " — "
DOC_LABEL = " — по документу: "
CODE_LABEL = "; по коду: "
DOC_LABELS = (DOC_LABEL, " - по документу: ", " – по документу: ")  # the form first: a line of it is split as before, one a little off it is read too (a model writes these)
CODE_LABELS = (CODE_LABEL, ", по коду: ")
WHY_LABEL = " (почему: "
OLD_WAITS = "требование ждёт "
OLD_CODE = "код "
THEMES = ("статус", "текст", "поле", "границы", "права")  # the word after «вопрос» that names what the question is about
LINE_LIMIT = 4000  # characters of a pair taken apart
PLACES_LIMIT = 8
NUMBERS_LIMIT = 40  # requirements one note may name
_ANSWER = (r"(?:ответ\w{0,8}|отказ\w{0,6}|ошибк\w{0,4}|http\w{0,6}|верн\w{1,8}|возвращ\w{1,8}|отда\w{1,8}|выда\w{1,8}|отвеча\w{1,8}|ожида\w{1,8}|тел(?:о|а|у|ом)\b"
           r"|response|error|reject\w{0,6}|return\w{0,4}|answer\w{0,6}|body)")
_BEFORE = _ANSWER.replace("|отвеча\\w{1,8}", "")  # «отвечает за статус заказа» is no answer of a status
_THINGS = (r"(?!\s*(?:символ|байт|мс|мкс|нс|миллисекунд|микросекунд|сек|минут|мин\b|час(?:а|ов)?\b|сут(?:ки|ок)\b|дн(?:я|ей)\b|года?\b|лет\b|[кмгт]б\b|руб(?:л\w{0,3})?\b|₽"
           r"|раз|строк|штук|запис|пользовател|товар|заказ|элемент|клиент|объект|позици|страниц|вариант|знак(?:а|ов)?\b|слов\b|значени[йя]\b|чисел\b|цифр\b|задач\b|сообщений\b|запросов\b|файлов\b|попыт(?:ки|ок)\b"
           r"|с(?=\s*(?:$|[.,;:)!?]))"  # «500 с.» is seconds, «500 с телом» is not
           r"|(?:ms|sec|seconds?|min|minutes?|hours?|bytes?|[kmg]b|chars?|characters?|rows?|times|requests?)\b|items?|users?|orders?|records?))"
           r"(?!\s\d{3}(?!\d))(?!,\d{1,2}(?!\d))")  # nor the head of «500 000» or of «500,5»
_END = r"(?![\w%.:/-])" + _THINGS  # what may follow a code: no rest of a word, of an address or of a number, no unit, no counted thing
_CODE = r"[45]\d\d" + _END
_NO_COUNT = r"(?!(?:более|менее|свыше|около|до|из|за)\b)"  # «не более 500», «за 500» is a count
_GAP = r"\W+(?:" + _NO_COUNT + r"\w{1,20}\W+){0,4}?"  # not more than four words between
_LIST = r"(?:[1-5](?:\d\d|xx)(?:\s*[,/]\s*|\s+(?:или|и|либо)\s+)){0,6}"  # «404 или 500», «502/503»: the codes of one list stand by the word together
_NUMBER = r"[1-5](?:\d\d|xx)"
_SPAN = _NUMBER + r"(?:[-–]" + _NUMBER + r")?"  # «500-599»; a dash with blanks sets one against another
_DENIED = re.compile(r"\b(не|вместо)\s+" + _SPAN + r"(?:\s*/\s*" + _SPAN + r"|(?:\s*,\s*" + _SPAN + r"){0,5}\s+(?:или|и|либо)\s+" + _SPAN + r"){0,6}(?!\w)", re.IGNORECASE)
# «а не 500», «вместо 404 или 500»: the answer is another.  A bare comma goes on with the denial only in a list that ends with a conjunction: «вместо 201, 500» says 500 is the answer
_STATUS = re.compile(r"\bстатус\w{0,6}(?:" + _GAP + _ANSWER + r"|\W+" + _CODE + r")|\b" + _BEFORE + _GAP + r"статус|\bstatus\b(?:" + _GAP + r"(?:code|" + _ANSWER + r")|\W+" + _CODE + r")"
                     r"|\b" + _BEFORE + _GAP + r"status\b|код\w{0,12} (?:ответа|отказа|ошибки)|HTTP-код|какой код|4xx|каким (?:ответом|кодом)", re.IGNORECASE)
# a status of an answer: the word «статус» stands by a word of an answer or by its number; a status of a thing («статус заказа») is no theme
_TEXT = re.compile(r"(?:какой|какие|точн\w{1,20}|текст\w{0,20}) (?:\w{1,20} )?(?:текст|сообщени|формулиров)|текст\w{0,20} (?:ошибк|ответ|сообщ|отказ)|\bmessage\b|\bdetail\b|сообщени\w{0,12} об ошибк", re.IGNORECASE)
_FIVE = re.compile(r"\b(?:отвеча\w{0,10}|возвраща\w{0,10}|даёт|дает|отда\w{0,8}|выда\w{0,8}|статус\w{0,8}|ответ\w{0,8}|status|ожидается|HTTP(?:/\d(?:\.\d)?)?|код\w{0,10}|ошибк\w{0,4}|отказ\w{0,4})"
                   + _GAP + _LIST + r"(5\d\d|5xx)" + _END, re.IGNORECASE)
# a status 5xx: the number stands by a word of an answer (a code, a status, an answer, an error, a refusal, a verb of answering), alone or in a list of codes, and is neither a measure nor a count

Note = dict[str, Any]


def _blank(text: str) -> Note:
    return {"kind": "sentence", "number": "", "numbers": [], "topic": "", "doc": "", "code": "", "why": "", "places": [], "ask": "", "theme": "", "source": "", "blocks": "", "text": text}


def _numbers(head: str, *, sreq: bool) -> list[str]:
    """The requirements a note names before its colon: one, or several told by commas or by «и» (``SREQ-0013, SREQ-0021 и SREQ-0030``); none where a word is no number.
    *sreq*: a number is ``SREQ-`` and digits (a sentence), else any word with a digit in it (a pair: ``REQ-1`` too)."""
    tokens = [token.strip() for token in head.replace(" и ", ",").split(",")]
    if not 0 < len(tokens) <= NUMBERS_LIMIT:
        return []
    if sreq:
        return tokens if all(token.startswith("SREQ-") and token[5:].isdigit() for token in tokens) else []
    return tokens if all(token and " " not in token and len(token) <= 60 and any(char.isdigit() for char in token) for token in tokens) else []


def _place(token: str) -> bool:
    path, _, line = token.rpartition(":")
    return bool(path) and not any(char.isspace() for char in token) and line.replace("-", "").isdigit()


def _without_place(head: str) -> str:
    """``SREQ-0001 (docs/r.md:3)`` without the place of the requirement the model put after its number."""
    before, paren, inside = head[:-1].rpartition(" (") if head.endswith(")") else ("", "", "")
    return before if paren and all(_place(token.strip()) for token in inside.split(",")) else head


def _pair(text: str) -> Note | None:
    doc_label = next((label for label in DOC_LABELS if label in text), "")
    at = text.find(doc_label)
    if not doc_label or at < 1 or len(text) > LINE_LIMIT:
        return None
    rest = text[at + len(doc_label):]
    code_label = next((label for label in CODE_LABELS if label in rest), "")
    middle = rest.find(code_label)
    if not code_label or middle < 1:
        return None
    doc, tail = rest[:middle].strip(), rest[middle + len(code_label):]
    head, colon, topic = text[:at].partition(": ")
    head = _without_place(head)
    numbers = _numbers(head, sreq=False)
    code, why, places = tail, "", []
    cut = tail.rfind(WHY_LABEL)
    if cut > 0 and tail.endswith(")"):
        code, why = tail[:cut], tail[cut + len(WHY_LABEL):-1]
        last = why.rfind(";")  # with a blank after it or without: the model leaves it out now and then
        tokens = [token.strip() for token in why[last + 1:].split(",")]
        if 0 < len(tokens) <= PLACES_LIMIT and all(_place(token) for token in tokens):
            places, why = tokens, why[:last] if last >= 0 else ""
    if not (colon and numbers and topic.strip() and doc and code.strip()):
        return None
    return {"kind": "pair", "number": numbers[0], "numbers": numbers, "topic": topic.strip(), "doc": doc, "code": code.strip(), "why": why.strip(), "places": places}


def asks_a_record(parts: list[str]) -> bool:
    """Whether the line of these *parts* (cut at every dash) asks a question of a record of the marking: its number and the word «вопрос» begin it, «?» ends it. Such a line is no gap."""
    token, _, rest = parts[0].partition(" ")
    return token.startswith("SREQ-") and (rest == "вопрос" or rest.startswith("вопрос ")) and len(parts) >= 3 and all(parts) and parts[-1].endswith("?")


def parse_note(line: Any, known: Collection[str] = ()) -> Note:
    """One note of the marker as a dict; every key is always there (``""`` and ``[]`` where it has nothing).  *known*: the numbers of the requirements of the
    marker — a three-field line is a question only for one of them.

    ``kind`` gap | question | pair | sentence; ``number`` the requirement the line names (the first), ``numbers`` all of them (a note may be about several: «SREQ-0013, SREQ-0021 и SREQ-0030: …»); ``topic`` what it is about (a pair: the action of the human, a question: what is
    unclear, a gap: what is missing); ``doc``, ``code``, ``why``, ``places`` — of a pair, and ``doc``/``code`` of the old sentence «код … — требование ждёт …»; ``ask`` the question
    (a gap, a question); ``theme`` the word after «вопрос»; ``source`` the first field of a gap or a question as the file of questions shows it; ``blocks`` what a gap blocks;
    ``text`` the line, its blanks folded."""
    text = " ".join(str(line).split())
    note = _blank(text)
    if not text:
        return note
    if (pair := _pair(text)) is not None:
        return {**note, **pair}
    parts = [part.strip() for part in text.split(SEPARATOR)]
    if asks := asks_a_record(parts):
        parts = [parts[0], SEPARATOR.join(parts[1:-1]), parts[-1]]
    if len(parts) == 4 and all(parts):
        return {**note, "kind": "gap", "number": parts[0].split(" ", 1)[0], "numbers": [parts[0].split(" ", 1)[0]], "source": parts[0], "topic": parts[1], "blocks": parts[2], "ask": parts[3]}
    if asks:
        token, _, rest = parts[0].partition(" ")
        if token in known:
            said = rest[len("вопрос"):].strip()
            theme, _, after = said.partition(" ")
            if theme in THEMES and (not after or after.startswith("(")):
                said = after
            else:
                theme = ""
            return {**note, "kind": "question", "number": token, "numbers": [token], "source": f"{token} {said}".strip(), "topic": parts[1], "ask": parts[2], "theme": theme}
    head, colon, said = parts[0].partition(": ")
    if not colon and head.endswith(":"):
        head, said = head[:-1], ""
    numbers = _numbers(head, sreq=True)
    note["number"], note["numbers"] = (numbers[0] if numbers else ""), numbers
    if numbers and len(parts) == 2 and parts[1].startswith(OLD_WAITS):
        said = said.strip()
        note["code"] = said[len(OLD_CODE):] if said.startswith(OLD_CODE) else said
        note["doc"] = parts[1][len(OLD_WAITS):]
    return note


def unread_pair(note: Note) -> bool:
    """A line that speaks of the document and of the code and is not read as a disagreement: the report names it and does not say there is none.  A question is no such line."""
    low = note.get("text", "").casefold()
    return note.get("kind") == "sentence" and not (note.get("doc") and note.get("code")) and not low.endswith("?") and "по документу" in low and "по коду" in low


def unread_questions(warnings: Iterable[Any], known: Collection[str]) -> list[str]:
    """The lines that look like a question (they end with «?») and are of no known form: the code shows them as free remarks, not as questions."""
    found = (" ".join(str(warning).split()) for warning in warnings)
    return [text for text in found if text.endswith("?") and parse_note(text, known)["kind"] == "sentence"][:10]


def marker_notes(warnings: Iterable[Any], known: Collection[str] = ()) -> list[Note]:
    """``parse_note`` of every line of *warnings*, in their order; an empty line has no note."""
    return [parse_note(warning, known) for warning in warnings if str(warning).strip()]


def question_theme(note: Note) -> str:
    """What a question of the marker is about: the word of the marker after «вопрос» (``THEMES``); without the word, «статус» or «текст» where the words of the question say
    which status or text an answer has, else ``""``.  Another kind of note has none."""
    if note.get("kind") != "question":
        return ""
    if note["theme"]:
        return str(note["theme"])
    said = f"{note['topic']} {note['ask']}"[:LINE_LIMIT]
    return "статус" if _STATUS.search(said) else "текст" if _TEXT.search(said) else ""


def says_5xx(text: Any) -> bool:
    """Whether *text* says that the code answers with a status 5xx: a status word or a verb of answering, then the number, alone or in a list of codes («код отвечает 500», «404 или 500»).
    A measure, a count and a denied number are none («лимит 500 символов», «даёт 5 мс, а не 500»)."""
    return _FIVE.search(_DENIED.sub(r"\1 000", str(text)[:LINE_LIMIT])) is not None  # a denied list stays one word, no code: nothing from afar is drawn to a word of an answer
