"""What OpenSpec reads as a heading of a spec.md or of a delta — one reading for the composition of the requirements and for the scope of an update of cases — and the one warning
of a file about what of it is not read.

The rules are those of OpenSpec 2.3.0: a line of a fenced block is no heading, the case of the letters of a heading does not matter, any ``####`` line is a scenario and one with nothing under it is
none, a removal may be a list.  Where the package leaves them on purpose: a fence that no line closes is no block (OpenSpec reads the rest of the file as code) — the lines after it are read as text
and the file says so, since a requirement in excess is seen by the person and one that is gone is not.  Every line of a file either is of a requirement that is read or is named to the person: a heading
written almost by the form (an indent, a no-break space, another word or level) is of a kind of its own, ends the requirement above it and is said — but a heading that names no requirement, under one that has
no scenario yet, is a part of it, as OpenSpec reads it; a requirement in a comment is none.
``legacy`` reads as an earlier package did (``LEGACY_0_11``; True: up to 0.10.1): the marking of a run recorded then is reconciled with its sources at every read and must come out as it
was written.  Offsets are those of the text as it is given; a byte order mark is no part of the first line.  Pure: no input, no output.
"""
from __future__ import annotations

import re
from typing import Iterable, NamedTuple, Sequence

from tools.secret_rules import quoted_line_rule

BOM = "\ufeff"
UNREAD = " — не прочитано: "  # the line of a file about its headings that are read neither as a requirement nor as a scenario
LEGACY_0_11 = "0.11"  # the headings as 0.11 read them: a heading almost by the form is a line of the text
KEPT = " — подзаголовок оставлен в требовании "  # the line of a file about its headings that are a part of a requirement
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
_BLANK = r"[ \t\u00a0]*"  # what stands after the signs of a heading, the no-break space of a copied text too
_INDENT = r"[ \u00a0]{0,3}"  # more is code
_ODD_OPERATION = re.compile(rf"{_INDENT}#{{1,6}}{_BLANK}(?:(?i:added|modified|removed|renamed)[ \u00a0](?i:requirements?)|ADDED|MODIFIED|REMOVED|RENAMED)[ \t\u00a0:#]*$")
_ODD_REQUIREMENT = re.compile(rf"{_INDENT}#{{2,3}}(?!#){_BLANK}(?:requirement|требование)\b[^:]{{0,40}}:", re.IGNORECASE)
_ODD_SCENARIO = re.compile(rf"{_INDENT}#{{2,6}}(?!#){_BLANK}(?:scenario|сценарий)[ \u00a0]*:", re.IGNORECASE)
_ODD_OTHER = re.compile(rf"{_INDENT}###(?!#){_BLANK}[^\s#]")
_NORM = re.compile(r"\b(?:SHALL|MUST|SHOULD)\b|\b(?i:долж(?:ен|на|но|ны))\b")  # a rule in a section the package takes no requirement from
_REASON = re.compile(r"\W*(?:reason|migration|причина|миграция)\b", re.IGNORECASE)  # the words the form puts under a removed requirement
_WORDS = re.compile(r"[^\W_]+|/")
_PURPOSE = {"purpose", "назначение", "цель"}  # a sentence about the whole area, often a SHALL
_NOTHING = {"", "none", "n/a", "na", "nothing", "нет", "отсутствуют"}  # a section left empty in words
_NOT = {"no", "none", "nothing", "not", "нет", "ничего", "не", "без", "отсутствуют"}
# a sentence of these words alone, one of ``_NOT`` among them, says the section is empty: a name of a requirement has a word of its own
_NOTHING_SAID = _NOT | set("""there are is were was in this change to the requirement requirements removed remove removals removal modified renamed renames changes applicable added
требований требования удалённых удаленных удалённые удаленные удалений удаления удаляется удаляются удаляем удалено изменений изменённых измененных изменения изменилось
переименований переименованных применимо в этом изменении""".split())
_ENDS = ("section", "requirement", "other", "operation", "comment", "")  # what ends the block of a requirement
_ODD_PAIR = re.compile(r"[\W_]*(?:FROM|TO)[\W_]*:", re.IGNORECASE)
_SECTIONS = {name.casefold(): name for name in ("Requirements", "ADDED Requirements", "MODIFIED Requirements", "REMOVED Requirements", "RENAMED Requirements")}


class Heading(NamedTuple):
    # "section", "requirement", "scenario", "empty" (a scenario with nothing under it), "other" (a heading that names no requirement by the form), "form" (a scenario not by the form),
    # "inner" (such a heading that is a part of the requirement above it), "operation" (a section of a delta not by the form), "comment" (a requirement in a comment), "swallowed" (a requirement in a block of code that was not closed in its place),
    # "fence" (opened, never closed); "" — legacy: only ends the block above
    kind: str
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


def _commented(lines: list[str], mask: list[bool]) -> list[bool]:
    """Which of ``lines`` lie in a comment of several lines, ``<!--`` at the beginning of a line; one that no line closes is none."""
    last = max((number for number, line in enumerate(lines) if "-->" in line), default=-1)
    found, inside = [], False
    for number, (line, fenced) in enumerate(zip(lines, mask)):
        if not inside and not fenced and line.lstrip().startswith("<!--") and number <= last:
            inside = True
        found.append(inside)
        if inside and "-->" in line:
            inside = False
    return found


def _swallowed(lines: list[str], mask: list[bool], unclosed: set[int]) -> set[int]:
    """The numbers of the lines of a requirement in a block of code that was not closed in its place: another block opens inside it (a closing fence has no word after it),
    or a fence is left over below.  An example of a specification in a block of its own is none."""
    found: set[int] = set()
    held: list[int] = []
    fence, odd = "", False
    leftover = {sign: max((number for number in unclosed if lines[number].lstrip().startswith(sign)), default=-1) for sign in "`~"}
    for number, (line, fenced) in enumerate(zip(lines, mask)):
        if not fenced:
            continue
        if not fence:
            opening = _FENCE.match(line)
            fence, held, odd = opening[1] if opening else "", [], False
            continue
        if (closing := _CLOSING.match(line)) and closing[1].startswith(fence):
            if odd or number < leftover[fence[0]]:
                found.update(held)
            fence = ""
        elif (inner := _FENCE.match(line)) and inner[1].startswith(fence) and inner[2].strip() and "`" not in inner[2]:
            odd = True
        elif (named := _REQUIREMENT.match(line)) and named[1].strip():
            held.append(number)
    return found


def _odd(line: str) -> str:
    """The kind of a line written almost as a heading of OpenSpec; empty for a heading by the form and for a line of the text."""
    if _ODD_OPERATION.match(line) and not ((section := _SECTION.match(line)) and _title(section[1]).casefold() in _SECTIONS):
        return "operation"
    if _ODD_SCENARIO.match(line) and not _SCENARIO.match(line):
        return "form"
    if (named := _REQUIREMENT.match(line)) and named[1].strip():
        return ""
    return "other" if _ODD_REQUIREMENT.match(line) or _ODD_OTHER.match(line) else ""


def block_end(found: Sequence[Heading], index: int, text: str, legacy: bool | str = False) -> int:
    """Where the block of the requirement ``found[index]`` of *text* ends."""
    ends = ("section", "requirement", "") if legacy else _ENDS
    return next((item.start for item in found[index + 1:] if item.kind in ends), len(text))


def headings(text: str, legacy: bool | str = False) -> list[Heading]:
    """The headings of *text* in its order."""
    if legacy is True:
        return _legacy(text)
    raws = text.split("\n")
    lines = [raw.removeprefix(BOM if number == 0 else "").rstrip("\r") for number, raw in enumerate(raws)]
    found: list[Heading] = []
    offset, section = 0, ""
    bare = False  # the requirement above has no scenario yet
    waiting: int | None = None  # the scenario nothing stands under yet
    mask, unclosed = _masked(lines)
    now = legacy != LEGACY_0_11
    commented = _commented(lines, mask) if now else [False] * len(lines)
    swallowed = _swallowed(lines, mask, unclosed) if now else set()
    for number, (raw, line, fenced) in enumerate(zip(raws, lines, mask), start=1):
        at = offset + (1 if number == 1 and raw.startswith(BOM) else 0)
        offset += len(raw) + 1
        if waiting is not None and line.strip():
            if not fenced and (_BODY_END.match(line) or _REQUIREMENT.match(line)):
                found[waiting] = found[waiting]._replace(kind="empty")
            waiting = None
        if number - 1 in swallowed or commented[number - 1]:
            if (match := _REQUIREMENT.match(line)) and match[1].strip():
                bare = False
                found.append(Heading("swallowed" if number - 1 in swallowed else "comment", match[1].strip(), at, at + len(line), number))
            continue
        if fenced:
            continue
        kind = name = ""
        if number - 1 in unclosed:
            kind, name = "fence", line.strip()
        elif now and (kind := _odd(line)):
            name = line.strip()
            if kind == "operation":
                section = ""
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
        if kind == "other" and now and bare and section != "REMOVED Requirements" and not _ODD_REQUIREMENT.match(line):
            kind = "inner"
        if kind:
            bare = kind == "requirement" or bare and kind in ("inner", "fence")
            found.append(Heading(kind, name, at, at + len(line), number))
    if waiting is not None:
        found[waiting] = found[waiting]._replace(kind="empty")
    return found


def steps(text: str) -> dict[str, str]:
    """The scenarios of the text of a requirement: the name, folded to its letters and digits, → the words under it."""
    found = headings(text)
    ends = [item.start for item in found[1:]] + [len(text)]
    return {"".join(_WORDS.findall(item.name)).casefold(): " ".join(text[item.end:end].split()) for item, end in zip(found, ends) if item.kind in ("scenario", "empty")}


def dropped_names(before: str, after: str, names: Iterable[str]) -> list[str]:
    """Which of the scenarios *names* of a requirement (*before*) its new text (*after*) has neither by the name nor by the steps: a scenario with a new name alone is not gone."""
    old, new = steps(before), steps(after)
    fresh = {said for key, said in new.items() if key not in old}
    folded = {name: "".join(_WORDS.findall(name)).casefold() for name in names}
    return [name for name, key in folded.items() if key not in new and (not old.get(key) or old[key] not in fresh)]


def renames(text: str, found: list[Heading], index: int, legacy: bool | str = False) -> list[tuple[str, str]]:
    """``(FROM | TO, name)`` of the lines of the ``## RENAMED Requirements`` section that ``found[index]`` opens."""
    stop = next((item.start for item in found[index + 1:] if item.kind == "section"), len(text))
    body = text[found[index].end:stop]
    if legacy is True:
        return _LEGACY_PAIR.findall(body)
    lines = [line.rstrip("\r") for line in body.split("\n")]
    return [(match[1], match[2].strip().removesuffix("`").strip()) for line, fenced in zip(lines, _masked(lines)[0]) if not fenced and (match := _PAIR.match(line))]


def _says_nothing(line: str) -> bool:
    words = {word.casefold() for word in _WORDS.findall(line)}
    return "".join(_WORDS.findall(line)).casefold() in _NOTHING or bool(words & _NOT) and words <= _NOTHING_SAID


def left_out(text: str, found: Sequence[Heading], delta: bool) -> list[tuple[int, str, str]]:
    """``(line, kind, words)`` of the text of a file that is of no requirement and is no heading, the first line of each place: "loose" — before the first requirement of a section of requirements,
    or a rule in any other section but «Purpose», whose sentence about the whole area is often a SHALL; "removed" — what a ``## REMOVED Requirements`` holds that names no requirement by the form; "renamed" — a FROM or TO not by the form."""
    raws = text.split("\n")
    lines = [raw.removeprefix(BOM if number == 0 else "").rstrip("\r") for number, raw in enumerate(raws)]
    mask, _unclosed = _masked(lines)
    hidden = [one or two for one, two in zip(mask, _commented(lines, mask))]
    at = {item.line: item for item in found}
    said: list[tuple[int, str, str]] = []
    taken = ("ADDED Requirements", "MODIFIED Requirements", "REMOVED Requirements") if delta else ("Requirements",)
    section, open_, told, named = "", True, False, False  # open_: no requirement of the section yet; told: its place is said; named: a REMOVED that names a requirement
    first: tuple[int, str, str] | None = None  # the first line of a REMOVED that is no name

    def close() -> None:
        if first is not None:
            said.append((first[0], "loose" if named and first[1] == "removed" else first[1], first[2]))

    for number, line in enumerate(lines, start=1):
        item = at.get(number)
        if item is not None and item.kind in ("section", "operation"):
            close()
            section, open_, told, named, first = item.name if item.kind == "section" else "", True, False, False, None
            continue
        if item is not None and item.kind in ("requirement", "other", "comment"):
            open_ = False
            named = named or item.kind == "requirement"
            if section == "REMOVED Requirements" and item.kind == "other" and not _REASON.match(item.name):
                said.append((number, "removed", item.name))
            continue
        if hidden[number - 1] or told or _says_nothing(line):
            continue
        if section == "RENAMED Requirements" and delta:
            if _ODD_PAIR.match(line) and not _PAIR.match(line):
                first, told = (number, "renamed", line.strip()), True
            continue
        if section in taken and not open_:
            continue
        if section == "REMOVED Requirements" and delta:
            first, told = (number, "removed", line.strip()), True
        elif section in taken or section.casefold() not in _PURPOSE and _NORM.search(line):
            said.append((number, "loose", line.strip()))
            told = True
    close()
    return sorted(said)


def shown_heading(heading: str) -> str:
    """A heading of a document as a warning quotes it: on one line, short, no field separator of a note, and nothing the rules read as a secret."""
    text = "".join(char for char in heading if char.isprintable()).strip().replace(" — ", " - ")
    if quoted_line_rule(".md", text):
        return "(строка скрыта)"
    return text if len(text) <= 60 else text[:60] + "…"


def kept_line(path: str, found: Sequence[tuple[int, str, str]]) -> str:
    """The one warning of a file about the headings that are a part of a requirement — ``(line, requirement, heading)`` each."""
    rows = [f"«{shown_heading(name)}» (строка {line} «{shown_heading(heading)}»)" for line, name, heading in found]
    return f"{path}:{found[0][0]}{KEPT}{', '.join(rows[:5])}{f' и ещё {len(rows) - 5}' if len(rows) > 5 else ''}; если это отдельное требование, пишется «### Requirement: <имя>»"


def unread_line(path: str, found: Sequence[tuple[int, str, str]]) -> str:
    """The one warning of a file about what of it is not read — ``(line, kind, heading)`` each: the places and what to write."""
    said = []
    spaced = [("spaced" if kind == "other" and (heading != heading.lstrip() or "\u00a0" in heading) else kind, line, heading) for line, kind, heading in found]
    for kind, note in (("other", "требование пишется «### Requirement: <имя>»"), ("spaced", "пробел в начале строки или неразрывный пробел, заголовок пишется без них"), ("form", "сценарий пишется «#### Scenario: <имя>»"), ("empty", "пустой сценарий, под ним ни строки"),
                       ("comment", "требование в комментарии"), ("loose", "текст вне требований, кейсов по нему не будет")):
        rows = [f"строка {line} «{shown_heading(heading)}»" for at, line, heading in spaced if at == kind]
        if rows:
            more = f" и ещё {len(rows) - 5}" if len(rows) > 5 else ""
            said.append(f"{', '.join(rows[:5])}{more} ({note})")
    head = UNREAD if said else " — "
    said += [f"строка {line}: {UNCLOSED}" for line, kind, _heading in found if kind == "fence"][:1]  # the first: the lines after it are all read as text
    return f"{path}:{found[0][0]}{head}{'; '.join(said)}"
