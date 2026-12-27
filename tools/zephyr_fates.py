"""What to do in Zephyr with each earlier case of a run: the one computation every place prints from (v1.0).

The unit is the earlier case, not the file.  Each has one of four fates, by what stands in its place in the file the person is loading; a phrase about all of them is what a printer says when the
fates are one.  Nothing here is words for a person — codes, numbers, titles and names of files: the words are the printer's.  The file of the table of cases is ``tests/test_zephyr_fates.py``."""
from __future__ import annotations

from typing import NamedTuple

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
