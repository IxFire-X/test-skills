"""The table of cases of ``zephyr_fates`` (№ 266, section 0): the row is what stands in the file in the place of an earlier case, the column — what the person loaded.

A case of the tests is named by its title; «b'» is a new case of the title «b».  ``S`` — the column of the source run (the file of the new cases), ``O`` — of another run or «I do not
remember» (the whole file)."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from tests.test_reuse_cases import _all, _follow, _source
from tools.carry import requirement_blocks
from tools.requirement_lines import held_by_place, number_of, still_written
from tools.run_facts import zephyr_advice
from tools.zephyr_words import FULL, render
from tools.zephyr_fates import (_against, _more_left_out, _turned, _turned_of, RENAMED, AFTER_EXPORT, ARCHIVE, CARRIED, CHECK, COMES_AGAIN, DROPPED_BEFORE, DROPPED_HERE, EXPORT_USED, MENDED, NAMESAKE, NEW_DROPPED, NEW_REFUSED, NOT_CARRIED, NOT_KNOWN, NOT_NAMED, NOTHING,
                                NOTHING_NEW, OLD_FILE, OTHER, OUT_OF_SCOPE, OUTSIDE, OWN_FILE, REQUIREMENT_GONE, REWRITTEN, SAME, SAME_TITLE, SOURCE, STAYS, UNCHANGED, Advice, Case, Column, Earlier,
                                Export, FEWER, Facts, Held, Question, REWORDED, UNSURE, _Sets, _said as _named, _state_of, advice, of_facts)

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
BOTH = Held("a", Case("ТК-a", "a"), frozenset({("docs/a.md", "P01"), ("docs/a.md", "P02")}))
CARRIES: dict[str, Any] = {"source": old(A, K), "standing": frozenset({"k"})}


def facts(*now: Held, **given: Any) -> Facts:
    given = {**CARRIES, **given}
    return Facts(now=now, whole=WHOLE, **given)


# row of the table: the facts, then the fate of «a» in the column of the source and in the column of another run
TABLE: dict[str, tuple[Facts, tuple[str, str] | None, tuple[str, str]]] = {
    "1 carried as it was": (facts(A, K, standing=frozenset({"a", "k"})), (STAYS, CARRIED), (ARCHIVE, COMES_AGAIN)),
    "2 a new case of its title": (facts(held("a'", key="n"), K, new=frozenset({"n"})), (ARCHIVE, SAME_TITLE), (ARCHIVE, SAME_TITLE)),
    "2 written anew word for word": (facts(A, K, new=frozenset({"a"}), standing=frozenset({"a", "k"})), (ARCHIVE, SAME_TITLE), (ARCHIVE, COMES_AGAIN)),
    "2 written anew word for word, taken out as a repeat": (facts(A, K, new=frozenset({"a"}), standing=frozenset({"a", "k"}), dropped={"a": "дубль"}), (STAYS, DROPPED_HERE), (STAYS, DROPPED_HERE)),
    "2 put right by the rework": (facts(held("a2", key="a"), K, mended=frozenset({"a"}), new=frozenset({"a"})), (ARCHIVE, MENDED), (ARCHIVE, MENDED)),
    # 3: the place of an earlier case is what stands in the file by its requirement; the title only says which case took it
    "3 new cases of its requirement, it did not change": (facts(held("b"), K, new=frozenset({"b"})), (ARCHIVE, REWORDED), (ARCHIVE, REWORDED)),
    "3 new cases of its requirement, it changed": (facts(held("b"), K, new=frozenset({"b"}), changed=reqs("P01")), (CHECK, REWRITTEN), (ARCHIVE, REWRITTEN)),
    "3 new cases of its requirement, one of them taken out": (facts(held("b"), held("c"), K, new=frozenset({"b", "c"}), dropped={"c": "неверный"}), (CHECK, NEW_DROPPED), (CHECK, NEW_DROPPED)),
    "3 new cases of its requirement, one of them refused": (facts(held("b"), K, new=frozenset({"b"}), refused=(held("c"),)), (CHECK, NEW_REFUSED), (CHECK, NEW_REFUSED)),
    # none in the file by its requirement: the state of the requirement says
    "3 none of its requirement in the file, written otherwise": (facts(K, source=None, unread=True, standing=frozenset(), older=(old(A),), reworded=reqs("P01"), partial=True), None, (STAYS, UNCHANGED)),
    "3 none of its requirement in the file, it changed": (facts(held("b"), K, new=frozenset({"b"}), dropped={"b": None}, changed=reqs("P01")), (CHECK, NEW_DROPPED), (CHECK, NEW_DROPPED)),
    "3 none of its requirement in the file, not known": (facts(K, source=None, unread=True, standing=frozenset(), older=(old(A),), unsure=reqs("P01"), partial=True), None, (CHECK, NOT_CARRIED)),
    # a case of two requirements leaves only for both, and stays only where the file has none of either
    "3 one of its two requirements has no case in the file": (facts(held("b"), K, new=frozenset({"b"}), source=old(BOTH, K), partial=True), (CHECK, FEWER), (CHECK, FEWER)),
    "3 one of its two requirements is of another section": (facts(held("b"), K, new=frozenset({"b"}), source=old(BOTH, K), partial=True, outside=reqs("P02")), (CHECK, FEWER), (CHECK, FEWER)),
    # 4: beside the whole set every earlier case makes way; fewer cases of a requirement are only told
    "4 the whole set, no case of a changed requirement": (facts(K, changed=reqs("P01"), named=reqs("P01")), (CHECK, NOT_CARRIED), (ARCHIVE, NOT_CARRIED)),
    "4 the whole set, no case of a requirement the run records": (facts(K, named=reqs("P01")), (CHECK, NOT_CARRIED), (ARCHIVE, FEWER)),
    "4 the whole set, as many new cases": (facts(held("b"), K, new=frozenset({"b"})), (ARCHIVE, REWORDED), (ARCHIVE, REWORDED)),
    "3 fewer new cases of its requirement": (facts(held("b"), K, new=frozenset({"b"}), source=old(A, held("c"), K)), (ARCHIVE, FEWER), (ARCHIVE, FEWER)),
    "3 fewer new cases, the file is not the whole set": (facts(held("b"), K, new=frozenset({"b"}), source=old(A, held("c"), K), chosen=True), (ARCHIVE, FEWER), (ARCHIVE, FEWER)),
    # accepted in part: which requirement lost a new case to the review the outcome does not say
    "3 fewer new cases, the set accepted in part": (facts(held("b"), K, new=frozenset({"b"}), source=old(A, held("c"), K), partial=True), (CHECK, FEWER), (CHECK, FEWER)),
    "3 fewer new cases of a changed requirement": (facts(held("b"), K, new=frozenset({"b"}), changed=reqs("P01"), source=old(A, held("c"), K), partial=True), (CHECK, REWRITTEN), (CHECK, REWRITTEN)),
    "4 its requirement is gone": (facts(K, gone=reqs("P01")), (ARCHIVE, REQUIREMENT_GONE), (ARCHIVE, REQUIREMENT_GONE)),
    "5 neither carried nor written": (facts(K), (CHECK, NOT_CARRIED), (ARCHIVE, NOT_CARRIED)),  # this run records its requirement no more: the case goes with the rest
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
    "9 of another section, its title in the file": (facts(held("a'", "P02", key="n"), K, new=frozenset({"n"}), outside=reqs("P01")), (ARCHIVE, SAME_TITLE), (ARCHIVE, SAME_TITLE)),
    "9 of another section, its run took it out as wrong": (facts(held("b", "P02"), K, new=frozenset({"b"}), outside=reqs("P01"), source=old(A._replace(out=True, said="неверный"), K)),
                                                          (ARCHIVE, DROPPED_HERE), (ARCHIVE, DROPPED_HERE)),
    "9 of another section, its run took it out with no reason": (facts(held("b", "P02"), K, new=frozenset({"b"}), outside=reqs("P01"), source=old(A._replace(out=True), K), partial=True),
                                                                 (CHECK, DROPPED_HERE), (CHECK, DROPPED_HERE)),
    "9 of another section, its run took it out as a double": (facts(held("b", "P02"), K, new=frozenset({"b"}), outside=reqs("P01"), source=old(A._replace(out=True, said="дубль"), K), partial=True),
                                                              (STAYS, DROPPED_HERE), (STAYS, DROPPED_HERE)),
    "12 not named in this set, its words stand": (facts(K, unnamed=reqs("P01")), (CHECK, NOT_NAMED), (CHECK, NOT_NAMED)),
    "12 not recognised in this set, by its place alone": (facts(K, unnamed=reqs("P01"), unknown=reqs("P01")), (CHECK, NOT_KNOWN), (CHECK, NOT_KNOWN)),
    "12 not named in this set, its title is in the file": (facts(held("a'", key="n"), K, new=frozenset({"n"}), unnamed=reqs("P01")), (ARCHIVE, SAME_TITLE), (ARCHIVE, SAME_TITLE)),
    "12 not named, run not known": (facts(held("b", "P02"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), unnamed=reqs("P01")), None, (CHECK, NOT_NAMED)),
    "12 not named, run not known, the file is not the whole set": (facts(held("b", "P02"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), unnamed=reqs("P01"), partial=True),
                                                                    None, (CHECK, NOT_NAMED)),
    # 10a: from which run the cases came is not known and the file is not the whole set — the requirement of the earlier case says it
    "10a the new one taken out, the requirement changed": (facts(held("a'", key="n"), held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"n", "b"}), dropped={"n": "неверный"},
                                                                 changed=reqs("P01")), None, (CHECK, NEW_DROPPED)),
    "10a the new one taken out, another by the requirement in the file": (facts(held("a'", key="n"), held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"n", "b"}),
                                                                                dropped={"n": "неверный"}), None, (CHECK, NEW_DROPPED)),
    "10a every new one of the requirement taken out": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), dropped={"b": "неверный"}), None, (STAYS, UNCHANGED)),
    "10a new ones of the requirement under other titles": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), partial=True), None, (ARCHIVE, REWORDED)),
    "10a fewer new ones of the requirement": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A, held("c")),), new=frozenset({"b"}), chosen=True), None, (ARCHIVE, FEWER)),
    "10a changed, its title is in the file": (facts(held("a'", key="n"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"n"}), changed=reqs("P01"), chosen=True),
                                              None, (ARCHIVE, SAME_TITLE)),
    "10a changed by a link, another title": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), by_link={("docs/a.md", "P01"): (("P01", "P02"),)}, partial=True),
                                             None, (ARCHIVE, REWRITTEN)),
    "10a the requirement stands": (facts(held("b", "P02"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), chosen=True), None, (STAYS, UNCHANGED)),
    "10a the requirement stands, its title is in the file": (facts(held("a'", key="n"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"n"}), partial=True), None, (ARCHIVE, SAME_TITLE)),
    "10a the requirement is gone": (facts(held("b", "P02"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), gone=reqs("P01"), part=True), None, (ARCHIVE, REQUIREMENT_GONE)),
    "10 run not known, another section": (facts(held("b", "P02"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), outside=reqs("P01")), None, (OUTSIDE, OUT_OF_SCOPE)),
    "10 run not known, another section, its title in the file": (facts(held("a'", "P02", key="n"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"n"}), outside=reqs("P01"), partial=True),
                                                                   None, (ARCHIVE, SAME_TITLE)),
    # 13: a requirement is written otherwise than in the earlier set — three states of it, and only a changed one is called so
    "13 the document has the former words, as many new": (facts(held("b"), K, new=frozenset({"b"}), reworded=reqs("P01")), (ARCHIVE, REWORDED), (ARCHIVE, REWORDED)),
    "13 the document has the former words, fewer new": (facts(held("b"), K, new=frozenset({"b"}), reworded=reqs("P01"), source=old(A, held("c"), K)), (ARCHIVE, FEWER), (ARCHIVE, FEWER)),
    "13 the package does not know": (facts(held("b"), K, new=frozenset({"b"}), unsure=reqs("P01")), (CHECK, UNSURE), (ARCHIVE, REWRITTEN)),
    "13 the package does not know, the file is not the whole set": (facts(held("b"), K, new=frozenset({"b"}), unsure=reqs("P01"), partial=True), (CHECK, UNSURE), (ARCHIVE, REWRITTEN)),
    "13 one requirement changed, the other written otherwise": (facts(held("b"), K, new=frozenset({"b"}), changed=reqs("P01"), reworded=reqs("P02"),
                                                                     source=old(Held("a", Case("ТК-a", "a"), reqs("P01", "P02")), K)), (CHECK, REWRITTEN), (ARCHIVE, REWRITTEN)),
    "13 run not known, as many new": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), reworded=reqs("P01"), partial=True), None, (ARCHIVE, REWORDED)),
    "13 run not known, fewer new": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A, held("c")),), new=frozenset({"b"}), reworded=reqs("P01"), chosen=True), None, (ARCHIVE, FEWER)),
    "13 run not known, the package does not know": (facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A),), new=frozenset({"b"}), unsure=reqs("P01"), partial=True),
                                                      None, (ARCHIVE, REWRITTEN)),
}


def test_the_reason_of_a_case_its_own_run_took_out_is_told_beside_another_section() -> None:
    given = facts(held("b", "P02"), K, new=frozenset({"b"}), outside=reqs("P01"), source=old(A._replace(out=True, said="неверный"), K))
    assert [prior.said for prior in columns(of_facts(given))[SOURCE].cases if prior.case.title == "a"] == ["неверный"]


@pytest.mark.parametrize("written_anew", [True, False], ids=["beside a new case", "alone"])
def test_a_returned_case_no_file_held_is_loaded_with_the_new_ones_and_not_looked_for_in_the_archive(written_anew: bool) -> None:
    out = held("a")  # its own run took it out before any file of it was loaded: nothing to bring back, the file of the new cases holds it
    now = (out, K, *((held("b", "P02"),) if written_anew else ()))
    given = facts(*now, new=frozenset({"b"} if written_anew else ()), unloaded=frozenset({"a"}), back=frozenset({"a"}), source=old(A._replace(out=True), K), new_file=NEW, chosen=True)
    column = columns(of_facts(given))[SOURCE]
    assert (column.load.file, column.load.count, column.restore) == (NEW, 1 + written_anew, ())


# 15: the run carried nothing of an earlier set — the package does not know which new case answers which earlier one: the earlier cases are counted, none is given a fate.
# The row: the choice made in this run; the column of what was loaded before is the same for all of them, its words differ by the reasons
APART: dict[str, dict[str, str | None]] = {"the repeats taken out": {"b": "дубль"}, "no case taken out": {}, "taken out, not as a repeat": {"b": "неверный"}, "taken out with no reason": {"b": None}}


def nothing_carried(**given: Any) -> Facts:
    return facts(held("b"), held("c", "P02"), source=None, standing=frozenset(), new=frozenset({"b", "c"}), **{"older": (old(A, K),), **given})


@pytest.mark.parametrize("row", APART)
def test_where_nothing_was_carried_the_earlier_cases_are_counted_and_none_is_given_a_fate(row: str) -> None:
    advised = columns(of_facts(nothing_carried(dropped=APART[row], changed=reqs("P09"))))
    other = advised[OTHER]
    assert (other.unpaired, other.there, other.cases) == (True, 2, ()) and other.load == advised[NOTHING].load  # the whole file, or the choice
    assert not advised[NOTHING].cases and (SAME in advised) == bool(APART[row]) and SOURCE not in advised  # nothing loaded, this file loaded: as before


def test_in_a_run_against_the_earlier_set_only_the_earlier_cases_are_spoken_of_until_the_repeats_are_out() -> None:
    waits = columns(of_facts(nothing_carried(new_only=True)))
    assert set(waits) == {OTHER} and (waits[OTHER].unpaired, waits[OTHER].new_only) == (True, True)  # «load the whole file» of any other row is not what was asked
    done = columns(of_facts(nothing_carried(new_only=True, dropped={"b": "дубль"})))
    assert set(done) >= {NOTHING, OTHER} and done[OTHER].new_only


def test_the_one_way_of_a_run_against_the_earlier_set_is_told_and_one_ordinary_way_is_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    waits = of_facts(nothing_carried(new_only=True))
    for found, told in ((waits, True), (waits._replace(columns=(waits.columns[0]._replace(new_only=False),)), False)):
        monkeypatch.setattr("tools.zephyr_fates.advice", lambda *_a, found=found: found)
        assert (zephyr_advice(tmp_path, tmp_path, "attempt", None, {}, {}, {}) is not None) is told  # without the section the report says «load the file»


# whether the documents stand as the latest earlier run read them → what is named of the older run, whose set was made before an edit
LATEST = {"the latest earlier run read them as they are": (True, ("", (), ())),  # the oldest run the names are of, and the earlier cases of the named requirements, once a title
          "edited since the latest earlier run": (False, ("b" * 32, ("REQ-2",), (Case("ТК-a", "a"),)))}


@pytest.mark.parametrize("row", LATEST)
def test_no_requirement_is_named_where_the_documents_stand_as_the_latest_earlier_run_read_them(row: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calm, named = LATEST[row]
    newest, older = "c" * 32, "b" * 32
    published = {"source_requirements": []}
    patch = {"published_document": lambda *_a: published, "recorded_blocks": lambda *_a: {"requirements": []}, "run_views": lambda *_a: {},
             "earlier_runs": lambda *_a: [Path(newest), Path(older)], "_untouched": lambda run, *_a: run.name == newest and calm,
             "_turned": lambda *_a: ["S2"], "named_requirements": lambda *_a: [(("docs/a.md", "P-A"), "REQ-2", {"source_requirement_id": "S2"})]}
    for name, value in patch.items():
        monkeypatch.setattr(f"tools.zephyr_fates.{name}", value)
    monkeypatch.setattr("tools.requirement_lines.run_documents", lambda *_a: {})
    found = [Earlier(older, None, (held("a", "P-A"),)), Earlier(newest, None, (held("a", "P-A"),))]
    states = {run: {"attempts": [{"attempt_id": "attempt"}]} for run in (older, newest)}
    assert _turned_of(tmp_path, tmp_path, "attempt", {}, found, states) == named


# a reference of the scan — the cases it was made against: its titles; what lies in the earlier sets is A and K
AGAINST: dict[str, tuple[tuple[str, ...], bool]] = {
    "the earlier set itself": (("A", "K"), True),
    "the earlier set, edited by the person here and there": (("A", "K", "Свой кейс"), True),
    "cases of another origin": (("Свой кейс", "Ещё один"), False),
    "no reference": ((), False),
}


@pytest.mark.parametrize("row", AGAINST)
def test_a_reference_made_of_the_earlier_cases_is_told_by_their_titles(row: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    titles, against = AGAINST[row]
    sets = [old(A, K)]
    named = {"A": sets[0].cases[0].case.title, "K": sets[0].cases[1].case.title}
    reference = {"cases": [{"title": named.get(title, title)} for title in titles]} if titles else None
    monkeypatch.setattr("tools.zephyr_fates.read_reference_cases", lambda *_args: reference)
    assert _against(tmp_path, "attempt", sets) is against

# a requirement of an earlier set this run names no more: ``(the lines of the document, the record of then, the record of now)`` → whether the document still holds it
HELD: dict[str, tuple[tuple[str, str], str, str, bool]] = {
    "the words stand": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 20 статей."), "FR-6 Лента показывает 20 статей.", "FR-1", True),
    "the record was in other words, the number stands": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 20 статей."), "FR-6 Лента выводит по 20 статей.", "FR-1", True),
    "edited, the number stands": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 30 статей."), "FR-6 Лента показывает 20 статей.", "FR-1", True),
    "the number stands in bold": (("FR-1 Статью меняет автор.", "**FR-6** Лента показывает 30 статей."), "FR-6 Лента показывает 20 статей.", "FR-1", True),
    "the number is gone": (("FR-1 Статью меняет автор.", "FR-7 Теги принимаются списком."), "FR-6 Лента показывает 20 статей.", "FR-1", False),
    "another record wears the number": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 30 статей."), "FR-6 Лента выводит по 20 статей.", "FR-6", False),
    "a record cites the line of the number": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 30 статей."), "FR-6 Лента выводит по 20 статей.", "cites", False),
    "no number, other words": (("Статью меняет автор.", "Лента показывает 30 статей."), "Лента выводит по 20 статей.", "Статью", False),
}


@pytest.mark.parametrize("row", HELD)
def test_a_requirement_named_no_more_is_held_by_its_words_or_its_number(row: str, tmp_path: Path) -> None:
    lines, then, now, held = HELD[row]
    records = [{"text": lines[0] if now != "cites" else "Лента постранична.", "provenance": [f"docs/a.md:{2 if now == 'cites' else 1}"]}]
    if now == "FR-6":
        records = [{"text": lines[0], "provenance": ["docs/a.md:1"]}, {"text": "FR-6 Иначе сказано.", "provenance": ["docs/a.md:1"]}]
    found = still_written(tmp_path, "attempt", {}, {"then": then}, records, {"docs/a.md": "\n".join(lines).encode("utf-8")})
    assert found == ({"then"} if held else set())


# the place of a requirement of an earlier set this run names no more: ``(the document now; the records of this run, each on its line; the requirements of the earlier set in their
# order; the one asked about; the lines that are properties of the document; whether it may still be there)`` — only a place with no line left without a record says it is gone
A1, B1, B2, C1, N1 = "Статью меняет автор.", "Черновик хранится 30 дней.", "Черновик хранится 60 дней.", "Комментарий удаляет его автор.", "Черновик виден только автору."
A1N = f"- {A1}\n  - и только свою"
A1P = f"{A1}\nи только свою"  # the words of a list item with its point, as a marking records them: without the marks
F1, F6, F7 = f"FR-1 {A1}", "FR-6 Лента по 20.", f"FR-7 {C1}"
TABLE_HEAD = ("| № | Требование |", "|---|---|")
PLACES: dict[str, tuple[tuple[str, ...], tuple[tuple[str, int], ...], tuple[str, ...], str, tuple[int, ...], bool]] = {
    "edited and not taken": ((A1, C1, B2), ((A1, 1), (C1, 2)), (A1, C1, B1), B1, (), True),
    "edited and not taken, a new one beside it taken": ((A1, B2, N1, C1), ((A1, 1), (N1, 3), (C1, 4)), (A1, B1, C1), B1, (), True),
    "recorded in other words then and not taken now": ((A1, C1, "Лента показывает 20 статей."), ((A1, 1), (C1, 2)), (A1, C1, "Лента выводит по 20 статей."), "Лента выводит по 20 статей.", (), True),
    "the neighbours changed places": ((C1, A1), ((C1, 1), (A1, 2)), (A1, B1, C1), B1, (), True),
    "removed": ((A1, C1), ((A1, 1), (C1, 2)), (A1, B1, C1), B1, (), False),
    "edited and taken": ((A1, B2, C1), ((A1, 1), (B2, 2), (C1, 3)), (A1, B1, C1), B1, (), False),
    "split in two and both taken": ((A1, B2, N1, C1), ((A1, 1), (B2, 2), (N1, 3), (C1, 4)), (A1, B1, C1), B1, (), False),
    "removed beside a heading, a ruler and blank lines": (("# Статьи", "", A1, "", "---", "## Комментарии", "", C1), ((A1, 3), (C1, 8)), (A1, B1, C1), B1, (), False),
    "removed from a table": (("| № | Требование |", "|---|---|", f"| 2 | {C1} |"), ((C1, 3),), (B1, C1), B1, (), False),
    "removed, its neighbour runs on to a second line": ((f"Статью меняет", "автор.", C1), ((A1, 1), (C1, 3)), (A1, B1, C1), B1, (), False),
    "removed, its neighbour's words hold the points set under it": ((f"- {A1}", "  - и только свою", f"- {C1}"), ((A1N, 1), (C1, 3)), (A1N, B1, C1), B1, (), False),
    "removed, its neighbour's words hold the point without its mark": ((f"- {A1}", "  - и только свою", f"- {C1}"), ((A1P, 1), (C1, 3)), (A1P, B1, C1), B1, (), False),
    "removed, its neighbour's words hold the numbered sub-point": ((f"1. {A1}", "   1.1. и только свою", f"2. {C1}"), ((A1P, 1), (C1, 3)), (A1P, B1, C1), B1, (), False),
    "a point set under a neighbour whose words do not hold it": ((f"- {A1}", "  - и только свою", f"- {C1}"), ((A1, 1), (C1, 3)), (A1, B1, C1), B1, (), True),
    "edited and not taken, set under the one before it": ((f"- {A1}", f"- {B1}", "  - Черновик удаляется через день после срока.", f"- {C1}"),
                                                        ((A1, 1), (B1, 2), (C1, 4)), (A1, B1, "Черновик удаляется после срока.", C1), "Черновик удаляется после срока.", (), True),
    "removed, its neighbour is cited on two lines that stand together": ((A1, "Статью меняет только вошедший.", C1), ((A1, 1), (A1, 2), (C1, 3)), (A1, B1, C1), B1, (), False),
    "edited, between the two lines cited for the one before": ((A1, B2, "Статью меняет только вошедший.", C1), ((A1, 1), (A1, 3), (C1, 4)), (A1, B1, C1), B1, (), True),
    "edited, between the two lines cited for the one after": ((A1, "Комментарии: см. ниже.", B2, C1), ((A1, 1), (C1, 2), (C1, 4)), (A1, B1, C1), B1, (), True),
    "the lines cited for the neighbours interleave": ((A1, C1, "Статью меняет только вошедший."), ((A1, 1), (A1, 3), (C1, 2)), (A1, B1, C1), B1, (), True),
    "removed, its neighbour is a requirement of OpenSpec": (("### Requirement: A", "Система SHALL менять.", "#### Scenario: автор", "- WHEN меняет", "- THEN принято", "### Requirement: C"),
                                                            (("### Requirement: A", 1), ("### Requirement: C", 6)), ("### Requirement: A", B1, "### Requirement: C"), B1, (), False),
    "removed below the properties of the document": (("Версия 2", C1), ((C1, 2),), (B1, C1), B1, (1,), False),
    "numbered, the number stands": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 30 статей."), (("FR-1 Статью меняет автор.", 1),), ("FR-1 Статью меняет автор.", "FR-6 Лента по 20."), "FR-6 Лента по 20.", (), True),
    "numbered, a record in other words cites its line": (("FR-1 Статью меняет автор.", "FR-6 Лента показывает 30 статей."), (("FR-1 Статью меняет автор.", 1), ("Лента выводит по 30.", 2)),
                                                         ("FR-1 Статью меняет автор.", "FR-6 Лента по 20."), "FR-6 Лента по 20.", (), True),
    "numbered, the number is gone": (("FR-1 Статью меняет автор.", "Комментарий удаляет его автор."), ((F1, 1), ("Комментарий удаляет его автор.", 2)), (F1, F6), F6, (), False),
    "numbered, the number is gone and a line at its place has no record": (("FR-1 Статью меняет автор.", "Комментарий удаляет его автор."), ((F1, 1),), (F1, F6), F6, (), True),
    "numbered in a table, edited and not taken": ((*TABLE_HEAD, f"| FR-1 | {A1} |", "| FR-6 | Лента по 30. |", f"| FR-7 | {C1} |"), ((F1, 3), (F7, 5)), (F1, F6, F7), F6, (), True),
    "numbered in a table, untouched and not taken": ((*TABLE_HEAD, f"| FR-1 | {A1} |", "| FR-6 | Лента по 20. |", f"| FR-7 | {C1} |"), ((F1, 3), (F7, 5)), (F1, F6, F7), F6, (), True),
    "the number stands within a sentence, away from its place": (("Требование FR-6. Лента по 30.", F1, F7), ((F1, 2), (F7, 3)), (F1, F6, F7), F6, (), True),
    "the number stands in brackets, away from its place": (("(FR-6) Лента по 30.", F1, F7), ((F1, 2), (F7, 3)), (F1, F6, F7), F6, (), True),
    "numbered in a table, the number is gone": ((*TABLE_HEAD, f"| FR-1 | {A1} |", f"| FR-7 | {C1} |"), ((F1, 3), (F7, 4)), (F1, F6, F7), F6, (), False),
    "the number is gone, a longer one and a sub-number stay": ((F1, "FR-60 Лента по 30, см. FR-6.1.", F7), ((F1, 1), ("FR-60 Лента по 30, см. FR-6.1.", 2), (F7, 3)), (F1, F6, F7), F6, (), False),
}


@pytest.mark.parametrize("row", PLACES)
def test_a_requirement_is_gone_only_where_its_place_holds_no_line_without_a_record(row: str) -> None:
    lines, records, then, asked, aside, held = PLACES[row]
    key = lambda text: ("docs/a.md", number_of(text) or text)
    now = [(key(text), {"text": text, "provenance": [f"docs/a.md:{line}"]}) for text, line in records]
    found = held_by_place({key(asked): asked}, [[("docs/a.md", key(text)) for text in then]], now, {"docs/a.md": "\n".join(lines).encode("utf-8")}, {}, {"docs/a.md": set(aside)})
    assert found == ({key(asked)} if held else set())


@pytest.mark.parametrize("documents", [{"docs/a.md": None}, {"docs/a.md": A1.encode("utf-8"), "docs/b.md": None}, {}], ids=["changed or gone", "one of two", "none"])
def test_of_a_document_that_does_not_read_nothing_is_told_gone(documents: dict) -> None:
    """The person edited or removed the file after the run: the report is still built, and says of no place that it is empty."""
    assert held_by_place({("docs/a.md", B1): B1}, [], [], documents, {}, {}) == {("docs/a.md", B1)}


@pytest.mark.parametrize(("unknown", "changed", "hint"), [
    (("P01",), (), "Проверяет то же, что один из кейсов файла, — в архив; проверяет то, чего у них нет, — оставьте."),
    (("P01",), ("P01",), "Проверяет то же, что один из кейсов файла, или то, что в P01 изменилось, — в архив; проверяет то, чего у них нет, — оставьте."),
    ((), (), "Нужен и верен — оставьте; устарел — в архив."),
], ids=["not recognised", "not recognised and changed", "proven absent"])
def test_a_case_of_a_requirement_not_recognised_is_compared_with_the_file(unknown: tuple, changed: tuple, hint: str) -> None:
    """The file may hold its checks under the record of another requirement: keeping it unread would leave a copy."""
    said = "\n".join(render(of_facts(facts(K, unnamed=reqs("P01"), unknown=reqs(*unknown), changed=reqs(*changed))), FULL))
    assert hint in said, said
    assert ("Нужен и верен" in said) is (not unknown), said


@pytest.mark.parametrize(("label", "said"), [
    ("### Requirement: Delivery compatibility by tool command surface across hosts\nThe system SHALL deliver.", "«Delivery compatibility by tool command…»"),
    ("  - Черновик удаляется после срока хранения.", "«Черновик удаляется после срока хранения»"),
    ("   1.1. и только свою", "«и только свою»"),
    ("- Черновик хранится 30 дней.", "«Черновик хранится 30 дней»"),
    ("Черновик хранится 30 дней.", "«Черновик хранится 30 дней»"),
    ("REQ-4", "REQ-4"),
], ids=["a requirement of OpenSpec", "a point set under another", "a numbered sub-point", "an item of a list", "a sentence", "a number"])
def test_a_requirement_is_named_by_its_words_without_the_marks_before_them(label: str, said: str) -> None:
    assert _named(label) == said


def test_a_changed_requirement_that_this_set_does_not_name_is_told_to_have_no_new_case() -> None:
    said = "\n".join(render(of_facts(facts(K, unnamed=reqs("P01"), changed=reqs("P01"))), FULL))
    assert "**Изменилось требование P01. Требования нет в этом наборе — 1 кейс.**" in said and "Нового кейса по нему в файле нет." in said, said
    assert "Нового кейса" not in "\n".join(render(of_facts(facts(K, unnamed=reqs("P01"))), FULL))
    other = "\n".join(render(of_facts(facts(held("b", "P02"), K, source=old(BOTH, K), new=frozenset({"b"}), unnamed=reqs("P01"), changed=reqs("P02"))), FULL))
    assert "Требования нет в этом наборе" in other and "Нового кейса" not in other, other  # the changed one is not the one the set does not name: its new case is in the file


def test_a_requirement_not_recognised_by_its_place_alone_is_not_told_absent() -> None:
    older = (old(held("k", "P09"), held("m", "P10"), held("t", "P11")),)
    other = columns(of_facts(nothing_carried(older=older, unnamed=reqs("P09", "P10", "P11"), unknown=reqs("P10", "P11"))))[OTHER]
    assert other.less == (("unnamed", 1), ("unknown", 2)) and other.unheld == ("P09",)
    said = "\n".join(render(of_facts(nothing_carried(older=older, unnamed=reqs("P10"), unknown=reqs("P10"))), FULL))
    assert "Прежние кейсы не убирайте: 1 требование прежнего набора пакет в этом наборе не узнал: P10 — его могли записать другими словами." in said, said
    assert "покрывает не всё" not in said and "нет 1 требования" not in said and "замените набор" not in said, said
    both = "\n".join(render(of_facts(nothing_carried(older=older, unnamed=reqs("P09", "P10", "P11"), unknown=reqs("P10", "P11"))), FULL))
    assert "(в этом наборе нет 1 требования прежнего: P09). И ещё 2 требования прежнего набора пакет в этом наборе не узнал: P10, P11 — их могли записать другими словами." in both, both


# and whether this run covers no less than an earlier set: where it may not, what is missing is named — «replace the set» would leave requirements with no case
LESS: dict[str, tuple[dict[str, Any], tuple[tuple[str, int], ...]]] = {
    "as much": ({}, ()),
    "wider, more documents than before": ({"documents": ("docs/a.md", "docs/b.md")}, ()),
    "a section fewer": ({"part": True, "outside": reqs("P09")}, (("narrower", 0),)),
    "more left out": ({"left_out": 3}, (("excluded", 3),)),
    "the review did not accept all": ({"refused": (held("z"),), "partial": True}, (("refused", 1),)),
    "accepted in part, no case named": ({"partial": True}, (("refused", 0),)),
    # the words of a requirement stand in the document and this set names it no more (another marking): its check would be lost with the earlier set
    "a requirement with a case is not named": ({"unnamed": reqs("P09")}, (("unnamed", 1),)),
    "not named, no case checks it": ({"unnamed": reqs("P07")}, ()),
    "not named, its case was taken out as wrong": ({"unnamed": reqs("P09"), "older": (old(A, K._replace(out=True, said="неверный")),)}, ()),
    "not named, taken out as wrong in the newest set and held by an older": ({"unnamed": reqs("P09"), "older": (old(K._replace(out=True, said="неверный"), run="1" * 32), old(K, run="2" * 32))}, ()),
    "not named, a repeat of a case an older set holds": ({"unnamed": reqs("P09"), "older": (old(K._replace(out=True, said="дубль"), run="1" * 32), old(K, run="2" * 32))}, (("unnamed", 1),)),
    "an earlier set does not read": ({"lost": True}, (("lost", 0),)),
    "another file in question and this run by a section": ({"older": (old(A, K, asked=RENAMED),), "documents": ("docs/a.md#Вход",)}, (("narrower", 0),)),
}


@pytest.mark.parametrize("dropped", [{}, {"b": "дубль"}], ids=["repeats in", "repeats out"])
@pytest.mark.parametrize("row", LESS)
def test_what_this_run_may_cover_less_than_an_earlier_set_is_named_and_no_case_is(row: str, dropped: dict[str, str]) -> None:
    given, less = LESS[row]
    other = columns(of_facts(nothing_carried(dropped=dropped, **given)))[OTHER]
    assert (other.unpaired, other.less, other.cases) == (True, less, ())


AB, AC = frozenset({("a.md", "a"), ("a.md", "b")}), frozenset({("a.md", "a"), ("a.md", "c")})
LEFT: dict[str, tuple[tuple[int, Any] | None, list[tuple[int, Any] | None], int]] = {
    "nothing is left out here": ((0, frozenset()), [None], 0),
    "the plan of this run does not read": (None, [(0, frozenset())], 0),
    "the same lines": ((2, AB), [(2, AB)], 0),
    "as many, other lines": ((2, AC), [(2, AB)], 2),
    "lines an earlier run left out, however it numbered them": ((2, AB), [(1, AB)], 0),
    "other lines than one of the earlier runs": ((2, AB), [(2, AB), (2, AC)], 2),
    "no places at hand, as many": ((8, None), [(8, AB)], 0),
    "no places at hand, more": ((8, None), [(9, None), (3, None)], 8),
    "the plan of an earlier run does not read": ((8, AB), [None], 8),
}


@pytest.mark.parametrize("row", LEFT)
def test_more_is_left_out_than_before_by_the_places_and_without_them_by_the_number(row: str) -> None:
    here, then, told = LEFT[row]
    assert _more_left_out(here, then) == told


def test_the_earlier_cases_are_counted_once_and_not_the_ones_no_file_held() -> None:
    older = (old(A, K._replace(out=True)), old(held("a", key="x"), held("d", "P03"), run="3" * 32))
    assert columns(of_facts(nothing_carried(older=older)))[OTHER].there == 2
    assert columns(of_facts(nothing_carried(older=older, lost=True)))[OTHER].there is None  # a set that does not read: how many is not known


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


def test_a_set_older_than_the_source_is_read_by_what_stands_in_the_file() -> None:
    """A case left under «check» once, whose requirement is written again, is named again; one whose requirement has carried cases in the whole file makes way for them."""
    older = old(held("z"), run="b" * 32)
    anew = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}), source=old(held("c"), K), older=(older,))))
    assert fates(anew[SOURCE])["z"] == (ARCHIVE, REWORDED)
    carried = columns(of_facts(facts(held("c"), K, standing=frozenset({"c", "k"}), source=old(held("c"), K), older=(older,), partial=True)))
    assert fates(carried[OTHER])["z"] == (ARCHIVE, REWRITTEN) and "z" not in fates(carried[SOURCE])
    assert [prior.new for prior in carried[OTHER].cases if prior.case.title == "z"] == [(Case("ТК-c", "c"),)]


def test_a_title_that_the_file_in_question_holds_too_is_read_and_not_archived_outright() -> None:
    """Two cases of one title lie in Zephyr, one of them of the other file that may be in force: by the title the person cannot tell which to take away."""
    other_file = old(A, run="b" * 32, asked="docs/old.md")
    said = columns(of_facts(facts(held("a'", key="n"), K, new=frozenset({"n"}), older=(other_file,))))
    assert [(p.fate, p.why) for p in said[SOURCE].cases if p.case.title == "a"] == [(CHECK, NAMESAKE)]
    taken_out = columns(of_facts(facts(held("a'", key="n"), K, new=frozenset({"n"}), older=(other_file,), dropped={"n": "неверный"})))
    assert [(p.fate, p.why, p.said) for p in taken_out[SAME].cases] == [(CHECK, NAMESAKE, "неверный")]
    from_it = columns(of_facts(facts(held("a'", key="n"), K, new=frozenset({"n"}), source=old(A, K, asked="docs/old.md"), dropped={"n": "неверный"})))  # the source itself is in question
    assert [(p.fate, p.why) for p in from_it[SAME].cases] == [(CHECK, NAMESAKE)]


@pytest.mark.parametrize("reasons, said", [({"b": "дубль", "c": "дубль"}, "дубль"), ({"b": "дубль", "c": "неверный"}, None), ({"b": None, "c": None}, None)])
def test_the_reason_the_new_cases_of_its_place_were_taken_out_is_told(reasons: dict[str, str | None], said: str | None) -> None:
    """A double says the earlier case will do: the words are other than for new ones taken out as wrong. One reason for all of them, or none is told."""
    column = columns(of_facts(facts(held("b"), held("c"), K, new=frozenset({"b", "c"}), dropped=reasons)))[SOURCE]
    assert [(prior.why, prior.said) for prior in column.cases if prior.case.title == "a"] == [(NEW_DROPPED, said)]


def test_a_requirement_written_otherwise_is_named_beside_the_case() -> None:
    column = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}), changed=reqs("P01"))))[SOURCE]
    assert [prior.changed for prior in column.cases if prior.case.title == "a"] == [("P01",)]


def test_of_a_set_older_than_the_source_the_source_column_takes_the_titles_that_come_with_the_file() -> None:
    given = facts(held("a'", key="n"), K, source=old(K), older=(old(held("a"), held("z", "P07"), run="b" * 32),), new=frozenset({"n"}))
    found = columns(of_facts(given))
    assert fates(found[SOURCE]) == {"a": (ARCHIVE, SAME_TITLE), "k": (STAYS, CARRIED)}
    assert fates(found[OTHER]) == {"a": (ARCHIVE, SAME_TITLE), "z": (ARCHIVE, NOT_CARRIED), "k": (ARCHIVE, COMES_AGAIN)}


def test_a_title_two_sets_hold_is_named_once_by_the_newest() -> None:
    given = facts(held("a'", key="n"), K, older=(old(held("a"), run="b" * 32),), new=frozenset({"n"}))
    assert [(prior.case.title, prior.run_id) for prior in columns(of_facts(given))[SOURCE].cases] == [("a", RUN), ("k", RUN)]


def test_a_set_of_another_file_is_asked_about_and_its_cases_hold_on_the_answer() -> None:
    given = facts(held("b"), source=None, unread=True, standing=frozenset(), older=(old(A, asked=OLD_FILE),), new=frozenset({"b"}), question=Question(OLD_FILE, ("docs/old.md",)))
    advice = of_facts(given)
    assert advice.question == Question(OLD_FILE, ("docs/old.md",))
    assert [prior.asked for prior in columns(advice)[OTHER].cases] == [True]


def test_the_file_of_the_new_cases_or_nothing() -> None:
    column = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}), new_file=NEW)))[SOURCE]
    assert column.load[:4] == (NEW, 1, True, ()) and column.run_id == RUN and column.day == DAY and column.nothing is None
    whole = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}))))[SOURCE]  # no file holds the new ones alone
    assert whole.load[:4] == (WHOLE, 1, False, (Case("ТК-b", "b"),)) and not whole.load.whole
    same = columns(of_facts(facts(A, K, standing=frozenset({"a", "k"}))))[SOURCE]
    assert (same.load, same.nothing) == (None, NOTHING_NEW)


def test_a_first_run_has_one_column() -> None:
    [only] = of_facts(Facts(now=(held("a"),), whole=WHOLE)).columns
    assert (only.loaded, only.load) == (NOTHING, (WHOLE, 1, False, (), False, True))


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
    assert list(found) == [NOTHING, OTHER] and found[NOTHING].load[:4] == (WHOLE, 2, False, ()) and (found[OTHER].load, found[OTHER].nothing) == (None, EXPORT_USED)


def test_a_run_after_one_by_the_export_archives_nothing() -> None:
    found = columns(of_facts(Facts(now=(held("b"),), whole=WHOLE, older=(old(A),), after_export=True)))
    assert (found[OTHER].load, found[OTHER].nothing, found[OTHER].cases) == (None, AFTER_EXPORT, ())


# ---- the histories of 26.12: who does as the column of the case says has the set of this run ----------------------------------------------------


def _after(there: Counter[str], column: Column, now: Counter[str], new: Counter[str]) -> Counter[str]:
    if column.unpaired and not column.less:  # of its two ways the one code can follow: the earlier set makes way as a whole (the other is the agent's comparison)
        there = Counter()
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


# ---- the facts of real runs ---------------------------------------------------------------------------------------------------------------------


@pytest.fixture
def one_document(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runs of the fixtures are made without a scan, so their manifest names no document: all are of one."""
    for place in ("tools.load_advice.requested_documents", "tools.zephyr_fates.requested_documents"):
        monkeypatch.setattr(place, lambda _project, _run: ["docs/a.md"])


def _said(run: dict) -> Advice:
    """The advice of a run as ``finish`` would gather it."""
    from tools.carry import carry_state
    from tools.run_facts import _new_only
    from tools.run_journal import derive_state
    from tools.zephyr_template_export import _accepted, _zephyr_state

    project, root, attempt = run["project"], run["run_root"], run["attempt_id"]
    acceptance, document, csv = _accepted(root, attempt)
    new_only = _new_only(project, root, attempt, document, carry_state(root, attempt, derive_state(root)))
    zephyr = _zephyr_state(project, root, csv, None if not new_only or new_only[0] is None else project.resolve() / new_only[0])
    return advice(project, root, attempt, None, document, acceptance, zephyr)


def _select(run: dict, capsys: pytest.CaptureFixture[str], *asked: str) -> None:
    from tools import run_pipeline

    named = ["--project", str(run["project"]), "--run", run["run_root"].name]
    run_pipeline.main(["finish", *named])  # the choice is of a closed run
    capsys.readouterr()
    run_pipeline.main(["select", *named, *asked, "--yes"])
    assert json.loads(capsys.readouterr().out).get("status") != "error"


def test_the_facts_of_a_first_run(tmp_path: Path, one_document: None) -> None:
    said = _said(_source(tmp_path))
    [only] = said.columns
    assert (only.loaded, only.load.file.endswith(".zephyr-scale.csv"), only.load.count, said.question) == (NOTHING, True, said.total, None)


def test_the_facts_of_a_repeat_that_takes_the_whole_set(accepted: dict, one_document: None) -> None:
    second = _follow(accepted)
    _all(second)
    found = columns(_said(second))
    assert list(found) == [SOURCE, NOTHING, OTHER]
    assert (found[SOURCE].load, found[SOURCE].nothing, found[SOURCE].run_id) == (None, NOTHING_NEW, accepted["run_root"].name)
    assert {(prior.fate, prior.why) for prior in found[SOURCE].cases} == {(STAYS, CARRIED)} and {(prior.fate, prior.why) for prior in found[OTHER].cases} == {(ARCHIVE, COMES_AGAIN)}
    assert all(prior.case.number.startswith("ТК-") and prior.case.title for prior in found[SOURCE].cases) and found[SOURCE].day


@pytest.mark.parametrize("verdict, revision, whole", [("ТРЕБУЕТ ДОРАБОТКИ", 2, False), ("ТРЕБУЕТ ДОРАБОТКИ", 1, True), ("ПРИНЯТО", 2, True)],
                         ids=["a part accepted", "findings on the control cases alone", "edits of the reviewer"])
def test_a_set_taken_from_a_set_accepted_in_part_is_not_the_whole_one(accepted: dict, one_document: None, monkeypatch: pytest.MonkeyPatch, verdict: str, revision: int, whole: bool) -> None:
    """The repeat writes nothing in the place of what the review left out of the run it takes its cases from: «every earlier case to the archive» would take the only check of it."""
    from tools import accepted_set, review_canaries

    second = _follow(accepted)
    _all(second)
    answered, effective, of_source = review_canaries.recorded_answer, accepted_set.read_effective_canonical_with_state, accepted["run_root"].resolve()
    monkeypatch.setattr(review_canaries, "recorded_answer", lambda root, *more: {"artifacts": {"validation_report": {"verdict": verdict}}} if root.resolve() == of_source else answered(root, *more))
    monkeypatch.setattr(accepted_set, "read_effective_canonical_with_state",
                        lambda project, root, *more: {"document": {**effective(project, root, *more)["document"], "revision": revision}} if root == of_source else effective(project, root, *more))
    assert columns(_said(second))[OTHER].load.whole is whole


def test_a_real_run_accepted_in_part_is_told_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_partial_acceptance_run import _accepted_in_part as partial_run
    from tools.zephyr_fates import _accepted_in_part

    run = partial_run(tmp_path, monkeypatch, None, capsys, rework=False)
    assert _accepted_in_part(run["run_root"].parent.parent, run["run_root"].name, {})


def test_the_facts_of_a_case_taken_out_and_then_back(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    run = _source(tmp_path)
    _select(run, capsys, "--drop", "1")
    said = columns(_said(run))[SAME]
    assert [(prior.case.number, prior.fate, prior.why, prior.said, prior.run_id) for prior in said.cases] == [("ТК-1", CHECK, DROPPED_HERE, None, run["run_root"].name)]
    _select(run, capsys, "--keep-all")
    back = columns(_said(run))[SAME]
    assert ([case.number for case in back.restore], back.cases) == (["ТК-1"], ())


def test_the_choice_of_the_run_before_stands_in_the_next_one(accepted: dict, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    _select(accepted, capsys, "--drop", "1:неверный")
    second = _follow(accepted)
    _all(second)
    found = columns(_said(second))
    assert [(prior.case.number, prior.fate) for prior in found[SOURCE].cases if prior.why == DROPPED_BEFORE] == [("ТК-1", STAYS)]
    assert SAME not in found and found[NOTHING].load.count == len(found[SOURCE].cases) - 1


def test_a_case_the_review_refused_is_told_with_the_requirement_of_the_document() -> None:
    """A gap of the review names a canonical requirement: the fate of an earlier case is asked by the requirement of the document."""
    from tools.zephyr_fates import _refused

    document = {"source_requirements": [{"source_requirement_id": "S1", "text": "P01. Текст.", "provenance": ["docs/a.md:1"]}],
                "source_to_canonical_mappings": [{"source_requirement_id": "S1", "canonical_requirement_ids": ["C1"]}]}
    acceptance = {"outcome": "PARTIAL", "coverage_gaps": [{"requirement": "C1", "titles": {"ТК-2": "b"}}], "rejected_cases": [{"label": "2", "case_id": "TC-2"}]}
    [refused] = _refused(document, acceptance)
    assert (refused.key, refused.case, [label for _path, label in refused.requirements]) == ("TC-2", Case("ТК-2", "b"), ["P01"])


def test_who_loaded_this_set_without_the_returned_case_loads_the_whole_of_it_and_archives_the_rest() -> None:
    """The first run of a project: a case was taken out, the file loaded, the case returned.  It never was in Zephyr — the row of another load brings it, and the cases of this very set make way."""
    given = facts(held("a"), K, source=None, standing=frozenset(), new=frozenset({"a", "k"}), back=frozenset({"k"}), run_id=RUN)
    found = columns(of_facts(given))
    assert list(found) == [NOTHING, OTHER, SAME]
    assert found[OTHER].load[:2] == (WHOLE, 2) and fates(found[OTHER]) == {"a": (ARCHIVE, COMES_AGAIN)}


def test_a_set_that_does_not_read_still_has_the_row_of_another_run() -> None:
    """The person may have loaded it: it is not left without a row because its file is spoilt."""
    advice = of_facts(facts(held("a"), source=None, standing=frozenset(), new=frozenset({"a"}), lost=True))
    assert list(columns(advice)) == [NOTHING, OTHER] and columns(advice)[OTHER].load.whole and advice.lost


def test_beside_the_returned_case_the_one_taken_out_now_is_not_forgotten() -> None:
    given = facts(held("a"), held("b"), K, source=None, standing=frozenset(), new=frozenset({"a", "b", "k"}), back=frozenset({"a"}), dropped={"b": None}, run_id=RUN)
    assert fates(columns(of_facts(given))[OTHER]) == {"b": (CHECK, DROPPED_HERE), "k": (ARCHIVE, COMES_AGAIN)}


def test_the_set_the_cases_came_from_under_a_former_file_name_is_of_the_same_document(tmp_path: Path) -> None:
    """Perebor No. 267: the file was renamed and then edited; the earlier cases were told to be outside the run and stayed in Zephyr beside the new ones."""
    project, run_id = tmp_path, "a" * 32
    published = project / ".pilot-runs" / run_id / "published"
    published.mkdir(parents=True)
    (project / ".pilot-runs" / run_id / "run-manifest.json").write_text(json.dumps({"scan_request": {"docs": ["docs/old.md"]}}), encoding="utf-8")
    document = {"test_cases": [{"case_id": "TC-1", "title": "Вход", "requirement_ids": ["REQ-1"]}], "source_to_canonical_mappings": [{"source_requirement_id": "SREQ-1", "canonical_requirement_ids": ["REQ-1"]}],
                "source_requirements": [{"source_requirement_id": "SREQ-1", "text": "FR-01. Пароль не короче 8 знаков.", "provenance": ["docs/old.md:1"]}]}
    (published / "TCDOC-a.r1.json").write_text(json.dumps(document), encoding="utf-8")
    ours = {"SREQ-1": (("docs/new.md", "FR-01"), "FR-01. Пароль не короче 10 знаков.")}
    sets = _Sets()
    sets.read(project, run_id, {}, {}, set(), ours, ["docs/new.md"], None, source=True)
    assert not sets.outside and not sets.more and [list(differ) for _run, _rows, differ in sets.differing] == [[("docs/new.md", "FR-01")]]
    assert sets.found[0].cases[0].requirements == {("docs/new.md", "FR-01")}


@pytest.mark.parametrize("mine, unwritten", [("docs/a.md", True), ("docs/a.md#Выход", False)], ids=["the same document", "another section of it"])
def test_a_requirement_of_another_section_is_not_taken_for_one_the_marking_missed(tmp_path: Path, mine: str, unwritten: bool) -> None:
    """A run by sections names nothing of the rest of the document: the words of those requirements stand there, and they are outside the run, not missed."""
    project, run_id = tmp_path, "a" * 32
    published = project / ".pilot-runs" / run_id / "published"
    published.mkdir(parents=True)
    (project / ".pilot-runs" / run_id / "run-manifest.json").write_text(json.dumps({"scan_request": {"docs": ["docs/a.md"]}}), encoding="utf-8")
    document = {"test_cases": [{"case_id": "TC-1", "title": "Вход", "requirement_ids": ["REQ-1"]}], "source_to_canonical_mappings": [{"source_requirement_id": "SREQ-1", "canonical_requirement_ids": ["REQ-1"]}],
                "source_requirements": [{"source_requirement_id": "SREQ-1", "text": "FR-01. Пароль не короче 8 знаков.", "provenance": ["docs/a.md:1"]}]}
    (published / "TCDOC-a.r1.json").write_text(json.dumps(document), encoding="utf-8")
    sets = _Sets()
    sets.read(project, run_id, {}, {}, set(), {"SREQ-2": (("docs/a.md", "FR-02"), "FR-02. Выход.")}, [mine], None)
    assert bool(sets.unwritten) is unwritten and bool(sets.outside) is not unwritten


def test_a_case_of_an_older_set_whose_requirement_did_not_change_and_has_no_case_in_the_file_is_left() -> None:
    older = old(held("z", "P02"), run="b" * 32)
    for changed, told in ((reqs(), (STAYS, UNCHANGED)), (reqs("P02"), (CHECK, NOT_CARRIED))):
        said = columns(of_facts(facts(held("c"), K, standing=frozenset({"c", "k"}), source=old(held("c"), K), older=(older,), partial=True, changed=changed)))[OTHER]
        assert fates(said)["z"] == told, changed


def test_beside_the_whole_set_every_earlier_case_is_archived_and_fewer_is_told_of_its_requirement() -> None:
    source = old(A, held("c"), held("o", "P02"), K)
    for anew, told in (((held("b"), held("d", "P02")), {"a": FEWER, "c": FEWER}), ((held("b"), held("e"), held("d", "P02")), {}), ((held("a'", key="n"), held("d", "P02")), {"c": FEWER})):
        column = columns(of_facts(facts(*anew, K, new=frozenset(one.key for one in anew), source=source)))[OTHER]
        assert column.load.whole and {fate for fate, _why in fates(column).values()} == {ARCHIVE}
        assert {title: why for title, (_fate, why) in fates(column).items() if why == FEWER} == told


def test_of_a_set_in_question_the_source_column_takes_the_titles_that_come_and_no_more() -> None:
    other_file = old(A, run="b" * 32, asked=OLD_FILE)
    given = facts(held("b"), K, standing=frozenset({"k"}), new=frozenset({"b"}), source=old(K), older=(other_file,), question=Question(OLD_FILE, ("docs/old.md",)))
    assert "a" not in fates(columns(of_facts(given))[SOURCE])


def test_how_many_cases_the_requirement_had_and_has_is_told() -> None:
    given = TABLE["3 fewer new cases of its requirement"][0]
    [a] = [prior for prior in columns(of_facts(given))[SOURCE].cases if prior.case.title == "a"]
    assert (a.changed, a.was, a.new) == (("P01",), 2, (Case("ТК-b", "b"),)) and a.fewer == (("P01", 2, (Case("ТК-b", "b"),)),)
    [same] = [prior for prior in columns(of_facts(TABLE["13 the document has the former words, as many new"][0]))[SOURCE].cases if prior.case.title == "a"]
    assert (same.changed, same.was, same.new) == (("P01",), 1, (Case("ТК-b", "b"),))


# the former words of a requirement, the new ones, whether the former ones stand in the document of this run, whether that file is as it was, whether they were the document's own
@pytest.mark.parametrize(("new", "stands", "untouched", "verbatim", "state"), [
    ("Пароль  не короче `8` знаков.", True, False, True, None),  # the same words
    ("Не меньше восьми знаков.", True, False, True, REWORDED),
    ("Не меньше восьми знаков.", False, True, False, REWORDED),  # a former record in other words, the file untouched
    ("Не меньше восьми знаков.", False, False, True, "changed"),  # they were the words of the document and are not there
    ("Не меньше восьми знаков.", False, False, False, UNSURE),  # former words of the marking itself, the document edited
    ("Пароль не короче 8 знаков. И не длиннее 64.", True, False, True, UNSURE),  # the former words stand, the record says more
    ("Пароль не короче 8 знаков. И не длиннее 64.", True, True, True, REWORDED),
], ids=["same", "reworded", "untouched file", "changed", "not known", "says more", "says more, untouched"])
def test_whether_a_requirement_changed_or_is_only_written_otherwise(new: str, stands: bool, untouched: bool, verbatim: bool, state: str | None) -> None:
    assert _state_of("Пароль не короче 8 знаков.", new, stands, untouched, verbatim) == state


# ---- the pair: the whole set goes with every earlier case to the archive, and nothing else does -------------------------------------------------


@pytest.mark.parametrize("given", [*(row[0] for row in TABLE.values()), *(history[0] for history in HISTORIES.values())], ids=[*TABLE, *HISTORIES])
def test_every_earlier_case_leaves_only_with_the_whole_set_or_for_what_stands_in_its_place(given: Facts) -> None:
    for column in of_facts(given).columns:
        if column.load and column.load.whole:
            assert {prior.fate for prior in column.cases if prior.why not in (NOT_NAMED, NOT_KNOWN)} <= {ARCHIVE, OUTSIDE}, column  # not named at all: the set does not stand for it
        else:
            assert all(prior.why in (COMES_AGAIN, SAME_TITLE, MENDED, REWRITTEN, REWORDED, FEWER, REQUIREMENT_GONE, DROPPED_HERE) for prior in column.cases if prior.fate == ARCHIVE), column


@pytest.mark.parametrize(("given", "chosen", "whole"), [({}, False, True), ({"dropped": {"k": "лишний"}}, True, False), ({"chosen": True}, True, False), ({"partial": True}, False, False),
                                                        ({"part": True}, False, False)], ids=["the set", "a choice", "a choice carried", "a part accepted", "a part of the document"])
def test_the_load_says_what_its_file_is(given: dict[str, Any], chosen: bool, whole: bool) -> None:
    load = columns(of_facts(facts(held("b"), K, new=frozenset({"b"}), **given)))[OTHER].load
    assert (load.chosen, load.whole) == (chosen, whole)


def test_a_choice_carried_from_the_run_before_gives_way_to_the_whole_set_where_the_earlier_cases_do() -> None:
    """The earlier cases all go to the archive, so each needs its replacement in the file: the file of the set as it was written, not the one the carried choice cut."""
    given = facts(A, K, standing=frozenset({"a", "k"}), before=frozenset({"a"}), whole_set="S.csv")
    found = columns(of_facts(given))
    assert found[OTHER].load[:2] == ("S.csv", 2) and found[OTHER].load.whole and not found[OTHER].load.chosen
    assert found[NOTHING].load[:2] == (WHOLE, 1) and found[NOTHING].load.chosen  # nothing lies in Zephyr to make way: the choice of the person stands
    assert fates(found[OTHER])["a"] == (ARCHIVE, DROPPED_BEFORE)
    assert fates(found[SOURCE])["a"] == (STAYS, DROPPED_BEFORE)  # the file of the new cases: it stays as it was
    wrong = columns(of_facts(given._replace(wrong=frozenset({"a"}))))[OTHER]
    assert (wrong.load.count, [case.title for case in wrong.load.only], wrong.load.whole) == (1, ["k"], True)
    assert [(prior.fate, prior.why, prior.said) for prior in wrong.cases if prior.case.title == "a"] == [(ARCHIVE, DROPPED_HERE, "неверный")]  # not in the file, so not one of «taken out and here again»


def test_a_case_taken_out_in_its_own_run_and_in_the_whole_file_again_is_told() -> None:
    """From which run the cases came is not known: the whole file brings the very case again and the person is told so."""
    before = A._replace(out=True, said="лишний")
    again = columns(of_facts(facts(held("a"), source=None, unread=True, older=(old(before),), standing=frozenset({"a"}), new=frozenset())))[OTHER]
    assert [(prior.fate, prior.why, prior.said) for prior in again.cases] == [(ARCHIVE, DROPPED_BEFORE, "лишний")]


def test_the_new_ones_of_a_rewritten_case_are_of_what_changed_and_of_no_other_earlier_title() -> None:
    now = (held("b"), held("c"), held("k2", "P09", key="x"), K)
    given = facts(*now, source=old(A, held("c"), K), new=frozenset({"b", "c", "x"}))
    [a] = [prior for prior in columns(of_facts(given))[SOURCE].cases if prior.case.title == "a"]
    assert (a.why, a.new) == (REWORDED, (Case("ТК-b", "b"),))


def test_the_requirement_that_refers_to_a_changed_one_is_told_apart_from_the_changed() -> None:
    from tools.zephyr_fates import _links

    ours = {"S1": (("d.md", "A01"), "A01. Поле не длиннее 120 знаков."), "S4": (("d.md", "A04"), "A04. Правка по правилам A01."), "S5": (("d.md", "A05"), "A05. Удаление.")}
    links = _links(ours, {("d.md", "A01")})
    assert links == {("d.md", "A04"): (("A04", "A01"),)}
    four = Held("a", Case("ТК-a", "a"), frozenset({("d.md", "A04")}))
    [prior] = [prior for prior in columns(of_facts(facts(K, source=old(four, K), by_link=links)))[SOURCE].cases if prior.case.title == "a"]
    assert (prior.changed, prior.by_link) == ((), (("A04", "A01"),))


# ---- which requirements of an earlier set stand otherwise in the document, by its lines (nothing was carried: the cases are not told apart) ---------

DOC = "docs/a.md"
WAS = ("## Ввод", "- FR-1. Имя до 50 знаков.", "- FR-2. Телефон из 11 цифр.", "- FR-3. Адрес до 80 знаков.")


def _record(number: int, line: int, text: str = "") -> dict:
    return {"source_requirement_id": f"S{number}", "text": text or WAS[number].partition("- ")[2], "provenance": [f"{DOC}:{line}"]}


def _page(*lines: str) -> dict:
    return {DOC: ("\n".join(lines) + "\n").encode("utf-8")}


RECORDS = (_record(1, 2), _record(2, 3), _record(3, 4))
RETOLD = (_record(1, 2, "Длина имени ограничена"), _record(2, 3, "Телефон проверяется по длине"), _record(3, 4, "Адрес ограничен"))
# name: (the records of the earlier set, the lines of the document now, the records of the marking of this run, the requirements that stand otherwise)
TURNED = {
    "untouched": (RECORDS, WAS, RECORDS, []),
    "one line edited": (RECORDS, (*WAS[:2], "- FR-2. Телефон из 12 цифр.", WAS[3]), (_record(1, 2), _record(2, 3, "FR-2. Телефон из 12 цифр."), _record(3, 4)), ["S2"]),
    "lines above all": (RECORDS, ("Введение.", "", *WAS), (_record(1, 4), _record(2, 5), _record(3, 6)), []),
    "one removed": (RECORDS, WAS[:3], RECORDS[:2], ["S3"]),
    "retold, one line edited": (RETOLD, (*WAS[:2], "- FR-2. Телефон из 12 цифр.", WAS[3]), RECORDS, ["S2"]),
    "retold, lines moved and cited again": (RETOLD, ("Введение.", "", *WAS), (_record(1, 4), _record(2, 5), _record(3, 6)), []),
    "word for word, moved, outside this run": (RECORDS, ("Введение.", "", *WAS), (_record(1, 4),), []),
    "the file is gone": (RECORDS, None, RECORDS, []),
    "a line under a requirement, its own words kept": (RECORDS, (*WAS[:3], "  Пробелы не считаются.", WAS[3]), (_record(1, 2), _record(2, 3), _record(3, 5)), ["S2"]),
    "the same after lines above": (RECORDS, ("Введение.", "", *WAS[:3], "  Пробелы не считаются.", WAS[3]), (_record(1, 4), _record(2, 5), _record(3, 7)), ["S2"]),
    "one of four edited, a line above them": (RECORDS, ("Введение.", "", WAS[0], WAS[1], "- FR-2. Телефон из 12 цифр.", WAS[3]), (_record(1, 4), _record(2, 5, "FR-2. Телефон из 12 цифр."), _record(3, 6)), ["S2"]),
    "a blank line between two": (RECORDS, (*WAS[:3], "", WAS[3]), (_record(1, 2),), []),
    "a requirement written between two, cited by this run": (RECORDS, (*WAS[:3], "- FR-4. Индекс из 6 цифр.", WAS[3]), (_record(1, 2), _record(2, 3), _record(4, 4, "Индекс из 6 цифр."), _record(3, 5)), []),
    "a requirement written between two, outside this run": (RECORDS, (*WAS[:3], "- FR-4. Индекс из 6 цифр.", WAS[3]), (_record(1, 2),), []),
    "a numbered line without a list mark written between, outside this run": (RECORDS, (*WAS[:3], "FR-4 Индекс из 6 цифр.", WAS[3]), (), []),
    "a paragraph written after the last": (RECORDS, (*WAS, "", "Журнал хранится год."), (), []),
    "an indented note after a blank line": (RECORDS, (*WAS[:3], "", "  Пробелы не считаются.", WAS[3]), (_record(1, 2), _record(2, 3), _record(3, 6)), ["S2"]),
    "retold, lines moved, outside this run": (RETOLD, ("Введение.", "", *WAS), (), []),
    "retold, one edited, lines moved, outside this run": (RETOLD, ("Введение.", "", *WAS[:2], "- FR-2. Телефон из 12 цифр.", WAS[3]), (), ["S2"]),
}


@pytest.mark.parametrize("row", TURNED)
def test_the_requirements_of_an_earlier_set_that_stand_otherwise_are_told_by_the_lines(row: str) -> None:
    then, lines, marked, turned = TURNED[row]
    held = requirement_blocks(then, _page(*WAS))
    documents = {} if lines is None else _page(*lines)
    here = requirement_blocks(marked, documents) if documents else {"requirements": []}
    assert _turned(then, held, documents, {}, here) == turned


def test_where_nothing_was_carried_the_earlier_cases_taken_out_as_wrong_or_not_needed_are_named():
    """No pair is needed for it: the record of a choice tells what a person took out of its own set and why."""
    newest = old(held("a"), held("b")._replace(out=True, said="неверный"), held("c")._replace(out=True, said="дубль"), held("d")._replace(out=True), run="1" * 32)
    before = old(held("a", key="x")._replace(out=True, said="неверный"), held("e")._replace(out=True, said="лишний"), run="2" * 32)  # «a» was kept since
    asked = old(held("f")._replace(out=True, said="лишний"), run="3" * 32, asked=OLD_FILE)  # of a file the person is asked about

    def column(*older: Earlier) -> Column:
        return columns(of_facts(Facts(now=(held("n"),), whole=WHOLE, new=frozenset({"n"}), older=older)))[OTHER]

    assert [case.title for case in column(newest, before, asked).taken_out] == ["b", "e"] and column(newest, before).taken_run == ""  # of two runs
    assert column(newest).taken_run == "1" * 32 and column(old(held("a"))).taken_out == ()


def test_where_nothing_was_carried_the_newest_earlier_set_is_the_one_a_comparison_goes_against():
    newest, before = old(held("a"), run="1" * 32), old(held("b"), run="2" * 32)
    asked = old(held("c"), run="3" * 32, asked=OLD_FILE)

    def column(*older: Earlier) -> Column:
        return columns(of_facts(Facts(now=(held("n"),), whole=WHOLE, new=frozenset({"n"}), older=older)))[OTHER]

    found = column(asked, newest, before)
    assert (found.against, found.against_day, found.others) == ("1" * 32, DAY, True)  # not the file the person is still asked about
    assert column(newest).others is False and column(asked).against == "3" * 32


def test_the_requirements_this_set_does_not_name_are_told_by_their_labels():
    older = (old(held("a"), held("k", "P09"), held("m", "P10"), held("t", "Вход открыт только тому, кто подтвердил почту и телефон")),)
    other = columns(of_facts(nothing_carried(older=older, unnamed=reqs("P10", "P09", "Вход открыт только тому, кто подтвердил почту и телефон"))))[OTHER]
    assert other.less == (("unnamed", 3),) and other.unheld == ("P09", "P10", "«Вход открыт только тому, кто подтвердил…»")
