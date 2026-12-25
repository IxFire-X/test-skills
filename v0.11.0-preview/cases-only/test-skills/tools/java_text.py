"""The one lexer of Java text (W2.3): the spans of comments and literals, and the masks built on them — for the map of existing tests
(mode A), the hints on generated tests and the checks of generated tests (mode B).  A literal ends at its quote or at the end of its
line (a Java string does not cross lines; a line ends at ``\\n``, ``\\r\\n`` or a lone ``\\r``), a text block ``\"\"\"`` at an unescaped ``\"\"\"``, a comment at its end or at the end of the
text; a Kotlin name in backticks (``fun `doesn't fail`()``) is code up to its closing backtick on its line.  String operations, and one
pattern of a single character (linear on any text) to jump over the code between them; every mask keeps each offset and every line break.  ``java_obscured`` names a text javac reads otherwise than it looks."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right

_STRINGS, _CHAR = frozenset({"string", "text"}), frozenset({"char"})  # the kinds of literals: strings and text blocks, chars
_OPENER = re.compile("[/\"'`]")  # the characters a comment or a literal can start with: the code between two of them is not walked
_EOL = re.compile("[\r\n]")  # a line ends at either: javac reads a lone carriage return as a line break
_REST_OF_LINE = re.compile("[^\r\n]+")
_ESCAPE = re.compile(r"(?<!\\)\\+u+([0-9a-fA-F]{4})")  # ``\u0061``: javac reads it before the text is split into tokens; from the first backslash of a run only (a start inside the run fails the same way and rescanned the rest of it)
_CONTROL = re.compile("[\x00-\x08\x0b\x0e-\x1f\x7f]")  # no tab, line break or form feed
_NOT_ASCII = re.compile("[^\x00-\x7f]")
_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")  # they change the order of what a reviewer reads

def java_spans(text: str) -> list[tuple[str, int, int, int, int]]:
    """``[(kind, start, end, opening, closing)]`` of the comments and literals in order: kind ``comment``, ``string``, ``text`` (a text
    block), ``char`` or ``name`` (a Kotlin name in backticks, kept by every mask); ``opening`` and ``closing`` — the length of the delimiters inside ``[start, end)``, ``closing`` 0 when unclosed."""
    found, index, length = [], 0, len(text)
    while opener := _OPENER.search(text, index):
        index = opener.start()
        char = text[index]
        if text.startswith("//", index):
            line_end = _EOL.search(text, index)
            end = length if line_end is None else line_end.start()
            found.append(("comment", index, end, 0, 0))
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = length if end < 0 else end + 2
            found.append(("comment", index, end, 0, 0))
        elif text.startswith('"""', index):
            end, escaped = index + 3, False
            while end < length and (escaped or not text.startswith('"""', end)):
                escaped = not escaped and text[end] == "\\"
                end += 1
            closed = 3 if end < length else 0
            end += closed
            found.append(("text", index, end, 3, closed))
        elif char == "`" and (end := text.find("`", index + 1)) > 0 and _EOL.search(text, index, end) is None:  # a quote inside it opens nothing
            end += 1
            found.append(("name", index, end, 1, 1))
        elif char in "\"'":
            end, escaped = index + 1, False
            while end < length and text[end] not in "\r\n" and (escaped or text[end] != char):
                escaped = not escaped and text[end] == "\\"
                end += 1
            closed = int(end < length and text[end] == char)
            end += closed
            found.append(("string" if char == '"' else "char", index, end, 1, closed))
        else:
            index += 1
            continue
        index = end
    return found


def _blank(piece: str) -> str:
    """Spaces for every character but a line break (``\\n`` and ``\\r``)."""
    return _REST_OF_LINE.sub(lambda found: " " * len(found.group()), piece)


def _masked(text: str, whole: frozenset[str], inner: frozenset[str]) -> str:
    """``text`` with every comment and every literal of a kind in ``whole`` blank, a literal of a kind in ``inner`` blank inside its
    delimiters, the other literals as they are."""
    out, at = [], 0
    for kind, start, end, opening, closing in java_spans(text):
        out.append(text[at:start])
        if kind == "comment" or kind in whole:
            out.append(_blank(text[start:end]))
        elif kind in inner:
            out += [text[start:start + opening], _blank(text[start + opening:end - closing]), text[end - closing:end]]
        else:
            out.append(text[start:end])
        at = end
    out.append(text[at:])
    return "".join(out)


def mask_java_noncode(text: str, *, keep_quotes: bool = False) -> str:
    """Comments and quoted literals blank, braces and line breaks kept (``keep_quotes``: a string keeps its quotes, a char never does)."""
    return _masked(text, _CHAR, _STRINGS) if keep_quotes else _masked(text, _STRINGS | _CHAR, frozenset())


def mask_java_comments(text: str) -> str:
    """Comments blank, literals as they are (the paths and view names of the existing tests are in strings)."""
    return _masked(text, frozenset(), frozenset())


def mask_java_contents(text: str) -> str:
    """Comments and the contents of every literal blank, the delimiters kept (chars too) — the code of the hints on generated tests."""
    return _masked(text, frozenset(), _STRINGS | _CHAR)


def java_obscured(text: str) -> str | None:
    """Why ``text`` is not read by javac as it looks, or None: ``unicode-escape`` — a ``\\uXXXX`` outside a literal, or one of an ASCII character
    anywhere (javac reads it before the tokens: ``\\u000a`` ends a comment, ``\\u0022`` closes a string); ``invisible`` — a control character,
    a character of the category Cf outside a literal and a comment (zero-width, byte-order mark), a control of the direction of the text anywhere
    (it changes what a reviewer sees).  A repair is not judged by a reading that javac does not share."""
    spans = java_spans(text)
    starts = [row[1] for row in spans]

    def kind_at(at: int) -> str:
        index = bisect_right(starts, at) - 1
        return spans[index][0] if index >= 0 and at < spans[index][2] else "code"

    for found in _ESCAPE.finditer(text):
        if found.group().index("u") % 2 == 1 and (kind_at(found.start()) in ("code", "comment") or int(found.group(1), 16) < 0x80):  # an odd run of backslashes: the last one is no escaped backslash
            return "unicode-escape"
    if _CONTROL.search(text):
        return "invisible"
    for found in () if text.isascii() else _NOT_ASCII.finditer(text):
        char = found.group()
        category = unicodedata.category(char)
        if category == "Cc" or char in _BIDI or (category == "Cf" and kind_at(found.start()) == "code"):
            return "invisible"
    return None
