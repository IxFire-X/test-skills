"""What to do in Zephyr with each earlier case of a run: the one computation every place prints from (v1.0).

The unit is the earlier case, not the file.  Each has one of four fates, by what stands in its place in the file the person is loading; a phrase about all of them is what a printer says when the
fates are one.  Nothing here is words for a person — codes, numbers, titles and names of files: the words are the printer's.  The file of the table of cases is ``tests/test_zephyr_fates.py``."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

from tools.carry import carried_from, case_digest, ended_on, new_case_ids, whole_set_source
from tools.carry_records import earlier_runs, recorded_carry, requested_documents
from tools.case_selection import choice_ids
from tools.load_advice import (_checked, _documents, _loaded_from, _overlap, _published, _requirements, _without_key, by_export, earlier_sets, not_carried_said, renamed_sets)
from tools.names import shown
from tools.run_journal import derive_state
from tools.run_store import input_file, project_of
from tools.selection_line import DOUBLE
from tools.zephyr_template import files_to_load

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
SAME_TITLE = "same_title"  # a new case of its title is in the file (``new`` — that one): ARCHIVE
MENDED = "mended"  # carried and then put right by the rework, the put right one is in the file (``new``): ARCHIVE
REWRITTEN = "rewritten"  # new cases of its requirement, none of its title (``new`` — those): CHECK in SOURCE, ARCHIVE in OTHER
REQUIREMENT_GONE = "requirement_gone"  # its requirement is not in the document any more: ARCHIVE
NOT_CARRIED = "not_carried"  # neither carried nor written again: CHECK
NEW_DROPPED = "new_dropped"  # the case written in its place the person took out (``new``): CHECK
NEW_REFUSED = "new_refused"  # the case written in its place the review did not accept (``new``): CHECK
DROPPED_HERE = "dropped_here"  # it is in the set and the person took it out in this run; the fate by ``said``: wrong or not needed ARCHIVE, a double STAYS, no reason CHECK
DROPPED_BEFORE = "dropped_before"  # taken out in an earlier run and unchanged: STAYS
OUT_OF_SCOPE = "out_of_scope"  # a requirement of another part of the document: OUTSIDE
REPLACED = "replaced"  # the code carried nothing: the earlier set is replaced whole, no pairs: ARCHIVE (column OTHER)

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
    said: str | None = None  # of DROPPED_HERE and DROPPED_BEFORE: the reason the person gave («неверный», «лишний», «дубль»); None — none
    new: tuple[Case, ...] = ()  # cases of this set that stand in its place: one (SAME_TITLE, MENDED, NEW_DROPPED, NEW_REFUSED) or those of its requirement (REWRITTEN); numbers of this set
    changed: tuple[str, ...] = ()  # the labels of its requirements that are written otherwise or gone, where the package knows
    asked: bool = False  # the fate holds only if the answer to ``Advice.question`` is «yes»; else the case is left alone (OUT_OF_SCOPE)
    by_link: tuple[tuple[str, str], ...] = ()  # (a requirement of the case, a changed one it refers to) where its own text stands; ``changed`` then holds only those whose own text is otherwise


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


# ---- the facts of a run, as the rule takes them ------------------------------------------------------------------------------------------------

Requirement = tuple[str, str]  # (the file of its document, its label or its text): two runs mean the same requirement by it


class Held(NamedTuple):
    """A case of a set."""

    key: str  # of this set: its identifier here; of an earlier one: the identifier of the case of this set it is — carried, put right, taken out before —, else any string no case of this set has
    case: Case
    requirements: frozenset[Requirement] = frozenset()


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
    refused: tuple[Held, ...] = ()  # cases written anew that the review did not accept: they are in no file
    gone: frozenset[Requirement] = frozenset()  # requirements of the earlier sets the document holds no more
    changed: frozenset[Requirement] = frozenset()  # written otherwise or gone
    outside: frozenset[Requirement] = frozenset()  # of a part of the document this run does not cover
    unread: bool = False  # from which run the cases came is not known: the journal does not read
    export: Export | None = None  # a run by the export of Zephyr
    after_export: bool = False  # an ordinary run, and a set made by the export is among the earlier ones
    question: Question | None = None
    documents: tuple[str, ...] = ()
    not_carried: NotCarried | None = None
    in_file: int | None = None  # the cases of the file where they are not the cases of the set (a run by the export)


# ---- the rule ----------------------------------------------------------------------------------------------------------------------------------


def of_facts(facts: Facts) -> Advice:
    """The fates by the facts: no file, journal or clock is read here."""
    out = set(facts.dropped) | facts.before
    kept = [item for item in facts.now if item.key not in out]
    count = len(kept) if facts.in_file is None else facts.in_file
    doubles = sum(why == DOUBLE for why in facts.dropped.values())
    told = {"documents": facts.documents, "doubles": doubles, "total": len(facts.now), "not_carried": facts.not_carried}
    nothing = Column(NOTHING, Load(facts.whole, count))
    if facts.export is not None:
        return Advice(_of_export(facts, nothing), export=facts.export, **told)
    anew = tuple(item for item in kept if item.key in facts.new)
    columns = [_of_source(facts, anew)] if facts.source else []
    columns.append(nothing)
    if facts.after_export:
        columns.append(Column(OTHER, None, nothing=AFTER_EXPORT))
    elif facts.source or facts.older or facts.unread:
        comes = {item.case.title for item in kept}
        columns.append(Column(OTHER, Load(facts.whole, count), _priors(facts, _sets(facts), OTHER, comes)))
    if facts.dropped or facts.back:
        columns.append(_of_same(facts))
    return Advice(tuple(columns), question=facts.question, **told)


def _of_export(facts: Facts, nothing: Column) -> tuple[Column, ...]:
    if facts.export and facts.export.stayed and not nothing.load.count:
        return (Column(NOTHING, None, nothing=ALL_STAY),)
    return nothing, Column(OTHER, None, nothing=EXPORT_USED)


def _sets(facts: Facts) -> tuple[Earlier, ...]:
    return (*((facts.source,) if facts.source else ()), *facts.older)


def _of_source(facts: Facts, anew: tuple[Held, ...]) -> Column:
    """The person loaded the run the cases came from: the file of the new cases.  Of an older set only the cases whose titles come with that file."""
    titles = {item.case.title for item in anew}
    source = facts.source
    sets = (source, *(earlier._replace(cases=tuple(item for item in earlier.cases if item.case.title in titles)) for earlier in facts.older))
    if facts.new_file and anew:
        load = Load(facts.new_file, len(anew), True)
    else:
        load = Load(facts.whole, len(anew), only=tuple(item.case for item in anew)) if anew else None
    held = {item.key for item in source.cases}
    return Column(SOURCE, load, _priors(facts, sets, SOURCE, titles), None if load else NOTHING_NEW, source.run_id, source.day,
                  tuple(item.case for item in facts.now if item.key in facts.back and item.key in held))


def _of_same(facts: Facts) -> Column:
    """The file of this run is loaded already, then its choice changed: nothing to load."""
    priors = tuple(Prior(item.case, facts.run_id, None, _BY_REASON.get(facts.dropped[item.key], ARCHIVE), DROPPED_HERE, facts.dropped[item.key]) for item in facts.now if item.key in facts.dropped)
    return Column(SAME, None, priors, OWN_FILE, restore=tuple(item.case for item in facts.now if item.key in facts.back))


_BY_REASON = {DOUBLE: STAYS, None: CHECK}  # any other reason: the case is wrong or not needed, to the archive


def _priors(facts: Facts, sets: tuple[Earlier, ...], column: str, comes: set[str]) -> tuple[Prior, ...]:
    """Every case of *sets*, the newest first, once: a case a newer set holds under its key or title is the newer one's."""
    found: list[Prior] = []
    keys: set[str] = set()
    titles: set[str] = set()
    for earlier in sets:
        fresh = [item for item in earlier.cases if item.key not in keys and item.case.title not in titles]
        keys.update(item.key for item in earlier.cases)
        titles.update(item.case.title for item in earlier.cases)
        for item in fresh:
            fate, why, new = _fate(facts, item, column, comes)
            said = facts.dropped.get(item.key) if why == DROPPED_HERE else None
            changed = tuple(sorted(label for _path, label in item.requirements & facts.changed))
            found.append(Prior(item.case, earlier.run_id, earlier.day, fate, why, said, tuple(one.case for one in new), changed, earlier.asked is not None))
    return tuple(found)


def _fate(facts: Facts, item: Held, column: str, comes: set[str]) -> tuple[str, str, tuple[Held, ...]]:
    """``(fate, why, the cases of this set that stand in its place)`` of an earlier case: the rows of the table, the first that fits."""
    key, title, of = item.key, item.case.title, item.requirements
    if key in facts.before:
        return STAYS, DROPPED_BEFORE, ()
    if key in facts.standing:
        if key in facts.dropped:
            return _BY_REASON.get(facts.dropped[key], ARCHIVE), DROPPED_HERE, ()
        return (STAYS, CARRIED, ()) if column == SOURCE else (ARCHIVE, COMES_AGAIN, ())
    if key in facts.mended:
        put = tuple(one for one in facts.now if one.key == key)
        return (CHECK, NEW_DROPPED, put) if key in facts.dropped else (ARCHIVE, MENDED, put)
    if of and of <= facts.outside:
        return OUTSIDE, OUT_OF_SCOPE, ()
    anew = [one for one in facts.now if one.key in facts.new]
    pair = tuple(one for one in anew if one.case.title == title)
    there = tuple(one for one in pair if one.key not in facts.dropped)
    if pair and not there:
        return CHECK, NEW_DROPPED, pair[:1]
    if there and facts.source:
        return ARCHIVE, SAME_TITLE, there[:1]
    if not there and (refused := tuple(one for one in facts.refused if one.case.title == title)):
        return CHECK, NEW_REFUSED, refused[:1]
    if of and of <= facts.gone:
        return ARCHIVE, REQUIREMENT_GONE, ()
    rivals = tuple(one for one in anew if one.requirements & of)
    left = tuple(one for one in rivals if one.key not in facts.dropped)
    if rivals and not left:
        return CHECK, NEW_DROPPED, rivals
    if not rivals and (refused := tuple(one for one in facts.refused if one.requirements & of)):
        return CHECK, NEW_REFUSED, refused
    if not facts.source and not facts.unread:
        return ARCHIVE, REPLACED, ()
    if column != SOURCE and title in comes:
        return ARCHIVE, COMES_AGAIN, ()
    if left:
        return (CHECK if column == SOURCE else ARCHIVE), REWRITTEN, left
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
    ours, documents = _keys(document), _documents(project, root)
    numbers = _numbers(root, attempt_id, document)
    told: dict[str, Any] = {"now": _held(document, numbers, {case["case_id"]: case["case_id"] for case in document["test_cases"]}, ours), "whole": whole or "", "new_file": new_file,
                            "run_id": root.name, "documents": tuple(documents)}
    if by_export(project, root):
        keyless = not (zephyr.get("stayed") or any(case["management"]["external_keys"].get("zephyr_scale") for case in document["test_cases"]) or any(row["key"] for row in acceptance.get("restored") or []))
        return Facts(**told, export=Export(keyless, _without_key(document, acceptance), zephyr.get("stayed") or 0), in_file=zephyr.get("in_file") if zephyr.get("stayed") else None)
    dropped, before, back = choice_ids(project, root, state)
    states: dict[str, Any] = {}
    unread = False
    try:
        carried = carried_from(root, attempt_id, state)
        direct = carried[0] if carried else whole_set_source(root, attempt_id, state)
        loaded = direct and _loaded_from(project, direct, states)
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
    sets, apart = _Sets(), {OLD_FILE: old_files, RENAMED: list(renamed)}
    for run_id in [*([str(loaded)] if loaded else []), *(found.run_id for found in older)]:
        asked = OLD_FILE if run_id == loaded and old_files else RENAMED if run_id in apart[RENAMED] else None
        sets.read(project, run_id, states, now, mended if run_id in (loaded, direct) else set(), ours, documents, asked)
    source = next((one for one in sets.found if one.run_id == loaded), None)
    anew = new_case_ids(document, set(carried[1].items())) if carried else [] if direct else list(now)
    why = None if carried or direct or unread or not (same or renamed) else not_carried_said(project, root, {found.run_id for found in older})
    refused_by_text = _refused(document, acceptance)
    return Facts(**told, new=frozenset(anew), source=source, older=tuple(one for one in sets.found if one is not source), standing=frozenset(sets.standing), mended=frozenset(mended),
                 dropped=dropped, before=frozenset(before), back=frozenset(back), refused=refused_by_text, gone=frozenset(sets.gone | _removed_of(project, root, attempt_id, state, carried, direct)),
                 changed=frozenset(sets.changed), outside=frozenset(sets.outside - sets.inside), unread=unread or bool(loaded) and source is None,
                 after_export=any(found.by_export for found in (*same, *(found for found, _names in renamed.values()))),
                 question=Question(OLD_FILE if old_files else RENAMED, tuple(files)) if files else None, not_carried=NotCarried(*why) if why else None)


class _Sets:
    """The sets of the earlier runs, read one by one, and what their requirements tell beside this one."""

    def __init__(self) -> None:
        self.found: list[Earlier] = []
        self.standing: set[str] = set()
        self.changed: set[Requirement] = set()
        self.gone: set[Requirement] = set()
        self.outside: set[Requirement] = set()
        self.inside: set[Requirement] = set()  # held by a set of the same documents: it is not outside

    def read(self, project: Path, run_id: str, states: Mapping[str, Any], now: Mapping[str, str], mended: Collection[str], ours: Mapping[str, tuple[Requirement, str]],
             documents: Sequence[str], asked: str | None) -> None:
        document = _published(project, run_id)
        if document is None:
            return
        run = project / ".pilot-runs" / run_id
        try:
            keys = _keys(document)
            here = {key: text for key, text in ours.values()}
            if asked:  # another file name: the same requirement is told by its number or text
                by_label = {key[1]: key for key in here}
                keys = {name: (by_label.get(key[1], key), text) for name, (key, text) in keys.items()}
            theirs = {key: text for key, text in keys.values()}
            names = sorted(requested_documents(project, run))
            covered = asked or all(any(mine == name or "#" not in mine and _overlap(project, mine, name) for mine in documents) for name in names)
            case_keys = {}
            for case in document["test_cases"]:
                same = now.get(case["case_id"]) == case_digest(case)
                case_keys[case["case_id"]] = case["case_id"] if same or case["case_id"] in mended else f"{run_id}:{case['case_id']}"
                self.standing.update([case["case_id"]] if same else [])
            attempt = states.get(run_id)
            held = _held(document, _numbers(run, None, document, attempt), case_keys, keys)
        except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError):  # the files of earlier sets are the person's to spoil: a set is lost, the answer is not
            return
        self.changed.update(key for key, text in theirs.items() if key in here and here[key] != text)
        if covered:
            self.inside.update(theirs)
            if not asked and sorted(documents) == names:
                self.changed.update(key for key in theirs if key not in here)
        else:
            self.outside.update(key for key in theirs if key not in here)
        self.found.append(Earlier(run_id, ended_on(project, run), held, asked))


def _keys(document: Mapping[str, Any]) -> dict[str, tuple[Requirement, str]]:
    """``{source requirement id → (its name between runs, its text)}`` of a set."""
    return {row["source_requirement_id"]: (key, row["text"]) for key, _label, row in _requirements(document)}


def _held(document: Mapping[str, Any], numbers: Mapping[str, int], case_keys: Mapping[str, str], requirements: Mapping[str, tuple[Requirement, str]]) -> tuple[Held, ...]:
    checked: dict[str, set[Requirement]] = {}
    for mapping in document.get("source_to_canonical_mappings") or ():
        if found := requirements.get(mapping["source_requirement_id"]):
            names = set(mapping["canonical_requirement_ids"])
            for case in document["test_cases"]:
                if names.intersection(case["requirement_ids"]):
                    checked.setdefault(case["case_id"], set()).add(found[0])
    return tuple(Held(case_keys[case["case_id"]], Case(f"ТК-{numbers[case['case_id']]}" if case["case_id"] in numbers else "", _title(case["title"])), frozenset(checked.get(case["case_id"], ())))
                 for case in sorted(document["test_cases"], key=lambda case: numbers.get(case["case_id"], 0)))


def _title(text: object) -> str:
    """The title of a case in one line with no mark that hides in it, and whole: cases are paired by it and the person searches Zephyr by it; a printer cuts it."""
    return shown(text, len(str(text)) + 1)


def _numbers(run: Path, attempt_id: str | None, document: Mapping[str, Any], state: Mapping[str, Any] | None = None) -> dict[str, int]:
    """The numbers «ТК-n» a run shows for its set; none where its journal does not read."""
    from tools.model_records import as_recorded  # its documents may have changed since
    from tools.orchestrate_test_case_revision import shown_numbers  # the review is above this module: up the layers only inside a function

    try:
        with as_recorded(run):
            attempt_id = attempt_id or str((state or derive_state(run))["attempts"][-1]["attempt_id"])
            return shown_numbers(run, attempt_id, document)
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return {}


def _old_files(project: Path, run_id: str, documents: Sequence[str]) -> list[str]:
    """The files the set of *run_id* was made by that are no part of this run and still lie in the project: that document may be in force beside the new one."""
    ours, found = [name.partition("#")[0] for name in documents], set()
    try:
        for name in requested_documents(project, project / ".pilot-runs" / run_id):
            path = name.partition("#")[0]
            if not any(_overlap(project, mine, path) for mine in ours) and input_file(path, project, base=project).is_file():
                found.add(path)
    except (AttributeError, OSError, TypeError, ValueError):
        return []
    return sorted(found)


def _removed_of(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any], carried: tuple[str, Mapping[str, str]] | None, direct: str | None) -> set[Requirement]:
    """The requirements the receipt of the carry knows to be removed from the document, by the names of the earlier set."""
    from tools.model_records import generator_input  # read with the carry only

    if not carried or not direct:
        return set()
    try:
        recorded = recorded_carry(root, attempt_id, state, generator_input(project_of(root), root, state, attempt_id, "plan")["digest"])
        removed = {row["id"] for row in (recorded or {}).get("removed") or ()}
        theirs = _keys(_published(project, direct) or {"source_requirements": []})
        return {theirs[name][0] for name in removed if name in theirs}
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return set()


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
