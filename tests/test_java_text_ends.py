"""The shared Java lexer reads a text as javac does: a lone carriage return ends a line, and a text that javac would read otherwise — by a
unicode escape, or by a character nobody sees — is named, never read as it looks (C20, guard of the repair)."""
from __future__ import annotations

import pytest

from tools.java_text import java_obscured, java_spans, mask_java_comments, mask_java_contents


def test_a_carriage_return_ends_a_line_comment() -> None:
    assert mask_java_comments("int a; // c\rint b;\n") == "int a;     \rint b;\n"


def test_a_carriage_return_ends_a_string() -> None:
    assert mask_java_contents('String s = "ab\rint x;\n') == 'String s = "  \rint x;\n'


def test_a_block_comment_keeps_its_carriage_returns_in_the_mask() -> None:
    assert mask_java_comments("/* a\rb\r\nc */int x;") == "    \r \r\n    int x;"


def test_a_name_in_backticks_does_not_cross_a_carriage_return() -> None:
    assert java_spans("x `a\rb` y") == []


@pytest.mark.parametrize("text", [
    "int \\u0061 = 1;",  # a letter of the code
    "// c \\u000a assertEquals(1, 2);",  # a line break inside a comment: javac reads the rest as code
    'String s = "\\u0022; fail(); //";',  # a quote inside a string: javac closes the string there
    "/* \\u002a/ int x; */",  # the end of a comment
    "int a = 1; \\uuu0020 int b;",  # any number of u
    "int a = 1; \\\\\\u0061;",  # three backslashes: the last one is an escape
])
def test_a_unicode_escape_that_javac_reads_is_named(text: str) -> None:
    assert java_obscured(text) == "unicode-escape"


@pytest.mark.parametrize("text", [
    'String s = "caf\\u00e9";',  # a letter of a text, not of the code
    "int a = 1; // \\\\u000a is a backslash and text",  # an even number of backslashes: no escape
    'String s = "\\\\u0022";',
    "String s = \"Ольга\"; // комментарий\n",
    "int a = 1;\r\nint b = 2;\n",
])
def test_a_text_without_such_an_escape_is_not_named(text: str) -> None:
    assert java_obscured(text) is None


@pytest.mark.parametrize("text", [
    "int a\u200b = 1;",  # a zero-width space inside the code
    "int a = 1;\ufeff",  # a mark of the byte order
    "int a = 1;\x00",
    "int a = 1;\x1b",
    "int a = 1; // \u202e\u2066 hidden",  # a bidi control in a comment changes what the reviewer sees
    'String s = "a\u202eb";',  # and in a string
])
def test_a_character_nobody_sees_is_named(text: str) -> None:
    assert java_obscured(text) == "invisible"


def test_a_zero_width_space_inside_a_string_or_a_comment_is_only_text() -> None:
    assert java_obscured('String s = "a\u200bb"; // c\u200bd\n') is None
