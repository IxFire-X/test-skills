"""v0.11 В1: the choice a person makes after a run is closed — cases taken out of the accepted set.  The journal and the set the review accepted are not touched:
the choice is a record of its own, ``<run>/selection.json``, and the files built from it beside the set.  Only subtraction: the CSV of a choice is the CSV of the
published set without the cases taken out (a case of the CSV of the person stays as that CSV had it), and it is derived again from the published set before it
is offered (``applied``).  The record names which cases and why; no byte of a file comes from it, so a changed record can only take a case out, and the words
that offer the file name every case taken out."""
from __future__ import annotations

import json
import os
import csv
import io
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, NamedTuple, Sequence

from tools import confined_output
from tools.canonical_document import document_sha256
from tools.clock import parse_z, utc_now_z
from tools.digests import digest_bytes
from tools.model_inputs import read_reference_cases
from tools.model_records import as_recorded, generator_input
from tools.names import PROFILE_CASES_ONLY, TITLED, shown, plural, with_titles
from tools.revision_selection import subtract
from tools.run_store import run_project_move, project_of
from tools.selection_line import DOUBLE, WHY, Choice, SelectionRefused
from tools.zephyr_csv import STAYED, key_of, nothing_to_load
from tools.zephyr_template import import_name

RECORD = "selection.json"
MAX_RECORD = 200_000  # bytes; a choice of 300 cases is about 30 000
# not the start of the name of the second file of a repeat (``carry.NEW_ONLY``): that one is found by its name; no longer than «выбор-нов», so the file by the template
# of the longest name of a document fits under ``confined_output.LONGEST_BELOW_ROOT``
CHOSEN, CHOSEN_NEW = "выбор", "выбор-нов"
LISTED = TITLED  # cases named one by one in the words, the rest are counted
_HEX = frozenset("0123456789abcdef")

IGNORED_UNREADABLE = "Запись выбора не читается и не применена: в файле все кейсы. Выберите кейсы заново."
IGNORED_GONE = "Запись выбора не найдена и не применена: в файле все кейсы. Выберите кейсы заново."
IGNORED_FOREIGN = "Запись выбора не от этого набора и не применена: в файле все кейсы. Выберите кейсы заново."
LOST = "Выбор прошлого прогона ({run}) в этот набор не перенесён: в файле все кейсы. Чтобы убрать их снова, назовите кейсы."
ONLY_CASES = "Снимать кейсы можно только в прогоне «Только кейсы»."  # of a run with autotests: the command of a choice refuses it
LATER = " Выбор в прогоне {run} сделан позже и здесь не применён."  # beside a choice that did carry: a later one was made in an older run
AGAIN = " {cases} вы снимали. {why}, кейсы по {them} написаны заново. Если такой же снова в файле и не нужен, снимите его ещё раз."  # beside a choice that carried in part: its other cases were written anew
BROKEN = "Файл с выбором не тот, что записал пакет: не грузите его. Удалите или переименуйте его и выберите кейсы заново."
MOVED = "Выбор меняется только в той папке, где сделан прогон, или в новом прогоне."  # of a moved project: no command of a choice works there


class Published(NamedTuple):
    """The set a closed run published: what a choice is made of."""

    project: Path
    root: Path
    attempt_id: str
    state: Mapping[str, Any]
    document: Mapping[str, Any]
    receipt: Mapping[str, Any]
    full: Path  # the CSV of the whole set
    resaved: bool = False  # a person saved that file again: what it holds beside the set of the journal gets nowhere
    unloaded: tuple[str, ...] = ()  # the cases taken from an earlier run that no file to load ever held: the record of the choice says which
    by_template: Callable[[Mapping[str, Any]], Mapping[str, bytes]] | None = None  # the files by the template a choice gives now: of the export, which stands above this module

    @property
    def naming(self) -> tuple[str, str] | None:
        found = self.receipt.get("naming")
        return None if not found else (found["template"], found["system"])

    @property
    def setup_shown(self) -> Any:
        """The rule the files of the set were built by (``True``, 2, 3), so a choice is built by the same."""
        return self.receipt.get("setup_shown", False)

    @property
    def mode_b(self) -> bool:
        """Of a run with autotests, by the journal: the receipt of an accepted set does not say it."""
        return any(str(row["attempt_id"]) == self.attempt_id and row.get("policy_profile", PROFILE_CASES_ONLY) != PROFILE_CASES_ONLY for row in self.state["attempts"])


def _read(project: Path, root: Path, path: Path) -> bytes | None:
    """The bytes of the regular file *path* of the run; ``None`` where there is none, and where it is a link or cannot be read."""
    try:
        return confined_output.read_confined_bytes(project, root, path)
    except (OSError, ValueError):
        return None


def _not_accepted() -> SelectionRefused:
    return SelectionRefused("SELECTION_NOT_ACCEPTED", "у прогона нет принятого ревью набора с файлом для Zephyr")


def published_set(project: Path, root: Path, state: Mapping[str, Any], *, csv: bool = True) -> Published:
    """The accepted set of the run and its CSV, as the export takes them: the cases are the journal's, a file a person saved again (``resaved``) puts nothing into them; a file that is not there is
    no set to load.  *csv* off: the set alone — the source of a carried choice."""
    from tools.orchestrate_test_case_revision import published_csv_of, published_dir, saved_again  # the review is above this module: loaded where a choice is read
    from tools.accepted_set import read_effective_canonical_if_present  # the set a run published: read where a choice is read

    attempt_id = str(state["attempts"][-1]["attempt_id"])
    try:
        record = read_effective_canonical_if_present(root, attempt_id)
        if not record:
            raise _not_accepted()
        document, receipt = record["document"], record["effective_bundle_receipt"]
        full = published_dir(root) / f"{document['document_id']}.r{document['revision']}.zephyr-scale.csv"
        lies = _read(project, root, full) if csv else b""
        if lies is None:
            raise _not_accepted()
        resaved = csv and saved_again(lies, published_csv_of(root, attempt_id, document, receipt), receipt)
    except (KeyError, OSError, TypeError, ValueError) as error:
        if isinstance(error, SelectionRefused):
            raise
        raise _not_accepted() from None
    published = Published(project, root, attempt_id, state, document, receipt, full, resaved)
    chosen, _unreadable = read_record(project, root)
    return published._replace(unloaded=tuple(in_order(document, chosen["unloaded"]))) if chosen is not None and _of_this_set(published, chosen) else published


def csv_path(published: Published, tag: str = CHOSEN) -> Path:
    return published.full.with_name(f"{published.full.name.removesuffix('.csv')}.{tag}.csv")


def page_numbers(published: Published) -> tuple[dict[str, str], str]:
    """``({case id → «ТК-n» as the page names it}, the mark of the set)`` — by the same code as the page (``pult``)."""
    from tools import pult  # the choice is read where one is there
    from tools.orchestrate_test_case_revision import shown_numbers  # the review is above this module: loaded where a choice is read or built

    labels = pult.case_labels(published.document, shown_numbers(published.root, published.attempt_id, published.document))
    return labels, pult.set_mark(published.document, labels)


def resolve(document: Mapping[str, Any], labels: Mapping[str, str], choice: Choice) -> dict[str, str | None]:
    """``{case id → reason}`` of *choice*; a number with no variant of a phrase is every variant of it."""
    by_label = {label: case_id for case_id, label in labels.items() if label}
    dropped: dict[str, str | None] = {}
    for name, why in choice.drop:
        ids = [by_label[name]] if name in by_label else [case_id for label, case_id in by_label.items() if label.startswith(name + " (")] if choice.run is None else []
        if not ids:
            numbers = [int(label.split()[0].removeprefix("ТК-")) for label in by_label]
            raise SelectionRefused("SELECTION_UNKNOWN_CASE", f"кейса {name} в наборе нет (в нём ТК-{min(numbers)}…ТК-{max(numbers)})")
        dropped.update(dict.fromkeys(ids, why))
    if len(dropped) >= len(document["test_cases"]):
        raise SelectionRefused("SELECTION_NOTHING_LEFT", "снять все кейсы нельзя: грузить будет нечего")
    return dropped


def in_order(document: Mapping[str, Any], case_ids: Sequence[str]) -> list[str]:
    wanted = set(case_ids)
    return [case["case_id"] for case in document["test_cases"] if case["case_id"] in wanted]


def _new_there(published: Published) -> list[str]:
    """The cases that are not in Zephyr where the files of the earlier runs are loaded, in the order of the set: those written anew and those no such file held (``unloaded``)."""
    from tools.carry import written_anew  # the carry is above this module: loaded where a choice is built

    return in_order(published.document, [*(written_anew(published.root, published.attempt_id, published.document) or []), *published.unloaded])


def _stays(published: Published) -> frozenset[str]:
    """The Keys of the cases of the person that stay in Zephyr as they were: no file of the choice holds them."""
    from tools.orchestrate_test_case_revision import stays_in_zephyr  # the review is above this module: loaded where a choice is read or built

    return stays_in_zephyr(published.root, published.attempt_id, published.setup_shown)


def _never_loaded(theirs: Published, dropped: Collection[str]) -> list[str]:
    """Of the cases the choice of the earlier run *theirs* took out, those that are in no file to load of it or of a run before it: every one where it took its cases from nobody, else those
    that were new there.  A case an earlier file held stays in Zephyr though it was taken out later."""
    from tools.carry import carried_from, whole_set_source  # the carry is above this module: loaded where a choice is built

    repeat = carried_from(theirs.root, theirs.attempt_id, theirs.state) or whole_set_source(theirs.root, theirs.attempt_id, theirs.state)
    new = set(_new_there(theirs)) if repeat else set(dropped)
    return [case_id for case_id in dropped if case_id in new]


def _of_choice(document: Mapping[str, Any], removed: Sequence[str]) -> dict[str, Any]:
    """The document the files of a choice are built from: without the cases taken out.  A variant left alone of its group is a case to the person and stays; a group of
    one is no group, so this copy holds it without ``param_group`` — the accepted document keeps it."""
    reduced = subtract(document, removed)
    size = Counter(case["param_group"] for case in reduced["test_cases"] if "param_group" in case)
    reduced["test_cases"] = [{key: value for key, value in case.items() if key != "param_group"} if size.get(case.get("param_group")) == 1 else case for case in reduced["test_cases"]]
    return reduced


def _left(published: Published, reduced: Mapping[str, Any], rows: Sequence[tuple[str, Mapping[str, Any]]]) -> tuple[bool, int, int]:
    """``(whether a case of a Key as the CSV had it stays in Zephyr, how many cases of the choice stay there, how many cases of the person the file holds as the CSV had them)``."""
    from tools.publish_test_case_bundle import PARTS_SHOWN  # as in ``derive``

    keyed, stays = (published.setup_shown or 0) >= PARTS_SHOWN, _stays(published)
    return keyed, sum(key_of(case) in stays for case in reduced["test_cases"]), len({case_id for case_id, row in rows if not (keyed and row["key"])})


def derive(published: Published, removed: Sequence[str], *, everything: bool = False) -> tuple[bytes, bytes | None, list[tuple[str, Mapping[str, Any]]]]:
    """``(the CSV of the choice, the CSV of its cases that are new to Zephyr or None, the rows of the person's cases that stay as their CSV had them)`` — from the
    published set and the numbers taken out, nothing else."""
    from tools.carry import new_only_csv  # the carry and the files of a set are above this module: loaded where a choice is built
    from tools.case_projections import restored_csv  # the files of a set: loaded where a choice is built
    from tools.orchestrate_test_case_revision import dropped_rows, restored_tail  # the review is above this module: loaded where a choice is read or built
    from tools.publish_test_case_bundle import PARTS_SHOWN, build_bundle  # the files of a set: loaded where a choice is built

    profile = published.receipt["csv_profile"]
    rows = dropped_rows(published.root, published.attempt_id, published.document, removed)
    in_file = [row for _case, row in rows if not (row["key"] and (published.setup_shown or 0) >= PARTS_SHOWN)]  # a case of a Key as the CSV had it stays in Zephyr
    data = (build_bundle(_of_choice(published.document, removed), profile, naming=published.naming, setup_shown=published.setup_shown,
                         mode_b=published.mode_b, stays=() if everything else _stays(published)).csv_bytes
            + restored_tail(published.root, published.attempt_id) + restored_csv(in_file))
    anew = [case_id for case_id in _new_there(published) if case_id not in set(removed)]
    new = new_only_csv(published.document, anew, profile, published.naming, published.setup_shown, mode_b=published.mode_b) if anew else None
    return data, new, rows


def lost_checks(rows: Sequence[tuple[str, Sequence[tuple[str, Sequence[str]]]]], removed: Sequence[str] | set[str]) -> tuple[list[str], dict[str, list[tuple[str, int]]]]:
    """``(the requirements left with no case, {"neg" | "edge": [(requirement, how many checks of the kind it had)]})`` of taking *removed* cases out, by the requirements
    of the document (``pult.requirement_cases``); the page of the acceptance counts the same."""
    gone, lost = [], {"neg": [], "edge": []}
    for name, cases in rows:
        left = [kinds for case_id, kinds in cases if case_id not in removed]
        if len(left) == len(cases):
            continue
        if not left:
            gone.append(shown(name))
        for kind, found in lost.items():
            had = sum(1 for _case_id, kinds in cases if kind in kinds)
            if had and not any(kind in kinds for kinds in left):
                found.append((shown(name), had))
    return gone, lost


def losses(rows: Sequence[tuple[str, Sequence[tuple[str, Sequence[str]]]]], removed: Sequence[str] | set[str], *, reference: bool = False) -> list[str]:
    """What *removed* cases take with them, in words: loud, the last check of a refusal or a border of a requirement; then the requirements left with no case.  Of a run with a
    reference the last are said of its file: the earlier set is not counted here."""
    gone, lost = lost_checks(rows, removed)
    said = []
    for kind, what in (("neg", "проверки отказа"), ("edge", "проверки границы")):
        if len(lost[kind]) == 1:
            (name, had), = lost[kind]
            said.append(f"У требования {name} не останется {what}" + (" — эта была единственной." if had == 1 else "."))
        elif lost[kind]:
            said.append(f"У требований {', '.join(name for name, _had in lost[kind])} не останется {what}.")
    whose = " — в файле этого прогона; прежний набор здесь не считается" if reference else ""
    return [*said, *([f"Без кейсов совсем: {', '.join(gone)}{whose}."] if gone else [])]


def requirement_rows(published: Published) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    """``pult.requirement_cases`` of the set, its requirements named as the report of the run names them: a requirement with no number of its own is numbered with those of the marker
    the plan left out."""
    from tools import pause_text, pult, scope_pause  # the choice is read where one is there; the pause is above this module
    from tools.requirement_lines import receipt_documents, run_views  # the documents of a run: read where the losses are said

    known = {str(row["source_requirement_id"]) for row in published.document["source_requirements"]}
    try:
        marker = scope_pause.marker_of(published.root, published.state, published.attempt_id)
    except scope_pause.ScopeRefused:  # the marker does not read: the report has no page then either, and the choice still asks
        marker = None
    left_out = [row for row in pause_text.requirements_of(marker) if str(row["source_requirement_id"]) not in known] if marker else []
    return pult.requirement_cases(published.document, receipt_documents(published.root, published.attempt_id, published.state), run_views(published.root), left_out)


def listed(rows: Sequence[Sequence[str | None]], titles: Mapping[str, str] | None = None) -> str:
    names = [name + (f" ({why})" if why else "") for name, (_label, why) in zip(with_titles([str(label) for label, _why in rows], titles), rows)]
    return ", ".join(names[:LISTED]) + (f" и ещё {len(names) - LISTED}" if len(names) > LISTED else "")


def _rows_named(found: Sequence[Sequence[Any]]) -> str:
    """``(Key, row)`` pairs of the CSV as the person finds them."""
    return ", ".join(f"Key {shown(key)} (строка {number})" if key else f"строка {number}" for key, number in found)


def _restored_words(rows: Sequence[Sequence[Any]], stay: str = "остались", keyed_stay: bool = False) -> str:
    """The cases of the person a choice leaves as their CSV had them: in the file, or — *keyed_stay*, with a Key — not in it and as they were in Zephyr."""
    if not rows:
        return ""
    out = [row for row in rows if keyed_stay and row[0]]
    said = f" Кейсы из вашего CSV с Key в файл не положены и {stay} в Zephyr как были: {_rows_named(out)}." if out else ""
    if held := [row for row in rows if not (keyed_stay and row[0])]:
        said += f" Кейсы из вашего CSV {stay} в файле прежним текстом: {_rows_named(held)}."
    return said + " Пакет ваши кейсы не убирает: лишний удалите в самом Zephyr."


def file_words(kept: int, total: int, stayed: int, verb: str = "В файле") -> str:
    """How many cases the file of a choice holds, and how many of the person's stay in Zephyr as they were."""
    if stayed and not kept:
        return nothing_to_load(stayed)
    return f"{verb} {kept} из {total} {_of_cases(total)}." + (f" {STAYED.format(count=stayed)}" if stayed else "")


def _cases(count: int) -> str:
    """«181 кейс», «182 кейса», «185 кейсов»."""
    return plural(count, "кейс", "кейса", "кейсов")


def _of_cases(count: int) -> str:
    """After «из»: «из 181 кейса», «из 182 кейсов»."""
    return "кейса" if count % 10 == 1 and count % 100 != 11 else "кейсов"


def _again_said(cases: Sequence[str]) -> str:
    many = len(cases) > 1
    return AGAIN.format(cases=f"{'Кейсы' if many else 'Кейс'} {', '.join(cases[:LISTED])}" + (f" и ещё {len(cases) - LISTED}" if len(cases) > LISTED else ""),
                        why="Их требования изменились" if many else "Его требование изменилось", them="ним" if many else "нему")


def words(found: Mapping[str, Any]) -> str:
    """What a place that offers the file of a choice says of it: every case taken out, how many are in the file, the way back — none in a moved project."""
    if "ignored" in found or "broken" in found or "lost" in found:
        said = str(found.get("ignored") or found.get("broken") or found["lost"])
        return f"{said.split('. ')[0].removesuffix('.')}. {MOVED}" if found.get("moved") else said  # the first sentence is the fact, the rest the advice
    if not found["dropped"]:
        return f"Возвращены все кейсы, снятые в прошлый раз. {file_words(found['kept'], found['total'], found['stayed'])}{_restored_words(found['restored'], keyed_stay=found['keyed_stay'])}"
    head = f"Как в прошлый раз (прогон {found['source'][:8]}{', ' + found['day'] if found.get('day') else ''}), сняты" if found["source"] else "Сняты вами"
    back = MOVED if found.get("moved") else "Вернуть — «верни все кейсы»."
    return f"{head}: {listed(found['dropped'], found.get('titles'))}. {file_words(found['kept'], found['total'], found['stayed'])} {back}{_restored_words(found['restored'], keyed_stay=found['keyed_stay'])}{found.get('again', '')}{found.get('later', '')}"


def choice_key(found: Mapping[str, Any]) -> dict[str, Any]:
    """What ``zephyr_file`` says of the choice of a run: its state, the words every place says of it, and the numbers of the files."""
    state = next((name for name in ("ignored", "broken", "lost") if name in found), "applied")
    numbers = {} if state != "applied" else {"kept": found["kept"], "total": found["total"], "carried": bool(found["source"]), "new": len(found["new_ids"]), "doubles": sum(why == DOUBLE for _label, why in found["dropped"]),
                                             "new_file": None if found["new"] is None else found["new"].name}
    plain = {"words_plain": words({**found, "titles": None})} if state == "applied" and found.get("titles") else {}  # for ``report.json``: it holds no title of a case
    short = {"short": _counted(found)} if state == "applied" and found["dropped"] else {}  # under the section on Zephyr, whose rows name the cases
    return {"state": state, "words": words(found), **plain, **short, **numbers}


def _counted(found: Mapping[str, Any]) -> str:
    """The cases taken out, counted by their reasons, with what is said of this choice only."""
    by: dict[str, int] = {}
    for _label, why in found["dropped"]:
        by[why or "без причины"] = by.get(why or "без причины", 0) + 1
    reasons = next(iter(by)) if len(by) == 1 else ", ".join(f"{why} — {count}" for why, count in by.items())
    moved = f" {MOVED}" if found.get("moved") else ""
    return f"Сняты вами: {len(found['dropped'])} {_cases(len(found['dropped']))} ({reasons}).{moved}{_restored_words(found['restored'], keyed_stay=found['keyed_stay'])}{found.get('again', '')}{found.get('later', '')}"


def as_chosen(carried: Mapping[str, Any] | None, choice: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """What a repeat says of its files after a choice: the count of the whole file, the cases written anew that are in it, and no name of a file that holds a case taken out."""
    if not carried or not choice or choice["state"] != "applied":
        return carried
    return {**carried, "csv_cases": choice["kept"], "csv_numbers": None, "new_file": choice["new_file"], "new_cases": choice["new"], "anew_labels": []}


# ---- the record ------------------------------------------------------------------------------------------------------------------------------


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a key twice")
    return found


_MAY_HOLD = frozenset({"written", "later", "back", "again", "returned"})  # the fields a record may lack: one of before v1.0 has none of them, and is read as it was


def _run_id(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 32 and set(value) <= _HEX


def _moment(value: Any) -> bool:
    try:
        return isinstance(value, str) and value.endswith("Z") and parse_z(value) is not None
    except ValueError:
        return False


def _closed_record(record: Any) -> bool:
    """Whether *record* holds exactly the fields of the package, each of its kind; those of ``_MAY_HOLD`` where they are there."""
    return (isinstance(record, dict) and set(record) - _MAY_HOLD == {"schema_version", "run", "document_sha256", "dropped", "unloaded", "source", "files"}
            and ("later" not in record or _run_id(record["later"])) and record.get("back", True) is True
            and all(isinstance(record.get(key, []), list) and all(isinstance(item, str) for item in record.get(key, [])) for key in ("again", "returned")) and ("written" not in record or _moment(record["written"]))
            and record["schema_version"] == "1.0.0" and isinstance(record["unloaded"], list) and all(isinstance(item, str) for item in record["unloaded"]) and isinstance(record["run"], str) and isinstance(record["document_sha256"], str)
            and (record["source"] is None or _run_id(record["source"]))
            and isinstance(record["files"], dict) and all(isinstance(value, list) and all(isinstance(item, str) for item in value) for value in record["files"].values())
            and isinstance(record["dropped"], list)
            and all(isinstance(row, dict) and set(row) == {"case_id", "why"} and isinstance(row["case_id"], str)
                    and (row["why"] is None or isinstance(row["why"], str) and row["why"] in WHY) for row in record["dropped"]))


def read_record(project: Path, root: Path) -> tuple[dict[str, Any] | None, bool]:
    """``(record, False)``; ``(None, False)`` where there is no record; ``(None, True)`` where something lies there that is no record of the package."""
    path = root / RECORD
    if not os.path.lexists(path):
        return None, False
    try:
        if os.lstat(path).st_size > MAX_RECORD:
            return None, True
        data = _read(project, root, path)
        record = None if data is None else json.loads(data.decode("utf-8"), object_pairs_hook=_once)
    except (OSError, ValueError, RecursionError):
        return None, True
    return (record, False) if _closed_record(record) else (None, True)


def _of_this_set(published: Published, record: Mapping[str, Any]) -> bool:
    return record["run"] == published.root.name and record["document_sha256"] == document_sha256(published.document)


def _removed(published: Published, record: Mapping[str, Any]) -> tuple[dict[str, str | None], list[str]] | None:
    """The cases a record takes out of the published set; ``None`` where the record is not of this run or set, or names no case of it."""
    document = published.document
    known = {case["case_id"] for case in document["test_cases"]}
    dropped = {row["case_id"]: row["why"] for row in record["dropped"]}
    if not _of_this_set(published, record) or not set(dropped) <= known:
        return None
    removed = in_order(document, list(dropped))
    return None if len(removed) >= len(known) else (dropped, removed)


def applied(project: Path, root: Path, state: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """The choice of the run as it stands: ``None`` where there is none; ``{"ignored": words}`` for a record that is not applied; ``{"broken": words}`` where the
    file is not the one the record gives; else the files to load (``csv``, ``new``) with the numbers and names the words need.  The files are derived again here."""
    found = _applied(project, root, state)
    if found is not None:
        if run_project_move(project, root) is not None:
            found["moved"] = True
        if "lost" in found and _with_autotests(project, root):
            found["lost"] = f"{found['lost'].split('. ')[0].removesuffix('.')}. {ONLY_CASES}"  # the first sentence is the fact; the advice would be refused here
    return found


def _with_autotests(project: Path, root: Path) -> bool:
    try:
        return json.loads(_read(project, root, root / "run-manifest.json") or b"{}").get("policy_profile") != PROFILE_CASES_ONLY
    except (AttributeError, ValueError):
        return False


def _called(project: Path, run_id: str) -> str:
    """How the words call an earlier run: its number and the day it ended."""
    from tools.carry import earlier_said, ended_on  # the carry is above this module: loaded where a choice is built

    return earlier_said(run_id, ended_on(Path(project), Path(project) / ".pilot-runs" / run_id))


def left_file(root: Path) -> bool:
    """Whether a file of a choice lies in the folder of the set: the person took cases out here, whatever became of the record."""
    return any((root / "published").glob(f"*.zephyr-scale.{CHOSEN}.csv"))


def _applied(project: Path, root: Path, state: Mapping[str, Any] | None) -> dict[str, Any] | None:
    record, unreadable = read_record(project, root)
    if record is None:
        return {"ignored": IGNORED_UNREADABLE} if unreadable else {"ignored": IGNORED_GONE} if left_file(root) else None
    if not record["dropped"] and record["source"]:  # the choice of an earlier run did not carry
        return {"lost": LOST.format(run=_called(project, record["source"]))}
    if not record["dropped"] and not record["files"]:  # no case taken out and no file of a choice: the set as it is
        return None
    from tools.run_journal import derive_state  # the journal is read where a run has a choice

    with as_recorded(root):
        try:
            published = published_set(project, root, state or derive_state(root))
        except (SelectionRefused, KeyError, OSError, TypeError, ValueError, IndexError):
            return {"ignored": IGNORED_FOREIGN}
        if not record["dropped"] and not published.unloaded:  # a write cut short: the record holds only what was about to be written
            return None
        found = _removed(published, record)
        if found is None:
            return {"ignored": IGNORED_FOREIGN}
        try:
            return _offered(project, published, record, *found)
        except (KeyError, OSError, TypeError, ValueError, IndexError):  # a choice that cannot be built is never replaced by the whole set in silence
            return {"broken": BROKEN}


def page_choice(project: Path, root: Path, state: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """What the page of the run says of the written choice: ``None`` where there is none; ``{"note": words}`` for one that is not applied; else the cases the person named
    (with their reasons), the names of all that left the file, its numbers and a mark of the record — a draft the browser kept before it is none of this one."""
    found, record = applied(project, root, state), read_record(project, root)[0]
    named, written = (found or {}).get("named") or {}, (record or {}).get("written")
    mark = digest_bytes(json.dumps([*sorted(named.items()), *([written] if written else [])], ensure_ascii=False).encode("utf-8"))[-8:]  # the same choice made again is another record
    if named:
        held = {"held": found["held"]} if found["held"] else {}  # the cases of the person among them: they stay
        return {"mark": mark, "named": named, **held, "removed": [label for label, _why in found["dropped"]], "kept": found["kept"], "total": found["total"]}
    back = {"mark": mark} if written and not record["dropped"] else {}  # every case is back: the drafts of before the choice are over too
    return {**back, **({"note": words(found)} if found is not None else {})} or None  # the words of the report and of status: a moved project is not told to choose again


def _offered(project: Path, published: Published, record: Mapping[str, Any], dropped: Mapping[str, str | None], removed: Sequence[str]) -> dict[str, Any]:
    """The choice of a record that applies: its files, derived from the published set and held to what lies on the disk, and the numbers and names the words need."""
    data, new, rows = derive(published, removed)
    csv, new_path = csv_path(published), csv_path(published, CHOSEN_NEW)
    if _read(project, published.root, csv) != data or new is not None and _read(project, published.root, new_path) != new:
        return {"broken": BROKEN}
    labels, _mark = page_numbers(published)
    anew = [case_id for case_id in _new_there(published) if case_id not in set(removed)]
    day = None
    if record["source"]:
        from tools.carry import ended_on  # the carry is above this module: loaded where a choice is built

        day = ended_on(project, project / ".pilot-runs" / record["source"])
    total = len(published.document["test_cases"])
    reduced = _of_choice(published.document, removed)
    keyed, stayed, held = _left(published, reduced, rows)
    return {"csv": csv, "new": None if new is None else new_path, "data": data, "whole": derive(published, removed, everything=True)[0] if stayed else data, "new_data": new, "document": reduced,
            "new_document": {**reduced, "test_cases": [case for case in reduced["test_cases"] if case["case_id"] in set(anew)]}, "new_ids": anew,
            "attempt_id": published.attempt_id, "total": total, "kept": total - len(removed) - stayed + held, "stayed": stayed, "keyed_stay": keyed,
            "removed": removed, "named": dict(dropped), "dropped": [[labels[case_id], dropped.get(case_id)] for case_id in removed],
            "titles": {labels[case["case_id"]]: case["title"] for case in published.document["test_cases"] if case["case_id"] in removed}, "restored": [[row["key"], row["row"]] for _case, row in rows], "held": [case_id for case_id, _row in rows], "source": record["source"], "day": day,
            **({"later": LATER.format(run=_called(project, record["later"]))} if record.get("later") else {}),
            **({"again": _again_said(record["again"])} if record.get("again") else {})}


def _by_name(cases: Sequence[Mapping[str, Any]], labels: Mapping[str, str]) -> list[str]:
    return with_titles([labels[case["case_id"]] for case in cases], {labels[case["case_id"]]: case["title"] for case in cases})


def held_out(project: Path, root: Path, state: Mapping[str, Any] | None) -> dict[str, str | None]:
    """Every case the applied choice holds out of the set, as «ТК-n «название»» → why — one carried from an earlier run too; nothing where no choice applies."""
    found = applied(project, root, state) or {}
    rows = found.get("dropped") or ()
    return dict(zip(with_titles([str(label) for label, _why in rows], found.get("titles")), (why for _label, why in rows)))


def ids_held_out(project: Path, root: Path) -> dict[str, str]:
    """``{id: «ТК-n» as its page named it}`` of the cases the applied choice leaves neither in a file of the set of *root* nor in Zephyr, so none of them is counted stale.  A case of the
    person that stays — with a Key in Zephyr as it was, without one in the file with its former text — is not among them.  Nothing where no choice applies."""
    found = applied(project, root, None) or {}
    stays = set(found.get("held") or ())
    return {case_id: label for case_id, (label, _why) in zip(found.get("removed") or (), found.get("dropped") or ()) if case_id not in stays}


def choice_ids(project: Path, root: Path, state: Mapping[str, Any]) -> tuple[dict[str, str | None], dict[str, str | None], list[str]]:
    """``(taken out by the choice made in this run, taken out by a choice carried from an earlier one — each id → why —, the ids taken out here once that are in the file again)``; nothing where
    no record of a choice reads or it is not of this set."""
    record, _unreadable = read_record(project, root)
    if record is None:
        return {}, {}, []
    with as_recorded(root):
        try:
            found = _removed(published_set(project, root, state, csv=False), record)
        except (SelectionRefused, KeyError, OSError, TypeError, ValueError, IndexError):
            return {}, {}, []
    if found is None:
        return {}, {}, []
    dropped = {case_id: found[0].get(case_id) for case_id in found[1]}
    if record["source"]:
        return {}, dropped, []
    return dropped, {}, [case_id for case_id in record.get("returned", ()) if case_id not in dropped]


# ---- a repeat ------------------------------------------------------------------------------------------------------------------------------


def carried_drops(dropped: Mapping[str, str | None], now: Mapping[str, str], carried: Mapping[str, str]) -> dict[str, str | None]:
    """Of the cases taken out of the earlier set (*dropped*), those this set holds as they were carried — by id and digest (*now*, *carried*); a case that is not is a new decision."""
    return {case_id: why for case_id, why in dropped.items() if case_id in now and now[case_id] == carried.get(case_id)}


def taken_out(project: Path, root: Path) -> tuple[dict[str, str], list[str]]:
    """``({case id → its number on the page}, those of them no file to load ever held)`` of the cases the choice of the closed run *root* took out of its set; nothing where no choice stands there."""
    from tools.run_journal import derive_state  # the journal is read where a run has a choice

    record, _unreadable = read_record(project, root)
    if record is None or not record["dropped"]:
        return {}, []
    with as_recorded(root):
        published = published_set(project, root, derive_state(root), csv=False)
        found = _removed(published, record)
        if found is None:
            return {}, []
        labels, _mark = page_numbers(published)
        return {case_id: labels[case_id] for case_id in found[1]}, _never_loaded(published, found[0])


def _stands_here(project: Path, root: Path, run: Path, record: Mapping[str, Any]) -> bool:
    """Whether a requirement of a case the choice of the earlier *run* took out stands word for word in the documents of *root*, whatever their names: a new version under another name, or a
    second document beside the first, is the ground of that choice too; the run of another section is not."""
    from tools.carry import requirement_places  # the carry is above this module: loaded where a choice is built
    from tools.run_journal import derive_state  # the journal is read where a run has a choice

    with as_recorded(run):
        state = derive_state(run)
        document = published_set(project, run, state, csv=False).document
        theirs = requirement_places(run, str(state["attempts"][-1]["attempt_id"]), state)
    dropped = {row["case_id"] for row in record["dropped"]}
    checked = {name for case in document["test_cases"] if case["case_id"] in dropped for name in case["requirement_ids"]}
    ours = derive_state(root)
    here = set().union(*requirement_places(root, str(ours["attempts"][-1]["attempt_id"]), ours).values())
    return any(theirs.get(row["source_requirement_id"], frozenset()) & here for row in document["source_to_canonical_mappings"] if checked.intersection(row["canonical_requirement_ids"]))


def _ended_at(run: Path) -> str:
    """The moment of the last line of the journal of *run*, as the journal writes it."""
    from tools.run_journal import derive_state  # the journal is read where a run has a choice

    with as_recorded(run):
        return str(derive_state(run)["events"][-1]["observed_at"])


def _choice_left_behind(project: Path, root: Path, source: str | None = None) -> str | None:
    """The newest earlier run whose record holds a choice about the documents of *root* — the same documents, or a requirement of a case it took out stands in them (``_stands_here``) — what a
    run that carries nothing says; ``None`` where there is none, and where a newer record of the same documents holds neither a case nor a source: «верни все кейсы» turned the choice
    off.  A file of answers is no other document.  *source*: the run the cases of *root* came from — what is older than it was said there, but for a choice made after it ended."""
    from tools.carry_records import earlier_runs, requested_documents  # the one search of the earlier runs: a test replaces it there

    ours, ended = requested_documents(project, root), None
    for run in earlier_runs(project, root) if ours else []:
        if run.name == source:
            try:
                ended = _ended_at(run)
            except (IndexError, KeyError, OSError, TypeError, ValueError):  # when it ended is not known: what is older is taken for said
                return None
            continue
        if not os.path.lexists(run / RECORD):
            continue
        record, _unreadable = read_record(project, run)
        if record is None or not record["dropped"] and record["source"]:  # unreadable, or it only says a choice did not carry there: looked further
            continue
        if ended is not None and record.get("written", "") <= ended:  # a record of before v1.0 names no moment: it is taken for one that was said
            continue
        try:
            same = requested_documents(project, run) == ours
            told = same or bool(record["dropped"]) and _stands_here(project, root, run, record)
        except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError):
            continue
        if told:
            return run.name if record["dropped"] else None
    return None


def _record_lost(project: Path, root: Path, ours: Published, source: str) -> None:
    """A record with no case that names the run whose choice did not carry here: every place of this run says it."""
    try:
        written, _unreadable = read_record(project, root)  # what a write cut short had recorded stays the package's
        _store(project, root, {**_record(ours, {}, source, {}), "files": (written or {}).get("files", {})})
    except (KeyError, OSError, TypeError, ValueError):
        return


def _written_again(root: Path, attempt_id: str, state: Mapping[str, Any], theirs: Published, dropped: Collection[str], mine: Mapping[str, str]) -> list[str]:
    """Of the cases the choice of *theirs* took out and that did not carry here, those written anew: «ТК-n «название»» of the earlier set.  A word: nothing where a record does not read."""
    from tools.carry import earlier_split  # the carry is above this module: loaded where a choice is built
    from tools.carry_records import recorded_carry  # the same

    if not dropped:
        return []
    try:
        plan = generator_input(project_of(root), root, state, attempt_id, "plan")["digest"]
        recorded = recorded_carry(root, attempt_id, state, plan)
        listed_there = {(case["case_id"], case["digest"]) for row in (recorded or {"batches": ()})["batches"] for case in row["cases"]}
        replaced = set() if recorded is None else set(earlier_split(theirs.document, recorded, {case_id for case_id, digest in mine.items() if (case_id, digest) in listed_there})["replaced"])
        with as_recorded(theirs.root):
            labels, _mark = page_numbers(theirs)
        return _by_name([case for case in theirs.document["test_cases"] if case["case_id"] in replaced & set(dropped)], labels)
    except (KeyError, OSError, TypeError, ValueError):
        return []


def carry_over(run_root: Path, attempt_id: str) -> None:
    """The choice of the earlier run whose cases this run carried — or whose whole set it took — applies here without a new «да», and only to the cases carried
    unchanged; a case written anew is a new decision.  A choice that does not carry is recorded as such, so that the places of this run say it — so is the choice of
    an earlier run on the same documents where this run carries nothing; the publication of the set never fails for it."""
    from tools.carry import carried_from, case_digest, whole_set_source  # the carry is above this module: loaded where a choice is built
    from tools.run_journal import derive_state  # the journal is read where a run has a choice

    try:
        root = Path(run_root).resolve()
        if not any(root.parent.glob("*/" + RECORD)):  # no run of the project holds a choice: no journal is read for one
            return
        project, state = project_of(root), derive_state(root)
        carried = carried_from(root, attempt_id, state)
        source = carried[0] if carried else whole_set_source(root, attempt_id, state)
        source_root = project / ".pilot-runs" / str(source)
        record, unreadable = read_record(project, source_root) if source else (None, False)
        if not unreadable and (record is None or not record["dropped"]):  # no case of an earlier run is here, or no choice stands in that run: a choice left behind is only named
            if left := _choice_left_behind(project, root, source):
                _record_lost(project, root, published_set(project, root, state), left)
            return
        ours = published_set(project, root, state)
    except (AttributeError, KeyError, OSError, TypeError, ValueError, IndexError):
        return  # the set of this run does not read: its own places say what they can
    try:
        with as_recorded(source_root):
            theirs = None if record is None else published_set(project, source_root, derive_state(source_root), csv=False)
            there = None if theirs is None else _removed(theirs, record)
            unloaded = [] if there is None else _never_loaded(theirs, there[0])
        if there is not None:
            mine = {case["case_id"]: case_digest(case) for case in ours.document["test_cases"]}
            unchanged = carried[1] if carried else {case["case_id"]: case_digest(case) for case in theirs.document["test_cases"]}
            inherited = carried_drops(there[0], mine, unchanged)
            removed = in_order(ours.document, list(inherited))
            if inherited and len(removed) < len(mine):
                write_choice(ours._replace(unloaded=tuple(case_id for case_id in unloaded if case_id in inherited)), inherited, removed, source=str(source),
                             later=_choice_left_behind(project, root, str(source)), again=_written_again(root, attempt_id, state, theirs, set(there[0]) - set(inherited), mine))
                return
    except (KeyError, OSError, TypeError, ValueError, IndexError):
        pass  # said below as a choice that did not carry
    _record_lost(project, root, ours, str(source))


# ---- the command -----------------------------------------------------------------------------------------------------------------------------


def choice_files(published: Published) -> dict[str, Path]:
    """The four files a choice may lie in: the CSV of the choice and the one of its cases written anew, and the file by the template of each."""

    scale = [csv_path(published), csv_path(published, CHOSEN_NEW)]
    return {path.name: path for path in [*scale, *(path.with_name(import_name(path.name)) for path in scale)]}


def _known(record: Mapping[str, Any] | None, derived: Mapping[str, bytes], name: str, data: bytes) -> bool:
    """Whether *data* under *name* is the package's: named by the record (every digest it wrote or was about to write) or derived from its choice."""
    return digest_bytes(data) in ((record or {}).get("files") or {}).get(name, []) or derived.get(name) == data


def _claimed(record: Mapping[str, Any], files: Mapping[str, bytes]) -> dict[str, Any]:
    owned = {name: list(digests) for name, digests in record["files"].items()}
    for name, data in files.items():
        if digest_bytes(data) not in owned.setdefault(name, []):
            owned[name].append(digest_bytes(data))
    return {**record, "files": owned}


def _store(project: Path, root: Path, record: Mapping[str, Any]) -> None:
    confined_output.atomic_write_confined_bytes_at_root(project, root, root / RECORD, json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n")


def claim(project: Path, root: Path, files: Mapping[str, bytes]) -> None:
    """Before the package writes under a name of a choice, it records there what it is about to write: a write cut short leaves only files the record knows."""
    record, _unreadable = read_record(project, root)
    if record is not None:
        _store(project, root, _claimed(record, files))


def owns(root: Path, path: Path) -> bool:
    """Whether the file at *path* is one the record of the choice says the package wrote."""
    project = project_of(root)
    record, _unreadable = read_record(project, root)
    lies = _read(project, root, path)
    return record is not None and lies is not None and _known(record, {}, path.name, lies)


def _record(published: Published, dropped: Mapping[str, str | None], source: str | None, files: Mapping[str, list[str]], later: str | None = None, back: bool = False, again: Sequence[str] = (),
            returned: Sequence[str] = ()) -> dict[str, Any]:
    """The record of a choice; ``written`` — when the person made it (none of a choice carried over: nobody decided anything then), ``later`` — an older run whose choice is newer, ``back`` — a case an earlier choice of this run took out is in the file again,
    ``again`` — the cases an earlier run took out whose requirements changed: they are written anew and stand in the file, by their numbers and titles there; ``returned`` — the cases a choice of this run
    took out once that are in the file again, by their ids."""
    return {**({} if source else {"written": utc_now_z()}), **({"later": later} if later else {}), **({"back": True} if back else {}), **({"again": list(again)} if again else {}), **({"returned": list(returned)} if returned else {}),
            "schema_version": "1.0.0", "run": published.root.name, "document_sha256": document_sha256(published.document),
            "dropped": [{"case_id": case_id, "why": dropped[case_id]} for case_id in in_order(published.document, list(dropped))], "unloaded": list(published.unloaded), "source": source,
            "files": dict(files)}


def _busy(name: str) -> SelectionRefused:
    return SelectionRefused("SELECTION_FILE_BUSY", f"файл {name} не записать: он занят другой программой (например, открыт в Excel); закройте его и повторите")


def _foreign(published: Published, path: Path, data: bytes, record: Mapping[str, Any] | None, derived: Mapping[str, bytes]) -> bool:
    """Whether something lies at *path* that is not the package's file: a link or folder, or bytes that are neither the new ones nor the package's."""
    if not os.path.lexists(path):
        return False
    lies = _read(published.project, published.root, path)
    return lies is None or lies != data and not _known(record, derived, path.name, lies)


def _remove(published: Published, names: Sequence[str], record: Mapping[str, Any] | None, derived: Mapping[str, bytes], *, whole: bool = False) -> tuple[list[str], list[str]]:
    """Remove the package's own files *names*: ``(the names left because they are not its own, the names held by another program)``.  *whole*: a file that stays
    leaves every file as it was.  A removal the system forbids is a write that failed (``RUN_WRITE_FAILED``), not a held file."""
    paths, foreign, stuck, gone, forbidden = choice_files(published), [], [], [], None
    for name in names:
        path = paths[name]
        if not os.path.lexists(path):
            continue
        lies = _read(published.project, published.root, path)
        if lies is None or not _known(record, derived, name, lies):
            foreign.append(name)
            continue
        try:
            removed = confined_output.remove_confined_bytes_if_equal(published.project, published.root, path, lies)
        except (OSError, ValueError) as error:
            removed = False
            if isinstance(error, OSError) and not confined_output.is_held(published.project, published.root, path):
                error.filename, error.code, forbidden = str(path), "RUN_WRITE_FAILED", error
        gone += [(path, lies)] if removed else []
        stuck += [] if removed else [name]
    if stuck and whole:
        for path, data in gone:
            confined_output.atomic_write_confined_bytes_at_root(published.project, published.root, path, data)
    if forbidden is not None:
        raise forbidden
    return foreign, stuck


def _previous(published: Published) -> tuple[dict[str, Any] | None, list[str], dict[str, bytes]]:
    """``(the record of the choice before, the cases it takes out, the bytes its files should hold)``; where no record holds them — lost, spoiled, of another set — the choice
    the files themselves show (``_read_back``)."""
    record, _unreadable = read_record(published.project, published.root)
    found = None if record is None or not record["dropped"] else _removed(published, record)
    if found is None:
        return _read_back(published, record) if record is None or record["dropped"] else (record, [], {})
    data, new, _rows = derive(published, found[1])
    derived = {csv_path(published).name: data, **({} if new is None else {csv_path(published, CHOSEN_NEW).name: new})}
    return record, found[1], derived


def _cases_of(data: bytes) -> list[tuple[tuple[str, ...], ...]]:
    """The rows of a CSV of a set, case by case: a case starts at the row that has its name."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    name, found = rows[0].index("Name"), []
    for row in rows[1:]:
        if row[name] or not found:
            found.append([])
        found[-1].append(tuple(row))
    return [tuple(case) for case in found]


def _read_back(published: Published, record: Mapping[str, Any] | None) -> tuple[dict[str, Any] | None, list[str], dict[str, bytes]]:
    """``_previous`` where no record holds the files of a choice: they are the package's only where the CSV of the choice is, byte for byte, what the package builds from
    this set with some of its cases taken out.  Anything else — a file a person changed — stays nobody's of the package, and *record* comes back as it was."""
    path, nothing = csv_path(published), (record, [], {})
    lies = _read(published.project, published.root, path) if os.path.lexists(path) else None
    if lies is None:
        return nothing
    try:
        left, stays = Counter(_cases_of(lies)), _stays(published)
        listed = [case["case_id"] for case in published.document["test_cases"] if key_of(case) not in stays]  # the file of the whole set holds these, in this order
        removed = []
        for case_id, rows in zip(listed, _cases_of(derive(published, [])[0])):
            if left[rows]:
                left[rows] -= 1
            else:
                removed.append(case_id)
        if not removed or len(removed) >= len(published.document["test_cases"]):
            return nothing
        data, new, _rows = derive(published, removed)
    except (csv.Error, IndexError, KeyError, TypeError, ValueError):
        return nothing
    if data != lies:
        return nothing
    files = {path.name: data, **({} if new is None else {csv_path(published, CHOSEN_NEW).name: new})}
    read = _record(published, dict.fromkeys(removed), None, {name: [digest_bytes(value)] for name, value in files.items()})
    if published.by_template is not None:
        files |= published.by_template(_offered(published.project, published, read, dict.fromkeys(removed), removed))
    return _claimed({**read, "files": {**((record or {}).get("files") or {}), **read["files"]}}, files), removed, files


def _asked(published: Published, labels: Mapping[str, str], dropped: Mapping[str, str | None], before: Sequence[str], rows: Sequence[tuple[str, Mapping[str, Any]]]) -> str:
    """«Понял так: …» — what the choice does before it is written."""
    titles = {case["case_id"]: case["title"] for case in published.document["test_cases"]}
    removed = in_order(published.document, list(dropped))
    total = len(titles)
    named = [f"{labels[case_id]} «{shown(titles[case_id])}»" + (f" ({dropped[case_id]})" if dropped.get(case_id) else "") for case_id in removed]
    said = ["Понял так: снять " + (", ".join(named[:LISTED]) + (f" и ещё {len(named) - LISTED}" if len(named) > LISTED else "")) + "."]
    if back := [case_id for case_id in before if case_id not in set(removed)]:
        said.append("Вернутся в файл: " + ", ".join(with_titles([labels[case_id] for case_id in back], {labels[case_id]: titles[case_id] for case_id in back})) + ".")
    keyed, stayed, held = _left(published, _of_choice(published.document, removed), rows)
    said.append(file_words(total - len(removed) - stayed + held, total, stayed, "В файле останется")
                + _restored_words([[row["key"], row["row"]] for _case, row in rows], "останутся", keyed))
    said += losses(requirement_rows(published), set(removed) - {case_id for case_id, _row in rows},  # a case of the person stays: nothing is lost with it
                   reference=read_reference_cases(published.root, published.attempt_id) is not None)
    return " ".join([*said, "Записать? Ответьте «да»."])


def _some_back(record: Mapping[str, Any] | None, dropped: Collection[str]) -> bool:
    """Whether a case the choice before took out is in the file again: who loaded the file before has not got it."""
    if record is None:
        return False
    before = {row["case_id"] for row in record["dropped"]}
    return bool(record.get("back") or before - set(dropped) or not before and not record["source"])


def _returned(record: Mapping[str, Any] | None, dropped: Collection[str]) -> list[str]:
    """The cases once taken out of the set in this run that are in the file again: the person may have sent them to the archive of Zephyr by the advice."""
    if record is None:
        return []
    return sorted(({row["case_id"] for row in record["dropped"]} | set(record.get("returned", ()))) - set(dropped))


def write_choice(published: Published, dropped: Mapping[str, str | None], removed: Sequence[str], source: str | None = None, later: str | None = None, again: Sequence[str] = ()) -> None:
    """Write the files of the choice and, last, its record (the record is what makes it a choice).  Before a file is written its digest is recorded under its
    name, so a write cut short is finished by the next one; only the package's own files are replaced or removed."""
    record, _before, derived = _previous(published)
    data, new, _rows = derive(published, removed)
    paths = choice_files(published)
    files = {csv_path(published).name: data, **({} if new is None else {csv_path(published, CHOSEN_NEW).name: new})}
    for name, value in files.items():
        if _foreign(published, paths[name], value, record, derived):
            raise SelectionRefused("SELECTION_FILE_FOREIGN", f"файл {name} записан не пакетом или изменён после записи: не заменяю")
    name = RECORD
    try:
        _store(published.project, published.root, _claimed(record or _record(published, {}, None, {}), files))
        _left, held = _remove(published, [other for other in paths if other not in files], record, derived, whole=True)  # of the choice before: its files by the template, a second file
        if held:  # a file of the choice before is held open: nothing of the new choice is written
            raise _busy(held[0])
        for name, value in files.items():
            confined_output.atomic_write_confined_bytes_at_root(published.project, published.root, paths[name], value)
        name = RECORD
        _store(published.project, published.root, _record(published, dropped, source, {other: [digest_bytes(value)] for other, value in files.items()}, later, back=_some_back(record, dropped), again=again, returned=_returned(record, dropped)))
    except SelectionRefused:
        raise
    except (OSError, ValueError) as error:
        if getattr(error, "code", None) != "RUN_WRITE_FAILED":
            raise _busy(name) from None
        path = Path(error.filename)
        if confined_output.is_held(published.project, published.root, path):
            raise _busy(path.name) from None
        raise  # a full disk, a forbidden write: the words of the package name the system's reason


def _keep_all(published: Published, yes: bool) -> dict[str, Any]:
    record, before, derived = _previous(published)
    paths = choice_files(published)
    nothing = record is not None and not record["dropped"] and not record["source"] or record is None and not os.path.lexists(published.root / RECORD)
    if nothing and not any(os.path.lexists(path) for path in paths.values()):
        return {"written": False, "already": True}
    if published.unloaded and record is not None and not record["dropped"] and not record["source"] and (applied(published.project, published.root, published.state) or {}).get("csv"):
        return {"written": False, "already": True}  # every case is back, and its files stand
    if not yes:
        labels, _mark = page_numbers(published)
        back = f" Вернутся в файл: {', '.join(labels[case_id] for case_id in before)}." if before else ""
        return {"written": False, "human_summary": f"Понял так: вернуть все кейсы.{back} Записать? Ответьте «да»."}
    if published.unloaded:  # back in the set but not in Zephyr: the second file of the choice holds them beside the cases written anew
        write_choice(published, {}, [])
        return {"written": True, "left": []}
    order = list(paths)[::-1]  # the files by the template first, the CSV of the choice last; the record after all of them
    foreign, held = _remove(published, order, record, derived, whole=True)
    if held:
        return {"written": False, "human_summary": f"Не убрал {', '.join(held)}: файл занят другой программой (например, открыт в Excel). Закройте его и повторите «верни все кейсы»."}
    lies = published.root / RECORD
    if record is not None or not os.path.lexists(lies) or _read(published.project, published.root, lies) is not None:
        # written with no case and no source: a later run that carries nothing must not tell of an older choice, and a lost record is not asked for again
        _store(published.project, published.root, _record(published, {}, None, {}, returned=_returned(record, ())))
    return {"written": True, "left": foreign}


def _refuse_moved(project: Path, run_id: str) -> None:
    if len(run_id) == 32 and set(run_id) <= _HEX and run_project_move(project, Path(project).resolve() / ".pilot-runs" / run_id) is not None:
        raise SelectionRefused("SELECTION_PROJECT_MOVED", "прогон сделан в другой папке: выбор меняется только там или в новом прогоне")


# Public names for the command ``select`` (``run_pipeline``): the same objects under names without an underscore.
asked_first = _asked
cases_word, of_cases_word, restored_words = _cases, _of_cases, _restored_words  # and ``file_words``
keep_every, previous_choice = _keep_all, _previous
not_accepted, refuse_moved = _not_accepted, _refuse_moved
