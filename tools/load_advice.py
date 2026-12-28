"""What to load into Zephyr: the one place that says it (v1.0).

The package does not know what lies in Zephyr, so it asks nothing and gives a row for each case: by which run the person loaded the last time — by none, by the run
the cases of this one were taken from, by another, by this one before a choice.  Who does as the row of the case says has exactly the set of this run there — or, where the person took out
the doubles of what already lies there, that and the file of this run: such a set is no whole one, and no row sends the earlier cases to the archive in exchange for it.
«I do not remember» is «by another»: the whole set, and the earlier cases of the package to the archive — right whatever lay there.  But never the cases of the
person: after a run by the export of Zephyr (``--cases``) they have a Key, and no row sends them to the archive."""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, NamedTuple

from tools.carry import NEW_ONLY, NEW_ONLY_BEFORE, carried_from, earlier_said, ended_on, naming_along, new_case_ids, plan_source, requirement_labels, said_list, whole_set_source
from tools.carry_records import CARRIED_KIND, REASONS, earlier_runs, requested_documents
from tools.case_selection import LISTED, held_out, made_here, read_record
from tools.confined_output import read_confined_bytes
from tools.doc_sections import find_section
from tools.names import TITLED, plural, shown, with_titles
from tools.requirement_lines import mark_place
from tools.run_journal import derive_state
from tools.run_store import input_file
from tools.selection_line import DOUBLE, WHY
from tools.zephyr_csv import nothing_to_load
from tools.zephyr_template import files_to_load

NEVER, BASE, OTHER, SAME = "never", "base", "other", "same"  # by which run the person loaded the last time
ADDED = "added"  # the earlier cases lie there, and their doubles are taken out of this set
WHAT_TO_LOAD = "Что грузить в Zephyr — выберите свой случай:"
ONCE = "Загрузите один раз: повторная загрузка создаёт дубли."  # after the rows, where there is a choice between them
TITLES = 5  # the names of cases of an earlier set in a row, the rest are in the report
WHY_ASKED = 2  # the newest earlier runs asked why nothing is carried: each costs a reading of its journal, and the person needs the reason of the last
_REVISION = re.compile(r"\.r([0-9]{1,9})\.json$")  # the document of a published set


class Row(NamedTuple):
    """What to do in one case: *load* — ``whole``, ``new``, None (nothing) or ``report`` (what is new is told there); *archive* — ``all`` the earlier cases of the package, ``named`` in the text;
    *notes* — what every row is read with, said once after them (:func:`closing`)."""

    when: str
    load: str | None
    text: str
    archive: str | None = None
    notes: tuple[str, ...] = ()


def keep_earlier(acceptance: Mapping[str, Any] | None, rows: Sequence[str], carried: bool = False, escape: Callable[[str], str] = str) -> list[str]:
    """The line beside an advice on the earlier cases — the texts *rows* speak of the archive, or the run *carried* cases — where the review did not accept a new one: nothing in the file
    stands in place of an earlier case about the same, so that one stays.  The refused are named «ТК-n» with the title where the outcome has it.  Nothing where there is none, and not of a
    run of the CSV of a person: its refused cases stay in the file as the person wrote them."""
    acceptance = acceptance or {}
    if acceptance.get("outcome") != "PARTIAL" or acceptance.get("restored") or not (carried or any("архив" in str(row) for row in rows)):
        return []
    titles = {name: title for gap in acceptance.get("coverage_gaps") or () for name, title in (gap.get("titles") or {}).items()}
    refused = [escape(case) for case in with_titles([f"ТК-{row['label']}" for row in acceptance.get("rejected_cases") or ()], titles)]
    if not refused:
        return []
    return [f"Ревью не приняло {'новый кейс' if len(refused) == 1 else 'новые кейсы'}: {said_list(refused, LISTED)}. Прежние кейсы о том же в архив не убирайте: замены им в файле нет."]


def closing(rows: Sequence[Row]) -> list[str]:
    """The lines after the rows: what they are read with (``Row.notes``), and «load once» where one of them loads a file."""
    return [*(line for row in rows for line in row.notes), *([ONCE] if any(row.load for row in rows) else [])]


def _why_not_carried(project: Path, root: Path, among: Collection[str]) -> str:
    """Why nothing of an earlier run is in this set, in the words ``next`` gave the agent (``carry.plan_source``), of the ``WHY_ASKED`` newest runs of *among* — those with a set of the same
    document — made before this one; «» where the search says nothing (№ 257: the earlier cases go to the archive, and the person is told no reason)."""
    try:
        made = (Path(root) / "run-manifest.json").stat().st_mtime
        older = [run for run in earlier_runs(project, root) if run.name in among and (run / "run-manifest.json").stat().st_mtime < made][:WHY_ASKED]
        said = plan_source(root, runs=older)[1] if older else None
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return ""
    if not said:
        return ""
    of, reason = re.fullmatch(r"(?:прогон ([0-9a-f]{32}): )?(.*)", said, re.DOTALL).groups()
    return f"Из {f'прогона {of[:8]}' if of else 'прошлых прогонов'} ничего не перенесено, все кейсы написаны заново: {reason.partition('; fix: ')[0].rstrip('.')}."


def _old_stays(project: Path, runs: Sequence[str], documents: Sequence[str], carried: bool) -> str:
    """The condition on the archive where an earlier set of *runs* was made by a file that is no part of *documents* of this run and still lies in the project: that document may be in force
    beside the new one, and its cases with it (№ 257). «» where there is none.  Where cases were *carried* the file to load holds the new ones alone, and the rest lie in Zephyr as the earlier ones:
    they are never sent to the archive all together."""
    ours, found = [name.partition("#")[0] for name in documents], set()
    for run in runs:
        try:
            for name in requested_documents(project, Path(project) / ".pilot-runs" / run):
                path = name.partition("#")[0]
                if not any(_overlap(project, mine, path) for mine in ours) and input_file(path, Path(project), base=Path(project)).is_file():
                    found.add(path)
        except (AttributeError, OSError, TypeError, ValueError):
            continue
    if not found:
        return ""
    head, it, holds, more = (("по другому файлу", "он ещё", "Старый документ больше не нужен — прежние кейсы по нему", "ещё действует") if len(found) == 1 else
                             ("по другим файлам", "они ещё", "Старые документы больше не нужны — прежние кейсы по ним", "ещё действуют"))
    where = f"Прежний набор был {head} — {named(sorted(found))}, {it} в проекте."
    if carried:
        return f"{where} Если {'он действует' if len(found) == 1 else 'они действуют'} вместе с новым, не убирайте в архив ни одного прежнего кейса, даже если отчёт это советует."
    return f"{where} {holds} уберите в архив; {more} — не трогайте их."


class Earlier(NamedTuple):
    run_id: str
    by_export: bool  # made by the export of the person: its cases have a Key


def _overlap(project: Path, ours: str, theirs: str) -> bool:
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
    ours, found = _documents(project, root), []
    for run in earlier_runs(project, root) if ours else []:
        try:
            if not any(path.name.endswith(".zephyr-scale.csv") for path in (run / "published").iterdir()):
                continue
            if any_document or any(_overlap(project, mine, other) for mine in ours for other in requested_documents(project, run)):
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
SECOND_RUN = ("По этому документу уже есть набор: прогон {run}. Прежние кейсы не переносятся: {why}. Напишу набор заново. Если прежний набор уже в Zephyr, решите, что с ним: "
              "сохранить и добавить новое — скажите „сравни с прежним набором и оставь только новое“: повторы сниму я, снятое покажу; сохранить и переписать устаревшее — остановите меня "
              "и дайте выгрузку из Zephyr: „обнови кейсы из <выгрузка> по <документ>“ (новых проверок по коду этот путь не пишет); заменить — после загрузки нового уберёте все прежние "
              "в архив, и проверки прежнего набора, которых нет в новом, пропадут")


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
    ours, found = _documents(project, root), []
    texts = [str(row["text"]) for row in document.get("source_requirements") or ()]
    for run in earlier_runs(project, root) if ours and texts else []:
        try:
            theirs = requested_documents(project, run)
            if not theirs or any(_overlap(project, mine, other) for mine in ours for other in theirs) or not any(path.name.endswith(".zephyr-scale.csv") for path in (run / "published").iterdir()):
                continue
            there = [str(row["text"]) for row in (_published(project, run.name) or {"source_requirements": ()})["source_requirements"]]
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


def named(cases: Sequence[str]) -> str:
    return ", ".join(cases[:TITLED]) + (f" и ещё {len(cases) - TITLED}" if len(cases) > TITLED else "")


def load_advice(whole: str, *, base: str | None = None, new: tuple[str | None, int | None] | None = None, among: str = "", others: bool = False, after_export: bool = False,
                by_export: int | None = None, keyless: bool = False, taken_out: Sequence[str] = (), to_archive: Sequence[str] = (), left_over: bool = False, put_back: str = "", returned: bool = False, doubles: int = 0, total: int = 0,
                scope: str = "по этому документу", elsewhere: bool = False, stale: Sequence[str] | None = None, stale_cases: str = "", stale_along: Sequence[str] = (), reasons: Mapping[str, str | None] = MappingProxyType({}), back: Sequence[str] = (), back_held: Sequence[str] = (), stayed: tuple[int, int] | None = None, removed: Mapping[str, str | None] = MappingProxyType({}),
                written_again: str = "") -> list[Row]:
    """The rows, the likeliest first; one row is a run with nothing to choose.  *whole*, *new* — the file of the set and of its new cases (``(None, None)``: what is new is not known), as
    ``files_to_load`` gives them, *among* — the numbers of the new cases where no one file holds them; *base* — the run the cases were taken from (``carry.earlier_said``); *others* — a set of one more run stands in the project (``earlier_sets``), *after_export* —
    one of them by the export of the person; *by_export* — of a run by the export, how many of its cases have no Key, *keyless* — none has one: the file is no export; *taken_out* — the cases a choice made in this run took out, *to_archive* —
    those of them the set of *base* holds, *left_over* — that set holds cases this one has not: the report names them, *put_back* — the words of :func:`put_back`, *returned* — cases taken out in this run are back: «ТК-n «название»»; *doubles* of *total* — the cases taken out as doubles: of what, the package does not know; where they are most of the set
    they are taken for doubles of the earlier cases, where they are a few and the project has an earlier set of the document, the row of a set never loaded asks the person which they were; *scope* — ``about`` of the documents of the run; *elsewhere* — a set of a run by another document stands in the project:
    the same requirements may have lain under another name; *stale* — the requirements whose cases of an earlier set may be out of date (:func:`_stale`): none, their labels, or None where the
    package did not compare — the earlier cases are said to stay only where none is; *reasons* — why each case of *taken_out* was taken out (``None``: no reason said), a case it does not hold
    counts as not needed.  Only a case taken out as wrong or not needed goes to the archive: a double may be the only copy that is loaded.  *back* — the cases taken out in this run once
    that are in the set again, *back_held* — those of them the set of *base* holds: the person may have sent them to the archive by an earlier advice and is told to bring them back.
    *removed* — every case the choice holds out of the set with why, one carried from an earlier run too: where the doubles are to be returned, the others are taken out again.
    *written_again* — the words of the cases an earlier choice took out that are written anew and stand in the file: where one more run is there, their copies may lie in Zephyr by it."""
    rows = []
    if by_export is not None:
        fresh = f", без Key ({by_export}) — новые" if by_export else ""
        if stayed and not stayed[1]:  # every case of the person stays in Zephyr as it was: there is no file to load
            return [Row(NEVER, None, nothing_to_load(stayed[0]))]
        what = "файл" if stayed else "весь набор"
        if keyless:
            return [Row(NEVER, "whole", f"Кейсов из вашего файла в Zephyr ещё нет — грузите {what}: {whole}. Все они создадутся как новые."),
                    Row(OTHER, None, "Кейсы из вашего файла уже лежат в Zephyr — не грузите: в файле не было ни одного Key, и лягут копии. Сделайте выгрузку из Zephyr и повторите прогон по ней.")]
        rows = [Row(NEVER, "whole", f"После этой выгрузки ещё ничего не грузили — грузите {what}: {whole}. Кейсы с Key обновятся{fresh}."),
                Row(OTHER, None, "После этой выгрузки уже что-то грузили — не грузите: новые кейсы задвоятся. Сделайте свежую выгрузку из Zephyr и повторите прогон по ней.")]
    else:
        if base:
            run, _, day = base.partition(", ")
            loaded = f"Последний раз грузили по прогону {run}" + (f" от {day}" if day else "")
            name, count = new or (None, 0)
            wrong, doubled, unsaid = _by_reason(to_archive, reasons)
            restore = f" Возвращённые кейсы верните из архива Zephyr, если убирали их туда: {named(back_held)}." if back_held else ""
            copies = f" Среди новых есть кейсы, которые вы снимали в прошлый раз, они написаны заново: {written_again}. Если их прежние копии лежат в Zephyr по более раннему прогону, уберите те копии в архив." if written_again and others else ""
            told = ((" Какие прежние кейсы убрать в архив, сказано в report.md, раздел «Что делать в Zephyr»." if left_over else "") + (f" {put_back}" if put_back else "") + copies)
            gone = ((f" Снятые кейсы уберите в архив: {named(wrong)}." if wrong else "")
                    + (f" Снятые как повторы уже лежат в Zephyr с прошлой загрузки, их не трогайте: {named(doubled)}." if doubled else "")
                    + (f" Снятые без причины тоже лежат в Zephyr с прошлой загрузки: в архив не убирайте, пока не проверите: {named(unsaid)}." if unsaid else "") + restore + told)
            archive = "named" if wrong or told else None
            if name:
                rows.append(Row(BASE, "new", f"{loaded} — грузите только новое: {name} ({count} {plural(count or 0, 'кейс', 'кейса', 'кейсов')}).{gone}", archive))
            elif count is None and among:
                rows.append(Row(BASE, "new", f"{loaded} — грузите из {whole} только новое: {among}.{gone}", archive))
            elif count is None:
                rows.append(Row(BASE, "report", f"{loaded} — что из набора новое, сказано в report.md, раздел «Что делать в Zephyr».{gone}", archive))
            else:
                rows.append(Row(BASE, None, f"{loaded} — загружать нечего.{gone}", archive))
        several = bool(base or others or returned or taken_out)
        most = _most(doubles, total)
        held = removed or {case: reasons.get(case, WHY[0]) for case in taken_out}
        again = _again(held) if doubles else ""  # what to take out again after the return of the doubles
        rows.append(Row(NEVER, "whole", f"Кейсы {scope} в Zephyr ещё не грузили — сначала скажите агенту «верни все кейсы»: снятые как повторы больше нигде не лежат.{again} Потом грузите весь набор. "
                                        "Загруженное раньше он не заменяет." if most else
                        f"Кейсы {scope} в Zephyr ещё не грузили. Сняли только лишние копии внутри набора — загрузите этот файл целиком: {whole}. "  # a few: of what, the person alone knows
                        f"Сняли повторы прежних кейсов — сначала скажите агенту «верни все кейсы»: они больше нигде не лежат.{again} Потом грузите весь набор. Загруженное раньше он не заменяет." if doubles and (base or others) else
                        f"Кейсы {scope} в Zephyr ещё не грузили — загрузите этот файл целиком: {whole}. Загруженное раньше он не заменяет." if several else f"Грузите весь набор: {whole}."))
        if most and (others or elsewhere) and not base and not after_export:
            there = f"Прежние кейсы {scope} лежат в Zephyr, а здесь вы сняли их повторы" if others else "Прежний набор уже в Zephyr, а здесь вы сняли повторы его кейсов"
            rows.append(Row(ADDED, "whole", f"{there} — грузите только этот файл: {whole}. {_earlier_cases(stale if others else None, stale_cases, stale_along)}"))
        if others or returned:
            when = "Грузили этот набор без возвращённых кейсов, по другому прогону или не помните" if returned else "Грузили по другому прогону или не помните"
            rows.append(Row(OTHER, None, f"{when} — этот файл не грузите: в Zephyr уже лежат ваши кейсы с Key. Сделайте свежую выгрузку из Zephyr и повторите прогон по ней.") if after_export else
                        Row(OTHER, "whole", f"{when} — сначала скажите агенту «верни все кейсы»: среди снятых есть повторы прежних.{again} "
                                            f"Потом грузите весь набор, а прежние кейсы Камертона {scope} уберите в архив.", "all")
                        if most else
                        Row(OTHER, "whole", f"{when} — грузите тот же файл, что строкой выше, а прежние кейсы Камертона {scope} уберите в архив."
                                            + (" Если сняли здесь повтор прежнего кейса, этот прежний оставьте." if doubles else "")
                                            + (" Прежние копии кейсов, снятых без причины, сначала проверьте: это могли быть повторы." if _by_reason(list(held), held)[2] else ""), "all"))
    if (taken_out or back) and by_export is None:  # in a run by the export a case taken out may be the person's own
        wrong, doubled, unsaid = _by_reason(taken_out, reasons)
        said = [words.format(named(cases)) for words, cases in (("уберите в архив: {}.", wrong), ("у снятых как повторы уберите в архив только лишнюю копию, одну оставьте: {}.", doubled),
                                                                ("снятые без причины проверьте, прежде чем убирать в архив: {}.", unsaid),
                                                                ("возвращённые кейсы верните из архива Zephyr, если убирали их туда: {}.", back)) if cases]
        said = [said[0], *(part[0].upper() + part[1:] for part in said[1:])]
        done = "сняли кейсы" if taken_out else "снимали кейсы и вернули"
        rows.append(Row(SAME, None, f"Файл этого прогона уже загрузили, а потом {done} — ничего не грузите, {' '.join(said)}", "named" if wrong or doubled else None))
    return rows


def _by_reason(cases: Sequence[str], reasons: Mapping[str, str | None]) -> tuple[list[str], list[str], list[str]]:
    """``(wrong or not needed, doubles, no reason said)`` of *cases* taken out of a set."""
    why = [(case, reasons.get(case, WHY[0])) for case in cases]
    return [case for case, said in why if said not in (None, DOUBLE)], [case for case, said in why if said == DOUBLE], [case for case, said in why if said is None]


def _again(removed: Mapping[str, str | None]) -> str:
    """What to take out again after «верни все кейсы»: the return is of every case, and only the doubles are wanted back.  Every case is named, past ``TITLED`` by its number alone."""
    wrong, _doubled, unsaid = _by_reason(list(removed), removed)
    wrong, unsaid = (cases if len(cases) <= TITLED else [case.partition(" ")[0] for case in cases] for cases in (wrong, unsaid))
    said = f" Снятые не как повторы после этого снимите снова: {', '.join(wrong)}." if wrong else ""
    if unsaid:
        words = "Снятые без причины проверьте и, если это не повторы, тоже снимите снова" if wrong else "Снятые без причины проверьте после возврата и, если это не повторы, снимите снова"
        said += f" {words}: {', '.join(unsaid)}."
    return said


def _most(doubles: int, total: int) -> bool:
    """Whether most of a set was taken out as doubles: only then are they taken for doubles of the earlier cases."""
    return doubles * 2 > total > 0


def _earlier_cases(stale: Sequence[str] | None, cases: str = "", along: Sequence[str] = ()) -> str:
    """What to do with the earlier cases beside a set whose doubles were taken out: they stay as they are only where no requirement of theirs is written otherwise.  The package compares what the
    markers of two runs wrote down, not the documents: whether the document changed only the person knows."""
    if stale is None:
        return "Пакет не сверял прежние кейсы с этим документом: если требования менялись, прежние кейсы по ним могли устареть — проверьте их."
    if not stale:
        return "Прежние кейсы не трогайте."
    named_, them, by = ("Требование {} записано", "его", "нему") if len(stale) == 1 else ("Требования {} записаны", "их", "ним")
    if along:  # they stand as they were and name one that does not: «по правилам A01»
        named_, by = f"{named_} иначе, чем в прежнем наборе, а {', '.join(along)} на {'него' if len(stale) == 1 else 'них'} {'ссылается' if len(along) == 1 else 'ссылаются'}", "этим требованиям"
    else:
        named_ += " иначе, чем в прежнем наборе"
    return f"{named_.format(', '.join(stale))}. Если вы меняли {them} в документе, прежние кейсы по {by} могли устареть — проверьте их{f': {cases}' if cases else ''}."


def _stale(project: Path, others: Sequence[Earlier], document: Mapping[str, Any], documents: Sequence[str], whole: bool = False) -> tuple[tuple[str, ...] | None, str, tuple[str, ...]]:
    """The labels of the requirements a set of *others* holds with another text than *document*, or — a run of the same *documents* — holds and *document* does not.  Empty where every one stands as
    it was (a requirement added since touches no earlier case); None where it cannot be told: no set, one that does not read, or a requirement here that a set of another scope does not hold.
    Read only where the row that keeps the earlier cases is shown.  Beside the labels — the cases of those sets that check such a requirement (:func:`_case_names`), each set with its run
    where there are two, all of them where *whole*; "" where none is —, and the labels of those that stand and name one of them by its number, their cases beside the others."""
    found: list[str] = []
    along: list[str] = []
    sets: list[tuple[str, list[str]]] = []
    told = bool(others)
    try:
        ours = {key: row["text"] for key, _label, row in _requirements(document)}
        for earlier in others:
            there = _published(project, earlier.run_id)
            if there is None:
                return None, "", ()
            theirs = {key: (label, row["text"]) for key, label, row in _requirements(there)}
            same = sorted(requested_documents(project, Path(project) / ".pilot-runs" / earlier.run_id)) == sorted(documents)
            written = {key: label for key, (label, text) in theirs.items() if (ours[key] != text if key in ours else same)}
            found += written.values()
            numbers = {key: label for key, (label, _text) in theirs.items() if not label.startswith(("строка ", "—"))}
            naming = naming_along({key: text for key, (_label, text) in theirs.items() if key in ours and key not in written}, numbers, numbers, {numbers[key] for key in written if key in numbers})
            along += [theirs[key][0] for key in theirs if key in naming]
            told = told and (same or set(ours) <= set(theirs))
            if written and (names := _case_names(Path(project) / ".pilot-runs" / earlier.run_id, there, {*written, *naming})):
                sets.append((earlier.run_id, names))
    except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError):  # the files of earlier sets are the person's to spoil: a word is lost, the answer is not
        return None, "", ()
    said = [_titles(names, whole) if len(sets) == 1 else
            f"прогон {earlier_said(run_id, ended_on(project, Path(project) / '.pilot-runs' / run_id)).replace(', ', ' от ')} — {_titles(names, whole)}" for run_id, names in sets]
    return (tuple(dict.fromkeys(found)) or (() if told else None)), ". ".join(said), tuple(dict.fromkeys(along))


def _case_names(run: Path, document: Mapping[str, Any], requirements: Collection[tuple[str, str]]) -> list[str]:
    """The cases of *document*, the set of *run*, that check one of *requirements* (the names of :func:`_checked`): «ТК-n» with the title, in the order of the numbers, as that run shows them;
    the title alone where its journal does not read."""
    from tools.model_records import as_recorded  # its documents may have changed since
    from tools.orchestrate_test_case_revision import shown_numbers  # the review is above this module: up the layers only inside a function

    checked = _checked(document)
    cases = [case for case in document["test_cases"] if any(case in checked.get(key, ("", []))[1] for key in requirements)]
    try:
        with as_recorded(run):
            numbers = shown_numbers(run, str(derive_state(run)["attempts"][-1]["attempt_id"]), document)
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        numbers = {}
    return list(dict.fromkeys(f"ТК-{numbers[case['case_id']]} «{shown(case['title'])}»" if case["case_id"] in numbers else f"«{shown(case['title'])}»"
                              for case in sorted(cases, key=lambda case: numbers.get(case["case_id"], 0))))


def rows_of_run(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any] | None, document: Mapping[str, Any], acceptance: Mapping[str, Any], zephyr: Mapping[str, Any],
                new_only: tuple[str | None, int] | None, among: str | None = None) -> list[Row]:
    """:func:`load_advice` of the accepted set of a run.  *zephyr* — ``zephyr_file`` of it, *new_only* — ``run_facts.new_only`` of a run that carries cases, *state* — its journal where it is read;
    *among* — for the report alone, which is where the others send: the numbers of the new cases («» — none); its files are named without a folder, and it says every name itself."""
    choice = zephyr.get("choice") or {}
    if choice.get("state") == "broken" or zephyr.get("broken"):
        return []
    report = among is not None
    whole, new_file = (PurePosixPath(name).name if report and name else name for name in files_to_load(zephyr))
    chosen, documents = choice.get("state") == "applied", _documents(project, root)
    scope = about(documents)
    if by_export(project, root):
        keyless = not (zephyr.get("stayed") or any(case["management"]["external_keys"].get("zephyr_scale") for case in document["test_cases"]) or any(row["key"] for row in acceptance.get("restored") or []))
        return load_advice(str(whole), by_export=_without_key(document, acceptance), keyless=keyless, scope=scope,
                           stayed=(zephyr["stayed"], zephyr["in_file"]) if zephyr.get("stayed") else None)
    state = state if state is not None else derive_state(root)
    unread = False
    try:
        carried = carried_from(root, attempt_id, state) if new_only is not None else None
        base = carried[0] if carried else whole_set_source(root, attempt_id, state)
        base = base and _loaded_from(project, base)
    except (KeyError, OSError, TypeError, ValueError):  # from which run the cases came is not known: the row of another run is right for any
        carried, base, unread = None, None, True
    others = [found for found in earlier_sets(project, root) if found.run_id != base]
    renamed = [(found, names) for found, names in renamed_sets(project, root, document) if found.run_id != base]
    if renamed:  # the same document by another name: its cases are the earlier ones too, and the rows name it
        scope += f" и по {named(sorted({name for _found, names in renamed for name in names}))} (большинство требований там те же)"
    anew = new_case_ids(document, set(carried[1].items())) if carried else []
    new: tuple[str | None, int | None] = (None, 0)
    if new_file:
        new = new_file, choice["new"] if chosen else (new_only or (None, 0))[1]
    elif anew and not chosen:  # cases are new and no one file holds them
        new = None, None
    taken_out, to_archive, returned, reasons, back, back_held = made_here(project, root, state)
    doubles, total = (choice.get("doubles") or 0, choice.get("total") or 0) if chosen else (0, 0)
    removed = held_out(project, root, state) if chosen else {}
    written = (read_record(project, root)[0] or {}).get("again") or [] if chosen else []  # the person looks for each of them in Zephyr: the report names them all
    written_again = ", ".join(written) if report or len(written) <= TITLES else f"{named(written)} (все — в report.md, раздел «Что делать в Zephyr»)"
    repeats = _most(doubles, total) and not base  # the row that keeps the earlier cases may be shown: only then are the other sets looked at
    elsewhere = repeats and not others and not renamed and bool(earlier_sets(project, root, any_document=True))
    stale, stale_cases, stale_along = _stale(project, others, document, documents, whole=report) if repeats and not renamed and not any(found.by_export for found in others) else (None, "", ())
    old = _old_stays(project, [*([base] if base else []), *(found.run_id for found, _names in renamed)], documents, bool(base))
    rows = load_advice(str(whole), taken_out=taken_out, to_archive=to_archive, returned=returned, base=base and earlier_said(base, ended_on(project, Path(project) / ".pilot-runs" / base)), new=new, among=among or "", others=bool(others or renamed) or unread, doubles=doubles, total=total,
                       after_export=any(found.by_export for found in (*others, *(found for found, _names in renamed))), left_over=not report and bool(carried) and _left_over(project, carried),
                       put_back=put_back(project, str(base), [found.run_id for found in others if not found.by_export], document, anew, whole=report) if anew and others else "", scope=scope, elsewhere=elsewhere, stale=stale, stale_cases=stale_cases, stale_along=stale_along, reasons=reasons, back=back, back_held=back_held, removed=removed, written_again=written_again)
    why = _why_not_carried(project, root, {found.run_id for found in (*others, *(found for found, _names in renamed))}) if not (carried or base or unread) and (others or renamed) else ""
    notes = tuple(line for line in (why, old) if line)
    return [rows[0]._replace(notes=notes), *rows[1:]] if notes and rows else rows


def _may_hold_cases_of_another(project: Path, run: Path) -> bool:
    """Whether the folder of the run can hold cases of another: the receipt ``carried-cases``, or a request that names a run to reuse.  Most runs hold neither."""
    if any(run.glob(f"receipts/*.{CARRIED_KIND}.json")):
        return True
    return any(b'"reuse"' in (read_confined_bytes(Path(project), run, path) or b"") for path in run.glob("model-requests/*/*.json"))


def _loaded_from(project: Path, source: str) -> str:
    """The run the person loaded last, of cases taken from *source*: *source*, or — where it had nothing to load, having carried cases and written none anew or taken a set whole — the run its own
    cases came from, and so on.  Where the journal of a run does not read, that run."""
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
                attempt_id = str(state["attempts"][-1]["attempt_id"])
                carried = carried_from(run, attempt_id, state)
                earlier = carried[0] if carried else whole_set_source(run, attempt_id, state)
        except (IndexError, KeyError, OSError, TypeError, ValueError):
            return source
        if earlier is None:
            return source
        source = earlier
    return source


def _left_over(project: Path, carried: tuple[str, Mapping[str, str]]) -> bool:
    """Whether the earlier set holds more cases than this one carried: by the count of its published document, no journal is read for it."""
    return len((_published(project, carried[0]) or {"test_cases": ()})["test_cases"]) > len(carried[1])


def _published(project: Path, run_id: str) -> dict[str, Any] | None:
    """The document of the published set of an earlier run as its file holds it — enough for words, nothing is taken from it; None where it does not read."""
    run = Path(project) / ".pilot-runs" / run_id
    try:
        last = max((int(found[1]), path) for path in (run / "published").iterdir() if (found := _REVISION.search(path.name)))[1]
        document = json.loads(read_confined_bytes(Path(project), run, last) or b"{}")
        return document if all(isinstance(document[key], list) for key in ("test_cases", "source_requirements", "source_to_canonical_mappings")) else None
    except (KeyError, OSError, RecursionError, TypeError, ValueError):
        return None


def put_back(project: Path, base: str, others: Sequence[str], document: Mapping[str, Any], anew: Sequence[str], whole: bool = False) -> str:
    """The words for a requirement the run *base* did not check and a run before it did: its cases are written *anew* here, and those of the earlier run may still lie in Zephyr — *base* had
    nothing to say of a requirement it was not asked for.  *whole*: every name, for the report the others send to."""
    try:
        return _put_back(project, base, others, document, anew, whole)
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError):  # the files of earlier sets are the person's to spoil: a word is lost, the answer is not
        return ""


def _put_back(project: Path, base: str, others: Sequence[str], document: Mapping[str, Any], anew: Sequence[str], whole: bool) -> str:
    """One sentence for each run of *others* that holds old cases of a requirement taken back; a name said of one run is not said of the next."""
    earlier = _published(project, base)
    if earlier is None:
        return ""
    ours, there = _checked(document), _checked(earlier)
    written = set(anew)
    back = {key: label for key, (label, cases) in ours.items() if key not in there and written.intersection(case["case_id"] for case in cases)}
    in_force = {(case["title"], _checks(ours, case)) for case in document["test_cases"] if case["case_id"] not in written}  # one title alone tells no case: it may be of another requirement
    taken = {title for title, _ in in_force}  # such a title is told apart by its requirement
    said: list[str] = []
    told: set[str] = set()
    for run_id in others if back else ():
        checked = _checked(_published(project, run_id) or {})
        labels = [label for key, label in back.items() if key in checked]
        names = list(dict.fromkeys(f"«{shown(case['title'])}»" + (f" ({', '.join(back[item] for item in back if item in _checks(checked, case))})" if case["title"] in taken else "")
                                   for key in back if key in checked for case in checked[key][1] if (case["title"], _checks(checked, case)) not in in_force))
        if names := [name for name in names if name not in told]:
            told.update(names)
            run = earlier_said(run_id, ended_on(project, Path(project) / ".pilot-runs" / run_id)).replace(", ", " от ")
            what, them = ("Требования", "ним") if len(labels) > 1 else ("Требование", "нему")
            said.append(f"{what} {', '.join(labels)} проверял и прогон {run}, теперь кейсы по {them} написаны заново. "
                        f"Если прежние ещё в Zephyr, уберите их в архив: {_titles(names, whole)}.")
    return " ".join(said)


def _titles(names: Sequence[str], whole: bool = False) -> str:
    if whole:
        return "; ".join(names)
    return "; ".join(names[:TITLES]) + (f" и ещё {len(names) - TITLES} — в report.md, раздел «Что делать в Zephyr»" if len(names) > TITLES else "")


def _requirements(document: Mapping[str, Any]) -> list[tuple[tuple[str, str], str, Mapping[str, Any]]]:
    """``(key, label, row)`` of every requirement of a set.  Two runs mean the same one by its file and its number in it, or its text where the document gives no number."""
    rows = {row["source_requirement_id"]: row for row in document.get("source_requirements") or ()}
    labels = requirement_labels(list(rows.values()))
    return [((mark_place(next(iter(row["provenance"]), ""))[0], row["text"] if labels[name].startswith(("строка ", "—")) else labels[name]), labels[name], row) for name, row in rows.items()]


def _checked(document: Mapping[str, Any]) -> dict[tuple[str, str], tuple[str, list[Mapping[str, Any]]]]:
    """``{requirement → (its label, the cases that check it)}`` of a set; a requirement with no case is not there (:func:`_requirements` names it)."""
    rows = {row["source_requirement_id"]: (key, label) for key, label, row in _requirements(document)}
    found = {}
    for mapping in document.get("source_to_canonical_mappings") or ():
        name, canonical = mapping["source_requirement_id"], set(mapping["canonical_requirement_ids"])
        if name in rows and (cases := [case for case in document["test_cases"] if canonical.intersection(case["requirement_ids"])]):
            found[rows[name][0]] = rows[name][1], cases
    return found


def _checks(checked: Mapping[tuple[str, str], tuple[str, Sequence[Mapping[str, Any]]]], case: Mapping[str, Any]) -> frozenset[tuple[str, str]]:
    """The requirements *case* checks, by the names of :func:`_checked`."""
    return frozenset(key for key, (_, cases) in checked.items() if case in cases)


def _documents(project: Path, root: Path) -> list[str]:
    try:
        return requested_documents(project, root)
    except (AttributeError, OSError, TypeError, ValueError):
        return []


def _without_key(document: Mapping[str, Any], acceptance: Mapping[str, Any]) -> int:
    """How many cases of the file have no Key: Zephyr creates them.  The rows of the person's CSV that came back as they were count too."""
    return (sum(1 for case in document["test_cases"] if not case["management"]["external_keys"].get("zephyr_scale"))
            + sum(1 for row in acceptance.get("restored") or [] if not row["key"]))
