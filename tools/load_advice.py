"""What the advice for Zephyr (``zephyr_fates``) reads of the earlier runs: the sets of the same document in the project, by its name or a former one, the run the person loaded last,
and why nothing of them is in this set.  Which earlier case leaves and which stays is decided there, the words are ``zephyr_words``."""
from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from tools.carry import NEW_ONLY, NEW_ONLY_BEFORE, carried_from, earlier_said, ended_on, naming_along, new_case_ids, plan_source, requirement_labels, said_list, whole_set_source
from tools.carry_records import CARRIED_KIND, REASONS, earlier_runs, requested_documents
from tools.case_selection import LISTED, held_out, made_here, read_record
from tools.confined_output import read_confined_bytes
from tools.doc_sections import find_section
from tools.requirement_lines import mark_place
from tools.run_journal import derive_state
from tools.run_store import input_file

WHY_ASKED = 2  # the newest earlier runs asked why nothing is carried: each costs a reading of its journal, and the person needs the reason of the last
_REVISION = re.compile(r"\.r([0-9]{1,9})\.json$")  # the document of a published set


def not_carried_said(project: Path, root: Path, among: Collection[str]) -> tuple[str | None, str] | None:
    """``(the run, why)`` nothing of an earlier run is in this set, in the words ``next`` gave the agent (``carry.plan_source``), of the ``WHY_ASKED`` newest runs of *among* — those with a set
    of the same document — made before this one; None where the search says nothing (№ 257: the earlier cases go to the archive, and the person is told no reason)."""
    try:
        made = (Path(root) / "run-manifest.json").stat().st_mtime
        older = [run for run in earlier_runs(project, root) if run.name in among and (run / "run-manifest.json").stat().st_mtime < made][:WHY_ASKED]
        said = plan_source(root, runs=older)[1] if older else None
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return None
    if not said:
        return None
    of, reason = re.fullmatch(r"(?:прогон ([0-9a-f]{32}): )?(.*)", said, re.DOTALL).groups()
    return of, reason.partition("; fix: ")[0].rstrip(".")


class Earlier(NamedTuple):
    run_id: str
    by_export: bool  # made by the export of the person: its cases have a Key


def documents_overlap(project: Path, ours: str, theirs: str) -> bool:
    """Whether two documents of a scan (``path`` or ``path#section``) have a common part: a section and its whole file do, a chapter and its part do, two other sections do not."""
    (path, _, section), (other, _, their) = ours.partition("#"), theirs.partition("#")
    if path != other:
        return path.startswith(other.rstrip("/") + "/") or other.startswith(path.rstrip("/") + "/")
    return not section or not their or section == their or _common_lines(project, path, section, their)


def _common_lines(project: Path, path: str, ours: str, theirs: str) -> bool:
    """Whether two sections of one document of the project hold a common line.  False where the document or one of the sections is not there."""
    try:
        text = input_file(path, Path(project), base=Path(project)).read_bytes().decode("utf-8-sig")
        one, two = find_section(text, ours), find_section(text, theirs)
    except (OSError, ValueError):
        return False
    return one.first <= two.last and two.first <= one.last


def earlier_sets(project: Path, root: Path, any_document: bool = False) -> list[Earlier]:
    """The other runs of the project with a file for Zephyr by a document of this one — by any document where *any_document*.  Of a run only its manifest and the names in
    ``published`` are read, never its journal; a run of another version of the package counts too — its set may be the one that is loaded."""
    ours, found = run_documents(project, root), []
    for run in earlier_runs(project, root) if ours else []:
        try:
            if not any(path.name.endswith(".zephyr-scale.csv") for path in (run / "published").iterdir()):
                continue
            if any_document or any(documents_overlap(project, mine, other) for mine in ours for other in requested_documents(project, run)):
                found.append(Earlier(run.name, by_export(project, run)))
        except (AttributeError, OSError, TypeError, ValueError):
            continue
    return found


# why the earlier cases are not taken, for the person: by the code of the reason of the scan (``carry_records.REASONS``)
NOT_CARRIED_WHY = MappingProxyType({
    "CODE_ADDED": REASONS["CODE_ADDED"], "CODE_DIFFERS": "с прошлого раза изменился код", "OTHER_MODULE": "в прошлый раз брали другой модуль проекта",
    "SOURCE_CSV": "прежний набор сделан по вашей выгрузке", "PACK_OLD": "прежний набор сделан прежней версией пакета", "PACK_UPDATED": "пакет обновлён с прошлого прогона",
    "REVIEW_NOT_ACCEPTED": "ревью прежнего набора не принято", "SAMPLES_DIFFER": "изменились образцы стиля", "ANSWERS_CHANGED": "изменён файл ответов",
    "DOCS_SET": "в прошлый раз был другой набор документов", "DOCS_OUTSIDE": "в документе изменены строки вне требований", "DOCS_ORDER": "в документе переставлены общие требования",
    "DOC_GONE": "документ прошлого прогона изменён или пропал"})
COMPARE_WORDS = "сравни с прежним набором и оставь только новое"  # the phrase of the person, and what replacing the earlier set costs: one wording for the question of the scan and for the report
REPLACE_PRICE = "проверки прежнего набора, которых нет в новом, пропадут"
SECOND_RUN = ("По этому документу уже есть набор: прогон {run}. Прежние кейсы не переносятся: {why}. Напишу набор заново. Если прежний набор уже в Zephyr, решите, что с ним: "
              "сохранить и добавить новое — скажите „" + COMPARE_WORDS + "“: повторы сниму я, снятое покажу; сохранить и переписать устаревшее — остановите меня "
              "и дайте выгрузку из Zephyr: „обнови кейсы из <выгрузка> по <документ>“ (новых проверок по коду этот путь не пишет); заменить — после загрузки нового уберёте все прежние "
              "в архив, и " + REPLACE_PRICE)


def second_run_question(project: Path, root: Path, reuse: Mapping[str, Any]) -> str | None:
    """What the scan asks the person before the first call of a model, where this document has an accepted set and the run takes no case of an earlier one: what to do with that set.
    None for a first run, a run that carries (now, or by ``next`` once the marking is there) and where the sets do not read."""
    cases = reuse.get("cases")
    if (cases["taken"] != "none") if cases else reuse.get("run_id") is not None:
        return None
    if not (sets := earlier_sets(project, root)):
        return None
    from tools.accepted_set import read_effective_canonical  # taken at the call, as ``carry`` takes it: a test patches it through the facade

    run = Path(project) / ".pilot-runs" / sets[0].run_id
    day = ended_on(Path(project), run)
    try:
        count = len(read_effective_canonical(run, str(derive_state(run)["attempts"][-1]["attempt_id"]))["document"]["test_cases"])
    except (AttributeError, IndexError, KeyError, OSError, StopIteration, TypeError, ValueError):
        count = None
    named = sets[0].run_id[:8] + (f" от {day[:5]}" if day else "") + (f", {count} {plural(count, 'кейс', 'кейса', 'кейсов')}" if count else "")
    return SECOND_RUN.format(run=named, why=NOT_CARRIED_WHY.get(str((cases or reuse).get("code")), "прошлый прогон для переноса не годится"))


_WORDS = re.compile(r"\w{3,}")


def _alike(one: frozenset[str], other: frozenset[str]) -> bool:
    """Whether two wordings are of one requirement: half of all their words are common."""
    return bool(one and other) and 2 * len(one & other) >= len(one | other)


def _former(theirs: Sequence[str], ours: Sequence[str]) -> bool:
    """Whether a document of *theirs* requirements is a former version of the one of *ours*: half of them at least are among ours and two at least; a document of one requirement only where
    ours holds it word for word.  The share is of *theirs* alone: a document that grew is still the same one."""
    def words(text: str) -> frozenset[str]:
        return frozenset(_WORDS.findall(text.casefold()))

    def line(text: str) -> str:
        return " ".join(text.casefold().split()).rstrip(".;")

    if len(theirs) == 1:
        return line(theirs[0]) in map(line, ours)
    alike = [{at for at, new in enumerate(map(words, ours)) if _alike(old, new)} for old in map(words, theirs)]
    told = min(sum(map(bool, alike)), len(set().union(*alike)))  # two of theirs that are like one of ours are one
    return told >= 2 and 2 * told >= len(theirs)


def renamed_sets(project: Path, root: Path, document: Mapping[str, Any]) -> list[tuple[Earlier, list[str]]]:
    """The sets of the project by a document of another name that is a former version of *document* (:func:`_former`), each with the names of its files: the document was renamed or is a new
    version beside the old one, and its cases would lie in Zephyr twice.  Told by the requirements alone: a file that is gone may have been another part of the task."""
    ours, found = run_documents(project, root), []
    texts = [str(row["text"]) for row in document.get("source_requirements") or ()]
    for run in earlier_runs(project, root) if ours and texts else []:
        try:
            theirs = requested_documents(project, run)
            if not theirs or any(documents_overlap(project, mine, other) for mine in ours for other in theirs) or not any(path.name.endswith(".zephyr-scale.csv") for path in (run / "published").iterdir()):
                continue
            there = [str(row["text"]) for row in (published_document(project, run.name) or {"source_requirements": ()})["source_requirements"]]
            if _former(there, texts):
                found.append((Earlier(run.name, by_export(project, run)), sorted({name.partition("#")[0] for name in theirs})))
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            continue
    return found


def by_export(project: Path, run: Path) -> bool:
    manifest = json.loads(read_confined_bytes(Path(project), run, run / "run-manifest.json") or b"{}")
    return bool((manifest.get("scan_request") or {}).get("cases"))


def about(documents: Sequence[str]) -> str:
    """Whose earlier cases make way for this set: of what this run covers — a run by a section leaves the rest of the document alone."""
    if len(documents) == 1:
        section = documents[0].partition("#")[2]
        return f"по разделу «{section}»" if section else "по этому документу"
    return "по этим разделам" if documents and all("#" in name for name in documents) else "по этим документам" if documents else "по этому документу"


def _may_hold_cases_of_another(project: Path, run: Path) -> bool:
    """Whether the folder of the run can hold cases of another: the receipt ``carried-cases``, or a request that names a run to reuse.  Most runs hold neither."""
    if any(run.glob(f"receipts/*.{CARRIED_KIND}.json")):
        return True
    return any(b'"reuse"' in (read_confined_bytes(Path(project), run, path) or b"") for path in run.glob("model-requests/*/*.json"))


def loaded_from(project: Path, source: str, states: dict[str, Any] | None = None) -> str:
    """The run the person loaded last, of cases taken from *source*: *source*, or — where it had nothing to load, having carried cases and written none anew or taken a set whole — the run its own
    cases came from, and so on.  Where the journal of a run does not read, that run.  Into *states* goes the journal of every run read, for a caller that reads it too."""
    from tools.model_records import as_recorded  # its documents may have changed since

    seen: set[str] = set()
    while source not in seen:
        seen.add(source)
        run = Path(project) / ".pilot-runs" / source
        try:
            if any(path for part in (NEW_ONLY, NEW_ONLY_BEFORE) for path in run.glob(f"published/*.zephyr-scale.{part}-*.csv")):
                return source
            if not _may_hold_cases_of_another(project, run):  # its journal would only say so
                return source
            with as_recorded(run):
                state = derive_state(run)
                if states is not None:
                    states[source] = state
                attempt_id = str(state["attempts"][-1]["attempt_id"])
                carried = carried_from(run, attempt_id, state)
                earlier = carried[0] if carried else whole_set_source(run, attempt_id, state)
        except (IndexError, KeyError, OSError, TypeError, ValueError):
            return source
        if earlier is None:
            return source
        source = earlier
    return source


def published_document(project: Path, run_id: str) -> dict[str, Any] | None:
    """The document of the published set of an earlier run as its file holds it — enough for words, nothing is taken from it; None where it does not read."""
    run = Path(project) / ".pilot-runs" / run_id
    try:
        last = max((int(found[1]), path) for path in (run / "published").iterdir() if (found := _REVISION.search(path.name)))[1]
        document = json.loads(read_confined_bytes(Path(project), run, last) or b"{}")
        return document if all(isinstance(document[key], list) for key in ("test_cases", "source_requirements", "source_to_canonical_mappings")) else None
    except (KeyError, OSError, RecursionError, TypeError, ValueError):
        return None


def named_requirements(document: Mapping[str, Any]) -> list[tuple[tuple[str, str], str, Mapping[str, Any]]]:
    """``(key, label, row)`` of every requirement of a set.  Two runs mean the same one by its file and its number in it, or its text where the document gives no number."""
    rows = {row["source_requirement_id"]: row for row in document.get("source_requirements") or ()}
    labels = requirement_labels(list(rows.values()))
    return [((mark_place(next(iter(row["provenance"]), ""))[0], row["text"] if labels[name].startswith(("строка ", "—")) else labels[name]), labels[name], row) for name, row in rows.items()]


def run_documents(project: Path, root: Path) -> list[str]:
    try:
        return requested_documents(project, root)
    except (AttributeError, OSError, TypeError, ValueError):
        return []


def cases_without_key(document: Mapping[str, Any], acceptance: Mapping[str, Any]) -> int:
    """How many cases of the file have no Key: Zephyr creates them.  The rows of the person's CSV that came back as they were count too."""
    return (sum(1 for case in document["test_cases"] if not case["management"]["external_keys"].get("zephyr_scale"))
            + sum(1 for row in acceptance.get("restored") or [] if not row["key"]))
