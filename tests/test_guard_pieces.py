"""C20 step 2, round 2: the guard reads a file as pieces without a rest — every token is in exactly one piece, and what is not understood stays a piece that must be equal.

``pieces(language, source)`` is ``(tokens, leaves)``: the tokens of the text (comments gone, a literal one token) and the leaves — ``(kind, start, end)`` over the tokens — that follow
one another from the first token to the last.  The guard compares leaves; a token no leaf holds would be a change nobody judges."""
from __future__ import annotations

import random

import pytest

from tests.guard_pair_helpers import author_files, reviewer_files
from tools import autotest_guard as guard_module

KINDS = {"import", "package", "header", "field", "initializer", "constructor", "method-header", "statement", "opaque"}


def _cover_is_whole(source: bytes) -> bool:
    got = guard_module.pieces("java", source)
    assert got is not None
    tokens, leaves = got
    cursor = 0
    for leaf in leaves:
        assert leaf.kind in KINDS and leaf.start == cursor and leaf.end > leaf.start, (leaf, cursor)
        cursor = leaf.end
    assert cursor == len(tokens)
    assert "".join(token for leaf in leaves for token in tokens[leaf.start:leaf.end]) == "".join(tokens)
    return True


@pytest.mark.parametrize("source", [source for _name, source in reviewer_files()][::2][:70], ids=lambda value: str(len(value)))
def test_the_pieces_of_a_file_of_the_reader_are_the_file(source: bytes) -> None:
    assert _cover_is_whole(source)


UNBALANCED = {"H52:before", "081-S16:before", "081-S16:after"}  # a bracket that never closes (a lost line of a model): such a file has no pieces, the guard says П10


def test_the_pieces_of_every_file_of_the_reader_and_of_the_first_draft_are_the_file() -> None:
    files = [*reviewer_files(), *author_files()]
    names = {name for name, source in files if guard_module.pieces("java", source) is None}
    assert names == UNBALANCED, names
    for name, source in files:
        if name not in UNBALANCED:
            _cover_is_whole(source)


def test_a_file_cut_anywhere_is_pieces_or_nothing_never_a_crash() -> None:
    chance = random.Random(95)
    sources = [source for _name, source in reviewer_files()]
    for source in chance.sample(sources, 30):
        text = source.decode("utf-8")
        for _ in range(8):
            cut = text[:chance.randrange(len(text))].encode("utf-8")
            got = guard_module.pieces("java", cut)
            if got is not None:
                _cover_is_whole(cut)


def test_a_form_the_guard_cannot_split_is_one_piece_that_must_be_equal() -> None:
    source = b"class T { enum E { A, B(1); E() { } E(int a) { } } @Test void a() { assertEquals(1, f()); } }"
    got = guard_module.pieces("java", source)
    assert got is not None and any(leaf.kind == "opaque" for leaf in got[1])


@pytest.mark.parametrize("source", [b"class T { enum { A } }", b"class T { = 1; }", b"class T { void f() { } } @", b"", b"\xff\xfe"])
def test_a_file_that_is_not_read_has_no_pieces(source: bytes) -> None:
    assert guard_module.pieces("java", source) is None
