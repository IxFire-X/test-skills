"""The one structure of a run for the person (C22): what the report says in its first lines and what the page of the acceptance shows — the same numbers from one place.

``build`` is pure: it takes what the run already holds (the report dict, the accepted canon, the documents of the run as the receipts hold them, the number «ТК-n» of
every case as the document of cases shows it, the notes of the marker, the questions, the receipt of the tests and the automation) and returns
``{"data": the data of the page | None, "summary": the numbers of the first lines, "reason": None | "NO_SET"}``.  It reads no file and no journal, runs nothing, and names a
requirement by the number its document gives it and a case by «ТК-n» — never by an id of the package.  No regular expression: ids and thoughts are found by scanning."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from tools import run_outcome, set_trust
from tools.build_context import counted_labels
from tools.cases_import import OUTSIDE
from tools.case_projections import listed_preconditions, step_texts
from tools.clock import local_day
from tools.doc_sections import headings
from tools.marker_notes import unread_pair
from tools.names import NO_CASE_NAMED, OWN_ERRORS, PROFILE_CASES_ONLY, disagreements_said
from tools.requirement_lines import counted_pairs, document_lines, holds_mark, line_key, placed, requirement_marks, requirement_source
from tools.secret_rules import quoted_line_rule
from tools.zephyr_csv import rejected_apart

WIDE = 6  # a case that touches this many requirements or more is a through one: it proves no requirement alone
THROUGH = "E2E"
NO_PART = "Требования документа"
HIDDEN = "не показано"  # the word of a line of somebody's text that the rule of requirements.md reads as a password or a token
TOP = 5  # the main questions of the summary; where all weigh the same, only the first TOP_FLAT
TOP_FLAT = 3
OWN_CHECK = f"{OWN_ERRORS[0].upper()}{OWN_ERRORS[1:]}."  # beside the first words of the planted errors, in the report and on the page
_WORD = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
_SCENE_WORDS = {"WHEN": "Когда", "THEN": "Тогда", "AND": "И", "GIVEN": "Дано"}


def _ids(text: str, prefix: str) -> Iterator[tuple[int, int]]:
    """``(start, end)`` of every ``prefix`` followed by id characters and ending on a digit."""
    at = 0
    while (start := text.find(prefix, at)) >= 0:
        stop = len(prefix) + start
        end = stop
        while end < len(text) and text[end] in _WORD:
            end += 1
        while end > stop and not text[end - 1].isdigit():
            end -= 1
        yield (start, end) if end > stop else (start, stop)
        at = max(end, stop)


def _swap(text: str, prefix: str, said: Mapping[str, str]) -> str:
    """*text* with each id of the kind *prefix* that *said* knows put by its word."""
    out, at = [], 0
    for start, end in _ids(text, prefix):
        word = said.get(text[start:end])
        if word:
            out += [text[at:start], word]
            at = end
    return "".join(out) + text[at:]


def _unnumber(title: str) -> str:
    """A title of a section without the number before it («2.1 Статьи» → «Статьи»)."""
    end = 0
    while end < len(title) and (title[end].isdigit() or title[end] == "."):
        end += 1
    return title[end:].strip() if end and (end == len(title) or title[end].isspace()) else title.strip()


def _thought(text: str) -> tuple[str, str]:
    """The first thought of a requirement and the rest: up to the first stop or colon or semicolon before a blank, not in the first 12 signs, not inside a `code span`,
    two signs of a word before it, in the first 260 signs; none found — the whole text is the thought."""
    head = text[:260]
    for at in range(12, len(head) - 1):
        if head[at] in ".:;" and head[at + 1].isspace() and not any(sign.isdigit() or sign in ".  \t\n" for sign in head[at - 2:at]) and head[:at].count("`") % 2 == 0:
            return text[:at + 1], text[at + 1:].strip()
    return text, ""


def _bullet(line: str) -> str:
    return line[1:].lstrip() if line[:1] in ("-", "*") and line[1:2].isspace() else line


def _scene(line: str) -> str:
    word, _, rest = _bullet(line).replace("**", "").strip().partition(" ")
    return f"{_SCENE_WORDS.get(word, word)} {rest}".strip()


def _openspec(text: str) -> tuple[str, str, list[list[Any]]]:
    """``(name, words, scenes)`` of a requirement written as OpenSpec: ``### Requirement: name`` and ``#### Scenario: title`` with lines under each."""
    head, _, body = text.partition("\n")
    name = head.removeprefix("###").strip()
    for word in ("Requirement:", "Требование:"):
        name = name.removeprefix(word).strip()
    intro: list[str] = []
    scenes: list[list[Any]] = []
    for line in body.split("\n"):
        mark = line.strip()
        if mark.startswith("####"):
            title = mark.lstrip("#").strip()
            for word in ("Scenario:", "Сценарий:"):
                title = title.removeprefix(word).strip()
            scenes.append([title, []])
        elif not scenes:
            intro.append(line)
        elif mark:
            scenes[-1][1].append(_scene(mark))
    return name, "\n".join(intro).strip().removeprefix("Система SHALL соблюдать:").strip(), scenes


def _shown(text: Any, suffix: str = ".md") -> str:
    """A line of somebody's text on the page: the text, or ``HIDDEN`` where the whole of it is read as a secret (the rule and the whole-text judgement of ``requirements_file._cell``)."""
    line = str(text)
    return HIDDEN if quoted_line_rule(suffix, line) else line


def _without_label(text: str, label: str | None) -> str:
    """The words of a requirement without the number the document put before them («T01. Создание…» → «Создание…»)."""
    if label and (at := text.find(label)) in range(0, 6):
        return text[at + len(label):].lstrip(".):").strip()
    return text.strip()


def _tidy(parts: Sequence[str]) -> list[str]:
    """Sections go by pieces of the document: a lone requirement between two of one section joins them; where almost every requirement has a section of its own there are none."""
    names = list(parts)
    for at, name in enumerate(names):
        if not name:
            names[at] = names[at - 1] if at else ""
    for at in range(1, len(names) - 1):
        if names[at - 1] != names[at]:
            ahead = next((step for step in range(at + 1, min(at + 4, len(names))) if names[step] == names[at - 1]), None)
            if ahead:
                names[at:ahead] = [names[at - 1]] * (ahead - at)
    if names and not names[0]:
        names[0] = next((name for name in names if name), "")
    if sum(1 for at, name in enumerate(names) if not at or names[at - 1] != name) * 2 > len(names) and len(names) > 3:
        names = [""] * len(names)
    return [name or NO_PART for name in names]


def _kinds(categories: Collection[str]) -> list[str]:
    found = []
    if "negative" in categories or ({"authorization", "security"} & set(categories) and "positive" not in categories):
        found.append("neg")
    if "boundary" in categories:
        found.append("edge")
    return found or ["pos"]


def _date(document: Mapping[str, Any], report: Mapping[str, Any]) -> str:
    for text in (str((document.get("metadata") or {}).get("date") or ""), local_day(str(report.get("started_at") or ""))):
        year, _, rest = text.partition("-")
        month, _, day = rest.partition("-")
        if year.isdigit() and month.isdigit() and day[:2].isdigit():
            return f"{day[:2]}.{month}.{year}"
    return ""


def _text_of(path: str, data: bytes | None) -> str:
    return "" if data is None else data.decode("utf-8", errors="replace").removeprefix("﻿")


def _in_document_order(rows: Sequence[Mapping[str, Any]], documents: Collection[str]) -> list[Mapping[str, Any]]:
    """*rows* (in the order of the marking) in the order of the documents they are taken from — the document by its first row, the line inside it; a row that cites no line of a document stays
    after the one before it.  The marking numbers its rows by the order of its own, the plan renumbers the ones it holds: a row the plan left out is placed by its line, not by a number of another sequence."""
    rank: dict[str, int] = {}
    found, last = [], (0, 0)
    for at, row in enumerate(rows):
        marks = requirement_marks(row, documents)
        if marks:
            path, line = marks[0]
            last = (rank.setdefault(path, len(rank)), line)
        found.append((*last, at, row))
    return [row for *_key, row in sorted(found, key=lambda item: item[:3])]


def _requirements(document: Mapping[str, Any], sources: Mapping[str, bytes], left_out: Sequence[Mapping[str, Any]] = (), views: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """The requirements of the document in its order, one for a line of it (the marker may split a line in two: they are one requirement of the page): the number the document gives,
    the line and the section it stands under, its own words (the marker's where the document changed since) — ``HIDDEN`` where the whole text is read as a secret.
    *left_out*: the requirements of the marker that the plan does not have, each with the words ``why`` it has no case; they stand in the order of the marker, with ``cut`` — the words.
    *views*: the views of the sections of the run (``run_views``): a mark of a view is the place in its file."""
    labels = {path: dict(counted_labels(_text_of(path, data))) for path, data in sources.items()}
    heads = {path: headings(_text_of(path, data)) for path, data in sources.items()}
    quoted = {path: {at for at, text in enumerate(document_lines(data), 1) if text.lstrip().startswith(">")} for path, data in sources.items() if data is not None}  # the lines of a quote: a letter told anew, a note
    groups: list[dict[str, Any]] = []
    on_line: dict[tuple[str, int], dict[str, Any]] = {}
    ordered = _in_document_order(sorted(placed([*document["source_requirements"], *left_out], views), key=lambda item: item.get("display_order", 0)), sources)
    recorded = dict(counted_labels("\n".join(" ".join(str(row["text"]).split()[:1]) + " " for row in ordered)))  # where the line of the document is gone: the number the words begin with, by the same rule
    for at, row in enumerate(ordered, 1):
        source = requirement_source(row, sources)
        line = source["lines"][0] if source["lines"] else None
        key = line_key(source) or ("", row["source_requirement_id"])  # no line (the document changed since): a record said twice — kept and waiting — is still one requirement
        why = row.get("why")  # only a requirement the plan left out has the words
        if key in on_line:
            on_line[key]["sids"] += [] if row["source_requirement_id"] in on_line[key]["sids"] else [row["source_requirement_id"]]
            on_line[key]["words"].append(str(row["text"]).strip())
            on_line[key]["left"] += [str(why)] if why else []
            on_line[key]["kept"] += not why
            continue
        groups.append({"sids": [row["source_requirement_id"]], "source": source, "line": line, "words": [str(row["text"]).strip()], "left": [str(why)] if why else [], "kept": int(not why),
                       "head": recorded.get(at)})
        on_line[key] = groups[-1]
    rows = []
    for group in groups:
        source, line = group["source"], group["line"]
        label = labels.get(source["path"], {}).get(line) if line else None
        if source["text"] is None and not label:
            label = group["head"]  # the line of the document is gone: the words the marker recorded begin with the number
        words = " ".join(dict.fromkeys(group["words"]))
        name, scenes = "", []
        if quoted_line_rule(Path(str(source["path"] or "")).suffix or ".md", words if words.startswith("### ") else source["text"] or words):
            lead, rest = HIDDEN, ""
        else:
            if words.startswith("### "):
                name, words, scenes = _openspec(words)
            else:
                text = source["text"] or words
                words = _without_label(text.lstrip(">").lstrip() if line in quoted.get(source["path"], ()) else text, label)  # the sign of a quote is markup
            lead, rest = _thought(words)
        levels = sorted({level for _line, level, _title in heads.get(source["path"], []) if level > 1})
        part = next((_shown(_unnumber(title)) for at, level, title in reversed(heads.get(source["path"], [])) if levels and level == levels[0] and line and at <= line), "")  # a title is a line of somebody's text
        said = _shown("; ".join(dict.fromkeys(group["left"]))) if group["left"] else ""  # a line the plan holds in part is held: what of it is left out is said beside its cases
        rows.append({"sids": group["sids"], "label": label, "name": name, "lead": lead, "rest": rest, "scenes": scenes, "line": line, "part": part, "doc": str(source["path"] or ""),
                     **({"quote": True} if line in quoted.get(source["path"], ()) else {}),
                     **({"cut": said} if said and not group["kept"] else {"cut_part": said} if said else {})})
    counted = Counter(row["label"] for row in rows if row["label"])
    parts = _tidy([row["part"] for row in rows])
    for number, (row, part) in enumerate(zip(rows, parts), 1):
        plain = not row["label"] or counted[row["label"]] > 1
        row.update({"code": str(number) if plain else row["label"], "part": part, **({"plain": True} if plain else {})})
        del row["label"]
    return rows


requirement_rows = _requirements  # the requirements as a person finds them, for the page of a check of a document too (``doc_check``)


def _case_of(document: Mapping[str, Any]) -> dict[str, str]:
    """The case of every id inside it: its setup, steps, expectations and assertions (what a failed check names)."""
    found: dict[str, str] = {}
    for case in document["test_cases"]:
        found[case["case_id"]] = case["case_id"]
        found.update({item["setup_id"]: case["case_id"] for item in case.get("setup") or []})
        for step in case["steps"]:
            found[step["step_id"]] = case["case_id"]
            for expectation in step["expectations"]:
                found[expectation["expectation_id"]] = case["case_id"]
                found.update({item["assertion_id"]: case["case_id"] for item in expectation.get("assertions") or []})
    return found


def _stripped(cause: str) -> str:
    head, _, tail = cause.rpartition(" (")
    return head if head and tail.endswith(")") and tail[:-1].isdigit() else cause


def _plural(count: int, one: str, few: str, many: str) -> str:
    return one if count % 10 == 1 and count % 100 != 11 else few if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14 else many


def _taken_lines(wrong: Sequence[str], bare: Sequence[str], added_to: bool) -> list[str]:
    said = ["Скажите «дополни набор» — напишу новые."] if wrong and added_to else []
    if bare:
        more = f" и ещё {len(bare) - TOP}" if len(bare) > TOP else ""
        said.append(f"У {_plural(len(bare), 'требования', 'требований', 'требований')} {', '.join(bare[:TOP])}{more} кейсов в файле нет: вы их сняли.")
    return said


def _tests_state(report: Mapping[str, Any]) -> str:
    """``off`` (a run of cases), ``hidden`` (the run was made and no result of it is shown: the files here are not the ones it ran on, or its record does not read back), ``ran``,
    ``norun`` (written, could not run), ``pending`` (written, the run is still open and has not run them), ``unwritten`` (a run with tests that has none)."""
    counts, stats = report.get("counts") or {}, report.get("execution_stats") or {}
    word = counts.get("execution")
    if report.get("policy_profile") in (None, PROFILE_CASES_ONLY):  # a run of cases has no tests; a run with tests whose automation was not accepted has tests that were not written
        return "off"
    moved = report.get("moved_run") or {}
    if report.get("run_record_unread") or moved.get("changed", 0) != 0 and moved["ran"]:
        return "hidden"
    if stats.get("total"):
        return "ran"
    if word and word != "NOT_APPLICABLE":
        return "norun"
    if report.get("autotest_assertions") or counts.get("automation"):
        return "pending" if counts.get("completion") is None else "norun"
    return "unwritten"


# the falls that say nothing of the code (the class of ``run_tests.failure_class`` and the stand that did not answer): the words of the line of the code and of the page; only a fall on a check
# (``check``), in the code of the project (``project``) or one of no class says the code does it differently
NOT_CODE_LINE = {"setup": "упали на подготовке, проверка кейса не выполнялась", "stand": "стенд не ответил", "test_code": "исключение в коде теста", "unclear": "неясно, почему упали"}
NOT_SHOWN = "запуск тестов был, но его результат здесь не показан"  # state ``hidden``: never «not run»
NOT_CODE_PAGE = {"stand": "Стенд не ответил", "test_code": "Исключение в коде теста", "unclear": "Неясно, почему упал автотест"}  # «setup» has the words of the report (SETUP of the page)


def _falls(report: Mapping[str, Any], document: Mapping[str, Any], tied: Mapping[tuple[str, str], Sequence[str]] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """``(the failed tests, the cases it cannot say a fall of)``.  A test belongs to the cases its check names (``ASSERT-…``, ``SETUP-…``, the rows that failed) and, where the run names no check
    (the ref is only ``FAIL``), to the cases the test checks by the relation of the automation (*tied*).  A fall that names no case at all makes unsure the cases of its file — where the file
    has none tied, every case of the set: none of them has a mark of a test that passed."""
    case_of, order = _case_of(document), {case["case_id"]: at for at, case in enumerate(document["test_cases"])}
    groups = report.get("failure_groups") or []
    setups = {name for group in groups if group.get("rule") == "setup" for name in group.get("methods") or []}
    causes = {name: _stripped(str(group.get("cause") or "")) for group in groups if group.get("rule") == "status" for name in group.get("methods") or []}
    rows, unsure = [], set()
    for row in report.get("quarantine") or []:
        named = {case_of[text[start:end]] for prefix in ("ASSERT-", "SETUP-") for text in [str(row.get("ref") or "")] for start, end in _ids(text, prefix) if text[start:end] in case_of}
        named |= {str(item) for item in row.get("failed_rows") or [] if str(item) in order}
        method, path = str(row.get("method") or ""), str(row.get("file") or "")
        named = named or {case for case in (tied or {}).get((path, method), ()) if case in order}
        kind = str(row.get("failure_class") or "")
        kind = kind if kind in NOT_CODE_LINE else "" if kind else "setup" if method in setups else ""  # a class not named here (check, project) or none says of the code as before
        rows.append({"name": _shown(method.rsplit(".", 1)[-1]), "why": "" if kind else causes.get(method, ""), "cases": sorted(named, key=order.__getitem__), "setup": kind == "setup", "kind": kind, "word": NOT_CODE_PAGE.get(kind, "")})
        if not named:
            unsure |= {case for (file, _method), ids in (tied or {}).items() if file == path for case in ids if case in order} or set(order)
    return rows, sorted(unsure, key=order.__getitem__)


def _checks(execution: Mapping[str, Any] | None, automation: Mapping[str, Any] | None) -> dict[str, str] | None:
    """The case → ``passed`` (every test of it passed by the receipt) or ``bad`` (one did not, or the receipt has no status for it); a case without a test is the human's and has none.
    ``None`` where the run has no receipt or no relation of the automation.  A helper of a test is no test: the receipt has no status for it, its fall is the fall of the tests that call it."""
    try:
        relations = automation["artifacts"]["implementation_relations"] if automation else None  # type: ignore[index]
    except (KeyError, TypeError):
        relations = None
    if not execution or not relations:
        return None
    status = {(row["file_id"], row["symbol_id"]): row["status"] for row in execution.get("execution_evidence") or [] if isinstance(row, Mapping)}
    tests: dict[str, set[tuple[str, str]]] = {}
    for row in relations:
        if row.get("kind") != "setup":
            tests.setdefault(row["case_id"], set()).add((row["file_id"], row["symbol_id"]))
    return {case: "passed" if all(status.get(key) == "PASSED" for key in keys) else "bad" for case, keys in tests.items()}


def _cases_of(own: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """The cases a requirement stands on: its own and, where it has none of its own, the through ones.  ``own``: case → the numbers of its requirements."""
    held: dict[str, list[str]] = {}
    for case, codes in own.items():
        for code in codes:
            held.setdefault(code, []).append(case)
    return {code: [case for case in cases if len(own[case]) < WIDE] or cases for code, cases in held.items()}


def _fell(rows: Sequence[Mapping[str, Any]], own: Mapping[str, Sequence[str]], fallen: Sequence[Mapping[str, Any]]) -> list[str]:
    """The numbers of the requirements one of whose cases a test fell on in its check, in the order of the document.  A test that fell on its setup, whose stand did not answer, whose own
    code threw or whose class is not clear says nothing of the code, and a fall that names no case belongs to none."""
    cases, held = {case for row in fallen if not row["kind"] for case in row["cases"]}, _cases_of(own)
    return [row["code"] for row in rows if any(case in cases for case in held.get(row["code"], []))]


_BLAMED = {"test": "сам тест", "stand": "стенд"}  # the sides of the triage that say the fall is not of the code


def _blamed_note(report: Mapping[str, Any], fell: Sequence[str]) -> str:
    """What is said beside the line of the code where a test fell and the recorded triage blames the code in no cause of it: the two places of the report say one thing of the test.  The
    verdict of the line stays: it is of the run of the tests, the triage is the word of a model."""
    sides = set(report.get("triage_sides") or ())
    if not fell or not sides or not sides <= set(_BLAMED):
        return ""
    who = " и ".join(said for side, said in _BLAMED.items() if side in sides)
    return f"Но разбор упавших тестов винит не код, а {who}: прежде чем заводить дефект, проверьте это по разбору."


def _proven(rows: Sequence[Mapping[str, Any]], own: Mapping[str, Sequence[str]], checks: Mapping[str, str] | None, unsure: Collection[str]) -> dict[str, str]:
    """The mark of every requirement by its tests: ``passed`` (every test of its cases passed), ``bad`` (one did not), ``unsure`` (a fall that could not be tied to a case may be of its case: no
    mark) or empty (no test: the cases are the human's).  A case of many requirements counts only for the requirements that have no other case.  ``own``: case → the numbers of its requirements."""
    if checks is None:
        return {}
    held = _cases_of(own)
    marks = {}
    for row in rows:
        cases = held.get(row["code"], [])
        found = [checks[case] for case in cases if case in checks]
        marks[row["code"]] = "bad" if "bad" in found else "unsure" if any(case in unsure for case in cases) else "passed" if found else ""
    return marks


def _code_line(rows: int, red: Sequence[str], divergent: Sequence[str], fell: Sequence[str], state: str, tests: Mapping[str, Any] | None, silent: Mapping[str, int], check: int,
               accepted: bool, names: Sequence[str] = (), unread: int = 0, count: Sequence[int] = (0, 0, 0)) -> str:
    """The line of the report about the code, in the numbers of the title of the page: the requirements the code does differently (*red*), those of them read in the code (*divergent*) and
    those a test fell on (*fell*); where the tests did not run the line says that the run has not proved the code.  «Прошли все автотесты» only where the report *accepted* the run, as
    ``SURE`` of the page: a flaky or a skipped test fails nothing and is no pass (verdict UNKNOWN).  *unread*: the failed tests of an open attempt, counted by the receipt and not classed yet —
    the classes come with the closing, and until then no line denies the falls or says they cannot be placed.  *count*: ``counted_pairs`` of the disagreements read in the code; where the
    requirements of *red* are the ones they stand on and the disagreements are another number, the line says the phrase of the pause."""
    kinds = "; ".join(words for kind, words in NOT_CODE_LINE.items() if silent.get(kind))
    none_fell = "автотесты не упали." if (tests or {}).get("passed") else "результат запуска автотестов не принят."  # none passed and none failed: every one was skipped
    fallen = (none_fell if not (tests or {}).get("failed") else f"автотесты о коде ничего не сказали: {kinds}." if kinds and not check else
              f"упали автотесты ({check or tests['failed']}), но к требованиям их отнести не удалось.")
    later = f"упали автотесты ({unread}), разбор по требованиям появится после завершения прогона."
    if red:
        both = count[0] and count[0] != count[1] and count[1] == len(divergent) == len(red)
        head = ((f"Код расходится с документом: {disagreements_said(*count)}" if both else
                 f"Код расходится с документом в {len(red)} {_plural(len(red), 'требовании', 'требованиях', 'требованиях')} из {rows}")
                + (f" ({', '.join(names[:TOP])}{f' и ещё {len(names) - TOP}' if len(names) > TOP else ''})" if names else ""))  # named: «4 из 15» was read as the four without a case
        if state != "ran":
            return head + (f" — по чтению кода; {NOT_SHOWN}." if state == "hidden" else " — по чтению кода, автотесты не запускались.")
        if unread:  # nothing fell by the classes there are none of yet: every red requirement is one read in the code
            return head + ": названо при чтении кода; " + later
        both = sum(1 for code in divergent if code in fell)
        if not divergent:
            return head + ": упал автотест."
        if len(divergent) == len(red):
            return head + ": названо при чтении кода; " + (f"на {both} из них упал и автотест." if both else fallen)
        return head + f": {len(divergent)} видно при чтении кода, ещё по {len(red) - len(divergent)} упал автотест."
    if state != "ran" or tests is None:
        return "По чтению кода расхождений с документом не найдено; " + (f"{NOT_SHOWN}." if state == "hidden" else "запуском это не проверено.")
    if not tests["failed"]:
        return "Расхождений кода с документом не найдено: прочитан код, прошли все автотесты." if accepted else \
            "По чтению кода расхождений с документом не найдено; результат запуска автотестов не принят."
    if unread:
        return later[0].upper() + later[1:]
    if silent and not check:  # every fall that is named says nothing of the code: each kind in its words
        return f"О коде автотесты ничего не сказали: {kinds}."
    return f"Упали автотесты ({check or tests['failed']}), но к требованиям их отнести не удалось: какой кейс, не определить."


def _by_hand_line(document: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> str:
    """What the tests of the run leave to the person: the cases with no autotest and those with a step it does not make."""
    partly = {case["case_id"] for case in document["test_cases"] if any(step.get("manual_only") for step in case.get("steps", ()))}
    names = [str(row["id"]) for row in cases if not row["tested"] or row["key"] in partly]
    more = f" и ещё {len(names) - TOP}" if len(names) > TOP else ""
    return f"Проверьте вручную {len(names)}: {', '.join(names[:TOP])}{more} — без автотеста или с ручными шагами." if names else ""


NO_CODE = "Кода в прогоне не было: с кодом документ не сверялся."
NO_DOCUMENT = "Документа в прогоне не было: код с документом не сверялся."
UNREAD_PAIRS = "Записей разметки о расхождении кода с документом, которые пакет не разобрал: {} — см. «Прочее» в questions-for-analyst.md."


def code_line_shown(line: str, report: Mapping[str, Any], red: Sequence[str]) -> str:
    """A run of a test from a description of a defect may have no document: «no divergence» says nothing there, the lines of the defect speak."""
    if report.get("defect") and not red:
        return ""
    if report.get("no_document") and not red:
        return NO_DOCUMENT
    return NO_CODE if report.get("no_code") and not red else line


def say_ids(text: str, said: Mapping[str, Any], kinds: Sequence[str] = ("SREQ-", "CREQ-", "TC-"), place: bool = True) -> str:
    """*text* of the report or of the questions with the ids of the package said as the person reads them: a requirement by its number (and, where *place* and no source stands
    right after it, by its line), a canonical requirement by the numbers it stands for, a case as «ТК-n».  An id the run does not know stays.  *said*: ``build``'s ``said``."""
    for prefix in kinds:
        words = said.get(prefix) or {}
        out, at, last = [], 0, None
        for start, end in _ids(text, prefix):
            word = words.get(text[start:end])
            if not word:
                continue
            line = (said.get("line") or {}).get(text[start:end]) if prefix == "SREQ-" and place and not text.startswith((" (", ", строка "), end) else None
            word = f"{word} (строка {line})" if line else word
            if word == last and text[at:start] == ", ":  # the same words again straight after themselves in a list (two parts of one line): said once
                at = end
                continue
            out += [text[at:start], word]
            at, last = end, word
        text = "".join(out) + text[at:]
    return text


def _answer_heads(rows: Sequence[Mapping[str, Any]], sources: Mapping[str, bytes]) -> dict[str, str]:
    """Requirement → the ready line of its answer (``answer_head``) for the file of questions; none for a requirement whose line of a document is not read."""
    from tools.pause_text import answer_head  # the words of the pause stand above this module: up the layers only inside a function

    lines = {path: document_lines(data) for path, data in sources.items() if data is not None}
    return {sid: answer_head(row["doc"], row["line"], lines[row["doc"]][row["line"] - 1]) for row in rows
            if row["line"] and 0 < row["line"] <= len(lines.get(row["doc"], ())) for sid in row["sids"]}


def questions_top(facts: Mapping[str, Any]) -> str:
    """The texts of the main questions for the top of the questions of the analyst: each requirement of the line of the report, the place in its document and all its questions.
    Empty where the run has no set or no question."""
    summary, data = facts.get("summary") or {}, facts.get("data")
    asked = summary.get("questions") or {}
    if not data or not asked.get("top"):
        return ""
    rows = {row["code"]: row for row in data["requirements"]}
    lines = [f"## Главные вопросы — по требованиям {asked['names']} {asked['tail']}", ""]
    for code in asked["top"]:
        row = rows[code]
        lines.append(f"### {'№ ' + code if row.get('plain') else code}" + (f" — {row['doc']}, строка {row['line']}" if row["doc"] and row["line"] else ""))
        said = facts.get("said") or {}
        head = said.get("head", {}).get((said.get("rows", {}).get(code) or [""])[0])
        for item in row["ask"]:
            lines += [f"- Что неясно: {' '.join(item['what'].split())}", f"  - Вопрос: {' '.join(item['ask'].split())}"] if item["what"] else [f"- Вопрос: {' '.join(item['ask'].split())}"]
            lines += [f"  - {head}"] if head else []
        lines.append("")
    return "\n".join(lines[:-1]) + "\n"


def _result_line(result: Mapping[str, Any], state: str, shown: Mapping[str, Any]) -> str:
    """The line of the run under the title: the state the report gave and the words the page adds to it from its own data (the failed tests and the cases they name, the cases left out).
    The state is the report's (``run_outcome.run_state``); nothing here decides it."""
    left, written, tests, fallen = shown["left"], shown["written"], shown["tests"], shown["fallen"]
    if result["state"] == "unread":
        return f"{run_outcome.UNREAD}{result.get('record') or ''}"
    if result["state"] == "open":
        return "Прогон ещё не закончен" + {"pending": ": автотесты написаны, ещё не запускались", "hidden": f": {NOT_SHOWN}"}.get(state, "")
    if result["state"] == "partial":
        if result.get("manual"):  # every test passed: what is not whole is the tests, not the set
            return f"Прогон принят частично: {result['manual']}"
        kept = shown["restored"]
        return "Прогон принят частично" + (f": {left} {_plural(left, 'кейс', 'кейса', 'кейсов')} из {written} {_plural(left, 'не вошёл', 'не вошли', 'не вошли')} в набор" + (("; " + ("он остался в CSV прежним" if left == 1 else "все они остались в CSV прежними") if kept == left else f"; {kept} из них в CSV {_plural(kept, 'остался прежним', 'остались прежними', 'остались прежними')}") if kept else "") if left else "")
    if result["state"] == "accepted":
        if tests and not tests["failed"]:
            return f"Прогон принят: прошли все автотесты, их {tests['total']}"
        if state == "hidden":
            return f"Прогон принят. {NOT_SHOWN.capitalize()}"
        return "Прогон принят. " + ("Расхождения найдены при чтении кода, автотесты не запускались" if shown["told"] else "Автотестов в нём нет")
    if tests and tests["failed"]:
        failed, loose, stuck = tests["failed"], sum(1 for row in fallen if not row["cases"]), Counter(row["kind"] for row in fallen if row["kind"])
        fell = len({case for row in fallen for case in row["cases"]})
        counted = f"{_plural(failed, 'упал', 'упали', 'упали')} {failed} {_plural(failed, 'автотест', 'автотеста', 'автотестов')} из {tests['total']}"
        because = result.get("because")  # the report's words of an accepted set whose tests fell: the page says them first, then its numbers
        text = f"Прогон не принят{because}. {counted[:1].upper()}{counted[1:]}" if because else f"Прогон не принят: {counted}"
        if stuck:  # what says nothing of the code, each kind with its number
            text += ", из них " + ", ".join(f"{stuck[kind]} — {'на подготовке: проверка кейса не выполнялась' if kind == 'setup' else words}" for kind, words in NOT_CODE_LINE.items() if stuck[kind])
        elif not loose and fell != failed:
            text += f", это {fell} {_plural(fell, 'кейс', 'кейса', 'кейсов')}"
        return text + (f"; у {loose} не определить, какой кейс" if loose else "")
    return "Прогон не принят" + (result.get("why") or "") + (f". Автотесты: {result['tests']}" if result.get("tests") else "")


def case_labels(document: Mapping[str, Any], numbers: Mapping[str, Any]) -> dict[str, str]:
    """The number «ТК-n» of every case as the page names it (*numbers*: case id → n; «» where it has none); the variants of a group share a number: each is named by its
    place in the group, as the document of cases names them («ТК-42 (вариант 2)»)."""
    labels = {case["case_id"]: f"ТК-{numbers[case['case_id']]}" if case["case_id"] in numbers else "" for case in document["test_cases"]}
    shared, place = Counter(label for label in labels.values() if label), Counter()
    for case in document["test_cases"]:
        base = labels[case["case_id"]]
        if shared[base] > 1:
            place[base] += 1
            labels[case["case_id"]] = f"{base} (вариант {place[base]})"
    return labels


def set_mark(document: Mapping[str, Any], labels: Mapping[str, str]) -> str:
    """The four signs that tell one set of cases from another in a line of the page: of the set itself, not of what is shown; a lone surrogate of a title is a sign, not a refusal."""
    rows = [[labels[case["case_id"]], case["title"], [[step["action"], step.get("test_data") or "", " ".join(item["text"] for item in step["expectations"])] for step in case["steps"]]]
            for case in document["test_cases"]]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8", errors="replace")).hexdigest()[:4]


def requirement_cases(document: Mapping[str, Any], sources: Mapping[str, bytes], views: Mapping[str, str] | None = None,
                      left_out: Sequence[Mapping[str, Any]] = ()) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    """``(the requirement as the page names it, [(case id, the kinds of its checks)])`` of every requirement of the document that a case checks or not, in its order.  The cases it
    stands on: its own and, where it has none of its own, the through ones (``_cases_of``), as the page counts.  *left_out*: the requirements of the marker the plan does not have —
    a requirement with no number of its own is numbered among them too, so it has the name the report gives it."""
    rows = _requirements(document, sources, left_out, views)
    code_of = {sid: at for at, row in enumerate(rows) for sid in row["sids"]}
    by_canon: dict[str, list[str]] = {}
    for mapping in document["source_to_canonical_mappings"]:
        for creq in mapping["canonical_requirement_ids"]:
            by_canon.setdefault(creq, []).append(mapping["source_requirement_id"])
    own = {case["case_id"]: list(dict.fromkeys(code_of[sid] for creq in case["requirement_ids"] for sid in by_canon.get(creq, ()) if sid in code_of)) for case in document["test_cases"]}
    kinds = {case["case_id"]: _kinds(case["categories"]) for case in document["test_cases"]}
    held = _cases_of(own)
    return [(f"№ {row['code']}" if row.get("plain") else row["code"], [(case_id, kinds[case_id]) for case_id in held.get(at, [])]) for at, row in enumerate(rows)]


def _complement(facts: Mapping[str, Any], cases: Sequence[dict[str, Any]], names: Mapping[str, str]) -> dict[str, Any]:
    """«Дополни набор» on the page: the added cases are marked (and ticked, as every case) with the gaps they close; the words of the block."""
    added = set(facts["added"])
    for case in cases:
        if case["key"] in added:
            case["added"] = True
            if gaps := facts["closes"].get(case["key"]):
                case["closes"] = gap_words(gaps, names)
    words = f"Дописаны к прежнему набору: {len(added)}. Они отмечены; снимите лишние." if added else nothing_added(facts)
    return {"added": len(added), "words": words, "review": facts["review"]}


case_kinds = _kinds  # for a complement, which names the gap a new case closes


def pickable(report: Mapping[str, Any]) -> bool:
    """Whether the page of the run offers the choice of cases: a closed run of cases whose set the review accepted, whole or in part, read in the folder it was made in —
    the runs ``select`` takes."""
    return (report.get("policy_profile") == PROFILE_CASES_ONLY and not report.get("moved_run") and not report.get("zephyr_gone") and (report.get("counts") or {}).get("completion") is not None
            and (report.get("acceptance") or {}).get("outcome") in ("ACCEPTED_WHOLE", "PARTIAL"))


def build(report: Mapping[str, Any], document: Mapping[str, Any] | None, sources: Mapping[str, bytes], numbers: Mapping[str, Any], notes: Sequence[Mapping[str, Any]] = (),
          asked: Sequence[Mapping[str, Any]] = (), execution: Mapping[str, Any] | None = None, automation: Mapping[str, Any] | None = None,
          tied: Mapping[tuple[str, str], Sequence[str]] | None = None, result: Mapping[str, Any] | None = None, left_out: Sequence[Mapping[str, Any]] = (),
          views: Mapping[str, str] | None = None, zephyr: Sequence[str] = (), chosen: Mapping[str, Any] | None = None, mark: Any = False, added_to: bool = False) -> dict[str, Any]:
    """The data of the page of the acceptance and the numbers of the first lines of the report of one run.

    ``report``: the dict of ``run_report.build_report``; ``document``: the accepted canon (``None`` — no set, no page); ``sources``: path → bytes of the documents of the run that still are
    the ones it read; ``numbers``: case id → the number of «ТК-n» the document of cases shows; ``notes``: ``marker_notes`` of the marker's warnings; ``asked``: the questions of the marker
    (``source_requirement_id``, ``what``, ``ask``) and of the generator (``requirement_ids``, ``ask``); ``execution`` and ``automation``: the receipt of the run of the tests and the
    automation it ran — only for the requirements the tests proved; ``tied``: ``(file, method) → the ids of the cases`` the test checks (``quarantine.cases_of_tests``), for a fall that names no
    check; ``result``: ``{"state", "tests"}`` — the state of the run (``run_outcome.run_state``) and the words of the first line of the report about its tests: the page says them and counts none;
    ``left_out``: the requirements of the marker that the plan does not have, each with the words ``why`` (``run_report.left_out``); ``views``: the views of the sections of the run
    (``requirement_lines.run_views``), by which a requirement cited in a view stands in its file;
    ``zephyr``: the lines of the report about the file to load into Zephyr and the fields of it (``run_report.zephyr_lines``), as they are: the page names the file in its header; what to do with the earlier cases the report printed for the page (``zephyr_said``) stands in ``advice``; ``mark``: ``setup_shown`` of the set, by which
    the texts of the steps are those of its files; ``added_to``: «дополни набор» would take the run (``run_pipeline.lacking``) — only then the word is offered."""
    acceptance, canaries = report.get("acceptance") or {}, report.get("review_canaries") or {}
    if document is None:
        line, page = run_outcome.no_set_lines(report)
        code = {"rejected": "NOT_ACCEPTED", "independence": "NOT_ACCEPTED", "unread": "UNREAD"}.get(run_outcome.no_set(report), "NOT_REVIEWED")
        return {"data": None, "reason": "NO_SET", "summary": {"trust": {"ok": False, "reasons": [{"code": code}], "line": line}, "no_page": page, "tests_state": _tests_state(report)}}
    rows = _requirements(document, sources, left_out, views)
    code_of = {sid: row["code"] for row in rows for sid in row["sids"]}
    on_row = {row["code"]: [str(sid) for sid in row["sids"]] for row in rows}
    by_canon: dict[str, list[str]] = {}
    for mapping in document["source_to_canonical_mappings"]:
        for creq in mapping["canonical_requirement_ids"]:
            by_canon.setdefault(creq, []).append(mapping["source_requirement_id"])
    missing = [case["case_id"] for case in document["test_cases"] if case["case_id"] not in numbers]  # the number is the document's: a guess of the order is the wrong number
    labels = case_labels(document, numbers)
    own = {case["case_id"]: list(dict.fromkeys(code_of[sid] for creq in case["requirement_ids"] for sid in by_canon.get(creq, ()))) for case in document["test_cases"]}
    refs = Counter(code for codes in own.values() if len(codes) < WIDE for code in codes)
    home = {case: THROUGH if not codes or len(codes) >= WIDE else min(codes, key=lambda code: refs[code]) for case, codes in own.items()}
    cases = [{"key": case["case_id"], "id": labels[case["case_id"]], "home": home[case["case_id"]], "reqs": own[case["case_id"]], "kinds": _kinds(case["categories"]),
              "high": case["priority"] == "HIGH", "title": case["title"], "aim": case["objective"], "pre": listed_preconditions(list(case["preconditions"]), case, mark, True),  # the page numbers the list
              "steps": [list(row) for row in step_texts(case, mark)]} for case in document["test_cases"]]
    signed = {row["code"]: f"№ {row['code']}" if row.get("plain") else row["code"] for row in rows}  # a number the document gives is said as it is, a number by order as «№ n»

    def name(code: str) -> str:
        return signed.get(code, code)

    said = {"SREQ-": {sid: name(code) for sid, code in code_of.items()}, "CREQ-": {creq: ", ".join(dict.fromkeys(name(code_of[sid]) for sid in sids)) for creq, sids in by_canon.items()}, "TC-": {**{case_id: f"ТК-{number}" for case_id, number in numbers.items()}, **labels},
            "line": {sid: row["line"] for row in rows if row["line"] for sid in row["sids"]},
            "head": _answer_heads(rows, sources), "rows": on_row,
            "CAP-": {str(item["capability_id"]): f"«{str(item['capability_id']).split('-', 2)[-1]}»" for item in document.get("operation_capabilities") or []},
            "EXP-": {expectation["expectation_id"]: labels[case["case_id"]] for case in document["test_cases"] if labels[case["case_id"]] for step in case["steps"] for expectation in step["expectations"]}}  # the words of the ids for a text of the report (``say_ids``)

    def plain(text: Any) -> str:  # the ids of the package are the numbers of the document; the line of the note goes by the rule of the file of requirements
        return _shown(_swap(_swap(_swap(str(text), "SREQ-", said["SREQ-"]), "CREQ-", said["CREQ-"]), "TC-", said["TC-"]))

    divergences: dict[str, list[dict[str, Any]]] = {}
    read_notes: dict[str, list[dict[str, Any]]] = {}  # a phrase read in no way: said under the requirement, no count, no red
    questions: dict[str, list[dict[str, str]]] = {}
    seen: set[tuple[str, str]] = set()
    loose = 0

    def ask(sid: str, what: Any, question: Any) -> None:
        code, text = code_of[sid], " ".join(plain(question).split())
        if text and (code, text.casefold()) not in seen:  # a question with no words is none
            seen.add((code, text.casefold()))
            questions.setdefault(code, []).append({"what": plain(what), "ask": plain(question)})

    told = 0  # the divergences: a pair of many requirements stands under each of them and is one
    texts = {str(row["source_requirement_id"]): str(row.get("text") or "") for row in [*document["source_requirements"], *left_out]}

    def owners(token: str) -> list[str]:  # the id of the package itself, else the requirements whose words hold that mark of the document (the reading the stop gives, ``scope_pause._owners``)
        return [token] if token in code_of else [sid for sid, text in texts.items() if token and sid in code_of and holds_mark(text, token)]

    for note in notes:
        named = list(dict.fromkeys(sid for token in dict.fromkeys(note.get("numbers") or [str(note.get("number") or "")]) for sid in owners(token)))
        kind = note.get("kind")
        if not named:
            loose += 1
        elif kind == "pair" or kind not in ("question", "gap") and note.get("doc") and note.get("code"):  # a pair; an old phrase read in both halves has no topic
            found = {"topic": plain(note["topic"]), "doc": plain(note["doc"]), "code": plain(note["code"]), "why": plain(note["why"]), "at": [_shown(place) for place in note["places"]]} if kind == "pair" else \
                    {"doc": plain(note["doc"]), "code": plain(note["code"]), "at": [_shown(place) for place in note.get("places") or []]}
            told += 1
            for sid in named:
                divergences.setdefault(code_of[sid], []).append(found)
        elif kind in ("question", "gap"):
            for sid in named:
                ask(sid, note.get("topic") or "", note.get("ask") or "")
        else:  # an old phrase read in no way: one phrase, no empty half, no divergence
            for sid in named:
                read_notes.setdefault(code_of[sid], []).append({"text": plain(note.get("text") or ""), "at": [_shown(place) for place in note.get("places") or []]})
    for row in asked:
        named = [sid for sid in dict.fromkeys([row["source_requirement_id"]] if "source_requirement_id" in row else [sid for creq in row["requirement_ids"] for sid in by_canon.get(creq, ())]) if sid in code_of]
        loose += not named  # a question about a number the document does not have is counted, not lost
        for sid in named:
            ask(sid, row.get("what") or "", row["ask"])
    for row in rows:
        row["div"], row["note"], row["ask"] = divergences.get(row["code"], []), read_notes.get(row["code"], []), questions.get(row["code"], [])
        del row["sids"]

    extra: dict[str, Any] = {}
    if "added" in (report.get("complement") or {}):
        extra = {"complement": _complement(report["complement"], cases, {sid: name(code) for sid, code in code_of.items()})}

    state, stats = _tests_state(report), report.get("execution_stats") or {}
    tests = {"total": stats["total"], "passed": stats.get("passed", 0), "failed": stats.get("failed", 0) + stats.get("errors", 0)} if state == "ran" else None
    fallen, unsure = _falls(report, document, tied) if state == "ran" else ([], [])
    checks = _checks(execution, automation) if state == "ran" else None
    marks = _proven(rows, own, checks, unsure)
    fell = _fell(rows, own, fallen)
    silent = dict(Counter(row["kind"] for row in fallen if row["kind"]))  # the falls that say nothing of the code, by their kind
    red = [row["code"] for row in rows if row["div"] or row["code"] in fell]  # the requirements the code does differently: read so in the code, or a test fell on its check
    of_document = {code for code, sids in on_row.items() if not all(sid.startswith(OUTSIDE) for sid in sids)}  # «вне документов»: a case of the file of cases is no requirement of the document

    def of_how_many(said: Collection[str]) -> int:
        """Of how many requirements *said* is said: those of the document, and the named ones beside them; every row where the run has none of a document."""
        return len(of_document | set(said)) if of_document else len(rows)

    for row in rows:
        row["tested"] = marks.get(row["code"], "")
    for row in cases:
        row["tested"] = (checks or {}).get(row["key"], "")
    generated, accepted = acceptance.get("generated"), acceptance.get("accepted")
    left = generated - accepted if acceptance.get("outcome") == "PARTIAL" and isinstance(generated, int) and isinstance(accepted, int) else 0
    metadata = document.get("metadata") or {}
    gaps = list(dict.fromkeys(code_of[sid] for gap in acceptance.get("coverage_gaps") or [] for sid in by_canon.get(str(gap.get("requirement")), ())))  # codes: the page finds the row by one and says «№» itself
    for row in rows:
        if row["code"] in gaps:
            row["gap"] = True
    docs = list(dict.fromkeys(row["doc"] for row in rows if row["doc"])) or [str(name) for name in metadata.get("documentation") or []][:1]
    given = {"state": "open", "tests": "", **(result or {})}
    shown = {"left": left, "written": generated, "tests": tests, "fallen": fallen, "told": told, "restored": len(acceptance.get("restored") or [])}
    data = {"mode": "review", "run": str(report["run_id"])[:8], "set": set_mark(document, labels), "date": _date(document, report), "title": (metadata.get("subject") or {}).get("name") or "",
            "docs": docs, "written": generated, "accepted": accepted, "left": left, "verdict": acceptance.get("outcome") == "ACCEPTED_WHOLE", "gaps": gaps, "sown": canaries.get("seeded"),
            "caught": canaries.get("caught"), "norun": state == "norun", "tests_state": state, "tests": tests, "fallen": fallen, "unsure": unsure, "red": red, "requirements": rows, "cases": cases,
            "result": {"state": given["state"], "line": _result_line(given, state, shown)}, "zephyr": list(zephyr), "advice": (report.get("zephyr_said") or {}).get("page"), "pick": pickable(report), "restored": len(rejected_apart(report)[0]), "chosen": chosen, **extra,
            **({"nocode": True} if report.get("no_code") and not red else {}), **({"nodoc": True} if report.get("no_document") and not red else {})}

    named_out = set_trust.lost_of((chosen or {}).get("named") or {}, (chosen or {}).get("held") or ())  # the file to load is the one of the choice: what is said of it counts its cases
    found = set_trust.reasons(report, document, named_out, [str(row["source_requirement_id"]) for row in left_out])
    lost = {reason["code"]: set(reason["sids"]) for reason in found if "sids" in reason}

    def split(sids: Collection[str]) -> tuple[list[str], list[str]]:
        """The rows of the page all of whose requirements are among *sids*, and the ones some of whose are: a line of the document may hold several."""
        whole = [row["code"] for row in rows if set(on_row[row["code"]]) <= set(sids)]
        return whole, [row["code"] for row in rows if row["code"] not in whole and set(on_row[row["code"]]) & set(sids)]

    without, parted = split(lost.get("NO_CASE", ()))
    parted = [row["code"] for row in rows if row["code"] in parted or row["code"] not in without and set(on_row[row["code"]]) & lost.get("PART_CUT", set())]  # the cases of the rest cannot stand for the whole of a line
    (wrong, wrong_part), bare = split(lost.get("TAKEN_OUT", ())), split(set_trust.taken_out(report, document, named_out)[1])
    for row in rows:
        if row["code"] in parted:
            row.setdefault("cut_part", "для части строки кейсов нет")
    shown_codes = {"NO_CASE": (without, []), "PART_CUT": (parted, []), "TAKEN_OUT": (wrong, wrong_part)}
    reasons = [reason for reason in found if reason["code"] not in set_trust.COVERAGE]
    unrowed = lost.get("NO_CASE", set()) - {sid for row in rows for sid in on_row[row["code"]]}  # out of the scope with no line on the page: the reason stays, report.md names it
    reasons += [{"code": code} for code in set_trust.COVERAGE if shown_codes[code][0] or code == "NO_CASE" and unrowed]
    reasons = [{key: value for key, value in reason.items() if key != "sids"} | ({"codes": shown_codes[reason["code"]][0], **({"part": part} if (part := shown_codes[reason["code"]][1]) else {})}
                                                                            if reason["code"] in shown_codes else {}) for reason in reasons]
    said_reasons = [{**reason, **{key: [name(code) for code in reason[key]] for key in ("codes", "part") if key in reason}} for reason in reasons]
    nothing = (report.get("zephyr_file") or {}).get("in_file") == 0  # every case stays in Zephyr as it was
    ways = (report.get("load") or {}).get("columns") or ()
    chooses = bool(ways) and (len(ways) > 1 or ways[0]["load"] is None)
    head, why = set_trust.said(said_reasons, canaries, every=not any(bare), nothing=nothing, chooses=chooses)
    line = f"{head}: {why}."
    others = set_trust.said(said_reasons, canaries, without=set_trust.COVERAGE, nothing=nothing, chooses=chooses)[1]  # the report names the requirements without a case once, in its scope line: its trust line has the rest
    short = line if not reasons else f"{head}: {others}." if others else f"{head}."
    data["says"] = {"ok": not reasons, "head": head, "why": why, "line": line, "own": OWN_CHECK if canaries.get("seeded") else ""}
    weight = Counter(code for code in home.values() if code != THROUGH)
    one = loose % 10 == 1 and loose % 100 != 11
    loose_said = (f"Ещё {loose} {_plural(loose, 'вопрос', 'вопроса', 'вопросов')} {'не привязан' if one else 'не привязаны'} к требованиям: {'он' if one else 'они'} в questions-for-analyst.md."
                  if loose else "")
    if loose:
        data["loose"] = loose_said  # the page says it in the words of the report
    asked_codes = [row["code"] for row in rows if row["ask"]]
    ranked = sorted(asked_codes, key=lambda code: (-weight[code], asked_codes.index(code)))
    flat = len({weight[code] for code in asked_codes}) == 1
    top = ranked[:TOP_FLAT if flat else TOP]
    asks = sum(len(row["ask"]) for row in rows)
    names = ", ".join(name(code) for code in top) + (f" и ещё {len(asked_codes) - len(top)}" if len(asked_codes) > len(top) else "")
    tail = f"(всего вопросов {asks} по {len(asked_codes)} {_plural(len(asked_codes), 'требованию', 'требованиям', 'требованиям')})"  # the questions and the requirements are told apart: «и ещё 5» counts the requirements
    counted = counted_pairs([note for note in notes if note.get("kind") == "pair"], placed([*document["source_requirements"], *left_out], views), sources)
    blamed = _blamed_note(report, fell)
    if blamed:
        data["blamed"] = blamed  # the page says it under its head
    summary = {"trust": {"ok": not reasons, "reasons": reasons, "line": line, "short": short, "taken_out": _taken_lines([name(code) for code in wrong], [name(code) for code in bare[0]], added_to)}, "tests_state": state,
               "scope": {"requirements": of_how_many(without), "without": [name(code) for code in without], "part": [name(code) for code in parted]},  # the count of the requirements of the document, the unit of the person
               "code": {"divergent": [row["code"] for row in rows if row["div"]], "fell": fell, "red": red, "divergences": told, "setup": sum(1 for row in fallen if row["setup"]), "check": sum(1 for row in fallen if not row["kind"]), "silent": silent,
                        "tests": tests, "proven": {"x": sum(1 for mark in marks.values() if mark == "passed"), "y": of_how_many([code for code, mark in marks.items() if mark == "passed"])} if checks is not None else None,
                        "line": code_line_shown(_code_line(of_how_many(red), red, [row["code"] for row in rows if row["div"]], fell, state, tests, silent, sum(1 for row in fallen if not row["kind"]),
                                           given["state"] == "accepted", [name(code) for code in red], tests["failed"] if tests and given["state"] == "open" and not fallen else 0, counted), report, red) + (f" {blamed}" if blamed else ""),
                        "by_hand": _by_hand_line(document, cases) if checks is not None and state == "ran" else ""},
               "questions": {"top": top, "requirements": len(asked_codes), "total": asks, "names": names, "tail": tail,
                             "line": f"Главные вопросы аналитику — по требованиям {names} {tail}." if asked_codes else
                             loose_said or "Вопросов аналитику по требованиям нет."},
               "numbers": {"requirements": len(rows), "cases": len(cases), "written": generated, "accepted": accepted, "left": left, "without_case": len(without), "cut_part": len(parted)}, "loose": loose}
    if unread := sum(1 for note in notes if unread_pair(note)):  # «не найдено» is not said over a disagreement the package did not read
        data["unread_pairs"] = UNREAD_PAIRS.format(unread)
        read = summary["code"]["line"]
        summary["code"]["line"] = data["unread_pairs"] if not read or "не найдено" in read else f"{read} {data['unread_pairs']}"
    return {"data": None if missing else data, "summary": summary, "said": said, "reason": "NO_NUMBER" if missing else None, **({"missing": missing} if missing else {})}


KIND_WORDS = {"neg": "проверки отказа", "edge": "проверки границы", "pos": "проверки обычного случая", "none": "ни одной проверки"}  # «закрывает пропуск: у LIST-2 не было …»


def gap_words(gaps: list[list[str]], names: Mapping[str, str]) -> list[str]:
    return [f"у {names.get(item, '—')} не было {KIND_WORDS[kind]}" for item, kind in gaps]


_LACK_SIGNS = ("не хватает", "отсутству", "недоста", "не покрыт", "не проверя", "не проверен")  # beside the word «нет»: a note that says a check is lacking


def _says_lacking(note: str) -> bool:
    text = note.casefold()
    return any(sign in text for sign in _LACK_SIGNS) or "нет" in (word.strip(".,:;!?«»()—-") for word in text.split())


def nothing_added(facts: Mapping[str, Any], escape: Callable[[str], str] = str) -> str:
    """The words of a complement that left the set as it was: nothing was lacking, the review took none of what was written, or the review left a note that names no case — of a
    lacking check where the note says so.  *escape* — of the reviewer's words, for the report."""
    same = f"набор тот же, что в прогоне {str(facts['from'])[:8]}."
    if facts.get("refused"):
        return f"Дописано кейсов: {facts['refused']}, ревью их не приняло — {same}"
    if notes := [note.removeprefix(NO_CASE_NAMED).rstrip(".") for note in facts.get("base_notes") or () if note.startswith(NO_CASE_NAMED)]:
        lacking = [text for text in notes if _says_lacking(text)]
        quoted = "; ".join(f"«{escape(text)}»" for text in lacking or notes)
        if not lacking:
            return f"Ревью оставило замечание к набору: {quoted} — {same}"
        return f"Ревью назвало недостающую проверку, пакет её не дописал: {quoted}. Добавьте её в документ или попросите новый прогон: {same}"
    return f"Недостающих проверок не нашлось: {same}"
