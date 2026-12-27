"""v0.11 В1: the choice of cases a person gives back — the line the page of the acceptance puts together («Выбор кейсов be081fec-d2b2: снять ТК-25
(дубль), ТК-26; всего 92; код XXXX») and the numbers of a phrase («25:дубль,42.2»), read by one closed grammar.  A line is data: a reason is a word of
``WHY``, a case is a number of the page, nothing else passes and nothing of the line is repeated in a refusal.  The code of a line is FNV-1a of its tokens,
as the page's own function computes it: it shows a copy that went wrong, not a forgery."""
from __future__ import annotations

import re
from dataclasses import dataclass

DOUBLE = "дубль"
WHY = ("лишний", DOUBLE, "неверный")  # the order of the page: the code of a line names a reason by its place
MAX_LINE = 20_000  # characters; the page of 300 cases writes about 9 000

_HEAD = re.compile(r"Выбор кейсов ([0-9a-f]{8})-([0-9a-f]{4}): ")
_TAIL = re.compile(r"; всего (0|[1-9][0-9]{0,5}); код ([0-9A-F]{4})\Z")  # 0: the page with every case taken off
_ITEM = re.compile(r"ТК-([1-9][0-9]{0,5})(?: \(вариант ([1-9][0-9]{0,2})\))?(?: \((" + "|".join(WHY) + r")\))?")  # one card the page takes off
_DROP = re.compile(r"(?:ТК-)?([1-9][0-9]{0,5})(?:\.([1-9][0-9]{0,2}))?(?::\s*(.*))?")  # one number of a phrase; its reason is judged by the list


class SelectionRefused(ValueError):
    """A choice that is not read or not taken: the code and words of the package, never the words that came."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class Choice:
    """The cases to take out — ``drop``: ``(the number of the page, the reason or None)`` — and, of a line of the page, the run, the set and the count it was made for."""

    drop: tuple[tuple[str, str | None], ...]
    run: str | None = None
    mark: str | None = None
    total: int | None = None


def label(number: str, variant: str | None) -> str:
    return f"ТК-{number}" + (f" (вариант {variant})" if variant else "")


def line_code(run: str, mark: str, drop: tuple[tuple[str, str | None], ...], total: int) -> str:
    """The four signs that end a line: FNV-1a of the tokens the page hashes — the run, the set, each case taken off with the place of its reason, the count."""
    tokens = [run, mark, *("-" + name + (f":{WHY.index(why)}" if why else "") for name, why in drop), str(total)]
    value = 0x811C9DC5
    for sign in " ".join(tokens):
        value = ((value ^ ord(sign)) * 0x01000193) & 0xFFFFFFFF
    return f"{value:08X}"[:4]


def _broken() -> SelectionRefused:
    return SelectionRefused("SELECTION_LINE_BROKEN", "строка выбора не читается")


def _once(rows: list[tuple[str, str | None]], refusal: SelectionRefused) -> tuple[tuple[str, str | None], ...]:
    if len({name for name, _why in rows}) != len(rows):
        raise refusal
    return tuple(rows)


def parse_line(text: str) -> Choice:
    """The line of the page: blanks and line breaks a chat adds are none of it, everything else must be what the page writes, and the code must be its own."""
    if len(text) > MAX_LINE:
        raise _broken()
    line = " ".join(text.split())
    head, tail = _HEAD.match(line), _TAIL.search(line)
    if head is None or tail is None:
        raise _broken()
    body = line[head.end():tail.start()]
    if body.startswith("добавить ") or "; добавить " in body:
        raise SelectionRefused("SELECTION_ADD_NOT_YET", "дополнить набор пока нельзя")
    rows: list[tuple[str, str | None]] = []
    if body != "весь основной набор":
        if not body.startswith("снять "):
            raise _broken()
        for item in body.removeprefix("снять ").split(", "):
            found = _ITEM.fullmatch(item)
            if found is None:
                raise _broken()
            rows.append((label(found[1], found[2]), found[3]))
    run, mark, total = head[1], head[2], int(tail[1])
    drop = _once(rows, _broken())
    if line_code(run, mark, drop, total) != tail[2]:
        raise _broken()
    return Choice(drop, run, mark, total)


def parse_drop(text: str) -> Choice:
    """The numbers of a phrase, for a run the agent names: ``25,26`` — ``25:дубль`` — ``42.2`` (the second variant of 42); a number with no variant is every variant of it."""
    def broken() -> SelectionRefused:
        return SelectionRefused("SELECTION_DROP_BROKEN", "номера кейсов не читаются: через запятую, причина после двоеточия, вариант после точки")

    if len(text) > MAX_LINE:
        raise broken()
    rows: list[tuple[str, str | None]] = []
    for item in text.split(","):
        found = _DROP.fullmatch(item.strip())
        if found is None:
            raise broken()
        why = None if found[3] is None else found[3].strip()
        if why is not None and why not in WHY:
            raise SelectionRefused("SELECTION_REASON_UNKNOWN", "причина не из списка: " + ", ".join(WHY))
        rows.append((label(found[1], found[2]), why))
    return Choice(_once(rows, broken()))
