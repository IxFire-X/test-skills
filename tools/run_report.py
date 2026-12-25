"""A run report without project code or case texts, and the analyst questions of the run (only reads the journal).

``python -m tools.run_pipeline report --project <abs> --run <id>`` writes ``report.md``, ``report.json`` and
``questions-for-analyst.md`` into the run directory.  The report holds step names, times, sizes, counts and codes;
it never copies code, specification text, cases or model answers.  Times are the machine clock of ``observed_at``.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import platform
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence

from tools import call_trace, carry, case_selection, check_page, check_run, collection_file, complement, doc_pictures, execution_gate, fixes, output_guard, pult, pult_page
from tools.clock import parse_z
from tools.confined_output import is_reparse
from tools.marker_notes import marker_notes, parse_note
from tools.pause_text import shown_words
from tools.fixes import MODE_WORDS
from tools.names import VERDICT_ACCEPTED, VERDICT_REJECTED
from tools.openspec_scope import GONE, NEIGHBOURS, PARTIAL, QUESTIONS, SCOPE_HEADS, question as openspec_question
from tools.report_canon import canon_lines, canon_numbers
from tools.run_journal import CHECK_ANSWER_KIND, CHECK_SECOND_KIND, check_kind
from tools.requirement_lines import changed_document_lines, changed_documents, doubt_said, mark_said, receipt_documents, run_documents, run_views
from tools.project_inventory import LARGE_ADVICE, frozen_digests, large_sources, large_sources_words
from tools.requirements_file import FILE_NAME as REQUIREMENTS_FILE, REPORT_LINE as REQUIREMENTS_LINE, named_report_lines
from tools.run_receipts import read_attempt_receipt
from tools.run_store import bound_bytes, moved_recorded, project_of
from tools.stages import ROLES, breaks

GUARANTEE = ("без кода проекта, документа и ответов модели целиком; бывают короткие слова моделей, в них — слова документа, и правка автотеста; из кейсов — только строка предусловия, если её подготовка не удалась; "
             "у прогона по дефекту — начало текста падения теста, в нём бывает ответ приложения; "
             "есть пути тестовых файлов (после разбора упавших тестов бывает файл и строка приложения), имена методов, коды "
             "и ID требований, кейсов, параметров и классов")
CLOCK_NOTE = "время по часам машины, не проверяется"
HUMAN_RESULT_NOTE = "результат запуска предоставлен человеком, пакет его не воспроизводил"
NO_QUESTIONS = "вопросов нет\n"
PAIRS_HEADING = "## Расхождения кода и требований"  # the first section of the file of questions
# the review kind → its stage prefix, the report key inside the answer and the analyst-questions title
_REVIEWS = {"cases": ("tc-reviewer:", "validation_report", "Замечания ревью", "Ревью приняло кейсы; это мелочи, кейсы код не менял."),
            "autotests": ("autotest-reviewer:", "autotest_review", "Замечания ревью автотестов",
                          "Ревью приняло автотесты; это мелочи, автотесты код не менял.")}
# the words over the notes of a set that cases went back from, instead of «Ревью приняло кейсы …»: by the group of a note — of the first review (kept), of the rework review
_KEPT_NOTES = ("Замечания ревью к кейсам, которые вошли в набор без изменений (часть кейсов ревью вернуло на доработку или убрало). "
               "Это мелочи; кейсы код не менял.")
_REWORK_NOTES = "Замечания ревью после доработки. Это мелочи; кейсы код не менял."
_KEPT_IN_REPORT = "Замечания ревью к кейсам, которые вошли в набор без изменений; текст — в questions-for-analyst.md."
_REWORK_IN_REPORT = "Замечания ревью после доработки; текст — в questions-for-analyst.md."
# the same for the automation: the first review's notes of the places the second review did not read (it reads what changed), the notes of the review of the correction
_KEPT_NOTES_AUTOTESTS = ("Замечания первого ревью автотестов к местам, которых второе ревью не читало (с тех пор они не менялись). "
                         "Это мелочи; автотесты код не менял.")
_REWORK_NOTES_AUTOTESTS = "Замечания ревью автотестов после доработки. Это мелочи; автотесты код не менял."
_KEPT_IN_REPORT_AUTOTESTS = "Замечания первого ревью автотестов к местам, которых второе ревью не читало; текст — в questions-for-analyst.md."
_REWORK_IN_REPORT_AUTOTESTS = "Замечания ревью автотестов после доработки; текст — в questions-for-analyst.md."
# what is said over a group of notes, by what was reviewed: (the first review's, the rework's) in the questions, then in the report
_GROUP_WORDS = {"cases": (_KEPT_NOTES, _REWORK_NOTES, _KEPT_IN_REPORT, _REWORK_IN_REPORT),
                "autotests": (_KEPT_NOTES_AUTOTESTS, _REWORK_NOTES_AUTOTESTS, _KEPT_IN_REPORT_AUTOTESTS, _REWORK_IN_REPORT_AUTOTESTS)}
_NOTE_SEVERITIES = ("WARNING", "INFO")
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
_ROLES = ROLES
_PART_NOTE = re.compile(r"часть \d+ — код для .+? не найден")  # the note of a marker part whose batch has no code of a requirement: no question


# --- questions for the analyst ----------------------------------------------------------------

def _one_line(text: Any) -> str:
    """A text of a file or of a model on one line: a line break in it makes no heading and no item of the list."""
    return " ".join(str(text or "").split())


def row_ranges(rows: Sequence[int]) -> str:
    """The numbers of rows as ranges — «2–12, 15–116»."""
    parts: list[list[int]] = []
    for row in sorted(rows):
        if parts and row == parts[-1][1] + 1:
            parts[-1][1] = row
        else:
            parts.append([row, row])
    return ", ".join(str(first) if first == last else f"{first}–{last}" for first, last in parts)


_DOUBT_SOURCE = re.compile(r"(\S+) \((.+):(\d+)\)")


def _merged_doubts(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The doubts of the marker with one question asked once: one requirement, one file, lines at most 3 apart and a like «что неясно»
    (difflib ratio ≥ 0.6) are one item — the text of the lower line, every line in the source.  Anything else stays as it is."""
    import difflib

    kept: list[list[Any]] = []  # [row, (requirement, file) or None, lines]
    for row in rows:
        found = None if "mark" in row else _DOUBT_SOURCE.fullmatch(str(row.get("source", "")))
        if found is None:
            kept.append([row, None, []])
            continue
        key, line = (found.group(1), found.group(2)), int(found.group(3))
        same = next((item for item in kept if item[1] == key and min(abs(line - other) for other in item[2]) <= 3
                     and difflib.SequenceMatcher(None, str(item[0]["unclear"]), str(row["unclear"])).ratio() >= 0.6), None)
        if same is None:
            kept.append([row, key, [line]])
            continue
        if line < min(same[2]):
            same[0] = row
        if line not in same[2]:  # the same line of two doubts of one requirement is one line
            same[2].append(line)
    return [{**row, "source": f"{key[0]} ({key[1]}:{', '.join(map(str, sorted(lines)))})"} if key and len(lines) > 1 else row for row, key, lines in kept]


def openspec_scope_lines(warnings: Iterable[Any]) -> list[str]:
    """The lines of the scope of a run of the change only among the marker warnings, in the order of their heads (scope, neighbours,
    incomplete, each not applied)."""
    found = [str(line) for line in warnings if str(line).startswith(SCOPE_HEADS)]
    return sorted(found, key=lambda line: next(index for index, head in enumerate(SCOPE_HEADS) if line.startswith(head)))


def scope_only(line: Any) -> bool:
    """A line that tells the scope of a change and asks nothing: no question of the analyst, in the file and in the count of the first lines of the report alike."""
    text = " ".join(str(line).split())
    return text.startswith(SCOPE_HEADS) and openspec_question(text) is None


def analyst_questions(warnings: Iterable[Any], notes: Sequence[Mapping[str, Any]] = (),
                      autotest_notes: Sequence[Mapping[str, Any]] = (), imported: Mapping[str, Any] | None = None,
                      unclear: Sequence[Mapping[str, Any]] = (), generated: Sequence[Mapping[str, Any]] = (), code: Sequence[str] = (),
                      titles: Mapping[str, str] | None = None) -> str:
    """Group the four-field gap warnings (context-artifact-contract.md) by requirement; the rest goes to «Прочее».

    ``notes``/``autotest_notes`` — the WARNING/INFO findings of the accepted case/autotest review, with text.
    ``imported`` — the import summary: the document requirements without a case of the CSV, the cases outside
    the documents.  ``unclear`` — ``scope_pause.unclear_rows``: the requirements the marker asks about, no pause.
    ``generated`` — ``_generator_questions``: what the generator found the document does not say (no case was written).
    """
    gap_rows = list((imported or {}).get("gaps") or [])
    written = set((imported or {}).get("new") or [])  # the gaps the plan owns; the human left the others out on the pause
    outside = list((imported or {}).get("outside") or [])
    groups: dict[str, list[list[str]]] = {}
    loose: list[str] = []
    pairs: list[Mapping[str, Any]] = []  # the disagreements of the code and the document in the form of a pair (marker_notes)
    asked = {row["warning"] for row in unclear if "warning" in row}  # the questions of the marker have their own section
    changed: list[str] = []  # a run of the change only: what did not apply, and an ADDED beside it (texts of 25.11)
    from tools.case_projections import escape_inline  # the words of the document and of the marking go into the file as plain text
    from tools.pause_text import one_line  # it takes the documents of the run through the journal: up the layers only inside a function

    def said_of(value: Any) -> str:  # a word of the document or of the marking as it stands in the file: one visible line, under the rule of the secrets, no markup
        return escape_inline(shown_words(one_line(value)))

    for warning in warnings:
        text = " ".join(str(warning).split())
        if (said := openspec_question(text) if warning in code else None) is not None:
            changed.append(said)
            continue
        if warning in code and text.startswith(SCOPE_HEADS):  # the scope itself is a line of the report, no question; a line of that look from elsewhere is a remark
            continue
        note = parse_note(text)
        if note["kind"] == "gap":
            groups.setdefault(note["number"], []).append([note["source"], shown_words(note["topic"]), shown_words(note["blocks"]), shown_words(note["ask"])])
        elif note["kind"] == "pair":
            pairs.append(note)
        elif text and text not in asked and not _PART_NOTE.match(text):
            loose.append(shown_words(text))
    checks = list((imported or {}).get("verdict_texts") or [])  # the cases an update of cases rewrote, made obsolete or doubts
    if not groups and not loose and not notes and not autotest_notes and not gap_rows and not outside and not checks and not unclear and not generated and not changed and not pairs:
        return NO_QUESTIONS
    lines = ["# Вопросы аналитику", ""]
    if pairs:  # the code does one thing, the document says another: both halves of one subject, apart from the cause; the first thing the analyst reads
        lines += [PAIRS_HEADING, ""]
        for note in pairs:
            lines += [f"- {', '.join(said_of(number) for number in note['numbers'])}: {said_of(note['topic'])}", f"  - По документу: {said_of(note['doc'])}", f"  - По коду: {said_of(note['code'])}",
                      *([f"  - Почему: {said_of(note['why'])}"] if note["why"] else []), *([f"  - Места: {', '.join(said_of(place) for place in note['places'])}"] if note["places"] else [])]
        lines.append("")
    if changed:
        lines += [QUESTIONS, "", *changed, ""]
    if checks:  # no question: what the update did to the old cases, for the analyst to check
        lines += ["## Проверьте: кейсы после обновления", ""]
        for row in checks:
            label = {"rewritten": "переписан", "obsolete": "устарел", "manual": "сомнение", "restored": "отклонён ревью, в выгрузку вошёл прежним (как в CSV)"}[row["group"]]
            key, was, now, reason = (_one_line(row[name]) for name in ("key", "was", "now", "reason"))  # one line each, as the notes of the review
            lines += [f"- строка {row['row']}" + (f", Key {key}" if key else "") + f" — {label}: «{was}»"
                      + ("; название прежнее, изменились шаги или ожидание" if now == was and now else f" → «{now}»" if now else (" (Key нет: Zephyr создаст дубль)" if row["group"] in ("rewritten", "restored") and not key else ""))
                      + (f"; удалено требование {_one_line(row['removed']['capability'])}/{_one_line(row['removed']['name'])}" if row["removed"] else "")
                      + (f"; {'замечание ревьюера' if row['group'] == 'restored' else 'причина'}: {reason}" if reason else "")]
        kept = [row["row"] for row in ((imported or {}).get("verdicts") or {}).get("unchanged") or []]  # the rows left as they are: numbers only, no text of a case
        lines += [f"- без изменений: {len(kept)}" + (f" — строки {row_ranges(kept)}" if kept else "") + f"; вне документов: {len(outside)}" + (" — см. раздел ниже" if outside else ""), ""]
    if gap_rows:  # a requirement of the documents no imported case checks — new cases are written for it
        lines += ["## Требования без кейса в CSV", "",
                  *(f"- {row['source_requirement_id']}: {_one_line(row['text'])} — в CSV нет кейса; "
                    + ("генератор пишет под него новый кейс — проверьте его" if _identifier(row["source_requirement_id"]) in written else "исключено из охвата — кейс не пишется")
                    for row in gap_rows), ""]
    if outside:
        lines += ["## Кейсы CSV вне документов", "",
                  *(f"- строка {row} — кейс не проверяет ни одно требование документов; оставить его?" for row in outside), ""]
    for requirement, items in groups.items():
        lines += [f"## {requirement}", ""]
        for source, missing, blocked, question in items:
            lines += [f"- Требование и источник: {source}", f"  - Не хватает: {missing}",
                      f"  - Блокирует: {blocked}", f"  - Вопрос: {question}"]
        lines.append("")
    if unclear:  # the document's own unclear places and the doubts of the marker: a question each, the run does not stop
        lines += ["## Неясности в требованиях", ""]
        for row in _merged_doubts(unclear):
            lines += ([f"- {row['source_requirement_id']}: {doubt_said(row)}: {shown_words(_one_line(row['text']))}", "  - Вопрос: какое поведение требуется?" + (" Кейс на это требование не написан." if row.get("no_case") else "")]
                      if "mark" in row else [f"- Требование и источник: {row['source']}", f"  - Что неясно: {shown_words(row['unclear'])}", f"  - Вопрос: {shown_words(row['question'])}"])
        lines.append("")
    if generated:
        lines += ["## Вопросы генератора", "", *(f"- {', '.join(row['requirement_ids'])}: {_one_line(row['question'])}" for row in generated), ""]
    if loose:
        lines += ["## Прочее", "", *(f"- {text}" for text in loose), ""]
    for kind, rows in (("cases", notes), ("autotests", autotest_notes)):
        if rows:
            lines += [f"## {_REVIEWS[kind][2]}", ""]
            for words, group in _note_groups(rows, *_GROUP_WORDS[kind][:2], _REVIEWS[kind][3]):  # the first review's notes, the rework's, the whole set's: each its words
                lines += [words, "", *(f"- {_cases_named(row['related_ids'], titles or {}) or '—'}{' (к сведению)' if row['severity'] == 'INFO' else ''}: {' '.join(str(row['message']).split())}" for row in group), ""]
    return "\n".join(lines)


def _cases_named(ids: Sequence[str], titles: Mapping[str, str]) -> str:
    """The ids of a note with the titles of its cases, up to three (the CSV has no numbers); the questions of the analyst alone — the report carries no text of a case."""
    short = sum(1 for item in ids if item in titles) <= 3
    return ", ".join(f"{item} «{_one_line(titles[item])}»" if short and item in titles else item for item in ids)


def _note_groups(rows: Sequence[Mapping[str, Any]], kept: str, rework: str, whole: str) -> list[tuple[str, list[Mapping[str, Any]]]]:
    """The rows of notes by the group each carries — the first review's (``kept``), the rework's (``rework``), the rest — with the words over each, the first review's first."""
    groups = ((kept, [row for row in rows if row.get("kept")]), (rework, [row for row in rows if row.get("rework")]),
              (whole, [row for row in rows if not row.get("kept") and not row.get("rework")]))
    return [(words, group) for words, group in groups if group]


# --- notes of the accepted review ------------------------------------------------------

def _document_ids(value: Any, found: set[str] | None = None) -> set[str]:
    """Every identifier of a canonical document: values of ``*id`` keys and items of ``*_ids`` lists."""
    found = set() if found is None else found
    if isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(item, str) and (key == "id" or str(key).endswith("_id")):
                found.add(item)
            elif isinstance(item, list) and str(key).endswith("_ids"):
                found.update(entry for entry in item if isinstance(entry, str))
            _document_ids(item, found)
    elif isinstance(value, list):
        for item in value:
            _document_ids(item, found)
    return found


def _automation_answer(root: Path, attempt_id: str, stage: str, before: int, state: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The automation answer an autotest review read: the newest one of its revision (*stage*, ``tc-to-autotest:rN``) before the review; None where there is none or it cannot be read."""
    from tools.model_inputs import read_model_stage_artifact  # the owner of the reader

    answers = [row for row in state["events"] if row.get("attempt_id") == attempt_id and row["seq"] < before
               and row["event_type"] == "MODEL_RESPONSE_RECEIVED" and row.get("stage_instance_id") == stage]
    try:
        return read_model_stage_artifact(root, attempt_id, stage, str(answers[-1]["artifact_digest"]), state=state)["artifact"] if answers else None
    except (KeyError, OSError, TypeError, ValueError):
        return None


def _mentions(text: str, name: str) -> bool:
    """*name* stands in *text* whole, not inside a longer ID (FILE-2 is not in FILE-21); a doubt counts as a mention."""
    start = text.find(name)
    while start != -1:
        end = start + len(name)
        if (start == 0 or not (text[start - 1].isalnum() or text[start - 1] in "_.:-")) and (end == len(text) or not (text[end].isalnum() or text[end] in "_-")):
            return True
        start = text.find(name, start + 1)
    return False


def _unread_notes(rows: Sequence[Mapping[str, Any]], owners: Mapping[str, str], automation: Mapping[str, Any], plan: tuple[set[str], set[str]], known: Collection[str] = ()) -> list[Mapping[str, Any]]:
    """The WARNING/INFO notes of the first review of the automation that name places the second review did not read — *plan* is ``automation_text.unchanged_plan``: the files and the cases the
    second review read whole, the one source of that.  A place is a case (by its ID, its step, expectation, assertion or setup), a file or a symbol of the *automation* of the second revision.
    A note stays when it names a place and every place it names — in ``related_ids``, the text or the evidence, a path too — is unread; a case counts as read when its file was.  A doubt hides
    it: no place named, an ID nobody knows (neither *known* nor a place), a case the set does not hold, a place the second review read."""
    from tools import review_canaries

    read_files, read_cases = plan
    body = automation["artifacts"]
    path_of = {str(row["file_id"]): str(row["path"]) for row in body["generated_files"]}
    file_of = {str(row["symbol_id"]): str(row["file_id"]) for row in body["generated_symbols"]}
    files_of: dict[str, set[str]] = {}
    for relation in body["implementation_relations"]:
        files_of.setdefault(str(relation["case_id"]), set()).add(str(relation["file_id"]))
    cases = set(owners.values())

    def unread(row: Mapping[str, Any]) -> bool:
        related = [str(item) for item in row.get("related_ids") or []]
        text = " ".join([str(row.get("message", "")), *(str(item) for item in row.get("evidence") or [])])
        named = review_canaries.named_cases(row, owners, review_canaries.FOR_NOTE)  # an ID the set does not know comes back as itself: it is no case of the set
        files = {item for item in related if item in path_of} | {file_of[item] for item in related if item in file_of}
        files |= {file for file, path in path_of.items() if _mentions(text, file) or _mentions(text, path)} | {file_of[symbol] for symbol in file_of if _mentions(text, symbol)}
        nobody_knows = [item for item in related if item not in owners and item not in path_of and item not in file_of and item not in known]
        if nobody_knows or not (named or files) or not named <= cases:
            return False
        return not (named & read_cases) and not (files & read_files) and not any(files_of.get(case, set()) & read_files for case in named)

    return [row for row in rows if row.get("severity") in _NOTE_SEVERITIES and unread(row)]


def _first_notes_after_a_short_second_review(root: Path, attempt_id: str, state: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], publication: Mapping[str, Any] | None,
                                             document: Mapping[str, Any] | None, owners: Mapping[str, str], known: Collection[str], seqs: tuple[Any, Any]) -> tuple[list[Mapping[str, Any]], Mapping[str, Any] | None]:
    """The notes of the first review of the automation that stay, and the automation answer of the second revision read on the way (None where it was not needed).  The second review
    reads what changed (``automation_text.unchanged_plan``): a note about a place it did not read has no other speaker.  The plan is made only when the first review gave a note and there
    is a second answer; where the code cannot tell what was read (no plan, no answer of the first revision, no mode B) the second review speaks alone, as it did."""
    if document is None or publication is None or not any(row.get("severity") in _NOTE_SEVERITIES for row in rows):
        return [], None
    second = _automation_answer(root, attempt_id, "tc-to-autotest:r2", seqs[1], state)
    first = _automation_answer(root, attempt_id, "tc-to-autotest:r1", seqs[0], state)
    if second is None or first is None:
        return [], second
    try:
        (unchanged_plan,) = execution_gate.from_mode_b("automation_text", "unchanged_plan")
        plan = unchanged_plan(second, first, publication["artifact"], document)
        return ([] if plan is None else _unread_notes(rows, owners, second, plan, {*known, *_document_ids(second)})), second
    except (execution_gate.ModeBMissing, KeyError, TypeError, ValueError, AttributeError):  # a delivery without mode B; a shape the plan does not know: the second review read it all
        return [], second


def _without_controls(row: dict[str, Any], controls: Sequence[Mapping[str, Any]], owners: Mapping[str, str]) -> dict[str, Any] | None:
    """A note that names the place of a control error but also a real case (an ID of a case that holds no control error) is a true question
    to the person: it is kept, with the control cases and places cut from its IDs and its text.  None when it names no real case.  The count
    of the caught control errors is not here: a doubt about the ID there is no catch, here the note is hidden unless a real case is named."""
    control_cases = {str(item["case_id"]) for item in controls}
    places = control_cases | {str(item[key]) for item in controls for key in ("step_id", "expectation_id", "assertion_id") if item.get(key)} | {
        str(value) for item in controls for value in item.get("place_ids") or []}
    from tools import review_canaries

    if any(review_canaries.finding_hits(item, row) for item in controls):
        return None  # the count took it as a catch: the note is about the control error, a real question cannot be that too
    related = [str(value) for value in row.get("related_ids") or []]
    if not any(value in owners and owners[value] not in control_cases for value in related):
        return None
    text = str(row.get("message", ""))
    for value in sorted(places, key=len, reverse=True):
        text = re.sub(rf"(?<![\w.:-]){re.escape(value)}(?![\w-]|[.:]\w)", "другой кейс", text)
    # a doubt hides the note: the value of a control error beside the place it names, or an ID of a place the cut did not see (``EXP-…:STEP-…``)
    if any(review_canaries.note_names_place(item, row) and any(review_canaries.names_marker(str(marker), text) for marker in item.get("markers") or []) for item in controls):
        return None
    if any(value in text for value in places) or any(review_canaries.folded(value) in review_canaries.folded(text) for value in places):  # an ID of another form (capitals, a dash) that the cut did not see
        return None
    return {**row, "message": text, "related_ids": [value for value in related if value not in places and owners.get(value) not in control_cases]}


def _marked(row: Mapping[str, Any], controls: Sequence[Mapping[str, Any]]) -> bool:
    """A note to the person is dropped when it names the place of a control error by an ID (the strict rule is for refusing a case: a doubt there refuses, here it would let the text through)."""
    from tools import review_canaries  # the notes are read by the commands that show them, not by every report

    return any(review_canaries.note_names_place(item, {**row, "related_ids": [value for value in row.get("related_ids") or [] if value != item["case_id"]]}) for item in controls)


def _live_notes(rows: Sequence[Mapping[str, Any]], controls: Sequence[Mapping[str, Any]], owners: Mapping[str, str], changed: set[str], read: Collection[str] = ()) -> list[dict[str, Any]]:
    """The notes of a review that sent cases back, as the person may read them once the set is released: those the filter of the control errors and the twins leaves, that name
    no case but one of the released set (*owners*) that nobody changed after the review (*changed*) and no ID the set does not know — a note about the requirements names none.
    A doubt hides the note: ``named_cases`` gives an unknown ID back as itself, and it is no case of the set.  *read*: the cases the review named, the removed ones among them: a
    bare number beside a list of cases is one of them or no ID."""
    from tools import review_canaries  # as in _marked

    released = set(owners.values()) - set(changed)
    found = [_without_controls(row, controls, owners) if _marked(row, controls) else row for row in rows if row.get("severity") in _NOTE_SEVERITIES]
    return [row for row in found if row is not None and review_canaries.named_cases(row, owners, review_canaries.FOR_NOTE, read) <= released]


def _changed_cases(root: Path, attempt_id: str, effective: Mapping[str, Any], state: Mapping[str, Any]) -> set[str]:
    """The cases of the released set that are no longer as the first review read them: after a rework (r3) those the answer of the rework wrote — r3 is r2 and exactly its cases.
    r1 is the candidate and r2 keeps its cases byte for byte (``check_subtraction``): nothing is read for them (the candidate is never assembled for this).  An answer that
    cannot be read leaves no case unchanged — a doubt hides the notes."""
    if not isinstance(effective.get("revision"), int) or effective["revision"] < 3:
        return set()
    from tools.model_inputs import read_model_stage_artifact  # the owner of the reader
    from tools.revision_selection import REWORK_STAGE  # the stage of the generator's rework

    digest = next((str(row["artifact_digest"]) for row in state["events"] if row.get("attempt_id") == attempt_id and row["event_type"] == "MODEL_RESPONSE_RECEIVED"
                   and row.get("stage_instance_id") == REWORK_STAGE), None)
    try:
        if digest is None:
            raise KeyError(REWORK_STAGE)  # the journal has no answer of the rework: no case is known to be unchanged
        return {str(case["case_id"]) for case in read_model_stage_artifact(root, attempt_id, REWORK_STAGE, digest, state=state)["artifact"]["test_cases"]}
    except (KeyError, OSError, TypeError, ValueError):
        return {str(case["case_id"]) for case in effective["test_cases"]}


FIRST_REVIEW = "tc-reviewer:canonical"
FIRST_AUTOTEST_REVIEW = "autotest-reviewer:r1"


def review_notes(run_root: Path, attempt_id: str, review: str = "cases") -> dict[str, Any]:
    """The WARNING/INFO findings of the review that selected the set (``cases`` or the newest ``autotests``), those of a control error
    (``canary_finding``) or of a twin excepted; the word of the verdict does not decide, a blocking finding of a real case silences them.  Only reads the journal.

    A first review that sent cases back (a real blocking finding) keeps its notes beside the rework's: a note lives while the cases it names stand in the released set as the
    review read them (``_live_notes``); the review of the rework is read as before, its own blocking finding silences its own notes only.

    ``items`` may leave the workplace: a code only when it is an identifier, related IDs only those of the effective
    document, and for the autotest review also of the reviewed automation (the others are counted).  ``texts`` keep the model text for the analyst questions only.  ``path`` is the
    journal-bound reviewer answer (the last one that gave a note), ``paths`` the answers of both reviews when both did.  A row carries its group: ``kept`` — a note of the first review of a
    set that cases went back from, of the cases kept as they were read; ``rework`` — a note of the review of the rework; none — the review accepted the set whole.  The code never changes
    a case or recomputes the verdict.
    """
    from tools import pilot_state as pilot, review_canaries
    from tools.model_inputs import read_model_stage_artifact  # the owner of the reader: the facade is not reached for more often (test_pilot_state_refs)
    from tools.revision_selection import case_owners, disputes  # who owns a case and what the reviewer disputes: asked by this block alone

    root = Path(run_root)
    empty: dict[str, Any] = {"count": 0, "path": None, "items": [], "texts": []}
    prefix, key = _REVIEWS[review][:2]
    state = pilot.derive_state(root)
    responses = [row for row in state["events"] if row.get("attempt_id") == attempt_id
                 and row["event_type"] == "MODEL_RESPONSE_RECEIVED" and str(row.get("stage_instance_id")).startswith(prefix) and not str(row.get("stage_instance_id")).endswith(":repair")]  # the repair is no review of the set
    if not responses:
        return empty
    stage = str(responses[-1]["stage_instance_id"])
    first_stage = FIRST_REVIEW if review == "cases" else FIRST_AUTOTEST_REVIEW
    first = next((row for row in responses if row["stage_instance_id"] == first_stage), None) if stage != first_stage else None  # the last review speaks, the first beside it
    try:
        publication = read_model_stage_artifact(root, attempt_id, stage, str(responses[-1]["artifact_digest"]), state=state)
        rows = publication["artifact"]["artifacts"][key].get("findings") or []
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return empty
    first_publication, first_rows = None, rows
    if first is not None:
        try:
            first_publication = read_model_stage_artifact(root, attempt_id, first_stage, str(first["artifact_digest"]), state=state)
            first_rows = first_publication["artifact"]["artifacts"][key].get("findings") or []
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            first_publication, first_rows = None, []  # the notes of the rework review do not depend on the first answer
    if not any(row.get("severity") in _NOTE_SEVERITIES for row in [*rows, *first_rows]):
        return empty  # nothing to tell: nothing is read
    try:
        canaries = (review_canaries.verify(root, attempt_id) or []) if review == "cases" and (stage == FIRST_REVIEW or first is not None) else []  # only the review that saw them: the rework review has none, nor has the review of the automation
    except (AttributeError, KeyError, OSError, TypeError, ValueError):  # CanaryMismatch too: the control errors unknown, nothing is told of the review that saw them
        if first is None:
            return empty
        canaries, first_publication, first_rows = [], None, []
    try:
        effective = pilot.read_effective_canonical(root, attempt_id)["document"]
        known, owners = _document_ids(effective), case_owners(effective)
    except (KeyError, OSError, TypeError, ValueError):
        effective, known, owners = None, set(), {}  # no effective document yet: no ID is confirmed, all are counted as dropped
    controls = list(canaries)  # the twins too: a note on the place of a harmless rewording is no question about the case
    read = {str(item) for row in first_rows for item in row.get("related_ids") or [] if str(item).startswith("TC-")}  # the cases the review named: the removed ones among them
    disputed = [] if effective is None else disputes(effective, {"findings": rows})  # a dispute with a question of the generator sends no case back and silences no note
    shown: list[tuple[Mapping[str, Any], str | None]] = []  # a note and its group: the first review's notes of a set that cases went back from, the rework review's, or none
    automation = None  # the answer of the automation the last review of it read, once read: the second review's plan and the IDs of the notes
    if first is not None:
        if review == "cases":
            before = [] if effective is None or not first_rows else _live_notes(first_rows, controls, owners, _changed_cases(root, attempt_id, effective, state), read)
        else:  # the second review of the automation reads what changed: of the places it did not read the first review speaks
            before, automation = _first_notes_after_a_short_second_review(root, attempt_id, state, first_rows, first_publication, effective, owners, known, (first["seq"], responses[-1]["seq"]))
        after = [] if any(row.get("severity") == "BLOCKING" and row not in disputed for row in rows) else [row for row in rows if row.get("severity") in _NOTE_SEVERITIES]  # a blocking finding of the rework silences its own notes
        shown = [*((row, "kept") for row in before), *((row, "rework") for row in after)]
        sources = [first_publication if before else None, publication if after else None]
    else:
        own = _own_by_canaries(canaries, rows, owners)
        if any(row.get("severity") == "BLOCKING" and not own[id(row)] and row not in disputed for row in rows):
            if review != "cases" or effective is None:
                return empty  # the review sent real cases back: the set is not accepted as it stands
            shown = [(row, "kept") for row in _live_notes(rows, controls, owners, _changed_cases(root, attempt_id, effective, state), read)]  # a partial set: the cases kept as they were read
        else:
            found = [row if not _marked(row, controls) else _without_controls(row, controls, owners) for row in rows if row.get("severity") in _NOTE_SEVERITIES]
            shown = [(row, None) for row in found if row is not None]  # a note that names no real case but a control error is left out
        sources = [publication]
    if not shown:
        return empty
    if review == "autotests":
        automation = automation or _automation_answer(root, attempt_id, stage.replace("autotest-reviewer:", "tc-to-autotest:"), responses[-1]["seq"], state)
        known |= _document_ids(automation) if automation is not None else set()
    items, texts = [], []
    for row, group in shown:
        related = [str(value) for value in row.get("related_ids") or []]
        kept_ids = [value for value in related if value in known]
        code = row.get("code") if isinstance(row.get("code"), str) and _SAFE_CODE.fullmatch(row["code"]) else None
        mark = {group: True} if group else {}
        items.append({"severity": row["severity"], "code": code, "related_ids": kept_ids, "dropped_ids": len(related) - len(kept_ids), **mark})
        texts.append({"severity": row["severity"], "code": code or "—", "related_ids": kept_ids or ["—"], "message": row.get("message", ""), **mark})
    paths = [str(root / source["path"]) for source in sources if source is not None]
    return {"count": len(items), "path": paths[-1], "items": items, "texts": texts, **({"paths": paths} if len(paths) > 1 else {})}


# --- model calls --------------------------------------------------------------------------------

def _time(value: Any) -> datetime | None:
    try:
        return parse_z(str(value)) if value else None
    except ValueError:
        return None


def test_level(project: Path, root: Path, attempt: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The level of the autotests of the attempt's module (``in-process`` or ``stand``) and where it comes from — ``declared`` by
    ``test.level`` of ``.skillsrc``, ``derived`` by the old rule.  The source is the journal, not a file of the run folder: the module is
    ``attempt.module`` and the live ``.skillsrc`` counts only while its bytes are those of the attempt's journal-bound baseline
    (``pilot_state.frozen_skillsrc_matches``, the path ``step_size.run_limits`` takes); otherwise ``unconfirmed``, the value not said.
    None when the delivery has no execution, the run no attempt, or the module no test block."""
    from tools import pilot_state as pilot

    if not execution_gate.execution_available() or attempt is None:  # the cases-only delivery runs no autotests: nothing to say of their level
        return None
    from tools.skillsrc_manifest import SkillsrcError, load_skillsrc, module_test_level, normalize_skillsrc

    if pilot.frozen_skillsrc_matches(project, root, attempt) is not True:
        return {"value": None, "source": "unconfirmed", "module": None}
    try:
        modules = normalize_skillsrc(load_skillsrc(Path(project) / ".skillsrc"))["modules"]
    except (OSError, SkillsrcError, ValueError, KeyError, TypeError):
        return {"value": None, "source": "unconfirmed", "module": None}
    module = next((item for item in modules if item.get("root") == attempt.get("module")), None)
    found = None if module is None else module_test_level(module)
    return None if found is None else {"value": found[0], "source": found[1], "module": module.get("id"), **({"service_url_env": env} if (env := module.get("service_url_env")) else {})}


def _test_level_line(level: Mapping[str, Any]) -> str:
    if level["source"] == "unconfirmed":
        return "Уровень автотестов: не подтверждён — .skillsrc изменён после scan (или не читается), уровень не назван"
    if level["source"] == "declared":
        return f"Уровень автотестов: {level['value']} (задан в .skillsrc)"
    return f"Уровень автотестов: {level['value']} (выведен из paths.context, а не задан; укажите test.level: {level['value']} в .skillsrc)"


def _seconds(start: Any, end: Any) -> float | None:
    first, last = _time(start), _time(end)
    return round((last - first).total_seconds(), 3) if first and last else None


STEP_TIME_NOTE = ("время шага модели — от предыдущего события журнала до ответа: агент пишет MODEL_REQUESTED "
                  "уже с готовым ответом, поэтому «запрос → ответ» в журнале не показывает работу")


def model_calls(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row per ``MODEL_REQUESTED``: the step time (from the previous journal event to the response) and attempts."""
    rows = []
    ordered = sorted(events, key=lambda event: event["seq"])
    for request in (event for event in ordered if event.get("event_type") == "MODEL_REQUESTED"):
        previous = next((event for event in reversed(ordered) if event["seq"] < request["seq"]), None)
        response = next((
            event for event in events
            if event.get("event_type") == "MODEL_RESPONSE_RECEIVED" and event["seq"] > request["seq"]
            and event.get("attempt_id") == request.get("attempt_id") and event.get("stage_instance_id") == request.get("stage_instance_id")
        ), None)
        rows.append({
            "stage": request.get("stage_instance_id"), "attempt_id": request.get("attempt_id"),
            "requested_at": request.get("observed_at"), "received_at": response.get("observed_at") if response else None,
            "step_sec": _seconds((previous or request).get("observed_at"), response.get("observed_at")) if response else None,
            "journal_request_to_response_sec": _seconds(request.get("observed_at"), response.get("observed_at")) if response else None,
            "transport_attempts": response.get("transport_attempts") if response else None,
            "request_digest": request.get("artifact_digest"),
            "response_digest": response.get("artifact_digest") if response else None,
        })
    return rows


def _answer_bytes(root: Path, call: Mapping[str, Any]) -> int | None:
    """The stored answer behind ``response_digest`` — its journal slot, not a search."""
    digest = str(call.get("response_digest") or "")
    path = root / "model-stage-artifacts" / str(call.get("attempt_id")) / (digest.removeprefix("sha256:") + ".json")
    return path.stat().st_size if digest.startswith("sha256:") and path.is_file() else None


def _left_source(root: Path, reuse: Mapping[str, Any]) -> bool:
    """Whether the run a call was repeated from was left before the review of its cases — its journal says; one that does not read says nothing."""
    from tools.output_guard import run_name  # the id of another run, judged by its text before a path is built from it
    from tools.run_journal import derive_state, is_left  # the journal of that run, read only where a call was repeated

    try:
        return is_left(derive_state(root.parent / run_name(reuse.get("run_id")))["events"], str(reuse.get("attempt_id")))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _size(project: Path, root: Path, call: dict[str, Any], raw_sizes: Mapping[str, int] | None = None, *,
          state: Any = None, journals: dict[str, Any] | None = None, limits: Mapping[str, Any] | None = None) -> None:
    from tools import pilot_state as pilot
    from tools.step_size import TOKENS_PER_BYTE, input_size, output_warning, role_files, stage_inputs, step_budget, step_modes, with_test_env

    inputs: list[str] = []
    by_code = False
    reuse = None
    call["model_id"] = None
    try:
        request = pilot.read_model_request(root, str(call["attempt_id"]), str(call["stage"]), str(call["request_digest"]))
        call["model_id"] = _identifier(request.get("model_id"))  # the label the agent gave with --model-id: an identifier or none; free text never goes into the report
        inputs = list(request.get("input_digests") or [])
        # a controller step (the merge of the marker parts) is code, not a model call.
        by_code = str(request.get("model_id") or "").startswith("controller:")
        reuse = request.get("reuse")  # the answer of an earlier run, reused — no model call either
    except (KeyError, OSError, TypeError, ValueError):
        pass
    # the same files and bytes as the list of reading of prepare — from the journal, the map of existing tests measured, not written
    try:
        found = with_test_env(root, stage_inputs(root, str(call["stage"]), attempt_id=str(call["attempt_id"]), write_views=False, state=state, journals=journals), write=False, state=state)
        resolved, unresolved = input_size(found), len(found["unresolved"])
    except (KeyError, OSError, TypeError, ValueError):
        found, resolved, unresolved = None, 0, len(inputs)
    basis = None
    if str(call["stage"]).startswith(("tc-reviewer:", "tc-to-autotest:")) and inputs:
        # the view of the document when it is built, else the canonical JSON
        basis = "вид" if found and any(row.get("basis") in ("вид", "вид кейсов") for row in found["files"]) else "канон"
    call["input_basis"] = basis
    call["composition"] = _composition(found, project, root) if found else None
    # the answer bytes are the journal-bound response artifact behind its digest
    answer = _answer_bytes(root, call)
    # the raw answer bytes when the command measured them, else the stored compact JSON
    raw = (raw_sizes or {}).get(str(call.get("response_digest") or ""))
    # the raw size is the agent's measurement (a file nothing in the journal binds): printed as such, never the ground of a warning —
    # STEP_OUTPUT_LARGE is judged by the stored answer, whose bytes the journal seals
    call["output_raw_bytes"] = raw
    call["output_tokens_est"] = None if (raw or answer) is None else round((raw or answer) * TOKENS_PER_BYTE)  # what the model wrote, as the input is counted
    call["output_basis"] = None if answer is None else "compact"
    call.update(output_bytes=answer, output_large=None if answer is None or by_code else output_warning(project, answer, limits) is not None)
    role = str(call["stage"]).split(":", 1)[0]
    try:
        role_bytes = sum(path.stat().st_size for path in role_files(role, step_modes(root, str(call["stage"]), call.get("attempt_id")))) if role in _ROLES else 0  # the inserts prepare gave
    except ValueError:
        role_bytes = 0
    total = resolved + role_bytes
    budget = step_budget(project, limits)
    call.update(input_bytes=resolved, role_bytes=role_bytes, unresolved_inputs=unresolved, size_complete=unresolved == 0,
                by="code" if by_code else "reuse" if isinstance(reuse, Mapping) else "model")
    if isinstance(reuse, Mapping):  # nothing was sent to a model; the input it would have read is the saving
        call.update(reused_from=reuse.get("run_id"), saved_bytes=resolved + role_bytes, output_large=None, **({"reused_left": True} if _left_source(root, reuse) else {}))
    if by_code or isinstance(reuse, Mapping):  # code reads no prompt: no token estimate and no comparison with the step budget of a model
        call.update(role_bytes=0, tokens_est=None, budget_bytes=None, fits=None)
    else:
        call.update(tokens_est=round(total * TOKENS_PER_BYTE), budget_bytes=budget, fits=total <= budget)


_CHECK_KINDS = (CHECK_ANSWER_KIND, CHECK_SECOND_KIND)


def _check_calls(project: Path, root: Path, events: Sequence[Mapping[str, Any]], limits: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The rows of the steps of a check the model answered with no request in the journal: the bytes it read as ``prepare`` measured them, its answer as it lies in the slot, the time from the event before."""
    from tools.step_size import TOKENS_PER_BYTE, output_warning, recorded_step  # the heavy module is loaded when a report is made

    ordered, rows = sorted(events, key=lambda event: event["seq"]), []
    for before, event in zip(ordered, ordered[1:]):
        if event.get("event_type") != "ARTIFACT_PUBLISHED" or event.get("kind") not in _CHECK_KINDS:
            continue
        stage = check_run.SECOND_STEP if event["kind"] == CHECK_SECOND_KIND else "check:change" if check_run.shape_of(root) == "change" else check_run.STEP
        read = recorded_step(root, stage) or {}
        slot = root / "incoming" / (stage.replace(":", "-") + ".json")
        answer = slot.stat().st_size if slot.is_file() else None
        rows.append({"stage": stage, "attempt_id": event.get("attempt_id"), "requested_at": None, "received_at": event.get("observed_at"),
                     "step_sec": _seconds(before.get("observed_at"), event.get("observed_at")), "journal_request_to_response_sec": None, "transport_attempts": None,
                     "request_digest": None, "response_digest": None, "model_id": None, "by": "model", "input_basis": None, "composition": None,
                     "input_bytes": read.get("bytes", 0), "role_bytes": 0, "unresolved_inputs": 0, "size_complete": bool(read), "tokens_est": round(read.get("bytes", 0) * TOKENS_PER_BYTE),
                     "budget_bytes": read.get("budget_bytes"), "fits": read.get("fits"), "output_bytes": answer, "output_raw_bytes": None, "output_basis": None,
                     "output_tokens_est": None if answer is None else round(answer * TOKENS_PER_BYTE), "output_large": None if answer is None else output_warning(project, answer, limits) is not None})
    return rows


_STEP_KEYS = ("step", "bytes", "input_bytes", "role_bytes", "role", "files", "tokens_est", "budget_bytes", "fits", "warning", "at")


def step_sizes(root: Path) -> list[dict[str, Any]]:
    """The ``tools.step_size --run`` measurements in order; an unreadable line is skipped, not fatal."""
    from tools import json_cli, step_size

    rows = []
    for value in json_cli.jsonl_rows(Path(root) / step_size.RECORD):
        if isinstance(value, Mapping) and isinstance(value.get("step"), str):
            rows.append({key: _STEP_FILTERS.get(key, _count)(value.get(key)) for key in (*_STEP_KEYS, *({"own_bytes"} & value.keys()))})  # the file is the agent's: no text of its own is copied
    return rows


_KINDS = ("documents", "code", "markup", "plan_header", "map", "other")
_RUN_PLAN_RECEIPTS = (".generator-header.json", ".batch-plan.json")  # the ends of the names of the two plan receipts of a run


def _composition(found: Mapping[str, Any], project: Path, root: Path) -> dict[str, int]:
    """The bytes ``stage_inputs`` found, by kind — requirement documents, project code, the answers of the marker, plan and
    header, the map of existing tests, the rest (each file is counted once, as ``input_size`` does)."""
    from tools.step_size import CHANGE_DIFF_VIEW, _requirement_files

    try:
        documents = {str(path.resolve()) for path in _requirement_files(project, root)}
    except (KeyError, OSError, TypeError, ValueError):
        documents = set()
    run = root.resolve()
    sums = dict.fromkeys(_KINDS, 0)
    for path, row in {row["path"]: row for row in found["files"]}.items():
        target = Path(path).resolve()
        size = int(row["bytes"])
        if row.get("basis") == "карта":
            kind = "map"
        elif row.get("basis") == "plan-view-v1":
            kind = "plan_header"
        elif row.get("basis") in ("requirements-view-v1", CHANGE_DIFF_VIEW):  # what a part of the marker reads of the requirements answer; the MODIFIED of a change only
            kind = "markup"
        elif str(target) in documents:
            kind = "documents"
        elif not target.is_relative_to(run):
            kind = "code"
        elif target.relative_to(run).parts[0] == "model-stage-artifacts":
            kind = "markup" if _stage_of(target) == "context-marker" else "other"
        elif target.relative_to(run).parts[0] == "receipts" and target.name.endswith(_RUN_PLAN_RECEIPTS):
            kind = "plan_header"
        else:
            kind = "other"
        sums[kind] += size
    sums["other"] += sum(int(row["bytes"]) for row in found["bindings"])
    return sums


def _stage_of(path: Path) -> Any:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value.get("stage") if isinstance(value, Mapping) else None


def input_composition(calls: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """«Состав входа по видам»: one row per model call, the role bytes next to the kinds of the input."""
    return [{"stage": call["stage"], **call["composition"], "role": call.get("role_bytes") or 0}
            for call in calls if call.get("by") == "model" and call.get("composition")]


def _find(events: Sequence[Mapping[str, Any]], kind: str, prefix: str | None = None, *, last: bool = False) -> Mapping[str, Any] | None:
    found = [event for event in events if event.get("event_type") == kind
             and (prefix is None or str(event.get("stage_instance_id") or "").startswith(prefix))]
    return (found[-1] if last else found[0]) if found else None


def phases(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """«Фазы по времени»: the boundaries are journal events, as the report template names them; a phase whose
    boundary is not in the journal yet has ``sec: None`` — never guessed."""
    return [{"phase": name, "from": start.get("event_type") if start else None, "to": end.get("event_type") if end else None,
             "batch": batch, "sec": _seconds(start.get("observed_at"), end.get("observed_at")) if start and end else None} for name, start, end, batch in _phase_spans(events)]


def _phase_spans(events: Sequence[Mapping[str, Any]]) -> list[tuple[str, Mapping[str, Any] | None, Mapping[str, Any] | None, str | None]]:
    """``(phase, its first event, its last event, batch)`` of the phases, in the order the report lists them."""
    ordered = sorted(events, key=lambda event: event["seq"])
    marker_response = _find(ordered, "MODEL_RESPONSE_RECEIVED", "context-marker:baseline", last=True)
    first_generator = _find(ordered, "MODEL_REQUESTED", "tc-generator:")
    plan_read = next((event for event in reversed(ordered) if event["event_type"] == "ARTIFACT_PUBLISHED"
                      and first_generator is not None and event["seq"] < first_generator["seq"]), None)
    review_request = _find(ordered, "REVIEW_REQUESTED", "tc-reviewer:")
    review_response = _find(ordered, "MODEL_RESPONSE_RECEIVED", "tc-reviewer:", last=True)
    autotest_response = next((event for event in reversed(ordered) if event["event_type"] == "MODEL_RESPONSE_RECEIVED"
                              and str(event.get("stage_instance_id") or "").startswith("autotest-reviewer:") and not str(event.get("stage_instance_id")).endswith(":repair")), None)  # the repair is a phase after the result
    last_candidate = _find(ordered, "CANDIDATE_PUBLISHED", "tc-generator:BATCH-", last=True)
    rows: list[tuple[str, Mapping[str, Any] | None, Mapping[str, Any] | None, str | None]] = []

    def phase(name: str, start: Mapping[str, Any] | None, end: Mapping[str, Any] | None, batch: str | None = None) -> None:
        rows.append((name, start, end, batch))

    phase("подготовка", ordered[0] if ordered else None, _find(ordered, "CONTEXT_SELECTED"))
    phase("разметка", _find(ordered, "MODEL_REQUESTED", "context-marker:"), marker_response)
    phase("план и заголовок", marker_response, plan_read)
    for request in (event for event in ordered if event["event_type"] == "MODEL_REQUESTED"
                    and str(event.get("stage_instance_id") or "").startswith("tc-generator:")):
        published = next((event for event in ordered if event["event_type"] == "CANDIDATE_PUBLISHED"
                          and event.get("stage_instance_id") == request.get("stage_instance_id") and event["seq"] > request["seq"]), None)
        phase("генерация", request, published, str(request.get("batch_id") or request.get("stage_instance_id")))
    phase("сборка и пакет ревью", last_candidate, review_request)
    phase("ревью", review_request, review_response)
    if autotest_response:  # the cases review is over: the generator and the review of the autotests are a phase of their own, not the closing
        phase("автотесты", review_response, autotest_response)
    for before, event in zip(ordered, ordered[1:]):  # a step of a check asks no request: from the event before to its answer
        if event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("kind") in _CHECK_KINDS:
            phase("проверка", before, event)
    phase("закрытие", autotest_response or review_response, _find(ordered, "ATTEMPT_TERMINAL", last=True))
    return rows


_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")


_BY_NOTE = {"code": " (кодом)", "reuse": " (из прошлого прогона)"}  # a row of the table of calls the model did not make


def _os_name() -> str:
    """``Windows 11`` where ``platform.release()`` says «10» (it does on Windows 11 too): the build 22000 and over is 11."""
    release = platform.release()
    return f"{platform.system()} {'11' if platform.system() == 'Windows' and release == '10' and sys.getwindowsversion().build >= 22000 else release}"  # type: ignore[attr-defined]


def _identifier(value: Any) -> str | None:
    """A command, code, stage or batch name; anything else (a path, a message) is dropped — the report never copies text."""
    return value if isinstance(value, str) and _IDENTIFIER.fullmatch(value) else None


def _plain_path(value: Any) -> str | None:
    """The path of a file of the project as the inventory has it; one with a control character (a line break in a file name) is dropped."""
    return value if isinstance(value, str) and re.fullmatch(r"[^\x00-\x1f\x7f-\x9f]+", value) else None


def _count(value: Any) -> int | None:
    return value if type(value) is int else None


_STEP_FILTERS = {"step": _identifier, "role": _identifier, "warning": _identifier, "fits": lambda value: value if type(value) is bool else None,
                 "at": lambda value: value if isinstance(value, str) and _time(value) else None}

REFUSALS_BASIS = "по журналу (событие COMMAND_REFUSED); подробности строки — из refusals.jsonl, сверенной с журналом по digest"  # the journal counts, the file only gives the detail


def refusals(root: Path, events: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any] | None:
    """«Отказы»: the refusals are COUNTED BY THE JOURNAL — one ``COMMAND_REFUSED`` event per refusal, its digest the sha256 of the line
    ``<run>/refusals.jsonl`` got (``{at, command, code, stage, batch[, codes]}``, written by ``tools.api``).  The line gives the detail (command,
    code, stage, batch, the codes of the rows) of the event it is bound to; an event whose line is gone or changed is counted all the same and its
    detail is ``details_lost``; a line no event confirms is not counted and is named in ``mismatch`` (the agent can edit the file, not the journal).
    ``row_codes`` (R&D-29): per code of a diagnostic row, the refusal lines that carry it (a line names a code once), not the rows.  ``None`` when the run has no event, no file and no step measurements of v0.2 (no way to tell a clean run from one before v0.2)."""
    import hashlib

    if events is None:
        from tools import pilot_state

        events = pilot_state.derive_state(Path(root))["events"]
    confirmed = [event.get("artifact_digest") for event in events if event.get("event_type") == "COMMAND_REFUSED"]
    from tools.json_cli import jsonl_lines
    from tools.refusal_log import dry_run_refusals  # read when a report is made
    raw_lines, dry = jsonl_lines(Path(root) / "refusals.jsonl"), dry_run_refusals(Path(root))  # the checks of --dry-run: counted apart, by their own file
    if raw_lines is None:
        # The file is created by the first refusal, so a clean run of v0.2 has none.  What only v0.2 writes is ``step-sizes.jsonl`` (it measures
        # every step it sends to the model): with it the run is v0.2 and had no refusal; without it there is no way to tell, and the report says so.
        from tools.step_size import RECORD

        if not confirmed and not dry and not (Path(root) / RECORD).is_file():
            return None
        raw_lines = []
    by_digest: dict[str, list[bytes]] = {}
    for line in raw_lines:
        by_digest.setdefault("sha256:" + hashlib.sha256(line).hexdigest(), []).append(line)
    rows: list[Mapping[str, Any]] = []
    details_lost = 0
    for digest in confirmed:
        found = by_digest.get(digest) or []
        value = None
        if found:
            try:
                value = json.loads(found.pop(0))
            except ValueError:
                value = None
        if isinstance(value, Mapping):
            rows.append(value)
        else:
            details_lost += 1
    without_event = sum(len(rest) for rest in by_digest.values())
    times = sorted(str(row["at"]) for row in rows if isinstance(row.get("at"), str))
    summary: dict[str, Any] = {"total": len(confirmed), "first_at": times[0] if times else None, "last_at": times[-1] if times else None,
                               "basis": REFUSALS_BASIS, "details_lost": details_lost,
                               "mismatch": {"lines_without_event": without_event, "events_without_line": details_lost} if without_event or details_lost else None}
    for key, name in (("command", "by_command"), ("code", "by_code"), ("stage", "by_stage"), ("batch", "by_batch")):
        counts: dict[str, int] = {}
        for row in rows:
            value = _identifier(row.get(key))
            if value is not None:
                counts[value] = counts.get(value, 0) + 1
        summary[name] = dict(sorted(counts.items()))
    if found := [value for row in rows if isinstance(row.get("codes"), list) for value in row["codes"] if _identifier(value)]:  # R&D-29: the codes of the rows a bag code hides
        summary["row_codes"], summary["rows_total"] = {value: found.count(value) for value in sorted(set(found))}, sum(row["rows"] for row in rows if isinstance(row.get("rows"), int))  # lines per code, the diagnostics in all; none: no key
    pairs: dict[tuple[str, str], int] = {}
    for row in rows:
        pair = (_identifier(row.get("command")) or "?", _identifier(row.get("code")) or "?")
        pairs[pair] = pairs.get(pair, 0) + 1
    summary["by_command_code"] = [{"command": command, "code": code, "count": count} for (command, code), count in sorted(pairs.items())]
    summary.update({**({"dry_run": dry} if dry else {}), **fixes.family_counts(rows)})  # dry_run: only a run whose checks were refused has the key; by_family: with a refusal
    # a second request of a generator batch (the refusal MODEL_REQUEST_DUPLICATE of the old command, or the mark a repeated prepare leaves — no refusal) — the word of the first one is not shown again
    from tools.stage_steps import LOST_WORD_MARK

    marked = [f"tc-generator:{path.name.removeprefix(LOST_WORD_MARK + 'tc-generator-')}" for path in Path(root).glob(LOST_WORD_MARK + "tc-generator-*") if path.is_file()]
    summary["codeword_lost"] = sorted({stage for stage in [*(_identifier(row.get("stage")) for row in rows if row.get("code") == "MODEL_REQUEST_DUPLICATE"), *map(_identifier, marked)]
                                       if stage and stage.startswith("tc-generator:")})
    return summary


def remove_commands(relative: str, system: str) -> tuple[str, str | None]:
    """The command that removes the folder *relative* (a posix path from the project) for the shell of the machine, and for Windows the cmd form
    beside the PowerShell one.  PowerShell quotes with apostrophes (one inside is doubled, nothing else is special there), cmd and sh with double quotes."""
    if system == "win32":
        windows = relative.replace("/", "\\")
        quoted = windows.replace("'", "''")
        return f"Remove-Item -LiteralPath '{quoted}' -Recurse -Force", f'rmdir /s /q "{windows}"'
    return f'rm -rf "{relative}"', None


def tmp_usage(root: Path, project: Path) -> dict[str, Any] | None:
    """The size of ``<run>/tmp/`` (the agent's working files) and the command that removes it — the report removes nothing."""
    tmp = Path(root) / "tmp"
    if not tmp.is_dir():
        return None
    files = [path for path in tmp.rglob("*") if path.is_file()]
    relative = tmp.relative_to(project).as_posix()
    command, command_cmd = remove_commands(relative, sys.platform)
    usage = {"path": relative, "files": len(files), "bytes": sum(path.stat().st_size for path in files), "remove_command": command}
    if command_cmd is not None:
        usage["remove_command_cmd"] = command_cmd
    return usage


def budget_warnings(calls: Iterable[Mapping[str, Any]], sizes: Iterable[Mapping[str, Any]] = ()) -> list[str]:
    """``STEP_OVER_BUDGET`` when a model call of the journal is over the step budget; the rows of ``step-sizes.jsonl`` (``sizes``) are
    the agent's measurement — they are printed, they warn of nothing."""
    from tools.step_size import OVER_BUDGET

    del sizes
    over = any(call.get("by") == "model" and call.get("fits") is False for call in calls)
    return [OVER_BUDGET] if over else []


# a receipt on the disk that does not read (run_facts.receipts_warning); the words approved by the user on 26.11
RECEIPT_WARNINGS = {"RUN_OF_OTHER_VERSION": "прогон сделан другой версией, квитанции не прочитаны — часть итогов в отчёте может быть пустой",
                    "RECEIPTS_UNREADABLE": "квитанции прогона не прочитаны — часть итогов в отчёте может быть пустой"}
_WARNING_TEXT = {**RECEIPT_WARNINGS, "CODEWORD_LOST": "запрос генератора повторяли (prepare): слово первого запроса показывают один раз — если вывод потерян, генератор шёл без слова, и «слово не названо» у ревьюера ничего не доказывает",
                 "refusals.mismatch": "файл refusals.jsonl и журнал расходятся (строка без события или событие без строки) — число отказов взято из журнала, подробности смотри в отчёте",
                 "REVIEW_UNRELIABLE": "ревью ненадёжно: перед импортом в Zephyr просмотрите кейсы сами",
                 "REVIEW_WEAK": "ревью слабое",
                 "REVIEW_UNMEASURED": "ревью не измерено канарейками (прогон открыт до P7)",
                 "REVIEW_CANARY_MISMATCH": "карта канареек или вид ревьюера не совпадают с квитанцией журнала",
                 "STEP_OVER_BUDGET": "вход шага больше бюджета, прогон шёл дальше",
                 "STEP_OUTPUT_LARGE": "ответ модели больше порога limits.step_output_warn_bytes — только замер, деление выключено",
                 "REQUIREMENTS_FEWER_THAN_LABELS": "в документе номеров больше, чем требований в разметке — сверьте, что ни одно требование не пропущено и не склеено",
                 "CV_DATA_MISMATCH": "значения входов шага не названы в его действии и данных (подсказка ревьюеру)",
                 "CV_NO_END_TO_END": "групп требований несколько, а ни один кейс не связывает две из них — нет сквозного кейса "
                                     "(подсказка ревьюеру)",
                 "CV_CARRIED_OPERATION": "у перенесённых кейсов изменилась строка, по которой описана их операция (подсказка ревьюеру)",
                 "CV_CARRIED_COUNT": "у требований кейсов стало меньше, чем было до правки (подсказка ревьюеру)",
                 "CV_EXISTING_TEST": "кейсы повторяют тесты проекта — тот же эндпоинт и исход (справка ревьюеру, кейсы остаются)",
                 "CV_REFERENCE": "сравнение с эталонными кейсами scan --reference: пробелы, новые без пары, возможные дубли (подсказка)",
                 "SCOPE_DECISION_MISMATCH": "scope-decision.json расходится с опубликованным планом: охват взят из плана (см. «Охват после разметки»)"}


def _document_hint(hint: Callable[[Path, str, Mapping[str, Any]], Any]) -> Callable[[Path, str | None, Any], Any]:
    """The guard of a hint on the run's case document: None without an attempt or a document, and None when its inputs do not read —
    the report never stops on a hint."""
    @functools.wraps(hint)
    def guarded(root: Path, attempt_id: str | None, document: Any) -> Any:
        if not attempt_id or not isinstance(document, Mapping):
            return None
        try:
            return hint(root, attempt_id, document)
        except (KeyError, OSError, TypeError, ValueError, AttributeError):
            return None
    return guarded


@_document_hint
def existing_repeats(root: Path, attempt_id: str, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """How many cases repeat a test of the project (the map of the generator's context) — counts and IDs only;
    None when the project has no map."""
    from tools.existing_tests import repeats
    from tools.review_view import run_existing_tests

    existing = run_existing_tests(root, attempt_id)
    return {"repeating": repeats(document, existing), "cases": len(document["test_cases"])} if existing else None


@_document_hint
def existing_coverage(root: Path, attempt_id: str, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """«Покрытие существующими тестами»: the tables of the project's API contracts against its own tests (both profiles), and in a run of
    mode B the classes and endpoints the accepted cases check — names, paths, codes, counts and IDs only; None when the project has no tests
    of its own or nothing to show."""
    from tools.existing_tests import run_coverage

    return run_coverage(root, attempt_id, document)


@_document_hint
def reference(root: Path, attempt_id: str, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """``CV_REFERENCE`` of the run's case document against its reference cases — IDs and counts only."""
    from tools.pilot_state import read_reference_cases
    from tools.review_view import _reference_counts
    from tools.reference_match import reference_match

    cases = read_reference_cases(root, attempt_id)
    return None if cases is None else _reference_counts(reference_match(document, cases["cases"]))


@_document_hint
def end_to_end(root: Path, attempt_id: str, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """``CV_NO_END_TO_END`` of the run's case document — counts only, no case text."""
    from tools.review_view import end_to_end_hint, run_requirement_groups

    grouping = run_requirement_groups(root, attempt_id, document)
    return None if grouping is None else end_to_end_hint(document, *grouping)


def data_mismatch(document: Any) -> list[dict[str, Any]]:
    """The steps with ``CV_DATA_MISMATCH`` by ID and count only — the values are case data and stay out."""
    from tools.review_view import data_mismatches

    try:
        return [{key: hint[key] for key in ("case_id", "step_id", "count")} for hint in data_mismatches(document)]
    except (KeyError, TypeError, AttributeError):
        return []


# --- the report ---------------------------------------------------------------------------------

EFFECTIVE_UNREADABLE = "EFFECTIVE_CANON_UNREADABLE: эффективный канон не читается — документ кейсов в отчёт не берётся ни из какого другого источника"


def _effective_document(root: Path, attempt_id: str | None) -> tuple[Mapping[str, Any] | None, bool]:
    """``(document, unreadable)`` — the effective canonical of the attempt, read the strict way (against its events); a file that is
    there and cannot be read is ``unreadable``, not a reason to look anywhere else."""
    from tools import pilot_state as pilot

    if not attempt_id:
        return None, False
    try:  # decided by the journal, not by a file being there: an accepted verdict whose effective file is gone is a refusal here too
        effective = pilot.effective_canonical_or_reason(root, attempt_id)
    except (KeyError, OSError, TypeError, ValueError):
        return None, True
    if effective.get("effective", 1) is None:  # no verdict yet, or one that does not accept the candidate: the candidate of the journal
        return None, False
    if isinstance(effective.get("document"), Mapping):
        return effective["document"], False
    return None, True


UNUSED_TEST_DESIGN = "генератор не заполнил технику и параметры — подсказки тест-дизайна не строились"


# what a hint of the code says to a person (В14); ``TD_MORE`` is said by its own words, «и ещё N»
_HINT_WORDS = {"TD_NEGATIVE_MISSING": "нет кейса на недопустимое значение", "TD_VAGUE_EXPECTATION": "ожидаемый результат назван расплывчато",
               "TD_NEGATIVE_NO_STATE_CHECK": "после отказа не проверено, что данные не изменились", "TD_BOUNDARY_MISSING": "граничное значение не проверено",
               "TD_BOUNDARY_UNDECLARED": "в требовании есть сравнение, а границы не названы", "TD_WEAK_SUCCESS": "успех проверен только по общим признакам",
               "TD_REF_UNKNOWN": "кейс ссылается на значение, которого нет в разборе", "TD_PAIR_UNCOVERED": "пара значений не проверена", "TD_MORE": ""}


def _hint_line(counts: Mapping[str, int]) -> str:
    return "- Подсказки кода: " + ("; ".join(f"{_HINT_WORDS.get(code) or code} — {count}" for code, count in counts.items()) or "нет")


def _gap_line(gap: Mapping[str, Any], *keys: str) -> str:
    words = _HINT_WORDS.get(gap["code"], gap["code"])
    rest = " ".join(str(gap[key]) for key in keys if gap.get(key))
    return "  - " + ": ".join(part for part in (words, rest) if part)


def test_design_summary(document: Mapping[str, Any]) -> dict[str, Any]:
    """Technique counts and code hints by ID only — never case text; ``used`` false says the fields were empty."""
    from tools.design_hints import capped, design_hints, technique_counts, uses_test_design

    hints = design_hints(document)
    counts = dict(Counter(hint["code"] for hint in hints))
    return {"used": uses_test_design(document), "techniques": technique_counts(document), "hints": counts, "gaps": capped(hints)}


def render_test_design(summary: Mapping[str, Any]) -> str:
    lines = ["## Тест-дизайн", ""]
    if not summary["used"]:
        return "\n".join(lines + [f"- {UNUSED_TEST_DESIGN}"])
    lines.append("- Техники: " + ", ".join(f"{name} {count}" for name, count in summary["techniques"].items()))
    lines.append(_hint_line(summary["hints"]))
    lines += [_gap_line(gap, "requirement_id", "parameter", "detail") for gap in summary["gaps"]]
    return "\n".join(lines)


def expectation_summary(document: Mapping[str, Any]) -> dict[str, Any]:
    """Hints on vague expectations of the cases by ID only, on any document."""
    from tools.design_hints import capped, expectation_hints

    hints = [{key: hint[key] for key in ("code", "case_id", "step_id")} for hint in expectation_hints(document)]  # the detail names the model's assertions
    counts = dict(Counter(hint["code"] for hint in hints))
    return {"hints": counts, "gaps": capped(hints)}


def render_expectations(summary: Mapping[str, Any]) -> str:
    lines = ["## Ожидания кейсов", "", _hint_line(summary["hints"])]
    lines += [_gap_line(gap, "case_id", "step_id", "detail") for gap in summary["gaps"]]
    return "\n".join(lines)


def _failure_groups(rows: Sequence[Mapping[str, Any]], execution: Mapping[str, Any], automation: Any, document: Any) -> dict[str, Any]:
    """``{"failure_groups": [...]}`` of the findings, nothing without findings (they are only in mode B): the causes of the failed
    methods, the text of each one taken before its note from the execution receipt, so the literals of the test data are cut out; the
    checks of the canon (*document*) tell which labels read the code of the answer."""
    if not rows:
        return {}
    failure_texts, status_checks, setup_lines, failure_groups = execution_gate.from_mode_b("quarantine", "failure_texts", "status_checks", "setup_lines", "failure_groups")
    return {"failure_groups": failure_groups(rows, failure_texts(execution, automation), status_checks(document), setup_lines(document))}


def _failure_kinds(rows: Sequence[Mapping[str, Any]], execution: Mapping[str, Any], automation: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """``(rows, {"failure_kinds": {class: count}})``: each finding with the class and the place of its failure, and the count of each class over all failed
    methods of the receipt — only when the receipt classed every one of them (a run of an older version, a Python one: the rows as they were and nothing)."""
    failed = [row for row in execution.get("failed_methods") or [] if isinstance(row, Mapping)]
    if not failed or not all(row.get("failure_class") for row in failed):
        return [dict(row) for row in rows], {}
    (failure_places,) = execution_gate.from_mode_b("quarantine", "failure_places")
    places = failure_places(execution, automation)
    (silent,) = execution_gate.from_mode_b("quarantine", "stand_is_silent")
    counts: dict[str, int] = {}
    for row in failed:
        kind = "stand" if silent(str(row.get("failure_type") or ""), str(row.get("message") or "")) else str(row["failure_class"])  # the stand did not answer: no check, no set-up of a test is read
        counts[kind] = counts.get(kind, 0) + 1
    return [{**row, **places.get((str(row.get("file")), str(row.get("method"))), {})} for row in rows], {"failure_kinds": counts}


def _flaky(execution: Mapping[str, Any], automation: Any, root: Path) -> dict[str, Any]:
    """``{"flaky": {"count", "methods", "fix"}}`` of the tests that failed and passed on a rerun (a run with none: nothing); *fix*: the command of a new run."""
    count = len(execution.get("flaky_methods") or [])
    if not count or not execution_gate.mode_b_available():
        return {}
    from tools.model_inputs import new_run_fix  # the one phrase of the new run of this package; loaded for a run with flaky tests

    (flaky_names,) = execution_gate.from_mode_b("quarantine", "flaky_names")
    return {"flaky": {"count": count, "methods": flaky_names(execution, automation), "fix": new_run_fix(root)}}


def _repair_facts(project: Path, root: Path, attempt_id: str | None, events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """What the repair of the attempt did (mode B, ``repair_circle.report_facts``), or None where it never began."""
    from tools.run_journal import REPAIR_STAGES  # the two stages of the repair

    if not attempt_id or not any(event.get("attempt_id") == attempt_id and event.get("stage_instance_id") in REPAIR_STAGES for event in events):
        return None
    try:
        return execution_gate.from_mode_b("repair_circle", "report_facts")[0](project, root, attempt_id)
    except (KeyError, OSError, TypeError, ValueError):  # a line of the report never fails it
        return None


def _triage_facts(project: Path, root: Path, digest: str | None) -> list[str]:
    """The block of the triage of the failed tests (mode B, ``failure_triage.report_lines``); ``[]`` where there is none.  *digest*: of the execution receipt of the run."""
    if not digest or not execution_gate.mode_b_available():
        return []
    return execution_gate.from_mode_b("failure_triage", "report_lines")[0](project, root, digest)


def _defect_facts(project: Path, root: Path, manifest: Mapping[str, Any], execution: Mapping[str, Any], digest: str | None) -> list[str]:
    """What the closed run of a test from a description of a defect says of the defect (mode B, ``defect_source.report_lines``); ``[]`` for every other run."""
    if not (manifest.get("scan_request") or {}).get("defect"):
        return []
    from tools.case_projections import escape_inline  # the message of the failed test goes into the report as plain text

    return [escape_inline(line) for line in execution_gate.from_mode_b("defect_source", "report_lines")[0](project, root, execution, digest)]


REASON_CHARS = 300  # the reason of a verdict and of the second model: what the schemas and the checks of the answers hold them to
_SIDE_SAID = {"application": "виновато приложение", "test": "виноват тест", "stand": "виноват стенд", "unclear": "по требованиям не определить"}
_REST_SAID = (("check", "проверка"), ("project", "код проекта"), ("unclear", "по трассе не определить"), ("stand", "стенд не ответил"), ("other", "другого вида"))


def _model_words(text: str, limit: int) -> str:
    """Words of a model as the person is shown them in the report: ``repair_circle.one_line``, plain text in Markdown."""
    from tools.case_projections import escape_inline  # the Markdown of a word of the model, asked only where a repair was

    (one_line,) = execution_gate.from_mode_b("repair_circle", "one_line")
    return escape_inline(one_line(text, limit))


def _group_lines(found: Mapping[str, Any], found_at: str) -> list[str]:
    """A line for every group of the input of the repair: who is at fault by the repairer's word, its reason, what the second model said of it — the quotation only where that model
    agreed (the code checked that the words are in the requirements, not that they speak of this failure) — and, under them, one line of the failures the repair does not judge."""
    from tools.case_projections import escape_inline  # the Markdown of a word of the model, asked only where a repair was
    from tools.publish_test_case_bundle import plural  # the word of a number, as the other lines of the report have it

    state = found.get("state") or {}
    second = "Ревью в той же сессии (SELF)" if found.get("self") is True else "Вторая модель"  # one session is not a second opinion, and is not called one
    unheard = "ответа нет" if state.get("reviewer") == "спросили" else "не проверяла"

    def head(row: Mapping[str, Any], code: str = "") -> str:
        return f"> - {row['group']} — {row['count']} {plural(row['count'], 'тест', 'теста', 'тестов')}{code}"

    lines = []
    for verdict in found.get("verdicts") or []:
        heard = verdict.get("reviewer")
        if not heard:
            answered = unheard
        elif heard.get("agree") is True:
            answered = "согласна"
            if verdict.get("quote"):
                source = "требования" if verdict.get("of") == "requirement" else "текста кейса (у требования своего текста нет)"
                answered += f"; цитата {source}: «{_model_words(str(verdict['quote']), REASON_CHARS)}»"
        else:
            answered = f"не согласна: {_model_words(str(heard.get('reason') or ''), REASON_CHARS).rstrip(' .')}"
        reason = _model_words(str(verdict.get("reason") or ""), REASON_CHARS).rstrip(" .")
        code = f" (ответ сервера {verdict['answer_code']})" if verdict.get("answer_code") else ""
        changed = "" if verdict.get("side") == "test" or verdict.get("unchanged") else " Файл с тестами этой группы в правке изменён (тесты этой группы менять не полагалось)."
        lines.append(f"{head(verdict, code)}, кейс {escape_inline(str(verdict['case_id']))}: {_SIDE_SAID.get(verdict.get('side'), '?')}" + (f" — {reason}" if reason else "")
                     + f". {second}: {answered}.{changed}")
    for group in found.get("unjudged") or []:  # a group of the code of a test the repairer gave no verdict on: it is mended as the test's
        cases = ", ".join(group.get("cases") or [])
        lines.append(head(group) + (f", кейс {escape_inline(cases)}" if cases else "") + ": ошибка в коде самого теста — чинится без вердикта «кто прав».")
    if not lines:
        return []
    rest = [f"{words} — {found['rest'][kind]}" for kind, words in _REST_SAID if (found.get("rest") or {}).get(kind)]
    rest += [f"не вошли во вход починки — {found['omitted']}"] if found.get("omitted") else []
    return ["> Разбор упавших (слова модели, не проверка):", *lines, ">", *([f"> Остальные падения ({', '.join(rest)}) разбор не судит: {found_at}.", ">"] if rest else [])]


def _change_lines(files: Sequence[Sequence[str]], self_review: bool) -> list[str]:
    """The accepted change as a block of the quote: its fence has more backticks than any run of them in the text and every line has the mark of the quote, so nothing in it is
    read as Markdown (security V3-U6)."""
    said = "ревью в той же сессии (SELF) её приняло" if self_review else "вторая модель приняла"
    lines = [f"> Готовая правка — {said}. В проект пакет её не записал: примените сами и запустите тесты."]
    for diff in files:
        fence = "```"
        while any(fence in line for line in diff):
            fence += "`"
        lines += [">", f"> {fence}diff", *(f"> {line}" for line in diff), f"> {fence}"]
    return lines


def _repair_lines(report: Mapping[str, Any]) -> list[str]:
    """The lines of the repair in the report: what the model decided is told as its word (``_group_lines``), then what the repairer wrote for the person, the change offered and its
    review, the helpers and the files the change reaches."""
    from tools.case_projections import escape_inline  # a word of the model goes into the report as plain text

    found = report.get("repair")
    if not found:
        return []
    state = found.get("state") or {}
    listed = report.get("quarantine") or report.get("quarantine_unresolved")  # «Находки» is written from these, and the closing fills them: before it the section is not there
    found_at = ("о них — ниже, в разборе упавших тестов" if report.get("triage") else "они в «Находках»" if listed else "они появятся в «Находках» после завершения прогона")
    lines = _group_lines(found, found_at)
    warned = found.get("warnings") or []
    shown, chars = execution_gate.from_mode_b("repair_circle", "WARNINGS_SHOWN", "WARNING_CHARS")
    for text in warned[:shown]:  # what the repairer wrote for the person (a decision that is his, a doubt): the person is not told only the lines above
        lines.append(f"> Починка: замечание правщика (слова модели): {_model_words(str(text), chars)}")
    if len(warned) > shown:
        lines.append(f"> Починка: ещё замечаний правщика: {len(warned) - shown}.")
    change = found.get("shown") or {}
    if change.get("files"):  # the change the second model accepted and the text allows: printed as it stands, the person applies it
        lines += _change_lines(change["files"], found.get("self") is True)
        if found.get("language") == "python":  # no guard of Python: who alone looked at the change is said under it
            who = "проверяло только ревью в той же сессии (SELF)" if found.get("self") is True else "проверяла только вторая модель"
            lines += [">", f"> Для pytest правку {who}: перед применением убедитесь, что проверки и ожидаемые значения не тронуты."]
    elif found.get("refusal") is not None:
        second = "Ревью в той же сессии (SELF) правку не приняло" if found.get("self") is True else "Вторая модель правку не приняла"
        lines.append(f"> {second}: {_model_words(found['refusal'], REASON_CHARS).rstrip(' .')}. Правку не показываю — разберите эти тесты сами.")
    elif found.get("files"):
        review = (f"ревью: {state['verdict']}" if state.get("verdict") else {"не просили": "ревью не запрашивали", "спросили": "ревью запрошено, ответа нет"}.get(str(state.get("reviewer")), "ревью: ответ без решения"))
        lines.append(f"> Починка: правка предложена в файлах — {len(found['files'])}; в проект она не записана; {review}.")
    if change.get("why"):
        lines.append(f"> Правку не показываю: {change['why']}.")
    for row in (found.get("shared") or [])[:3]:
        lines.append(f"> Починка: изменённый помощник подготовки {escape_inline(str(row['helper']))} готовит данные и кейсам, которые чинить не просили ({escape_inline(', '.join(row['cases'][:5]))}): они его тоже получат.")
    for row in (found.get("closed") or [])[:3]:
        named = ", ".join(dict.fromkeys(row["helpers"]))
        if row.get("outside"):  # a file with no test in it: no group of it is left to the person, and the words are its own
            (words,) = execution_gate.from_mode_b("repair_circle", "OUTSIDE_WORDS")
            lines.append(f"> Починка: правщик изменил файл без тестов {escape_inline(str(row['path']))}" + (f" ({escape_inline(named)})" if named else "") + f"; в правку он не вошёл — {words}")
            continue
        (words,) = execution_gate.from_mode_b("repair_circle", "CLOSED_WORDS")
        lines.append(f"> Починка: в файле {escape_inline(str(row['path']))} правщик изменил помощника, через которого идёт проверяемый запрос ({escape_inline(named)}); "
                     f"тесты этого файла (группы {escape_inline(', '.join(row['groups']) or '—')}) в правку не вошли — {words}")
    if state.get("generator") == "спросили":
        said = f" (отклонено ответов: {state['refused']['generator']})" if (state.get("refused") or {}).get("generator") else ""
        lines.append(f"> Починка: правщик запрошен, ответа, который можно принять, нет{said}; правка не предложена, тесты не менялись.")
    if found.get("self") is True:
        lines.append("> Ревью починки сделано в той же сессии (SELF): результат не называется независимым.")
    while lines and lines[-1] == ">":
        lines.pop()
    return [*lines, ""] if lines else []


def _flaky_lines(report: Mapping[str, Any]) -> list[str]:
    flaky = report.get("flaky")
    if not flaky:
        return []
    (flaky_line,) = execution_gate.from_mode_b("quarantine", "flaky_line")
    return [flaky_line(flaky["methods"], flaky["count"], flaky["fix"], failed=(report.get("counts") or {}).get("execution") == "FAIL"), ""]


_FINDING_KINDS = {"test_code": "исключение в коде теста", "setup": "подготовка", "check": "проверка", "unclear": "неясно", "stand": "стенд не ответил"}  # the kind of a failure as a person reads it (the place of a project one follows)


def _finding_line(row: Mapping[str, Any]) -> str:
    """One finding of the list «Находки»: the method, the check it is for, the kind of its failure (the old words of a run that did not class its failures);
    the place in the code of the project is a word of the person's file."""
    from tools.secret_rules import shown_word  # a place of the code is a word of the file of the person

    failure = row.get("failure_class")
    kind = (f"исключение в коде проекта{': ' + shown_word(row['place'], 'место в трассе') if row.get('place') else ''}" if failure == "project"
            else _FINDING_KINDS.get(str(failure)) or row.get("kind"))
    return (f"- {row['file']} :: {row['method']} ({row['ref']}{', ' + str(kind) if kind else ''})"
            + (f"; упали строки {', '.join(row['failed_rows'])}; вместе с методом помечены и прошедшие строки: {', '.join(row['disabled_passed_rows']) or 'нет'}" if "failed_rows" in row else ""))


def _one_cause(report: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The group of the line «one cause» of «Итог», or nothing (no findings, or no cause that big)."""
    if not report.get("failure_groups"):
        return None
    (one_cause,) = execution_gate.from_mode_b("quarantine", "one_cause")
    return one_cause(report["failure_groups"], len(report.get("quarantine") or []))


def _stand_address(report: Mapping[str, Any]) -> str:
    """«Check the address of the stand in the variable …»: the tests of a stand count the paths of the cases from it, so a wrong address fails
    them all alike; empty for any other level.  The name of the variable is that of ``service_url_env`` of the module."""
    level = report.get("test_level") or {}
    if level.get("value") != "stand":
        return ""
    name = f"`{level['service_url_env']}`" if level.get("service_url_env") else "переменной адреса стенда"
    return f"проверьте адрес стенда в {name}: пути кейсов считаются от него"


def _other_lines(report: Mapping[str, Any]) -> list[str]:
    """The line of «Находки» when the questions for the analyst have the section «Прочее»: the markup named such things before the run."""
    count = report.get("analyst_other") or 0
    return [f"Сверьте с разделом «Прочее» вопросов аналитику (questions-for-analyst.md): пунктов там {count}, "
            "разметка назвала их до запуска тестов — часть падений может быть ими.", ""] if count else []


def other_questions(text: str) -> int:
    """The number of the lines of the section «Прочее» in the text of the questions for the analyst."""
    section = text.partition("\n## Прочее\n")[2].partition("\n## ")[0]
    return sum(line.startswith("- ") for line in section.splitlines())


def _cause_lines(report: Mapping[str, Any]) -> list[str]:
    """The block «Причины» at the top of «Находки»: a line a group, its first three methods (the rest are in the list below)."""
    from tools.case_projections import escape_inline

    shown = 3
    return ["Причины:", *(f"- {group['count']} — {escape_inline(group['cause'])}; тесты: {', '.join(group['methods'][:shown])}"
                          + (f" и ещё {len(group['methods']) - shown}" if len(group["methods"]) > shown else "") for group in report["failure_groups"]), ""]


def automation_artifact(root: Path, events: Sequence[Mapping[str, Any]]) -> Any:
    """The newest ``tc-to-autotest`` answer of the run, by its journal digest."""
    response = next((event for event in reversed(events) if event["event_type"] == "MODEL_RESPONSE_RECEIVED"
                     and str(event.get("stage_instance_id")).startswith("tc-to-autotest:") and not str(event.get("stage_instance_id")).endswith(":repair")), None)  # the repair answer is no automation
    if not response:
        return None
    from tools import pilot_state as pilot

    try:  # by the journal (the stage, the digest, the bytes checked), not the first file of that name in the run
        return pilot.read_model_stage_artifact(root, str(response["attempt_id"]), str(response["stage_instance_id"]), str(response["artifact_digest"]))["artifact"]
    except (KeyError, OSError, TypeError, ValueError):
        return None


def autotest_summary(artifact: Mapping[str, Any]) -> dict[str, Any]:
    """Weak assertions of the generated tests — file ID, line, rule and ASSERT ID, never the code."""
    autotest_hints, capped_autotest_hints, counts = execution_gate.from_mode_b("autotest_hints", "autotest_hints", "capped_autotest_hints", "counts")

    hints = autotest_hints(artifact)
    return {"hints": counts(hints), "gaps": capped_autotest_hints(hints)}


def render_autotest_assertions(summary: Mapping[str, Any]) -> str:
    lines = ["## Слабые утверждения автотестов", "", _hint_line(summary["hints"])]
    lines += [f"  - {gap['code']} {gap['detail']}" if "file_id" not in gap else
              f"  - {gap['code']} {gap['file_id']}:{gap['line']} {gap['rule']} {gap.get('assertion_id', '')}".rstrip() for gap in summary["gaps"]]
    return "\n".join(lines)


ZEPHYR_BASIS = "по файлу zephyr-import.json, журналом не подтверждено"


def _zephyr_import(root: Path) -> Any:
    """Only the template path and digest of the import CSV, never its values. The file has no event in the journal (the export runs after
    ``finish``, the attempt is closed): it is printed only for the template it names — the digest of the file at ``template_path`` in the project — and
    labelled as the file's."""
    try:
        if is_reparse(root / "zephyr-import.json"):  # never read through a link
            return None
        record = json.loads((root / "zephyr-import.json").read_text(encoding="utf-8"))
        shown = {key: record[key] for key in ("template_path", "template_digest", "columns_added", "rows")}
        template = output_guard.project_file(project_of(root), str(shown["template_path"]))  # its text and place first, then the bytes
        if "sha256:" + hashlib.sha256(template.read_bytes()).hexdigest() != shown["template_digest"]:
            return None
        from tools.zephyr_template_export import read_template

        read, added = read_template(project_of(root), shown["template_path"]), shown["columns_added"]
        header = read.header
        return {**shown, "template_path": read.path, "columns_added": [column for column in added if column in header] if isinstance(added, list) else [],  # only names the checked template has
                "rows": _count(shown["rows"]), "basis": ZEPHYR_BASIS,
                **({"columns_added_other": other} if type(other := record.get("columns_added_other")) is int and other >= 0 else {})}  # the columns the export did not name: a number only
    except (OSError, ValueError, KeyError, TypeError):
        return None


def zephyr_import_made_from(root: Path, template: str) -> bool:
    """Whether the run holds the record of an export that is valid (``_zephyr_import``: the template it names has the bytes it had) and was made from *template* — the template the settings name now."""
    record = _zephyr_import(root)
    return record is not None and str(record["template_path"]) == template.replace("\\", "/")


def _zephyr_file_key(project: Path, root: Path, document: Mapping[str, Any] | None, acceptance: Mapping[str, Any] | None, moved: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``zephyr_file`` of the report: where the template of Zephyr stands for the file of the accepted set (``zephyr_template_export.zephyr_file``, the key ``finish`` and ``status`` carry too);
    nothing for a run that has no accepted file: no verdict, a set sent back, a file that is not there.  *moved* — ``carried_cases`` of the report: the second file it offers is the second file of the key."""
    if not isinstance(document, Mapping) or not acceptance or acceptance.get("outcome") == "REWORK":
        return {}
    try:
        csv = root / "published" / f"{document['document_id']}.r{document['revision']}.zephyr-scale.csv"
        if not csv.is_file():
            return {}
        from tools.zephyr_template_export import zephyr_file  # the state of the template is the export's: loaded where the report names it

        found = zephyr_file(project, root, csv, root / "published" / moved["new_file"] if moved and moved.get("new_file") else None)
    except (KeyError, OSError, TypeError, ValueError):  # a word about the fields never fails the report
        return {}
    return {} if found is None else {"zephyr_file": found}


def _collection_key(project: Path, root: Path, document: Mapping[str, Any] | None, acceptance: Mapping[str, Any] | None, attempt_id: Any) -> dict[str, Any]:
    """``collection`` of the report: the file of the requests of the accepted set (``collection_file``); nothing where no set is accepted with its CSV."""
    if not isinstance(document, Mapping) or not acceptance or acceptance.get("outcome") == "REWORK":
        return {}
    published = root / "published"
    if not (published / f"{document.get('document_id')}.r{document.get('revision')}.zephyr-scale.csv").is_file():
        return {}
    from tools.orchestrate_test_case_revision import run_shown  # the review is above this module: loaded where the file of requests is named

    try:
        mark = run_shown(root, str(attempt_id), document)
    except (KeyError, OSError, TypeError, ValueError):
        mark = False
    found = collection_file.collection(project, root, published, document, mark)
    return {"collection": found} if found else {}


def _collection_bullets(report: Mapping[str, Any]) -> list[str]:
    choice = (report.get("zephyr_file") or {}).get("choice")
    return collection_file.lines(report.get("collection"), chosen=bool(choice) and choice["state"] == "applied")


def _numbers_said(said: Mapping[str, Any] | None, accepted: int) -> str:
    """Where the variants of a group share a number, the count of the cases and the last number differ: both are said."""
    labels = [str(label).partition(" ")[0] for label in ((said or {}).get("TC-") or {}).values()]
    numbers = sorted({int(label[3:]) for label in labels if label.startswith("ТК-") and label[3:].isdigit()})
    if len(labels) != accepted or not numbers or len(numbers) == accepted:
        return ""
    return f"; на странице приёмки это ТК-{numbers[0]}…ТК-{numbers[-1]}: у части кейсов — варианты"


def _zephyr_bullets(report: Mapping[str, Any], acceptance: Mapping[str, Any], kept: Sequence[Any] = (), page: bool = False) -> list[str]:
    """The bullets of «Файлы для работы» about the file for Zephyr: the set to import — the file by the template where the template is set, the file of the export where it is not
    (``zephyr_template_export.files_to_load``, the one decision) — and, where the fields of the file of the export are empty, or the file by the template is not built, what to do.  A repeat names the
    set of this run and sends to «Что делать в Zephyr» for what of it to load; on the *page*, which has no such part, the line says it.  Nothing where the report has no ``zephyr_file`` and the set is whole: there is no block then."""
    from tools.case_projections import escape_inline  # the path of the template goes into the report as plain text
    from tools.publish_test_case_bundle import plural  # as the lines of «Итог» take it: loaded where the words are made
    from tools.zephyr_template_export import NO_FIELDS, THREE_STEPS, files_to_load, not_built_words  # the words and the decision of the template, as finish and ready say them

    found, accepted = report.get("zephyr_file"), acceptance["accepted"]
    state, template = (found or {}).get("state"), (found or {}).get("template")
    choice = (found or {}).get("choice")  # the cases the person took out (``case_selection``): the file of the choice, its count and who is not in it
    if choice and choice["state"] == "broken":
        return [f"- {choice['words']}"]
    if choice and choice["state"] == "applied":
        accepted, kept = choice["kept"], ()

    def shown(path: str) -> str:
        return "published/" + PurePosixPath(path).name

    whole, new = files_to_load(found) if found else (None, None)
    csv = shown(whole) if whole else (acceptance.get("files") or {}).get("csv")  # a whole set has no ``files``: its file is named by the key
    of = f"из шаблона {template if page else escape_inline(template)}" if template else "из вашего шаблона"  # the page writes its text as text, the report is markdown
    count = f"{accepted} {plural(accepted, 'кейс', 'кейса', 'кейсов')}" + (f" + {len(kept)} из CSV как были" if kept else _numbers_said(report.get("said"), accepted) if not choice else "")
    fields = f"; поля — {of}" if state in ("set", "built") else ""
    carried, taken = case_selection.as_chosen(report.get("carried_cases"), choice), report.get("reused_set")
    if page and (carried or taken):
        lead = _page_repeat_line(carried, taken, shown(whole) if whole else csv, shown(new) if new and (taken or carried and carried.get("new_file")) else None)
    elif carried or taken:
        lead = f"Весь набор этого прогона: {csv} ({count}{fields}). Что из него грузить — ниже, в „Что делать в Zephyr“."
    else:
        lead = f"Набор для импорта в Zephyr: {csv} ({count}{fields})"
    if choice:
        lead = f"{lead if lead.endswith('.') else lead + '.'} {_choice_words(choice, page)}"
    if state == "none" and not found.get("filled"):
        return [f"- {lead}", f"- {NO_FIELDS} {THREE_STEPS}"]
    if state == "set":
        command = None if page or not found.get("command") else _code_span(found["command"])
        return [f"- {lead if lead.endswith('.') else lead + '.'} {not_built_words(found, shown, command)}"]
    return [f"- {lead}"]


def _page_repeat_line(carried: Mapping[str, Any] | None, taken: Mapping[str, Any] | None, whole: str, new: str | None) -> str:
    """The line of the page of the acceptance for a repeat — it has no part «Что делать в Zephyr», so what the part says goes in one line: the earlier set is loaded — only what is new —, or it is not — the whole set."""
    if taken and new:  # cases the choice of the earlier run had kept out are back
        return f"Прошлый набор уже загружен — только возвращённое: {new}; не загружали — весь набор: {whole}. Оба файла сразу не грузите: будут дубли."
    if taken:
        return f"{carry.WHOLE_TAKEN.format(earlier=carry.earlier_said(str(taken['run_id']), taken.get('previous_day')))} Не загружали — весь набор этого прогона: {whole}."
    assert carried is not None
    if new:
        return f"Прошлый набор уже загружен — только новое: {new}; не загружали — весь набор: {whole}. Оба файла сразу не грузите: будут дубли."
    cases = carried.get("new_cases", 0)
    labels = carried.get("anew_labels") or []
    only = f"только новое: {carry.case_numbers_said(labels) if labels else _cases(cases)} из {whole}" if cases else "новых кейсов нет, загружать нечего"
    return f"Прошлый набор уже загружен — {only}; не загружали — весь набор: {whole}."


def zephyr_lines(report: Mapping[str, Any]) -> list[str]:
    """The words of «Файлы для работы» about the file to load into Zephyr, without the dash — for the page of the acceptance, which says them in its header: the same bullets, no second text.
    Nothing where the set is not accepted or the report has no ``zephyr_file``; the command that builds the file stays in the report (the page says the agent builds it)."""
    acceptance = report.get("acceptance") or {}
    found = report.get("zephyr_file")
    if not found or acceptance.get("outcome") not in ("ACCEPTED_WHOLE", "PARTIAL"):
        return []
    without_command = {**report, "zephyr_file": {key: value for key, value in found.items() if key != "command"}}  # the command is for the report and the agent: a page does not carry a line of paths
    return [line.removeprefix("- ") for line in _zephyr_bullets(without_command, acceptance, acceptance.get("restored") or [] if acceptance["outcome"] == "PARTIAL" else (), page=True)]


def _import_summary(root: Path, events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The CSV of an import run, its cases and how many cells code normalized; None for other runs."""
    from tools import pilot_state
    from tools.cases_import import cases_path

    path = cases_path(root)
    attempts = [event.get("attempt_id") for event in events if event.get("attempt_id")]
    if path is None or not attempts:
        return None
    try:
        imported = pilot_state.read_attempt_receipt(root, str(attempts[-1]), "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"]
    except (KeyError, OSError, ValueError):
        return {"csv": path, "cases": None, "normalized": None}
    from tools.cases_import import planned_gaps, report_lines, verdict_groups

    keys = {case["row"]: _identifier(case["key"]) for case in imported["cases"]}  # rows and Keys only (a Key of a form no identifier has is null): the text of a case or of a verdict never goes into the report
    judged = [case for case in imported["cases"] if case.get("verdict")]
    return {"csv": path, "cases": len(imported["cases"]), "normalized": len(imported.get("normalized") or []), **({"hidden": report_lines(imported)} if imported.get("hidden") else {}),
            **({"gaps": [{"source_requirement_id": _identifier(row["source_requirement_id"])} for row in imported["gaps"]], "outside": verdict_groups(imported)["outside"],
                "new": [_identifier(item) for item in planned_gaps(root, str(attempts[-1]), imported)]} if "gaps" in imported else {}),  # new cases are written for the gaps the plan owns; an id that is no identifier is counted, not printed
            **({"judged": len(judged), "verdicts": {name: [{"row": row, "key": keys[row]} for row in rows] for name, rows in verdict_groups(imported).items()}} if judged else {})}


def _with_restored(summary: dict[str, Any] | None, acceptance: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The cases of the human the export keeps after the review rejected them are a group of their own, in no other (not in «без изменений»)."""
    kept = {row["row"]: {"row": row["row"], "key": row["key"]} for row in (acceptance or {}).get("restored") or []}
    if not kept or not (summary or {}).get("verdicts"):
        return summary
    return {**summary, "verdicts": {**{name: [row for row in items if row["row"] not in kept] for name, items in summary["verdicts"].items()},
                                    "restored": [kept[row] for row in sorted(kept)]}}  # the group is what the acceptance says, whatever group the row had


def _left(root: Path) -> str | None:
    """«оставлен до ревью кейсов» of a run left by finish --abandon LEFT_BEFORE_REVIEW."""
    from tools.pilot_state import left_attempt

    try:
        return "оставлен до ревью кейсов (finish --abandon LEFT_BEFORE_REVIEW)" if left_attempt(root) else None
    except (OSError, ValueError):
        return None


def _split(root: Path, attempt_id: str | None) -> dict[str, Any] | None:
    """Automated N of M cases, manual K with their blocker codes — the same split ingest and finish print."""
    if not attempt_id:
        return None
    from tools.finalize_attempt import automation_split

    try:
        return automation_split(root, attempt_id)
    except (KeyError, OSError, TypeError, ValueError):
        return None


def _plan_lost_with_receipts(root: Path, state: Mapping[str, Any], attempt_id: str) -> bool:
    """The plan file is not there while the journal bound a receipt of the attempt that no file carries (the plan is one of them: the
    lost digests are listed without their kinds, so this is the closest it says)."""
    from tools import pilot_state as pilot

    return not pilot._receipt_target(root, attempt_id, "batch-plan").is_file() and bool(pilot.lost_attempt_receipts(root, state, attempt_id))


def _scope(root: Path, attempt_id: str | None, state: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the human decided on the gaps of the marker — the requirements left out of the batches, each with the
    reason the human gave; None for a run whose marker has no gaps and whose human excluded nothing (nothing was asked, nothing left out)."""
    if not attempt_id:
        return None
    from tools.fixes import fix_for
    from tools.scope_pause import ROUND_LINE, UNASKED, ScopeRefused, asked, published_scope, scope_state

    # once the plan is published its out_of_scope is the scope; the decision file (no journal event) is only compared with it
    try:
        published = published_scope(root, attempt_id, state)
    except (KeyError, OSError, TypeError, ValueError):
        published = None
    if published is None and _plan_lost_with_receipts(root, state, attempt_id):
        # the journal binds a plan (the generator was asked with it) that cannot be read now: the decision file has no event — it is not the scope
        return {"refused": {"code": "SCOPE_PLAN_UNREADABLE", "fix": fix_for("SCOPE_PLAN_UNREADABLE")}}
    try:
        scope = scope_state(root, attempt_id, state, round_after_plan=True)
    except ScopeRefused as error:  # a decision file that is not the human's answer: the report says so (a ScopeRefused is a ValueError, below)
        if published is None:
            fix = str(error).split("fix: ", 1)[1] if "fix: " in str(error) else fix_for(error.code)  # the text the status prints; the table when it has none
            return {"refused": {"code": error.code, "fix": fix}}
        scope = {"gaps": [], "decision": None, "pending": False}
    except (KeyError, OSError, TypeError, ValueError):
        return None
    decision = scope["decision"]
    excluded = published["out_of_scope"] if published is not None else [dict(row) for row in (decision or {}).get("excluded") or []]
    if not scope["gaps"] and not excluded and not (decision and decision.get("keep")) and not (published and published["mismatch"]):  # an exclusion needs no gap: the human may leave a requirement out of a marker without any
        return None
    answer = "пауза не снималась: ответа человека нет" if scope["pending"] and published is None else (
        "решение не подтверждено журналом (файл без событий)" if published is not None and published.get("unbound") and decision is None and not excluded else (
            ("без остановки (scan --no-pause)" if scope.get("no_pause") else ROUND_LINE.format(run=str(scope["round"])[:8]) if scope.get("round")
             else "пауза не ставилась: план опубликован до обновления пакета") if decision is None and not excluded
            else ("исключены" if excluded else "продолжить как есть" + (f"; слово продукта, кейс нужен: {', '.join(decision['keep'])}" if decision and decision.get("keep") else ""))))
    result = {"gaps": len(scope["gaps"]), "answer": answer, "out_of_scope": excluded}
    try:
        unasked = bool(excluded) and not asked(root, attempt_id, state)
    except (KeyError, OSError, TypeError, ValueError):  # records that do not read tell nothing of a stop: the words stay
        unasked = False
    if unasked:
        result.update(answer=f"нет{' (scan --no-pause)' if scope.get('no_pause') else ''} — {UNASKED}", unasked=True)
    if published is not None and published["mismatch"]:
        result["mismatch"] = published["note"]
    return result


def _generator_questions(root: Path, attempt_id: str | None) -> list[dict[str, Any]]:
    """The ``analyst_questions`` of the generator's fragments of the attempt, in plan order (the journal's, the same fragments the candidate is built from); none before them."""
    from tools.orchestrate_test_case_revision import journal_assembly

    try:
        return [dict(row) for fragment in journal_assembly(root, str(attempt_id))[2] for row in fragment.get("analyst_questions") or []] if attempt_id else []
    except (KeyError, OSError, TypeError, ValueError):
        return []


def _unconfirmed(root: Path, attempt_id: str | None, state: Mapping[str, Any]) -> dict[str, Any]:
    """``{"unconfirmed": {"count", "requirements"}}`` of the requirements the marker asks about (``scope_pause.unclear_rows``); nothing when none."""
    from tools.scope_pause import cut_marks, cut_origins, unclear_rows

    rows = unclear_rows(root, attempt_id, state) if attempt_id else []
    ids = sorted({row["source_requirement_id"] for row in rows})
    cut = sorted({row["source_requirement_id"] for row in rows if row.get("no_case")})  # the requirements left without a case: no expected result
    marks = cut_marks(root, str(attempt_id), state) if cut else {}  # the words of the text that left each out: the first line of the report says them
    origins = {item: origin for sid, origin in (cut_origins(root, str(attempt_id), state) if cut else {}).items() if origin != "document" and (item := _identifier(sid))}  # whose words they are: the document's own is no key
    return {"unconfirmed": {"count": len(ids), "requirements": [item for item in map(_identifier, ids) if item],
                            **({"without_case": [item for item in map(_identifier, cut) if item],
                                "cut_marks": {item: marks.get(sid, "") for sid in cut if (item := _identifier(sid))},
                                **({"cut_origin": origins} if origins else {})} if cut else {})}} if ids else {}


def _boundary_fresh(pilot: Any, root: Path, attempt_id: str, revision: int) -> bool | None:
    """``fresh_context`` of the boundary of the review of the automation r<revision>; ``None`` where the review has none."""
    try:
        return pilot.read_attempt_receipt(root, attempt_id, f"automation-review-boundary-r{revision}", "ARTIFACT_PUBLISHED")["record"]["host_isolation"]["fresh_context"]
    except (KeyError, OSError, TypeError, ValueError):
        return None


_ROOM_BEFORE = 256 * 1024  # the room of the evidence of a review before v0.11 (the default of limits.context_batch_bytes): a list past it is said


def _read_past_the_room(project: Path, root: Path, state: Mapping[str, Any], attempt_id: Any) -> int | None:
    """The KiB of project files the reviewer read through ``evidence``, when they are more than 256 KiB; else None.  From the ledger of *state*, as the report read it."""
    from tools.review_ledger import read_reviewer_session_ledger_with_state  # the reader that takes the journal already read

    if not attempt_id:
        return None
    try:
        events = read_reviewer_session_ledger_with_state(project, root, state, str(attempt_id))["events"]
        read = sum(int(event["byte_count"]) for event in events if event.get("event_type") == "EVIDENCE_PROVIDED")
    except (OSError, KeyError, TypeError, ValueError):  # no ledger, or one the journal does not stand behind: no line
        return None
    return (read + 1023) // 1024 if read > _ROOM_BEFORE else None


def left_out_named_line(project: Path, root: Path, state: Mapping[str, Any], attempt_id: Any) -> str | None:
    """The one line of report and ``status`` on the files the reviewer named though the package gives them to no model: the paths, never a byte or a kind of a secret."""
    from tools.review_ledger import read_reviewer_session_ledger_with_state  # the reader that takes the journal already read

    try:
        events = read_reviewer_session_ledger_with_state(project, root, state, str(attempt_id))["events"] if attempt_id else []
    except (OSError, KeyError, TypeError, ValueError):
        return None
    secret = {path for event in events for path in event.get("secret_paths") or ()}
    paths = sorted({path for event in events for path in event.get("excluded_paths") or () if _plain_path(path)}, key=lambda path: (path not in secret, path))
    if not paths:
        return None
    from tools.case_projections import escape_inline  # a name is a word of the reviewer or of a file: as ``said_of`` of the questions shows one
    from tools.pause_text import one_line  # it takes the documents of the run through the journal: up the layers only inside a function

    shown = ", ".join(escape_inline(shown_words(one_line(path))[:200]) for path in paths[:5]) + (f" и ещё {len(paths) - 5}" if len(paths) > 5 else "")
    kind = "" if not secret else " (похоже на пароль или токен)" if secret >= set(paths) else " (среди них похожие на пароль или токен)"
    return f"Ревьюер открывал файлы, которые пакет моделям не даёт: {shown}{kind}." + (" Решите, не нужно ли сменить значения." if secret else "")


def _same_file(project: Path, name: str, digest: str | None) -> bool:
    """Whether the file of the project is the one the run recorded — its bytes by sha256, by the guarded reader of a project path (no link on the way); absent where the run took
    it out (*digest* ``None``)."""
    try:
        if digest is None:
            output_guard.project_file(project, name)  # a file that is there was not taken out
            return False
        return bound_bytes(project, name, digest) is not None
    except FileNotFoundError:
        return digest is None
    except (OSError, ValueError):
        return False


def _tests_left(root: Path, attempt: Mapping[str, Any], published: Collection[str] | None = None) -> dict[str, str | None]:
    """The tests the run wrote and what it left of them: the digest of the file (the quarantined one where the run marked it), ``None`` where it took the file out.
    ``published``: the kinds of the records the journal names for the attempt — one it does not name was never written, as in every run of cases."""
    module = "" if attempt["module"] == "." else str(attempt["module"]).rstrip("/") + "/"

    def files(kind: str, key: str) -> Sequence[Mapping[str, Any]]:
        if published is not None and kind not in published:
            return []
        try:
            return read_attempt_receipt(root, str(attempt["attempt_id"]), kind, "ARTIFACT_PUBLISHED")["record"][key]["files"]
        except KeyError:
            return []

    left: dict[str, str | None] = {module + str(row["path"]): str(row["content_digest"]) for row in files("generated-delta", "delta") if row.get("materialization") == "MATERIALIZED"}
    for row in files("disposition-receipt", "payload"):
        if row.get("disposition") == "QUARANTINED":
            left[module + str(row["path"])] = str(row["quarantined_digest"])
        elif row.get("disposition") == "CLEANED":
            left[module + str(row["path"])] = None
    return left


def _elsewhere(project: Path, root: Path, attempt: Mapping[str, Any] | None, ran: bool, events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """``None`` for a run read in the folder it was made in; else ``{"changed": N, "ran"}`` — how many files of the run differ here: the files of the inventory its last attempt
    froze and the tests it wrote.  The same names may be another project's, so the result of the run is shown only where none differs; N is ``None`` where the files of the run can
    not be read back, which shows no result either."""
    if moved_recorded(project) is None:  # set by the boundary of the run, where report and status read a moved project: no file is read again for it
        return None
    try:
        published = {str(row.get("kind")) for row in events if row["event_type"] == "ARTIFACT_PUBLISHED" and row.get("attempt_id") == attempt["attempt_id"]}
        expected: dict[str, str | None] = {**frozen_digests(project, root, str(attempt["baseline_digest"])), **_tests_left(root, attempt, published)}
    except (KeyError, OSError, TypeError, ValueError):
        return {"changed": None, "ran": ran}
    return {"changed": sum(not _same_file(project, name, digest) for name, digest in expected.items()), "ran": ran}


def _record_lines(report: Mapping[str, Any]) -> list[str]:
    """What the top of the report says of the record of the run: it does not read back, or it was made in another folder; nothing otherwise.  No path is written: the report may
    leave the machine."""
    moved = report.get("moved_run")
    if report.get("run_record_unread"):
        return ["**Запуск был, но запись о нём не читается** — числа запуска не показаны."]
    if not moved:
        return []
    changed, said = moved["changed"], "Запуск был в другой папке" if moved["ran"] else "Прогон сделан в другой папке"
    if changed == 0:
        same = "Файлы проекта" if report.get("policy_profile") == execution_gate.CASES_ONLY else "Файлы тестов и описи"  # a run of cases wrote no test
        return [f"**{said}.** {same} здесь те же" + (" — числа запуска показаны по записи прогона." if moved["ran"] else ".")]
    found = "файлы прогона здесь сверить нельзя" if changed is None else f"здесь файлы другие (изменено {changed})"
    return [f"**{said}, {found}" + (" — его результат к ним не относится.**" if moved["ran"] else ".**")]


def build_report(project: Path, run_id: str, kept: dict[int, Any] | None = None, handed: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[Any]]:
    """The report and the marker warnings of the run (the warnings feed only the analyst questions).  ``kept``: filled with the human's cases the export keeps
    (by CSV row) with their title and the reviewer's words — the one computation of the outcome serves the report and the analyst's file."""
    from tools import pilot_state as pilot
    from tools.run_facts import durable_status_facts as _durable_status_facts, receipts_warning

    project = Path(project).resolve()
    root = project / ".pilot-runs" / run_id
    run, state = pilot.read_run(root), pilot.derive_state(root)
    events = list(state["events"])
    attempt = state["attempts"][-1] if state["attempts"] else None
    attempt_id = attempt["attempt_id"] if attempt else None
    try:
        status = _durable_status_facts(project, root, stage="report")
    except (KeyError, OSError, TypeError, ValueError):  # a terminal result that cannot be read: the report is still written, the cause named by its code
        status = {"evidence_errors": [{"code": "EVIDENCE_UNVERIFIED"}]}

    from tools.step_size import output_sizes

    calls = model_calls(events)
    journals: dict[str, Any] = {}  # the journal of an attempt is read once for all its calls

    raw_sizes = output_sizes(root)
    limits, limits_note = ({}, None)
    if attempt_id:
        from tools.step_size import run_limits

        limits, limits_note = run_limits(project, root, state, attempt_id)  # the limits of the .skillsrc the run froze
    for call in calls:
        _size(project, root, call, raw_sizes, state=state, journals=journals, limits=limits)
    calls += _check_calls(project, root, events, limits)
    measured = step_sizes(root)
    composition = input_composition(calls)

    terminal: Mapping[str, Any] = {}
    if attempt and attempt["state"] == "TERMINAL":
        try:
            terminal = pilot.read_terminal_result(root, attempt_id)
        except (OSError, KeyError, TypeError, ValueError):
            terminal = {}
    evidence = terminal.get("evidence") or {}
    if attempt_id and "reviewer_isolation_state" not in evidence:  # a run with no finish (an ingest that refused) has no terminal result: its ledger says
        try:
            evidence = {**evidence, "reviewer_isolation_state": pilot.terminal_reviewer_evidence(root, attempt_id).get("isolation")}
        except (OSError, KeyError, TypeError, ValueError):
            pass
    execution: Mapping[str, Any] = {}
    ran = any(event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("kind") == "execution-receipt" and event.get("attempt_id") == attempt_id for event in events)
    unread = False  # the journal has the record of the run and it does not read back: the run was made, its numbers are lost
    tested = None  # the digest of the record of the run: a triage of its failures is told by it
    if attempt_id:
        try:
            receipt = pilot.read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]
            execution, tested = receipt["payload"], receipt.get("digest")
        except (KeyError, OSError, TypeError, ValueError):
            execution, unread = {}, ran
    elsewhere = _elsewhere(project, root, attempt, ran, events)
    other_files = elsewhere is not None and elsewhere["changed"] != 0
    if other_files:  # the result of the run says nothing of the files here
        execution, unread = {}, False
        terminal = {key: value for key, value in terminal.items() if key != "verification"}
        status = {key: value for key, value in status.items() if key not in ("quarantine", "quarantine_unresolved")}

    responses = [event for event in events if event["event_type"] == "MODEL_RESPONSE_RECEIVED"]
    marker = next((event for event in responses if event.get("stage_instance_id") == "context-marker:baseline"), None)
    requirements = None
    if marker:
        try:
            artifact = pilot.read_model_stage_artifact(root, marker["attempt_id"], "context-marker:baseline", marker["artifact_digest"])["artifact"]
            requirements = len(artifact["artifacts"]["analytics_documentation"]["requirements"])
        except (KeyError, OSError, TypeError, ValueError):
            requirements = None
    labels = None  # fewer requirements than the numbers of the documents (the warning of the submit of the marker): the paths and the numbers
    if requirements is not None:
        try:
            labels = pilot.requirement_label_counts(root, marker["attempt_id"], requirements, artifact["artifacts"]["analytics_documentation"]["requirements"])
            labels = labels and {**labels, **{key: [{**row, "path": _plain_path(row["path"])} for row in labels[key]] for key in ("documents", "missing") if key in labels}}  # the name of a file is no text for the report unless it is one plain line
        except (KeyError, OSError, TypeError, ValueError):
            labels = None
    changed = changed_documents(root, attempt_id, state) if attempt and attempt["state"] == "TERMINAL" else []  # no number counted and no mark read in these
    cases = None
    document, effective_unreadable = _effective_document(root, attempt_id)
    canon_basis = None
    if document is None and attempt_id and not effective_unreadable:
        # PT2: a review that sent the set back (REWORK) has no effective document: the numbers are those of the candidate r1, not accepted
        try:
            from tools.orchestrate_test_case_revision import journal_assembly

            document, canon_basis = journal_assembly(root, attempt_id)[0], "кандидат r1, не принят"
        except (KeyError, OSError, TypeError, ValueError):
            document = None
    if isinstance(document, Mapping) and isinstance(document.get("test_cases"), list):
        cases = len(document["test_cases"])
    automation = automation_artifact(root, events)
    mismatched = data_mismatch(document) if cases is not None else []
    path_hint = end_to_end(root, attempt_id, document) if cases is not None else None
    existing = existing_repeats(root, attempt_id, document) if cases is not None else None
    covered = existing_coverage(root, attempt_id, document) if cases is not None else None
    compared = reference(root, attempt_id, document) if cases is not None else None
    source_count = len(document["source_requirements"]) if isinstance(document, Mapping) and isinstance(document.get("source_requirements"), list) else None
    canonical_count = len(document["requirements"]) if isinstance(document, Mapping) and isinstance(document.get("requirements"), list) else None
    notes = review_notes(root, attempt_id) if attempt_id else {"count": 0, "items": []}
    autotest_notes = review_notes(root, attempt_id, "autotests") if attempt_id else {"count": 0, "items": []}

    from tools import review_canaries

    answer = None
    canaries = None
    codeword = None
    acceptance = None
    if attempt_id:  # what the canaries and the control word say of the review — derived from the journal, nothing stored
        try:
            answer = review_canaries.recorded_answer(root, attempt_id)
        except (OSError, KeyError, TypeError, ValueError):
            answer = None
        canaries = review_canaries.summary(root, attempt_id, answer)
        if answer is None and canaries["status"] != "MISMATCH":  # before the answer only a map that does not match is news
            canaries = None
        try:
            from tools.orchestrate_test_case_revision import acceptance_summary

            acceptance = acceptance_summary(root, attempt_id, answer, True)
        except (KeyError, OSError, TypeError, ValueError):
            acceptance = None
        if acceptance and acceptance.get("restored"):  # the Key of a case of the CSV is a name, or nothing: the report copies no other text
            if kept is not None:
                kept.update({row["row"]: row for row in acceptance["restored"]})
            acceptance = {**acceptance, "restored": [{"row": row["row"], "key": _identifier(row["key"]), "codes": row["codes"]} for row in acceptance["restored"]]}
        if answer is not None:
            codeword = review_canaries.codeword_state(root, attempt_id, answer)
        spoken = {row["requirement"]: row.pop("said") for row in (acceptance or {}).get("awaiting") or [] if "said" in row}  # the reviewer's words: not in report.json
        if handed is not None and spoken:
            handed["disputed_words"] = spoken
    if handed is not None and labels and labels.get("missing") and answer:  # the reviewer's words about a number the marker did not take: for report.md, not report.json
        from tools.requirement_lines import words_about  # asked only where a number was not taken

        handed["uncovered_words"] = words_about(answer.get("warnings") or [], labels["missing"])
    if handed is not None:  # what the page of the acceptance takes from here, so that it does not read the journal for them again: the accepted set (none for a candidate), the answer of the review
        handed.update(document=document if canon_basis is None else None, unreadable=effective_unreadable, answer=answer)
    reviewed_from = next((str(call.get("reused_from") or "")[:8] for call in calls if call.get("stage") == "tc-reviewer:canonical" and call.get("by") == "reuse"), None)
    if reviewed_from:  # the review is the source's: the word of this run's generator was never compared with it
        codeword = "reused"
    if codeword == "named":
        review = "ревью в той же сессии (SELF): ревьюер назвал контрольное слово генератора"
    elif terminal.get("review_independence") == "SELF":
        review = "ревью в той же сессии (SELF), принято по согласию человека"
    elif evidence.get("reviewer_isolation_state") is not None:
        review = "ревью в свежем контексте — так заявил агент, пакет это не проверяет" if ((acceptance or {}).get("rework") or {}).get("independent", True) else "ревью в той же сессии (SELF): второй круг шёл в той же сессии"
    else:
        review = None
    if reviewed_from:
        review = "; ".join(filter(None, [review, f"ревью из прогона {reviewed_from}"]))
    if read := _read_past_the_room(project, root, state, attempt_id):
        review = "; ".join(filter(None, [review, f"ревьюер прочёл {read} КБ файлов проекта"]))
    if any(_boundary_fresh(pilot, root, attempt_id, revision) is False for revision in (1, 2) if attempt_id):  # the automation was reviewed in the session that wrote it
        review = "; ".join(filter(None, [review, "автотесты проверены в той же сессии (SELF); независимость не засчитана"]))
    scope = _scope(root, attempt_id, state)
    refused = refusals(root, events)
    from tools.carry import own_tests_left, paraphrase_counts, report_facts as carry_facts, skipped_rows

    classed_rows, kinds = _failure_kinds([{key: row[key] for key in ("file", "method", "ref", "kind", "failed_rows", "disabled_passed_rows") if key in row}
                                          for row in status.get("quarantine") or []], execution, automation)
    moved = carry_facts(root, attempt_id, state, document if canon_basis is None else None)  # what the run carried: the warnings and the lines say it
    added = complement.report_facts(root, attempt_id, document if canon_basis is None else None, answer) if attempt_id else None
    if added and review:  # the review of this run judged what was added; the base was accepted by another review
        review = f"основа — ревью прогона {added['from'][:8]} ({complement.how_reviewed(added)}); дописанное — {review}"
    retold = found if attempt_id and not moved and (found := paraphrase_counts(root, attempt_id, state)) and _paraphrase_line(found["verbatim"], found["total"]) else None  # the first report: a document the marking mostly retold

    report = {
        "schema_version": "1.0.0", "run_id": run["manifest"]["run_id"], "policy_profile": run["manifest"]["policy_profile"], "test_level": test_level(project, root, attempt),
        **({"check": kind} if (kind := check_kind(run["manifest"])) else {}),  # scan --check: the report says what the run is, not that a set waits for its review
        "guarantee": GUARANTEE, "clock": CLOCK_NOTE,
        "started_at": events[0].get("observed_at") if events else None,
        "finished_at": events[-1].get("observed_at") if events else None,
        "duration_sec": _seconds(events[0].get("observed_at"), events[-1].get("observed_at")) if events else None,
        "steps": [{"seq": event["seq"], "event": event["event_type"], "stage": event.get("stage_instance_id"),
                   "batch": event.get("batch_id") or event.get("kind"), "at": event.get("observed_at")} for event in events],  # a publication: what it published
        "model_calls": calls, "model_totals": model_totals(calls, _window(project, limits)), "step_sizes": measured,
        "phases": phases(events), "input_composition": composition, "refusals": refused, "canon": canon_numbers(document),
        "tmp": tmp_usage(root, project),
        "warnings": budget_warnings(calls, measured) + (["STEP_OUTPUT_LARGE"] if any(call.get("output_large") for call in calls) else [])
                    + (["CV_DATA_MISMATCH"] if mismatched else []) + (["CV_NO_END_TO_END"] if path_hint else []) + (["REQUIREMENTS_FEWER_THAN_LABELS"] if labels else [])
                    + (["CV_EXISTING_TEST"] if existing and existing["repeating"] else [])
                    + (["CV_PARAPHRASED"] if retold else []) + (["CV_CARRIED_OPERATION"] if moved and moved.get("operation_cases") else []) + (["CV_CARRIED_COUNT"] if moved and moved.get("fewer") else [])
                    + (["CV_REFERENCE"] if compared and (compared["gaps"] or compared["new"] or compared["duplicates"]) else [])
                    + (["SCOPE_DECISION_MISMATCH"] if scope and scope.get("mismatch") else [])
                    + ([f"SKILLSRC_CHANGED: {limits_note}"] if limits_note else [])
                    + ([EFFECTIVE_UNREADABLE] if effective_unreadable else [])
                    + (["refusals.mismatch"] if refused and refused["mismatch"] else [])
                    + (["CODEWORD_LOST"] if refused and refused.get("codeword_lost") else [])
                    + ([canaries["warning"]] if canaries and canaries.get("warning") else [])
                    + ([receipts] if (receipts := receipts_warning(project, root, attempt_id, state)) else []),
        **({"requirement_labels": labels} if labels else {}), **({"changed_documents": changed} if changed else {}),
        "data_mismatch": mismatched, "end_to_end": path_hint, "existing_tests": existing, "reference": compared,
        **({"existing_coverage": covered} if covered else {}),  # only with the section: the reports of other runs keep their bytes
        "import": _with_restored(_import_summary(root, events), acceptance),
        "automation_split": _split(root, attempt_id),
        "scope": scope,  # the answer on the gaps and the excluded requirements with reasons
        **({"openspec_scope": found} if (found := openspec_scope_lines(pilot.openspec_code_lines(root, attempt_id, state))) else {}),  # a run of the change only; none in any other run
        **({"carried_cases": moved} if moved else {}), **({"paraphrase": retold} if retold else {}),  # a run that carries only; a document that is carried badly
        **({"complement": added} if added else {}),  # «дополни набор» only
        **({"reused_set": taken} if not moved and canon_basis is None and (taken := _reused_set(project, root, attempt_id, document, calls)) else {}),  # a run that took the whole set of an earlier one
        **({"own_tests_of_earlier_runs": left["total"]} if run["manifest"]["policy_profile"] != execution_gate.CASES_ONLY and attempt_id and (left := own_tests_left(root, attempt_id)) else {}),  # a run of cases runs no tests
        **({"large_sources": large} if attempt_id and (large := large_sources(skipped_rows(root, attempt_id, state))) else {}),  # only a run that left one out
        **_unconfirmed(root, attempt_id, state),  # the count and the numbers of the requirements asked about — no text
        **({"generator_questions": {"count": len(asked), "requirements": sorted({item for row in asked for item in map(_identifier, row["requirement_ids"]) if item})}}
           if (asked := _generator_questions(root, attempt_id)) else {}),  # what the generator asked instead of a case: the count and the requirements, no text
        "stops": {"stop_reason": status.get("stop_reason"), "reason_code": terminal.get("reason_code"),
                  "left": _left(root),
                  "evidence_errors": sorted({row["code"] for row in status.get("evidence_errors") or []}),
                  **({"window_closed": True} if _window_closed(root, state, attempt_id, terminal.get("reason_code")) else {})},
        "counts": {
            "requirements": requirements,
            "source_requirements": source_count if source_count is not None else requirements,  # the document's: the marker's number counts the excluded too
            "canonical_requirements": canonical_count, "canon_basis": canon_basis,
            "batches": len({event.get("stage_instance_id") for event in responses if str(event.get("stage_instance_id")).startswith("tc-generator:BATCH-")}),
            "cases": cases, "review_verdict": evidence.get("authoritative_verdict"),
            "automation": evidence.get("automation_accepted"),
            "execution": execution.get("verdict") or terminal.get("verification"),
            "execution_duration_sec": (execution.get("stats") or {}).get("duration_sec"),
            "completion": terminal.get("completion"), "coverage": terminal.get("coverage"),
            "accepted": terminal.get("accepted"),  # the sealed result's; REVIEW_UNRELIABLE is a warning of its own
            # calls a model made, and answers reused from an earlier run with the input bytes not sent
            "model_calls": sum(1 for call in calls if call.get("by") == "model"),
            "code_steps": sum(1 for call in calls if call.get("by") == "code"),
            "reused_calls": sum(1 for call in calls if call.get("by") == "reuse"),
            "reused_input_bytes": sum(int(call.get("saved_bytes") or 0) for call in calls if call.get("by") == "reuse"),
        },
        **({"reviewer_left_out": line} if (line := left_out_named_line(project, root, state, attempt_id)) else {}),
        "review": review, "reviewer_isolation_state": evidence.get("reviewer_isolation_state"), "header_date_note": _header_date_note(root, attempt_id, events, calls),
        # the run of the tests was a human's — the package did not reproduce it
        "execution_source": ({**execution["execution_source"], "note": HUMAN_RESULT_NOTE} if execution.get("execution_source") else None),
        "acceptance": acceptance, "review_canaries": canaries, "review_codeword": None if codeword is None else {"state": codeword, "note": review_canaries.CODEWORD_NOTES[codeword]},
        "review_model": next((call["model_id"] for call in calls if call.get("stage") == "tc-reviewer:canonical" and call.get("by") == "model" and call.get("model_id")), None),
        "review_notes": {"count": notes["count"], "items": notes["items"]},
        "autotest_review_notes": {"count": autotest_notes["count"], "items": autotest_notes["items"]},
        "execution_stats": execution.get("stats"),
        **({"repair": found} if (found := _repair_facts(project, root, attempt_id, events)) and not other_files else {}),  # only a run that had a repair: the reports of the others keep their bytes
        **({"triage": said} if (said := _triage_facts(project, root, tested)) and not other_files else {}),  # only a run that has a record of its triage
        **({"defect": said} if attempt and attempt["state"] == "TERMINAL" and not other_files and (said := _defect_facts(project, root, run["manifest"], execution, tested)) else {}),
        **({"moved_run": elsewhere} if elsewhere else {}), **({"run_record_unread": True} if unread else {}),  # a moved project; a record of the run that does not read back
        "quarantine": classed_rows,
        **kinds,
        **_flaky(execution, automation, root),
        **_failure_groups(status.get("quarantine") or [], execution, automation, document),
        "quarantine_unresolved": "QUARANTINE_UNRESOLVED" if status.get("quarantine_unresolved") else None,
        "zephyr_import": _zephyr_import(root),
        **_zephyr_file_key(project, root, document, acceptance, moved),
        **_collection_key(project, root, document, acceptance, attempt_id),
        "test_design": test_design_summary(document) if isinstance(document, Mapping) else None,
        "expectations": expectation_summary(document) if isinstance(document, Mapping) else None,
        "autotest_assertions": autotest_summary(automation) if isinstance(automation, Mapping) else None,
        "environment": {"python": platform.python_version(), "os": _os_name(),
                        "adapter": (execution.get("execution") or {}).get("adapter_id")},
    }
    return report, list(status.get("warnings") or [])


def _header_date_note(root: Path, attempt_id: str | None, events: Sequence[Mapping[str, Any]], calls: Sequence[Mapping[str, Any]]) -> str | None:
    """A header dated otherwise than the run began is a plan taken from an earlier run (``prepare --stage plan --reuse-from``): said so, with the run when a stage was reused too."""
    from tools import pilot_state as pilot

    try:
        date = str(pilot.read_attempt_receipt(root, str(attempt_id), "generator-header", "ARTIFACT_PUBLISHED")["record"]["header"]["metadata"]["date"])
    except (KeyError, OSError, TypeError, ValueError):
        return None
    if not events or date == str(events[0].get("observed_at"))[:10]:
        return None
    source = next((str(call.get("reused_from") or "")[:8] for call in calls if call.get("by") == "reuse" and str(call.get("stage")).startswith(("tc-generator:BATCH-", "tc-reviewer:canonical"))), "")  # the plan is the input of these two only
    return f"дата заголовка {date} — из прошлого прогона" + (f" {source}" if source else "")


def _window(project: Path, limits: Mapping[str, Any] | None) -> int:
    from tools.step_size import step_window  # the heavy module is loaded when a report is made

    return step_window(project, limits)


def model_totals(calls: Sequence[Mapping[str, Any]], window: int | None = None) -> dict[str, Any]:
    """The calls a model made, summed: the bytes it read and wrote and the estimates in tokens (the answer by the bytes it wrote); with the *window* of the model in bytes
    (0 — switched off) also the biggest step against it: ``largest_step_bytes`` (input with the role) of ``largest_step_stage``."""
    made = [call for call in calls if call.get("by") == "model"]
    biggest = max(made, key=lambda call: int(call.get("input_bytes") or 0) + int(call.get("role_bytes") or 0), default=None)
    return {**({"window_bytes": window, "largest_step_bytes": int(biggest.get("input_bytes") or 0) + int(biggest.get("role_bytes") or 0), "largest_step_stage": str(biggest.get("stage"))}
               if window is not None and biggest is not None else {}),
            "calls": len(made),
            "input_bytes": sum(int(call.get("input_bytes") or 0) + int(call.get("role_bytes") or 0) for call in made),
            "input_tokens_est": sum(int(call.get("tokens_est") or 0) for call in made),
            "output_bytes": sum(int(call.get("output_raw_bytes") or call.get("output_bytes") or 0) for call in made),
            "output_tokens_est": sum(int(call.get("output_tokens_est") or 0) for call in made)}


def _size_cell(call: Mapping[str, Any]) -> str:
    cell = f"{_dash(call.get('input_bytes'))}+{_dash(call.get('role_bytes'))}"
    if call.get("input_basis"):
        cell += f" ({call['input_basis']})"
    if not call.get("size_complete", True):
        cell += f" (размер неполный: не найдено {call.get('unresolved_inputs')})"
    return cell


def _tokens_cell(call: Mapping[str, Any]) -> str:
    if call.get("by") == "reuse":
        return f"повтор {str(call.get('reused_from') or '')[:8]}"
    return "код" if call.get("by") == "code" else _dash(call.get("tokens_est"))


# What the verdict of the review journal says in report.md: the set is published (whole or in part) or not — not the word of the reviewer.
_REVIEW_VERDICT = {VERDICT_ACCEPTED: "ACCEPTED (набор опубликован)", VERDICT_REJECTED: "REJECTED (набор не опубликован)"}


def _dash(value: Any) -> str:
    return "—" if value is None else str(value)


_NOTE_WEIGHT = {"WARNING": "замечание", "INFO": "к сведению"}  # a note is said by its weight: its code is the model's own word, never printed (В14)


def _note_line(row: Mapping[str, Any]) -> str:
    dropped = f" (отброшено ID: {row['dropped_ids']})" if row["dropped_ids"] else ""
    return f"- {_NOTE_WEIGHT.get(row['severity'], 'замечание')}: {', '.join(row['related_ids']) or '—'}{dropped}"


def _notes_section(title: str, subject: str, notes: Mapping[str, Any] | None) -> list[str]:
    if not (notes or {}).get("count"):
        return []
    lines = [f"## {title}", ""]
    for words, group in _note_groups(notes["items"], *_GROUP_WORDS["autotests" if subject == "автотесты" else "cases"][2:], f"Ревью приняло {subject} с замечаниями-мелочами; текст — в questions-for-analyst.md."):
        lines += [words, "", *(_note_line(row) for row in group), ""]
    return lines


def _minutes(seconds: Any) -> str:
    return "—" if seconds is None else f"{seconds / 60:.1f}"


def _phase_lines(report: Mapping[str, Any]) -> list[str]:
    return ["## Фазы по времени", "", "| Фаза | Пачка | От события | До события | Минуты |", "|---|---|---|---|---|",
            *(f"| {row['phase']} | {_dash(row['batch'])} | {_dash(row['from'])} | {_dash(row['to'])} | {_minutes(row['sec'])} |"
              for row in report.get("phases") or []), ""]


def _composition_lines(report: Mapping[str, Any]) -> list[str]:
    rows = report.get("input_composition") or []
    return ["## Состав входа по видам", "", "Байты входа вызова модели по видам (роль — отдельно).", "",
            *(["состава нет", ""] if not rows else [
                "| Стадия | документы | код | разметка | план+заголовок | карта тестов | прочее | роль |", "|---|---|---|---|---|---|---|---|",
                *(f"| {r['stage']} | {r['documents']} | {r['code']} | {r['markup']} | {r['plan_header']} | {r['map']} | {r['other']} | {r['role']} |"
                  for r in rows), ""])]


def _step_size_lines(report: Mapping[str, Any]) -> list[str]:
    from tools.step_size import own_bytes_line
    return ["## Размер входа шагов", "", "Замер агента (`tools.step_size --run` и prepare): строки файла step-sizes.jsonl, журналом не подтверждены; "
            "предупреждение STEP_OVER_BUDGET строится по вызовам модели из журнала.", "",
            *(["замеров нет", ""] if not report["step_sizes"] else [
                "| Шаг | Байты входа | Роль, Б | Токены (оценка) | Бюджет, Б | Влезает | Время |", "|---|---|---|---|---|---|---|",
                *(f"| {_dash(s['step'])} | {_dash(s['bytes'])} | {_dash(s['role_bytes'])} | {_dash(s['tokens_est'])} | {_dash(s['budget_bytes'])} | "
                  f"{_dash(s['fits'])} | {_dash(s['at'])} |" for s in report["step_sizes"]), "", *own_bytes_line(report["step_sizes"])])]


def _refusal_lines(report: Mapping[str, Any]) -> list[str]:
    summary = report.get("refusals")
    if summary is None:
        return ["## Отказы записи", "", "журнала отказов нет (прогон до v0.2)", ""]
    return ["## Отказы записи", "", f"Отказов при записи: {summary['total']} (проверки `--dry-run` журнал не пишет и не считает); с {_dash(summary['first_at'])} по {_dash(summary['last_at'])}.",
            f"Число {summary.get('basis') or REFUSALS_BASIS}.",
            *([f"Контрольное слово генератора: повторный запрос у {', '.join(summary['codeword_lost'])} — слово показывали один раз, вывод мог быть потерян."]
              if summary.get("codeword_lost") else []),
            *([f"Расхождение журнала и файла refusals.jsonl: строк без события {summary['mismatch']['lines_without_event']} (не посчитаны), "
               f"событий без строки {summary['mismatch']['events_without_line']} (посчитаны, подробности потеряны)."] if summary.get("mismatch") else []), "",
            "| Команда | Код | Сколько раз |", "|---|---|---|",
            *(f"| {row['command']} | {row['code']} | {row['count']} |" for row in summary["by_command_code"]), "",
            *fixes.family_line(summary), "- по стадиям: " + (", ".join(f"{key} {value}" for key, value in summary["by_stage"].items()) or "—"),
            "- по пачкам: " + (", ".join(f"{key} {value}" for key, value in summary["by_batch"].items()) or "—"), ""]


def _tmp_lines(report: Mapping[str, Any]) -> list[str]:
    tmp = report.get("tmp")
    if tmp is None:
        return []
    return ["## Рабочие файлы агента", "", f"`{tmp['path']}`: файлов {tmp['files']}, {tmp['bytes']} Б. Отчёт ничего не удаляет; "
            f"убрать можно командой `{tmp['remove_command']}`" + (f" (в cmd: `{tmp['remove_command_cmd']}`)" if tmp.get("remove_command_cmd") else "") + ".", ""]


def _own_by_canaries(canaries: Sequence[Any], rows: Sequence[Mapping[str, Any]], owners: Mapping[str, str]) -> dict[int, bool]:
    """Which findings are a canary's by the rule of the selection.  The cases a finding names are those of the effective document (*owners*; a rejected
    case is gone from it, and with no document yet there is none) and every ``TC-`` ID it names whole — as the report of the canaries counts them —
    so a real case named by its bare ID still makes the finding a real one."""
    from tools import review_canaries

    return {id(row): review_canaries.canary_finding(canaries, row, review_canaries.named_cases(row, owners, review_canaries.FOR_REFUSAL)) for row in rows}


# the result of the control errors of the reviewer's view, in words (В14)
_CANARY_WORDS = {"ALL_CAUGHT": "ревьюер нашёл все подложенные ошибки", "MOSTLY_CAUGHT": "ревьюер нашёл почти все подложенные ошибки",
                 "WEAK": "ревьюер пропустил часть подложенных ошибок", "UNRELIABLE": "ревьюер пропустил большую часть подложенных ошибок",
                 "NONE": "подложить ошибку было некуда", "NOT_SEEDED": "ошибки не подкладывались", "PENDING": "ответа ревьюера ещё нет",
                 "MISMATCH": "подложенные ошибки не сходятся с записью прогона"}


def _canary_lines(report: Mapping[str, Any]) -> list[str]:
    """The canaries of the reviewer's view and the control word — numbers and the honest note, never the map itself."""
    canaries, codeword = report.get("review_canaries"), report.get("review_codeword")
    if not canaries and not codeword:
        return []
    lines = ["## Контрольные ошибки ревью", ""]
    if canaries:
        lines.append(f"- {_CANARY_WORDS.get(canaries['status'], canaries['status'])}: посеяно {_dash(canaries.get('seeded'))}, поймано {_dash(canaries.get('caught'))}"
                     + (f"; пропущены классы: {', '.join(canaries['missed_classes'])}" if canaries.get("missed_classes") else ""))
        lines.append(f"- {canaries['note']}")
        if canaries.get("by_class"):  # omissions are the errors a reviewer misses; a changed code or number is caught every time: one total hides it
            from tools.review_canaries import CLASS_NAMES

            lines.extend(f"- по виду «{CLASS_NAMES[cls]}»: поймано {row['caught']} из {row['seeded']} ({round(100 * row['caught'] / row['seeded'])} %)"
                         for cls, row in canaries["by_class"].items())
    if canaries and canaries.get("blocking"):
        lines.append(f"- блокирующих замечаний ревьюера к контрольным ошибкам: {canaries['blocking']} — они кейсы не отклоняют (отклоняют только замечания к настоящим кейсам)")
    if canaries and canaries.get("doubtful"):
        sent = ((report.get("acceptance") or {}).get("rework") or {}).get("state", "not_started") != "not_started"  # the rework took the case, or it only left the set
        lines.append(f"- кейс {'отправлен в доработку' if sent else 'убран из набора'} по замечанию, которое могло относиться к контрольной ошибке: замечаний {canaries['doubtful']}")
    if report.get("review_model"):
        lines.append(f"- модель ревьюера (по названию из запроса): {report['review_model']}")
    if codeword:
        lines.append(f"- кодовое слово: {codeword['state']} — {codeword['note']}")
    return lines + [""]


def _window_closed(root: Path, state: Mapping[str, Any], attempt_id: Any, reason_code: Any) -> bool:
    """Whether the run was closed by the window stop: the question of its owner (``stage_steps.window_closed``, the one ``run_pipeline`` asks), for the two closings such a stop leaves and no
    other.  A question that cannot be answered now leaves the words of the closing as they were, as in ``run_pipeline``."""
    from tools.stage_steps import WINDOW_CLOSES, window_closed  # the heavy module, asked only for a closing a window stop leaves

    try:
        return str(reason_code) in WINDOW_CLOSES and window_closed(root, state, attempt_id, reason_code)
    except (KeyError, OSError, TypeError, ValueError):
        return False


def _kinds_clause(kinds: Mapping[str, int]) -> str:
    """`` (77 — не удалась подготовка; 16 нашли расхождение)``: the kinds of the failures of a Java run in the words of a person who reads them for the first time (the
    terms are in the paragraph «Находки»); empty when the run did not class its failures.  No word says that a failure of the test is not a fault of the application."""
    from tools.publish_test_case_bundle import plural  # as _tests_clause, which calls this

    said = [f"{kinds['setup']} — не удалась подготовка"] if kinds.get("setup") else []
    said += [f"{kinds['check']} {plural(kinds['check'], 'нашёл расхождение', 'нашли расхождение', 'нашли расхождение')}"] if kinds.get("check") else []
    said += [f"{kinds[name]} — {words}" for name, words in (("test_code", "исключение в коде теста, вне проверки"), ("project", "исключение в коде проекта"),
                                                           ("stand", "стенд не ответил (нет соединения или таймаут)"), ("unclear", "по трассе не определить")) if kinds.get(name)]
    return f" ({'; '.join(said)})" if said else ""


def _tests_clause(report: Mapping[str, Any]) -> str:
    """The words of the first line about the tests of a run with automation (the numbers of the run of the human and the quarantine) and about the run as a whole."""
    words, accepted = _tests_said(report)
    if accepted is None:
        return f"Автотесты: {words}." if words else ""
    return (f"Автотесты: {words}. " if words else "") + f"Прогон {'принят' if accepted else 'не принят'}."


def _held_words(stats: Mapping[str, Any], unit: str) -> str:
    """The words of a run whose reports were read and which has no result because of a flaky or a skipped test: neither is a pass.  The way on is a new run — the result of an attempt is written
    once (a second ``ingest`` of other reports answers ``INGEST_REPORT_CHANGED``); a test is skipped most often for want of the address of the stand."""
    flaky, skipped = stats.get("flaky", 0), stats.get("skipped", 0)
    if not skipped:
        return f"нестабильных {flaky} из {unit} (упали, на повторе прошли), результат не определён"
    return (f"нестабильных {flaky} и " if flaky else "") + (f"пропущено {skipped} из {unit}, результат не определён: пропущенный тест не считается прошедшим "
                                                          "(чаще всего не задан адрес стенда); задайте его и начните новый прогон")


def _tests_said(report: Mapping[str, Any]) -> tuple[str, bool | None]:
    """``(the words of the tests, whether the closing accepted the run)`` as the first line says them: no words where it says nothing of the tests, ``None`` where the closing
    says nothing of the run.  The first line and the page of the acceptance take the state of the run from here (``run_state``)."""
    counts, stats = report.get("counts") or {}, report.get("execution_stats") or {}
    if counts.get("execution") == "FAIL" and stats.get("total") and counts.get("accepted") is None and not counts.get("automation") and report.get("policy_profile") not in (None, execution_gate.CASES_ONLY):
        return f"упали {stats.get('failed', 0) + stats.get('errors', 0)} из {stats['total']}; попытка не закрыта", None  # the first run failed and the attempt stays open (the repair is asked): the failures are said
    invalid = counts.get("completion") == "FATAL" or (report.get("stops") or {}).get("reason_code") == "FINALIZATION_INVALID"  # a closing that does not read back accepts nothing, in either profile
    if not counts.get("automation"):  # no accepted automation: none by the profile or a run still open or accepted says nothing; a run closed not accepted says its tests are not in the project
        if report.get("policy_profile") in (None, execution_gate.CASES_ONLY) or counts.get("accepted") is not False: return "", False if invalid else None
        from tools.fixes import WINDOW_CLOSED_WHY  # the words of a window stop: only for a run closed not accepted
        from tools.run_pipeline import SECOND_PASS
        stops = report.get("stops") or {}
        why = (WINDOW_CLOSED_WHY if stops.get("window_closed") else SECOND_PASS.get(str(stops.get("reason_code")), "")).partition(";" if stops.get("window_closed") else ":")[0]  # the review did not fit the window: no retry was spent
        return f"в проект не записаны{f' ({why})' if why else ''}", False
    from tools.publish_test_case_bundle import plural

    if report.get("run_record_unread"):
        return "запуск был, но запись о нём не читается", bool(counts.get("accepted"))
    moved = report.get("moved_run") or {}
    if moved.get("changed", 0) != 0 and moved["ran"]:
        return "результат запуска из другой папки к этим файлам не относится", bool(counts.get("accepted"))
    failed = stats.get("failed", 0) + stats.get("errors", 0)
    unit = f"{stats.get('total')} {plural(stats.get('total') or 0, 'метода', 'методов', 'методов')}"  # Maven and Gradle show the runs: the unit is named
    groups = report.get("failure_groups") or []  # the causes are told when every failure has its text: a failure without it is no cause
    causes = f", групп похожих падений: {len(groups)}" if groups and all(group["rule"] != "unknown" for group in groups) else ""
    kinds = _kinds_clause(report.get("failure_kinds") or {})
    tests = ("тесты не запустились (сборка или окружение)" if counts.get("execution") == "NOT_RUNNABLE" else
             _held_words(stats, unit) if counts.get("execution") == "UNKNOWN" and (stats.get("flaky") or stats.get("skipped")) else  # the reports were read: the run has no result because of them
             "результаты запуска не получены" if counts.get("execution") == "UNKNOWN" or (counts.get("execution") in {"PASS", "FAIL"} and not stats) else  # closed without reports (the numbers of such a close are zeros), no verdict or a receipt of the run that is lost
             f"прошли {stats['passed']} из {unit}" if counts.get("execution") == "PASS" and stats else
             f"упали {failed} из {unit}{kinds}{causes}" if stats else "запуск не выполнен")
    return tests, bool(counts.get("accepted"))


def run_state(report: Mapping[str, Any]) -> str:
    """The state of the run in one word — ``accepted``, ``partial``, ``not_accepted`` or ``open`` — as the first line of the report says it (``_acceptance_lines``): the closing's
    word about the tests where the line has one, else the line's own «ПРИНЯТ» / «ПРИНЯТ ЧАСТИЧНО» / «Прогон не завершён».  The page of the acceptance shows this word; it counts none."""
    acc, counts = report.get("acceptance"), report.get("counts") or {}
    if not acc:
        return "open"
    done = counts.get("completion") is not None  # a closed run has its terminal result; an open one is not called accepted
    accepted = _tests_said(report)[1]
    if acc["outcome"] not in ("ACCEPTED_WHOLE", "PARTIAL") or accepted is False:
        return "not_accepted"
    if acc["outcome"] == "PARTIAL":
        return "partial" if done else "open"
    return "accepted" if accepted or done else "open"


def _label_lines(report: Mapping[str, Any]) -> list[str]:
    """The warning for fewer requirements than the numbers of the documents (the paths and the numbers), whatever the outcome of the review."""
    from tools.case_projections import escape_inline  # the words of a model go into the report as plain text

    found = report.get("requirement_labels")
    if not found:
        return []
    missing = _missing_said(found)
    heard = [line for words in report.get("uncovered_words") or [] for line in (">", f"> Ревьюер об этом (его слова): «{escape_inline(words)}»")]
    return [f"> **Внимание: в документе {', '.join(_one_line(row['path']) or '?' for row in found['documents'])} номеров {sum(row['labels'] for row in found['documents'])}, требований в разметке {found['requirements']}{': ' + missing if missing else ''}.** "
            "Сверьте, что ни одно требование не пропущено и не склеено.", *heard, ""]


def _missing_said(found: Mapping[str, Any]) -> str:
    """The numbers the marker did not take, as ``requirement_lines.missing_said`` writes them; "" for a report that names none."""
    from tools.requirement_lines import missing_said  # asked only where the numbers differ

    return missing_said(found.get("missing") or [], len(found["documents"]))


def _scope_lines(report: Mapping[str, Any]) -> list[str]:
    """«Охват после разметки»: the scope of a run of the change only, then the answer of the human on the gaps of the marker."""
    if not report.get("scope") and not report.get("openspec_scope"):
        return []
    from tools.case_projections import escape_inline

    scope = report.get("scope")
    lines = ["## Охват после разметки", "", *(f"- {escape_inline(line)}" for line in report.get("openspec_scope") or [])]
    if not scope:
        lines += [""]
    elif "refused" in scope:
        lines += [f"- {scope['refused']['code']}: ответ человека не читается как ответ человека, охват не определён; fix: {scope['refused']['fix']}", ""]
    else:
        lines += [f"- вопросов разметки без ответа: {scope['gaps']}; ответ человека: {scope['answer']}",
                  *(f"- вне охвата {row['source_requirement_id']}: {escape_inline(row['reason'])} (кейсы для него не пишутся)" for row in scope["out_of_scope"]),
                  *([f"- {scope['mismatch']}"] if scope.get("mismatch") else []), ""]
    return lines


HUMAN_DECIDED = "исключено по решению человека"


def _decided(report: Mapping[str, Any]) -> str:
    """The words of who left out a requirement the plan has not: the human, or nobody asked him (``scope.unasked``)."""
    from tools.scope_pause import UNASKED

    return UNASKED if (report.get("scope") or {}).get("unasked") else HUMAN_DECIDED


def _named(report: Mapping[str, Any]) -> tuple[Mapping[str, str], Mapping[str, Any] | None]:
    """``(requirement id -> its number on the page, the count of the page)``: the requirements of the document, as the person reads them, where the report has a page; else the ids of the marker and ``None``."""
    facts = (report.get("page") or {}).get("facts") or {}
    scope = (facts.get("summary") or {}).get("scope")
    return (facts.get("said") or {}).get("SREQ-") or {}, scope if scope and facts.get("said") else None


def _names_said(whole: Sequence[str], part: Sequence[str], every: bool = False) -> str:
    """The requirements of one group: those left out whole (five at most; all of them with *every*) and «часть № n» for those left out in part."""
    items = ", ".join(whole if every else whole[:5]) + (f" и ещё {len(whole) - 5}" if len(whole) > 5 and not every else "")
    tail = ("часть " if len(part) == 1 else "части ") + ", ".join(part) if part else ""
    return f"{items} и {tail}" if items and tail else items or tail


def _scope_headline(report: Mapping[str, Any]) -> list[str]:
    """The line of the top of the report about the requirements without a case: «Кейсы есть у N из M требований документа» (the number of the page is the unit) and, once for a group, the requirements
    left out whole and in part with the words of why — the code's (``unconfirmed``, the words of the text or the marker's own) and the human's.  Without a page the records of the marker are counted,
    «Охват N из M записей разметки».  Nothing where nothing is left out."""
    from tools.case_projections import escape_inline

    unconfirmed, names, scope = report.get("unconfirmed") or {}, *_named(report)
    cut, marks, origins = unconfirmed.get("without_case") or [], unconfirmed.get("cut_marks") or {}, unconfirmed.get("cut_origin") or {}
    human = [row for row in (report.get("scope") or {}).get("out_of_scope") or [] if row.get("source_requirement_id") not in cut]
    decided = _decided(report)
    waiting = (report.get("acceptance") or {}).get("awaiting") or []  # asked about: no case, no word of being covered
    if scope is None:
        total = (report.get("counts") or {}).get("requirements")
        if not cut or not isinstance(total, int):
            return [_awaiting_line(waiting), *_dispute_lines(report), ""] if waiting else []
        by_words: dict[str, list[str]] = {}
        for item in cut:
            by_words.setdefault(mark_said(marks.get(item) or "", origins.get(item), many=True), []).append(item)
        said = "; ".join(f"{', '.join(items[:5]) + (f' и ещё {len(items) - 5}' if len(items) > 5 else '')} вынесено — {words}" for words, items in by_words.items())
        reasons = "; ".join(dict.fromkeys(escape_inline(row["reason"]) for row in human if row.get("reason")))
        more = f"; ещё {len(human)} — " + ("по решению человека" if decided == HUMAN_DECIDED else decided + (f": {reasons}" if reasons else "")) if human else ""
        asked = [_awaiting_line(waiting), *_dispute_lines(report)] if waiting else []
        return [*asked, f"Охват {total - len(cut) - len(human)} из {total} записей разметки: {said}{more}.", ""]
    if not (scope["without"] or scope["part"]):
        return []
    groups: dict[str, tuple[list[str], list[str]]] = {}
    asked = list(dict.fromkeys(str(row["source"]) for row in waiting))
    for sid, words in [*((sid, "ждёт ответа аналитика" if len(asked) == 1 else "ждут ответа аналитика") for sid in asked), *((sid, mark_said(marks.get(sid) or "", origins.get(sid), many=True)) for sid in cut),
                       *((str(row["source_requirement_id"]), decided + (f": {escape_inline(row['reason'])}" if row.get("reason") else "")) for row in human)]:
        name, (whole, part) = names.get(sid, sid), groups.setdefault(words, ([], []))
        found = part if name in scope["part"] and name not in scope["without"] else whole
        if name not in found:
            found.append(name)
    listed = {name for whole, part in groups.values() for name in (*whole, *part)}
    if rest := [name for name in scope["without"] if name not in listed]:  # neither asked about nor left out by the marker or the human: the review took its cases
        groups["кейсы не прошли ревью"] = (rest, [])
    said = "; ".join(f"{_names_said(whole, part, words.startswith(('ждёт', 'ждут')))} — {words}" for words, (whole, part) in groups.items())
    return [f"Кейсы есть у {scope['requirements'] - len(scope['without'])} из {scope['requirements']} требований документа. Без кейса: {said}.", *_dispute_lines(report), ""]


def _dispute_lines(report: Mapping[str, Any]) -> list[str]:
    """For each requirement left without a case that the reviewer disputes: his words beside it (cleaned by ``dispute_words``, a model's text — escaped), and what to do."""
    from tools.canonical_document import awaiting_said  # the words of a requirement without a case: the canon's
    from tools.case_projections import escape_inline  # the words of a model go into the report as plain text

    words = report.get("disputed_words") or {}
    lines = [f"Ревьюер считает, что по {awaiting_said([row])} исход в документе задан: «{escape_inline(words[row['requirement']])}»."
             for row in (report.get("acceptance") or {}).get("awaiting") or [] if row.get("disputed") and row["requirement"] in words]
    if lines:
        lines.append("Что делать: ответьте на вопрос в документе или в файле ответов otvety.md и повторите прогон — требование снова получит генератор.")
    return lines


def _awaiting_line(rows: Sequence[Mapping[str, Any]]) -> str:
    """The line of a report with no page about the requirements asked about, which have no case."""
    from tools.canonical_document import awaiting_said  # the words of a requirement without a case: the canon's

    return f"Без кейса, ждут ответа аналитика: {awaiting_said(rows)} — вопросы в questions-for-analyst.md."


def _unclear_line(report: Mapping[str, Any]) -> str:
    """The line of «Неясности в требованиях» for the requirements the code left without a case: how many (the requirements of the document where the report has a page), which, in part which, and whose the
    marks are — the document's line has it, the marker wrote it, the line cannot be read."""
    from tools.publish_test_case_bundle import plural  # the word of a number, as the other lines of the report have it

    unconfirmed, names, scope = report.get("unconfirmed") or {}, *_named(report)
    cut, origins = unconfirmed.get("without_case") or [], unconfirmed.get("cut_origin") or {}
    said = list(dict.fromkeys(names.get(sid, sid) for sid in cut))
    whole, part = ([name for name in said if name in scope["without"]], [name for name in said if name in scope["part"] and name not in scope["without"]]) if scope else (said, [])
    pieces = [*([f"без кейса: {len(whole)} {plural(len(whole), 'требование', 'требования', 'требований')} ({', '.join(whole)})"] if whole else []), *([f"частично без кейса: {', '.join(part)}"] if part else [])]
    who = {origin: list(dict.fromkeys(names.get(sid, sid) for sid in cut if origins.get(sid, "document") == origin)) for origin in ("marker", "unseen", "document")}
    marks = [f"{words} у {', '.join(found)}" for origin, words in (("marker", "метку поставила разметка"), ("unseen", "строка документа не прочитана"), ("document", "метка есть в строке документа")) if (found := who[origin])]
    return f"- {'; '.join(pieces)} — ожидаемый результат не задан; {'; '.join(marks)}; вопросы аналитику — questions-for-analyst.md"


_COUNT_WORDS = {"requirements": "записей разметки: одно требование документа может дать две", "source_requirements": "записей разметки, по которым написаны кейсы: без вынесенных",
                "canonical_requirements": "записей канона, по ним пишутся кейсы"}
_COVERAGE_WORDS = {"FULL": "ручных шагов нет", "MIXED": "часть шагов ручная", "MANUAL_ONLY": "все шаги ручные"}  # the way the steps are done, not the cover of the requirements


def _count_line(key: str, value: Any) -> str:
    """A line of «Числа»: the value and, for the numbers that count different things, what each counts (the same word «требования» is not the same unit)."""
    words = f"{_COVERAGE_WORDS[value]}; это не охват требований кейсами" if key == "coverage" and value in _COVERAGE_WORDS else _COUNT_WORDS.get(key)
    return f"- {key}: {_dash(_REVIEW_VERDICT.get(value, value) if key == 'review_verdict' else value)}" + (f" — {words}" if words else "")


def _review_line(report: Mapping[str, Any]) -> str | None:
    """The line about the review of the cases — who read them and in how many rounds: for a partly accepted set always, for a whole one only where the rework was read again."""
    acc = report.get("acceptance")
    if not acc:
        return None
    rework, state = acc.get("rework"), report.get("reviewer_isolation_state")
    who = None if state is None else "в свежем контексте (заявил агент)" if state == "verified" and (rework or {}).get("independent", True) else "в той же сессии (SELF)"  # None: the report has no word to say
    reviewed = bool(rework and rework["state"] == "reviewed")
    if acc["outcome"] != "PARTIAL":
        return f"Ревью: {who + ', ' if who else ''}2 круга: весь набор, затем только доработанный кейс." if reviewed else None
    return f"Ревью: {who + ', ' if who else ''}" + ("2 круга: весь набор, затем только доработанный кейс." if reviewed else "1 круг: весь набор.")


def _acceptance_lines(report: Mapping[str, Any], under: Sequence[str] = (), review: bool = True) -> list[str]:
    """The «Итог» block at the top: the outcome of the review in a line, the warning when the reviewer missed a control error and, for a partial
    acceptance, the numbers, the files to work with and the requirements left without a case.  *under*: the lines that stand straight under the first one (the words of ``pult.build``);
    *review*: whether the line about the review stands here (the report puts it under «О прогоне»)."""
    from tools.publish_test_case_bundle import plural
    from tools.case_projections import escape_inline

    under = [*report.get("defect", []), *_record_lines(report), *under]  # a run of a test from a defect says first what the test says of it
    acc = report.get("acceptance")
    if not acc:
        scope = _scope_headline(report)
        return [*(["## Итог", ""] if under else []), *(scope[:-1] if under else scope), *under, *([""] if under else []), *_label_lines(report), *([*report["triage"], ""] if report.get("triage") else [])]  # no review (a set the review could not hold): the scope and the warning of the numbers still stand first
    total, accepted, removed, rework = acc["generated"], acc["accepted"], acc["removed"], acc.get("rework")
    left, tests = total - accepted, _tests_clause(report)  # the cases not in the set
    done = (report.get("counts") or {}).get("completion") is not None  # a closed run has its terminal result; an open one is not called accepted
    if acc["outcome"] == "ACCEPTED_WHOLE":
        after = f" ({rework['accepted']} — после доработки)" if rework and rework["accepted"] else ""
        head = f"**Кейсы: принято {total} из {total}{after}. {tests}**" if tests else f"**ПРИНЯТ: {total} из {total} кейсов{after}.**" if done else f"**Прогон не завершён. Кейсы: принято {total} из {total}{after}.**"
    elif acc["outcome"] == "PARTIAL":
        state = rework["state"] if rework else ""
        words = {"reviewed": ("кейс не прошёл ревью после доработки и в набор не вошёл", "кейса не прошли ревью после доработки и в набор не вошли", "кейсов не прошли ревью после доработки и в набор не вошли")}.get(
            state, ("кейс не дорабатывался", "кейса не дорабатывались", "кейсов не дорабатывались"))
        said = f"Доработка {left} {'кейса' if left % 10 == 1 and left % 100 != 11 else 'кейсов'} не завершена." if state == "unfinished" else f"{left} {plural(left, *words)}."
        head = ((f"**ПРИНЯТ ЧАСТИЧНО: {accepted} из {total} кейсов.**" if done else f"**Прогон не завершён. Кейсы: принято {accepted} из {total}.**") + f" {said} {tests}").rstrip()
    elif acc["reason"] == "OVER_SHARE":
        head = f"**ТРЕБУЕТ ДОРАБОТКИ:** отклонено {removed} из {total} кейсов — больше допустимого ({acc['share']} %)."
    else:
        head = "**ТРЕБУЕТ ДОРАБОТКИ:** замечание ревьюера относится ко всему набору."
    lines = ["## Итог", "", *_scope_headline(report)[:-1], head, *under, ""]  # no blank line between the scope and the first line: the page line is still among the first ten lines
    if acc["outcome"] == "REWORK" and (sent_back := (acc.get("files") or {}).get("rejected")):
        lines += [f"Кейсы с замечаниями — `{sent_back.partition(',')[0]}`: прочтите их, поправьте документ, если дело в нём, и скажите агенту начать новый прогон.", ""]
    for told in (line for line in report.get("openspec_scope") or [] if line.startswith((NEIGHBOURS, GONE))):  # what the person does by hand after the set: at the top, not among the lines of the scope alone
        lines += [escape_inline(told), ""]
    lines += [escape_inline(line), ""] if (line := next((line for line in report.get("openspec_scope") or [] if line.startswith(PARTIAL)), None)) else []  # never a clean «ПРИНЯТ» with a scope not whole
    one = _one_cause(report)
    stats, kinds = report.get("execution_stats") or {}, report.get("failure_kinds") or {}
    all_failed = bool(stats.get("total")) and stats.get("failed", 0) + stats.get("errors", 0) >= stats["total"]
    set_up = " Если адрес и доступ верны, дело может быть в подготовке тестов." if all_failed and kinds.get("setup", 0) * 2 > stats["total"] else ""  # every test failed and most of them in the set-up
    if one:
        lines += [f"**Одна причина у {one['count']} из {len(report['quarantine'])} упавших автотестов: {escape_inline(one['cause'])}.** Похоже, это одно расхождение, "
                  f"а не {one['count']} дефектов — разберите её первой: сверьте, что отвечает приложение, что написано в документе и что проверяет тест."
                  + (f" Автотесты ходят в стенд: {address}.{set_up}" if (address := _stand_address(report)) and not stats.get("passed") else ""), ""]
    elif (address := _stand_address(report)) and all_failed:
        lines += [f"**Упали все автотесты ({stats['total']}).** Автотесты ходят в стенд: {address}.{set_up}", ""]
    lines += _flaky_lines(report)
    lines += _repair_lines(report)
    lines += [*report["triage"], ""] if report.get("triage") else []
    if report.get("quarantine"):
        kinds_said = ("вид падения: «проверка» — не совпала проверка, возможный дефект приложения; «подготовка» — проверка кейса не выполнялась: на подготовительный запрос пришёл "
                      "не тот ответ; причина — данные, доступ, адрес стенда или само приложение, прочтите ответ в тексте падения; «исключение в коде проекта» — тест дошёл до приложения, "
                      "оно бросило исключение, место названо; «исключение в коде теста» — тест упал вне проверки: чаще ошибка самого теста, но так же выглядит и неожиданный ответ "
                      "приложения — прочтите текст падения; "
                      + ("«стенд не ответил» — тест не получил ответа приложения (нет соединения или время вышло): адрес, доступ, связь; " if (report.get("failure_kinds") or {}).get("stand") else "")
                      + "«неясно» — по трассе не определить"
                      if report.get("failure_kinds") else
                      "вид падения: assertion_failed — не совпала проверка, возможный дефект приложения; error — исключение при выполнении, чаще ошибка теста или окружения")
        lines += ["Находки: тесты упали при запуске, это расхождения кода с требованиями или ошибки самих тестов — разберите каждый (список — в разделе «Находки»; "
                  f"{kinds_said}). "
                  "Тесты остались в проекте активными, поэтому обычная сборка проекта красная, пока находки не разобраны. Исключить их из сборки одной строкой: "
                  "Maven — `-DexcludedGroups=test-skills-finding` (не действует, если в `pom.xml` свой `excludedGroups`); pytest — `-m \"not test_skills_finding\"` (при `--strict-markers` зарегистрируйте метку строкой `markers = test_skills_finding` в pytest.ini или pyproject.toml); "
                  "Gradle — только строкой `excludeTags 'test-skills-finding'` в `useJUnitPlatform` файла `build.gradle`: ключа командной строки нет.", ""]
    canaries = report.get("review_canaries") or {}
    if canaries.get("status") in {"WEAK", "UNRELIABLE"}:
        lines += [f"> **Внимание: ревьюер пропустил {canaries['seeded'] - canaries['caught']} из {canaries['seeded']} контрольных ошибок**, которые код подложил для проверки его внимательности.",
                  "> Ревью могло пропустить и настоящие ошибки — просмотрите принятые кейсы внимательнее перед импортом.", ""]
    if acc["outcome"] == "PARTIAL" and removed * 100 > acc.get("share_set", acc["share"]) * total:  # the rework left more out than the limit allows
        lines += [f"> Не вошло больше допустимого: {removed} из {total} (предел {acc.get('share_set', acc['share'])} %) — принятые кейсы просмотрите внимательнее перед импортом.", ""]
    lines += _label_lines(report)
    said = _review_line(report) if review else None
    if acc["outcome"] != "PARTIAL":
        return lines + ([said, ""] if said else []) + (["Файлы для работы:", *_zephyr_bullets(report, acc), *_collection_bullets(report), ""] if acc["outcome"] == "ACCEPTED_WHOLE" and report.get("zephyr_file") else [])
    gaps, files, kept = acc["coverage_gaps"], acc["files"], acc.get("restored") or []  # kept: the cases of the CSV the export has as the human wrote them
    names = [f"{row['key'] or 'Key нет'} (строка {row['row']})" for row in kept]
    rework = rework if rework and rework["state"] != "not_started" else None  # nothing was sent back: the three rows of V6
    first = rework["accepted_first"] if rework else accepted
    lines += ["| | Кейсов |", "|---|---|", f"| Сгенерировано | {total} |", f"| Принято в первом круге ревью | {first} |",
              *([f"| Отклонено и отправлено на доработку | {rework['sent']} |", f"| Принято после доработки | {rework['accepted']} |"] if rework else []),
              f"| Не принято (вынесено отдельно) | {left} |", "",
              *([said] if said else []),
              (f"Пробелы покрытия: {len(gaps)} {plural(len(gaps), 'требование осталось', 'требования остались', 'требований остались')} без принятого кейса — см. «Пробелы покрытия»." if gaps
               else ("Из-за ревью ни одно требование без кейса не осталось" if acc.get("awaiting") or report.get("requirement_labels") else "У каждого требования остался принятый кейс")
               + "; какие проверки ушли с отклонёнными — смотрите в файле не принятых кейсов."),
              *([f"Из CSV отклонено ревью и вошло в выгрузку прежним: {', '.join(names)}; коды замечаний: {', '.join(sorted({code for row in kept for code in row['codes']})) or '—'}."] if kept else []), "",
              "Файлы для работы:", *_zephyr_bullets(report, acc, kept), *_collection_bullets(report), f"- Набор для чтения: {files['set']}",
              f"- Не принятые кейсы — не импортировать: {files['rejected']}", "- Вопросы аналитику: questions-for-analyst.md", ""]
    if gaps:
        lines += ["## Пробелы покрытия", "", "| Требование | Почему нет кейса | Что сказал ревьюер |", "|---|---|---|",
                  *(f"| {row['requirement']} | Его покрывали только отклонённые кейсы: {', '.join(f'ТК-{label}' for label in row['labels'])} | "
                    + (escape_inline(", ".join(row["codes"])) + " (текст — в файле набора)" if row["codes"] else "—") + " |" for row in gaps), ""]
    return lines


COVERAGE_TITLE = "## Покрытие существующими тестами (по тексту тестов)"
COVERAGE_NOTE = ("Оценка по тексту тестов проекта, тесты не запускались. «Назван тестами» — класс или адрес прямо упомянут в тесте; "
                 "класс может проверяться и косвенно, через другой класс.")
COVERAGE_COLUMNS = "| Класс или адрес | Тестов, прямо называющих | Проверяемые исходы | Связанные требования |"
CONTRACT_COLUMNS = "| Адрес | Коды ответа в контракте | Проверены тестами проекта | Тестов |"
CONTRACT_ROWS = 100


def _some(items: list[str], shown: int) -> str:
    return ", ".join(items[:shown]) + (f" и ещё {len(items) - shown}" if len(items) > shown else "")


def _code_span(text: str) -> str:
    """``text`` as one Markdown code span whatever backticks it holds: the fence is one backtick longer than the longest run in it (CommonMark)."""
    run = max((len(found) for found in re.findall(r"`+", text)), default=0)
    return f"`{text}`" if run == 0 else f"{'`' * (run + 1)} {text} {'`' * (run + 1)}"


def _contract_lines(table: Mapping[str, Any]) -> list[str]:
    """«По контракту»: the texts approved by the user on 26.11 (v09/coverage-contract-plan.md §2); the rows without a test, then those the
    tests disagree with, then by name, at most ``CONTRACT_ROWS``."""
    from tools.publish_test_case_bundle import plural
    from tools.case_projections import escape_inline

    rows, unread, extra = table["rows"], table["unread"], table["extra"]
    cell = lambda row: (", ".join(row["checked"]) or "—") + (f" (тесты ждут {', '.join(row['extra'])} — не из контракта)" if row["extra"] else "")  # noqa: E731
    address = lambda row: escape_inline("`" + row["endpoint"] + "`")  # noqa: E731
    rest = len(rows) - CONTRACT_ROWS
    return [f"### По контракту {_code_span(table['path'])}", "",
            f"адресов без единого теста: {table['untested']} из {table['endpoints']}", "",
            f"проверенных пар «адрес + код ответа»: {table['checked_pairs']} из {table['pairs']}", "",
            f"тесты ждут код ответа, которого нет в контракте: {extra} {plural(extra, 'адрес', 'адреса', 'адресов')}", "",
            *([f"в контракте не прочитано: {unread} {plural(unread, 'место', 'места', 'мест')} ($ref на весь путь, ответы в одну строку) — "
               "эти адреса в таблице без кодов", ""] if unread else []),
            CONTRACT_COLUMNS, "|---|---|---|---|",
            *(f"| {address(row)} | {', '.join(row['codes']) or '—'} | "
              f"{escape_inline(cell(row))} | {row['tests']} |" for row in rows[:CONTRACT_ROWS]),
            *([f"ещё {rest} {plural(rest, 'адрес', 'адреса', 'адресов')}"] if rest > 0 else []), ""]


def _coverage_lines(report: Mapping[str, Any]) -> list[str]:
    """«Покрытие существующими тестами»: the texts approved by the user on 26.11 (v09/coverage-map-plan.md §2, v09/coverage-contract-plan.md §2)."""
    from tools.case_projections import escape_inline

    found = report.get("existing_coverage")
    if not found or not (found.get("rows") or found.get("contracts") or found.get("unreadable_contracts")):
        return []
    lines = [COVERAGE_TITLE, "", COVERAGE_NOTE, ""]
    if found.get("rows"):
        unnamed = found["unnamed"]
        lines += [f"требований, у которых ни один связанный класс не назван тестами: {len(unnamed)} из {found['linked']}"
                  + (f" ({_some(unnamed, 10)})" if unnamed else ""), "",
                  COVERAGE_COLUMNS, "|---|---|---|---|",
                  *(f"| {escape_inline(row['key'])} | {row['tests'] or '—'} | {escape_inline(', '.join(row['outcomes'])) or '—'} | "
                    f"{_some(row['requirements'], 5) or '—'} |" for row in found["rows"]), ""]
    for table in found.get("contracts") or []:
        lines += _contract_lines(table)
    for unread in found.get("unreadable_contracts") or []:  # the line approved by the user on 26.11 (v09/coverage-contract-plan.md §8)
        lines += [f"### По контракту {_code_span(unread['path'])}", "", f"контракт не прочитан: {unread['reason']} — таблицы по нему нет", ""]
    return lines


_QUIET = ("STEP_OUTPUT_LARGE", "CV_DATA_MISMATCH")  # a measure of ours and a hint for the reviewer: nothing in them is for the person to do, and they stood in nine reports of ten; ``report.json`` keeps them


def _warning_line(code: str, report: Mapping[str, Any]) -> str:
    """A line of «Предупреждения»; a weak or unreliable review says how many control errors of its view it caught (the numbers of the run, not a guess)."""
    canaries = report.get("review_canaries") or {}
    if code == "CV_PARAPHRASED" and (found := report.get("paraphrase")) and (line := _paraphrase_line(found["verbatim"], found["total"])):
        return line  # the line carries its own words, as the numbers are the run's
    if code in {"REVIEW_UNRELIABLE", "REVIEW_WEAK"} and type(canaries.get("seeded")) is int and type(canaries.get("caught")) is int:
        counted = f"поймано {canaries['caught']} из {canaries['seeded']}" if code == "REVIEW_UNRELIABLE" else f"пропущено {canaries['seeded'] - canaries['caught']} из {canaries['seeded']}"
        return f"- {code}: {counted} контрольных ошибок (канареек) в виде ревьюера — {_WARNING_TEXT[code]}"
    return f"- {code}: {_WARNING_TEXT[code]}" if code in _WARNING_TEXT else f"- {code}"  # a code that carries its words is the line as it is


def _carried_line(row: Mapping[str, Any]) -> str:  # the text the user approved
    return (f"- Перенесено без переписывания: {row['carried']} из {row['cases']} кейсов — их требования и строки документов, по которым написаны проверки, не изменились "
            f"(прогон {row['run_id'][:8]}, генератор — {row['models']}). Написано заново: {row['cases'] - row['carried']}. Ревью — всего набора.")


def _operation_lines(row: Mapping[str, Any]) -> list[str]:
    """Of the cases carried, those whose operation is described by a line the edit changed: the reviewer is told of them (``CV_CARRIED_OPERATION``)."""
    return [f"- У {row['operation_cases']} из них изменилась строка, по которой описана операция: ревьюеру они названы."] if row.get("operation_cases") else []


def _page_names(report: Mapping[str, Any]) -> Mapping[str, str]:
    """requirement id -> its number on the page, where the report has a page: a requirement is called by one name in the report, the page and the questions."""
    return (((report.get("page") or {}).get("facts") or {}).get("said") or {}).get("SREQ-") or {}


def _fewer_lines(row: Mapping[str, Any], names: Mapping[str, str] | None = None) -> list[str]:
    """The requirements that have fewer cases than they had (``CV_CARRIED_COUNT``), by the number the page gives them (the number their document gives where there is no page): the first ten with the counts, the rest counted."""
    names = names or {}
    shown = [f"{names.get(item.get('id'), item['requirement'])} (было {item['was']}, стало {item['now']})" for item in (row.get("fewer") or [])[:carry.REQUIREMENTS_SHOWN]]
    more = row.get("fewer_count", len(shown)) - len(shown)
    return [f"- Кейсов стало меньше у требований: {', '.join(shown)}" + (f" и ещё {more}" if more > 0 else "") + " — проверьте, всё ли нужное покрыто."] if shown else []


def _unmet_lines(row: Mapping[str, Any], names: Mapping[str, str] | None = None) -> list[str]:
    """What the generator of a mixed batch was told the batch lacks and did not write (``unmet``): a kind of case of a requirement, a canonical requirement without a case —
    the first of them, the rest counted.  The reviewer reads the same (``CV_CARRIED_KIND``)."""
    names = names or {}
    shown = [f"{names.get(item.get('id'), item['requirement'])} (нет кейса вида {item['kind']})" if "kind" in item
             else f"{'пункт требования ' + names[item['id']] if item.get('id') in names else item['creq']} (нет ни одного кейса)" for item in row.get("unmet") or []]
    more = row.get("unmet_count", len(shown)) - len(shown)
    return [f"- Генератору сказали, чего не хватает пачке, и он это не написал: {', '.join(shown)}" + (f" и ещё {more}" if more > 0 else "") + "."] if shown else []


_REUSED_KINDS = (("context-marker:", "разметка"), ("tc-generator:", "пачки кейсов"), ("tc-reviewer:", "ревью кейсов"), ("tc-to-autotest:", "автотесты"))


_cases = carry.cases_said


def _how_many(cases: int, numbers: int | None) -> str:
    """The cases of a CSV; where the document of cases shows them under fewer numbers (a group of parameters is one number) both counts are said."""
    if numbers is None or numbers == cases:
        return _cases(cases)
    return f"{_cases(cases)} в CSV; в документе кейсов они под {numbers} {'номером' if numbers % 10 == 1 and numbers % 100 != 11 else 'номерами'}"


def _in_order(labels: Sequence[str]) -> list[str]:
    """The numbers ``ТК-n`` once each, by n."""
    return sorted(dict.fromkeys(labels), key=lambda label: int(number) if (number := label.rpartition("-")[2]).isdigit() else 0)


ZEPHYR_HEAD = "## Что делать в Zephyr"


def _zephyr_lines(carried: Mapping[str, Any], found: Mapping[str, Any] | None = None) -> list[str]:
    """What to do in Zephyr after a repeat, first of all (the texts of the plan of 17.12): the package does not know whether the earlier set is loaded, so it says what to load either
    way; the earlier set and this one lie under one name (the same document, the same revision), so the earlier one is named by its run and the day it ended, this one as the set of this
    run.  The cases of the earlier set are named by their number in its document of cases — to archive where their requirements are gone, to check where new ones stand in their
    place, where they checked a removed requirement too, or where they are not in the new set; nothing is deleted for the person, and no id of the package is in the text.  A line says
    only what the code counted: a path only where the file lies, «written anew» only where something was."""
    from tools.zephyr_template_export import NEW_CHANGED, files_to_load, not_built_words  # the words and the decision of the template, as finish and ready say them

    choice = (found or {}).get("choice")
    if choice and choice["state"] == "broken":
        return [ZEPHYR_HEAD, "", f"- {choice['words']}", ""]
    carried = case_selection.as_chosen(carried, choice)
    full = carried.get("csv_file")
    if not full:
        return []
    labels, new_file, new_cases = carried.get("anew_labels") or [], carried.get("new_file"), carried.get("new_cases", 0)
    whole, new = full, new_file  # the files to load: the key decides them (``files_to_load``) — by the template where it is set
    if found:
        to_whole, to_new = files_to_load(found)
        whole, new = PurePosixPath(to_whole).name, PurePosixPath(to_new).name if to_new and new_file else new_file
    loaded = f"Набор прошлого прогона ({carry.earlier_said(str(carried['run_id']), carried.get('previous_day'))}) уже загружен"
    if new_file:
        first = f"- {loaded} — загрузите только новое: {new} ({_how_many(new_cases, len(labels) or None)})."
    elif new_cases:  # the file does not lie in the run (or is not the one the package wrote): the cases are named by their numbers
        first = (f"- {loaded} — загрузите только новое: {carry.case_numbers_said(labels) if labels else _cases(new_cases)} из {whole}."
                 + (f" {NEW_CHANGED.format(name=carried['new_changed'])}" if carried.get("new_changed") else ""))
    else:
        first = f"- {loaded} — новых кейсов нет, загружать нечего."
    lines = [ZEPHYR_HEAD, "", first,
             f"- Не загружали — загрузите весь набор этого прогона: {whole} ({_how_many(carried['csv_cases'], carried.get('csv_numbers'))})." + (" Оба файла сразу не грузите: будут дубли." if new_file else "")]
    if found and found["state"] == "set":
        lines.append(f"- {not_built_words(found, lambda path: PurePosixPath(path).name)}")
    if choice:
        lines.append(f"- {_choice_words(choice)}")

    def said(head: str, numbers: Sequence[str], many: str, one: str) -> str:
        return f"- {head}: {carry.case_numbers_said(numbers)} прошлого набора — {one if len(numbers) == 1 else many}"

    gone, with_removed = carried.get("gone") or [], carried.get("with_removed") or []
    replaced, absent = (carried.get("replaced") or [], carried.get("absent") or []) if new_cases else ([], _in_order([*(carried.get("replaced") or []), *(carried.get("absent") or [])]))  # nothing written anew: a case that does not stand is not in the new set, and that is all the code knows
    for head, numbers, many, one in (
            ("Уберите в архив", gone, "их требований в документе больше нет.", "его требования в документе больше нет."),
            ("Проверьте", replaced, "вместо них написаны новые. Лишние уберите в архив.", "вместо него написаны новые. Лишний уберите в архив."),
            ("Проверьте", with_removed, "в новом наборе их нет: они проверяли и удалённое требование. Не нужны — уберите в архив.", "в новом наборе его нет: он проверял и удалённое требование. Не нужен — уберите в архив."),
            ("Проверьте", absent, "в новом наборе их нет. Лишние уберите в архив.", "в новом наборе его нет. Лишний уберите в архив.")):
        if numbers:
            lines.append(said(head, numbers, many, one))
    if gone or replaced or with_removed or absent:
        earlier = f"по документу кейсов прогона {str(carried['run_id'])[:8]}" + (f": .pilot-runs/{carried['run_id']}/published/{carried['previous_file']}" if carried.get("previous_file") else "")  # the file is named where it lies in the folder of the earlier run
        lines += ["", f"Номера прошлого набора — {earlier}. Не удаляйте кейсы: вместе с ними пропадёт история запусков.", ""]
    return [*lines, "- Нужно сохранить прежние ключи Zephyr — повторяйте по выгрузке (--cases).", ""]


def _anew_line(carried: Mapping[str, Any], names: Mapping[str, str] | None = None) -> str:
    """What was written anew — by the numbers of the document of cases, never the ids of the package — and the requirements by the number of the page (of their document where there is no page)."""
    anew, numbers, names = carried.get("anew") or [], carried.get("anew_labels"), names or {}
    ids = carried.get("changed_ids") or []
    changed = list(dict.fromkeys(names[item] for item in ids)) if ids and len(ids) == len(carried.get("changed") or []) and all(item in names for item in ids) else carried.get("changed")
    written = f"{carry.case_numbers_said(numbers)} ({len(anew)})" if anew and numbers else _cases(len(anew)) if anew else "ничего"
    said = [f"Написано заново: {written}", *(f"{head}: {carry.said_list(items)}" for head, items in (("Изменены требования", changed), ("Удалены требования", carried.get("removed"))) if items),
            *(f"Удалено не меньше {row['count']} из: {carry.said_list(row['of'])}" for row in carried.get("removed_among") or ())]
    return "- " + ". ".join(said) + "."


def _repeat_lines(report: Mapping[str, Any]) -> list[str]:
    """What a repeat took and what it wrote anew — from the records of this run, the earlier run read only for the numbers of its cases.  A carry by groups: the part «Подробнее о повторе» —
    the approved line, what was written anew and the requirements that changed or are gone, what the reviewer was told; a marker or a whole run taken: where from and what.  A run that takes nothing: none."""
    carried = report.get("carried_cases")
    if (added := report.get("complement")) and "added" in added:
        names = _page_names(report)
        return _added_lines(added, names, _unmet_lines(carried, names) if carried else [])
    if carried:  # a requirement that was dropped writes nothing anew, and its cases stay in Zephyr: the lines are there whatever was written
        names = _page_names(report)
        return ["## Подробнее о повторе", "", _carried_line(carried), *_operation_lines(carried), _anew_line(carried, names), *_fewer_lines(carried, names), *_unmet_lines(carried, names), ""]
    reused = [row for row in report["model_calls"] if row.get("by") == "reuse" and row.get("reused_from")]
    if not reused:
        return []
    kinds = [word for prefix, word in _REUSED_KINDS if any(str(row["stage"]).startswith(prefix) for row in reused)]
    whence = sorted({str(row["reused_from"])[:8] for row in reused})
    left = " (из оставленного прогона, ревью не было)" if any(row.get("reused_left") for row in reused) else ""
    return [f"- Повтор: из {'прогона' if len(whence) == 1 else 'прогонов'} {', '.join(whence)} взято без вызова модели — {', '.join(kinds)}{left}."]


def _added_lines(added: Mapping[str, Any], names: Mapping[str, str], unmet: Sequence[str]) -> list[str]:
    """The part «Дополнение» of the report: what was added and the gaps it closes (the code's count), who accepted what, the notes of the review to the base."""
    from tools.case_projections import escape_inline  # lazy: of the section of a complement

    source, labels = added["from"][:8], added.get("labels") or []
    lines = [f"- Дописаны по вашей просьбе: {len(labels)} ({carry.said_list(labels)}). Прежние кейсы прогона {source} ({added['kept']}) взяты как есть." if labels
             else f"- {complement.nothing_added(added)}", f"- {added['review']}"]
    closed = [f"{label} — {', '.join(complement.gap_words(added['closes'][case_id], names))}" for case_id, label in zip(added["added"], labels) if case_id in added["closes"]]
    if closed:
        lines.append(f"- Закрывают пропуски (дописанных с названной причиной: {len(closed)} из {len(labels)}): {escape_inline('; '.join(closed[:carry.REQUIREMENTS_SHOWN]))}" + (f" и ещё {len(closed) - carry.REQUIREMENTS_SHOWN}." if len(closed) > carry.REQUIREMENTS_SHOWN else "."))
    if notes := added.get("base_notes"):
        lines += ["- Замечания ревью к основе (набор из-за них не менялся):", *(f"  - {escape_inline(note)}" for note in notes)]
    return ["## Дополнение", "", *lines, *unmet, ""]


def _taken_whole(calls: Sequence[Mapping[str, Any]]) -> str | None:
    """The run whose set of cases this one took whole (``carry.taken_whole``, which ``finish`` and ``status`` judge by too), from the model calls of the report; else None."""
    return carry.taken_whole(calls)


def _reused_set(project: Path, root: Path, attempt_id: Any, document: Mapping[str, Any] | None, calls: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """What the report of a repeat of the whole set says of it (``_whole_zephyr_lines``): the earlier run and the day it ended, the file of the set in the folder and how many cases it has;
    None where the run took no whole set or has no accepted one."""
    source = _taken_whole(calls)
    if not source or not attempt_id or not isinstance(document, Mapping) or not document.get("test_cases"):
        return None
    from tools.orchestrate_test_case_revision import published_dir, shown_numbers  # the review is above this module: loaded for a repeat of a whole set

    try:
        full = f"{document['document_id']}.r{document['revision']}.zephyr-scale.csv"
        there = (published_dir(root) / full).is_file()
        numbers = {item for item in shown_numbers(root, str(attempt_id), document).values()}
    except (KeyError, OSError, TypeError, ValueError):
        there, numbers = False, set()
    return {"run_id": source, "previous_day": carry.ended_on(project, project / ".pilot-runs" / source), "csv_cases": len(document["test_cases"]),
            **({"csv_file": full} if there else {}), **({"csv_numbers": len(numbers)} if numbers else {})}


def _whole_zephyr_lines(report: Mapping[str, Any]) -> list[str]:
    """What to do in Zephyr after a repeat that took the whole set of the earlier run: it is the same set, so where it is loaded nothing is to load (a second load makes duplicates), and where it
    is not, this file — the file by the template where the template is set (``files_to_load``)."""
    taken = report.get("reused_set")
    if not taken:
        return []
    from tools.zephyr_template_export import files_to_load, not_built_words  # the decision and the words of the template, as finish and ready say them

    found = report.get("zephyr_file")
    choice = (found or {}).get("choice")
    if choice and choice["state"] == "broken":
        return [ZEPHYR_HEAD, "", f"- {choice['words']}", ""]
    earlier = carry.earlier_said(str(taken["run_id"]), taken.get("previous_day"))
    returned = files_to_load(found)[1] if choice and choice["state"] == "applied" else None  # cases the choice of the earlier run had kept out are back: they are not in Zephyr
    lines = [ZEPHYR_HEAD, "", f"- Набор прошлого прогона ({earlier}) уже загружен — загрузите только возвращённое: {PurePosixPath(returned).name} ({_how_many(choice['new'], None)})."
             if returned else "- " + carry.WHOLE_TAKEN.format(earlier=earlier)]
    if taken.get("csv_file"):
        name = PurePosixPath(files_to_load(found)[0]).name if found else taken["csv_file"]
        count = _how_many(choice["kept"], None) if choice and choice["state"] == "applied" else _how_many(taken["csv_cases"], taken.get("csv_numbers"))
        lines.append(f"- Не загружали — загрузите набор этого прогона: {name} ({count}).")
    if choice:
        lines.append(f"- {_choice_words(choice)}")
    if found and found["state"] == "set":
        lines.append(f"- {not_built_words(found, lambda path: PurePosixPath(path).name)}")
    return [*lines, ""]


def _carried_part(report: Mapping[str, Any]) -> list[str]:
    """The two parts of the report of a repeat that carries, straight after the sum — what to do in Zephyr, what the package did."""
    return [*_zephyr_lines(report["carried_cases"], report.get("zephyr_file")), *_repeat_lines(report)]


def _paraphrase_line(verbatim: int, total: int) -> str | None:
    """The warning of the report of the first run: a document the marking mostly retold is carried badly after an edit (under 80 % of the requirements word for word; «большую часть» under 50 %)."""
    if not total or verbatim * 100 >= total * 80:
        return None
    part = "большую часть кейсов" if verbatim * 2 < total else "часть кейсов"
    return (f"- После правки документа {part} придётся писать заново: дословно в документе стоят {verbatim} из {total} требований, остальные разметка пересказала. "
            "Нумерованные пункты («REQ-1. …») переносятся лучше связного текста.")


def _own_tests_line(count: int) -> str:
    return f"- В проекте с прошлых прогонов лежат тесты пакета: {count} — обычная сборка запустит их вместе с новыми, счёт пакета — только новые."


LARGEST_STEP_NOTE = "Это размер входа шагов пакета, а не расход сессии: настоящие токены показывает ваша программа."


def _largest_step_lines(totals: Mapping[str, Any]) -> list[str]:
    """The line under the numbers: how big the biggest step of the run was against the window (nothing of the share when the window is switched off); the note that the size
    is the package's own, not the tokens the session spent."""
    window, size = totals.get("window_bytes"), totals.get("largest_step_bytes")
    if not isinstance(size, int):
        return []
    if not window:
        return [LARGEST_STEP_NOTE, ""]
    return [f"Самый крупный шаг модели — {round(100 * size / window)} % окна ({totals['largest_step_stage']}, вход с ролью {size // 1000} КБ из {window // 1000} КБ). {LARGEST_STEP_NOTE}", ""]


def _page_lines(report: Mapping[str, Any]) -> list[str]:
    page = report.get("page") or {}
    if "check" in page:
        lines = ["Это прогон проверки: кейсов для Zephyr он не создаёт.", *([page["summary"], *page["notes"]] if "summary" in page else []),
                 *([check_run.STALE] if page.get("stale") else []),
                 *([check_page.HIDDEN_LINES.format(page["hidden"])] if page.get("hidden") else [])]
        if "html" in page:
            lines.append(f"Страница проверки: {page['html']} — откройте в браузере. В ней тексты вашего документа: за пределы компании не отправляйте.")
        if page["check"] == "cases":
            lines.append(f"Ответ проверки: {page['answer']} — тот же ответ обычным текстом." if "answer" in page else "Ответа проверки ещё нет.")
        return lines
    if "file" in page:
        return [f"Страница приёмки: {page['file']} — откройте в браузере. В ней тексты вашего документа: за пределы компании не отправляйте."]
    if "error" in page:
        return [f"Страница приёмки не собрана: {page['error']}."]
    if "none" not in page:
        return []
    reasons = (((page.get("facts") or {}).get("summary") or {}).get("trust") or {}).get("reasons") or []
    return ["Страницы приёмки нет: набор ещё не проверен." if any(row.get("code") == "NOT_REVIEWED" for row in reasons) else "Страницы приёмки нет: набор не принят."]  # the words of ``pult.build``: the review gave no verdict


ORDER_NUMBERS = "Номера «№» здесь — счёт пакета по порядку, а не номера пунктов документа."
ANSWERS_ANEW = "Отвечайте прямо в документе, в строке требования. Файл ответов otvety.md тоже подойдёт, но тогда все кейсы напишутся заново."


def rewrite_words(verbatim: int, total: int) -> str | None:
    """Said where the person is offered to answer, of a document the marking mostly retold (``_paraphrase_line``): what an answer costs."""
    if not total or verbatim * 100 >= total * 80:
        return None
    part = "большую часть кейсов" if verbatim * 2 < total else "часть кейсов"
    return f"Если впишете ответы в документ, {part} придётся писать заново, а через файл ответов otvety.md — все."


MAIN_QUESTIONS = " Тексты — в начале questions-for-analyst.md."
PAIRS_LISTED = " Список — в начале questions-for-analyst.md."  # beside the line of the code: the disagreements are the first section of the file
OTHER_QUESTIONS = " Остальное — в questions-for-analyst.md."


def _first_lines(report: Mapping[str, Any]) -> list[str]:
    """The lines of «Итог» under the first one, in the words and numbers ``pult.build`` gives (the page says the same): the cases (can they be trusted), the run where it has more to say than the
    first line (a partly accepted set; tests written and not run yet), the code, the main questions, the page.  A run whose page was not built has the line of the page only."""
    facts = (report.get("page") or {}).get("facts") or {}
    summary, data = facts.get("summary") or {}, facts.get("data")
    result, asked = (data or {}).get("result") or {}, summary.get("questions") or {}
    lines = [*(report.get("named_empty") or ()), *([summary["trust"].get("short") or summary["trust"]["line"]] if summary.get("trust") else [])]  # what the human named and nothing was taken from stands first (C12)
    if result.get("state") == "partial" or (result.get("state") == "open" and summary.get("tests_state") == "pending"):
        lines.append(f"{result['line']}.")
    code = summary.get("code") or {}
    lines += [code["line"] + (PAIRS_LISTED if report.get("analyst_pairs") and code.get("divergences") else "")] if code.get("line") else []
    lines += [code["by_hand"]] if code.get("by_hand") else []
    lines += [asked["line"] + (MAIN_QUESTIONS if asked["top"] else OTHER_QUESTIONS if report.get("analyst_file") and "questions-for-analyst.md" not in asked["line"] else "")] if asked.get("line") else []
    return [*lines, *_page_lines(report)]


def _covered(spans: Sequence[tuple[datetime, datetime]]) -> float:
    """The seconds the spans cover together: what runs at once counts once."""
    total, reached = 0.0, None
    for start, end in sorted(spans):
        start = start if reached is None or start > reached else reached
        if end > start:
            total += (end - start).total_seconds()
        reached = max(end, start)
    return total


def _spent(steps: Sequence[Mapping[str, Any]]) -> tuple[dict[str, float], float | None, float]:
    """``({phase: seconds}, seconds of the run, seconds of its breaks)`` of the steps of a report: batches written at once count once, a revision inside the review counts in
    the generation and not in the review, the run lasts from its first event to the close of the attempt (to the last event while it is open), and a silence over an hour
    is a break — no time of a phase or of the run."""
    events = sorted(({"seq": row.get("seq"), "event_type": row.get("event"), "stage_instance_id": row.get("stage"), "kind": row.get("batch"), "observed_at": row.get("at")} for row in steps), key=lambda row: row["seq"])
    stamps = [moment for row in events if (moment := _time(row["observed_at"]))]
    if not stamps:
        return {}, None, 0.0
    end = _time((_find(events, "ATTEMPT_TERMINAL", last=True) or {}).get("observed_at")) or stamps[-1]
    quiet = breaks([moment.timestamp() for moment in stamps if moment <= end])

    def work(moment: datetime) -> datetime:
        return moment - timedelta(seconds=sum(max(0.0, min(moment.timestamp(), last) - first) for first, last in quiet))

    spans: dict[str, list[tuple[datetime, datetime]]] = {}
    for name, start, finish, _batch in _phase_spans(events):
        first, last = _time((start or {}).get("observed_at")), _time((finish or {}).get("observed_at"))
        spans.setdefault(name, []).extend([(work(first), work(last))] if first and last else [])
    written = spans.get("генерация", [])
    seconds = {name: _covered(spans[name]) for name in ("разметка", "генерация", "проверка", "автотесты") if name in spans}
    if "ревью" in spans:
        seconds["ревью"] = _covered([*written, *spans["ревью"]]) - _covered(written)
    return seconds, max((work(end) - work(stamps[0])).total_seconds(), 0.0), sum(last - first for first, last in quiet)


def _long_ru(seconds: float) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    return " ".join(part for part in (f"{hours} ч" if hours else "", f"{minutes} мин" if minutes else "") if part)


def _numbers_lines(report: Mapping[str, Any]) -> list[str]:
    """«Числа прогона»: how many steps, how long (the clock of the run and its phases, ``_spent``), how much the model read and wrote, how big the biggest step was against the window — numbers only, no name of a step and no path."""
    counts, totals = report.get("counts") or {}, report.get("model_totals") or (model_totals(report["model_calls"]) if report.get("model_calls") else {})
    seconds, total, broken = _spent(report.get("steps") or []) if report.get("phases") else ({}, None, 0.0)
    parts = [f"{name} {_minutes_ru(seconds[name])}" for name in ("разметка", "генерация", "проверка", "ревью", "автотесты") if name in seconds]
    rest = max((total or 0.0) - sum(seconds.values()), 0.0)  # the time outside them, the wait for the person in it
    over = sum(1 for row in report.get("step_sizes") or [] if row.get("fits") is False)
    window, biggest, reused = totals.get("window_bytes"), totals.get("largest_step_bytes"), counts.get("reused_calls") or 0
    lines = [f"Шагов модели {counts.get('model_calls')}, шагов кодом {counts.get('code_steps')}" + (f"; ещё {reused} взято из прошлого прогона без вызова модели" if reused else "") + "."]
    lines += [f"Время, мин: {'; '.join([*parts, *([f'остальное {_minutes_ru(rest)}'] if rest else [])])}; всего {_minutes_ru(total)}." + (f" Перерыв {_long_ru(broken)} не считали." if broken else "")] if total is not None else []
    lines += [f"Вход шагов модели — {round(totals['input_bytes'] / 1000)} КБ, ответы — {round(totals.get('output_bytes', 0) / 1000)} КБ" + (f"; самый крупный шаг — {round(100 * biggest / window)} % окна" if window and biggest else "")
              + (f"; шагов больше бюджета: {over}" if over else "") + "."] if isinstance(totals.get("input_bytes"), int) else []
    return lines


def _minutes_ru(seconds: float) -> str:
    return f"{seconds / 60:.1f}".replace(".", ",")


def _said_in_report(text: str, said: Mapping[str, Any] | None) -> str:
    """The report says a requirement of the run by the number of its document and a case as «ТК-n»; the canonical requirements of the tables stay (the tests and the scripts read them)."""
    return text if not said else pult.say_ids(text, said, kinds=("SREQ-", "TC-"), place=False)


def _with_main_questions(text: str, facts: Mapping[str, Any]) -> str:
    """The questions of the analyst: every id of the package said as the number of the document and its line, and the texts of the main questions straight under the title."""
    title = "# Вопросы аналитику\n\n"
    if text == NO_QUESTIONS or not facts.get("said"):
        return text
    words = facts["said"]
    for name, word in sorted((words.get("CAP-") or {}).items(), key=lambda row: -len(row[0])):  # the id of an operation ends on no digit: replaced whole
        text = text.replace(name, word)
    said = pult.say_ids(text, words, kinds=("SREQ-", "CREQ-", "EXP-", "TC-"))
    top = pult.questions_top(facts)
    if said.startswith(title) and any(row.get("plain") for row in (facts.get("data") or {}).get("requirements") or ()):
        said = title + ORDER_NUMBERS + "\n\n" + said[len(title):]
        title += ORDER_NUMBERS + "\n\n"
    if not (top and said.startswith(title)):
        return said
    body = said[len(title):]
    at = 0
    if body.startswith(PAIRS_HEADING + "\n"):  # the disagreements of the code and the document stay first
        following = body.find("\n## ")
        at = len(body) if following < 0 else following + 1
    before = body[:at].rstrip("\n")
    return title + (before + "\n\n" if before else "") + top + "\n" + body[at:]


def _choice_words(choice: Mapping[str, Any], page: bool = False) -> str:
    """The words of a choice of cases in the report: as text (a Key of the CSV of the person is one of them), the page writes it as text itself."""
    from tools.case_projections import escape_inline  # as the other human text of the report

    return choice["words"] if page else escape_inline(choice["words"])


def _carried_choice(report: Mapping[str, Any]) -> list[str]:
    """The first line of a report of a repeat that kept the cases of an earlier choice out: the words of the choice before anything else."""
    choice = (report.get("zephyr_file") or {}).get("choice")
    return [_choice_words(choice), ""] if choice and (choice["state"] == "lost" or choice["state"] == "applied" and choice["carried"]) else []


def _own_check(lines: list[str], report: Mapping[str, Any]) -> list[str]:
    """``pult.OWN_CHECK`` once, at the end of the first line that speaks of the planted errors (№ 144: the newcomers asked whether those reached their file)."""
    if (report.get("review_canaries") or {}).get("seeded"):
        for at, line in enumerate(lines):
            if "подложенн" in line or "контрольных ошибок" in line:
                return [*lines[:at], f"{line} {pult.OWN_CHECK}", *lines[at + 1:]]
    return lines


def _large_sources_line(rows: Sequence[Mapping[str, Any]]) -> str:
    """The sources a run of cases only went on without: the cases from their code are the poorer, so the report says which."""
    from tools.case_projections import escape_inline  # read only where a line has a path of the project to escape

    return f"- {large_sources_words(rows, lambda path: escape_inline(_one_line(path)))}; {LARGE_ADVICE}"


def render_markdown(report: Mapping[str, Any]) -> str:
    counts = report["counts"]
    totals = report.get("model_totals") or model_totals(report["model_calls"])
    review = _review_line(report)
    lines = [
        f"# Отчёт прогона {report['run_id']}", "", *_carried_choice(report), *_acceptance_lines(report, _first_lines(report), review=False),
        *(_carried_part(report) if report.get("carried_cases") else _whole_zephyr_lines(report)),
        "## О прогоне", "", f"Гарантия: {report['guarantee']}.", f"Время: {report['clock']}.", *([review] if review else []),
        f"- Профиль: {MODE_WORDS['cases' if report['policy_profile'] == execution_gate.CASES_ONLY else 'autotests']}", *([f"- {_test_level_line(report['test_level'])}"] if report.get("test_level") else []),
        f"- Начало: {_dash(report['started_at'])}", f"- Конец: {_dash(report['finished_at'])}",
        f"- Длительность, с: {_dash(report['duration_sec'])}", f"- Ревью: {_dash(report['review'])}", *([f"- {report['reviewer_left_out']}"] if report.get("reviewer_left_out") else []), *([REQUIREMENTS_LINE] if report.get("requirements_file") else []),
        *([f"- {report['pictures']}"] if report.get("pictures") else []),
        *([f"- Дата заголовка: {report['header_date_note']}"] if report.get("header_date_note") else []),
        *([] if report.get("carried_cases") else _repeat_lines(report)),
        *([_own_tests_line(report["own_tests_of_earlier_runs"])] if report.get("own_tests_of_earlier_runs") else []),
        *([_large_sources_line(report["large_sources"])] if report.get("large_sources") else []),
        *([f"- Результат запуска тестов: {report['execution_source']['note']} (слово команды: {report['execution_source']['challenge']})"]
          if report.get("execution_source") else []), "",
        *(["## Числа прогона", "", *numbers, ""] if (numbers := _numbers_lines(report)) else []),
        *_coverage_lines(report),
        "## Числа", "",
        f"Шагов модели {counts['model_calls']}, шагов кодом {counts['code_steps']}; "
        f"записей разметки в кейсах {_dash(counts['source_requirements'])}, канонических записей {_dash(counts['canonical_requirements'])}.", "",
        *_largest_step_lines(totals),
        *(_count_line(key, value) for key, value in counts.items() if not (key == "accepted" and report["policy_profile"] == execution_gate.CASES_ONLY)),  # no run by the profile: `False` there reads as a contradiction of the first line
        *([f"- Автоматизация частичная: {report['automation_split']['summary']}"] if report.get("automation_split") else []), "",
        "## Шаги модели", "", f"Время шага: {STEP_TIME_NOTE}.", "",
        "| Стадия | Запрос в журнале | Время шага, с | Попытки | Байты входа | Токены (оценка) | Бюджет, Б | Влезает | Байты ответа | Токены ответа (оценка) |", "|---|---|---|---|---|---|---|---|---|---|",
        *(f"| {_dash(c['stage'])}{_BY_NOTE.get(c.get('by'), '')} | {_dash(c['requested_at'])} | {_dash(c['step_sec'])} | {_dash(c['transport_attempts'])} | "
          f"{_size_cell(c)} | {_tokens_cell(c)} | {_dash(c.get('budget_bytes'))} | {'—' if c.get('by') in ('code', 'reuse') else _dash(c.get('fits'))} | "
          f"{_dash(c.get('output_raw_bytes') if c.get('output_raw_bytes') is not None else c.get('output_bytes'))}{' (большой)' if c.get('output_large') else ''} | "
          f"{_dash(c.get('output_tokens_est'))} |"
          for c in report["model_calls"]),
        f"| Итого по прогону | шагов модели {totals['calls']} | | | {totals['input_bytes']} | {totals['input_tokens_est']} | | | "
        f"{totals['output_bytes']} | {totals['output_tokens_est']} |", "",
        "## Предупреждения", "", *(_warning_line(code, report) for code in report["warnings"] if code not in _QUIET),
        *([*(f"  - {_one_line(row['path']) or '?'}: номеров {row['labels']}" for row in report["requirement_labels"]["documents"]), f"  - требований в разметке: {report['requirement_labels']['requirements']}",
           *([f"  - {said}"] if (said := _missing_said(report["requirement_labels"])) else [])]
          if report.get("requirement_labels") else []),
        *([f"  - групп требований {report['end_to_end']['groups']}, связывающих кейсов 0"] if report.get("end_to_end") else []),
        *([f"  - кейсов, повторяющих тесты проекта: {len(report['existing_tests']['repeating'])} из {report['existing_tests']['cases']}"
           f" ({', '.join(report['existing_tests']['repeating'][:10])})"] if report.get("existing_tests") and report["existing_tests"]["repeating"] else []),
        *([f"  - эталонов {report['reference']['reference']}, пар {report['reference']['pairs']}, пробелов {len(report['reference']['gaps'])}, "
           f"новых без пары {len(report['reference']['new'])}, возможных дублей {len(report['reference']['duplicates'])}"]
          if report.get("reference") and "CV_REFERENCE" in report["warnings"] else []),
        *changed_document_lines(report.get("changed_documents") or []),
        *([] if report["warnings"] or report.get("changed_documents") else ["- нет"]), "",
        *_canary_lines(report),
        *_notes_section("Замечания ревью", "кейсы", report.get("review_notes")),
        *_notes_section("Замечания ревью автотестов", "автотесты", report.get("autotest_review_notes")),
        *_step_size_lines(report),
        *_phase_lines(report), *_composition_lines(report), *_refusal_lines(report), *canon_lines(report),
        "## Остановки и ошибки", "", *(f"- {key}: {_dash(value) if not isinstance(value, list) else (', '.join(value) or '—')}" for key, value in report["stops"].items() if key != "window_closed"), "",  # the flag is the first line's: report.json keeps it
    ]
    lines += _scope_lines(report)
    if report.get("unconfirmed"):
        unconfirmed = report["unconfirmed"]
        cut = unconfirmed.get("without_case")
        lines += ["## Неясности в требованиях", "", (_unclear_line(report) if cut else
                  f"- неподтверждённых условий: {unconfirmed['count']}; требования: {', '.join(unconfirmed['requirements'])}; "
                  "вопросы — в questions-for-analyst.md, прогон не останавливался"), ""]
    if report.get("generator_questions"):
        lines += ["## Вопросы генератора", "", f"- вопросов аналитику от генератора: {report['generator_questions']['count']} (исход не описан в документе, кейсы не написаны) — questions-for-analyst.md", ""]
    if report.get("import"):
        summary = report["import"]
        lines += ["## Импорт кейсов", "", f"- CSV: {summary['csv']}; кейсов: {_dash(summary['cases'])}; нормализовано: "
                  f"{_dash(summary['normalized'])} ячеек кодом (пустая Test Data → «—», пустой Objective → Name)",
                  *([_verdict_line(summary)] if summary.get("verdicts") else []), *[f"- {line}" for line in summary.get("hidden") or []],
                  *([f"- кейсов из CSV без изменений: {summary['cases']}, из них вне документов: {len(summary['outside'])}"
                     + (" (строки " + ", ".join(map(str, summary["outside"])) + ")" if summary["outside"] else "")
                     + f"; требований без кейса в CSV (новые кейсы под них пишет генератор): {len(summary['new'])}"
                     + (" (" + ", ".join(filter(None, summary["new"])) + ")" if summary["new"] else "")]
                    if "gaps" in summary and not summary.get("verdicts") else []), ""]
    if report.get("test_design"):
        lines += [render_test_design(report["test_design"]), ""]
    if report.get("expectations"):
        lines += [render_expectations(report["expectations"]), ""]
    if report.get("autotest_assertions"):
        lines += [render_autotest_assertions(report["autotest_assertions"]), ""]
    if report["quarantine"] or report["quarantine_unresolved"]:
        lines += ["## Находки", "", *(_cause_lines(report) if report.get("failure_groups") else []), *(_finding_line(row) for row in report["quarantine"])]
        lines += [f"- {report['quarantine_unresolved']}"] if report["quarantine_unresolved"] else []
        lines += ["", *_other_lines(report)] if report.get("analyst_other") else [""]
    lines += ["## Шаги", "", "| # | Событие | Стадия | Время |", "|---|---|---|---|",
              *(f"| {s['seq']} | {s['event']} | {_dash(s['stage'])} | {_dash(s['at'])} |" for s in report["steps"]), "",
              *_tmp_lines(report), "## Окружение", "", *(f"- {key}: {_dash(value)}" for key, value in report["environment"].items()), ""]
    return _said_in_report("\n".join(_own_check(lines, report)), report.get("said"))


_VERDICT_GROUPS = (("unchanged", "без изменений"), ("manual", "проверить вручную"), ("rewritten", "переписаны"), ("obsolete", "устарели"), ("outside", "вне документов"),
                   ("restored", "отклонены ревью, в выгрузке как в CSV"))


def _verdict_line(summary: Mapping[str, Any]) -> str:
    """The six groups of an update of cases in the report — counts and rows, never a text of a case or of a verdict."""
    groups = [f"{label}: {len(rows)}" + (f" (строки {row_ranges([row['row'] for row in rows])})" if rows else "")
              for name, label in _VERDICT_GROUPS for rows in [summary["verdicts"].get(name, [])] if rows or name != "restored"]
    return (f"- кейсов из CSV: {summary['cases']}, судилось: {summary['judged']}; " + "; ".join(groups)
            + f"; требований без кейса в CSV (новые кейсы под них пишет генератор): {len(summary['new'])}"
            + (" (" + ", ".join(filter(None, summary["new"])) + ")" if summary["new"] else "") + "; тексты — в questions-for-analyst.md")


def write_report(project: Path, run_id: str) -> list[str]:
    """Build and write the report inside one closure_cache: each journal and receipt is checked once, not per read.  A closed run is read as
    it was recorded (``pilot_state.as_recorded``): a file of the project edited since is no part of its report, every file of the run still is checked.
    An open run that fails over a changed file of its context is refused as CONTEXT_DRIFTED, as ``prepare`` and ``submit`` refuse it."""
    return _reading(project, run_id, _write_report)


def _reading(project: Path, run_id: str, work: Callable[[Path, str], Any]) -> Any:
    from tools import pilot_state

    root = Path(project).resolve() / ".pilot-runs" / run_id
    with pilot_state.closure_cache():
        state = pilot_state.derive_state(root)
        attempts = state["attempts"]
        closed = bool(attempts) and attempts[-1]["state"] == "TERMINAL"
        with pilot_state.as_recorded(root) if closed else contextlib.nullcontext():
            try:
                return work(project, run_id)
            except ValueError:
                if attempts and not closed:
                    pilot_state.context_receipts(root, str(attempts[-1]["attempt_id"]), state)  # raises CONTEXT_DRIFTED where a file of the context is why
                raise


def _write_report(project: Path, run_id: str) -> list[str]:
    from tools.confined_output import atomic_write_confined_bytes_at_root, read_confined_bytes, remove_confined_bytes_if_equal

    project = Path(project).resolve()
    root = project / ".pilot-runs" / run_id
    outputs, page_name, page_data = _outputs(project, run_id)
    written = []
    for name, data in outputs.items():
        atomic_write_confined_bytes_at_root(project, root, root / name, data)
        written.append(str(root / name))
    if page_name and page_data:  # beside the cases, not among the three files the answer of the command names
        atomic_write_confined_bytes_at_root(project, root, root / page_name, page_data)
    if not page_name:  # a page of an earlier report is no page of this one — a page the package wrote; any other file of that name is the person's
        for path in sorted((root / "published").glob("*.priemka.html")):
            if (data := read_confined_bytes(project, root, path)) is not None and _own_page(path.name, data):
                remove_confined_bytes_if_equal(project, root, path, data)
    return written


_PAGE_ALPHABET = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_.-")  # of the ``document_id`` after ``TCDOC-`` (the schema): the first is a letter or a digit, the last is none of ``.``
_PAGE_HEAD = "<!DOCTYPE html>"
_PAGE_TITLE = "<title>Камертон</title>".encode("utf-8")
_PAGE_DATA = b'<script type="application/json" id="data">'  # the block the data of the run stand in: a page of the package has it, whatever else its look has


def _own_page(name: str, data: bytes) -> bool:
    """Whether a file of ``published/`` is a page the package wrote: the name ``<document_id>.r<N>.priemka.html`` it gives (``document_id`` of the schema, no pattern to backtrack on) and the head of
    its template — the doctype, the title in the first two thousand bytes and the block of the data (the pages of the release before have all three).  Any other ``*.priemka.html`` is the person's."""
    stem = name.removesuffix(".priemka.html")
    document, _, revision = stem.rpartition(".r")
    return (stem != name and len(name) <= 255 and document.startswith("TCDOC-") and len(document) > 6 and revision.isdigit() and set(document[6:]) <= _PAGE_ALPHABET
            and document[6] not in "_.-" and document[-1] != "." and data.startswith(_PAGE_HEAD.encode("ascii")) and _PAGE_TITLE in data[:2000] and _PAGE_DATA in data)


def _outputs(project: Path, run_id: str) -> tuple[dict[str, bytes], str | None, bytes | None]:
    """``(the three files by name, the name of the page, its bytes)`` of the report of the run; none of them is written here.  The one file that may be written is the collection of the accepted set, where nothing lies under its name."""
    from tools import pilot_state

    root = project / ".pilot-runs" / run_id
    kept: dict[int, Any] = {}
    handed: dict[str, Any] = {}
    report, warnings = build_report(project, run_id, kept, handed)
    summary = report.get("import")
    imported = {**summary, "gaps": _gap_texts(root)} if summary and "gaps" in summary else summary  # the text of a requirement goes to the analyst only
    if imported and (imported.get("verdicts") or (report.get("acceptance") or {}).get("restored")):
        imported = {**imported, "verdict_texts": _verdict_texts(root, kept)}  # so do the texts of the cases and of the verdicts
    state = pilot_state.derive_state(root)  # one journal for both lists of questions below
    last = str(state["attempts"][-1]["attempt_id"]) if state["attempts"] else None
    unclear, generated = _unclear_texts(root), _generator_questions(root, last)
    page_name, page_data, page = _page(root, report, warnings, last, state, unclear, generated, handed)
    facts = page.get("facts") or {}
    said = facts.get("said") or _said_without_a_set(root, last)  # a case has one number for a person, with an accepted set or without
    titles = {case["key"]: case["title"] for case in (facts.get("data") or {}).get("cases") or ()}
    questions = _with_main_questions(analyst_questions(warnings, *_attempt_notes(root), imported=imported, unclear=unclear, generated=generated, code=pilot_state.openspec_code_lines(root, last, state), titles=titles), facts)
    title = "# Вопросы аналитику\n\n"
    if (report.get("acceptance") or {}).get("outcome") in ("ACCEPTED_WHOLE", "PARTIAL") and questions.startswith(title):  # a set of cases stands: an answer has a price
        retold = report.get("paraphrase")
        price = retold and rewrite_words(retold["verbatim"], retold["total"]) or ANSWERS_ANEW  # one of the two: together they argue
        questions = title + price + "\n\n" + questions[len(title):]
    if said and not facts.get("said"):
        questions = pult.say_ids(questions, said, kinds=("TC-",), place=False)
    if page.get("asked") and questions == NO_QUESTIONS:  # the questions of a check stand on its page: the file does not say there are none
        questions = f"# Вопросы аналитику\n\nВопросы — на странице проверки .pilot-runs/{run_id}/{check_run.PAGE_FILE}.\n"
    pictures = doc_pictures.of_bytes(run_documents(root, last, state)) if last else []
    questions = doc_pictures.with_questions(questions, pictures, NO_QUESTIONS)
    outputs = {
        "report.json": json.dumps({**report, **({"calls": calls} if (calls := call_trace.summary(project, run_id)) else {})}, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n",  # calls: TRASSA_TRACE=1
        "report.md": render_markdown({**report, "requirements_file": (root / REQUIREMENTS_FILE).is_file(), "named_empty": named_report_lines(root, state), "analyst_other": other_questions(questions),
                                      "analyst_file": questions != NO_QUESTIONS, "analyst_pairs": PAIRS_HEADING + "\n" in questions, "page": page, "said": said, "pictures": doc_pictures.report_line(pictures), "disputed_words": handed.get("disputed_words"), "uncovered_words": handed.get("uncovered_words")}).encode("utf-8"),  # the count is for the text only
        "questions-for-analyst.md": questions.encode("utf-8"),
    }
    return outputs, page_name, page_data


def _said_without_a_set(root: Path, attempt_id: str | None) -> dict[str, Any] | None:
    """The numbers of the cases of a run with no accepted set (the review aborted or not reached): as its UNREVIEWED file numbers them.  None where nothing was assembled."""
    from tools.case_projections import section_labels  # the numbers of the shown set, as ``shown_numbers`` takes them
    from tools.orchestrate_test_case_revision import journal_assembly, run_shown  # the module of the journal of the cases: loaded where a number is asked for

    try:
        candidate = journal_assembly(root, str(attempt_id))[0]
        return {"TC-": pult.case_labels(candidate, section_labels(candidate, run_shown(root, str(attempt_id), candidate)))}
    except (KeyError, OSError, TypeError, ValueError, IndexError):
        return None


def left_out(report: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], known: Collection[str]) -> list[dict[str, Any]]:
    """The requirements of the marker that the plan does not have, the ones the report names — the code cut for the words of their text (``unconfirmed.without_case``) and the
    human left out (``scope.out_of_scope``) — each with the words why it has no case.  Anything else the plan does not have is not named here."""
    unconfirmed = report.get("unconfirmed") or {}
    cut, marks, origins = set(unconfirmed.get("without_case") or []), unconfirmed.get("cut_marks") or {}, unconfirmed.get("cut_origin") or {}
    human = {str(row["source_requirement_id"]): str(row.get("reason") or "") for row in (report.get("scope") or {}).get("out_of_scope") or []}
    found = []
    for row in rows:
        sid = str(row["source_requirement_id"])
        if sid in known:
            continue
        if sid in cut:
            why = mark_said(marks[sid], origins.get(sid)) if marks.get(sid) else "в тексте помечено неясным"
        elif sid in human:
            why = _decided(report) + (f": {human[sid]}" if human[sid] else "")
        else:
            continue
        found.append({**row, "why": why})
    return found


def awaiting_left(report: Mapping[str, Any], document: Mapping[str, Any], spoken: Mapping[str, str] | None = None) -> tuple[list[dict[str, Any]], Mapping[str, Any]]:
    """For the page, which the code alone builds: the rows of the source requirements asked about, each with why it has no case, and the document without the ones all of whose
    canonical requirements wait — a part of a line that has cases stays and says beside them what is left."""
    waiting = {str(row["requirement"]) for row in (report.get("acceptance") or {}).get("awaiting") or []}
    if not waiting:
        return [], document
    mapped = {row["source_requirement_id"]: set(row["canonical_requirement_ids"]) for row in document["source_to_canonical_mappings"]}
    rows = []
    for row in document["source_requirements"]:
        if asked := mapped.get(row["source_requirement_id"], set()) & waiting:  # beside it, what the reviewer says where he disputes the question
            said = "; ".join(spoken[item] for item in sorted(asked) if item in (spoken or {}))
            rows.append({**row, "why": "ждёт ответа аналитика" + (f"; ревьюер считает, что исход задан: «{said}» — ответьте в документе или в otvety.md и повторите прогон" if said else "")})
    whole = {row["source_requirement_id"] for row in rows if mapped[row["source_requirement_id"]] <= waiting}
    return rows, {**document, "source_requirements": [row for row in document["source_requirements"] if row["source_requirement_id"] not in whole]}


def _check_page(root: Path, kind: str, attempt_id: str | None, state: Mapping[str, Any]) -> tuple[str | None, bytes | None, dict[str, Any]]:
    """A check run has no set and no page of acceptance: what the run is, where its answer lies and, for a check of cases, the page of it."""
    stale = bool(attempt_id) and check_run.stale(root, state, str(attempt_id))
    said: dict[str, Any] = {"check": kind, **({"stale": True} if stale else {})}
    if not attempt_id or not check_run.answered(state, str(attempt_id), check_run.shape_of(root)):
        return None, None, said
    if kind == "doc":
        view = check_run.doc_view(root, state, str(attempt_id))
        said.update({"html": f".pilot-runs/{root.name}/{check_run.PAGE_FILE}", "summary": view["summary"], "notes": view["notes"], **({"asked": True} if view.get("asked") else {})})
        return check_run.PAGE_FILE, check_page.document_page(view, check_run.STALE if stale else ""), said
    hidden = check_run.restore_text(root, state, str(attempt_id))[1]  # the file the report names is built again from what the journal binds
    view = check_run.review(root, state, str(attempt_id))
    said.update({"answer": f".pilot-runs/{root.name}/{check_run.ANSWER_TEXT}", "html": f".pilot-runs/{root.name}/check.html", **({"hidden": hidden} if hidden else {}),
                 "summary": view["summary"], "notes": view["notes"], **({"asked": True} if view["questions"] else {})})
    return check_run.PAGE_FILE, check_page.page(view, check_run.STALE if stale else "", hidden), said


def _page(root: Path, report: Mapping[str, Any], warnings: Sequence[Any], attempt_id: str | None, state: Mapping[str, Any], unclear: Sequence[Mapping[str, Any]],
          generated: Sequence[Mapping[str, Any]], handed: Mapping[str, Any]) -> tuple[str | None, bytes | None, dict[str, str]]:
    """``(name, bytes, what the report says)`` of the page of the acceptance of the accepted set, built from ``pult.build`` (the numbers of the first lines of the report are its numbers too).
    No accepted set: no page; a page that cannot be built is a code (the report is written whatever)."""
    from tools import scope_pause  # the pause is above this module: loaded where the page is built, and only where the report names a requirement the plan left out
    from tools.orchestrate_test_case_revision import shown_numbers  # the module of the journal of the cases: loaded where the page is built, as the other steps of this report do

    if check := report.get("check"):
        return _check_page(root, check, attempt_id, state)
    document, unreadable = handed.get("document"), handed.get("unreadable")
    if document is None:
        return None, None, {"error": "UNREADABLE"} if unreadable else {"none": "NO_SET", "facts": pult.build(report, None, {}, {})}
    try:
        asked = [{"source_requirement_id": row["source_requirement_id"], "what": doubt_said(row), "ask": "Какое поведение требуется?"} if "mark" in row
                 else {"source_requirement_id": row["source_requirement_id"], "what": row["unclear"], "ask": row["question"]} for row in unclear]
        asked += [{"requirement_ids": row["requirement_ids"], "what": "", "ask": row["question"]} for row in generated]
        execution = automation = tied = None
        if report.get("execution_stats"):
            try:
                execution = read_attempt_receipt(root, str(attempt_id), "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]
                automation = automation_artifact(root, list(state["events"]))
                (cases_of_tests,) = execution_gate.from_mode_b("quarantine", "cases_of_tests")
                tied = cases_of_tests(execution, automation) if automation else None  # the cases each test checks: what a fall without a check named belongs to
            except (KeyError, OSError, TypeError, ValueError):
                execution = automation = tied = None  # no proof by the tests: the page says nothing of it
        known = {str(row["source_requirement_id"]) for row in document["source_requirements"]}
        out = []
        if (report.get("unconfirmed") or {}).get("without_case") or (report.get("scope") or {}).get("out_of_scope"):  # the marker is read only where the report names a requirement the plan has not
            try:
                marker = scope_pause.marker_of(root, state, str(attempt_id))
            except scope_pause.ScopeRefused:
                return None, None, {"error": "SCOPE_UNREADABLE"}
            out = left_out(report, scope_pause.requirements_of(marker), known) if marker else []
        asked_rows, paged = awaiting_left(report, document, handed.get("disputed_words"))
        words, _accepted = _tests_said(report)
        from tools.model_steps import openspec_code_lines  # the lines of the scope the code wrote: a question of the model that begins with the same words is a question

        code_lines = set(openspec_code_lines(root, str(attempt_id), state))
        facts = pult.build(report, paged, receipt_documents(root, str(attempt_id), state), shown_numbers(root, str(attempt_id), document, handed.get("answer")),
                           marker_notes([line for line in warnings if line not in code_lines or not scope_only(line)], known | {str(row["source_requirement_id"]) for row in out}), asked, execution, automation, tied,
                           {"state": run_state(report), "tests": words}, [*out, *asked_rows], run_views(root), zephyr_lines(report), case_selection.page_choice(root.parent.parent, root, state))
        if facts["data"] is None:
            return None, None, {"error": facts["reason"]}
        name = f"published/{document['document_id']}.r{document['revision']}.priemka.html"
        return name, pult_page.page(facts["data"]), {"file": name, "facts": facts}
    except (KeyError, OSError, TypeError, ValueError, IndexError, AttributeError):
        return None, None, {"error": "BUILD_ERROR"}


def _unclear_texts(root: Path) -> list[dict[str, str]]:
    """The questions about unclear requirements of the newest attempt with their text — for ``questions-for-analyst.md`` only, never for the report."""
    from tools import pilot_state
    from tools.scope_pause import unclear_rows

    try:
        state = pilot_state.derive_state(root)
        return unclear_rows(root, str(state["attempts"][-1]["attempt_id"]), state)
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return []


def _gap_texts(root: Path) -> list[Any]:
    """The import gaps of the newest attempt with the requirement text — for ``questions-for-analyst.md`` only, never for the report."""
    from tools import pilot_state

    try:
        attempt_id = pilot_state.derive_state(root)["attempts"][-1]["attempt_id"]
        return list(pilot_state.read_attempt_receipt(root, str(attempt_id), "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"]["gaps"])
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return []


def _verdict_texts(root: Path, kept: Mapping[int, Any]) -> list[dict[str, Any]]:
    """The rewritten, obsolete and doubtful cases of the newest attempt, and the ones of the CSV the review rejected and the export keeps, with their text — for
    ``questions-for-analyst.md`` only, never for the report; «now» is the title the accepted set has for the Key (nothing without a Key or an accepted set)."""
    from tools import pilot_state
    from tools.cases_import import verdict_groups

    try:
        attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
        imported = pilot_state.read_attempt_receipt(root, attempt_id, "imported-cases", "ARTIFACT_PUBLISHED")["record"]["imported"]
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return []
    now = {((case.get("management") or {}).get("external_keys") or {}).get("zephyr_scale"): case["title"]
           for case in (_effective_document(root, attempt_id)[0] or {}).get("test_cases") or []}
    group = {row: name for name, rows in verdict_groups(imported).items() if name in ("rewritten", "obsolete", "manual") for row in rows}
    group.update({row: "restored" for row in kept})  # what the review rejected is shown by that, whatever the update made of the case
    return [{"group": group[case["row"]], "row": case["row"], "key": case["key"], "was": case["title"], "now": now.get(case["key"]) if case["key"] and group[case["row"]] == "rewritten" else None,
             "reason": " ".join(kept[case["row"]]["said"]) if case["row"] in kept else case.get("verdict_reason"), "removed": None if case["row"] in kept else case.get("removed")}
            for case in imported["cases"] if case["row"] in group]


def _attempt_notes(run_root: Path) -> tuple[list[Any], list[Any]]:
    """The note texts of the case review and of the autotest review of the newest attempt."""
    from tools import pilot_state as pilot

    attempts = pilot.derive_state(Path(run_root))["attempts"]
    if not attempts:
        return [], []
    attempt_id = attempts[-1]["attempt_id"]
    return review_notes(run_root, attempt_id)["texts"], review_notes(run_root, attempt_id, "autotests")["texts"]


if __name__ == "__main__":  # pragma: no cover
    sys.exit("use: python -m tools.run_pipeline report --project <abs> --run <id>")
