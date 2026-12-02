"""The walk by characters of the Java lexer and of the brace counter, as they were before v0.9 B1, kept only to be compared with the ones that jump
from mark to mark: ``java_spans`` of tools/java_text.py and ``_balance`` of tools/code_skeleton.py of commit 686ba032, copied and renamed,
nothing else of those modules is here.

Used by tests/test_java_lexer_jump.py.
"""
from __future__ import annotations


def java_spans_before(text: str) -> list[tuple[str, int, int, int, int]]:
    """``[(kind, start, end, opening, closing)]`` of the comments and literals in order: kind ``comment``, ``string``, ``text`` (a text
    block), ``char`` or ``name`` (a Kotlin name in backticks, kept by every mask); ``opening`` and ``closing`` — the length of the delimiters inside ``[start, end)``, ``closing`` 0 when unclosed."""
    found, index, length = [], 0, len(text)
    while index < length:
        char = text[index]
        if text.startswith("//", index):
            end = text.find("\n", index)
            end = length if end < 0 else end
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
        elif char == "`" and (end := text.find("`", index + 1)) > 0 and "\n" not in text[index:end]:  # a quote inside it opens nothing
            end += 1
            found.append(("name", index, end, 1, 1))
        elif char in "\"'":
            end, escaped = index + 1, False
            while end < length and text[end] != "\n" and (escaped or text[end] != char):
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


def balance_before(line: str) -> tuple[int, int]:
    """``{`` less ``}`` and ``(`` less ``)`` of a line outside its strings and its ``//`` comment."""
    if not ('"' in line or "'" in line or "//" in line):  # most lines: counted at the speed of the string methods
        return line.count("{") - line.count("}"), line.count("(") - line.count(")")
    braces, parens, quote, index = 0, 0, "", 0
    while index < len(line):
        char = line[index]
        if quote:
            index += 2 if char == "\\" else 1
            quote = "" if char == quote else quote
            continue
        if char in "\"'":
            quote = char
        elif line.startswith("//", index):
            break
        else:
            braces += (char == "{") - (char == "}")
            parens += (char == "(") - (char == ")")
        index += 1
    return braces, parens
