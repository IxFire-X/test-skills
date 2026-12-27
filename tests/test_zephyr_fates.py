"""The table of cases of ``zephyr_fates`` (№ 266, section 0): the row is what stands in the file in the place of an earlier case, the column — what the person loaded.

A case of the tests is named by its title; «b'» is a new case of the title «b».  ``S`` — the column of the source run (the file of the new cases), ``O`` — of another run or «I do not
remember» (the whole file)."""
from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from tools.zephyr_fates import (AFTER_EXPORT, ARCHIVE, CARRIED, CHECK, COMES_AGAIN, DROPPED_BEFORE, DROPPED_HERE, EXPORT_USED, MENDED, NEW_DROPPED, NEW_REFUSED, NOT_CARRIED, NOTHING,
                                NOTHING_NEW, OLD_FILE, OTHER, OUT_OF_SCOPE, OUTSIDE, OWN_FILE, REPLACED, REQUIREMENT_GONE, REWRITTEN, SAME, SAME_TITLE, SOURCE, STAYS, Advice, Case, Column, Earlier,
                                Export, Facts, Held, Question, of_facts)

WHOLE, NEW = "F.csv", "N.csv"
RUN, DAY = "a" * 32, "17.12.2026"


def held(title: str, req: str = "P01", key: str | None = None) -> Held:
    return Held(key or title, Case(f"ТК-{title}", title.rstrip("'")), frozenset({("docs/a.md", req)}))


def old(*cases: Held, run: str = RUN, asked: str | None = None) -> Earlier:
    return Earlier(run, DAY, cases, asked)


def reqs(*names: str) -> frozenset[tuple[str, str]]:
    return frozenset(("docs/a.md", name) for name in names)


def fates(column: Column) -> dict[str, tuple[str, str]]:
    return {prior.case.title: (prior.fate, prior.why) for prior in column.cases}


def columns(advice: Advice) -> dict[str, Column]:
    return {column.loaded: column for column in advice.columns}


# the sets the rows are made of: «a» is the earlier case the row is about, «k» one carried beside it (the run is a repeat that carries: there is a source)
A, K = held("a"), held("k", "P09")
CARRIES: dict[str, Any] = {"source": old(A, K), "standing": frozenset({"k"})}


def facts(*now: Held, **given: Any) -> Facts:
    given = {**CARRIES, **given}
    return Facts(now=now, whole=WHOLE, **given)


# row of the table: the facts, then the fate of «a» in the column of the source and in the column of another run
TABLE: dict[str, tuple[Facts, tuple[str, str] | None, tuple[str, str]]] = {
    "1 carried as it was": (facts(A, K, standing=frozenset({"a", "k"})), (STAYS, CARRIED), (ARCHIVE, COMES_AGAIN)),
    "2 a new case of its title": (facts(held("a'", key="n"), K, new=frozenset({"n"})), (ARCHIVE, SAME_TITLE), (ARCHIVE, SAME_TITLE)),
    "2 put right by the rework": (facts(held("a2", key="a"), K, mended=frozenset({"a"}), new=frozenset({"a"})), (ARCHIVE, MENDED), (ARCHIVE, MENDED)),
    "3 new cases of its requirement": (facts(held("b"), K, new=frozenset({"b"})), (CHECK, REWRITTEN), (ARCHIVE, REWRITTEN)),
    "4 its requirement is gone": (facts(K, gone=reqs("P01")), (ARCHIVE, REQUIREMENT_GONE), (ARCHIVE, REQUIREMENT_GONE)),
    "5 neither carried nor written": (facts(K), (CHECK, NOT_CARRIED), (CHECK, NOT_CARRIED)),
    "6 the new one taken out": (facts(held("b"), K, new=frozenset({"b"}), dropped={"b": "неверный"}), (CHECK, NEW_DROPPED), (CHECK, NEW_DROPPED)),
    "6 the new one of its title taken out": (facts(held("a'", key="n"), K, new=frozenset({"n"}), dropped={"n": "лишний"}), (CHECK, NEW_DROPPED), (CHECK, NEW_DROPPED)),
    "6 the put right one taken out": (facts(held("a2", key="a"), K, mended=frozenset({"a"}), new=frozenset({"a"}), dropped={"a": "неверный"}), (CHECK, NEW_DROPPED), (CHECK, NEW_DROPPED)),
    "6 the new one refused": (facts(K, refused=(held("b"),)), (CHECK, NEW_REFUSED), (CHECK, NEW_REFUSED)),
    "7 taken out as wrong": (facts(A, K, standing=frozenset({"a", "k"}), dropped={"a": "неверный"}), (ARCHIVE, DROPPED_HERE), (ARCHIVE, DROPPED_HERE)),
    "7 taken out as not needed": (facts(A, K, standing=frozenset({"a", "k"}), dropped={"a": "лишний"}), (ARCHIVE, DROPPED_HERE), (ARCHIVE, DROPPED_HERE)),
    "7 taken out as a double": (facts(A, K, standing=frozenset({"a", "k"}), dropped={"a": "дубль"}), (STAYS, DROPPED_HERE), (STAYS, DROPPED_HERE)),
    "7 taken out with no reason": (facts(A, K, standing=frozenset({"a", "k"}), dropped={"a": None}), (CHECK, DROPPED_HERE), (CHECK, DROPPED_HERE)),
    "8 taken out before": (facts(A, K, standing=frozenset({"a", "k"}), before=frozenset({"a"})), (STAYS, DROPPED_BEFORE), (STAYS, DROPPED_BEFORE)),
    "9 of another section": (facts(held("b", "P02"), K, new=frozenset({"b"}), outside=reqs("P01")), (OUTSIDE, OUT_OF_SCOPE), (OUTSIDE, OUT_OF_SCOPE)),
    "10 nothing carried": (facts(held("b"), source=None, standing=frozenset(), older=(old(A),), new=frozenset({"b"})), None, (ARCHIVE, REPLACED)),
    "10 nothing carried, its title again": (facts(held("a'", key="n"), source=None, standing=frozenset(), older=(old(A),), new=frozenset({"n"})), None, (ARCHIVE, REPLACED)),
    "10 nothing carried, the new one taken out": (facts(held("a'", key="n"), held("b"), source=None, standing=frozenset(), older=(old(A),), new=frozenset({"n", "b"}), dropped={"n": "неверный"}),
                                                  None, (CHECK, NEW_DROPPED)),
    "10 nothing carried, another section": (facts(held("b", "P02"), source=None, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), outside=reqs("P01")), None, (OUTSIDE, OUT_OF_SCOPE)),
}


@pytest.mark.parametrize("row", TABLE)
def test_the_fate_of_an_earlier_case_by_what_stands_in_its_place(row: str) -> None:
    given, of_source, of_other = TABLE[row]
    found = columns(of_facts(given))
    assert (SOURCE in found) == (of_source is not None), row
    if of_source:
        assert fates(found[SOURCE]).get("a") == of_source, (row, fates(found[SOURCE]))
    assert fates(found[OTHER]).get("a") == of_other, (row, fates(found[OTHER]))


@pytest.mark.parametrize("row", TABLE)
def test_nothing_loaded_is_the_whole_file_and_no_fate(row: str) -> None:
    column = columns(of_facts(TABLE[row][0]))[NOTHING]
    assert column.load is not None and column.load.file == WHOLE and not column.cases


def test_the_case_that_stands_in_the_place_is_named() -> None:
    by_title = columns(of_facts(TABLE["2 a new case of its title"][0]))[SOURCE]
    assert [prior.new for prior in by_title.cases if prior.case.title == "a"] == [(Case("ТК-a'", "a"),)]
    rivals = columns(of_facts(facts(held("b"), held("c"), K, new=frozenset({"b", "c"}))))[SOURCE]
    assert [prior.new for prior in rivals.cases if prior.case.title == "a"] == [(Case("ТК-b", "b"), Case("ТК-c", "c"))]


def test_a_requirement_written_otherwise_is_named_beside_the_case() -> None:
    column = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}), changed=reqs("P01"))))[SOURCE]
    assert [prior.changed for prior in column.cases if prior.case.title == "a"] == [("P01",)]


def test_of_a_set_older_than_the_source_the_source_column_takes_the_titles_that_come_with_the_file() -> None:
    given = facts(held("a'", key="n"), K, source=old(K), older=(old(held("a"), held("z", "P07"), run="b" * 32),), new=frozenset({"n"}))
    found = columns(of_facts(given))
    assert fates(found[SOURCE]) == {"a": (ARCHIVE, SAME_TITLE), "k": (STAYS, CARRIED)}
    assert fates(found[OTHER]) == {"a": (ARCHIVE, SAME_TITLE), "z": (CHECK, NOT_CARRIED), "k": (ARCHIVE, COMES_AGAIN)}


def test_a_title_two_sets_hold_is_named_once_by_the_newest() -> None:
    given = facts(held("a'", key="n"), K, older=(old(held("a"), run="b" * 32),), new=frozenset({"n"}))
    assert [(prior.case.title, prior.run_id) for prior in columns(of_facts(given))[SOURCE].cases] == [("a", RUN), ("k", RUN)]


def test_a_set_of_another_file_is_asked_about_and_its_cases_hold_on_the_answer() -> None:
    given = facts(held("b"), source=None, standing=frozenset(), older=(old(A, asked=OLD_FILE),), new=frozenset({"b"}), question=Question(OLD_FILE, ("docs/old.md",)))
    advice = of_facts(given)
    assert advice.question == Question(OLD_FILE, ("docs/old.md",))
    assert [prior.asked for prior in columns(advice)[OTHER].cases] == [True]


def test_the_file_of_the_new_cases_or_nothing() -> None:
    column = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}), new_file=NEW)))[SOURCE]
    assert column.load == (NEW, 1, True, ()) and column.run_id == RUN and column.day == DAY and column.nothing is None
    whole = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}))))[SOURCE]  # no file holds the new ones alone
    assert whole.load == (WHOLE, 1, False, (Case("ТК-b", "b"),))
    same = columns(of_facts(facts(A, K, standing=frozenset({"a", "k"}))))[SOURCE]
    assert (same.load, same.nothing) == (None, NOTHING_NEW)


def test_a_first_run_has_one_column() -> None:
    [only] = of_facts(Facts(now=(held("a"),), whole=WHOLE)).columns
    assert (only.loaded, only.load) == (NOTHING, (WHOLE, 1, False, ()))


def test_a_source_that_does_not_read_leaves_the_column_that_is_always_right() -> None:
    assert [column.loaded for column in of_facts(Facts(now=(held("a"),), whole=WHOLE, unread=True)).columns] == [NOTHING, OTHER]


# ---- the file of this run is loaded already, then its choice changed: as it was ----------------------------------------------------------------


@pytest.mark.parametrize(("why", "fate"), [("неверный", ARCHIVE), ("лишний", ARCHIVE), ("дубль", STAYS), (None, CHECK)], ids=["wrong", "not needed", "a double", "no reason"])
def test_a_case_taken_out_after_the_load_of_this_file(why: str | None, fate: str) -> None:
    column = columns(of_facts(Facts(now=(held("a"), held("b")), whole=WHOLE, dropped={"b": why})))[SAME]
    assert (column.load, column.nothing, fates(column), column.restore) == (None, OWN_FILE, {"b": (fate, DROPPED_HERE)}, ())


def test_a_case_back_after_the_load_of_this_file_is_brought_back_from_the_archive() -> None:
    column = columns(of_facts(Facts(now=(held("a"), held("b")), whole=WHOLE, back=frozenset({"b"}))))[SAME]
    assert (column.restore, column.cases) == ((Case("ТК-b", "b"),), ())


# ---- a run by the export of Zephyr, and one after it: as it was --------------------------------------------------------------------------------


def test_a_run_by_the_export_loads_once() -> None:
    export = Export(keyless=False, without_key=1, stayed=0)
    found = columns(of_facts(Facts(now=(held("a"), held("b")), whole=WHOLE, export=export)))
    assert list(found) == [NOTHING, OTHER] and found[NOTHING].load == (WHOLE, 2, False, ()) and (found[OTHER].load, found[OTHER].nothing) == (None, EXPORT_USED)


def test_a_run_after_one_by_the_export_archives_nothing() -> None:
    found = columns(of_facts(Facts(now=(held("b"),), whole=WHOLE, older=(old(A),), after_export=True)))
    assert (found[OTHER].load, found[OTHER].nothing, found[OTHER].cases) == (None, AFTER_EXPORT, ())


# ---- the histories of 26.12: who does as the column of the case says has the set of this run ----------------------------------------------------


def _after(there: Counter[str], column: Column, now: Counter[str], new: Counter[str]) -> Counter[str]:
    gone = {prior.case.title for prior in column.cases if prior.fate == ARCHIVE}
    left = Counter({title: count for title, count in there.items() if title not in gone})
    loaded = Counter() if column.load is None else new if column.load.new_only or column.load.only else now
    return left + loaded + Counter(case.title for case in column.restore)


def _facts(now: str, new: str = "", source: str = "", older: str = "", **given: Any) -> Facts:
    """*now*, *source*, *older* — the titles of the sets, one letter each, every case of its own requirement; a letter of *now* that is in *source* and not in *new* is carried."""
    def cases(titles: str) -> tuple[Held, ...]:
        return tuple(held(title, f"P-{title}") for title in titles)

    keys = frozenset(new)
    return Facts(now=cases(now), whole=WHOLE, new_file=NEW if keys and source else None, new=keys, source=old(*cases(source)) if source else None,
                 older=(old(*cases(older), run="b" * 32),) if older else (), standing=frozenset(now) & frozenset(source) - keys, **given)


# name: (the facts, {column → what lay in Zephyr before doing as it says}); the file of this run after the choice is the set of the facts without ``dropped``
HISTORIES: dict[str, tuple[Facts, dict[str, str]]] = {
    "1 first run": (_facts("ab"), {NOTHING: ""}),
    "2 a repeat that carries": (_facts("ac", "c", "a"), {NOTHING: "", SOURCE: "a"}),
    "3 a repeat that carried nothing": (_facts("ac", older="ab", gone=frozenset({("docs/a.md", "P-b")})), {NOTHING: "", OTHER: "ab"}),
    "4 a choice before the load": (_facts("ab", dropped={"b": "неверный"}), {NOTHING: ""}),
    "5 a choice after the load": (_facts("ab", dropped={"b": "неверный"}), {SAME: "ab"}),
    "5a every case back after the load": (_facts("ab", back=frozenset({"b"})), {NOTHING: "", SAME: "a"}),
    "6 a choice carried in part": (_facts("abc", "c", "ab", before=frozenset({"b"}), dropped={}), {SOURCE: "a"}),
    "7 a carried case taken out here": (_facts("abc", "c", "ab", dropped={"b": "неверный"}), {NOTHING: "", SOURCE: "ab", SAME: "abc"}),
    "8 the document is back": (_facts("ab", source="ab", older="ac", gone=frozenset({("docs/a.md", "P-c")})), {SOURCE: "ab", OTHER: "ac"}),
    "9 the run before was not loaded": (_facts("bcd", "d", "bc", older="a", gone=frozenset({("docs/a.md", "P-a")})), {SOURCE: "bc", OTHER: "a"}),
    "10 a third run with nothing new": (_facts("bc", source="bc", older="a", gone=frozenset({("docs/a.md", "P-a")})), {NOTHING: "", SOURCE: "bc", OTHER: "a"}),
    "11 a set added to": (_facts("abc", "c", "ab"), {NOTHING: "", SOURCE: "ab"}),
    "12 a case back after it went to the archive": (_facts("ab", back=frozenset({"b"})), {NOTHING: "", SAME: "a"}),
    "13 a carried case back after it went to the archive": (_facts("abc", "c", "ab", back=frozenset({"b"})), {NOTHING: "", SOURCE: "a", SAME: "ac"}),
    "14 cases taken out last time are written anew, their copies lie there by an older run": (_facts("abc", "bc", "a", older="ab"), {SOURCE: "ab", NOTHING: ""}),
}


@pytest.mark.parametrize("name", HISTORIES)
def test_who_does_as_the_column_says_has_the_set_of_this_run(name: str) -> None:
    given, cases = HISTORIES[name]
    out = set(given.dropped) | set(given.before)
    now = Counter(item.case.title for item in given.now if item.key not in out)
    new = Counter(item.case.title for item in given.now if item.key in given.new and item.key not in out)
    found = columns(of_facts(given))
    for loaded, there in cases.items():
        assert _after(Counter(there), found[loaded], now, new) == now, (name, loaded, found[loaded])
