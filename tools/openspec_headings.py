"""What OpenSpec reads as a heading of a spec.md or of a delta — one reading for the composition of the requirements and for the scope of an update of cases — and the one warning
of a file about what of it is not read.

The rules are those of OpenSpec 2.3.0: a line of a fenced block is no heading, the case of the letters of a heading does not matter, any ``####`` line is a scenario and one with nothing under it is
none, a removal may be a list.  Where the package leaves them on purpose: a fence that no line closes is no block (OpenSpec reads the rest of the file as code) — the lines after it are read as text
and the file says so, since a requirement in excess is seen by the person and one that is gone is not.  Every line of a file either is of a requirement that is read or is named to the person: a heading
written almost by the form (an indent, a no-break space, another word or level) is of a kind of its own, ends the requirement above it and is said — but a heading that names no requirement, under one that has
no scenario yet, is a part of it, as OpenSpec reads it; a requirement in a comment is none.  A heading that calls itself a requirement is none but ``### Requirement:``, whatever its level.
A place looks like a requirement (``left_out``) when it calls itself one, or has where no requirement takes it what a requirement has: a SHALL or a scenario.  Those are the places the package
counts and says; the words beside the requirements are none.
``legacy`` reads as an earlier package did (``LEGACY_0_11``; True: up to 0.10.1): the marking of a run recorded then is reconciled with its sources at every read and must come out as it
was written.  Offsets are those of the text as it is given; a byte order mark is no part of the first line.  Pure: no input, no output.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from typing import Iterable, NamedTuple, Sequence

from tools.doc_sections import code_blocks, commented_lines as _commented, doubted_blocks
from tools.secret_rules import quoted_line_rule

BOM = "\ufeff"
UNREAD = " — не прочитано: "  # the line of a file about its headings that are read neither as a requirement nor as a scenario
LEGACY_0_11 = "0.11"  # the headings as 0.11 read them: a heading almost by the form is a line of the text
KEPT = " — подзаголовок оставлен в требовании "  # the line of a file about its headings that are a part of a requirement
UNCLOSED = "блок кода не закрыт, строки после него прочитаны как текст"  # in the same line of a file: a fence that nothing closes
_LEGACY = re.compile(r"^(##\s+[^\n]+|### Requirement:\s*[^\n]+|#### Scenario:\s*[^\n]+)$", re.M)
_LEGACY_PAIR = re.compile(r"^[^\S\n]*(?:[-*+]\s+)?(FROM|TO):\s*`?### Requirement:\s*(.+?)`?\s*$", re.M)  # 0.10.1 began with ``^\s*``: the same pairs, n squared on blank lines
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
_CALLS = r"(?:requirement|требование)(?![^\W\d_])[ \u00a0]?(?:[№#]?[ \u00a0]?[\w.-]{0,4}\d[\w.-]{0,4})?[ \u00a0]?(?:\*\*|__)?:"  # «Requirement: …», «Требование 3: …»; «Requirements:» is none
_CALLED_HEADING = re.compile(rf"{_INDENT}#{{1,6}}(?!#){_BLANK}(?:\*\*|__)?{_CALLS}", re.IGNORECASE)
_CALLED_LINE = re.compile(rf"{_INDENT}(?:[-*+][ \t]+)?(?:\*\*|__)?{_CALLS}", re.IGNORECASE)  # the same in the words of the text
_A_SCENARIO = re.compile(r"scenario|сценарий", re.IGNORECASE)  # a heading that says it is a scenario: of no requirement, it is what is left of one
_ITEM = re.compile(r"[ \t]*(?:[-*+]|\d{1,4}[.)]|[^\W\d_]\)|[^\W\d_]{1,6}-?\d{1,4}[.)])[ \t]")  # a line of a list: a place of its own
_NORM = re.compile(r"\b(?:SHALL|MUST|SHOULD)\b|\b(?i:долж(?:ен|на|но|ны))\b")  # a rule in a section the package takes no requirement from
_STRICT = re.compile(r"\b(?:SHALL|MUST|SHOULD)\b")  # the words of a requirement itself: beside the section of requirements the Russian words of a rule are often of an explanation
_SOUGHT = re.compile(_NORM.pattern + r"|\b(?i:shall|must|обязан|обязана|обязано|обязаны|необходимо|следует|требуется|запрещено|запрещается|нельзя)\b|\b(?i:обязательн)")  # in an item or a row of requirements a rule is written in small letters too
_REASON = re.compile(r"\W*(?:reason|migration|причина|миграция)\b", re.IGNORECASE)  # the words the form puts under a removed requirement
_WORDS = re.compile(r"[^\W_]+|/")
_PURPOSE = {"purpose", "назначение", "цель"}  # a sentence about the whole area, often a SHALL
_NOTHING = {"", "none", "n/a", "na", "nothing", "нет", "отсутствуют"}  # a section left empty in words
_NOT = {"no", "none", "nothing", "not", "нет", "ничего", "не", "без", "отсутствуют"}
# a sentence of these words alone, one of ``_NOT`` among them, says the section is empty: a name of a requirement has a word of its own
_NOTHING_SAID = _NOT | set("""there are is were was in this change to the requirement requirements removed remove removals removal modified renamed renames changes applicable added
требований требования удалённых удаленных удалённые удаленные удалений удаления удаляется удаляются удаляем удалено изменений изменённых измененных изменения изменилось
переименований переименованных применимо в этом изменении""".split())
_OPENS = _NOTHING_SAID | {word[:end] for word in _NOTHING for end in range(1, len(word) + 1)}  # what the first word of a line that says «nothing» can be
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
    """Which of ``lines`` belong to a fenced block, its fences too, and the numbers (from 0) of the lines that open a fence no line closes (``code_blocks``)."""
    whole, mask = "\n".join(lines), [False] * len(lines)
    if "```" not in whole and "~~~" not in whole:
        return mask, set()  # no signs of a fence in the file: there is no block to look for
    blocks, unclosed = code_blocks(lines)
    for first, last in blocks:
        mask[first - 1:last] = [True] * (last - first + 1)
    return mask, {number - 1 for number in unclosed}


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


def _swallowed(lines: list[str]) -> set[int]:
    """The numbers (from 0) of the lines of a requirement in a block of code that was not closed in its place (``doubted_blocks``).  An example of a specification in a block of its own is none."""
    return {number for first, last in doubted_blocks(lines) for number in range(first, last - 1) if (named := _REQUIREMENT.match(lines[number])) and named[1].strip()}


def _odd(line: str) -> str:
    """The kind of a line written almost as a heading of OpenSpec; empty for a heading by the form and for a line of the text."""
    if "#" not in line[:4]:
        return ""  # each form below has its first sign after three blanks at most: a line of the text is told at once
    if _ODD_OPERATION.match(line) and not ((section := _SECTION.match(line)) and _title(section[1]).casefold() in _SECTIONS):
        return "operation"
    if _ODD_SCENARIO.match(line) and not _SCENARIO.match(line):
        return "form"
    if (named := _REQUIREMENT.match(line)) and named[1].strip():
        return ""
    return "other" if _ODD_REQUIREMENT.match(line) or _ODD_OTHER.match(line) or _CALLED_HEADING.match(line) else ""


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
    commented = _commented(lines, mask) if now and "<!--" in text else [False] * len(lines)
    swallowed = _swallowed(lines) if now and any(mask) else set()  # only a block can swallow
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
        elif line[:1] != "#" and section != "REMOVED Requirements":
            pass  # every heading below begins with «#», but a removal of a list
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
        if kind == "other" and now and bare and section != "REMOVED Requirements" and not (_ODD_REQUIREMENT.match(line) or _CALLED_HEADING.match(line)):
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
    mask = _masked(lines)[0]
    hidden = mask if legacy == LEGACY_0_11 else [one or two for one, two in zip(mask, _commented(lines, mask))]  # an example in a comment renames nothing
    return [(match[1], match[2].strip().removesuffix("`").strip()) for line, unread in zip(lines, hidden) if not unread and (match := _PAIR.match(line))]


def _says_nothing(line: str) -> bool:
    if (head := _WORDS.search(line)) and head[0].casefold() not in _OPENS:
        return False  # most lines: the words of the whole line are not taken apart
    words = [word.casefold() for word in _WORDS.findall(line)]
    return "".join(words) in _NOTHING or bool(_NOT.intersection(words)) and _NOTHING_SAID.issuperset(words)


def left_out(text: str, found: Sequence[Heading], delta: bool) -> list[tuple[int, str, str, bool]]:
    """``(line, kind, words, like)`` of what of a file is read neither as a requirement nor as a scenario; *like* — the place looks like a requirement: it is one of those the package counts.
    Kinds: of a heading "other", "form", "empty", "comment", "fence"; "named" — a heading or a line that calls itself a requirement where «other» is not said; "orphan" — a scenario of no requirement;
    "loose" — text of no requirement: each place that looks like one, and the first line of the words beside them; "removed" — what a ``## REMOVED Requirements`` holds that names no requirement by
    the form; "renamed" — a FROM or TO not by the form.  Requirements are looked for in their sections, in a file that has none of them anywhere but in the sentence of «Purpose»: there every
    heading of no requirement, every scenario of none and every line with a rule of ``_SOUGHT`` is a place — a paragraph of a section that holds a requirement only with a capital rule or «должен».  Beside them only the capital SHALL, MUST and SHOULD make one."""
    raws = text.split("\n")
    lines = [raw.removeprefix(BOM if number == 0 else "").rstrip("\r") for number, raw in enumerate(raws)]
    mask, _unclosed = _masked(lines)
    hidden = [one or two for one, two in zip(mask, _commented(lines, mask))] if "<!--" in text else mask
    at = {item.line: item for item in found}
    said: list[list] = []
    taken = ("ADDED Requirements", "MODIFIED Requirements", "REMOVED Requirements") if delta else ("Requirements",)
    sought = ("ADDED Requirements", "MODIFIED Requirements") if delta else ("Requirements",)
    sectioned = any(item.kind == "section" and item.name in _SECTIONS.values() for item in found)
    section, open_, told, named = "", True, False, False  # open_: no requirement of the section yet; told: its place is said; named: a REMOVED that names a requirement
    opened = False  # a section of the file has begun: before the first one a specification holds its requirements
    absorbed, paragraph, purpose = False, False, ""  # absorbed: the line is of a requirement or of a place already counted; purpose: "" outside «Purpose», "begins", "first" (its sentence), "over"
    pending: list | None = None  # a heading that is a place if a SHALL or a scenario stands under it; one «named» that gets none is not said
    first: tuple[int, str, str] | None = None  # the first line of a REMOVED that is no name

    breaks = [item.line for item in found if item.kind in ("section", "operation")]
    requirements = [item.line for item in found if item.kind == "requirement"]

    def held(after: int) -> bool:  # a requirement is taken between this line and the next section
        stop, first = bisect_right(breaks, after), bisect_right(requirements, after)  # both in the order of the lines: a file of thousands of sections is read once
        return first < len(requirements) and (stop == len(breaks) or requirements[first] < breaks[stop])

    holds = held(0)

    def close() -> None:
        if first is not None:
            said.append([first[0], "loose" if named and first[1] == "removed" else first[1], first[2], False])

    for number, line in enumerate(lines, start=1):
        item = at.get(number)
        if item is not None:
            paragraph = False
        if item is not None and item.kind in ("section", "operation"):
            opened, holds = True, held(number)
            close()
            section, open_, told, named, first = item.name if item.kind == "section" else "", True, False, False, None
            absorbed, pending, purpose = False, None, "begins" if section.casefold() in _PURPOSE else ""
            continue
        removal = section in ("REMOVED Requirements", "RENAMED Requirements")
        top = not delta and not opened
        here = section in sought or top and not sectioned  # where requirements are looked for
        if item is not None and item.kind in ("requirement", "other", "comment"):
            open_, pending = False, None
            absorbed = item.kind != "comment"
            named = named or item.kind == "requirement"
            heading = text[item.start:item.end]
            if item.kind == "comment":
                said.append([number, "comment", heading, False])
            if section == "REMOVED Requirements" and item.kind == "other" and not _REASON.match(item.name):
                said.append([number, "removed", item.name, False])
            if item.kind == "other":
                like = not removal and (here or bool(_ODD_REQUIREMENT.match(line) or _CALLED_HEADING.match(line)))
                row = [number, "other" if section in sought or top else "named", heading, like]
                said.append(row)
                if not like and not removal and purpose != "first":
                    pending = row
            continue
        if item is not None and item.kind in ("scenario", "empty", "form", "fence"):
            row = [number, item.kind, text[item.start:item.end], False]
            if item.kind in ("empty", "form", "fence"):
                said.append(row)
            if item.kind != "fence" and pending is not None:
                pending[3], pending = True, None
            elif item.kind != "fence" and not absorbed and not removal and (here or _A_SCENARIO.search(line)):
                row[3] = absorbed = told = True  # the lines under it are its own
                if item.kind == "scenario":  # an empty one and one not by the form are said above
                    row[1] = "orphan"
                    said.append(row)
            if item.kind in ("empty", "form") or row[1] == "orphan":
                continue  # said once, in its own words
        if hidden[number - 1]:
            continue
        if not line.strip():
            paragraph, purpose = False, "over" if purpose == "first" else purpose
            continue
        purpose = "first" if purpose == "begins" else purpose
        if _says_nothing(line):
            continue
        listed = _ITEM.match(line) is not None or line.lstrip().startswith("|")
        wide = (section in sought or here and not purpose) and (listed or not holds)  # beside requirements that are taken a paragraph is an introduction: narrow words
        rule = (_SOUGHT if wide else _NORM if section in sought or not sectioned and purpose != "first" else None if purpose else _STRICT) if not removal else None
        ruled = item is None and rule is not None and rule.search(line) is not None
        if pending is not None and ruled:
            pending[3], pending = True, None
        if item is None and not absorbed and not removal:
            if _CALLED_LINE.match(line):
                said.append([number, "named", line.strip(), True])
                absorbed, told = True, True
                continue
            if ruled:
                if not paragraph or listed:
                    said.append([number, "loose", line.strip(), True])
                    told = True
                paragraph = True
                continue
        if told:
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
            said.append([number, "loose", line.strip(), False])
            told = True
    close()
    return sorted(tuple(row) for row in said if row[1] != "named" or row[3])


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


def unread_line(path: str, found: Sequence[tuple[int, str, str]], cases: bool = True) -> str:
    """The one warning of a file about what of it is not read — ``(line, kind, heading)`` each: the places and what to write.  *cases*: a run that writes cases, so it may say there will be none."""
    said = []
    found = [(line, "other" if kind == "named" else kind, heading) for line, kind, heading in found]
    spaced = [("spaced" if kind == "other" and (heading != heading.lstrip() or "\u00a0" in heading) else kind, line, heading) for line, kind, heading in found]
    for kind, note in (("other", "требование пишется «### Requirement: <имя>»"), ("spaced", "пробел в начале строки или неразрывный пробел, заголовок пишется без них"), ("form", "сценарий пишется «#### Scenario: <имя>»"), ("empty", "пустой сценарий, под ним ни строки"),
                       ("comment", "требование в комментарии"), ("orphan", "сценарий без требования над ним"), ("loose", "текст вне требований" + (", кейсов по нему не будет" if cases else ""))):
        rows = [f"строка {line} «{shown_heading(heading)}»" for at, line, heading in spaced if at == kind]
        if rows:
            more = f" и ещё {len(rows) - 5}" if len(rows) > 5 else ""
            said.append(f"{', '.join(rows[:5])}{more} ({note})")
    head = UNREAD if said else " — "
    said += [f"строка {line}: {UNCLOSED}" for line, kind, _heading in found if kind == "fence"][:1]  # the first: the lines after it are all read as text
    return f"{path}:{found[0][0]}{head}{'; '.join(said)}"
