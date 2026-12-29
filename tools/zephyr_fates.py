"""What to do in Zephyr with each earlier case of a run: the one computation every place prints from (v1.0).

The unit is the earlier case, not the file.  Each has one of four fates, by what stands in its place in the file the person is loading; a phrase about all of them is what a printer says when the
fates are one.  Nothing here is words for a person — codes, numbers, titles and names of files: the words are the printer's.  The file of the table of cases is ``tests/test_zephyr_fates.py``."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

from tools.carry import carried_from, case_digest, ended_on, naming_along, new_case_ids, recorded_blocks, requirement_blocks, stood_in_place, whole_set_source
from tools.carry_records import earlier_runs, recorded_carry, requested_documents
from tools.case_selection import choice_ids, read_record
from tools.load_advice import (by_export, cases_without_key, documents_overlap, earlier_sets, loaded_from, named_requirements, not_carried_said, published_document, renamed_sets,
                               run_documents)
from tools.model_inputs import read_reference_cases
from tools.names import shown
from tools.requirement_lines import document_lines, holds_words, item_words, mark_place, recorded_from_line, run_views, same_words, stands_in
from tools.run_journal import derive_state
from tools.run_store import input_file, project_of
from tools.selection_line import DOUBLE, WHY
from tools.zephyr_template import files_to_load, import_name

# ---- what the person loaded: a column of each (``Column.loaded``) -------------------------------------------------------------------------------
NOTHING = "nothing"  # nothing of this document yet: the whole file, and no earlier case has a fate
SOURCE = "source"  # the run the cases of this one were taken from: the file of the new cases
OTHER = "other"  # another run, or the person does not remember: the whole file
SAME = "same"  # the file of this very run, before the choice (or the return) made in it

# ---- the fate of an earlier case (``Prior.fate``) ----------------------------------------------------------------------------------------------
ARCHIVE = "archive"
STAYS = "stays"
CHECK = "check"  # the person decides: what to look at is in ``why``, ``changed`` and ``new``
OUTSIDE = "outside"  # not of what this run covers: leave it

# ---- why it has that fate (``Prior.why``): what stands in its place in the file ----------------------------------------------------------------
CARRIED = "carried"  # it stands in the set as it was, and the file of the new cases does not hold it: STAYS (column SOURCE)
COMES_AGAIN = "comes_again"  # the same case comes with the whole file: ARCHIVE (column OTHER)
NAMESAKE = "namesake"  # its title is also in the set the question is about: by the title the two cannot be told apart in Zephyr: CHECK
SAME_TITLE = "same_title"  # a new case of its title is in the file (``new`` — that one): ARCHIVE
MENDED = "mended"  # carried and then put right by the rework, the put right one is in the file (``new``): ARCHIVE
REWRITTEN = "rewritten"  # cases of its requirement stand in the file, none of its title (``new`` — those): CHECK in SOURCE of a changed one or where fewer, else ARCHIVE
REWORDED = "reworded"  # the same, and the requirement did not change: its cases are written anew and no fewer (``changed`` — its number): ARCHIVE
FEWER = "fewer"  # the same, and fewer new ones than there were: ARCHIVE with a line of its requirement (``fewer``); CHECK where one has none or the set was accepted in part (``was``)
UNSURE = "unsure"  # written otherwise, and the package does not know whether the requirement changed: CHECK
REQUIREMENT_GONE = "requirement_gone"  # its requirement is not in the document any more: ARCHIVE
NOT_CARRIED = "not_carried"  # neither carried nor written again: CHECK
NOT_NAMED = "not_named"  # this set names its requirement no more, and its words or its number still stand in the document where no record says them: CHECK
NOT_KNOWN = "not_known"  # this set does not name its requirement, and whether the document still holds it is not known: only its place is not empty, or a document does not read: CHECK
NEW_DROPPED = "new_dropped"  # the case written in its place the person took out (``new``): CHECK
NEW_REFUSED = "new_refused"  # the case written in its place the review did not accept (``new``): CHECK
DROPPED_HERE = "dropped_here"  # it is in the set and the person took it out in this run; the fate by ``said``: wrong or not needed ARCHIVE, a double STAYS, no reason CHECK
DROPPED_BEFORE = "dropped_before"  # taken out in an earlier run and unchanged: STAYS
OUT_OF_SCOPE = "out_of_scope"  # a requirement of another part of the document: OUTSIDE
REPLACED = "replaced"  # the code carried nothing and the file is the whole set: it replaces the earlier one, no pairs: ARCHIVE (column OTHER)
UNCHANGED = "unchanged"  # the file is not the whole set, holds nothing by the requirements of the case, and they did not change: STAYS

# ---- why there is nothing to load (``Column.nothing``) -----------------------------------------------------------------------------------------
NOTHING_NEW = "nothing_new"  # SOURCE: no case is new
OWN_FILE = "own_file"  # SAME: the file of this run is loaded already
AFTER_EXPORT = "after_export"  # OTHER, an ordinary run after one by the export of Zephyr: the cases of the person lie there with Keys; a fresh export and a run by it
EXPORT_USED = "export_used"  # OTHER, a run by the export after which something was loaded: the new cases would be doubled; a fresh export (``Export.keyless`` — the file held no Key at all)
ALL_STAY = "all_stay"  # a run by the export where every case of the person stays in Zephyr as it was: there is no file

# ---- the one question the package cannot answer itself (``Question.code``) ---------------------------------------------------------------------
OLD_FILE = "old_file"  # an earlier set was made by a file that is no part of this run and still lies in the project: is it a former version of this document?
RENAMED = "renamed"  # a set of the project by a document of another name holds most of these requirements: the same question


class Case(NamedTuple):
    """A case as a person knows it: by its title, and the number «ТК-n» of the set it is of («» where the journal of that run does not read)."""

    number: str
    title: str


class Prior(NamedTuple):
    """One case that may lie in Zephyr by an earlier load, and what to do with it."""

    case: Case  # the number is of its own set, not of this one: a printer calls it «прежний ТК-n»
    run_id: str  # the set it lies in, the whole identifier
    day: str | None  # ``дд.мм.гггг``, the day that run ended; None where not known
    fate: str  # ARCHIVE, STAYS, CHECK or OUTSIDE
    why: str
    said: str | None = None  # of DROPPED_HERE and DROPPED_BEFORE: the reason the person gave («неверный», «лишний», «дубль»); None — none. Of NEW_DROPPED: the one reason of all of ``new``
    new: tuple[Case, ...] = ()  # cases of this set that stand in its place: one (SAME_TITLE, MENDED, NEW_DROPPED, NEW_REFUSED) or those of its requirement (REWRITTEN); numbers of this set
    changed: tuple[str, ...] = ()  # the labels of its requirements that are written otherwise or gone, where the package knows
    asked: bool = False  # the fate holds only if the answer to ``Advice.question`` is «yes»; else the case is left alone (OUT_OF_SCOPE)
    by_link: tuple[tuple[str, str], ...] = ()  # (a requirement of the case, a changed one it refers to) where its own text stands; ``changed`` then holds only those whose own text is otherwise
    was: int = 0  # of REWORDED, FEWER and UNSURE: the cases its set had by those requirements
    now: int = 0  # and the file holds by them
    beside: str | None = None  # ``new`` are the cases of the file by its requirements: "new" — all written anew, "kept" — carried ones among them
    fewer: tuple[tuple[str, int, tuple[Case, ...]], ...] = ()  # of FEWER, for each of its requirements with fewer cases: (its label, the cases it had, those the file holds by it)
    bare: bool = False  # of NOT_NAMED with a changed requirement: the file holds no case by the changed ones


class Load(NamedTuple):
    """The file of one column."""

    file: str  # as ``zephyr_template.files_to_load`` gives it: from the project
    count: int  # how many cases to load: of the file, or of ``only``
    new_only: bool = False  # the file holds the new cases alone
    only: tuple[Case, ...] = ()  # where no file holds the new cases alone: of ``file`` load these
    chosen: bool = False  # the file holds the choice of the person
    whole: bool = False  # the file is the whole set of the document: only with it all the earlier cases go to the archive


class Column(NamedTuple):
    """What to do, where the person loaded this."""

    loaded: str  # NOTHING, SOURCE, OTHER or SAME
    load: Load | None  # None — load nothing, see ``nothing``
    cases: tuple[Prior, ...] = ()  # every earlier case that may lie in Zephyr, in the order of its set; empty for NOTHING
    nothing: str | None = None  # why there is nothing to load
    run_id: str | None = None  # SOURCE: the run meant
    day: str | None = None  # SOURCE: its day
    restore: tuple[Case, ...] = ()  # cases the person may have sent to the archive by an earlier advice and that are in the set again: bring them back
    unpaired: bool = False  # OTHER: the run carried nothing of the earlier sets, which of their cases each new one answers is not known — no ``cases``
    there: int | None = None  # of an unpaired column: how many earlier cases may lie in Zephyr; None where a set does not read
    turned: tuple[str, ...] = ()  # of an unpaired column: the requirements of an earlier set whose lines the documents of now no longer hold — its cases may be out of date
    turned_after: str = ""  # and the run the document was changed after: the oldest one those requirements are of
    turned_cases: tuple[Case, ...] = ()  # and the earlier cases of those requirements, once a title: what a person looks for in Zephyr
    taken_out: tuple[Case, ...] = ()  # where nothing was carried: the earlier cases a person took out as wrong or not needed
    taken_run: str = ""  # and the run that was done in; "" — they are of several
    against: str = ""  # where nothing was carried: the earlier run whose set a comparison of the agent goes against without a word of the person — the newest one
    against_day: str | None = None
    others: bool = False  # and there are more earlier sets than that one: which of them lies in Zephyr the person alone knows
    unheld: tuple[str, ...] = ()  # where nothing was carried: the requirements with a case in an earlier set that this set does not name while the document holds their words or number
    unrecognised: tuple[str, ...] = ()  # and those it does not name of which nothing says they are absent from it (``Facts.unknown``)
    new_only: bool = False  # of an unpaired column: the run was made against the earlier set — the person wants what that set lacks, and no replacement is offered
    less: tuple[tuple[str, int], ...] = ()  # of an unpaired column: what of an earlier set this run may not cover, each with its count — "narrower", "excluded", "refused", "lost"


class Question(NamedTuple):
    code: str  # OLD_FILE or RENAMED
    files: tuple[str, ...]  # the documents asked about, from the project


class Export(NamedTuple):
    """A run by the export of Zephyr (``--cases``): its cases have a Key, the file updates them."""

    keyless: bool  # the file of the person had no Key at all: Zephyr would create every case
    without_key: int  # how many cases of the file have no Key: Zephyr creates them
    stayed: int  # how many cases of the person stay in Zephyr as they were and are not in the file


class NotCarried(NamedTuple):
    """Nothing of an earlier run is in this set: why, in the sentence of ``carry_records`` up to the words for the agent."""

    run_id: str | None  # the run the reason is of; None — of no one run
    reason: str


class Advice(NamedTuple):
    columns: tuple[Column, ...]  # one to four, the likeliest first; none — nothing to say (the file of the set or of the choice is not the package's)
    documents: tuple[str, ...] = ()  # what this run covers, ``path`` or ``path#section`` (``load_advice.about`` words it)
    question: Question | None = None
    export: Export | None = None  # of a run by the export
    not_carried: NotCarried | None = None
    doubles: int = 0  # cases the choice of this run took out as doubles, of ``total`` cases of the set: where nothing was loaded they may lie nowhere else
    total: int = 0
    lost: bool = False  # a set of an earlier run does not read: the row of another run cannot name its cases


# ---- the facts of a run, as the rule takes them ------------------------------------------------------------------------------------------------

Requirement = tuple[str, str]  # (the file of its document, its label or its text): two runs mean the same requirement by it


class Held(NamedTuple):
    """A case of a set."""

    key: str  # of this set: its identifier here; of an earlier one: the identifier of the case of this set it is — carried, put right, taken out before —, else any string no case of this set has
    case: Case
    requirements: frozenset[Requirement] = frozenset()
    out: bool = False  # of an earlier set: the choice of its own run took it out
    said: str | None = None  # of ``out``: the reason said then


LeftOut = tuple[int, "frozenset[tuple[str, str]] | None"]  # of the scope of a run: how many requirements it leaves out, their places in the documents


class Earlier(NamedTuple):
    """A set of an earlier run that may lie in Zephyr."""

    run_id: str
    day: str | None
    cases: tuple[Held, ...]
    asked: str | None = None  # OLD_FILE or RENAMED: its cases are of this document only on the answer to the question


class Facts(NamedTuple):
    now: tuple[Held, ...]  # every case of this set before the choice, in its order
    whole: str  # the file of the set, or of the choice in it
    run_id: str = ""  # this run
    new_file: str | None = None  # the file of the new cases alone
    new: frozenset[str] = frozenset()  # keys of the cases written anew, the put right ones among them
    source: Earlier | None = None  # the run the cases were taken from and the person loaded last; None — the code carried nothing
    older: tuple[Earlier, ...] = ()  # the other sets of the document, the newest first
    standing: frozenset[str] = frozenset()  # keys of the cases that are the earlier ones as they were
    mended: frozenset[str] = frozenset()  # keys of the cases carried and then put right by the rework
    dropped: Mapping[str, str | None] = MappingProxyType({})  # taken out by the choice made in this run, with the reason said
    before: frozenset[str] = frozenset()  # taken out in an earlier run and unchanged: not in the file
    back: frozenset[str] = frozenset()  # taken out in this run once and in the file again
    unloaded: frozenset[str] = frozenset()  # taken out before any file of them was loaded: where they are in the set again the file of the new cases holds them
    refused: tuple[Held, ...] = ()  # cases written anew that the review did not accept: they are in no file
    gone: frozenset[Requirement] = frozenset()  # requirements of the earlier sets the document holds no more
    changed: frozenset[Requirement] = frozenset()  # changed in the document, or gone
    reworded: frozenset[Requirement] = frozenset()  # written otherwise than in an earlier set while the document did not change them
    unsure: frozenset[Requirement] = frozenset()  # written otherwise, and whether the document changed them is not known
    unnamed: frozenset[Requirement] = frozenset()  # of the earlier sets, not named by this run while the document may still hold them: not gone
    unknown: frozenset[Requirement] = frozenset()  # of ``unnamed``: held by their place alone, so nothing says they are absent from this set — it may name them in other words
    outside: frozenset[Requirement] = frozenset()  # of a part of the document this run does not cover
    unread: bool = False  # from which run the cases came is not known: the journal does not read
    export: Export | None = None  # a run by the export of Zephyr
    after_export: bool = False  # an ordinary run, and a set made by the export is among the earlier ones
    question: Question | None = None
    documents: tuple[str, ...] = ()
    not_carried: NotCarried | None = None
    in_file: int | None = None  # the cases of the file where they are not the cases of the set (a run by the export)
    by_link: Mapping[Requirement, tuple[tuple[str, str], ...]] = MappingProxyType({})  # requirements whose own text stands and that refer to a changed one
    chosen: bool = False  # the file holds the choice of the person (also where ``dropped`` or ``before`` say so)
    partial: bool = False  # the review did not accept every new case (also where ``refused`` says so)
    part: bool = False  # an earlier set covers more of the document than this run
    wrong: frozenset[str] = frozenset()  # of ``before``: taken out as wrong
    whole_set: str | None = None  # the file of the set as it was written, where only a choice carried from an earlier run cut ``whole``
    lost: bool = False  # a set of an earlier run of these documents does not read: its cases cannot be named
    named: frozenset[Requirement] = frozenset()  # the requirements this run records, with a case or with none
    turned_after: str = ""  # and the earlier run the document was changed after
    turned_cases: tuple[Case, ...] = ()  # and the earlier cases of the requirements of ``turned``
    new_only: bool = False  # where nothing was carried: the reference of the scan is an earlier set (``_against``)
    turned: tuple[str, ...] = ()  # where nothing was carried: the labels of the requirements of the earlier sets that stand otherwise in the document (``_turned``)
    left_out: int = 0  # where nothing was carried: the requirements the plan of this run leaves out, if more than an earlier run left out


# ---- the rule ----------------------------------------------------------------------------------------------------------------------------------


def of_facts(facts: Facts) -> Advice:
    """The fates by the facts: no file, journal or clock is read here."""
    out = set(facts.dropped) | facts.before
    kept = [item for item in facts.now if item.key not in out]
    count = len(kept) if facts.in_file is None else facts.in_file
    doubles = sum(why == DOUBLE for why in facts.dropped.values())
    told = {"documents": facts.documents, "doubles": doubles, "total": len(facts.now), "not_carried": facts.not_carried, "lost": facts.lost}
    chosen = facts.chosen or bool(facts.dropped or facts.before)
    whole = not (chosen or facts.partial or facts.refused or facts.part or facts.export and facts.export.stayed)
    nothing = Column(NOTHING, Load(facts.whole, count, chosen=chosen, whole=whole))
    full, comes = nothing.load, {item.case.title for item in kept}  # what another run's cases make way for
    if facts.whole_set and facts.before and not (facts.dropped or facts.partial or facts.refused or facts.part or facts.export):
        # the earlier cases make way, so each has to be replaced: the whole set, with what was taken out before — but for what was taken out as wrong
        there = [item for item in facts.now if item.key not in facts.wrong]
        only = tuple(item.case for item in there) if facts.wrong else ()
        whole, full, comes = True, Load(facts.whole_set, len(there), only=only, whole=True), {item.case.title for item in there}
    if facts.export is not None:
        return Advice(_of_export(facts, nothing), export=facts.export, **told)
    anew = tuple(item for item in kept if item.key in facts.new | facts.unloaded)
    columns = [_of_source(facts, anew)] if facts.source else []
    columns.append(nothing)
    if facts.after_export:
        columns.append(Column(OTHER, None, nothing=AFTER_EXPORT))
    elif _unpaired(facts):
        taken_run, taken_out = _taken_out(facts.older)
        nearest = next((one for one in facts.older if one.asked is None), next(iter(facts.older), None))  # not the file the person is still asked about, where there is another
        column = Column(OTHER, full, unpaired=True, there=None if facts.lost else _there(facts.older), less=_less(facts), unheld=_unheld(facts, facts.unnamed - facts.unknown), unrecognised=_unheld(facts, facts.unknown), turned=facts.turned, turned_after=facts.turned_after, turned_cases=facts.turned_cases, new_only=facts.new_only, taken_out=taken_out, taken_run=taken_run)
        if nearest:
            column = column._replace(against=nearest.run_id, against_day=nearest.day, others=len(facts.older) > 1 or facts.lost)
        if facts.new_only and not doubles:  # none of the repeats is out yet: nothing is loaded, whatever lies in Zephyr
            return Advice((column,), question=facts.question, **told)
        columns.append(column)
    elif facts.source or facts.older or facts.unread or facts.lost or facts.back:
        sets, seen = _sets(facts), facts
        if facts.back:  # who loaded this very set without a case returned since loads the whole of it: the rest of the set makes way too
            own = tuple(item for item in facts.now if item.key not in facts.back and item.key not in facts.before)  # one taken out now was in that file: its reason says it
            sets, seen = (*sets, Earlier(facts.run_id, None, own)), facts._replace(standing=facts.standing | {item.key for item in own})
        columns.append(Column(OTHER, full, _priors(seen, sets, OTHER, comes, whole)))
    if facts.dropped or facts.back:
        columns.append(_of_same(facts))
    questioned = {item.case.title for earlier in _sets(facts) if earlier.asked is not None for item in earlier.cases}
    return Advice(tuple(_paired(_told_apart(column, questioned)) for column in columns), question=facts.question, **told)


def _unpaired(facts: Facts) -> bool:
    """Whether the run carried nothing of the earlier sets: which new case answers which earlier one is then not known, and no earlier case is given a fate."""
    return bool(facts.older or facts.lost) and not (facts.source or facts.unread)


def _taken_out(older: Sequence[Earlier]) -> tuple[str, tuple[Case, ...]]:
    """The earlier cases a person took out as wrong or not needed, by the newest set that holds their title — the record of a choice tells it, no pair is needed — and the run that was done in,
    "" where they are of several. Nothing of a file the person is still asked about."""
    seen: set[str] = set()
    found: list[tuple[str, Case]] = []
    for earlier in (one for one in older if one.asked is None):
        found += [(earlier.run_id, item.case) for item in earlier.cases if item.out and item.said not in (None, DOUBLE) and item.case.title not in seen]
        seen.update(item.case.title for item in earlier.cases)
    runs = {run_id for run_id, _case in found}
    return runs.pop() if len(runs) == 1 else "", tuple(case for _run_id, case in found)


def _less(facts: Facts) -> tuple[tuple[str, int], ...]:
    """What of an earlier set this run may not cover, by the facts of the runs — no case is paired for it. Where there is any, «replace the set» would leave a requirement with no case.
    A file in question and a run by sections: how much of that file the set of it covers is not told by the names, so it may be more."""
    narrower = facts.part or facts.outside or any(earlier.asked for earlier in facts.older) and any("#" in name for name in facts.documents)
    unheld, unknown = len(_unheld(facts, facts.unnamed - facts.unknown)), len(_unheld(facts, facts.unknown))
    rows = (("narrower", narrower, 0), ("excluded", facts.left_out, facts.left_out), ("refused", facts.partial or facts.refused, len(facts.refused)), ("unnamed", unheld, unheld),
            ("unknown", unknown, unknown), ("lost", facts.lost, 0))
    return tuple((name, count) for name, holds, count in rows if holds)


def _unheld(facts: Facts, among: frozenset[Requirement]) -> tuple[str, ...]:
    """The requirements of *among* — those this set does not name (``facts.unnamed``) — that a case of an earlier set checks, by their labels — the words of one that has no label.  A case taken out as wrong
    or not needed holds nothing, as its newest set tells; a repeat taken out leaves the older case in force."""
    seen: set[str] = set()
    found: set[Requirement] = set()
    for earlier in facts.older:  # the newest first
        for item in earlier.cases:
            if item.case.title in seen or item.out and item.said == DOUBLE:
                continue
            seen.add(item.case.title)
            if not item.out:
                found |= item.requirements & among
    return tuple(_said(label) for _path, label in sorted(found))


def _said(label: str) -> str:
    """A requirement in a line of the section: its number; of one the document gives none the first of its words — without the mark of a list item or of a heading of OpenSpec before
    them —, and no stop of theirs beside the stop of the line."""
    if " " not in label:
        return label
    words = item_words(label.split("\n")[0]).removeprefix("### Requirement: ").strip()
    words = words if len(words) <= 41 else f"{words[:41].rsplit(' ', 1)[0]}…"
    return f"«{words.rstrip(' .;:')}»"


def _more_left_out(here: LeftOut | None, then: Sequence[LeftOut | None]) -> int:
    """How many requirements this run (*here*) leaves out, where an earlier run (*then*) left out less or its plan does not read; else 0. Less — by the places in the documents where both
    runs recorded them, whatever a marking called the requirement; else by the number."""
    if not here or not here[0]:
        return 0
    count, places = here
    more = any(other is None or (not places <= other[1] if places is not None and other[1] is not None else other[0] < count) for other in then)
    return count if more else 0


def _there(sets: tuple[Earlier, ...]) -> int:
    """The cases of the earlier sets that some file held, each once by its key or title, the newest set's."""
    count, keys, titles = 0, set(), set()
    for earlier in sets:
        held = [item for item in earlier.cases if not item.out]
        count += sum(item.key not in keys and item.case.title not in titles for item in held)
        keys.update(item.key for item in held)
        titles.update(item.case.title for item in held)
    return count


def _told_apart(column: Column, questioned: set[str]) -> Column:
    """A title the file in question holds too may stand twice in Zephyr, one of the two of a document in force: such a case is read, not archived by the title."""
    if column.loaded not in (SOURCE, SAME):  # beside the whole file every earlier case makes way, and the file brings the title again
        return column
    return column._replace(cases=tuple(prior._replace(fate=CHECK, why=NAMESAKE, changed=(), by_link=(), new=()) if prior.fate == ARCHIVE and not prior.asked and prior.case.title in questioned else prior
                                       for prior in column.cases))


def _paired(column: Column) -> Column:
    """«Load the whole set» and «every earlier case to the archive» are one act: held on what came out, whatever row of the table decided.  Not of a case whose requirement the set
    does not name at all (NOT_NAMED): the set is not whole for it."""
    if not (column.load and column.load.whole):
        return column
    return column._replace(cases=tuple(prior if prior.fate in (ARCHIVE, OUTSIDE) or prior.why in (NOT_NAMED, NOT_KNOWN) else prior._replace(fate=ARCHIVE) for prior in column.cases))


def _of_export(facts: Facts, nothing: Column) -> tuple[Column, ...]:
    if facts.export and facts.export.stayed and not nothing.load.count:
        return (Column(NOTHING, None, nothing=ALL_STAY),)
    return nothing, Column(OTHER, None, nothing=EXPORT_USED)


def _sets(facts: Facts) -> tuple[Earlier, ...]:
    return (*((facts.source,) if facts.source else ()), *facts.older)


def _of_source(facts: Facts, anew: tuple[Held, ...]) -> Column:
    """The person loaded the run the cases came from: the file of the new cases.  Of an older set only the cases whose titles or requirements come with that file; of a set in question
    — a requirement of another document may wear the same number — the titles alone."""
    titles = {item.case.title for item in anew}
    of = frozenset().union(*(item.requirements for item in anew))
    source = facts.source
    sets = (source, *(earlier._replace(cases=tuple(item for item in earlier.cases if item.case.title in titles or earlier.asked is None and item.requirements & of)) for earlier in facts.older))
    chosen = facts.chosen or bool(facts.dropped or facts.before)
    if facts.new_file and anew:
        load = Load(facts.new_file, len(anew), True, chosen=chosen)
    else:
        load = Load(facts.whole, len(anew), only=tuple(item.case for item in anew), chosen=chosen) if anew else None
    held = {item.key for item in source.cases}
    return Column(SOURCE, load, _priors(facts, sets, SOURCE, titles), None if load else NOTHING_NEW, source.run_id, source.day,
                  tuple(item.case for item in facts.now if item.key in facts.back - facts.unloaded and item.key in held))


def _of_same(facts: Facts) -> Column:
    """The file of this run is loaded already, then its choice changed: nothing to load."""
    priors = tuple(Prior(item.case, facts.run_id, None, _BY_REASON.get(facts.dropped[item.key], ARCHIVE), DROPPED_HERE, facts.dropped[item.key]) for item in facts.now if item.key in facts.dropped)
    return Column(SAME, None, priors, OWN_FILE, restore=tuple(item.case for item in facts.now if item.key in facts.back))


WRONG = WHY[-1]  # «неверный»
_BY_REASON = {DOUBLE: STAYS, None: CHECK}  # any other reason: the case is wrong or not needed, to the archive


def _priors(facts: Facts, sets: tuple[Earlier, ...], column: str, comes: set[str], whole: bool = False) -> tuple[Prior, ...]:
    """Every case of *sets*, the newest first, once: a case a newer set holds under its key or title is the newer one's."""
    found: list[Prior] = []
    had = {earlier.run_id: earlier.cases for earlier in _sets(facts)}  # the column of the source takes of an older set only some
    keys: set[str] = set()
    titles: set[str] = set()
    earlier_titles = {item.case.title for earlier in _sets(facts) for item in earlier.cases}
    for earlier in sets:
        fresh = [item for item in earlier.cases if item.key not in keys and item.case.title not in titles]
        keys.update(item.key for item in earlier.cases)
        titles.update(item.case.title for item in earlier.cases)
        of_set = had.get(earlier.run_id, earlier.cases)
        for item in fresh:
            fate, why, new = _fate(facts, item, column, comes, of_set, whole, older=bool(facts.source) and earlier.run_id != facts.source.run_id)
            said = facts.dropped.get(item.key, item.said) if why == DROPPED_HERE else None
            if why == NEW_DROPPED and len(reasons := {facts.dropped.get(one.key) for one in new}) == 1:  # a double says the earlier one will do
                said = reasons.pop()
            if whole and item.key in facts.wrong:
                why, said = DROPPED_HERE, WRONG
            elif whole and item.out and item.key in facts.standing:  # taken out then, and the whole file brings that very case again
                why, said = DROPPED_BEFORE, item.said
            of, was, now, beside = item.requirements, 0, 0, None
            changed = of & facts.changed
            links = tuple(sorted({pair for name in of - changed for pair in facts.by_link.get(name, ())}))
            named = of  # the requirements its cases are counted and listed by
            if why == FEWER:
                named = changed = _fewer(facts, of, of_set, whole)
            elif why in (REWORDED, UNSURE):
                changed = of - facts.gone if why == REWORDED else of & facts.unsure
            if why in (REWORDED, FEWER, UNSURE):
                was = sum(1 for one in _replaced(facts, of_set) if one.requirements & named)
                now = len(_stands(facts, named, whole))
            fewer = _counts(facts, named, of_set, whole) if why == FEWER else ()
            if why in (NEW_DROPPED, NEW_REFUSED, REWRITTEN, REWORDED, FEWER, UNSURE) and (stand := _stands(facts, of, whole)):
                if fate == ARCHIVE:  # what stands in its place: not the one that took the place of another earlier case
                    touched = changed | {name for name in of if name in facts.by_link}
                    own = tuple(one for one in stand if one.case.title not in earlier_titles and one.key not in facts.mended and (not touched or one.requirements & touched))
                    stand = own or stand
                new, beside = stand, "new" if all(one.key in facts.new for one in stand) else "kept"
            elif why in (NEW_DROPPED, NEW_REFUSED):  # nothing stands there
                new = ()
            found.append(Prior(item.case, earlier.run_id, earlier.day, fate, why, said, tuple(one.case for one in new), tuple(_said(label) for _path, label in sorted(changed)), earlier.asked is not None, links, was, now, beside, fewer,
                               bare=why == NOT_NAMED and bool(changed) and not any(one.requirements & changed for one in facts.now)))
    return tuple(found)


def _fate(facts: Facts, item: Held, column: str, comes: set[str], had: Sequence[Held], whole: bool = False, older: bool = False) -> tuple[str, str, tuple[Held, ...]]:
    """``(fate, why, the cases of this set that tell it)`` of an earlier case: the rows of the table, the first that fits.  *had* — every case of its set, *older* — that set is
    older than the one the cases came from."""
    key, title, of = item.key, item.case.title, item.requirements
    if key in facts.before:
        return STAYS, DROPPED_BEFORE, ()
    if key in facts.standing:
        if key in facts.dropped:
            return _BY_REASON.get(facts.dropped[key], ARCHIVE), DROPPED_HERE, ()
        if column != SOURCE:
            return ARCHIVE, COMES_AGAIN, ()
        if key not in facts.new:  # written anew word for word, the file of the new cases brings it too: paired by its title below
            return STAYS, CARRIED, ()
    if key in facts.mended:
        put = tuple(one for one in facts.now if one.key == key)
        return (CHECK, NEW_DROPPED, put) if key in facts.dropped else (ARCHIVE, MENDED, put)
    if of and of <= facts.outside and not any(one.case.title == title and one.key in facts.new and one.key not in facts.dropped for one in facts.now):  # the file brings its namesake: left, it would stand twice
        if item.out:  # its own run took it out: a scope that leaves the requirement out does not put it back in force, the reason of the person decides
            return _BY_REASON.get(item.said, ARCHIVE), DROPPED_HERE, ()
        return OUTSIDE, OUT_OF_SCOPE, ()
    if column != SOURCE and not whole and not facts.source:
        return _of_requirement(facts, item, had)
    anew = [one for one in facts.now if one.key in facts.new]
    pair = tuple(one for one in anew if one.case.title == title)
    there = tuple(one for one in pair if one.key not in facts.dropped)
    if pair and not there:
        return CHECK, NEW_DROPPED, pair[:1]
    if there and facts.source:
        return ARCHIVE, SAME_TITLE, there[:1]
    if not there and (refused := tuple(one for one in facts.refused if one.case.title == title)):
        return CHECK, NEW_REFUSED, refused[:1]
    if not there and of & facts.unnamed:  # nothing of the file may stand for it
        return CHECK, _not_named(facts, of), ()
    if of and of <= facts.gone:
        return ARCHIVE, REQUIREMENT_GONE, ()
    if whole and title not in comes and _fewer(facts, of, had, whole):  # it goes with the rest, and the person is told of the requirement
        return ARCHIVE, _short(facts, of, _stands(facts, of, whole)), ()
    if not _stands(facts, of, whole):
        if older and of and not (whole or _differs(facts, of)):
            return STAYS, UNCHANGED, ()
        if rivals := tuple(one for one in anew if one.requirements & of):
            return CHECK, NEW_DROPPED, rivals
        if refused := tuple(one for one in facts.refused if one.requirements & of):
            return CHECK, NEW_REFUSED, refused
    if not facts.source and not facts.unread:
        return ARCHIVE, REPLACED, ()
    if column != SOURCE and title in comes:
        return ARCHIVE, COMES_AGAIN, ()
    return _by_requirement(facts, item, column, had, whole) or (ARCHIVE if whole else CHECK, NOT_CARRIED, ())


def _not_named(facts: Facts, of: frozenset[Requirement]) -> str:
    """What is said of a case one of whose requirements this set does not name: absent from it is told only of what the document proves to hold."""
    return NOT_KNOWN if of & facts.unnamed <= facts.unknown else NOT_NAMED


def _differs(facts: Facts, of: frozenset[Requirement]) -> bool:
    """Whether a requirement of *of* changed, may have, or refers to a changed one."""
    return bool(of & (facts.changed | facts.unsure)) or any(name in facts.by_link for name in of)


def _stands(facts: Facts, of: frozenset[Requirement], whole: bool = False) -> tuple[Held, ...]:
    """The cases of this set by these requirements that the file holds: the whole set holds also what was taken out before, but for what was wrong."""
    out = facts.wrong if whole else set(facts.dropped) | facts.before
    return tuple(one for one in facts.now if one.requirements & of and one.key not in out)


def _replaced(facts: Facts, had: Sequence[Held]) -> tuple[Held, ...]:
    """The cases of an earlier set a case of this one has to stand for: what a person took out needs none."""
    return tuple(one for one in had if not one.out and one.key not in facts.before)


def _fewer(facts: Facts, of: frozenset[Requirement], had: Sequence[Held], whole: bool = False) -> frozenset[Requirement]:
    """The requirements of *of* that the file holds fewer cases of than the earlier set had: the one count of every row of the section."""
    was, now = _replaced(facts, had), _stands(facts, of, whole)
    counted = of - facts.gone
    if whole:  # of a requirement this run does not record at all the whole set holds nothing and owes nothing
        counted = frozenset(name for name in counted if name in facts.named or any(name in one.requirements for one in now))
    return frozenset(name for name in counted if sum(name in one.requirements for one in now) < sum(name in one.requirements for one in was))


def _counts(facts: Facts, named: frozenset[Requirement], had: Sequence[Held], whole: bool) -> tuple[tuple[str, int, tuple[Case, ...]], ...]:
    """``(requirement, cases it had, cases the file holds by it)`` of each of *named*: what the line of fewer cases tells."""
    was = _replaced(facts, had)
    return tuple((name[1], sum(name in one.requirements for one in was), tuple(one.case for one in _stands(facts, frozenset({name}), whole))) for name in sorted(named))


def _short(facts: Facts, of: frozenset[Requirement], stand: Sequence[Held]) -> str:
    """What tells of a case of a requirement with fewer cases in the file: by what is known of that requirement."""
    if not stand and _differs(facts, of):
        return NOT_CARRIED
    return REWRITTEN if of & facts.changed or any(name in facts.by_link for name in of) else UNSURE if of & facts.unsure else FEWER


def _by_requirement(facts: Facts, item: Held, column: str, had: Sequence[Held], whole: bool = False) -> tuple[str, str, tuple[Held, ...]] | None:
    """The one calculation of the place of an earlier case that no title pairs: the cases the file holds by its requirements against those its set had by them (*had* — all of the set).
    None where the file holds none by them.  A title only says which case took its place."""
    of = item.requirements
    stand = _stands(facts, of)
    if not stand:
        return None
    changed = of & facts.changed or any(name in facts.by_link for name in of)
    unsure = of & facts.unsure
    if not whole:  # beside the whole set nothing is taken out or refused, and the count is made before this
        if taken := tuple(one for one in facts.now if one.key in facts.dropped and one.requirements & of):
            return CHECK, NEW_DROPPED, taken
        if refused := tuple(one for one in facts.refused if one.requirements & of):
            return CHECK, NEW_REFUSED, refused
        if fewer := _fewer(facts, of, had):
            kind = _short(facts, of, stand)
            holds = all(any(name in one.requirements for one in stand) for name in fewer)  # a requirement with none: nothing stands for what the case checked of it
            return ARCHIVE if kind == FEWER and holds and not facts.partial else CHECK, kind, stand  # in part: the review may have refused a case of this very requirement
    if column == SOURCE and (changed or unsure):  # only the new ones are loaded: what stays beside them the person reads
        return CHECK, REWRITTEN if changed else UNSURE, stand
    if changed or unsure or not any(one.key in facts.new for one in stand):
        return ARCHIVE, REWRITTEN, stand
    return ARCHIVE, REWORDED, stand


def _of_requirement(facts: Facts, item: Held, had: Sequence[Held]) -> tuple[str, str, tuple[Held, ...]]:
    """From which run the cases came is not known and the file is not the whole set: an earlier case stays with no word only where the file holds nothing of its requirement and that did not change."""
    of, title = item.requirements, item.case.title
    if of and of <= facts.gone:
        return ARCHIVE, REQUIREMENT_GONE, ()
    anew = [one for one in facts.now if one.key in facts.new]
    pair = tuple(one for one in anew if one.case.title == title)
    if there := tuple(one for one in pair if one.key not in facts.dropped and one.key not in facts.before):  # the file brings its namesake, changed or not: left there, it would stand twice
        return ARCHIVE, SAME_TITLE, there[:1]
    if of & facts.unnamed:
        return CHECK, _not_named(facts, of), ()
    if found := _by_requirement(facts, item, OTHER, had):
        return found
    if not _differs(facts, of):
        return STAYS, UNCHANGED, ()
    if pair:
        return CHECK, NEW_DROPPED, pair[:1]
    if refused := tuple(one for one in facts.refused if one.case.title == title):
        return CHECK, NEW_REFUSED, refused[:1]
    if rivals := tuple(one for one in anew if one.requirements & of):
        return CHECK, NEW_DROPPED, rivals
    if refused := tuple(one for one in facts.refused if one.requirements & of):
        return CHECK, NEW_REFUSED, refused
    return CHECK, NOT_CARRIED, ()


# ---- the facts of a run, gathered --------------------------------------------------------------------------------------------------------------


def advice(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any] | None, document: Mapping[str, Any], acceptance: Mapping[str, Any] | None, zephyr: Mapping[str, Any]) -> Advice:
    """The advice of the accepted set *document* of a run.  *zephyr* — ``zephyr_file`` of it, *state* — its journal where the caller holds it.  Nothing where the file of the set or of the
    choice is not the one the package made."""
    if (zephyr.get("choice") or {}).get("state") == "broken" or zephyr.get("broken"):
        return Advice(())
    return of_facts(facts_of_run(Path(project), Path(root), attempt_id, state if state is not None else derive_state(root), document, acceptance or {}, zephyr))


def facts_of_run(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any], document: Mapping[str, Any], acceptance: Mapping[str, Any], zephyr: Mapping[str, Any]) -> Facts:
    """The facts of :func:`of_facts`, each from the place that holds it; the journal of an earlier run is read once, and only of a run whose cases may be named."""
    whole, new_file = files_to_load(zephyr)
    ours, documents = _keys(document), run_documents(project, root)
    numbers = _numbers(root, attempt_id, document, whole=acceptance.get("outcome") != "PARTIAL")
    told: dict[str, Any] = {"now": _held(document, numbers, {case["case_id"]: case["case_id"] for case in document["test_cases"]}, ours), "whole": whole or "", "new_file": new_file,
                            "run_id": root.name, "documents": tuple(documents), "chosen": (zephyr.get("choice") or {}).get("state") == "applied",
                            "partial": acceptance.get("outcome") == "PARTIAL" and not acceptance.get("restored")}
    if by_export(project, root):
        keyless = not (zephyr.get("stayed") or any(case["management"]["external_keys"].get("zephyr_scale") for case in document["test_cases"]) or any(row["key"] for row in acceptance.get("restored") or []))
        return Facts(**told, export=Export(keyless, cases_without_key(document, acceptance), zephyr.get("stayed") or 0), in_file=zephyr.get("in_file") if zephyr.get("stayed") else None)
    dropped, before, back = choice_ids(project, root, state)
    if told["chosen"]:
        told["unloaded"] = frozenset((read_record(project, root)[0] or {}).get("unloaded") or ())
    told["wrong"] = frozenset(key for key, why in before.items() if why == WRONG)
    told["whole_set"] = _whole_set(project, root, document, zephyr) if before else None
    states: dict[str, Any] = {}
    unread = False
    try:
        carried = carried_from(root, attempt_id, state)
        direct = carried[0] if carried else whole_set_source(root, attempt_id, state)
        loaded = direct and loaded_from(project, direct, states)
    except (KeyError, OSError, TypeError, ValueError):  # from which run the cases came is not known: the column of another run is right for any
        carried, direct, loaded, unread = None, None, None, True
    same = [found for found in earlier_sets(project, root) if found.run_id not in (loaded, direct)]
    renamed = {found.run_id: (found, names) for found, names in renamed_sets(project, root, document) if found.run_id not in (loaded, direct)}
    newest = {run.name: at for at, run in enumerate(earlier_runs(project, root))} if same or renamed else {}
    older = sorted([*(found for found in same if not found.by_export), *(found for found, _names in renamed.values() if not found.by_export)], key=lambda found: newest.get(found.run_id, len(newest)))
    old_files = _old_files(project, str(loaded), documents) if loaded else []
    files = sorted({*old_files, *(name for _found, names in renamed.values() for name in names)})
    now = {case["case_id"]: case_digest(case) for case in document["test_cases"]}
    mended = {case_id for case_id, digest in (carried[1] if carried else {}).items() if case_id in now and now[case_id] != digest}
    part = bool(loaded) and _accepted_in_part(project, str(loaded), states)  # before the sets are read: they take the journal this has derived
    sets, apart = _Sets(), {OLD_FILE: old_files, RENAMED: list(renamed)}
    for run_id in [*([str(loaded)] if loaded else []), *(found.run_id for found in older)]:
        asked = OLD_FILE if run_id == loaded and old_files else RENAMED if run_id in apart[RENAMED] else None
        sets.read(project, run_id, states, now, mended if run_id in (loaded, direct) else set(), ours, documents, asked, run_id in (loaded, direct))
    source = next((one for one in sets.found if one.run_id == loaded), None)
    removed, aside, edited = _receipt_of(project, root, attempt_id, state, carried, direct, document)
    if source and direct and direct != loaded and aside:  # what a run between took out of a requirement the scope leaves out now: no choice of this run carries it
        rows = (read_record(project, project / ".pilot-runs" / str(direct))[0] or {}).get("dropped") or ()
        taken = {row["case_id"]: row.get("why") for row in rows}
        theirs = {item.key: item.key.rpartition(":")[2] for item in source.cases if item.requirements and item.requirements <= aside}  # not in this set: their key carries the run
        source = source._replace(cases=tuple(item._replace(out=True, said=taken[theirs[item.key]]) if theirs.get(item.key) in taken else item for item in source.cases))
    anew = new_case_ids(document, set(carried[1].items())) if carried else [] if direct else list(now)
    why = None if carried or direct or unread or not (same or renamed) else not_carried_said(project, root, {found.run_id for found in older})
    refused_by_text = _refused(document, acceptance)
    if not (carried or direct or unread) and sets.found:
        told["turned_after"], told["turned"], told["turned_cases"] = _turned_of(project, root, attempt_id, state, sets.found, states)
        told["new_only"] = _against(root, attempt_id, sets.found)
        told["left_out"] = _more_left_out(_left_out(root, attempt_id, state), [_left_out(project / ".pilot-runs" / one.run_id, None, states.get(one.run_id)) for one in sets.found])
    told["partial"] = told["partial"] or part  # what the review left out of that set is not in this one either
    from tools.requirement_lines import held_by_place, run_documents as read_documents, still_written  # asked only where a requirement is named no more or otherwise

    texts = read_documents(root, attempt_id, state) if sets.unwritten or sets.differing or edited else {}
    found = still_written(root, attempt_id, state, sets.unwritten, document["source_requirements"], texts)
    placed: set[Requirement] = set()  # what may still be in the document by its number or its place: not told gone, not paired with what stands there
    if sought := {**sets.unwritten, **{old: old[1] for old in edited}}:
        placed = held_by_place(sought, sets.orders, [(ours[row["source_requirement_id"]][0], row) for row in document["source_requirements"]], texts, run_views(root),
                               {row["path"]: {item["at"] for item in row.get("own", ())} for row in (recorded_blocks(root, attempt_id) or {}).get("documents") or ()})
    unnamed = (set(sets.unwritten) if found is None else found | placed & set(sets.unwritten)) - aside  # where a document does not read none of them is proved gone
    unknown = unnamed - (found or set())  # nothing in the document proves them
    worded = unnamed if found is None else still_written(root, attempt_id, state, {key: sets.unwritten[key] for key in unnamed}, document["source_requirements"], texts, by_number=False) or set()
    lines_gone = _rewritten(project, root, attempt_id, sets.found, states, texts, unnamed - worded)  # held not by its words: told changed only where its lines are others
    states_of = _states_of(sets.differing, dict(ours.values()), None if not texts or None in texts.values() else texts, states)
    edited = {old: new for old, new in edited.items() if old not in unnamed | placed}  # it may still be in the document: what stands in its place is not known
    changed = {edited.get(name, name) for name in (sets.changed | states_of[CHANGED]) - (unnamed - lines_gone)}
    source = source and _moved(source, edited)
    unsure = states_of[UNSURE] - changed
    return Facts(**told, unnamed=frozenset(unnamed), unknown=frozenset(unknown), new=frozenset(anew), source=source, older=tuple(_moved(one, edited) for one in sets.found if one.run_id != loaded), standing=frozenset(sets.standing), mended=frozenset(mended),
                 dropped=dropped, before=frozenset(before), back=frozenset(back), refused=refused_by_text, named=frozenset(key for key, _text in ours.values()), gone=frozenset(removed - unnamed),
                 lost=sets.lost, changed=frozenset(changed), unsure=frozenset(unsure), reworded=frozenset(states_of[REWORDED] - changed - unsure), by_link=_links(ours, changed), part=sets.more, outside=frozenset((sets.outside - sets.inside) | aside), unread=unread or bool(loaded) and source is None,
                 after_export=any(found.by_export for found in (*same, *(found for found, _names in renamed.values()))),
                 question=Question(OLD_FILE if old_files else RENAMED, tuple(files)) if files else None, not_carried=NotCarried(*why) if why else None)


class _Sets:
    """The sets of the earlier runs, read one by one, and what their requirements tell beside this one."""

    def __init__(self) -> None:
        self.found: list[Earlier] = []
        self.standing: set[str] = set()
        self.changed: set[Requirement] = set()  # named by a set of the same document and by this run no more
        self.differing: list[tuple[Path, list[Mapping[str, Any]], dict[Requirement, tuple[str, str]]]] = []  # of a set: its run, its records, {requirement: (its id there, its former words)}
        self.unwritten: dict[Requirement, str] = {}  # the text of each requirement of a set that no record of this run holds
        self.outside: set[Requirement] = set()
        self.orders: list[list[tuple[str, Requirement]]] = []  # of each set: (the file then, requirement) in the order of its document
        self.inside: set[Requirement] = set()  # held by a set of the same documents: it is not outside
        self.more = False  # some set covers more than this run
        self.lost = False  # some set does not read

    def read(self, project: Path, run_id: str, states: dict[str, Any], now: Mapping[str, str], mended: Collection[str], ours: Mapping[str, tuple[Requirement, str]],
             documents: Sequence[str], asked: str | None, source: bool = False) -> None:
        document = published_document(project, run_id)
        if document is None:
            self.lost = True
            return
        run = project / ".pilot-runs" / run_id
        try:
            keys = _keys(document)
            here = {key: text for key, text in ours.values()}
            names = sorted(requested_documents(project, run))
            moved = source and not asked and not any(documents_overlap(project, mine, name) for mine in documents for name in names)  # the file the cases came by was renamed
            if asked or moved:  # another file name: the same requirement is told by its number or text
                by_label = {key[1]: key for key in here}
                keys = {name: (by_label.get(key[1], key), text) for name, (key, text) in keys.items()}
            theirs = {key: text for key, text in keys.values()}
            marked = [(mark_place(next(iter(row["provenance"]), "")), name) for row in document["source_requirements"] if (name := row["source_requirement_id"]) in keys]
            self.orders.append([(path, keys[name][0]) for (path, _line), name in sorted(marked, key=lambda row: (row[0][0], row[0][1] or 0))])
            covered = asked or moved or all(any(mine == name or "#" not in mine and documents_overlap(project, mine, name) for mine in documents) for name in names)
            case_keys = {}
            for case in document["test_cases"]:
                same = now.get(case["case_id"]) == case_digest(case)
                case_keys[case["case_id"]] = case["case_id"] if same or case["case_id"] in mended else f"{run_id}:{case['case_id']}"
                self.standing.update([case["case_id"]] if same else [])
            attempt = states.get(run_id) or _state_read(run)
            if attempt is not None:
                states[run_id] = attempt
            record = read_record(project, run)[0]
            taken = {row["case_id"]: row.get("why") for row in (record or {}).get("dropped") or ()}
            held = _held(document, _numbers(run, None, document, attempt), case_keys, keys, taken)
        except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError):  # the files of earlier sets are the person's to spoil: a set is lost, the answer is not
            self.lost = True
            return
        if differ := {key: (name, text) for name, (key, text) in keys.items() if key in here and not same_words(here[key], text)}:
            self.differing.append((run, document["source_requirements"], differ))
        if covered:
            self.inside.update(theirs)
            self.unwritten.update((key, text) for key, text in theirs.items() if key not in here)  # of another part of the document they are outside, not missed
            if not asked and (sorted(documents) == names or moved and len(names) == len(documents) == 1):
                self.changed.update(key for key in theirs if key not in here)
        else:
            self.more = True
            self.outside.update(key for key in theirs if key not in here)
        self.found.append(Earlier(run_id, ended_on(project, run), held, asked))


def _state_read(run: Path) -> Mapping[str, Any] | None:
    """The journal of an earlier run; None where it does not read — its cases then have no numbers."""
    from tools.model_records import as_recorded  # its documents may have changed since

    try:
        with as_recorded(run):
            return derive_state(run)
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return None


def _left_out(run: Path, attempt_id: str | None, state: Mapping[str, Any] | None) -> LeftOut | None:
    """``(how many requirements the published plan of a run leaves out of its scope — by the person and by the code, their places in the documents or None where not all are recorded)``;
    None where the plan does not read. Without *attempt_id* the last one."""
    from tools.model_records import as_recorded  # its documents may have changed since
    from tools.scope_pause import plan_of  # the scope is above this module: up the layers only inside a function

    try:
        with as_recorded(run):
            attempt = attempt_id or str(state["attempts"][-1]["attempt_id"])
            plan = plan_of(run, attempt, state)
            if not plan:
                return None
            names = [row["source_requirement_id"] for row in plan.get("out_of_scope") or ()]
            held = {row["source_requirement_id"]: row["blocks"] for row in (recorded_blocks(run, attempt) or {}).get("requirements") or ()} if names else {}
            places = frozenset((block["path"], block["digest"]) for name in names for block in held.get(name) or ())
            return len(names), places if all(held.get(name) for name in names) else None
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError):
        return None


CHANGED = "changed"  # of ``_state_of``: the words of the requirement in the document are other now


def _state_of(former: str, now: str, stands: bool | None, untouched: bool, verbatim: bool) -> str | None:
    """Whether a requirement changed or is only written otherwise (REWORDED), by its former and present records: *stands* — the former words stand in a document of this run (None: one does
    not read), *untouched* — the file of the former run is as it was, *verbatim* — the former words were the document's own.  None where the two records say the same; UNSURE where the
    package does not know — also where the former words stand and the present record says more than they do."""
    if same_words(former, now):
        return None
    if untouched or stands and not holds_words(now, former):
        return REWORDED
    return CHANGED if verbatim and stands is False else UNSURE


def _states_of(differing: Sequence[tuple[Path, list[Mapping[str, Any]], Mapping[Requirement, tuple[str, str]]]], ours: Mapping[Requirement, str],
               documents: Mapping[str, bytes] | None, states: Mapping[str, Any]) -> dict[str, set[Requirement]]:
    """``{CHANGED, REWORDED, UNSURE → the requirements}`` whose records differ from those of an earlier set (``_state_of``); what was recorded of its documents is its run's own."""
    found: dict[str, set[Requirement]] = {CHANGED: set(), REWORDED: set(), UNSURE: set()}
    for run, rows, differ in differing:
        attempts = (states.get(run.name) or {}).get("attempts") or ()
        held = recorded_blocks(run, str(attempts[-1]["attempt_id"])) if attempts else None
        verbatim = {row["source_requirement_id"] for row in (held or {}).get("requirements") or () if row.get("verbatim")}
        untouched = documents is not None and held is not None and _untouched(run, rows, held, documents)
        for key, (name, former) in differ.items():
            state = _state_of(former, ours[key], None if documents is None else stands_in(former, documents), untouched, name in verbatim)
            if state:
                found[state].add(key)
    return found


def _untouched(run: Path, rows: Sequence[Mapping[str, Any]], held: Mapping[str, Any], documents: Mapping[str, bytes]) -> bool:
    """Whether the documents of the run *run* are as it read them: its requirements stand in the same places of the files of now, and the lines outside them are the same."""
    try:
        paths = [row["path"] for row in held["documents"]]
        mine = requirement_blocks(rows, {path: documents[path] for path in paths}, run_views(run))
        return (bool(paths) and [(row["path"], row["rest"]) for row in mine["documents"]] == [(row["path"], row["rest"]) for row in held["documents"]]
                and [(row["source_requirement_id"], row["blocks"]) for row in mine["requirements"]] == [(row["source_requirement_id"], row["blocks"]) for row in held["requirements"]])
    except (KeyError, OSError, TypeError, ValueError):
        return False


def _turned(rows: Sequence[Mapping[str, Any]], held: Mapping[str, Any], documents: Mapping[str, bytes], views: Mapping[str, str], here: Mapping[str, Any]) -> list[str]:
    """The requirements of an earlier set — its *rows*, what its run recorded of their places (*held*) — whose lines the documents of now no longer hold: neither where they stand now (a record
    that stands word for word on one line is followed there, the others are read on their former lines) nor among the places the marking of this run cites (*here*).  A block is its requirement's
    line and the lines under it; what the marking calls a requirement plays no part; of a file that is not read nothing is said."""
    pages, moved = {path: document_lines(data) for path, data in documents.items()}, []
    for row in rows:
        marks = [mark_place(mark, views)[0] for mark in row["provenance"]]
        if marks and all(path in pages for path in marks):
            found = [at for at in range(1, len(pages[marks[0]]) + 1) if recorded_from_line(row["text"], pages[marks[0]], at)] if len(marks) == 1 else []
            once = found and found[-1] - found[0] == len(found) - 1  # one place: the words are read from the heading or the blank line over them too
            moved.append({**row, "provenance": [f"{marks[0]}:{found[-1]}"]} if once else row)
    now: list[Mapping[str, Any]] = []
    with suppress(KeyError, OSError, TypeError, ValueError):
        now = requirement_blocks(moved, documents, views)["requirements"]
    places = {(block["path"], block["digest"]) for row in (*now, *here["requirements"]) for block in row["blocks"]} | _standing(documents, views)
    then = {row["source_requirement_id"]: row for row in held["requirements"]}
    turned = []
    for row in rows:
        blocks = {(block["path"], block["digest"]) for block in (then.get(row["source_requirement_id"]) or {}).get("blocks") or ()}
        if blocks and not blocks <= places and all(path in documents for path, _digest in blocks):
            turned.append(row["source_requirement_id"])
    return turned


def _standing(documents: Mapping[str, bytes], views: Mapping[str, str]) -> set[tuple[str, str]]:
    """The blocks of the documents of now by their own marks of a list, a numbering, a table and a paragraph: each with what is deeper than it, whatever is written before or after it."""
    found: set[tuple[str, str]] = set()
    for path, data in documents.items():
        starts, blank = {}, True
        for at, line in enumerate(document_lines(data), 1):
            text = line.lstrip()
            word = text.split(" ", 1)[0]
            if text and (blank or text.startswith(("- ", "* ", "+ ", "|")) or any(sign.isdigit() for sign in word) and (word.endswith((".", ")", ":")) or "-" in word)):
                starts[at] = len(line) - len(text)
            blank = not text or text.startswith("#")
        for indent in set(starts.values()):
            rows = [{"source_requirement_id": str(at), "text": "", "provenance": [f"{path}:{at}"]} for at, own in starts.items() if own <= indent]
            with suppress(KeyError, OSError, TypeError, ValueError):
                found.update((block["path"], block["digest"]) for row in requirement_blocks(rows, documents, views)["requirements"]
                             if starts[int(row["source_requirement_id"])] == indent for block in row["blocks"])
    return found


def _turned_of(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any], found: Sequence[Earlier], states: Mapping[str, Any]) -> tuple[str, tuple[str, ...], tuple[Case, ...]]:
    """The labels of the requirements the cases of the sets *found* check that stand otherwise now (``_turned``) and those cases, once a title, after the oldest run of the sets they are
    of; nothing of a set whose documents nobody edited, and nothing at all where the documents stand as the latest of those runs read them: the edit was told by that run."""
    from tools.requirement_lines import run_documents as read_documents  # not the run_documents of load_advice: the texts a run read

    documents = {path: data for path, data in read_documents(root, attempt_id, state).items() if data is not None}
    here, labels = recorded_blocks(root, attempt_id) or {"requirements": []}, []
    ids = {one.run_id for one in found}
    order = [path.name for path in earlier_runs(project, root) if path.name in ids]  # the newest first
    newest, after, cases = next(iter(order), None), [], {}
    for one in sorted(found, key=lambda one: one.run_id != newest):
        run = project / ".pilot-runs" / one.run_id
        attempts = (states.get(one.run_id) or {}).get("attempts") or ()
        held = recorded_blocks(run, str(attempts[-1]["attempt_id"])) if attempts else None
        published = published_document(project, one.run_id)
        if held is None or published is None:
            continue
        if _untouched(run, published["source_requirements"], held, documents):
            if one.run_id == newest:
                return "", (), ()
            continue
        wanted = {key for case in one.cases if not case.out for key in case.requirements}
        named = {row["source_requirement_id"]: label for key, label, row in named_requirements(published) if key in wanted}
        turned = _turned(published["source_requirements"], held, documents, run_views(run), here)
        of = [named[item] for item in turned if item in named]
        theirs = {key for key, _label, row in named_requirements(published) if row["source_requirement_id"] in turned}
        for case in one.cases:
            if not case.out and case.requirements & theirs:
                cases.setdefault(case.case.title, case.case)
        labels, after = labels + of, after + ([one.run_id] if of else [])
    return max(after, key=lambda run_id: order.index(run_id) if run_id in order else len(order), default=""), tuple(dict.fromkeys(labels)), tuple(cases.values())


def _rewritten(project: Path, root: Path, attempt_id: str, found: Sequence[Earlier], states: Mapping[str, Any], documents: Mapping[str, bytes], keys: set[Requirement]) -> set[Requirement]:
    """Those of *keys* — requirements of the sets *found* held not by their words — whose lines the documents of now no longer hold (``_turned``): a record in
    other words than its line says nothing about an edit."""
    if not keys:
        return set()
    here, turned = recorded_blocks(root, attempt_id) or {"requirements": []}, set()
    for one in found:
        run = project / ".pilot-runs" / one.run_id
        attempts = (states.get(one.run_id) or {}).get("attempts") or ()
        held = recorded_blocks(run, str(attempts[-1]["attempt_id"])) if attempts else None
        published = published_document(project, one.run_id)
        if held is not None and published is not None:
            ids = set(_turned(published["source_requirements"], held, documents, run_views(run), here))
            turned |= {key for key, _label, row in named_requirements(published) if row["source_requirement_id"] in ids}
    return turned & keys


def _against(root: Path, attempt_id: str, found: Sequence[Earlier]) -> bool:
    """Whether the run was made against the cases of an earlier set (``scan --reference``): most titles of the reference are titles of cases of those sets."""
    titles = {case["title"] for case in (read_reference_cases(root, attempt_id) or {}).get("cases") or ()}
    return len(titles & {item.case.title for earlier in found for item in earlier.cases}) * 2 > len(titles)


def _keys(document: Mapping[str, Any]) -> dict[str, tuple[Requirement, str]]:
    """``{source requirement id → (its name between runs, its text)}`` of a set."""
    return {row["source_requirement_id"]: (key, row["text"]) for key, _label, row in named_requirements(document)}


def _held(document: Mapping[str, Any], numbers: Mapping[str, int], case_keys: Mapping[str, str], requirements: Mapping[str, tuple[Requirement, str]],
          taken: Mapping[str, str | None] = MappingProxyType({})) -> tuple[Held, ...]:
    checked: dict[str, set[Requirement]] = {}
    for mapping in document.get("source_to_canonical_mappings") or ():
        if found := requirements.get(mapping["source_requirement_id"]):
            names = set(mapping["canonical_requirement_ids"])
            for case in document["test_cases"]:
                if names.intersection(case["requirement_ids"]):
                    checked.setdefault(case["case_id"], set()).add(found[0])
    return tuple(Held(case_keys[case["case_id"]], Case(f"ТК-{numbers[case['case_id']]}" if case["case_id"] in numbers else "", _title(case["title"])), frozenset(checked.get(case["case_id"], ())),
                      case["case_id"] in taken, taken.get(case["case_id"]))
                 for case in sorted(document["test_cases"], key=lambda case: numbers.get(case["case_id"], 0)))


def _whole_set(project: Path, root: Path, document: Mapping[str, Any], zephyr: Mapping[str, Any]) -> str | None:
    """The file of the whole set, from the project, beside the files of a choice; None where it is not there — by a template of Zephyr it is the file built of it, and that may never be built."""
    from tools.orchestrate_test_case_revision import published_dir  # the review is above this module: up the layers only inside a function

    name = f"{document['document_id']}.r{document['revision']}.zephyr-scale.csv"
    path = published_dir(root) / (import_name(name) if zephyr.get("state") == "built" else name)
    return path.relative_to(project.resolve()).as_posix() if path.is_file() and path.resolve().is_relative_to(project.resolve()) else None


def _links(ours: Mapping[str, tuple[Requirement, str]], changed: Collection[Requirement]) -> dict[Requirement, tuple[tuple[str, str], ...]]:
    """``{requirement whose own text stands → (its number, the number of a changed one it names), …}``, along the chain: A04 that says «по правилам A01»."""
    texts = {key: text for key, text in ours.values() if key not in changed}
    numbers = {key: key[1] for key, _text in ours.values() if not key[1].startswith(("строка ", "—")) and len(key[1].split()) == 1}
    found: dict[Requirement, list[tuple[str, str]]] = {}
    for cited in sorted({key[1] for key in changed if " " not in key[1]}):
        for key in naming_along(texts, numbers, numbers, {cited}):
            found.setdefault(key, []).append((key[1], cited))
    return {key: tuple(pairs) for key, pairs in found.items()}


def _title(text: object) -> str:
    """The title of a case in one line with no mark that hides in it, and whole: cases are paired by it and the person searches Zephyr by it; a printer cuts it."""
    return shown(text, len(str(text)) + 1)


def _numbers(run: Path, attempt_id: str | None, document: Mapping[str, Any], state: Mapping[str, Any] | None = None, whole: bool = False) -> dict[str, int]:
    """The numbers «ТК-n» a run shows for its set; none where its journal does not read.  *whole* — the review accepted the set whole: a case is numbered by its place, no journal tells it."""
    from tools.model_records import as_recorded  # its documents may have changed since
    from tools.case_projections import section_labels  # the module of the files is loaded where a number is asked for
    from tools.orchestrate_test_case_revision import run_shown, shown_numbers  # the review is above this module: up the layers only inside a function

    try:
        with as_recorded(run):
            attempt_id = attempt_id or str((state or derive_state(run))["attempts"][-1]["attempt_id"])
            return section_labels(document, run_shown(run, attempt_id, document)) if whole else shown_numbers(run, attempt_id, document)
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return {}


def _accepted_in_part(project: Path, run_id: str, states: dict[str, Any]) -> bool:
    """Whether the review of the run sent cases back and its set is no longer the one it read: not every case may be in it (also where they all came back after a rework, or
    by the word of the person — then the set is only taken for a part).  Findings on the control cases alone leave revision 1.  True where the journal does not tell.
    Into *states* goes the journal, for the reader of the set."""
    from tools.accepted_set import read_effective_canonical_with_state  # the journal, taken where it is read
    from tools.model_records import as_recorded  # its documents may have changed since
    from tools.review_canaries import recorded_answer  # the answer of the review, the same

    run = project / ".pilot-runs" / run_id
    try:
        with as_recorded(run):
            state = states.get(run_id) or derive_state(run)
            states[run_id] = state
            attempt_id = str(state["attempts"][-1]["attempt_id"])
            report = ((recorded_answer(run, attempt_id, state) or {}).get("artifacts") or {}).get("validation_report") or {}
            if report.get("verdict") != "ТРЕБУЕТ ДОРАБОТКИ":
                return False
            return read_effective_canonical_with_state(project.resolve(), run.resolve(), state, attempt_id)["document"]["revision"] > 1
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError):
        return True


def _old_files(project: Path, run_id: str, documents: Sequence[str]) -> list[str]:
    """The files the set of *run_id* was made by that are no part of this run and still lie in the project: that document may be in force beside the new one."""
    ours, found = [name.partition("#")[0] for name in documents], set()
    try:
        for name in requested_documents(project, project / ".pilot-runs" / run_id):
            path = name.partition("#")[0]
            if not any(documents_overlap(project, mine, path) for mine in ours) and input_file(path, project, base=project).is_file():
                found.add(path)
    except (AttributeError, OSError, TypeError, ValueError):
        return []
    return sorted(found)


def _moved(earlier: Earlier, edited: Mapping[Requirement, Requirement]) -> Earlier:
    """*earlier* with its cases on the requirements of this set where one of theirs was edited: the case of it is told by what stands by that one now."""
    return earlier._replace(cases=tuple(item._replace(requirements=frozenset(edited.get(name, name) for name in item.requirements)) for item in earlier.cases))


def _receipt_of(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any], carried: tuple[str, Mapping[str, str]] | None, direct: str | None,
                document: Mapping[str, Any]) -> tuple[set[Requirement], set[Requirement], dict[Requirement, Requirement]]:
    """``(removed from the document, left out by the scope of this run, edited → what stands in its place)``: what the receipt of the carry knows of the requirements, by the
    names of the earlier set."""
    from tools.model_records import generator_input  # read with the carry only

    if not carried or not direct:
        return set(), set(), {}
    try:
        recorded = recorded_carry(root, attempt_id, state, generator_input(project_of(root), root, state, attempt_id, "plan")["digest"])
        before = published_document(project, direct) or {"source_requirements": []}
        theirs = _keys(before)
        removed, aside = ({theirs[row["id"]][0] for row in (recorded or {}).get(kind) or () if row["id"] in theirs} for kind in ("removed", "outside"))
        return removed, aside, {old: new for old, new in _edited(before, document, recorded or {}).items() if old not in removed | aside}
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return set(), set(), {}


def _edited(before: Mapping[str, Any], now: Mapping[str, Any], recorded: Mapping[str, Any]) -> dict[Requirement, Requirement]:
    """``{an edited requirement of the earlier set → the one of this set that stands where it stood}``, of the requirements the document gives no number: their names are their
    words, and an edited one shares none with the one it was.  One for one between the requirements that stay (``stood_in_place``): where one is gone or two stand for one, none."""
    old, new = (sorted(named_requirements(document), key=lambda row: [(path, line or 0) for path, line in map(mark_place, row[2]["provenance"][:1])]) for document in (before, now))
    here = {key: row["source_requirement_id"] for key, _label, row in new}
    stay = {row["source_requirement_id"]: here[key] for key, _label, row in old if key in here}
    for entry in recorded.get("batches") or ():
        stay.update((row["carried_from"], row["source_requirement_id"]) for row in entry["requirements"])
    places, unsure = stood_in_place([row["source_requirement_id"] for _key, _label, row in old], [row["source_requirement_id"] for _key, _label, row in new], stay, ())
    names = {row["source_requirement_id"]: key for key, label, row in new if label.startswith(("строка ", "—"))}
    doubtful = {item for group in unsure for item in group}
    return {key: names[places[item][0]] for key, label, row in old if (item := row["source_requirement_id"]) not in stay and item not in doubtful
            and label.startswith(("строка ", "—")) and len(places.get(item) or ()) == 1 and places[item][0] in names}


def _refused(document: Mapping[str, Any], acceptance: Mapping[str, Any]) -> tuple[Held, ...]:
    """The new cases the review did not accept, as far as the outcome names them: with the title and the requirement of a gap."""
    if acceptance.get("outcome") != "PARTIAL" or acceptance.get("restored"):
        return ()
    keys = _keys(document)
    owners: dict[str, set[Requirement]] = {}  # a gap names a canonical requirement, the person knows those of the document
    for mapping in document.get("source_to_canonical_mappings") or ():
        for name in mapping["canonical_requirement_ids"] if mapping["source_requirement_id"] in keys else ():
            owners.setdefault(name, set()).add(keys[mapping["source_requirement_id"]][0])
    found: dict[str, tuple[str, set[Requirement]]] = {}
    for gap in acceptance.get("coverage_gaps") or ():
        for label, title in (gap.get("titles") or {}).items():
            names = found.setdefault(label, (title, set()))[1]
            names.update(owners.get(gap["requirement"], ()))
    rows = {f"ТК-{row['label']}": row["case_id"] for row in acceptance.get("rejected_cases") or ()}
    return tuple(Held(rows.get(label, label), Case(label, _title(title)), frozenset(names)) for label, (title, names) in found.items())
