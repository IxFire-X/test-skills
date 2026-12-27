"""``--docs путь#Раздел`` — one section of a Markdown analytics file instead of the whole file.

A section is an ATX heading (``# …`` to ``###### …``, outside code fences) and everything up to the next heading of the same or
a higher level.  The model reads a *view* of it: the file with every line outside the section left empty, so the lines of the
section keep the numbers they have in the source file — the provenance ``путь:строка`` and the order check
``SOURCE_REQUIREMENT_ORDER`` depend on them.  Where the section starts below line 1, line 1 names the file and the lines.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
import json
import re
import unicodedata
from pathlib import PurePosixPath
from typing import NamedTuple, Sequence

_FENCE = re.compile(r"\s*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+){0,3}(`{3,}|~{3,})(.*)")  # on the line of an item of a list too: «1. ```sh»
_CLOSING = re.compile(r"\s*(`{3,}|~{3,})\s*$")
_FORMER_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")  # up to 0.12: any such line opened a block or closed one, whatever stood after the signs
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+")  # the opening of a heading line; the title is cut by hand below: a lazy `(.*?)[ \t]*$` and a `[ \t]+#+$` are n squared on a long run of blanks


def _title_of(rest: str) -> str:
    """The title of a heading: *rest* (what follows the hashes and the blank after them) without trailing blanks and without a closing run of hashes
    that a blank sets off (``Title ##``), its words separated by one space."""
    rest = rest.rstrip(" \t")
    bare = rest.rstrip("#")
    if bare != rest and bare.endswith((" ", "\t")):
        rest = bare
    return " ".join(rest.split())


SECTION_JOIN = " || "  # the headings of several sections of one file in the one ``section`` of an entry


class Section(NamedTuple):
    heading: str
    level: int
    first: int  # 1-based line of the heading
    last: int   # 1-based line of the last line of the section


class SectionMissing(ValueError):
    code = "TASK_DOC_SECTION_MISSING"


ANSWERS_NAME = "otvety.md"  # the file of the answers of the human beside a document: «otvety.md» or «<name>.otvety.md»
ASSUMED = "Допущение (не ответ аналитика)"  # an answer of that file which begins so is a guess made for the human, not the word of the analyst


def is_answers_file(path: str) -> bool:
    """A document of --docs that is the file of answers: no list of requirements, its lines are no numbers of them, its adding is a round of questions."""
    name = str(path).replace("\\", "/").rsplit("/", 1)[-1]
    return name == ANSWERS_NAME or name.endswith("." + ANSWERS_NAME)


def split_spec(raw: str) -> tuple[str, str | None]:
    """``docs/a.md#Раздел`` → ``("docs/a.md", "Раздел")``; without ``#`` the whole file (``None``)."""
    path, found, heading = str(raw).partition("#")
    return (path, " ".join(heading.split()) or None) if found else (str(raw), None)


def text_lines(text: str) -> list[str]:
    """The lines of a document as an editor numbers them and ``<path>:<line>`` cites them: only LF ends one, the CR of CRLF goes with it.  ``str.splitlines`` ends a line at U+2028,
    U+2029, NEL, VT, FF and a lone CR too — a break no editor shows, and every number below it would move.  A text with no LF at all (the old Mac form) ends its lines at CR.
    The one reading of the lines of a document."""
    lines = text.split("\n" if "\n" in text else "\r")
    if lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def opens_fence(line: str) -> str:
    """The signs of the fence *line* opens a block of code with, else "": three or more backticks or tildes; backticks with another backtick after them (```a```) are code in a line.  The
    rule of CommonMark, but for the indent: a block in a list stands deeper."""
    found = _FENCE.match(line)
    return found[1] if found and not (found[1][0] == "`" and "`" in found[2]) else ""


def closes_fence(line: str, fence: str) -> bool:
    """Whether *line* closes the block opened by *fence*: the same sign, no fewer of them, nothing after them."""
    return (found := _CLOSING.match(line)) is not None and found[1].startswith(fence)


def code_blocks(lines: Sequence[str]) -> tuple[list[tuple[int, int]], list[int]]:
    """``([(the line of the opening fence, the line of the closing one)], [the lines that open a fence no line closes])``, 1-based.  Such a fence opens no block: the lines after it are read as text,
    since a requirement in excess is seen by the person and one that is gone is not.  The one reading of the blocks of code: of a document, of OpenSpec, of the pictures and of the pause."""
    longest, closed_by = {"`": 0, "~": 0}, []  # per line: the longest closing fence of each kind after it — one pass back, so no opening is searched for in vain
    for line in reversed(lines):
        closed_by.append((longest["`"], longest["~"]))
        if (signs := opens_fence(line)) and closes_fence(line, signs):
            longest[signs[0]] = max(longest[signs[0]], len(signs))
    blocks, unclosed, fence, since = [], [], "", 0
    for number, (line, after) in enumerate(zip(lines, reversed(closed_by)), start=1):
        if fence:
            if closes_fence(line, fence):
                blocks.append((since, number))
                fence = ""
        elif signs := opens_fence(line):
            if after["`~".index(signs[0])] >= len(signs):
                fence, since = signs, number
            else:
                unclosed.append(number)
    return blocks, unclosed


def commented_lines(lines: list[str], mask: list[bool]) -> list[bool]:
    """Which of ``lines`` lie in a comment of several lines; one that no line outside the blocks of code closes is none.  A comment begun after other words of a line takes the lines after it: the line itself is read.
    It begins there only where nothing follows its ``<!--``: with words after it the sign is a word of the text, and no arrow below closes it."""
    last = max((number for number, (line, fenced) in enumerate(zip(lines, mask)) if not fenced and "-->" in line), default=-1)  # an arrow of a diagram closes nothing
    found, inside = [], False
    for number, (line, fenced) in enumerate(zip(lines, mask)):
        held = inside or not fenced and line.lstrip().startswith("<!--") and number <= last
        found.append(held)
        rest = line.rpartition("-->")[2] if held else line  # what stands after the comment, where it ends on this line
        if held and "-->" not in line:
            inside = True
        else:
            at = -1 if fenced else rest.rfind("<!--")
            inside = at >= 0 and not rest[at + 4:].strip() and number < last  # `<!--` between backticks is followed by one of them
    return found


def doubted_blocks(lines: Sequence[str]) -> list[tuple[int, int]]:
    """The blocks of ``code_blocks`` that were not closed in their place, by their trace: another block opens inside one (a closing fence has no word after it), one of the other sign opens inside
    and its end is left over below, or a fence of its own sign is left over below."""
    blocks, unclosed = code_blocks(lines)
    left = {sign: max((number for number in unclosed if opens_fence(lines[number - 1])[0] == sign), default=0) for sign in "`~"}
    return [(first, last) for first, last in blocks if last < left[(fence := opens_fence(lines[first - 1]))[0]]
            or any(signs.startswith(fence) or signs and signs[0] != fence[0] and last < left[signs[0]] for signs in map(opens_fence, lines[first:last - 1]))]


def hidden_headings(text: str) -> list[tuple[int, list[tuple[int, str]]]]:
    """``[(the line of a doubted block, [(line, title) of each heading in it])]``.  A heading in it is told from a comment of the code by its level: one the document has outside its blocks, the lone
    title of the document aside; where no heading is left outside them, the levels sections are written with."""
    lines, seen = text_lines(text.removeprefix("\ufeff")), headings(text)
    levels = {level for _line, level, _title in seen} - ({1} if sum(level == 1 for _line, level, _title in seen) == 1 else set()) or {2, 3}
    found = []
    for first, last in doubted_blocks(lines):
        inside = [(number, _title_of(line[match.end():])) for number, line in enumerate(lines[first:last - 1], start=first + 1) if (match := _HEADING.match(line)) and len(match[1]) in levels]
        found += [(first, inside)] if inside else []
    return found


def headings(text: str, former: bool = False) -> list[tuple[int, int, str]]:
    """``(line, level, title)`` of every ATX heading outside the blocks of code and the comments of several lines, in file order.  *former*: as up to 0.12, for a run begun then (``model_records.run_sections``)."""
    if former:
        return _former_headings(text)
    # Notepad saves with a BOM; a heading on the first line is still a heading (the digests stay those of the bytes)
    lines = text_lines(text.removeprefix("\ufeff"))
    code = {number for first, last in code_blocks(lines)[0] for number in range(first, last + 1)}
    hidden = commented_lines(lines, [number in code for number in range(1, len(lines) + 1)])
    return [(number, len(match.group(1)), _title_of(line[match.end():])) for number, (line, commented) in enumerate(zip(lines, hidden), start=1)
            if not commented and number not in code and (match := _HEADING.match(line))]


def _former_headings(text: str) -> list[tuple[int, int, str]]:
    found: list[tuple[int, int, str]] = []
    fence: str | None = None
    # Notepad saves with a BOM; a heading on the first line is still a heading (the digests stay those of the bytes)
    for number, line in enumerate(text_lines(text.removeprefix("﻿")), start=1):
        opening = _FORMER_FENCE.match(line)
        if opening:
            mark = opening.group(1)
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        match = _HEADING.match(line)
        if match:
            title = _title_of(line[match.end():])
            found.append((number, len(match.group(1)), title))
    return found


def find_section(text: str, heading: str, path: str = "", former: bool = False) -> Section:
    """The first heading whose title is *heading* (whitespace-normalised, case-sensitive) with the section it opens; *former*: as for ``headings``."""
    rows = headings(text, former)
    wanted = " ".join(heading.split())
    for index, (line, level, title) in enumerate(rows):
        if title == wanted:
            last = len(text_lines(text))
            for later_line, later_level, _later in rows[index + 1:]:
                if later_level <= level:
                    last = later_line - 1
                    break
            return Section(title, level, line, last)
    if not rows:
        raise SectionMissing(f"TASK_DOC_SECTION_MISSING: в {path or 'файле'} нет ни одного заголовка с # — разделы видны только в Markdown; "
                             "fix: назовите документ целиком — тот же путь в --docs, без #раздела")
    from tools.secret_rules import quoted_line_rule  # a title is shown as every line quoted from a document is: the one check of the text a person is shown

    suffix = PurePosixPath(path).suffix or ".md"
    listing = "; ".join(f"{'#' * level} {'(заголовок не показан)' if quoted_line_rule(suffix, title) else title} (строка {line})"
                        for line, level, title in rows)
    raise SectionMissing(f"TASK_DOC_SECTION_MISSING: в {path or 'файле'} нет заголовка «{wanted}»; заголовки файла: {listing}; "
                         "fix: --docs путь#Заголовок — точный текст заголовка без # (регистр важен)")


CHAPTERS_SAID = 3  # chapters named to reach another heading of the same title


def twins(text: str, name: str) -> tuple[list[int], list[Section]]:
    """``(the lines of the headings with the title *name*, the chapters ``path#Section`` reaches the later ones by)``: the heading over a twin, where it is the first of its own title and does not
    hold the twin that is read, the first one, as well.  ``CHAPTERS_SAID`` of them at most; one pass."""
    first: dict[str, int] = {}
    lines, over, chapters = [], [], []  # *over*: the headings the line stands under, the outermost first
    for row in headings(text):
        line, level, title = row
        first.setdefault(title, line)
        while over and over[-1][1] >= level:
            over.pop()
        if title == name:
            if lines and over and over[-1][2] and first[over[-1][2]] == over[-1][0] > lines[0] and over[-1][2] not in chapters[:CHAPTERS_SAID]:
                chapters.append(over[-1][2])
            lines.append(line)
        over.append(row)
    return lines, [find_section(text, chapter) for chapter in chapters[:CHAPTERS_SAID]]


def visible(text: str) -> str:
    """*text* without the signs that are not seen or that turn a text over (the format signs of Unicode: zero width, the direction of the text), the other control signs a space."""
    return "".join(" " if unicodedata.category(sign) == "Cc" and sign not in "\n\t" else sign for sign in text if unicodedata.category(sign) != "Cf")


_NOT_LED_SHOWN, _HEADING_CHARS = 8, 120


def not_led(text: str, leaves: Sequence[tuple[str | None, int, int, int]]) -> str | None:
    """Of a document told apart by its runs alone (*leaves*: ``(heading, first line, last line, numbers)``, a number in one of them at the most): the headings beside them that no run was led
    for — whether they hold requirements the code cannot tell.  None where nothing stands beside, or the numbers of several sections tell."""
    from tools.secret_rules import quoted_line_rule  # as ``find_section``

    numbered = sum(bool(number) for *_where, number in leaves)
    if numbered > 1 or any(title is None for title, *_rest in leaves):
        return None
    level = min(find_section(text, str(title)).level for title, *_rest in leaves)
    rows = [title for line, depth, title in headings(text) if depth == level and not any(first <= line <= last for _title, first, last, _number in leaves)]
    shown = ", ".join(f"«{title[:_HEADING_CHARS]}»" for title in map(visible, rows[:_NOT_LED_SHOWN]) if quoted_line_rule(".md", title) is None)
    more = f" и ещё {len(rows) - _NOT_LED_SHOWN}" if len(rows) > _NOT_LED_SHOWN else ""
    why = "номера требований есть только в одном разделе, нужны ли остальные" if numbered else "в документе нет номеров требований, все ли разделы пройдены"
    return f"{why}, код не знает; без прогона: {shown}{more}" if rows else None


def left_out_parts(text: str, named: Sequence[Section]) -> tuple[tuple[int, int] | None, list[tuple[int, str, str | None]]]:
    """What a view of the *named* sections hides: ``(the lines of the intro, (line, heading, None) of the top-level sections no named section overlaps)``, and, for a heading of any level a named section lies in
    but does not take whole, ``(line, heading, that heading)`` of each of its own subsections that none of them overlaps — the neighbour of the subsection named is the likeliest miss.  The intro is the text before the first
    subsection (a heading of the second level or below) that no named section holds — and, where the chapters are headings of the first level (more than one), the text before the first
    heading, since a chapter's own text is no intro.  The top level is the one of the chapters: the shallowest level of the headings, leaving out the title of the document — a lone first heading of the
    first level — so it is the second level under a title, or the third where there is no second.  ``None`` and ``[]`` where nothing of the kind is left out."""
    found = headings(text)
    lines = text_lines(text.removeprefix("\ufeff"))

    def held(first: int, last: int) -> bool:
        return any(section.first <= last and first <= section.last for section in named)

    firsts = sum(1 for _line, level, _title in found if level == 1)
    chapters = firsts > 1
    first_sub = next((line for line, level, _title in found if chapters or level >= 2), len(lines) + 1)
    marks = {line for line, _level, _title in found}
    intro = [number for number in range(1, min(first_sub, len(lines) + 1)) if lines[number - 1].strip() and number not in marks and not held(number, number)]
    titled = firsts == 1 and found[0][1] == 1  # a lone first heading of the first level is the title of the document, not a chapter
    top = min((level for _line, level, _title in (found[1:] if titled else found)), default=1)

    def last_of(index: int) -> int:
        return next((later - 1 for later, later_level, _later in found[index + 1:] if later_level <= found[index][1]), len(lines))

    def beside(rows: Sequence[int], chapter: str | None) -> list[tuple[int, str, str | None]]:
        """Of the headings *rows* of one level those no named section overlaps, and what stands beside a named one inside the others, level by level; one named whole hides nothing."""
        said = []
        for index in rows:
            line, _level, title = found[index]
            last = last_of(index)
            if not held(line, last):
                said.append((line, title, chapter))
            elif not any(section.first <= line and last <= section.last for section in named):
                inside = list(itertools.takewhile(lambda position: found[position][0] <= last, range(index + 1, len(found))))
                child = min((found[position][1] for position in inside), default=0)
                said += beside([position for position in inside if found[position][1] == child], title)
        return said

    return ((intro[0], intro[-1]) if intro else None), beside([index for index, row in enumerate(found) if row[1] == top], None)


def split_sections(text: str, lines: Sequence[int], cap: int, within: Sequence[Section] = ()) -> list[tuple[str | None, int]] | None:
    """The sections a file (or the sections *within* it) is told apart by, in file order, as ``(heading, numbers)``; *lines* — the sorted 1-based lines that carry a number.
    A section of more than *cap* numbers whose own lines above its first sub-heading carry none gives its sub-sections instead; a section without numbers below another is left out.
    None where headings do not tell the numbers apart: one section only, or a title another heading repeats (``find_section`` would take the first)."""
    rows = headings(text)

    def count(first: int, last: int) -> int:
        return bisect.bisect_right(lines, last) - bisect.bisect_left(lines, first)

    def expand(title: str | None, line: int, level: int, last: int) -> list[tuple[str | None, int, int]]:
        found = count(line, last)
        below = [row for row in rows if line < row[0] <= last and row[1] > level]
        if found <= cap or not below:
            return [(title, found, line)]
        top = min(row[1] for row in below)
        tops = [row for row in below if row[1] == top]
        if count(line, tops[0][0] - 1):
            return [(title, found, line)]
        ends = [row[0] - 1 for row in tops[1:]] + [last]
        return [leaf for (child, _level, name), end in zip(tops, ends) for leaf in expand(name, child, top, end) if leaf[1]]

    roots = [(item.heading, item.first, item.level, item.last) for item in within] or [(None, 0, 0, len(text_lines(text)))]
    leaves = [leaf for root in roots for leaf in expand(*root)]
    if (not within and len(leaves) < 2) or any(title is not None and find_section(text, title).first != line for title, _n, line in leaves):
        return None
    return [(title, found) for title, found, _line in leaves]


def outside_digest(text: str, names: Sequence[str]) -> str | None:
    """The digest of what a view of the sections *names* of a file hides — the lines outside them as they are — with the titles named beside them.  None where a
    title named stands twice: the section read could be another."""
    titles = sorted({" ".join(name.split()) for name in names})
    rows = headings(text)
    if any(sum(title == name for _line, _level, title in rows) != 1 for name in titles):
        return None
    inside = {number for name in titles for section in [find_section(text, name)] for number in range(section.first, section.last + 1)}
    outside = [line for number, line in enumerate(text_lines(text), start=1) if number not in inside]
    return "sha256:" + hashlib.sha256(json.dumps([titles, outside], ensure_ascii=False).encode("utf-8")).hexdigest()


def view(text: str, section: Section | Sequence[Section], path: str, *, note: bool = True) -> str:
    """The file with the lines outside *section* (one, or several of one file) empty: the lines of the section keep their source numbers.  ``note`` puts
    on the empty line 1 what the file is (for the model); without it the text is the section alone (for the code's inventory)."""
    sections = [section] if isinstance(section, Section) else sorted(section, key=lambda item: item.first)
    lines = text_lines(text)
    out = [""] * len(lines)
    for item in sections:
        out[item.first - 1:item.last] = lines[item.first - 1:item.last]
    if note and sections[0].first > 1:
        names = ", ".join(f"«{item.heading}»" for item in sections)
        out[0] = (f"<!-- {'раздел' if len(sections) == 1 else 'разделы'} {names} файла {path}, строки {', '.join(f'{item.first}–{item.last}' for item in sections)}; "
                  "остальные строки пусты, номера строк исходные -->")
    return "\n".join(out) + "\n"


def resolve_spec(project, raw: str) -> tuple[str, str | None]:
    """The path and the heading of a ``--docs`` value: a file that really has ``#`` in its name stays a whole file."""
    from pathlib import Path

    from tools.stack_catalog import inside_unlinked  # only a value with a section asks the disk here

    if "#" not in raw or ((path := inside_unlinked(Path(project), raw)) is not None and path.is_file()):
        return str(raw), None
    return split_spec(raw)


def view_name(path: str, heading: str | Sequence[str]) -> str:
    """The file name of the view of the sections of a file inside ``<run>/doc-sections/`` (one view per path and headings; one heading — as it always was)."""
    names = [heading] if isinstance(heading, str) else list(heading)
    return hashlib.sha256((f"{path}#" + "#".join(" ".join(name.split()) for name in names)).encode("utf-8")).hexdigest()[:16] + ".md"
