"""What OpenSpec reads as a heading of a spec.md or of a delta — one reading for the composition of the requirements and for the scope of an update of cases — and the one warning
of a file about what of it is not read.

The rules are those of OpenSpec 2.3.0: a line of a fenced block is no heading, the case of the letters of a heading does not matter, any ``####`` line is a scenario and one with nothing under it is
none, a removal may be a list.  Where the package leaves them on purpose: a fence that no line closes is no block (OpenSpec reads the rest of the file as code) — the lines after it are read as text
and the file says so, since a requirement in excess is seen by the person and one that is gone is not.  ``legacy=True`` reads as the package did up to 0.10.1: the marking of a run recorded then is reconciled with its sources at every read and must come out as it
was written.  Offsets are those of the text as it is given; a byte order mark is no part of the first line.  Pure: no input, no output.
"""
from __future__ import annotations

import re
from typing import NamedTuple, Sequence

from tools.secret_rules import quoted_line_rule

BOM = "\ufeff"
UNREAD = " — не прочитано: "  # the line of a file about its headings that are read neither as a requirement nor as a scenario
UNCLOSED = "блок кода не закрыт, строки после него прочитаны как текст"  # in the same line of a file: a fence that nothing closes
_LEGACY = re.compile(r"^(##\s+[^\n]+|### Requirement:\s*[^\n]+|#### Scenario:\s*[^\n]+)$", re.M)
_LEGACY_PAIR = re.compile(r"^[^\S\n]*(?:[-*+]\s+)?(FROM|TO):\s*`?### Requirement:\s*(.+?)`?\s*$", re.M)  # 0.10.1 began with ``^\s*``: the same pairs, n squared on blank lines
_FENCE = re.compile(r"\s*(`{3,}|~{3,})(.*)")
_CLOSING = re.compile(r"\s*(`{3,}|~{3,})\s*$")
_SECTION = re.compile(r"##(?!#)[ \t]+(\S.*)")
_REQUIREMENT = re.compile(r"###[ \t]*requirement:(.*)", re.IGNORECASE)
_SCENARIO = re.compile(r"####(?!#)[ \t]+(.*)")
_OTHER = re.compile(r"###(?!#)[ \t]*\S")
_BODY_END = re.compile(r"#{1,4}[ \t]")
_SCENARIO_WORD = re.compile(r"^(?:scenario|сценарий):\s*", re.IGNORECASE)
_BULLET = re.compile(r"[ \t]*[-*+][ \t]*`?###[ \t]*requirement:(.*)", re.IGNORECASE)
_PAIR = re.compile(r"[ \t]*(?:[-*+][ \t]*)?(FROM|TO):[ \t]*`?###[ \t]*(?i:requirement):(.*)")
_SECTIONS = {name.casefold(): name for name in ("Requirements", "ADDED Requirements", "MODIFIED Requirements", "REMOVED Requirements", "RENAMED Requirements")}


class Heading(NamedTuple):
    kind: str  # "section", "requirement", "scenario", "empty" (a scenario with nothing under it), "other" (a ### that names no requirement), "fence" (opened, never closed); "" — legacy: only ends the block above
    name: str
    start: int
    end: int
    line: int  # 1-based


def _masked(lines: list[str]) -> tuple[list[bool], set[int]]:
    """Which of ``lines`` belong to a fenced block, its fences too, and the numbers (from 0) of the lines that open a fence no line closes: those open no block."""
    longest, closed_by = {"`": 0, "~": 0}, []  # per line: the longest closing fence of each kind after it — one pass back, so no opening is searched for in vain
    for line in reversed(lines):
        closed_by.append(dict(longest))
        if closing := _CLOSING.match(line):
            longest[closing[1][0]] = max(longest[closing[1][0]], len(closing[1]))
    mask, fence, unclosed = [], "", set()
    for number, (line, after) in enumerate(zip(lines, reversed(closed_by))):
        if fence:
            mask.append(True)
            if (closing := _CLOSING.match(line)) and closing[1].startswith(fence):
                fence = ""
            continue
        opening = _FENCE.match(line)
        if opening and not (opening[1][0] == "`" and "`" in opening[2]):  # ```a``` is code in a line, no fence
            if after[opening[1][0]] >= len(opening[1]):
                fence = opening[1]
            else:
                unclosed.add(number)
        mask.append(bool(fence))
    return mask, unclosed


def _title(text: str) -> str:
    """*text* without its closing run of hashes (``Title ##``), cut by hand: a regex for it is n squared on a long run of blanks."""
    text = text.rstrip(" \t")
    bare = text.rstrip("#")
    if bare != text and (not bare or bare.endswith((" ", "\t"))):
        text = bare
    return text.strip()


def _legacy(text: str) -> list[Heading]:
    found, number, counted = [], 1, 0
    for item in _LEGACY.finditer(text):
        number, counted = number + text.count("\n", counted, item.start()), item.start()
        title = item.group().strip()
        if title.startswith("## "):
            kind, name = "section", title[3:].strip()
        elif title.startswith("### Requirement:"):
            kind, name = "requirement", title[len("### Requirement:"):].strip()
        elif item.group().startswith("#### Scenario:"):
            kind, name = "scenario", item.group()[len("#### Scenario:"):].strip()
        else:
            kind, name = "", title
        found.append(Heading(kind, name, item.start(), item.end(), number))
    return found


def headings(text: str, legacy: bool = False) -> list[Heading]:
    """The headings of *text* in its order."""
    if legacy:
        return _legacy(text)
    raws = text.split("\n")
    lines = [raw.removeprefix(BOM if number == 0 else "").rstrip("\r") for number, raw in enumerate(raws)]
    found: list[Heading] = []
    offset, section = 0, ""
    waiting: int | None = None  # the scenario nothing stands under yet
    mask, unclosed = _masked(lines)
    for number, (raw, line, fenced) in enumerate(zip(raws, lines, mask), start=1):
        at = offset + (1 if number == 1 and raw.startswith(BOM) else 0)
        offset += len(raw) + 1
        if waiting is not None and line.strip():
            if not fenced and (_BODY_END.match(line) or _REQUIREMENT.match(line)):
                found[waiting] = found[waiting]._replace(kind="empty")
            waiting = None
        if fenced:
            continue
        kind = name = ""
        if number - 1 in unclosed:
            kind, name = "fence", line.strip()
        elif match := _SECTION.match(line):
            title = _title(match[1])
            kind, name = "section", _SECTIONS.get(title.casefold(), title)
            section = name
        elif (match := _REQUIREMENT.match(line)) and match[1].strip():
            kind, name = "requirement", match[1].strip()
        elif match := _SCENARIO.match(line):
            kind, name = "scenario", _SCENARIO_WORD.sub("", _title(match[1]), count=1).strip()
            waiting = len(found)
        elif _OTHER.match(line):
            kind, name = "other", line.strip()
        elif section == "REMOVED Requirements" and (match := _BULLET.match(line)) and (listed := match[1].strip().removesuffix("`").strip()):
            kind, name = "requirement", listed
        if kind:
            found.append(Heading(kind, name, at, at + len(line), number))
    if waiting is not None:
        found[waiting] = found[waiting]._replace(kind="empty")
    return found


def renames(text: str, found: list[Heading], index: int, legacy: bool = False) -> list[tuple[str, str]]:
    """``(FROM | TO, name)`` of the lines of the ``## RENAMED Requirements`` section that ``found[index]`` opens."""
    stop = next((item.start for item in found[index + 1:] if item.kind == "section"), len(text))
    body = text[found[index].end:stop]
    if legacy:
        return _LEGACY_PAIR.findall(body)
    lines = [line.rstrip("\r") for line in body.split("\n")]
    return [(match[1], match[2].strip().removesuffix("`").strip()) for line, fenced in zip(lines, _masked(lines)[0]) if not fenced and (match := _PAIR.match(line))]


def shown_heading(heading: str) -> str:
    """A heading of a document as a warning quotes it: on one line, short, no field separator of a note, and nothing the rules read as a secret."""
    text = "".join(char for char in heading if char.isprintable()).strip().replace(" — ", " - ")
    if quoted_line_rule(".md", text):
        return "(строка скрыта)"
    return text if len(text) <= 60 else text[:60] + "…"


def unread_line(path: str, found: Sequence[tuple[int, str, str]]) -> str:
    """The one warning of a file about what of it is not read — ``(line, kind, heading)`` each: the places and what to write."""
    said = []
    for kind, note in (("other", "требование пишется «### Requirement: <имя>»"), ("empty", "пустой сценарий, под ним ни строки")):
        rows = [f"строка {line} «{shown_heading(heading)}»" for line, at, heading in found if at == kind]
        if rows:
            more = f" и ещё {len(rows) - 5}" if len(rows) > 5 else ""
            said.append(f"{', '.join(rows[:5])}{more} ({note})")
    head = UNREAD if said else " — "
    said += [f"строка {line}: {UNCLOSED}" for line, kind, _heading in found if kind == "fence"][:1]  # the first: the lines after it are all read as text
    return f"{path}:{found[0][0]}{head}{'; '.join(said)}"
