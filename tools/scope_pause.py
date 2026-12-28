"""The pause after the context marker — what the human decides before the batches are planned.

The marker keeps its gaps as four-field warnings (``context-artifact-contract.md``).  Requirements without an observable
channel get a case with a blocker — on the 02.11 run 17 of 40.  After the marker the human answers once: «исключи <SREQ>» or «продолжай» —
the agent puts the words in ``incoming/scope.json`` and ``submit --stage scope`` takes them.  The answer is a run
artifact (``scope-decision.json``, published like any run artifact); a plan without the answer is refused with
``SCOPE_PENDING``.  ``scan --no-pause`` (kept in the scan request of the manifest) lifts the stop.

This is a pause, not a driver: the code lists, checks and records; it decides nothing and calls no model.
"""

from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Collection, Iterator, Mapping, NamedTuple, Sequence

from tools import cases_import, execution_gate
from tools.cases_import import case_sources
from tools.doc_sections import ASSUMED, SectionMissing, find_section, is_answers_file, resolve_spec, text_lines
from tools.fixes import fix_for
from tools.marker_notes import marker_notes, parse_note, question_theme, says_5xx
from tools.model_records import run_sections, run_skeleton, as_recorded, named_docs
from tools.names import SCOPE_REASONS as REASONS
from tools.run_journal import DECISION_KIND, derive_state, refuse_left
from tools.run_store import CLOSURE_CACHE, project_of, relative_to_project
from tools.secret_rules import shown_words
from tools.pause_text import ALL, AT_ONCE, SECRET_LINE, shown_line, NO_ANSWERS_HERE, NO_ANSWERS, NO_CASE_ASKED, DRAFT_COPY, FILE, FOREIGN_COPY, NONE_COUNTED, CODES, again_gaps, again_lost, again_said, again_unasked, answer_head, answers_said, answers_slot, differences, item_of as _item, namer as _namer, pool as _pool, render, requirements_of, LABEL_SKIPS, LABEL_STOPS, label_of, plain_words, first_words, shown_requirements
from tools.requirement_lines import counted_pairs, changed_documents, document_lines, named_line, run_documents, placed, mark_origins, mark_said, mark_lines, section_views, mark_place

DECISION_NAME = "scope-decision.json"
REASON_LIMIT = 200  # the reason is the human's text and goes into the report: a line, not a document
LISTED = 20  # the gaps `status` lists inline; the whole list is the draft questions-for-analyst.md
ROUND_LINE = "без остановки: круг вопросов уже был в прогоне {run}, с тех пор правили документ или добавили файл ответов"  # the line of the report where a round was before the run
ROUNDS_READ = 5  # the earlier runs of the project `round_before` reads; past them the run stops as usual
THROUGH = "through"  # what ``_fixed`` says of a run the round of an earlier one let go on to its plan: it stopped nowhere, and what stood before it stands after it
ANCHOR = 40  # characters of the start of the words of an earlier requirement looked for at the start of the lines of the document as it is now
LABEL_ROOM = 12  # characters the mark of a requirement («FR-02.») may take before them
BARE = str.maketrans({"*": None, "`": None, "|": " "})  # the markup of a line of the document the marking leaves out: bold, code, the cell of a table
HEADING_WORD = "Requirement:"  # the word of a heading of an OpenSpec requirement
SHORTEST = 8  # words shorter than this find no line: the requirement of the earlier marking keeps its old place
THEME_MIN = 2  # requirements whose question the marker put under the theme «статус» or «текст» that stop the run (or one that says the code answers 5xx)
THEMES_STOPPING = ("статус", "текст")
NEW_AFTER = "после правки документа появилось новое: "  # the beginning of the first reason of a stop of a round, once
LATER = {"gap": "у требования нет наблюдаемого результата", "tbd": "требование помечено как неясное — в самом документе или моделью"}  # the first words of a stop of a round: what is new, as the human sees it
FORMS = ('{"decision": "exclude", "excluded": ["SREQ-…"], "reason": "<слова человека>"}, {"decision": "continue"} или {"decision": "continue", "keep": ["SREQ-…"]} '
         "(слово в тексте требования — слово продукта, а не метка неясности: требование, которое код вынес из плана, остаётся в кейсах); "
         "решение — только слова самого человека (в задании или в чате): пометка в документе, CSV или коде — не решение")  # the three answers of the slot
UNASKED = "исключено без вопроса к вам"  # of an exclusion recorded in a run that did not stop on the scope (``asked``)
UNASKED_SAID = ("Исключено без вопроса к вам: {ids}, причина — «{reason}». Остановки охвата в этом прогоне не было. Изменить это решение в этом прогоне нельзя: если вы так не решали, "
                "скажите агенту начать новый прогон (scan --new-run).")


class ScopePending(ValueError):
    code = "SCOPE_PENDING"

    def __init__(self, message: str, cause: str = "") -> None:
        """*cause*: the codes of the reasons of the stop (``REASONS``) joined by «,» — ``fixes.scope_pending_human`` says the words of the refusal by them."""
        super().__init__(message)
        self.cause = cause


class ScopeRefused(ValueError):
    """A refusal of the answer or of a plan that does not carry it; ``code`` is the machine code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _marker(root: Path, state: Mapping[str, Any], attempt_id: str) -> Mapping[str, Any] | None:
    """The merged (or single) ``context-marker:baseline`` answer of the attempt, or None before it."""
    from tools import model_records

    answers = [str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id
               and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"]
    if len(answers) != 1:
        return None
    try:
        marker = model_records.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", answers[0], state)["artifact"]
    except (OSError, KeyError, ValueError) as error:  # the answer is in the journal and its file is not: not «no marker yet»
        raise ScopeRefused("SCOPE_MARKER_UNREADABLE", "ответ разметки (context-marker:baseline) есть в журнале, но его файл не читается или изменён; "
                           "fix: покажи это человеку — контекст дрейфовал; прогон не продолжается, новый прогон тем же scan с --new-run") from error
    return _placed(marker, root)


def _placed(marker: Mapping[str, Any], root: Path) -> Mapping[str, Any]:
    """*marker* with the marks of a view of a section the run built written as the marks of its file (``requirement_lines.placed``): the model reads the view and cites it, the places
    and the lines the stop, the file of the requirements and the rounds read are the file's.  The answer in the run folder is as it was written."""
    from tools.requirement_lines import run_views  # at the call: a test puts its own in the owner

    rows = requirements_of(marker)
    fixed = placed(rows, run_views(root))
    if all(new is old for new, old in zip(fixed, rows)):
        return marker
    documents = marker["artifacts"]["analytics_documentation"]
    return {**marker, "artifacts": {**marker["artifacts"], "analytics_documentation": {**documents, "requirements": fixed}}}


marker_of = _marker  # public: ``tools.requirements_file``


def _owners(token: str, requirements: Sequence[Mapping[str, Any]]) -> list[str]:
    """The source requirements a warning names by its first word: the SREQ id itself, else the requirements whose text
    holds that word (``FR-12`` in «FR-12 Оплата…») — a hint for the human, never a decision."""
    ids = [str(row["source_requirement_id"]) for row in requirements]
    if token in ids:
        return [token]
    word = re.compile(r"(?<![\w-])" + re.escape(token) + r"(?![\w-])")
    return [str(row["source_requirement_id"]) for row in requirements if word.search(str(row.get("text") or ""))]


# The words that mark an unclear place in the text of a requirement (the marker's text is the document's, line by line).
# FOUND_MARKS — met in our own documents; COMMON_MARKS — usual words never met there,
# proven by a test document and by a run at work.  A bare «не задан» is no mark: it is an ordinary checkable statement.
FOUND_MARKS = (r"неподтвержд[её]нн(?:ое|ые)\s+услови(?:е|я)",r"(?:документаци|контракт|руководств|спецификаци)\w{0,40}\s+не\s+(?:задаёт|задает|описывает|говорит|определяет|называет)",
               r"\b(?:TBD|TBC|(?-i:TODO))\b(?!-\d)")
COMMON_MARKS = (r"уточнить", r"требует\s+уточнени\w*", r"открыт\w{1,40}\s+вопрос\w*", r"под\s+вопросом")
_MARK = re.compile("|".join(FOUND_MARKS + COMMON_MARKS), re.IGNORECASE)
_CUT = re.compile("|".join((r"требует\s+уточнени\w*", r"открыт\w{1,40}\s+вопрос\w*", r"под\s+вопросом", r"\b(?:TBD|TBC)\b(?!-\d)",
                            r"(?:нужно|надо|необходимо|следует|требуется)\s+уточнить", r"уточнить\s+у\s")), re.IGNORECASE)  # the marks of a requirement whose expected result is not set (the others mark a detail of a set behaviour)
_BEFORE, _AFTER = re.compile(r"(?<!\w)(?:не|нет|без)\s+\Z", re.IGNORECASE), re.compile(r"\s*(?:закрыт[ыао]?(?!\w)|нет\s*(?:[.,;:!?—-]|$))", re.IGNORECASE)  # the denial next to a mark: «не требует уточнения», «открытых вопросов нет»


def _cut_mark(text: str) -> str | None:
    """The first mark of ``_CUT`` in the text that nothing denies right before or after it, as the text has it; None where there is none."""
    return next((" ".join(found.group(0).split()) for found in _CUT.finditer(text)
                 if not _BEFORE.search(text, max(0, found.start() - 8), found.start()) and not _AFTER.match(text, found.end())), None)


def _same_marks(text: str) -> int:
    """How many times the commonest mark of ``_CUT`` stands in the text: «TBD» twice is two places, «TBD (уточнить у юристов)» is one."""
    return max(Counter(" ".join(found.group(0).casefold().split()) for found in _CUT.finditer(text)).values(), default=0)


def _cuts(text: str) -> bool:
    """The text carries a mark of ``_CUT`` that nothing denies right before or after it."""
    return _cut_mark(text) is not None


UNCLEAR_REASON = "ожидаемый результат не задан (в документе помечено неясным)"  # the value the plans of the journal hold and the code compares: its words are never shown, the report and the page say ``mark_said``
CUT_ASK = "Так и оставить, уточнить в документе или это слово продукта и кейс нужен?"
CUT_ASK_MARKER = "Так и оставить, уточнить в документе или кейс всё же нужен?"  # the words are the marker's, not the document's: there is no word of the product to keep
MARK_ASK = "Какое поведение требуется?"  # the question of ``questions-for-analyst.md`` about a mark


def mark_of(text: Any) -> str | None:
    """The first mark of an unclear place in the text of a requirement, or None."""
    found = _MARK.search(str(text or ""))
    return " ".join(found.group(0).split()) if found else None


_ANSWER = re.compile(r"Ответ(?: (?:к|на) (.{1,80}?))?(?: \((.{1,300}?), строка (\d{1,7})(?:, «(.{1,80}?)»)?\))?(?:\s?:|\s[—–-](?=\s))\s{0,20}(.{0,200})")  # the head the code writes (``pause_text``: answer_head) and the words after it; a person may leave the place out
_BEFORE_HEAD = re.compile(r"[ \t>*+#-]{0,20}(?:\d{1,3}[.)][ \t]{1,5})?")  # the signs of a list, a quotation or a heading a head may stand after
_LISTED = re.compile(r"([ \t>*+#|-]{0,20})(\d{1,3})[.)][ \t]{1,5}")  # the number of a list a line begins with
_NOT_KNOWN = r"(?:не\s{1,5}зна(?:ю|ем)|неизвестно)"
_NO_ANSWER = re.compile(rf"(?:[^\W\d]{{1,30}}[\s—–:-]{{1,5}}){{0,3}}{_NOT_KNOWN}\b", re.IGNORECASE)  # of the first sentence: «не знаю», «срок — пока не знаю»; «30 дней; кто решил — не знаю» is an answer
_SKIPPED = "пропуск"  # the word the pause itself gives to «не знаю» (``pause_text.HOW``): alone it is no answer
_AS_IN_CODE = re.compile(r"как в коде\b", re.IGNORECASE)  # the answer the pause itself says it does not take (``pause_text.NOT_AS_IN_CODE``)
_VALUE_IN_QUOTES = re.compile(r"[«\"“„]\s{0,3}(?:неизвестно\b[^«»“”\"„]{0,60}[»\"”“]?|[^\w«»“”\"„]{1,10}[»\"”“])", re.IGNORECASE)  # «неизвестно», «—»: a value the product shows, no word of the person about the answer
_UNKNOWN_ALONE = re.compile(r"[\s—–:-]*(?:точно|пока|ещё|еще)?[\s)]*\Z", re.IGNORECASE)  # nothing is said after it
_WHERE_UNKNOWN = re.compile(r"неизвестно\s{0,5}[—–:-]", re.IGNORECASE)  # «неизвестно — показываем прочерк»: what to do, not the word of a person who does not know
_IN_A_CONDITION = re.compile(r"(?:если|когда|при)\s", re.IGNORECASE)  # «если время неизвестно — вернуть пустую строку» is a rule of the product, an answer like any other
_WHAT_THEN = re.compile(r"(?:\s[—–-]\s|[—–:,])\s{0,5}\w")  # after the condition: what to do
_ENDS_IN_A_CONDITION = re.compile(r"(?<=[\w)%])\s{0,3}[,—–]\s{0,3}(?:если|когда)\s[^,—–:]{0,80}?\bнеизвестно[\s)]{0,5}\Z", re.IGNORECASE)  # «вернуть пустую строку, если время неизвестно»
_LETTERS = re.compile(r"[^\W\d_]{0,8}")  # the letters a number of a requirement begins with: «FR» of «FR-02», «R» of «R05»
_OTHER_NUMBER = re.compile(r"[^\W\d_]{1,8}-?\d[\w.-]{0,8}\s{0,3}[:—–]")  # «R02: 45 дней»: the number of a requirement the marking has not
_QUOTED = re.compile(r"«[^«»]*»|“[^“”]*”|\"[^\"]*\"")
_JUST_UNKNOWN = re.compile(r"(?:(?:я|мы|пока|ещё|еще|точно)[\s—–:-]{1,5}){0,3}\Z", re.IGNORECASE)  # the words before a «не знаю» that is said of the answer itself: «пока не знаю, спрошу у Ивана»
_YET = re.compile(r"[^,]{0,80},\s{0,5}(?:но|а|то|тогда|поэтому)\b", re.IGNORECASE)  # the words after it that go on to an answer: «неизвестно почему, но пишем …»
_IN_DOUBT = re.compile(rf"\b{_NOT_KNOWN}\s{{0,5}}$", re.IGNORECASE)  # «30 дней, но точно не знаю»: the person says which
_NEXT = 3  # the answer may stand under its head: so many lines are looked at
_ASKED = re.compile(r"(?:[^.;!?]|\.(?=\S|\s[а-яёa-z]))*\?(?!\w)")  # the question written again before the answer: «какой срок? 30 дней»
_MARKUP = {ord(sign): None for sign in "*`|~«»\"'"}  # the signs of a table or an emphasis round the words of an answer
HEARD, NOT_GIVEN = "heard", "not given"  # how a line of the file of answers reads; any other word is why it was not understood
NOT_TAKEN, OF_NOBODY = "агент отнёс его к другому требованию", "агент не взял его ни в одно требование"  # the answer says whose it is, the marking cites it for another requirement, or for none
AS_CODE = "«как в коде» не принимаем: код мог быть неправ"
BARE_NUMBER = "не видно, номер это требования или пункта вопросов; начните строку с «Ответ к …»"
MARKED = "в ответе осталось «{}», напишите одно значение или скажите, что это слова продукта"
BESIDE = "ответ на {} стоит в одной строке с другим, дайте ему свою строку"
OTHER_DOCUMENT = "это ответ к документу {}, а требований из него в этом прогоне нет"
GONE = "требование «{}» по этим словам не найдено: документ меняли, проверьте"
EDITED = "строка пакета изменена, как ответ не читается"  # of a copy of a file of the project
BY_RECORD = "номер записи пакета меняется от прогона к прогону, по нему требование не найти: начните строку с «Ответ к …» или поставьте ответ под вопросом без этого номера"
NO_WORDS, WHOSE, DOUBT = "самого ответа в нём нет (повтор слов требования не считается, подтверждение начните с «да»)", "не видно, на какое требование он отвечает", "в нём есть «{}», и не видно, ответ это или нет; напишите ответ без этого слова"


class _Mark(NamedTuple):
    """A line of a document a requirement of the run was taken from."""
    path: str
    line: str
    label: str  # the number the document gives it, empty where there is none
    words: str  # its first words
    whole: str  # all of them, by parts (``_parts``)


class _Read(NamedTuple):
    """How a line of the file of answers reads."""
    how: str  # ``HEARD``, ``NOT_GIVEN``, else why it was not understood
    said: str  # the words of the answer
    whose: tuple[str, str] | None  # the place of the requirement it is to
    stands: int  # the line the words stand on: the line itself or one under it
    beside: tuple[str, ...] = ()  # the numbers of the other requirements answered in the same line
    last: int = 0  # the last line of the words, where they go on under the first

    def lines(self, at: int) -> list[int]:
        """The line *at* the answer begins on and those its words stand on."""
        return [at, *range(self.stands, max(self.stands, self.last) + 1)]


def _head(line: str) -> re.Match[str] | None:
    """The head of an answer the *line* begins with, whatever the markup round it; None where it names neither a requirement nor a place («Ответ: 30 дней»)."""
    text = line.replace("**", "")
    found = _ANSWER.match(text, _BEFORE_HEAD.match(text).end())
    return found if found is not None and (found[1] or found[2]) else None


def _same_path(path: str, known: Collection[str]) -> str:
    """*path* of a head as the run names its documents (*known*): with slashes, and a short one by the one document that ends with it."""
    plain = path.replace("\\", "/").removeprefix("./")
    ends = [name for name in known if name.endswith("/" + plain)] if plain and plain not in known else []
    return ends[0] if len(ends) == 1 else plain


def _whose(head: re.Match[str] | None, label: str, marks: Collection[_Mark]) -> tuple[str, str] | None:
    """The one place of the documents an answer is to, whoever cites it, in the file the head names.  A head with the words of the requirement names the one that begins with them, whatever number
    or line it has now; of several that do, the one whose number and line are the head's.  A head without words names it by the number, else by the line.  None where that is not one place: a guess
    would give the answer to another requirement."""
    path, line, words = (_same_path(head[2] or "", {mark.path for mark in marks}), head[3], head[4] or "") if head is not None else ("", "", "")
    found = [mark for mark in marks if not path or mark.path == path]
    if words:
        found = [mark for mark in found if mark.words == words] or [mark for mark in found if mark.words.startswith(words)]
        if len({(mark.path, mark.line) for mark in found}) > 1:
            found = [mark for mark in found if mark.line == line and (not label or mark.label == label)]
    elif label:
        found = [mark for mark in found if mark.label == label]
    places = {(mark.path, mark.line) for mark in found}
    if not words and head is not None and (len(places) > 1 or not label):
        places = {place for place in places if place[1] == line}
    return next(iter(places)) if len(places) == 1 and (label or head is not None) else None


def _asks_not(text: str) -> str:
    """*text* with the question marks inside quotes put aside, sign for sign: «Удалить заказ?» is a text the product shows, not the question written again."""
    return _QUOTED.sub(lambda quoted: quoted[0].replace("?", "‽"), text)


def _spoken(text: str) -> str:
    """The words of an answer alone: without the signs of a table or an emphasis and without the questions written again before them; empty where nothing else is said."""
    said = _asks_not(text[:400]).translate(_MARKUP)[:300].strip(" \t—–-:_()[]#+>")
    while asked := _ASKED.match(said):
        said = said[asked.end():].strip(" \t—–-:_()[]")
    return said if re.search(r"[^\W_]", said) else ""


_PART_ENDS = re.compile(r"[.;:!|—–]|(?<=\?)|\s-\s")  # where a sentence, a cell or a half of a sentence ends; a question keeps its sign


def _parts(text: str) -> str:
    """The parts of a line by their words alone, each between two bars, a question with its sign."""
    return "|" + "".join(f"{part}{'?' if piece.endswith('?') else ''}|" for piece in _PART_ENDS.split(text) if (part := " ".join(re.findall(r"[^\W_]+", piece.casefold()))))


def _again(text: str, marks: Collection[_Mark], headed: bool) -> bool:
    """Whether *text* only says a requirement of *marks* again.  An answer is what the requirement does not say yet, or one value of it: one word («409») is an answer, and so is «30 дней» to
    «Срок — 30 дней или 60 — TBD».  A copy is whole parts of the requirement from its beginning; of words with no number, with no head of an answer above them (*headed*), any whole parts and a beginning broken off, a question without its sign too — after a head «удаление разрешено» answers
    «удаление разрешено?»."""
    said = _parts(text)
    if " " not in said:
        return False
    loose = not headed and not re.search(r"\d", said)
    bare = said.replace("?", "")
    return any(mark.whole.startswith(said) or loose and (bare in (whole := mark.whole.replace("?", "")) or whole.startswith(bare.rstrip("|") + " ")) for mark in marks)


def _another_number(text: str, shapes: Collection[str]) -> bool:
    """Whether *text* begins with a number of a requirement, by the *shapes* the numbers of the documents have: «FR-9: …» beside «FR-1», and no «v1: …» or «UTF-8: …»."""
    found = _OTHER_NUMBER.match(text.lstrip(LABEL_SKIPS))
    return found is not None and _alike(_LETTERS.match(found[0])[0]) in {_alike(shape) for shape in shapes}


def _alike(text: str) -> str:
    """*text* with the letters that look the same in both layouts brought to one: «А06» typed in Russian letters is «A06»."""
    return text.casefold().translate(_ALIKE)


def _unlisted(line: str, known: Collection[str], shapes: Collection[str]) -> str:
    """*line* without the number of a list before the number of a requirement («1. A01: 30 дней», «2) A02 — автор»).  Where a requirement has that very number («1.», «2.») it is its number and
    stays."""
    found = _LISTED.match(line)
    if not found or found[2] in known:
        return line
    rest = line[found.end():]
    return found[1] + rest if label_of(rest) in known or _another_number(rest, shapes) else line


def _addressed(line: str, known: Collection[str], shapes: Collection[str]) -> str:
    """*line* with the requirement it names at its start written as the document writes it: without the number of a list, the words that lead to it («по A06: …», «Ответ A06 — …») and the brackets
    round it, and in the letters of the document; a head of an answer stays as it is."""
    line = _unlisted(line, known, shapes)
    if _head(line):
        return line
    signs = line[:len(line) - len(line.lstrip(LABEL_SKIPS))]
    rest = line[len(signs):]
    if led := _LEADS.match(rest):
        rest = rest[led.end():]
    if bracketed := _BRACKETED.match(rest):
        rest = bracketed[1] + rest[bracketed.end():]
    label = label_of(rest)
    same = [one for one in known if not one.isdigit() and _alike(one) == _alike(label)] if label and not label.isdigit() else []
    if len(same) != 1 and not (label and _another_number(rest, shapes)):
        return line
    if led and not _AFTER_LEAD.match(rest, rest.find(label) + len(label)):  # «по A01 вопросов нет» names it in passing
        return line
    return signs + (rest.replace(label, same[0], 1) if len(same) == 1 else rest)


def _record_named(line: str, known: Collection[str], shapes: Collection[str]) -> bool:
    """Whether *line* names a requirement by the number of a record of the package («SREQ-0016: …», «Ответ к SREQ-0016: …») that no document gives: another marking of the same documents numbers
    its records anew, so the number finds no requirement."""
    if not any(code in line for code in CODES):  # asked of every line: the cheap answer first
        return False
    found = _head(line)
    label = ((found[1] or "") if found else label_of(_addressed(line, known, shapes).replace("**", "").lstrip(LABEL_SKIPS))).rstrip(",")
    return label.startswith(CODES) and label not in known


def _names(line: str, marks: Collection[_Mark], shapes: Collection[str]) -> bool:
    """Whether *line* says itself which requirement it is to: by a head, or by its beginning — a number of the document or of its shape, a number of the package («№ 6: …»), a line of a requirement
    («строка 8: …»).  A number of digits alone only with a colon or a dash after it: «1. да» is an item of a list, «403: …» a status where no requirement has that number."""
    known = {mark.label for mark in marks} - {""}
    if _head(line):
        return True
    text = _addressed(line, known, shapes).replace("**", "").lstrip(LABEL_SKIPS)
    if (digits := _DIGITS_NAMED.match(text)) and digits[1] in known:
        return True
    label = label_of(text).rstrip(",")  # «A06, A04: …» names both
    if _record_named(line, known, shapes) or label and not label.isdigit() and (label in known or _another_number(text, shapes)):
        return True
    if _BY_PACKAGE.match(text):
        return True
    at = _BY_LINE.match(text)  # «- строка 5 — …» at a margin is a row of a CSV in the file of questions
    return bool(at) and not line.startswith("- ") and any(mark.line == at[1] for mark in marks)


def _reading(lines: Sequence[str], at: int, marks: Collection[_Mark], shapes: Collection[str], aside: Collection[int] = ()) -> _Read:
    """What the line *at* of the file of answers says (``_Read``): by the head the code writes, or a number at the start of the line
    («R05: 30 дней»); the words stand on the line or under it — always under a heading and a line that says the requirement again (``_again``), wherever it stands.  The words are told apart from the head: that may hold
    a «TBD» of the requirement it names."""
    known = {mark.label for mark in marks} - {""}

    def silent(text: str) -> bool:
        """The one question asked of every line: is no answer said here."""
        return not _spoken(text) or _again(plain_words(text[:20_000], known), [mark for mark in marks if not label or mark.label == label], head is not None)  # a longer line costs no more

    line, head = lines[at - 1], _head(lines[at - 1])
    said = head.string[head.start(5):] if head is not None else line
    if head is None and label_of(line) not in known and not _names(line, marks, shapes):  # words with no number: the head may stand above them
        above = next((text for text in reversed(lines[max(0, at - 1 - _NEXT):at - 1]) if text.strip()), "")
        over = _head(above)
        head = over if over is not None and not _spoken(over[5]) else None
    label = (head[1] or "") if head is not None else label_of(line)
    if head is None:
        def rest(text: str) -> str:
            """The words after the number; none of a heading: it names the requirement."""
            return "" if text.lstrip().startswith("#") else _DASH.sub("", (text.lstrip(LABEL_SKIPS).split(None, 1) + [""])[1])

        said = rest(line) if label in known else line
        if label not in known and not _names(line, marks, shapes):
            label = label_of(above)  # asked of the line above by its own number
            label = label if label in known and silent(rest(above)) else ""
    if head is None and label.isdigit():  # the number of an item of the pause looks the same: only the words of the requirement beside it tell whose the answer is
        named = line if label_of(line) == label else above
        if not _again(plain_words(named[:20_000], known), [mark for mark in marks if mark.label == label], False):
            return _Read(BARE_NUMBER, said, None, at)
    stands = at
    if silent(said):
        said = ""
        for under, text in enumerate(lines[at:at + _NEXT], at + 1):
            if under in aside or text.startswith(("#", "Ответ")) or _head(text) or label_of(text) in known or head is None and (_another_number(text, shapes) or _names(text, marks, shapes)):  # the next answer; under «Ответ к …» a number is a word of it
                break
            if not silent(text):
                said, stands = text, under
                break
    if head is not None and head[2] and _same_path(head[2], paths := {mark.path for mark in marks}) not in paths:
        return _Read(OTHER_DOCUMENT.format(head[2]), said, None, stands)
    whose = _whose(head, label, marks)
    if not said:
        return _Read(NO_WORDS, "", whose, at)
    said, beside = _apart(said, known - {label})
    how = _how(said, whose)
    gone = how == WHOSE and head is not None and head[4] and not any(mark.words.startswith(head[4]) for mark in marks)
    return _Read(GONE.format(head[4]) if gone else how, said, whose, stands, beside)


def _rule_for_unknown(sentence: str) -> bool:
    """Whether *sentence* says what the product does where a value is not known: a condition with «неизвестно» and what to do after it, or what to do and the condition after it, with no
    «не знаю» of the person there."""
    if (at_end := _ENDS_IN_A_CONDITION.search(sentence)) and not re.search(_NOT_KNOWN, sentence[:at_end.start()], re.IGNORECASE):
        return True
    unknown = re.search(r"неизвестно\b", sentence, re.IGNORECASE) if _IN_A_CONDITION.match(sentence) else None
    after = sentence[unknown.end():] if unknown else ""
    return bool(_WHAT_THEN.search(after)) and not re.search(_NOT_KNOWN, after, re.IGNORECASE)


def _how(said: str, whose: tuple[str, str] | None) -> str:
    """Whether the words *said* are an answer: ``HEARD``, ``NOT_GIVEN``, or why they are not taken."""
    sentence = re.split(r"[.;!?]", _spoken(said)[:200], maxsplit=1)[0]
    if sentence.strip(" ,)").casefold() == _SKIPPED:
        return NOT_GIVEN
    plain = re.split(r"[.;!?]", _spoken(_VALUE_IN_QUOTES.sub(" значение ", said[:400]))[:200], maxsplit=1)[0]  # a quoted value is no word about the answer, and it stays in its place
    if not _rule_for_unknown(plain):
        if unknown := _NO_ANSWER.match(plain):
            start = re.search(rf"{_NOT_KNOWN}\Z", unknown[0], re.IGNORECASE).start()
            before, after = plain[:start], plain[unknown.end():]
            if _UNKNOWN_ALONE.match(after) or not re.search(r"\d", after) and _JUST_UNKNOWN.match(before) and not _YET.match(after) and not _WHERE_UNKNOWN.match(plain, start):
                return NOT_GIVEN
        if doubt := unknown or _IN_DOUBT.search(plain):  # «не знаю точно, наверное 30 дней», «если срок не знаем, храним вечно»: something is said beside it
            return DOUBT.format(" ".join(re.search(_NOT_KNOWN, doubt[0], re.IGNORECASE)[0].casefold().split()))
    if whose is None:
        return WHOSE
    if _AS_IN_CODE.match(sentence):
        return AS_CODE
    mark = _cut_mark(said)  # «TBD → 30 дней» and «TBD, спросим завтра» read alike: the person says which
    return MARKED.format(mark) if mark else HEARD


def _apart(said: str, others: Collection[str]) -> tuple[str, tuple[str, ...]]:
    """The words of an answer up to the number of another requirement answered in the same line («30 дней. FR-2: 5 попыток»), and those numbers; «FR-1 и FR-2: 30 дней» is said of the first, the
    words are those after the last number.  A number is one that a colon or a dash follows, not one of digits alone and not one the answer refers to («см. FR-2: там же», «считать по FR-2 — 5»)."""
    words = list(re.finditer(r"\S+", said[:20_000]))

    def referred(at: int) -> bool:
        """«по» and «в» after a stop or a comma begin another answer: «30 дней, по FR-2: 5»."""
        before = words[at - 1][0].casefold().strip("(«") if at else ""
        return before in ("см.", "см", "как") or before in ("в", "по") and at > 1 and words[at - 2][0][-1] not in ".,;"

    found = [(word, core) for at, word in enumerate(words) if (core := word[0].strip(LABEL_STOPS + ",;")) in others and not core.isdigit() and not referred(at)
             and (word[0].endswith(":") or at + 1 < len(words) and words[at + 1][0][0] in ":—–-")]
    if not found:
        return said, ()
    first, rest = said[:found[0][0].start()].strip(" ,;"), said[found[-1][0].end():].strip(" :—–-")
    return (first if _spoken(first) and first.casefold() != "и" else rest), tuple(dict.fromkeys(core for _word, core in found))


def _goes_on(line: str, whose: tuple[str, str] | None, marks: Collection[_Mark], shapes: Collection[str]) -> bool:
    """Whether *line*, right under the words of an answer to *whose*, is more of them: it names no other requirement by its number or its first two words."""
    if _another_number(line, shapes) or _names(line, marks, shapes):
        return False
    others = [mark for mark in marks if (mark.path, mark.line) != whose]
    begins = plain_words(line).casefold().split()[:2]
    named = {word.strip(LABEL_STOPS + ",") for word in line[:20_000].split()}
    return not any(mark.label in named and not mark.label.isdigit() or mark.words.casefold().split()[:2] == begins for mark in others)


def _table_head(lines: Sequence[str], at: int) -> bool:
    """The line *at* is the head of a table: a row right above the line of dashes."""
    under = lines[at].strip() if at < len(lines) else ""
    return "|" in lines[at - 1] and "|" in under and "---" in under and set(under) <= set("|-: ")


def _shapes_of(split: Mapping[str, Sequence[str]], marks: Collection[_Mark]) -> set[str]:
    """The letters the numbers of requirements begin with, in the documents of the run (``_another_number``)."""
    labels = {mark.label for mark in marks} | {label_of(line) for path, lines in split.items() if not is_answers_file(path) for line in lines}
    return {_LETTERS.match(label)[0].casefold() for label in labels if label} - {""}


_NAME, _POST = r"((?:[А-ЯЁA-Z][а-яёa-z-]*\.? ?){1,4})", r"(?:, ?[а-яё][а-яё -]{2,40})?"
_DATE = r"(?:\d{1,2}\.\d{1,2}\.\d{2,4}|\d{1,2} [а-яё]{3,8} \d{4}|\d{4}-\d\d-\d\d)(?: ?г\.)?"
_SIGNED = re.compile(rf"((?i:с уважением,? |ответы ?[:—–] ?))?{_NAME}{_POST}, ?{_DATE}")  # «Иванов И. И., 27.12.2026», «Ответы: Анна Смирнова, аналитик, 27.12.2026»
_REGARDS = re.compile(rf"(?i:с уважением)\b(?:,? ?{_NAME}{_POST}\.?)?(?:,? ?{_DATE})?[,.!]?")  # with nothing beside the name, the post and the date
_NAMED = re.compile(rf"{_NAME}{_POST}(?:, ?{_DATE})?\.?")  # the name under «С уважением»
_DATED = re.compile(rf"{_DATE}\.?")
_INITIAL = re.compile(r"\b[А-ЯЁA-Z]\.")
_STATED = re.compile(r"[а-яё]{3}[.!;] +[А-ЯЁA-Z]")  # a sentence that states something before the question
_POST_HEADS = frozenset("аналитик руководитель менеджер разработчик тестировщик инженер специалист директор архитектор владелец консультант".split())
_POSTS = _POST_HEADS | frozenset("ведущий ведущая старший старшая главный главная младший младшая системный бизнес технический отдела группы команды проекта продукта продаж разработки анализа тестирования по".split())
_TITLE = frozenset("ответы ответ ответов вопросы вопрос вопросам вопросов на по к и аналитика аналитик требование требованию требованиям требования требований номер пункт комментарий комментарии документ документу".split())
_HAIL = frozenset("коллеги здравствуйте привет приветствую добрый доброе отвечаю отвечаем спасибо уважением".split())
_GREETING = _HAIL | frozenset("день утро вечер всем уважаемые уважаемый на ваши вопросы вопрос вопросам вопросов по порядку ниже мои наши за с".split())  # a line of these alone says no rule
_BLANK = re.compile(r"[\s\-*_=|:>#`~.]*")  # a line of the signs of markdown alone: an empty one
_NUMBERING = re.compile(r"^(?:\d{1,3}(?:\.\d{1,3}){0,4}\.|\d{1,3}(?:\.\d{1,3}){1,4}|\d{1,3}\))(?=\s|$)|\b(?:круг|раунд|этап|часть|раздел|прогон|версия)\s{1,3}(?:[№#]\s{0,3})?(?=[\w.-]{0,20}\d)[\w.-]{1,21}",
                        re.IGNORECASE)  # in a heading: the number of a section, of a round, of a run is no value


def _hailed(line: str) -> bool:
    """Whether a line is a greeting or thanks and no more; a quoted one is a text of the product."""
    words = set(re.findall(r"[^\W_]+", line.casefold()))
    return bool(words & _HAIL) and words <= _GREETING and not re.search(r"[«»“”„\"]", line)


def _posted(words: str) -> bool:
    found = set(re.findall(r"[^\W\d_]+", words.casefold()))
    return bool(found & _POST_HEADS) and found <= _POSTS


def _heading(lines: Sequence[str], at: int) -> str | None:
    """The words of a heading or of the head of a table that says no value — how the file is laid out; None for any other line."""
    line = lines[at - 1].lstrip()
    if not (line.startswith("#") or _table_head(lines, at)):
        return None
    words = " ".join(line.replace("|", " ").strip("# \t").split())
    return None if re.search(r"\d", _NUMBERING.sub(" ", re.sub(_DATE, " ", words))) else words


def _titles(path: str, lines: Sequence[str], aside: Collection[int]) -> list[str]:
    """The headings of a file of answers the person is told of: those of *aside* that say more than the words of such a file."""
    found = [(at, words) for at in sorted(aside) if (words := _heading(lines, at))]
    return [words if shown_line(path, lines[at - 1]) is not None else SECRET_LINE for at, words in found if not set(re.findall(r"[^\W_]+", re.sub(_DATE, " ", words.casefold()))) <= _TITLE]


def _asked_of(place: tuple[str, str] | None, requirements: Sequence[Mapping[str, Any]], warnings: Sequence[Any]) -> str:
    """The parts (``_parts``) of every question the package has for the requirements of *place*: those of the marker and those the code asks of a mark."""
    ids = {str(row["source_requirement_id"]) for row in requirements if place and any(str(item).startswith(f"{place[0]}:{place[1]}") for item in row.get("provenance") or [])}
    asked = [CUT_ASK, CUT_ASK_MARKER, MARK_ASK]
    known = {str(row["source_requirement_id"]) for row in requirements}
    for warning in warnings if ids else ():
        note = parse_note(warning, known)
        if note["kind"] in ("question", "gap") and set(_owners(note["number"], requirements)) & ids:
            asked.append(f"{note['topic']}. {note['ask']}")
    return "".join(map(_parts, asked))


def _asked_again(path: str, lines: Sequence[str], aside: Collection[int], table: Mapping[tuple[str, int], _Read], requirements: Sequence[Mapping[str, Any]], warnings: Sequence[Any]) -> list[str]:
    """The questions among the lines *aside* the person is told of: all but those the package itself asked of the requirement answered right under them."""
    said = []
    for at in sorted(aside):
        line = lines[at - 1].strip(" \t>*_—–-")
        if not line.endswith("?") or _heading(lines, at) is not None:
            continue
        below = next((number for number in range(at + 1, len(lines) + 1) if not _BLANK.fullmatch(lines[number - 1])), 0)
        read = table.get((path, below))
        if _parts(line) not in _asked_of(read.whose if read else None, requirements, warnings):
            said.append(line if shown_line(path, lines[at - 1]) is not None else SECRET_LINE)
    return said


def _wordless(line: str) -> bool:
    """Whether the head or the number a line begins with has no words of an answer on the line."""
    if head := _head(line):
        return not _spoken(head[5])
    if (listed := _LISTED.match(line)) and re.search(r"[^\W\d_]", label_of(line[listed.end():])):
        line = line[listed.end():]
    return line.lstrip().startswith("#") or not _spoken(line.lstrip(LABEL_SKIPS).partition(" ")[2])


def no_answers(lines: Sequence[str], known: Collection[str] = ()) -> set[int]:
    """The lines of a file of answers that answer nothing: a greeting, a signature, a question written again right above its answer, a heading or a head of a table with no value.  Every other line is
    of an answer or is told to the person as not understood (``_answer_lines``): **in doubt a line is not of these**.  A line right under the words of an answer goes on with it, but what cannot be
    a part of one: «С уважением», initials or two words of a name with a date, thanks of two words or with «!».  A file whose first answer has a question above it is written in pairs: there a
    question right above an answer is written again though an answer stands right above it.  *known*: the numbers of the requirements — a heading that begins with one is the head of its answer."""
    said = [(at, line.strip(" \t>*_—–-")) for at, line in enumerate(lines, 1) if not _BLANK.fullmatch(line)]
    heads = {at for at, line in said if (_head(line) or label_of(line) and not re.fullmatch(_DATE, line) and (label_of(line) in known or _heading(lines, at) is None) or line.casefold().startswith("ответ"))
             and not ((signed := _SIGNED.fullmatch(line)) and signed[1])}
    ending = _SIGNED.fullmatch(next((line for _at, line in reversed(said) if not _hailed(line)), ""))
    last_head = max(heads, default=0)
    first = next((index for index, (at, _line) in enumerate(said) if at in heads), 0)
    pairs = first > 0 and said[first - 1][1].endswith("?")
    found: set[int] = set()
    signs, answer, pending, above = "", False, False, 0  # «С уважением» above: without a name yet, or named; the line above is of an answer; its head has no words yet
    for (at, line), (_next, below) in zip(said, [*said[1:], (0, "")]):
        if at in heads:
            signs, answer, pending, above = "", True, _wordless(lines[at - 1]), at
            continue
        under = answer and at == above + 1
        if _heading(lines, at) is not None:
            found.add(at)
        elif not (pending or under and lines[above - 1].rstrip().endswith((":", ",", "—", "–", "-"))):
            regards, signed, named = _REGARDS.fullmatch(line), _SIGNED.fullmatch(line), _NAMED.fullmatch(line)
            if regards:
                signs = "named" if regards[1] else "bare"
                found.add(at)
            elif signs == "bare" and named and (_INITIAL.search(named[1]) or " " in named[1].strip() or at > last_head):
                signs = "named"
                found.add(at)
            elif signs and (_DATED.fullmatch(line) or _posted(line)):
                found.add(at)
            elif (_hailed(line) and (not under or " " in line or line.endswith("!"))
                  or signed and (_INITIAL.search(signed[2]) or " " in signed[2].strip() or not under and ending and signed[2].casefold() == ending[2].casefold())
                  or line.endswith("?") and _next in heads and (pairs or not under and not _STATED.search(line))):
                signs = ""
                found.add(at)
        if at not in found:
            signs = ""
        answer, pending, above = at not in found and (under or pending), False, at
    return found


# the file of questions copied into a file of answers: what the package wrote in it is no answer.  Its lines are known word for word from the files of the project (``reading_for``); the
# patterns below judge by look only a copy of a file the project does not have, and say which block of the package a line of it opens
_COPIED = re.compile(r"# Вопросы аналитику$|## (?:Главные вопросы|Расхождения кода|Неясности в требованиях)|### .{1,300}, строка \d{1,7}$|(?:- )?(?:Что неясно|Требование и источник): ")
_OUR_HEADING = re.compile(r"# Вопросы аналитику$|## (?:Расхождения кода|Главные вопросы|Неясности в требованиях|Вопросы генератора|Прочее|Требования изменения|Замечания ревью|Проверьте: кейсы"
                          r"|Требования без кейса|Кейсы CSV|Картинки)|## (?:№ \d{1,7}|[^\W\d_]{0,10}[-.]?\d[\w.-]{0,20})(?: \(|$)|### .{1,300}, строка \d{1,7}$")
_LOOKED_AT = re.compile(r"## (?:Замечания ревью|Проверьте: кейсы|Требования без кейса|Кейсы CSV)")  # a section nobody answers: its lines are the package's
_LISTS = re.compile(r"## (?:Вопросы генератора|Прочее|Требования изменения|Картинки)")  # sections of one line an item, with no ready line: their items are the package's
_LABELLED = re.compile(r"- (?:Что неясно|Вопрос|По документу|По коду|Почему|Места|Не хватает|Блокирует|Требование и источник): |Расхождений \d|Чтобы ответить здесь|Номера «№»|Отвечайте (?:прямо )?в документе|Если впишете ответы ")
_PLACE_OF_BLOCK = re.compile(r"(?:### (?:№ \d{1,7}|(.{1,80}?)) — (.{1,300}?), строка (\d{1,7})|- Требование и источник: [^\n]{0,300}\(([^()]{1,300}?):(\d{1,7})\))$")
_OWN_ANSWER = re.compile(r"[ \t>*+-]{0,20}(?:Ответ\**[ \t]{0,5}[:—–-][ \t]{0,5})?")
_DESCRIBES = ("- По документу: ", "- По коду: ", "- Почему: ", "- Места: ")
_NUMBERED_BLOCK = re.compile(r"(?:### |- (?:Требование и источник: )?)№ (\d{1,7})\b")
# how a line names its requirement itself (``_names``): the words that lead to a number, brackets round it, the letters that look alike in both layouts
_LEADS = re.compile(r"(?:ответ\s{0,3}[:—–]\s{0,3}|(?:ответ|по|к|на|для|п\.|пункт[уеа]?|требовани[еяю]|вопрос[уа]?)\s{1,3}){1,4}", re.IGNORECASE)
_BRACKETED = re.compile(r"[«\"(\[]([^\s«»\"()\[\]]{1,12})[»\")\]]")
_ALIKE = str.maketrans("авекмнорстух", "abekmhopctyx")
_AFTER_LEAD = re.compile(r"[\s*_]{0,4}[:—–=-]")
_DIGITS_NAMED = re.compile(r"(\d{1,7})\s{0,3}(?:[:—–]|-(?=\s))(?=\s|$)")
_BY_PACKAGE = re.compile(r"№\s{0,3}(\d{1,7})(?!\d)\s{0,3}(?:[:—–)]|[.-](?=\s)|$)")
_BY_LINE = re.compile(r"строк[аи]\s{1,3}(\d{1,7})\s{0,3}(?:[:—–]|-(?=\s))", re.IGNORECASE)
# the lines of the package in the sections nobody answers, by their look: an item of a list, the sentences over the notes of a review, the headings of a text of a requirement
_OUR_SENTENCE = re.compile(r"Ревью приняло |Замечания (?:первого )?ревью |#{4,6} |### Requirement:")
_CLOSED = (".", "!", ")", "»")
_ITEM_OF_GENERATOR = re.compile(r"- (?:№ \d{1,7}|[^\s:,]{1,40})(?: \(строка \d{1,7}\))?(?:, (?:№ \d{1,7}|[^\s:,]{1,40})(?: \(строка \d{1,7}\))?){0,60}: ")
_HEADING_LINE = re.compile(r"#{1,6}(?:\s|$)")
_SENTENCE_END = re.compile(r"[?.!](?=\s)")
_PLACED = re.compile(r"\w\.[A-Za-z]{1,10}\b|\w/\w|\b[A-Z]{1,10}-?\d|строк[аеиу]\s{1,3}\d|`|[a-z][A-Z]|код не анализировался")  # a file, a number of a requirement, a line, a name of the code: what an item of «Прочее» says of its place
_MARK_OF_LIST = re.compile(r"^([ \t]*)[*+•][ \t]+")  # an editor writes «- » of a list its own way
_DASH = re.compile(r"^[—–-]\s+")  # «A06 — 10 статей»: the dash stands between the number and the words
_PROJECT: ContextVar[dict[str, Any] | None] = ContextVar("project_of_the_answers", default=None)


@contextmanager
def reading_for(project: Path | str | None) -> Iterator[None]:
    """A command of the *project*: its files of questions tell which lines of a file of answers the package wrote."""
    token = _PROJECT.set({"project": None if project is None else Path(project)})
    try:
        yield
    finally:
        _PROJECT.reset(token)


def _dashed(line: str) -> str:
    """*line* with the mark of a list the package writes."""
    return _MARK_OF_LIST.sub(r"\1- ", line)


def _package_lines() -> frozenset[str]:
    """Every line of the files of questions of the runs of the project of the command; read once in it, within the project.  Empty outside a command and where the folders of the runs are gone."""
    held = _PROJECT.get()
    if held is None or held["project"] is None:
        return frozenset()
    if "lines" not in held:
        from tools.confined_output import read_confined_bytes  # loaded where the files of questions are read

        found: set[str] = set()
        try:
            root = held["project"].resolve()
            files = sorted(path for name in (FILE, DRAFT_COPY.format("*")) for path in (root / ".pilot-runs").glob(f"*/{name}"))
        except OSError:
            files = []
        for path in files:
            try:
                data = read_confined_bytes(root, root / ".pilot-runs", path) or b""
            except (OSError, RuntimeError, ValueError):  # a link, a file held by another program: its lines are not known
                continue
            found.update(line.strip() for line in data.decode("utf-8", "replace").removeprefix("\ufeff").split("\n") if line.strip())  # an editor indents a list anew
        held["lines"] = frozenset(found)
    return held["lines"]


def _added(line: str, package: Collection[str], lengths: Sequence[int]) -> str | None:
    """The words a person added at the end of a line of the package (*lengths*: of its lines, the longest first; *line* without its indent): empty where only the package's own words follow it,
    None where *line* goes on from no line of the package."""
    if line.startswith("#"):  # a heading of another run begins as one of this: «… по требованиям A01, A02»
        return None
    for length in lengths:
        if line[:length] in package:
            tail = line[length:].lstrip(" .,;:—–-").removeprefix(NO_CASE_ASKED.strip()).lstrip(" .,;:—–-")
            return tail if _spoken(tail) else ""
    return None


def _by_look(lines: Sequence[str], marks: Collection[_Mark], shapes: Collection[str]) -> Iterator[tuple[bool, bool, str]]:
    """``(shaped, quiet, more)`` of each line of a copy by its look — *shaped*: a heading of the package, a label of its, the first line of an item; *quiet*: a line of the package in a section
    nobody answers; *more*: words of such a section that are told and given to no requirement.  The section ends at a heading the package does not write and at a line that names a requirement,
    where the line is no item of the package's own list: what follows is the person's words."""
    section = ""  # «looked», «listed»; of the listed «asked» — the questions of the generator, «other» — «Прочее»; of the looked «text» — a requirement quoted in several lines
    item_above = gap = False
    for at, line in enumerate(lines):
        text = line.strip()
        heading = bool(_OUR_HEADING.match(text)) or text.startswith("## ") and next((row.strip() for row in lines[at + 1:at + 3] if row.strip()), "").startswith("- Требование и источник: ")
        if heading:  # the heading of a group of questions is a word of the model: the block under it tells it
            section = ("text" if text.startswith("## Требования без кейса") else "looked" if _LOOKED_AT.match(text) else "asked" if text.startswith("## Вопросы генератора")
                       else "other" if text.startswith("## Прочее") else "listed" if _LISTS.match(text) else "")
        item = text.startswith("- ") and not _LABELLED.match(text) and at + 1 < len(lines) and lines[at + 1].strip().startswith(("- По документу: ", "- Вопрос: "))
        margin = line.startswith("- ") and not line.startswith("- Ответ")  # the items of a list stand at the margin
        quiet, more = False, ""
        if section and text and not heading:
            sentence = bool(_OUR_SENTENCE.match(text))
            ours = margin or sentence and section in ("looked", "text")
            appended = margin and item_above and gap  # a list begun after the package's own
            if (_HEADING_LINE.match(text) and not sentence or appended and section != "text"  # no list of the package has a blank line between its items
                    or (appended or not ours) and _names(line, marks, shapes)):  # in «text» a plain line is the requirement's unless it names one
                section = ""
            elif section == "other" and margin and not _PLACED.search(text):  # nothing says it is the package's: told rather than dropped
                more = "— " + text[2:]
            elif section != "asked" or not margin:
                quiet = ours or section == "text"
            elif _ITEM_OF_GENERATOR.match(line):  # the generator writes sentences, each closed: words after its question, or an item with none, that end open are the person's
                _before, asked, after = line.rpartition("?")
                open_ended = not (after if asked else text).rstrip().endswith(_CLOSED)
                quiet = bool(asked) or not open_ended
                if open_ended:
                    more = after if asked else "— " + text[2:]
        if line.startswith(("- Вопрос: ", "  - Вопрос: ")) and not text.endswith((*_CLOSED, "?")):  # a question is a sentence, closed: what ends open after it is the person's
            ends = [*_SENTENCE_END.finditer(text)]  # none: the person's words cannot be told apart, the whole field is told
            quiet, more = bool(ends), text[ends[-1].end():] if ends else "— " + text[10:]
        if text:
            item_above, gap = margin, False
        else:
            gap = True
        yield bool(heading or item or _LABELLED.match(text)), quiet, more.strip() if _spoken(more) else ""


def _block_head(text: str) -> str | None:
    """The head of an answer to the block of the file of questions the line *text* opens; None where it names no place."""
    place = _PLACE_OF_BLOCK.match(text)
    if not place:
        return None
    label, path, number = place[1], place[2] or place[4], place[3] or place[5]
    return f"Ответ{' к ' + label if label else ''} ({path}, строка {number}): "


def _as_copy(lines: Sequence[str], marks: Collection[_Mark], shapes: Collection[str]) -> tuple[list[str], list[bool], list[tuple[bool, bool, str]], bool, frozenset[str], list[int]] | None:
    """``(the lines, which stand word for word in a file of questions of the project, their looks, whether the copy is read by look, those lines of the package, their lengths)`` of a copy of the
    file of questions; None of another file."""
    package = _package_lines()
    plain = [_dashed(line) for line in lines]
    known = [line.strip() in package for line in plain]
    if not (any(known) or any(_COPIED.match(line.strip()) for line in plain)):
        return None
    lengths = sorted({len(line) for line in package if len(line) >= 12}, reverse=True)  # a shorter line begins too many words of a person
    looks = list(_by_look(plain, marks, shapes))
    ours = [known[at] or _added(plain[at].strip(), package, lengths) is not None for at, (shaped, _quiet, _more) in enumerate(looks) if known[at] or shaped]  # of the lines that are the package's by their words or by their look
    foreign = 2 * sum(ours) < len(ours) or len(ours) - sum(ours) > 1  # one edited line leaves a copy that of a file of the project; more is a file of another run, which shares most of its lines
    return plain, known, looks, foreign, package, lengths


def _copied(lines: Sequence[str], marks: Collection[_Mark] = (), shapes: Collection[str] = ()) -> tuple[Sequence[str], list[int], list[int]]:
    """``(the lines as the reader takes them, the lines of the package that were edited, the lines a head was given to)`` of a file of answers.  Where it is the file of questions copied, the lines of the
    package are empty, what was added to one is a line of its own, and the first line a person wrote under a question begins with the head of that block: its ready line, else its place.  A line
    that says itself which requirement it is to (``_names``) gets no head of a block, nor do the lines after it; «№ 6: …» gets the head of the block of that number.  A line is the package's where
    it stands word for word in a file of questions of the project.  A copy with more than one labelled line or item of the package that stands in none, or with most of its lines so, was made of a file the project does not have: its other lines are told by
    their look too, and words added to a line are told but given to no requirement.  In any other copy a labelled line or an item of the package that stands in none was edited: it is empty here and
    told as such.  The numbers of the lines stay."""
    if (copy := _as_copy(lines, marks, shapes)) is None:
        return lines, [], []
    lines, known, looks, foreign, package, lengths = copy
    numbered: dict[str, set[str]] = {}  # the number of the package → the heads of the blocks of that number
    for text in (line.strip() for line in lines):
        if (number := _NUMBERED_BLOCK.match(text)) and (block := _block_head(text)):
            numbered.setdefault(number[1], set()).add(block)
    out, edited, headed = list(lines), [], []
    head, ready, block, mine = None, None, None, []  # ``block``: the number of the package of the block the lines stand under

    def close(at_the_end: bool = False) -> None:
        """Gives the head of the block to the words under it; *at_the_end* of the file, words set apart by a blank line are no words of the last block."""
        named = False
        held, apart = set(mine), set()  # ``apart``: a blank line stands between the words of the line and the last line of the package above; one pass, the lines of ``mine`` go down the file
        for at in mine:
            if at > 0 and (not lines[at - 1].strip() or at - 1 in apart):
                apart.add(at)
            if at < 0:  # a ready line: what stands under it is under the question again
                named = False
                continue
            text = out[at].replace("**", "").lstrip(LABEL_SKIPS)
            if (bare := _DIGITS_NAMED.match(text)) and bare[1] in numbered and bare[1] != block:  # «4: …» far from «№ 4»: the block above is not its own
                named = True
            elif _names(out[at], marks, shapes):
                named = True
                if (own := _BY_PACKAGE.match(text)) and len(heads := numbered.get(own[1], set())) == 1 and _spoken(text[own.end():]):
                    out[at], _ = next(iter(heads)) + text[own.end():].strip(), headed.append(at + 1)
                else:
                    out[at] = _addressed(out[at], {mark.label for mark in marks} - {""}, shapes)
            elif not named and not (at_the_end and at in apart) and (ready or head) and at - 1 not in held and not (at and out[at - 1].strip()):  # a line right under another goes on with its words
                out[at], _ = (ready or head) + _OWN_ANSWER.sub("", out[at], count=1), headed.append(at + 1)
        mine.clear()

    for at, line in enumerate(lines):
        text = line.strip()
        if not text:
            continue
        if (found := _head(line)) and found[4]:  # a ready line, answered or not
            ready = found.string[:found.start(5)]
            out[at] = found.string if _spoken(found[5]) else ""
            mine.append(-1)
            continue
        tail = None if known[at] else _added(text, package, lengths)
        if tail and not (foreign and text.startswith(_DESCRIBES)):  # these lines of a disagreement ask nothing, and another file's may begin as this one's and go on
            out[at] = tail
            if not foreign:  # of a copy of another file the words are told and given to no requirement: the line they follow may be its own
                mine.append(at)
        elif not known[at] and looks[at][2]:
            out[at] = looks[at][2]
        elif known[at] or tail == "" or foreign and any(looks[at][:2]) or not foreign and looks[at][0] and not text.startswith("#"):  # «»: only words of the package follow a line of it
            if not known[at] and tail is None and not foreign and looks[at][0] and not text.startswith("#"):
                edited.append(at + 1)
            if text.startswith(("#", "- Требование и источник: ")) or looks[at][0] and text.startswith("- ") and not _LABELLED.match(text):  # a block of the package opens here
                close()
                head, ready = _block_head(text), None
                block = own[1] if (own := _NUMBERED_BLOCK.match(text)) else None
            out[at] = ""
        elif _HEADING_LINE.match(text) or _head(line):  # a heading or a head of the person's own: what follows is under no block of the package — but under a heading of a block, edited or not
            close()
            head, ready, block = None if _head(line) else _block_head(text), None, None
            if head:  # a heading of a block the package did not write word for word: it was edited
                out[at] = ""
                edited.append(at + 1)
        else:
            mine.append(at)
    close(at_the_end=True)
    return out, edited, headed


def taken_lines(lines: Sequence[str]) -> Sequence[str]:
    """*lines* of a file of answers as the reader takes them: of a copy of the file of questions the lines of the package are empty (``_copied``); the numbers of the lines stay."""
    return _copied(lines)[0]


def _answer_lines(split: Mapping[str, Sequence[str]], marks: Collection[_Mark]) -> dict[tuple[str, int], _Read]:
    """``{(file of answers, line): how it reads}`` of every line that says something: a head or a number with its words, wherever they stand, is one; a line that is of none is ``WHOSE``.  Only an
    empty line and the lines of ``no_answers`` are left out, of which the person is told of the headings (``_titles``)."""
    known = {mark.label for mark in marks} - {""}
    shapes = _shapes_of(split, marks)
    found: dict[tuple[str, int], _Read] = {}
    for path in filter(is_answers_file, split):
        copied, edited, _headed = _copied(split[path], marks, shapes)
        lines = [_unlisted(line, known, shapes) for line in copied]
        edited = frozenset(edited)
        under, above, aside = 0, None, no_answers(lines, known)  # the line the words of a head above stand on; the line of that head
        for at, line in enumerate(lines, 1):
            if at in edited:
                found[path, at] = _Read(EDITED, split[path][at - 1], None, at)
            if at == under or at in aside or _BLANK.fullmatch(line):
                continue
            if _head(line) or label_of(line) in known:
                found[path, at] = _reading(lines, at, marks, shapes, aside)
                under, above = found[path, at].stands, (path, at)
            else:
                if (above is not None and at == under + 1 and (over := found[above]).how == HEARD and len(over.said) < 20_000 and not line.lstrip().startswith("#")
                        and not _table_head(lines, at) and _goes_on(line, over.whose, marks, shapes)):
                    said = over.said.rstrip() + (" " if over.said.rstrip()[-1:] in ".,;:!?" else "; ") + line.strip(" \t-*+>")
                    found[above], under = over._replace(said=said, last=at), at
                else:
                    found[path, at] = _Read(WHOSE, line, None, at)
        for at, line in enumerate(lines, 1):
            if (read := found.get((path, at))) is not None and read.how == WHOSE and _record_named(line, known, shapes):
                found[path, at] = read._replace(how=BY_RECORD)
    return {key: read._replace(how=_how(read.said, read.whose)) if read.last else read for key, read in found.items()}  # judged once, by all its lines


def _marks_of(requirements: Sequence[Mapping[str, Any]], split: Mapping[str, Sequence[str]]) -> set[_Mark]:
    """The lines of the documents the requirements were taken from."""
    marks = set()
    for row in requirements:
        for item in row.get("provenance") or [""]:
            match = re.match(r"(.+?):(\d+)", str(item))
            if match and not is_answers_file(match[1]) and 0 < int(match[2]) <= len(split.get(match[1], ())):
                line = split[match[1]][int(match[2]) - 1]
                marks.add(_Mark(match[1], match[2], label_of(line), first_words(line), _parts(plain_words(line))))
    return marks


def answers_of(requirements: Sequence[Mapping[str, Any]], split: Mapping[str, Sequence[str]]) -> list[tuple[str, int, int, set[tuple[str, int]]]]:
    """``(file of answers, first line, last line, the places of the documents it is said of)`` of every answer of the files of answers among *split* (path → its lines), as the pause reads them,
    whether the marking cites it or not; no place where which requirement it is to is not known.  The marks of *requirements* name their files (``placed``)."""
    marks = _marks_of(requirements, split)
    found = []
    for (path, at), read in _answer_lines(split, marks).items():
        whose = {read.whose} if read.whose else set()
        for label in read.beside:  # another one answered in the same line: said of it too, where its number is one place
            places = {(mark.path, mark.line) for mark in marks if mark.label == label}
            whose |= places if len(places) == 1 else set()
        found.append((path, at, max(read.lines(at)), {(document, int(line)) for document, line in whose}))
    return found


def _left_out(key: tuple[str, int], read: _Read, cited: Collection[tuple[str, str]]) -> str:
    """Why the answer on the line *key*, not cited for its own requirement, is not taken: another one cites it (its head or the words under it), or none does; *cited*: every ``(path, line)`` the requirements cite."""
    return NOT_TAKEN if any((key[0], str(line)) in cited for line in read.lines(key[1])) else OF_NOBODY


def _answers_read(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str]) -> tuple[list[tuple[re.Match[str], str | None] | None], dict[str, tuple[str, int, str, str]]]:
    """``(the place each requirement rests on, with the words of its answer, {requirement: (file of answers, line, why, how to write it)})``: a requirement the person answered in the file of
    answers rests on the line of the answer, any other on the first line of a document it was taken from (no words of an answer: None); the second — those with an answer the code did not
    understand and none it did.  The model names the lines a requirement rests on, and the code asks of each whose answer it is (``_whose``): the answer to another requirement and «не знаю» lift no
    stop; one that cannot be placed is said to the person, never dropped."""
    split = {path: text_lines(text) for path, text in texts.items()}
    held = lambda match: 0 < int(match.group(2)) <= len(split.get(match.group(1), ()))  # noqa: E731 — a name for one expression
    words = lambda match: split[match.group(1)][int(match.group(2)) - 1]  # noqa: E731 — a name for one expression
    cited = [[match for item in row.get("provenance") or [""] if (match := re.match(r"(.+?):(\d+)", str(item)))] for row in requirements]
    documents = [[match for match in found if not is_answers_file(match.group(1))] for found in cited]
    everywhere = {match.groups() for found in cited for match in found}
    marks = _marks_of(requirements, split)
    table = _answer_lines(split, marks)
    under = {(path, line): read for (path, at), read in table.items() for line in read.lines(at)[1:]}  # the marking may cite the head or the words under it
    shapes = _shapes_of(split, marks)  # once: it walks every line of the documents
    copied = {path: _copied(lines, marks, shapes)[0] for path, lines in split.items() if is_answers_file(path)}  # a line of the package the marking cites is no answer
    spoken: dict[tuple[str, str], tuple[str, int]] = {}  # the place of a requirement → the line of the answer to it, cited by the marking or not
    refused: dict[tuple[str, str], tuple[str, int]] = {}  # the same of an answer that was not taken
    others: dict[str, tuple[str, int]] = {}  # the number of a requirement → the line of another where it is answered too
    for key, one in table.items():
        if one.whose is not None and one.how != NOT_GIVEN:
            (spoken if one.how == HEARD else refused).setdefault(one.whose, key)
        for label in one.beside:
            others.setdefault(label, key)

    def read_at(match: re.Match[str]) -> _Read:
        key = (match.group(1), int(match.group(2)))
        return table.get(key) or under.get(key) or _reading(split[key[0]], key[1], marks, shapes)

    places, unheard = [], {}
    for row, found, stands in zip(requirements, cited, documents):
        own = {match.groups() for match in stands}
        read = [(match, read_at(match)) for match in found if is_answers_file(match.group(1)) and held(match) and copied[match.group(1)][int(match.group(2)) - 1].strip()]
        heard = next(((match, one.said) for match, one in read if one.how == HEARD and one.whose in own), None)
        stand = next(iter(stands), None) or next(iter(found), None)
        places.append(heard or (None if stand is None else (stand, None)))
        if heard is not None:
            continue
        here = next((place for place in stands if held(place)), None)
        form = "Ответ (документ, строка N): …" if here is None else answer_head(here.group(1), int(here.group(2)), words(here)) + "…"
        missed = next(((match.group(1), int(match.group(2)), one.how) for match, one in read if one.how not in (HEARD, NOT_GIVEN) and (one.whose is None or one.whose in own)), None)
        label = label_of(words(here)) if here is not None else ""
        lost, bad = (next((known[place] for place in sorted(own) if place in known), None) for known in (spoken, refused))
        if label in others and (missed is None or missed[2] == WHOSE):
            told = (*others[label], BESIDE.format(label), form)
        elif missed is not None:
            told = (*missed, form)
        elif lost is not None:
            told = (*lost, _left_out(lost, table[lost], everywhere), "")
        elif bad is not None:  # the marking did not cite it, and it was no good either
            told = (*bad, table[bad].how, form)
        else:
            continue
        unheard[str(row["source_requirement_id"])] = told
    return places, unheard


def unheard_answers(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str]) -> dict[str, tuple[str, int, str, str]]:
    """The requirements whose answer in the file of answers the code did not understand (``_answers_read``)."""
    return _answers_read(requirements, texts)[1]


def _askers(place: tuple[str, str], members: Sequence[Mapping[str, Any]], warnings: Sequence[Any], texts: Mapping[str, str]) -> tuple[set[str], set[str]]:
    """``(those whose question says a mark of «unset» itself, all the marker asked about)`` of the requirements *members*, taken from the line *place*: a question that names this line, or no line
    of a document at all.  Only the first own the mark: another question about the same line may be about something else on it."""
    asked: dict[str, list[dict[str, str]]] = {}
    known = {str(row["source_requirement_id"]) for row in members}
    for warning in warnings:
        if (note := question_row(warning, known)) is not None:
            here, _, after = note["source"].partition(":".join(place))
            if len(here) < len(note["source"]) and not after[:1].isdigit() or not any(f"{path}:" in note["source"] for path in texts):
                asked.setdefault(note["source_requirement_id"], []).append(note)
    named = {sid for sid, notes in asked.items() if any(_cut_mark(f"{note['unclear']} {note['question']}") for note in notes)}
    return named, set(asked)


def _answer_alone(said: str) -> str:
    """The words of an answer without the questions written again before them, where something is left: the part shown is short, and the answer stands at its end."""
    left = said[:20_000]
    while (asked := _ASKED.match(_asks_not(left))) and _spoken(left[asked.end():]):
        left = left[asked.end():]
    return left


def answers_text(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str], warnings: Sequence[Any] = ()) -> str | None:
    """What became of every line of the files of answers in the words for the person (``pause_text.answers_said``); None where the run has no such file, or an empty one."""
    if not any(map(is_answers_file, texts)):
        return None
    split = {path: text_lines(text) for path, text in texts.items()}
    marks = _marks_of(requirements, split)
    table = _answer_lines(split, marks)
    taken: dict[tuple[str, str], set[tuple[str, int]]] = {}  # the place of a requirement → the lines of the answers its marking cites
    everywhere: set[tuple[str, str]] = set()
    for row in requirements:
        cited = [match.groups() for item in row.get("provenance") or [] if (match := re.match(r"(.+?):(\d+)", str(item)))]
        everywhere.update(cited)
        for place in cited:
            if not is_answers_file(place[0]):
                taken.setdefault(place, set()).update((path, int(number)) for path, number in cited if is_answers_file(path))
    several = len({mark.path for mark in marks}) > 1
    labels = {(mark.path, mark.line): mark.label for mark in marks}

    def name(place: tuple[str, str]) -> str:
        return (labels.get(place) or f"строка {place[1]}") + (f" ({place[0]})" if several else "")

    def called(place: tuple[str, str]) -> str:
        """The requirement an answer went to, by its number and its first words: a number written by hand may have moved, and the person sees it."""
        line = split[place[0]][int(place[1]) - 1]
        begins = "" if shown_line(place[0], line) is None else first_words(line)
        begins, more = begins.strip("| ").replace(" | ", ", "), "…" if begins and begins != plain_words(line) else ""
        return name(place) + (f" («{begins}{more}»)" if begins else "")

    shapes, known = _shapes_of(split, marks), {mark.label for mark in marks} - {""}  # once: each walks every line of the documents

    def said_of(path: str, at: int, read: _Read) -> str:
        """The words of the line *at* as the person may be shown them: asked only of a line that is shown, the reading of a secret costs the most."""
        whole = all(shown_line(path, split[path][number - 1]) is not None for number in read.lines(at))  # the whole lines are judged, not the part shown
        return _answer_alone(read.said or split[path][at - 1].strip()).strip(" .") if whole else SECRET_LINE

    told, limited = [], False  # ``limited``: the contract of a copy read by look is said
    for path in filter(is_answers_file, split):
        rows = {at: read for (file, at), read in table.items() if file == path}
        heard, skipped, refused = [], [], []
        given: dict[tuple[str, str], dict[int, str]] = {}  # the place of a requirement → the lines of its answers with their words
        for at, read in rows.items():
            line = split[path][at - 1]
            if read.how == HEARD and read.whose is not None and taken.get(read.whose, set()).intersection((path, line) for line in read.lines(at)):
                heard.append((read.whose, said_of(path, at, read) if len(heard) < AT_ONCE else ""))  # the rest are counted
                given.setdefault(read.whose, {})[at] = _parts(read.said)
            elif read.how == NOT_GIVEN and read.whose is not None:
                skipped.append(read.whose)
                if read.whose in given:  # said after an answer: the person may have taken it back
                    given[read.whose][at] = NOT_GIVEN
            else:
                refused.append((at, said_of(path, at, read) if len(refused) < ALL else "", _left_out((path, at), read, everywhere) if read.how == HEARD else WHOSE if read.how == NOT_GIVEN else read.how))
            refused += [(at, "" if len(refused) >= ALL else line[line.rfind(label):] if said_of(path, at, read) != SECRET_LINE else SECRET_LINE, BESIDE.format(label)) for label in read.beside]
        answered = {place for place, _said in heard}
        copied, _edited, headed = _copied(split[path], marks, shapes)
        several_said = [(name(place), list(lines)) for place, lines in given.items()  # the status and the text, or 30 days and 60: only the person can tell
                        if len(set(lines.values())) > 1 and not set(lines) <= set(headed)]  # an answer under each question of a requirement in the copied file is no such pair
        lines = [_unlisted(line, known, shapes) for line in copied]
        aside = no_answers(lines, known)
        titles, questions = _titles(path, lines, aside), _asked_again(path, lines, aside, table, requirements, warnings)
        readied = any((found := _head(line)) and found[4] for line in split[path])  # «впишите после «Ответ к …:»» only where such a line stands
        foreign = copied is not split[path] and _as_copy(split[path], marks, shapes)[3]
        more = [] if rows or copied is split[path] else [NO_ANSWERS_HERE if readied else NO_ANSWERS]
        if foreign:  # words the package did not know as its own stand in it: it never says that there is no answer
            more = ([] if limited else [FOREIGN_COPY]) + ([] if heard else [NONE_COUNTED])
            limited = True
        if rows or titles or questions or more:
            told.append(answers_said(path, [(called(place), said) for place, said in heard], [name(place) for place in dict.fromkeys(skipped) if place not in answered], refused, several_said, titles, questions, more))
    return "\n".join(told) or None


def answers_refused(root: Path, attempt_id: str, state: Mapping[str, Any]) -> list[str]:
    """``<file>: <the line not taken and why>`` of every answer the run did not take, in the words the person saw before the plan; [] where all were taken, and where the run does not read — or a
    document of it was edited since: no answer is checked anew without the lines it was said of."""
    try:
        marker = _marker(Path(root).resolve(), state, attempt_id)
        said = None if marker is None or changed_documents(root, attempt_id, state) else answers_text(requirements_of(marker), document_texts(Path(root).resolve(), attempt_id, state), marker.get("warnings") or ())
    except (ScopeRefused, OSError, KeyError, IndexError, TypeError, ValueError):
        return []
    lines, path = [], ""
    for line in (said or "").splitlines():
        if line.startswith("Ваши ответы из "):
            path = line.removeprefix("Ваши ответы из ").removesuffix(":")
        elif line.startswith("Не засчитано"):
            lines.append(f"{path}: {line}")
    return lines


def answers_read(root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """``answers_text`` of the run in *root* while its plan is not published; None before the marking."""
    marker = _marker(Path(root).resolve(), state, attempt_id)
    if marker is None or plan_of(root, attempt_id, state) is not None:
        return None
    return answers_text(requirements_of(marker), document_texts(Path(root).resolve(), attempt_id, state), marker.get("warnings") or ())


def doc_lines(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str], warnings: Sequence[Any] = ()) -> dict[str, str]:
    """Requirement -> the line of the document its first provenance ``path:line`` points at (``texts``: path -> text, as the receipts of the run hold it).  A requirement the person answered in the
    file of answers rests on the words of the answer: the document beside it keeps its «TBD».  A line of several requirements is told of only where it carries a mark of «unset» (``_CUT``), and only
    of the owners of the mark: the requirement whose text kept it (the text says so by itself), else those the marker asked about in the words of the mark (``_askers``, of its *warnings*), else all of the
    line — then the answer to any of them is the answer to the line, where no other of them was asked."""
    places, _unheard = _answers_read(requirements, texts)
    lines = {str(row["source_requirement_id"]): found[1] for row, found in zip(requirements, places) if found and found[1] is not None}
    held: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for row, found in zip(requirements, places):
        if place := _document_place(row) or (found[0].groups() if found else None):
            held.setdefault(place, []).append(row)
    for (path, number), rows in held.items():
        text = text_lines(texts.get(path, ""))
        if not 0 < int(number) <= len(text):
            continue
        said, owners = text[int(number) - 1], {str(row["source_requirement_id"]) for row in rows}
        if len(rows) > 1:  # whose the mark is, is asked before who was answered: an answer about something else on the line leaves it standing
            kept = {str(row["source_requirement_id"]) for row in rows if _cut_mark(str(row.get("text") or ""))}
            if _cut_mark(said) is None or kept and _same_marks(said) <= len(kept):
                continue
            rows, owners = [row for row in rows if str(row["source_requirement_id"]) not in kept], owners - kept
            named, asked = _askers((path, number), rows, warnings, texts)
            if not named and owners & set(lines) and asked <= set(lines):
                continue
            owners = named or (asked if owners & set(lines) else owners)
        lines.update({sid: said for sid in owners if sid not in lines})
    return lines


def _document_place(requirement: Mapping[str, Any]) -> tuple[str, str] | None:
    """The first ``(path, line)`` of a document, not of a file of answers, the requirement was taken from."""
    found = (re.match(r"(.+?):(\d+)", str(item)) for item in requirement.get("provenance") or [])
    return next((place.groups() for place in found if place and not is_answers_file(place[1])), None)


def _own_text(requirement: Mapping[str, Any], answered: bool, texts: Mapping[str, str]) -> str:
    """The words of a requirement a mark is looked for in.  One the person *answered* is asked without the marks its lines of the document have too: the answer lifted them, though the marking wrote
    them down again; a mark no line of it has is a doubt of the marking and stays."""
    text = str(requirement.get("text") or "")
    if not answered:
        return text
    places = [match.groups() for item in requirement.get("provenance") or [] if (match := re.match(r"(.+?):(\d+)", str(item))) and not is_answers_file(match[1])]
    lines = {path: text_lines(texts.get(path, "")) for path, _line in places}
    stood = {found.group(0).casefold() for path, line in places if 0 < int(line) <= len(lines[path]) for found in _MARK.finditer(lines[path][int(line) - 1])}
    return _MARK.sub(lambda found: " " if found.group(0).casefold() in stood else found.group(0), text)


def _answered(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str]) -> set[str]:
    """The requirements whose answer in the file of answers is taken."""
    if not any(map(is_answers_file, texts)):
        return set()
    return {str(row["source_requirement_id"]) for row, place in zip(requirements, _answers_read(requirements, texts)[0]) if place is not None and place[1] is not None}


def unset_marks(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str] | None = None, warnings: Sequence[Any] = ()) -> dict[str, str]:
    """``{requirement: the mark}`` of the requirements marked as unset (``_CUT``) in their text or in the line of the document they were taken from (the marker may have worded the mark away)."""
    lines, answered = doc_lines(requirements, texts or {}, warnings), _answered(requirements, texts or {})
    found = {sid: _cut_mark(lines.get(sid, "")) or _cut_mark(_own_text(row, sid in answered, texts or {})) for row in requirements if (sid := str(row["source_requirement_id"]))}  # the document's own words first
    return {sid: mark for sid, mark in found.items() if mark}


def unset_ids(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str] | None = None, warnings: Sequence[Any] = ()) -> set[str]:
    """The requirements marked as unset (``_CUT``) in their text or in the line of the document they were taken from (the marker may have worded the mark away)."""
    return set(unset_marks(requirements, texts, warnings))


def kept_of(decision: Mapping[str, Any] | None) -> set[str]:
    """The requirements the human kept: the mark in their text is a word of the product, they get their cases."""
    return set((decision or {}).get("keep") or [])


def cut_rows(requirements: Sequence[Mapping[str, Any]], left: set[str], imported: Mapping[str, Any] | None = None, texts: Mapping[str, str] | None = None,
             kept: set[str] | frozenset[str] = frozenset(), warnings: Sequence[Any] = ()) -> list[dict[str, str]]:
    """The requirements that get no case: marked as unset (``unset_ids``), not left out by the human, not kept by the human, not traced by a case of the human's CSV — and only
    while one requirement is left to plan.  ``out_of_scope`` rows of the plan with the reason ``UNCLEAR_REASON``."""
    traced = {source for case in (imported or {}).get("cases") or [] for source in case_sources(case)}
    rows = [{"source_requirement_id": sid, "reason": UNCLEAR_REASON} for sid in sorted(unset_ids(requirements, texts, warnings) - left - traced - kept)]
    return rows if len(rows) + len(left) < len(requirements) else []


def question_row(warning: Any, known: Sequence[str] | set[str]) -> dict[str, str] | None:
    """The three-field question of the marker, ``SREQ-0007 вопрос (path:line) — что неясно — вопрос аналитику?`` (``marker_notes``): the requirement is one of
    ``known``, the word «вопрос» follows it, the question ends with «?».  Anything else is no question (it stays in «Прочее»)."""
    note = parse_note(warning, known)
    if note["kind"] != "question":
        return None
    return {"source_requirement_id": note["number"], "source": note["source"], "unclear": note["topic"], "question": note["ask"], "warning": note["text"]}


def unclear_of(marker: Mapping[str, Any], texts: Mapping[str, str] | None = None, every: bool = False) -> list[dict[str, str]]:
    """The requirements the marker asks about, in the order of the document, one block each: the questions the model wrote, else the mark in the
    text of the requirement (code, even when the model wrote nothing).  No answer of the human hides the question of the analyst: a requirement the human left out keeps it.
    *every*: the marks alone, of the requirements asked about something else too (a check of a document shows both)."""
    requirements = requirements_of(marker)
    known = {str(row["source_requirement_id"]) for row in requirements}
    asked: dict[str, list[dict[str, str]]] = {}
    for warning in marker.get("warnings") or []:
        row = None if every else question_row(warning, known)
        if row:
            asked.setdefault(row["source_requirement_id"], []).append(row)
    rows: list[dict[str, str]] = []
    lines, answered = doc_lines(requirements, texts or {}, marker.get("warnings") or []), _answered(requirements, texts or {})
    marks = {str(row["source_requirement_id"]): mark for row in requirements if str(row["source_requirement_id"]) not in asked
             if (mark := mark_of(_own_text(row, str(row["source_requirement_id"]) in answered, texts or {})) or mark_of(lines.get(str(row["source_requirement_id"]))))}
    origins = _origins(requirements, marks, texts or {})  # where each mark stands: the questions say whose words they are
    for requirement in requirements:
        sid = str(requirement["source_requirement_id"])
        if sid in asked:
            rows.extend(asked[sid])
        elif sid in marks:
            rows.append({"source_requirement_id": sid, "source": sid, "mark": marks[sid], "text": " ".join(str(requirement["text"]).split()), "origin": origins[sid]})
    return rows


def _shown(text: Any) -> str:
    """The words of a note as they leave the marking: the one rule of the secrets (``secret_rules.shown_words``) — the key of a row (``warning``) is the note as it was written."""
    return shown_words(text)


def gap_rows(marker: Mapping[str, Any], every: bool = False) -> list[dict[str, Any]]:
    """The four-field gap warnings of the marker that stop the run, each with the source requirements it names.  A gap that names only the
    requirements the document marks unclear (or the marker asked about) is a question, no pause (``unclear_of``); *every*: that one too (a check of a document stops nothing)."""
    requirements = requirements_of(marker)
    marked = set() if every else {row["source_requirement_id"] for row in unclear_of(marker)}
    rows = []
    for warning in marker.get("warnings") or []:
        note = parse_note(warning)
        if note["kind"] == "gap":
            owners = _owners(note["number"], requirements)
            if owners and set(owners) <= marked:
                continue
            rows.append({"requirement": note["number"], "source_requirement_ids": owners, "missing": _shown(note["topic"]),
                         "blocks": _shown(note["blocks"]), "question": _shown(note["ask"]), "warning": note["text"]})
    return rows


def theme_rows(marker: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The questions of the marker that say the document does not name the status or the text of an answer, as rows of the pause (``theme: True``, one per question, in the
    order of the marker): none unless those of the theme «статус» or «текст» (``question_theme``) are about two requirements, or one question says the code answers with
    5xx (``says_5xx``).  A pair never stops: the document answered there."""
    known = {str(row["source_requirement_id"]) for row in requirements_of(marker)}
    asked = [note for note in marker_notes(marker.get("warnings") or [], known) if note["kind"] == "question"]
    themed = [note for note in asked if question_theme(note) in THEMES_STOPPING]
    five = [note for note in asked if says_5xx(f"{note['topic']} {note['ask']}")]
    if len({note["number"] for note in themed}) < THEME_MIN and not five:
        return []
    return [{"requirement": note["number"], "source_requirement_ids": [note["number"]], "missing": f"не назван статус или текст ответа — {_shown(note['topic'])}",
             "blocks": "кейс проверит только то, что документ называет", "question": _shown(note["ask"]), "theme": True, "warning": note["text"]}
            for note in asked if note in themed or note in five]


def cut_marks(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, str]:
    """``{requirement: the mark}`` the code found in the requirements of the marker of the attempt (``unset_marks``): the words the report gives for a requirement it left out; none before the marker."""
    marker = _marker(Path(root).resolve(), state, attempt_id)
    return unset_marks(requirements_of(marker), document_texts(Path(root).resolve(), attempt_id, state), marker.get("warnings") or []) if marker is not None else {}


def _origins(requirements: Sequence[Mapping[str, Any]], marks: Mapping[str, str], texts: Mapping[str, str]) -> dict[str, str]:
    """``requirement_lines.mark_origins``: where each mark stands; the module is loaded where the origins are asked, as the places of the requirements are."""
    return mark_origins(requirements, marks, texts)


def _said(mark: str, origin: str | None) -> str:
    return mark_said(mark, origin)


def cut_origins(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, str]:
    """``{requirement: where its mark stands}`` of the requirements ``cut_marks`` names (the words of the line of the document, the marker's alone, or a line that cannot be read); none before the marker."""
    marker = _marker(Path(root).resolve(), state, attempt_id)
    if marker is None:
        return {}
    requirements, texts = requirements_of(marker), document_texts(Path(root).resolve(), attempt_id, state)
    return _origins(requirements, unset_marks(requirements, texts, marker.get("warnings") or []), texts)


def cut_gaps(marker: Mapping[str, Any], root: Path, attempt_id: str, state: Mapping[str, Any], left: set[str], kept: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """The requirements the code leaves out of the plan (``cut_rows``) as gaps, in the form of the four-field warnings of the marker: they take the pause one the model left out takes
    (``scope_state``), and the question to the human says what the mark is and that it may be a word of the product.  *left*, *kept*: those the human left out or kept already."""
    requirements, texts = requirements_of(marker), document_texts(root, attempt_id, state)
    attempt = next((item for item in state.get("attempts") or [] if item.get("attempt_id") == attempt_id), {"attempt_id": attempt_id})
    warnings = marker.get("warnings") or []
    marks, rows = unset_marks(requirements, texts, warnings), []
    origins, unheard = _origins(requirements, marks, texts), unheard_answers(requirements, texts)
    line_only = {str(row["source_requirement_id"]): _document_place(row) for row in requirements if not _cut_mark(str(row.get("text") or ""))}  # the mark is the line's: the text has none
    told: dict[Any, dict[str, Any]] = {}
    for cut in cut_rows(requirements, left, run_skeleton(root, attempt), texts, kept, warnings):
        sid = cut["source_requirement_id"]
        from_marker = origins.get(sid) == "marker"  # a word of the product is a word of the document: the question about it is for a mark the line has
        missing, blocks, question = f"{_said(marks[sid], origins.get(sid))} — похоже, результат не задан", "кейса не будет", CUT_ASK_MARKER if from_marker else CUT_ASK
        if sid in unheard:  # the person did answer: why it is not taken and how to write it, instead of the question asked before
            path, line, why, form = unheard[sid]
            missing = f"ответ в {path} (строка {line}) не засчитан: {why}"
            question = f"Записать его одной строкой «{form}» или оставить требование без кейса?" if form else "Разобрать требования заново (новый прогон) или оставить это требование без кейса?"
        shared = (place, missing) if (place := line_only.get(sid)) is not None else sid
        if shared in told:  # the line is asked about once, the row names every requirement of it
            told[shared]["source_requirement_ids"].append(sid)
            continue
        rows.append({"requirement": sid, "source_requirement_ids": [sid], "missing": missing, "blocks": blocks, "question": question, "cut": True, **({"unheard": True} if sid in unheard else {}),
                     "warning": f"{sid}: {missing}, {blocks}. {question}"})
        told[shared] = rows[-1]
    return rows


def unclear_rows(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> list[dict[str, str]]:
    """``unclear_of`` the marker of the attempt, without the requirements the human left out of the scope; none before the marker."""
    from tools import run_journal

    root = Path(run_root).resolve()
    state = state if state is not None else run_journal.derive_state(root)
    try:
        marker = _marker(root, state, attempt_id)
        published = published_scope(root, attempt_id, state)
        decision = read_decision(root, attempt_id, state)
    except (ScopeRefused, KeyError, OSError, TypeError, ValueError):
        return []
    if marker is None:
        return []
    left = {row["source_requirement_id"] for row in (published["out_of_scope"] if published is not None else out_of_scope(decision))}
    texts = document_texts(root, attempt_id, state)
    cut = (set(published["unclear_cut"]) if published is not None else set()) | (unset_ids(requirements_of(marker), texts, marker.get("warnings") or []) & left)  # no case is written for these: the code's cut, and the human's own
    return [dict(row, no_case=True) if row["source_requirement_id"] in cut else row for row in unclear_of(marker, texts)]


def document_texts(root: Path, attempt_id: str, state: Mapping[str, Any] | None) -> dict[str, str]:
    """The documents ``--docs`` names as the receipts of the run hold them (``model_records.document_texts``), without the sign of their encoding; none where they cannot be read: the text of the requirement stands alone."""
    from tools import model_records, run_journal

    try:
        found = model_records.document_texts(root, attempt_id, state if state is not None else run_journal.derive_state(root))
        return {path: text.removeprefix("\ufeff") for path, text in found.items()}  # the sign an editor saves before the first line is no part of it
    except (KeyError, OSError, TypeError, ValueError, IndexError, StopIteration):
        return {}


def _bound(root: Path, attempt_id: str, raw: bytes, state: Mapping[str, Any] | None) -> bool:
    """The decision is a fact of the run only with its publication in the journal (``bind_bytes``, kind ``scope-decision``)."""
    from tools import run_journal

    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    events = (state if state is not None else run_journal.derive_state(root))["events"]
    return any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("attempt_id") == attempt_id and event.get("kind") == DECISION_KIND
               and event.get("artifact_digest") == digest for event in events)


def decision_file_unbound(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> bool:
    """A file of a decision lies in the run without its publication in the journal — an agent's file or the leftover of a cut command; it decides nothing."""
    from tools.confined_output import OutputConfinementError, read_confined_bytes

    root = Path(root).resolve()
    try:
        raw = read_confined_bytes(project_of(root), root, root / "artifacts" / attempt_id / DECISION_NAME)
    except (OutputConfinementError, OSError):
        return False
    return raw is not None and not _bound(root, attempt_id, raw, state)


@lru_cache(maxsize=1)
def _number_pattern() -> str:
    """The whole number of a requirement as the plan's schema writes it (a file of the package: read once a process)."""
    from tools.schema_validation import loads_json_strict

    schema = loads_json_strict((Path(__file__).resolve().parents[1] / "schemas" / "batch-plan.schema.json").read_text(encoding="utf-8"))
    return str(schema["$defs"]["out_of_scope_item"]["properties"]["source_requirement_id"]["pattern"])  # whole: a phrase there would reach the report


def read_decision(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None, *, bound_only: bool = True) -> dict[str, Any] | None:
    """The recorded answer of the human, read the way it was written (confined, strict JSON) and checked for its shape: a file
    that is not what ``record_decision`` writes is ``SCOPE_DECISION_INVALID`` — never a decision, never silently «none». And
    a decision only from the journal — a file of the right shape without its publication (planted, or left by a cut command) is none
    (``bound_only=False`` reads what such a file says, for the report to name it)."""
    from tools.confined_output import OutputConfinementError, read_confined_bytes
    from tools.schema_validation import StrictJsonError, loads_json_strict

    root = Path(root).resolve()
    target = root / "artifacts" / attempt_id / DECISION_NAME
    try:
        raw = read_confined_bytes(project_of(root), root, target)
    except (OutputConfinementError, OSError) as error:
        raise ScopeRefused("SCOPE_DECISION_INVALID", f"{DECISION_NAME} не читается как файл прогона ({type(error).__name__}); "
                           "fix: не подменяй артефакты прогона; другое решение — новый прогон (scan --new-run)") from None
    if raw is None:
        return None
    try:
        value = loads_json_strict(raw.decode("utf-8"))
    except (UnicodeDecodeError, StrictJsonError, ValueError):
        value = None
    excluded = value.get("excluded") if isinstance(value, dict) else None
    rows_ok = isinstance(excluded, list) and all(
        isinstance(row, dict) and set(row) == {"source_requirement_id", "reason"} and all(isinstance(item, str) and item.strip() for item in row.values())
        and re.fullmatch(_number_pattern(), row["source_requirement_id"]) for row in excluded)
    ids = [row["source_requirement_id"] for row in excluded] if rows_ok else []
    keep = value.get("keep", []) if isinstance(value, dict) else None
    valid = (isinstance(value, dict) and set(value) - {"keep"} == {"schema_version", "kind", "decision", "excluded"} and value["schema_version"] == "1.0.0"
             and value["kind"] == "scope-decision" and rows_ok and len(set(ids)) == len(ids)
             and isinstance(keep, list) and ("keep" not in value or value["decision"] == "continue" and bool(keep) and len(set(keep)) == len(keep) and all(isinstance(item, str) and re.fullmatch(_number_pattern(), item) for item in keep))
             and ((value["decision"] == "exclude" and bool(excluded)) or (value["decision"] == "continue" and not excluded)))
    if not valid:
        raise ScopeRefused("SCOPE_DECISION_INVALID", f"{DECISION_NAME} не имеет вида решения человека (schema_version, kind scope-decision, "
                           "decision exclude|continue, excluded: пусто при continue и не пусто при exclude); "
                           "fix: не правь артефакты прогона руками; другое решение — новый прогон (scan --new-run)")
    if bound_only and not _bound(root, attempt_id, raw, state):
        return None
    return value


def _request(root: Path) -> dict[str, Any]:
    from tools import run_store

    try:
        request = run_store.read_run(root)["manifest"].get("scan_request") or {}
    except (OSError, KeyError, ValueError):
        return {}
    return request if isinstance(request, Mapping) else {}


def named_empty(marker: Mapping[str, Any], texts: Mapping[str, str], docs: Sequence[str], project: Path, root: Path | None = None) -> list[dict[str, Any]]:
    """What ``--docs`` named — a file, or ``file#section`` — and the marking took no requirement from: no mark of a requirement stands in its lines (``mark_lines``; a requirement the
    human left out later was taken all the same; one on the border of two named sections is taken from both).  OpenSpec files are no such case (their requirements stand in ``openspec/specs``);
    a file the receipts do not hold, or a section the file has not, is not told — nor is anything where a mark cites a view of a section that no named one explains.
    Rows ``{path, heading, section}`` in the order of *docs*, each once.  *root*: the run whose documents these are (``run_sections``)."""
    named: dict[str, list[str]] = {}
    for raw in docs:
        path, heading = resolve_spec(project, raw)
        rows = named.setdefault(relative_to_project(Path(project).resolve(), path), [])
        rows += [heading] * (heading is not None and heading not in rows)
    marks, loose = mark_lines(requirements_of(marker), texts, section_views(project, docs))
    found: list[dict[str, Any]] = []
    for raw in docs:
        path, heading = resolve_spec(project, raw)
        path = relative_to_project(Path(project).resolve(), path)
        if loose or path.startswith("openspec/") or path not in texts:
            continue
        try:
            first, last = (1, len(text_lines(texts[path]))) if heading is None else (
                find_section(texts[path], heading, path) if root is None else run_sections(project, root, path, texts[path], named[path])[named[path].index(heading)])[2:]
        except SectionMissing:
            continue
        row = {"path": path, "heading": heading, "section": heading is not None}
        at = bisect_left(marks.get(path, ()), first)  # the first mark at or after the first line of the section
        if row not in found and not (at < len(marks.get(path, ())) and marks[path][at] <= last):
            found.append(row)
    return found


def named_of(root: Path, attempt_id: str, state: Mapping[str, Any], marker: Mapping[str, Any] | None, request: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """``named_empty`` of a run: its request's ``--docs``, its documents as the receipts hold them; none where it has no marking or no ``--docs``."""
    docs = (request if request is not None else _request(root)).get("docs") or []
    return named_empty(marker, document_texts(root, attempt_id, state), docs, project_of(root), root) if docs and marker is not None else []


def reasons_of(rows: Sequence[Mapping[str, Any]], requested: bool, named: bool = False, later: bool = False, again: bool = False) -> list[dict[str, str]]:
    """The reasons of the stop that hold, in the order of ``REASONS``, each ``{"code", "text"}``: a gap of the marker, a mark of «unset» in a text the code cuts (``cut``), the questions
    of the theme (``theme``), the request of the human.  *later*: the stop is a round's, of what the edit of the document brought: a gap and a mark are told in the words of ``LATER`` after one ``NEW_AFTER``."""
    holds = {"gap": any(not row.get("cut") and not row.get("theme") for row in rows), "tbd": any(row.get("cut") for row in rows),
             "theme": any(row.get("theme") for row in rows), "named": named, "again": again, "request": requested}
    told: list[dict[str, str]] = []
    for code, text in REASONS:
        if holds[code]:
            if later and code in LATER:  # the beginning stands once, before the first of what the edit brought
                text = LATER[code] if any(row["text"].startswith(NEW_AFTER) for row in told) else NEW_AFTER + LATER[code]
            told.append({"code": code, "text": text})
    return told


def reason_texts(reasons: Sequence[Mapping[str, Any]]) -> list[str]:
    """The words of the reasons of the stop for the human (``reasons`` of ``scope_state``)."""
    return [str(row["text"]) for row in reasons]


def scope_state(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None, marker: Mapping[str, Any] | None = None, *, round_after_plan: bool = False,
                undecided: bool = False) -> dict[str, Any]:
    """``pending`` — a reason to stop holds (``reasons``), the human has not answered and the run was not started with ``--no-pause``.  ``marker``: the caller's own
    read of :data:`marker_of` over ``state``, not read a second time.  ``round`` — the earlier run whose stop this run goes on after (``round_before``): the reasons of the
    marker the human saw in that stop stay named in ``reasons`` and ``gaps``, they do not stop; the request of the human always does.  A gap or a mark of «unset» that stands on a line of the document
    the stop did not hold it on (``fresh_rows``; a question of the theme never is new), and a section named empty that the stop was not shown empty (``unseen_sections``), stop again: ``fresh`` — the requirements of the first,
    ``fresh_gaps`` — their rows, ``named_new`` — the second (the sections named, all of them where no round lifted anything).  The round is asked while the plan is not published (after it
    nothing is left to stop, and every later command would pay for the read of the earlier runs); *round_after_plan*: the report asks it for its line anyway.  ``stops`` — the
    reasons stop this run, a plan published or not; *undecided*: as they stood before any decision, the recorded one left aside (``asked``)."""
    from tools import run_journal

    root = Path(run_root).resolve()
    state = state if state is not None else run_journal.derive_state(root)
    marker = marker if marker is not None else _marker(root, state, attempt_id)
    decision = None if undecided else read_decision(root, attempt_id, state)
    gaps = [*gap_rows(marker), *cut_gaps(marker, root, attempt_id, state, {row["source_requirement_id"] for row in out_of_scope(decision)}, kept_of(decision)), *theme_rows(marker)] if marker is not None else []
    request = _request(root)  # one read of the manifest: the human's two flags
    if marker is not None and request.get("defect"):  # a test from a description stops only where its outcome is not set: what else the description leaves out is not the test's (mode B)
        gaps = execution_gate.from_mode_b("defect_source", "pause_rows")[0](marker)
    no_pause, requested = bool(request.get("no_pause")), bool(request.get("pause")) and marker is not None
    named = [] if request.get("defect") else named_of(root, attempt_id, state, marker, request)  # the documents of a defect run are read to compare only
    sections = [row for row in named if row["section"]]  # a section the human named and the marking took nothing from stops; a file with nothing is a line only
    marked = bool(gaps)  # a reason of the marking (1–3) holds: the round may lift it
    open_ = (marked or bool(sections) or requested) and decision is None and not no_pause  # nothing answered, nothing lifted by the human
    unanswered = marker is not None and decision is None and not no_pause
    published = plan_of(root, attempt_id, state) if unanswered else None  # the plan that is published closes the question: a run begun before the update has it and no answer, and none can be given to it
    again = excluded_before(root, attempt_id, state, marker) if unanswered and not request.get("defect") and (published is None or round_after_plan) else None  # no round lifts it
    lifted, fresh, unseen, earlier = None, None, sections, None
    if open_ and (marked or sections) and not requested and (published is None or round_after_plan):
        held: list[tuple[Path, tuple[Mapping[str, Any], str, Mapping[str, Any]]]] = []
        read: dict[str, Mapping[str, str]] = {}  # the documents of this run, read once for the round and for what it holds

        def texts_of() -> Mapping[str, str]:
            if "texts" not in read:
                read["texts"] = document_texts(root, attempt_id, state)
            return read["texts"]

        lifted = round_before(root, attempt_id, state, held=held, texts=texts_of) if marked else None  # asked only where it can change the stop: a run with no reason reads no earlier run, one that stops anyway needs none
        try:
            earlier = held[0] if held else (None if marked else _nearest(root, attempt_id, state))
            if earlier is not None:
                texts = texts_of()
                if lifted is not None:
                    fresh = fresh_rows(gaps, marker, texts, earlier)
                    fresh = [*fresh, *(row for row in gaps if row.get("unheard") and row not in fresh)]  # an answer that is not taken in silence is a lost one: the round does not lift it
                if sections:
                    unseen = unseen_sections(sections, earlier, texts, root)
        except (ScopeRefused, OSError, KeyError, IndexError, TypeError, ValueError):  # a run that does not read: the stop stays
            lifted, fresh, unseen, earlier = None, None, sections, None
    stops = open_ and ((marked and (lifted is None or bool(fresh))) or bool(unseen) or requested) or bool(again and again["rows"])
    reasons = reasons_of(fresh if stops and fresh is not None else gaps, requested, bool(unseen) if stops else bool(sections), later=stops and fresh is not None, again=bool(again and again["rows"]))  # what stops; where nothing does, all that was lifted stays named: the report says what was left
    ids = sorted({str(sid) for row in fresh for sid in (row.get("source_requirement_ids") or [row["requirement"]])}) if fresh is not None else None
    went_on = earlier is not None and (lifted is not None or (bool(sections) and not unseen))
    return {"pending": stops and published is None, "stops": stops, "gaps": gaps, "decision": decision, "no_pause": no_pause, "known": marker is not None, "reasons": reasons,
            "round": earlier[0].name if went_on and not stops else None, "requested": requested, "named": named, "fresh": ids, "fresh_gaps": fresh, "named_new": unseen, "again": again}


def asked(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> bool:
    """Whether this run stopped on the scope, so the human was asked: reckoned from its records as before any decision.  An exclusion recorded in a run that did not is not his."""
    return bool(scope_state(root, attempt_id, state, round_after_plan=True, undecided=True)["stops"])


def _stood(path: Path, read: tuple[Mapping[str, Any], str, Mapping[str, Any]]) -> bool:
    """Whether the earlier run *path* showed the human its stop on the sections it named: the human answered it, or it was left at the stop; not where a plan went out without his answer, or
    the run was begun with ``--no-pause``."""
    state, attempt_id, _marker_read = read
    with as_recorded(path):
        if read_decision(path, attempt_id, state) is not None:
            return True
        return plan_of(path, attempt_id, state) is None and not _request(path).get("no_pause")


def _first_place(requirement: Mapping[str, Any]) -> tuple[str, int] | None:
    """``(path, line)`` of the first place a requirement cites, or None where it cites no line."""
    marks = requirement.get("provenance") or []
    path, line = mark_place(marks[0]) if marks else ("", None)
    return (path, line) if path and line is not None else None


def _bare(text: str) -> str:
    """A line without the markup (``BARE``) in single blanks."""
    return " ".join(text.translate(BARE).split())


def _lead(text: Any) -> str:
    """The first line of the words of a requirement, without the markup, the mark of a heading and its word «Requirement:», and not longer than ``ANCHOR``."""
    lead = next((line for line in str(text or "").splitlines() if line.strip()), "")
    bare = _bare(lead).lstrip("#").lstrip()
    return (bare[len(HEADING_WORD):].lstrip() if bare.startswith(HEADING_WORD) else bare)[:ANCHOR]


def _once(path: str, lead: str, texts: Mapping[str, str], bare: dict[str, tuple[str, list[int]]]) -> tuple[str, int] | None:
    """``(path, line)`` of the one line of the document without markup that holds *lead*; None where no line holds it, two do, or it is shorter than ``SHORTEST``.  The document is one string
    of its lines without markup (a line of *lead* has no line break), read once: a search is a pass of the string, not of the lines."""
    if len(lead) < SHORTEST:
        return None
    if path not in bare:
        lines, starts, at = [_bare(line) for line in text_lines(texts[path])], [], 0
        for line in lines:
            starts.append(at)
            at += len(line) + 1
        bare[path] = ("\n".join(lines), starts)
    joined, starts = bare[path]
    at = joined.find(lead)
    return (path, bisect_right(starts, at)) if at >= 0 and joined.find(lead, at + 1) < 0 else None


def _places(requirements: Sequence[Mapping[str, Any]], texts: Mapping[str, str], *, moved: bool) -> dict[str, tuple[str, int] | None]:
    """Requirement -> ``(path, line)`` of the line of the document it stands on.  *moved*: the requirement is of an earlier marking and the document was edited since (the human put an answer
    into it): the numbers of the marking do not carry from one run to the next, so the start of its words is looked for at the start of the lines of the document as it is now, nearest its old line —
    an answer goes to the end of a line, the start stays; where that is not found, the first line of the words — without the markup of the document, its heading mark — is looked for in the
    lines without markup: it must stand in one line, no more; where nothing is found the place is not known (None): a line number of the earlier marking may be another requirement's now."""
    starts: dict[tuple[str, int], dict[str, list[int]]] = {}
    bare: dict[str, tuple[str, list[int]]] = {}
    places: dict[str, tuple[str, int] | None] = {}
    for row in requirements:
        first = _first_place(row)
        place = None if moved else first
        words = " ".join(str(row.get("text") or "").split())[:ANCHOR] if moved else ""
        if first is not None and moved and first[0] in texts:
            path, line = first
            if len(words) >= SHORTEST:
                index = starts.get((path, len(words)))
                if index is None:
                    index = starts[(path, len(words))] = {}
                    for number, text in enumerate(text_lines(texts[path]), start=1):
                        folded = " ".join(text.split())
                        for at in range(min(LABEL_ROOM, max(len(folded) - len(words), 0)) + 1):  # a mark («FR-02.») may stand before the words
                            index.setdefault(folded[at:at + len(words)], []).append(number)
                hits = index.get(words)
                if hits:
                    place = (path, min(hits, key=lambda number: (abs(number - line), number)))
            if place is None:
                place = _once(path, _lead(row.get("text")), texts, bare)
        places[str(row["source_requirement_id"])] = place
    return places


def _alone(places: Mapping[str, tuple[str, int] | None]) -> dict[str, tuple[str, int] | None]:
    """*places* without the line two requirements stand on: where the words of a requirement are not told from another's on its line, a reason of one is the reason of the other too — the
    place of neither is known."""
    count = Counter(place for place in places.values() if place is not None)
    return {code: None if place is not None and count[place] > 1 else place for code, place in places.items()}


def _row_code(row: Mapping[str, Any]) -> str:
    return "tbd" if row.get("cut") else "theme" if row.get("theme") else "gap"


def _line_places(requirements: Sequence[Mapping[str, Any]], places: Mapping[str, tuple[str, int] | None]) -> dict[str, tuple[str, int] | None]:
    """*places* where a requirement whose own words are not found stands on the line the others taken from its line were found on: a mark of «unset» is the line's, however many stand on it."""
    taken = {str(row["source_requirement_id"]): _first_place(row) for row in requirements}
    lines: dict[tuple[str, int], set[tuple[str, int]]] = {}
    for sid, first in taken.items():
        if first is not None and (place := places.get(sid)) is not None:
            lines.setdefault(first, set()).add(place)
    return {sid: places.get(sid) or (next(iter(lines[first])) if first is not None and len(lines.get(first, ())) == 1 else None) for sid, first in taken.items()}


def _row_keys(requirements: Sequence[Mapping[str, Any]], places: Mapping[str, tuple[str, int] | None]) -> Callable[[Mapping[str, Any]], list[tuple[str, Any]]]:
    """What a row of the stop stands on: its reason and the place of each requirement it names (None where the place is not known, or a gap is at the place of two requirements); a row that names
    none stands on the word the marking gave.  The place of a mark of «unset» is its line (``_line_places``)."""
    alone, lines = _alone(places), _line_places(requirements, places)

    def keys(row: Mapping[str, Any]) -> list[tuple[str, Any]]:
        ids, known = row.get("source_requirement_ids") or [], lines if row.get("cut") else alone
        return [(_row_code(row), known.get(str(sid))) for sid in ids] if ids else [(_row_code(row), ("#", str(row.get("requirement") or "")))]

    return keys


def fresh_rows(gaps: Sequence[Mapping[str, Any]], marker: Mapping[str, Any], texts: Mapping[str, str], earlier: tuple[Path, tuple[Mapping[str, Any], str, Mapping[str, Any]]], *,
               moved_here: bool = False) -> list[Mapping[str, Any]]:
    """The rows of *gaps* the human did not see: a row is seen where the stop of the earlier run *earlier* showed the same reason on the same line of the document — found by the place and the
    start of the line, not by the number the marking gave (``_places``).  Shown is what stood among the twenty of its pause (``shown_requirements``): the rest is only in the file of the
    questions.  A row whose place is not known, or a gap at the place of two requirements, is new.  Only a gap and a mark of «unset» can be new — what leaves a requirement without a case that would
    be there before; a question of the theme «статус» or «текст» never is: the marking asks differently from run to run, and the human would have a stop after a stop.  *texts*: the documents
    as this run holds them; *moved_here*: the rows are of a run that was before this one too (its numbers are looked up in *texts* like the earlier run's)."""
    path, (state, attempt_id, before) = earlier
    with as_recorded(path):
        old = [*gap_rows(before), *cut_gaps(before, path, attempt_id, state, set(), frozenset()), *theme_rows(before)]  # the rows the stop of that run had
    shown = shown_requirements(before, old, set(texts))
    moved = _row_keys(requirements_of(before), _places(requirements_of(before), texts, moved=True))
    seen = {key for row in old if str((row.get("source_requirement_ids") or [""])[0]) in shown for key in moved(row) if key[1] is not None}
    here = _row_keys(requirements_of(marker), _places(requirements_of(marker), texts, moved=moved_here))
    return [row for row in gaps if not row.get("theme") and any(key[1] is None or key not in seen for key in here(row))]


def unseen_sections(sections: Sequence[Mapping[str, Any]], earlier: tuple[Path, tuple[Mapping[str, Any], str, Mapping[str, Any]]], texts: Mapping[str, str], root: Path) -> list[Mapping[str, Any]]:
    """The named sections of *sections* the human was not shown empty: the earlier run *earlier* stood on its stop (``_stood``) and had named the section and taken nothing from it —
    its requirements are looked for in the lines of the document as it is now (``_places``)."""
    path, read = earlier
    if not _stood(path, read):
        return list(sections)
    patched = []
    moved = _places(requirements_of(read[2]), texts, moved=True)
    steps: dict[str, list[tuple[int, int]]] = {}  # per document: (the line of the earlier marking, how far it went) of each requirement found, to see whether one was taken out of its order
    for row in requirements_of(read[2]):
        place, first = moved.get(str(row["source_requirement_id"])), _first_place(row)
        if first is not None and place is None:  # the requirement is not found: the section it stood in is not known
            return list(sections)
        if first is not None and place is not None:
            steps.setdefault(first[0], []).append((first[1], place[1] - first[1]))
        marks = list(row.get("provenance") or [])
        patched.append(dict(row, provenance=[f"{place[0]}:{place[1]}", *marks[1:]]) if place is not None else row)
    if any(later < earlier_ for rows in steps.values() for (_, earlier_), (_, later) in zip(sorted(rows), sorted(rows)[1:])):  # an answer only pushes the lines after it down: one that goes back was moved
        return list(sections)
    then = named_empty({"artifacts": {"analytics_documentation": {"requirements": patched}}}, texts, _request(path).get("docs") or [], project_of(root))
    seen = {(row["path"], row["heading"]) for row in then}
    return [row for row in sections if (row["path"], row["heading"]) not in seen]


def _earlier(path: Path) -> tuple[Mapping[str, Any], str, Mapping[str, Any]] | None:
    """``(state, attempt, marker)`` of the last attempt of an earlier run; None where the run has no finished marker.  A run that cannot be read raises."""
    state = derive_state(path)
    attempts = state.get("attempts") or []
    if not attempts:
        return None
    attempt_id = str(attempts[-1]["attempt_id"])
    marker = _marker(path, state, attempt_id)
    return None if marker is None else (state, attempt_id, marker)


def _fixed(path: Path, read: tuple[Mapping[str, Any], str, Mapping[str, Any]]) -> bool | str | None:
    """What the record of the earlier run *path* says of its stop by itself — True: the human's decision is in it, or his request stands, or nothing else is there and a reason of the
    marker holds with no round before it; False: a plan is published and no decision and no reason of the marker holds (a package that had no such reason) or ``--no-pause`` was asked, or no reason holds;
    ``THROUGH``: a plan is published, no decision, a reason of the marker holds and nobody asked ``--no-pause`` — the round of an earlier run let it go on and the human went on past it;
    None: a reason of the marker holds and the run stopped only if its own round did not lift it."""
    state, attempt_id, marker = read
    if read_decision(path, attempt_id, state) is not None:
        return True
    request = _request(path)
    if plan_of(path, attempt_id, state) is not None:
        held = gap_rows(marker) or theme_rows(marker) or cut_gaps(marker, path, attempt_id, state, set(), frozenset())
        return THROUGH if held and not request.get("no_pause") else False
    if request.get("no_pause"):
        return False
    if request.get("pause"):
        return True  # the request of the human is never lifted by a round
    return None if gap_rows(marker) or theme_rows(marker) or cut_gaps(marker, path, attempt_id, state, set(), frozenset()) else False  # a section named and left empty is no reason of the round: see ``scope_state``


def _brought(path: Path, read: tuple[Mapping[str, Any], str, Mapping[str, Any]], found: tuple[Path, tuple[Mapping[str, Any], str, Mapping[str, Any]]], texts: Callable[[], Mapping[str, str]]) -> bool:
    """Whether the run *path*, that went on after the run *found*, had something *found* did not show (``fresh_rows``): then it stopped, and showed that.  The numbers of both are looked up in the
    documents as they are now (*texts*): the documents of an earlier run cannot be read after the human wrote in them."""
    state, attempt_id, marker = read
    with as_recorded(path):
        rows = [*gap_rows(marker), *cut_gaps(marker, path, attempt_id, state, set(), frozenset()), *theme_rows(marker)]
    return bool(fresh_rows(rows, marker, texts(), found, moved_here=True))


def _stopped(path: Path, read: tuple[Mapping[str, Any], str, Mapping[str, Any]], texts: Callable[[], Mapping[str, str]]) -> bool:
    """Whether the earlier run *path* stopped — by its own record, not by a count of today's rules over its marking (``_fixed``).  A run the round of an earlier one let go on to its plan is a link of the chain (``THROUGH``):
    the run after it is asked what the run before it was.  A run that stands on a reason of the marker and was left
    before its plan stopped if it had a reason its own round (the earlier run it went on after, one level down) did not show (``_brought``: it stopped on the new), or else only if that round did
    not lift it: it did not stop where that one did.  The chain is walked, not recursed, and not more than ``ROUNDS_READ`` runs deep; a longer one is no stop (the run asked about stops as usual).
    *texts*: the documents of the run asked about, as it holds them."""
    flips = 0
    for _ in range(ROUNDS_READ):
        with as_recorded(path):
            fixed = _fixed(path, read)
            found = _nearest(path, read[1], read[0]) if fixed is None or fixed == THROUGH else None
        if fixed == THROUGH:  # it went on to its plan on the round of an earlier run, nothing was asked there: the run before it says what it says, the parity of the rounds stays
            if found is None:
                return False  # nothing before it carries a stop
            path, read = found
            continue
        if fixed is not None:
            return bool(fixed) if flips % 2 == 0 else not fixed
        if found is None:
            return flips % 2 == 0  # nothing is before it: it stands on its pause
        if _brought(path, read, found, texts):
            return flips % 2 == 0
        flips += 1
        path, read = found
    return False


def _began(path: Path) -> tuple[int, str] | None:
    """When the run began, to order the runs by: the write of its manifest, which nothing rewrites after the run is made — not the last write of its journal, which a close changes."""
    try:
        return (path / "run-manifest.json").stat().st_mtime_ns, path.name
    except OSError:
        return None


def _module_of(state: Mapping[str, Any], attempt_id: str) -> object:
    """The module of the attempt, as the journal names it; None where there is none."""
    return next((row.get("module") for row in state.get("attempts") or [] if row.get("attempt_id") == attempt_id), None)


def _before(root: Path) -> list[Path]:
    """The runs of the project that began before *root*, from the newest, ``ROUNDS_READ`` of them; a start of *root* that is not known raises."""
    from tools import carry_records  # the receipts take the journal and this module: up the layers only inside a function

    mine = _began(root)
    if mine is None:
        raise ValueError("the start of the run is not known")
    runs = carry_records.earlier_runs(project_of(root), root.parent / "-")  # every run of the project: the start orders them, not the last write of a journal
    before = sorted(((began, path) for path in runs if (began := _began(path)) is not None and began < mine), reverse=True)[:ROUNDS_READ]
    return [path for _began_at, path in before]


def _nearest(root: Path, attempt_id: str, state: Mapping[str, Any]) -> tuple[Path, tuple[Mapping[str, Any], str, Mapping[str, Any]]] | None:
    """The earlier run of the project *root* goes on after, or None: of the runs that began before it, ``ROUNDS_READ`` of them from the newest, one without a finished marker is skipped, one of
    the same bytes of the documents is the same round and passes, a run of another module is none, the first with other bytes is it.  A run that does not read raises."""
    from tools import requirement_lines  # the receipts take the journal and this module: up the layers only inside a function

    before = _before(root)
    mine: dict[str, str] | None = None  # read at the first earlier run that has a marking: a project without one costs nothing
    module = _module_of(state, attempt_id)
    for path in before:
        if _request(path).get("defect"):  # a test from a description asks of its description: no round of the documents
            continue
        with as_recorded(path):  # its documents were edited since: the run is read as it was recorded, its receipts are not compared with the files again
            read = _earlier(path)
            if read is None or _module_of(read[0], read[1]) != module:  # the questions of a marking depend on the code of its module: a run of another one is no round
                continue
            mine = requirement_lines.document_digests(root, attempt_id, state) if mine is None else mine
            theirs = requirement_lines.document_digests(path, read[1], read[0])
            common = mine.keys() & theirs.keys()
            if common and any(mine[name] != theirs[name] for name in common):
                return path, read
            added = mine.keys() - theirs.keys()
            if theirs and added and theirs.keys() <= mine.keys() and all(is_answers_file(name) for name in added):  # only the file of answers came: the same round, answered
                return path, read
    return None


def round_before(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None, held: list[Any] | None = None, texts: Callable[[], Mapping[str, str]] | None = None) -> str | None:
    """The run id of the earlier run of the project this one goes on after, or None: not more than one round in a row.  The earlier runs are the ones that began before this one
    (``_nearest``); the first with other bytes of the documents decides — it stopped (``_stopped``), this run does not stop for a reason of the marker; it did not, this one stops as
    usual.  A run that does not read ends the search (the stop stays).  *held*: where a list is given, the run found is put in it — stopped or not — for the caller that reads it further;
    *texts*: the documents of this run as it holds them (read on demand, once, where the caller has the reading)."""
    root = Path(root).resolve()
    state = state if state is not None else derive_state(root)
    try:
        found = _nearest(root, attempt_id, state)
        if found is not None and held is not None:
            held.append(found)
        return found[0].name if found is not None and _stopped(*found, texts if texts is not None else (lambda: document_texts(root, attempt_id, state))) else None
    except (ScopeRefused, OSError, KeyError, IndexError, TypeError, ValueError):
        return None  # a run that does not read: the stop stays


def _decided(root: Path, attempt_id: str, state: Mapping[str, Any]) -> tuple[Path, Mapping[str, Any], Mapping[str, Any]] | None:
    """``(the run, its marking, the decision)`` of the newest earlier run of these documents and this module that holds a decision of the human — his last word on what is left out; None
    where no run holds one.  A run that does not read is passed over."""
    from tools import requirement_lines  # the receipts take the journal and this module: up the layers only inside a function

    module, mine = _module_of(state, attempt_id), None
    for path in _before(root):
        if not any(path.glob("artifacts/*/" + DECISION_NAME)) or _request(path).get("defect"):  # a run nobody answered has nothing to read
            continue
        try:
            with as_recorded(path):
                read = _earlier(path)
                if read is None or _module_of(read[0], read[1]) != module or (decision := read_decision(path, read[1], read[0])) is None:
                    continue
                mine = requirement_lines.document_digests(root, attempt_id, state) if mine is None else mine
                if mine.keys() & requirement_lines.document_digests(path, read[1], read[0]).keys():
                    return path, read[2], decision
        except (ScopeRefused, OSError, KeyError, IndexError, TypeError, ValueError):
            continue
    return None


def _words_of(row: Mapping[str, Any]) -> str:
    return " ".join(str(row.get("text") or "").split())


def excluded_before(root: Path, attempt_id: str, state: Mapping[str, Any], marker: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the last decision of an earlier run left out (``_decided``): ``{"run", "rows", "lost"}`` — *rows* this marking holds again, each ``(id, mark, words, the reason)``; *lost*, not
    recognised in it, each ``(mark, words)``. None where nothing was left out.  A requirement is found by its words, else by the line of the document its words stand on (``_places``), else by
    its own mark where the words are mostly the same."""
    try:
        kept, key = CLOSURE_CACHE.get(), ("decided", str(root), attempt_id)  # the earlier runs are read once for a command, however often it asks
        found = _decided(root, attempt_id, state) if kept is None or key not in kept else kept[key]
        if kept is not None:
            kept[key] = found
        if found is None or not found[2]["excluded"]:
            return None
        path, before, decision = found
        left = {str(row["source_requirement_id"]): str(row["reason"]) for row in decision["excluded"]}
        old = [row for row in requirements_of(before) if str(row["source_requirement_id"]) in left]
        now = requirements_of(marker)
        texts = document_texts(root, attempt_id, state)
        moved, here = _places(old, texts, moved=True), _places(now, texts, moved=False)
        rows: dict[str, tuple[str, str, str, str]] = {}
        lost: list[tuple[str, str]] = []
        for was in old:
            words, place = _words_of(was), moved[str(was["source_requirement_id"])]
            hits = [row for row in now if _words_of(row) == words] or [row for row in now if place is not None and here[str(row["source_requirement_id"])] == place]
            if not hits and (mark := label_of(words)):
                hits = [row for row in now if label_of(_words_of(row)) == mark and SequenceMatcher(None, words, _words_of(row)).ratio() >= 0.6]
            if len(hits) != 1:  # rewritten beyond recognition, gone, or two that look alike: the person is told, nothing is asked
                mark = label_of(words)
                lost.append((mark, words[len(mark):].lstrip(" .:)—-") if mark and words.startswith(mark) else words))
                continue
            code, said = str(hits[0]["source_requirement_id"]), _words_of(hits[0])
            line = here[code]
            lines = text_lines(texts.get(line[0], "")) if line else []
            mark = label_of(said) or (label_of(lines[line[1] - 1]) if line and 0 < line[1] <= len(lines) else "")
            if mark and said.startswith(mark):
                said = said[len(mark):].lstrip(" .:)—-")
            rows.setdefault(code, (code, mark, said, left[str(was["source_requirement_id"])]))
        return {"run": path.name, "rows": [rows[code] for code in sorted(rows)], "lost": lost} if rows or lost else None
    except (ScopeRefused, OSError, KeyError, IndexError, TypeError, ValueError):
        return None


def left_out_said(root: Path, attempt_id: str, state: Mapping[str, Any], request: Mapping[str, Any]) -> list[str]:
    """What a run that was never asked says of what the person left out before — the report has it; [] where the pause was answered (its text held it) and where there is nothing to say."""
    root = Path(root).resolve()
    try:
        if request.get("defect") or read_decision(root, attempt_id, state) is not None:  # *request*: of the manifest the report has read
            return []
        marker = _marker(root, state, attempt_id)
        found = None if marker is None else excluded_before(root, attempt_id, state, marker)
    except (ScopeRefused, OSError, KeyError, IndexError, TypeError, ValueError):
        return []
    if found is None:
        return []
    unasked = [again_unasked(found["run"], [row[1:3] for row in found["rows"]])] if found["rows"] and request.get("no_pause") else []
    return [*unasked, *([again_lost(found["lost"], asked=bool(unasked))] if found["lost"] else [])]


def pending_fix(reasons: Sequence[Mapping[str, Any]] = ()) -> str:
    """*reasons*: those of the stop. Where the one reason is what the human left out last time, the question is that one and its answers stand ready in the slot."""
    if [str(row.get("code")) for row in reasons] == ["again"]:
        return ("задай человеку вопрос из паузы (`prepare --stage scope`): на «да» пошли ответ `excluded_before.if_yes`, на «нет» — `excluded_before.if_no`, затем `submit --stage scope`; "
                "прогон без остановки — начни его с `scan --no-pause`")
    return ("покажи человеку требования ниже (полный текст вопросов — questions-for-analyst.md в каталоге прогона) и спроси: "
            "«исключить какие-то из них или продолжать как есть?» (слово в тексте требования, которое код вынес из плана, может быть словом продукта — тогда ответ "
            '{"decision": "continue", "keep": ["SREQ-…"]} оставит его в кейсах); ответ человека принимает стадия scope: `prepare --stage scope`, затем `submit --stage scope`; '
            "прогон без остановки — начни его с `scan --no-pause`")


def recorded(decision: Mapping[str, Any], **flags: Any) -> dict[str, Any]:
    """What stands as the human's decision, for him to see (``decision`` and ``excluded``)."""
    return {**flags, "decision": decision["decision"], "excluded": decision["excluded"], **({"keep": decision["keep"]} if decision.get("keep") else {})}


# another decision is refused, the run goes on with the one it has: nothing to close
_DECIDED_FIX = "решение уже есть и остаётся, прогон идёт дальше: выполни next этого отказа; другое решение — только по просьбе человека: новый прогон (scan --new-run)"


def _refuse_after_plan(root: Path, attempt_id: str) -> None:
    """The decision is taken before the plan of the batches: the published plan carries the scope, another one is a new run."""
    if read_decision(root, attempt_id) is None and plan_of(root, attempt_id) is not None:  # a recorded decision stands, its repeat is safe
        raise ScopeRefused("SCOPE_DECISION_CONFLICT", f"план пачек уже опубликован без этого решения; fix: {_DECIDED_FIX}")


refuse_after_plan = _refuse_after_plan  # public: ``prepare --stage scope`` is ``requirements_file.ask``


def take(root: Path, attempt_id: str, answer: Any, dry_run: bool) -> dict[str, Any]:
    """``submit --stage scope``: check the words of the human and record them (``dry_run``: check only).  An exclusion in a run that did not stop is told to the human at once
    (``for_human``), while no plan is written."""
    _refuse_after_plan(root, attempt_id)
    value = prepare_decision(root, attempt_id, answer)
    if dry_run:
        return recorded(value, dry_run=True)
    commit_decision(root, attempt_id, value)
    said = {} if not value["excluded"] or asked(root, attempt_id) else {
        "for_human": UNASKED_SAID.format(ids=", ".join(row["source_requirement_id"] for row in value["excluded"]), reason=value["excluded"][0]["reason"])}
    return recorded(value, answered=True, **said)


def gap_summary(gaps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The gaps as ``status`` and ``prepare --stage scope`` list them — not more than ``LISTED``; the whole list is the draft."""
    rows = [{key: row[key] for key in ("source_requirement_ids", "requirement", "missing", "blocks", "question")} for row in gaps[:LISTED]]
    return {"scope_gaps": rows, **({"scope_gaps_not_listed": len(gaps) - len(rows)} if len(gaps) > len(rows) else {})}


def pending_message(root: Path, attempt_id: str, gaps: Sequence[Mapping[str, Any]], reasons: Sequence[Mapping[str, Any]] = ()) -> str:
    named = [f"{', '.join(row['source_requirement_ids']) or row['requirement']}: {row['missing']}" for row in gaps[:LISTED]]
    unbound = (f" (файл {DECISION_NAME} лежит в прогоне без событий журнала — решением не считается)" if decision_file_unbound(root, attempt_id) else "")
    more = f" (и ещё {len(gaps) - LISTED})" if len(gaps) > LISTED else ""
    cut, theme = sum(len(row["source_requirement_ids"]) for row in gaps if row.get("cut")), sum(1 for row in gaps if row.get("theme"))
    plain = sum(1 for row in gaps if not row.get("cut") and not row.get("theme"))
    said = [*([f"разметка оставила {plain} требований без наблюдаемого канала или другого пробела"] if plain else []),
            *([f"код вынес из плана требований: {cut} (ожидаемый результат не задан)"] if cut else []),
            *([f"разметка спросила о статусе или тексте ответа у {theme} требований"] if theme else [])]
    why = f"остановка: {'; '.join(str(row['text']) for row in reasons)}. " if reasons else ""
    ask = f"человек ещё не решил, исключать ли их — {'; '.join(named)}{more}" if named else "человек ещё не ответил, продолжать ли как есть или исключить требования"
    return f"SCOPE_PENDING: {why}{' и '.join(said)}{'; ' if said else ''}{ask}{unbound}; fix: {pending_fix(reasons)}"


def prepare_decision(run_root: Path, attempt_id: str, answer: Any) -> dict[str, Any]:
    """Every check of the human's answer (``incoming/scope.json``), nothing written — the value ``commit_decision`` publishes.  Exactly two
    forms (``FORMS``); the form is checked before anything else."""
    from tools import run_journal

    exclude = isinstance(answer, Mapping) and answer.get("decision") == "exclude"
    excluded = answer.get("excluded") if exclude else None
    keep = answer.get("keep") if isinstance(answer, Mapping) and answer.get("decision") == "continue" else None
    if not (isinstance(answer, Mapping) and (answer == {"decision": "continue"} or exclude and set(answer) == {"decision", "excluded", "reason"}
            and isinstance(answer["reason"], str) and isinstance(excluded, list) and bool(excluded) and all(isinstance(item, str) for item in excluded)
            or set(answer) == {"decision", "keep"} and isinstance(keep, list) and bool(keep) and all(isinstance(item, str) for item in keep))):
        raise ScopeRefused("SCOPE_ANSWER_INVALID", f"ответ человека не в одной из трёх форм; fix: файл ответа — {FORMS}; исправь файл и повтори submit --stage scope")
    root = Path(run_root).resolve()
    state = run_journal.derive_state(root)
    marker = _marker(root, state, attempt_id)
    if marker is None:
        raise ScopeRefused("SCOPE_NO_MARKER", "ответа разметки (context-marker:baseline) ещё нет: нечего исключать; "
                           "fix: сначала разметка и слияние частей")
    if exclude:
        known = {str(row["source_requirement_id"]) for row in requirements_of(marker)}
        unknown = sorted(set(excluded) - known)
        if unknown:
            raise ScopeRefused("SCOPE_UNKNOWN_REQUIREMENT", f"в разметке нет требований {', '.join(unknown)}; fix: SREQ-id из списка status "
                               "или из ответа context-marker:baseline")
        text = " ".join(answer["reason"].split())
        if not text:
            raise ScopeRefused("SCOPE_REASON_REQUIRED", "исключение без причины: reason — слова человека; fix: допиши reason в файле ответа и повтори")
        if len(set(excluded)) == len(known):
            raise ScopeRefused("SCOPE_EMPTY", "исключены все требования — кейсам нечего покрывать; fix: оставь хотя бы одно или закрой прогон")
        text = _shown(text)  # the words leave the package (the decision, the plan, the view of the review, the report) by the one rule of the secrets, read whole before the cut
        value: dict[str, Any] = {"schema_version": "1.0.0", "kind": "scope-decision", "decision": "exclude",
                                 "excluded": [{"source_requirement_id": item, "reason": text[:REASON_LIMIT]} for item in sorted(set(excluded))]}
    else:
        lines = [set(row["source_requirement_ids"]) for row in cut_gaps(marker, root, attempt_id, state, set())] if keep else []
        if keep and (unknown := sorted(set(keep) - set().union(*lines))):
            raise ScopeRefused("SCOPE_UNKNOWN_REQUIREMENT", f"код не выносил из плана требования {', '.join(unknown)} (или их нет в разметке): оставить можно только вынесенное; "
                               "fix: SREQ-id из списка status")
        kept = sorted(set().union(*(line for line in lines if line & set(keep or []))))  # the answer to the one question of a line is for every requirement of it
        value = {"schema_version": "1.0.0", "kind": "scope-decision", "decision": "continue", "excluded": [], **({"keep": kept} if keep else {})}
    existing = read_decision(root, attempt_id, state)
    if existing is not None and existing != value:
        raise ScopeRefused("SCOPE_DECISION_CONFLICT", f"решение уже записано ({existing['decision']}: "
                           f"{', '.join(row['source_requirement_id'] for row in existing['excluded']) or 'без исключений'}); "
                           f"fix: {_DECIDED_FIX}")
    return value


def commit_decision(run_root: Path, attempt_id: str, value: Mapping[str, Any]) -> dict[str, Any]:
    """Publish a prepared decision as the run artifact ``scope-decision.json`` (file and its publication); the same value again changes nothing."""
    from tools import run_receipts

    root = Path(run_root).resolve()
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    published = run_receipts.bind_bytes(root, attempt_id, root / "artifacts" / attempt_id / DECISION_NAME, data,
                                       digest="sha256:" + hashlib.sha256(data).hexdigest(), kind=DECISION_KIND, label="scope decision")
    return {**value, "path": published["path"], "digest": published["digest"]}


def out_of_scope(decision: Mapping[str, Any] | None) -> list[dict[str, str]]:
    return [dict(row) for row in (decision or {}).get("excluded") or []]


def scope_state_source(root: Path, state: Mapping[str, Any] | None) -> Mapping[str, Any]:
    from tools import run_journal

    return state if state is not None else run_journal.derive_state(root)


def check_plan(run_root: Path, attempt_id: str, plan: Mapping[str, Any], state: Mapping[str, Any] | None = None) -> None:
    """Publish time of the plan: the run is not left, the plan carries the answer of the human — no plan before it, no other ``out_of_scope`` than it."""
    root = Path(run_root).resolve()
    refuse_left(scope_state_source(root, state)["events"], attempt_id)  # before the header, the plan or the skeletons are written
    scope = scope_state(root, attempt_id, state)
    if scope["pending"]:
        raise ScopePending(pending_message(root, attempt_id, scope["gaps"] if scope.get("fresh") is None else scope["fresh_gaps"], scope["reasons"]),
                           ",".join(str(row["code"]) for row in scope["reasons"]))
    marker = _marker(root, scope_state_source(root, state), attempt_id)
    listed_sources = plan.get("source_requirements") if isinstance(plan, Mapping) else None
    if marker is not None and isinstance(listed_sources, list):
        # every requirement of the marker is in the plan or in out_of_scope with a reason — none is dropped silently
        wanted = {str(row["source_requirement_id"]) for row in requirements_of(marker)}
        covered = {str(row.get("source_requirement_id")) for row in listed_sources if isinstance(row, Mapping)} | {
            str(row.get("source_requirement_id")) for row in plan.get("out_of_scope") or [] if isinstance(row, Mapping)}
        if wanted != covered:
            raise ScopeRefused("SCOPE_PLAN_MISMATCH", f"план теряет требования разметки без записи в out_of_scope: {sorted(wanted - covered) or 'нет'}, "
                               f"лишние: {sorted(covered - wanted) or 'нет'}; fix: повтори `submit --stage plan` — план строит код из всех требований разметки")
    expected = sorted(row["source_requirement_id"] for row in out_of_scope(scope["decision"]))
    listed = [row for row in (plan.get("out_of_scope") if isinstance(plan, Mapping) else None) or [] if isinstance(row, Mapping)]
    given = sorted(str(row.get("source_requirement_id")) for row in listed if row.get("reason") != UNCLEAR_REASON)
    cut = {str(row.get("source_requirement_id")) for row in listed if row.get("reason") == UNCLEAR_REASON}  # the code's own: only requirements the text marks as unset
    marked = unset_ids(requirements_of(marker), document_texts(root, attempt_id, state), marker.get("warnings") or []) if marker is not None else cut
    if given != expected or not cut <= marked:
        raise ScopeRefused("SCOPE_PLAN_MISMATCH", f"план называет вне охвата {given or 'ничего'}, решение человека — {expected or 'без исключений'}; "
                           "fix: повтори `submit --stage plan` — план строит код из записанного решения человека")


def plan_of(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> Mapping[str, Any] | None:
    """The published batch plan of the attempt, or None (a run before the plan was published as an input, or none yet)."""
    from tools import model_records, run_journal

    root = Path(run_root).resolve()
    try:
        return model_records.generator_input(project_of(root), root, state if state is not None else run_journal.derive_state(root), attempt_id, "plan")
    except (model_records.ModelInputsMismatch, OSError, KeyError, ValueError, IndexError):
        return None


def _rows(rows: Any) -> list[tuple[str, str]]:
    return sorted((str(row.get("source_requirement_id")), str(row.get("reason"))) for row in rows or [] if isinstance(row, Mapping))


def published_scope(run_root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """Once the plan is published its ``out_of_scope`` is the scope of the run: the plan is bound by the journal, the file
    ``scope-decision.json`` is not (it has no event).  None before the plan.  ``mismatch`` — the file says another thing than the
    plan (or is no answer at all): a rewritten file never changes what the report and ``status`` say, it is named."""
    root = Path(run_root).resolve()
    plan = plan_of(root, attempt_id, state)
    if plan is None:
        return None
    in_plan = [{"source_requirement_id": str(row["source_requirement_id"]), "reason": str(row["reason"])}
               for row in plan.get("out_of_scope") or [] if isinstance(row, Mapping) and row.get("reason") != UNCLEAR_REASON]  # the human's; the code's are ``unclear_cut``
    try:
        decision, invalid = read_decision(root, attempt_id, state, bound_only=False), False
    except ScopeRefused:
        decision, invalid = None, True
    unbound = decision_file_unbound(root, attempt_id, state)  # the file is no decision of the run without its publication — named, never believed
    mismatch = invalid or unbound or _rows(out_of_scope(decision)) != _rows(in_plan)
    note = None
    if mismatch:
        said = "не читается как решение человека" if invalid else (
            ("лежит без событий журнала и " if unbound else "")
            + f"называет вне охвата {', '.join(row['source_requirement_id'] for row in out_of_scope(decision)) or 'ничего'}")
        note = (f"SCOPE_DECISION_MISMATCH: {DECISION_NAME} {said}, а опубликованный план — "
                f"{', '.join(row['source_requirement_id'] for row in in_plan) or 'ничего'}; охват взят из плана; "
                f"fix: {fix_for('SCOPE_DECISION_MISMATCH')}")
    unclear_cut = [str(row["source_requirement_id"]) for row in plan.get("out_of_scope") or [] if isinstance(row, Mapping) and row.get("reason") == UNCLEAR_REASON]
    return {"out_of_scope": in_plan, "unclear_cut": unclear_cut, "decision": decision, "invalid": invalid, "mismatch": mismatch, "note": note, "unbound": unbound}


def marker_requirements_in_scope(marker_requirements: Any, run_root: Path, attempt_id: str) -> Any:
    """The marker's requirements as the candidate document holds them: those the human excluded left out (see
    ``batch_assembly.in_scope_requirements``).  Anything that is no list is returned as it is — the check that compares it fails by itself."""
    from tools.batch_assembly import in_scope_requirements

    if not isinstance(marker_requirements, list):
        return marker_requirements
    plan = plan_of(run_root, attempt_id)
    return in_scope_requirements(marker_requirements, plan) if plan and plan.get("out_of_scope") else marker_requirements


FILE_NAME = "requirements.md"
REPORT_LINE = "- Что взято в требования: requirements.md (строки из ваших документов)"


def named_report_lines(root: Path, state: Mapping[str, Any]) -> list[str]:
    """The lines of ``named_line`` for the report of the run; none where there is nothing to tell or the run cannot be read."""
    try:
        attempt_id = str(state["attempts"][-1]["attempt_id"])
        return [named_line(row) for row in named_of(root, attempt_id, state, marker_of(root, state, attempt_id))]
    except (KeyError, IndexError, OSError, TypeError, ValueError, ScopeRefused):
        return []


def _still_open(marker: Mapping[str, Any], rows: Sequence[Sequence[str]], gaps: Sequence[Mapping[str, Any]], only: Collection[str] | None) -> list[tuple[str, str, str, str]]:
    """``(mark, words, missing, question)`` of the gaps the marking names on the requirements of *rows* (those of ``excluded_before``) which the pause shows nowhere else:
    a round lifted them, and the question to leave the requirement out again would stand as if nothing were open on it."""
    shown = {str(sid) for row in gaps for sid in row["source_requirement_ids"]}
    shown |= {sid for sid in (str(row["source_requirement_id"]) for row in unclear_of(marker)) if only is None or sid in only}
    asked = {row[0]: row for row in rows if row[0] not in shown}
    return [(asked[sid][1], asked[sid][2], str(gap["missing"]), str(gap["question"]))
            for gap in [*gap_rows(marker, every=True), *theme_rows(marker)] for sid in map(str, gap["source_requirement_ids"]) if sid in asked]


def _said_then(reason: str) -> str:
    """The reason of an earlier decision as the person is told it: one the limit of its length may have cut ends at a whole word, with the mark of the cut."""
    return reason if len(reason) < REASON_LIMIT else reason.rsplit(" ", 1)[0].rstrip(" ,;:—-") + "…"


def build(root: Path, attempt_id: str, state: Mapping[str, Any], marker: Mapping[str, Any], reasons: Sequence[str], gaps: Sequence[Mapping[str, Any]], drafted: bool = False,
          empty: Sequence[Mapping[str, Any]] = (), only: Collection[str] | None = None, again: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The words of the stop of the run in *root*: its documents as the receipts of the run hold them (``run_documents``), then ``compose``.  *drafted*: ``questions-for-analyst.md`` was
    written; the texts name it where it holds what they leave out.  *only*: the requirements whose questions a round shows (the others were seen); None — all.  *again*: what was left out
    before (``excluded_before``): the question stands in the text, ``excluded_before`` holds for the agent the answer of the slot for «да» and for «нет»."""
    found = run_documents(root, attempt_id, state, live=True)  # the receipt the step has just read: the read of the command is kept, no second one
    csv = (cases_import.cases_path(root) or "").replace("\\", "/") or None
    file = root / "requirements.md"
    try:
        shown = file.relative_to(Path(project_of(root)).resolve()).as_posix() if file.is_file() else None  # from the root of the project: no path of the machine
    except ValueError:
        shown = file.name if file.is_file() else None
    project = Path(project_of(root))
    answers = answers_slot(project, named_docs(project, root))
    view = compose(marker, reasons, gaps, {path: data for path, data in found.items() if data is not None}, [path for path, data in found.items() if data is None], csv, shown, drafted, empty, only, answers,
                   answers_text(requirements_of(marker), document_texts(root, attempt_id, state), marker.get("warnings") or ()),
                   again=again_said(again["run"], [(*row[1:3], _said_then(row[3])) for row in again["rows"]]) if again and again["rows"] else "",
                   last={row[0] for row in again["rows"]} if again else (),
                   lost=again_lost(again["lost"], asked=bool(again["rows"])) if again and again["lost"] else "",
                   still=again_gaps(_still_open(marker, again["rows"], gaps, only)) if again and again["rows"] else "")
    if again and again["rows"]:
        reason = "; ".join(dict.fromkeys(row[3] for row in again["rows"]))
        view["excluded_before"] = {"run": again["run"], "if_yes": {"decision": "exclude", "excluded": [row[0] for row in again["rows"]], "reason": reason}, "if_no": {"decision": "continue"}}
    return view


def counted_disagreements(root: Path, attempt_id: str, state: Mapping[str, Any], marker: Mapping[str, Any] | None = None) -> tuple[int, int, int] | None:
    """``counted_pairs`` of the run in *root* by its marking — what the file of questions says, as the pause and the report do; None without a pair or where the marking does not read."""
    try:
        marker = marker if marker is not None else marker_of(root, state, attempt_id)
        pairs = [] if marker is None else [note for note in marker_notes(marker.get("warnings") or []) if note["kind"] == "pair"]
        return counted_pairs(pairs, requirements_of(marker), run_documents(root, attempt_id, state), (cases_import.cases_path(root) or "").replace("\\", "/") or None) if pairs else None  # as ``differences_of``
    except (ScopeRefused, KeyError, OSError, TypeError, ValueError):
        return None


def differences_of(root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """``differences`` of the run in *root*, while its plan of the batches is not published: the marking and the documents as the run holds them."""
    marker = marker_of(root, state, attempt_id)
    if marker is None or not any(note["kind"] == "pair" for note in marker_notes(marker.get("warnings") or [])) or plan_of(root, attempt_id, state) is not None:
        return None
    found = run_documents(root, attempt_id, state)
    csv = (cases_import.cases_path(root) or "").replace("\\", "/") or None
    return differences(marker, {path: data for path, data in found.items() if data is not None}, [path for path, data in found.items() if data is None], csv)


def compose(marker: Mapping[str, Any], reasons: Sequence[str], gaps: Sequence[Mapping[str, Any]], documents: Mapping[str, bytes], unread: Sequence[str], csv: str | None, shown: str | None,
            drafted: bool = False, empty: Sequence[Mapping[str, Any]] = (), only: Collection[str] | None = None, answers: str | None = None, heard: str | None = None,
            again: str = "", lost: str = "", still: str = "", last: Collection[str] = ()) -> dict[str, Any]:
    """``pause_text`` (seven items at most), ``pause_text_all`` (twenty at most, only where there are more than seven) and ``pause_items`` (for the agent: each item with its requirement,
    its place and its phrase, as many as the longer text shows).  *documents*: path -> bytes of the documents of the run; *shown*: the path of the file of the requirements as the human sees it."""
    requirements, order, cited, by_code, named = _namer(marker, documents, unread, csv)
    pool = sorted(_pool(marker, gaps, order, {*documents, *unread}, only), key=lambda row: set(row.get("requirements") or [row["requirement"]]) <= set(last))  # *last*: asked to be left out again
    items = [_item(at, row, documents, unread, cited, by_code.get(row["requirement"]), csv, named) for at, row in enumerate(pool[:ALL], 1)]
    if answers:  # the words an answer of the file begins with, made by code: the agent appends them with the phrase or the sentence
        for item in items:
            if item["line"] is not None:
                lines = document_lines(documents[item["path"]])
                item["answer_head"] = answer_head(item["path"], item["line"], " ".join(lines[item["line"] - 1].split()))
    listed = {str(row["source_requirement_id"]) for row in unclear_of(marker)} | {str(sid) for row in gap_rows(marker) for sid in row["source_requirement_ids"]}  # what the file holds

    def in_file(left: Sequence[Mapping[str, Any]]) -> bool:
        return drafted and all(row["requirement"] in listed for row in left)

    lines = [named_line(row) for row in empty if row["section"]]  # the sections named and nothing taken from
    view = {"pause_text": render(items[:AT_ONCE], reasons, shown, max(len(pool) - AT_ONCE, 0), in_file=in_file(pool[AT_ONCE:]), named=lines, answers=answers, heard=heard, again=again, lost=lost, still=still), "pause_items": items,
            **({"answers_file": answers, "assumption_head": f"{ASSUMED}: "} if answers else {})}
    if len(pool) > AT_ONCE:
        view["pause_text_all"] = render(items, reasons, shown, len(pool) - len(items), show_all=True, in_file=in_file(pool[ALL:]), named=lines, answers=answers, heard=heard, again=again, lost=lost, still=still)
    return view
