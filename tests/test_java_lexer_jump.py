"""The Java lexer and the brace counter of the code map jump from one mark to the next (v0.9 B1): on every text they find what the walk by
characters found (tests/reference/lexer_before_v09.py)."""
from __future__ import annotations

import random
from typing import Iterator

from tests.reference.lexer_before_v09 import balance_before, java_spans_before
from tools.code_skeleton import _balance
from tools.java_text import java_spans

LINE_PIECES = ["/", "*", '"', "'", "`", "\\", " ", "{", "}", "(", ")", "a", "//", "/*", "*/", '"""', '\\"', "\\\\"]


def _texts(pieces: list[str], seed: int) -> Iterator[str]:
    chance = random.Random(seed)
    for _ in range(20_000):
        yield "".join(chance.choice(pieces) for _ in range(chance.randrange(24)))


def test_the_spans_are_those_of_the_walk_by_characters() -> None:
    differing = [ascii(text) for text in _texts([*LINE_PIECES, "\n"], 7) if java_spans(text) != java_spans_before(text)]
    assert not differing, differing[:3]


def test_the_braces_of_a_line_are_those_of_the_walk_by_characters() -> None:
    differing = [ascii(line) for line in _texts(LINE_PIECES, 11) if _balance(line) != balance_before(line)]
    assert not differing, differing[:3]
