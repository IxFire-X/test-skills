"""v0.11 В1: the choice a person makes after a run is closed — cases taken out of the accepted set.  The journal and the set the review accepted are not touched:
the choice is a record of its own, ``<run>/selection.json``, and the files built from it beside the set.  Only subtraction: the CSV of a choice is the CSV of the
published set without the cases taken out (a case of the CSV of the person stays as that CSV had it), and it is derived again from the published set before it
is offered (``applied``).  The record names which cases and why; no byte of a file comes from it, so a changed record can only take a case out, and the words
that offer the file name every case taken out."""
from __future__ import annotations

import json
import os
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Collection, Mapping, NamedTuple, Sequence

from tools import confined_output
from tools.canonical_document import document_sha256
from tools.digests import digest_bytes
from tools.doc_sections import is_answers_file
from tools.run_journal import check_kind
from tools.revision_selection import subtract
from tools.selection_line import WHY, Choice, SelectionRefused, parse_drop, parse_line

RECORD = "selection.json"
MAX_RECORD = 200_000  # bytes; a choice of 300 cases is about 30 000
# not the start of the name of the second file of a repeat (``carry.NEW_ONLY``): that one is found by its name; no longer than «выбор-нов», so the file by the template
# of the longest name of a document fits under ``confined_output.LONGEST_BELOW_ROOT``
CHOSEN, CHOSEN_NEW = "выбор", "выбор-нов"
LISTED = 12  # cases named one by one in the words, the rest are counted
TITLE = 80  # characters of a title or a number of a requirement in the words
_HEX = frozenset("0123456789abcdef")

IGNORED_UNREADABLE = "Запись выбора не читается и не применена: в файле все кейсы. Выберите кейсы заново."
IGNORED_FOREIGN = "Запись выбора не от этого набора и не применена: в файле все кейсы. Выберите кейсы заново."
LOST = "Выбор прошлого прогона ({run}) в этот набор не перенесён: в файле все кейсы. Чтобы убрать их снова, назовите кейсы."
BROKEN = "Файл с выбором не тот, что записал пакет: не грузите его. Удалите или переименуйте его и выберите кейсы заново."
MOVED = "Выбор меняется только в той папке, где сделан прогон, или в новом прогоне."  # of a moved project: no command of a choice works there


def shown(text: object, limit: int = TITLE) -> str:
    """A title or a number as the words say it: one line, no mark that turns the text or hides in it, cut at *limit*."""
    seen = "".join("" if unicodedata.category(sign) == "Cf" else " " if unicodedata.category(sign).startswith("C") else sign for sign in str(text))
    line = " ".join(seen.split())
    return line if len(line) <= limit else line[:limit - 1] + "…"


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
        return self.receipt.get("mode_b") is True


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
    from tools.orchestrate_test_case_revision import published_csv_of, published_dir  # the review is above this module: loaded where a choice is read
    from tools.effective_canonical import read_effective_canonical_if_present  # the set a run published: read where a choice is read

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
        resaved = csv and lies != published_csv_of(root, attempt_id, document, receipt)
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


def derive(published: Published, removed: Sequence[str]) -> tuple[bytes, bytes | None, list[tuple[str, Mapping[str, Any]]]]:
    """``(the CSV of the choice, the CSV of its cases that are new to Zephyr or None, the rows of the person's cases that stay as their CSV had them)`` — from the
    published set and the numbers taken out, nothing else."""
    from tools.carry import new_only_csv  # the carry and the files of a set are above this module: loaded where a choice is built
    from tools.case_projections import restored_csv  # the files of a set: loaded where a choice is built
    from tools.orchestrate_test_case_revision import dropped_rows, restored_tail  # the review is above this module: loaded where a choice is read or built
    from tools.publish_test_case_bundle import build_bundle  # the files of a set: loaded where a choice is built

    profile = published.receipt["csv_profile"]
    rows = dropped_rows(published.root, published.attempt_id, published.document, removed)
    data = (build_bundle(_of_choice(published.document, removed), profile, naming=published.naming, setup_shown=published.setup_shown,
                         mode_b=published.mode_b).csv_bytes
            + restored_tail(published.root, published.attempt_id) + restored_csv([row for _case, row in rows]))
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


def losses(rows: Sequence[tuple[str, Sequence[tuple[str, Sequence[str]]]]], removed: Sequence[str] | set[str]) -> list[str]:
    """What *removed* cases take with them, in words: loud, the last check of a refusal or a border of a requirement; then the requirements left with no case."""
    gone, lost = lost_checks(rows, removed)
    said = []
    for kind, what in (("neg", "проверки отказа"), ("edge", "проверки границы")):
        if len(lost[kind]) == 1:
            (name, had), = lost[kind]
            said.append(f"У требования {name} не останется {what}" + (" — эта была единственной." if had == 1 else "."))
        elif lost[kind]:
            said.append(f"У требований {', '.join(name for name, _had in lost[kind])} не останется {what}.")
    return [*said, *([f"Без кейсов совсем: {', '.join(gone)}."] if gone else [])]


def requirement_rows(published: Published) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    from tools import pult  # the choice is read where one is there
    from tools.requirement_lines import receipt_documents, run_views  # the documents of a run: read where the losses are said

    return pult.requirement_cases(published.document, receipt_documents(published.root, published.attempt_id, published.state), run_views(published.root))


def listed(rows: Sequence[Sequence[str | None]]) -> str:
    names = [str(name) + (f" ({why})" if why else "") for name, why in rows]
    return ", ".join(names[:LISTED]) + (f" и ещё {len(names) - LISTED}" if len(names) > LISTED else "")


def _restored_words(rows: Sequence[Sequence[Any]], stay: str = "остались") -> str:
    if not rows:
        return ""
    named = ", ".join(f"Key {shown(key)} (строка {number})" if key else f"строка {number}" for key, number in rows)
    return f" Кейсы из вашего CSV {stay} в файле прежним текстом: {named}. Пакет ваши кейсы не убирает: лишний удалите в самом Zephyr."


def _cases(count: int) -> str:
    """«181 кейс», «182 кейса», «185 кейсов»."""
    from tools.publish_test_case_bundle import plural  # the word of a number, as the other lines of the report have it: loaded where the words are made

    return plural(count, "кейс", "кейса", "кейсов")


def _of_cases(count: int) -> str:
    """After «из»: «из 181 кейса», «из 182 кейсов»."""
    return "кейса" if count % 10 == 1 and count % 100 != 11 else "кейсов"


def words(found: Mapping[str, Any]) -> str:
    """What a place that offers the file of a choice says of it: every case taken out, how many are in the file, the way back — none in a moved project."""
    if "ignored" in found or "broken" in found or "lost" in found:
        said = str(found.get("ignored") or found.get("broken") or found["lost"])
        return f"{said.split('. ')[0].removesuffix('.')}. {MOVED}" if found.get("moved") else said  # the first sentence is the fact, the rest the advice
    if not found["dropped"]:
        return f"Возвращены все кейсы, снятые в прошлый раз. В файле {found['kept']} из {found['total']} {_of_cases(found['total'])}.{_restored_words(found['restored'])}"
    head = f"Как в прошлый раз (прогон {found['source'][:8]}{', ' + found['day'] if found.get('day') else ''}), сняты" if found["source"] else "Сняты вами"
    back = MOVED if found.get("moved") else "Вернуть — «верни все кейсы»."
    return f"{head}: {listed(found['dropped'])}. В файле {found['kept']} из {found['total']} {_of_cases(found['total'])}. {back}{_restored_words(found['restored'])}"


def choice_key(found: Mapping[str, Any]) -> dict[str, Any]:
    """What ``zephyr_file`` says of the choice of a run: its state, the words every place says of it, and the numbers of the files."""
    state = next((name for name in ("ignored", "broken", "lost") if name in found), "applied")
    numbers = {} if state != "applied" else {"kept": found["kept"], "total": found["total"], "carried": bool(found["source"]), "new": len(found["new_ids"]),
                                             "new_file": None if found["new"] is None else found["new"].name}
    return {"state": state, "words": words(found), **numbers}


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


def _closed_record(record: Any) -> bool:
    """Whether *record* holds exactly the fields of the package, each of its kind."""
    return (isinstance(record, dict) and set(record) == {"schema_version", "run", "document_sha256", "dropped", "unloaded", "source", "files"}
            and record["schema_version"] == "1.0.0" and isinstance(record["unloaded"], list) and all(isinstance(item, str) for item in record["unloaded"]) and isinstance(record["run"], str) and isinstance(record["document_sha256"], str)
            and (record["source"] is None or isinstance(record["source"], str) and len(record["source"]) == 32 and set(record["source"]) <= _HEX)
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
        from tools.run_store import run_project_move  # the store of the runs: loaded where a choice is read

        if run_project_move(project, root) is not None:
            found["moved"] = True
    return found


def _applied(project: Path, root: Path, state: Mapping[str, Any] | None) -> dict[str, Any] | None:
    record, unreadable = read_record(project, root)
    if record is None:
        return {"ignored": IGNORED_UNREADABLE} if unreadable else None
    if not record["dropped"] and record["source"]:  # the choice of an earlier run did not carry
        return {"lost": LOST.format(run=record["source"][:8])}
    if not record["dropped"] and not record["files"]:  # no case taken out and no file of a choice: the set as it is
        return None
    from tools.model_records import as_recorded  # the journal is read where a run has a choice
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
    found = applied(project, root, state)
    if found is None:
        return None
    if not found.get("named"):  # not applied, or every case is back
        return {"note": words(found)}  # the words of the report and of status: a moved project is not told to choose again
    mark = digest_bytes(json.dumps(sorted(found["named"].items()), ensure_ascii=False).encode("utf-8"))[-8:]
    return {"mark": mark, "named": found["named"], "removed": [label for label, _why in found["dropped"]], "kept": found["kept"], "total": found["total"]}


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
    return {"csv": csv, "new": None if new is None else new_path, "data": data, "new_data": new, "document": reduced,
            "new_document": {**reduced, "test_cases": [case for case in reduced["test_cases"] if case["case_id"] in set(anew)]}, "new_ids": anew,
            "attempt_id": published.attempt_id, "total": total, "kept": total - len(removed) + len({case_id for case_id, _row in rows}),
            "removed": removed, "named": dict(dropped), "dropped": [[labels[case_id], dropped.get(case_id)] for case_id in removed],
            "restored": [[row["key"], row["row"]] for _case, row in rows], "source": record["source"], "day": day}


# ---- a repeat ------------------------------------------------------------------------------------------------------------------------------


def carried_drops(dropped: Mapping[str, str | None], now: Mapping[str, str], carried: Mapping[str, str]) -> dict[str, str | None]:
    """Of the cases taken out of the earlier set (*dropped*), those this set holds as they were carried — by id and digest (*now*, *carried*); a case that is not is a new decision."""
    return {case_id: why for case_id, why in dropped.items() if case_id in now and now[case_id] == carried.get(case_id)}


def _choice_left_behind(project: Path, root: Path, source: str | None = None) -> str | None:
    """The newest earlier run on the documents of *root* whose record holds a choice — what a run that carries nothing says; ``None`` where there is none, and where a
    newer record of those documents holds neither a case nor a source: «верни все кейсы» turned the choice off.  A file of answers is no other document.  *source*: the run the
    cases of *root* came from — what is older than it was said there."""
    from tools.carry import earlier_runs  # the one search of the earlier runs: above this module
    from tools.run_scan import relative_to_project  # a path as the person typed it: above this module

    def documents(run: Path) -> list[str]:
        request = json.loads(_read(project, run, run / "run-manifest.json") or b"{}").get("scan_request") or {}  # read as the scan compares requests: a moved run too
        return sorted(path for item in request.get("docs") or [] if not is_answers_file(path := relative_to_project(project, item)))

    ours = documents(root)
    for run in earlier_runs(project, root) if ours else []:
        if run.name == source:
            return None
        if not os.path.lexists(run / RECORD):
            continue
        record, _unreadable = read_record(project, run)
        if record is None or not record["dropped"] and record["source"]:  # unreadable, or it only says a choice did not carry there: looked further
            continue
        try:
            same = documents(run) == ours
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            continue
        if same:
            return run.name if record["dropped"] else None
    return None


def _record_lost(project: Path, root: Path, ours: Published, source: str) -> None:
    """A record with no case that names the run whose choice did not carry here: every place of this run says it."""
    try:
        written, _unreadable = read_record(project, root)  # what a write cut short had recorded stays the package's
        _store(project, root, {**_record(ours, {}, source, {}), "files": (written or {}).get("files", {})})
    except (KeyError, OSError, TypeError, ValueError):
        return


def carry_over(run_root: Path, attempt_id: str) -> None:
    """The choice of the earlier run whose cases this run carried — or whose whole set it took — applies here without a new «да», and only to the cases carried
    unchanged; a case written anew is a new decision.  A choice that does not carry is recorded as such, so that the places of this run say it — so is the choice of
    an earlier run on the same documents where this run carries nothing; the publication of the set never fails for it."""
    from tools.carry import carried_from, case_digest, whole_set_source  # the carry is above this module: loaded where a choice is built
    from tools.model_records import as_recorded  # the journal is read where a run has a choice
    from tools.run_journal import derive_state  # the journal is read where a run has a choice
    from tools.run_store import project_of  # the store of the runs: the same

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
                write_choice(ours._replace(unloaded=tuple(case_id for case_id in unloaded if case_id in inherited)), inherited, removed, source=str(source))
                return
    except (KeyError, OSError, TypeError, ValueError, IndexError):
        pass  # said below as a choice that did not carry
    _record_lost(project, root, ours, str(source))


# ---- the command -----------------------------------------------------------------------------------------------------------------------------


def choice_files(published: Published) -> dict[str, Path]:
    """The four files a choice may lie in: the CSV of the choice and the one of its cases written anew, and the file by the template of each."""
    from tools.zephyr_template_export import import_name  # the export is above this module: loaded where the names of its files are asked for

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
    from tools.run_store import project_of  # the store of the runs: loaded where a choice is read

    project = project_of(root)
    record, _unreadable = read_record(project, root)
    lies = _read(project, root, path)
    return record is not None and lies is not None and _known(record, {}, path.name, lies)


def _record(published: Published, dropped: Mapping[str, str | None], source: str | None, files: Mapping[str, list[str]]) -> dict[str, Any]:
    return {"schema_version": "1.0.0", "run": published.root.name, "document_sha256": document_sha256(published.document),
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
    """``(the record of the choice before, the cases it takes out, the bytes its CSV files should hold)``."""
    record, _unreadable = read_record(published.project, published.root)
    found = None if record is None or not record["dropped"] else _removed(published, record)
    if found is None:
        return record, [], {}
    data, new, _rows = derive(published, found[1])
    derived = {csv_path(published).name: data, **({} if new is None else {csv_path(published, CHOSEN_NEW).name: new})}
    return record, found[1], derived


def _asked(published: Published, labels: Mapping[str, str], dropped: Mapping[str, str | None], before: Sequence[str], rows: Sequence[tuple[str, Mapping[str, Any]]]) -> str:
    """«Понял так: …» — what the choice does before it is written."""
    titles = {case["case_id"]: case["title"] for case in published.document["test_cases"]}
    removed = in_order(published.document, list(dropped))
    total = len(titles)
    named = [f"{labels[case_id]} «{shown(titles[case_id])}»" + (f" ({dropped[case_id]})" if dropped.get(case_id) else "") for case_id in removed]
    said = ["Понял так: снять " + (", ".join(named[:LISTED]) + (f" и ещё {len(named) - LISTED}" if len(named) > LISTED else "")) + "."]
    if back := [case_id for case_id in before if case_id not in set(removed)]:
        said.append("Вернутся в файл: " + ", ".join(labels[case_id] for case_id in back) + ".")
    said.append(f"В файле останется {total - len(removed) + len({case_id for case_id, _row in rows})} из {total} кейсов." + _restored_words([[row["key"], row["row"]] for _case, row in rows], "останутся"))
    said += losses(requirement_rows(published), set(removed))
    return " ".join([*said, "Записать? Ответьте «да»."])


def write_choice(published: Published, dropped: Mapping[str, str | None], removed: Sequence[str], source: str | None = None) -> None:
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
        _store(published.project, published.root, _record(published, dropped, source, {other: [digest_bytes(value)] for other, value in files.items()}))
    except SelectionRefused:
        raise
    except (OSError, ValueError) as error:
        if getattr(error, "code", None) != "RUN_WRITE_FAILED":
            raise _busy(name) from None
        path = Path(error.filename)
        if confined_output.is_held(published.project, published.root, path):
            raise _busy(path.name) from None
        raise  # a full disk, a forbidden write: the words of the package name the system's reason


def _edited_words(published: Published, path: str) -> str:
    """What is said where the file to load is the one a person saved anew: the package does not touch it, and the review has not seen what was changed."""
    same = published.resaved and path == published.full.relative_to(published.project).as_posix()
    return " Этот файл изменён после записи: ваши правки в нём ревью не видело." if same else ""


def _keep_all(published: Published, yes: bool) -> dict[str, Any]:
    record, before, derived = _previous(published)
    paths = choice_files(published)
    shown_path = published.full.relative_to(published.project).as_posix()
    nothing = record is not None and not record["dropped"] and not record["source"] or record is None and not os.path.lexists(published.root / RECORD)
    if nothing and not any(os.path.lexists(path) for path in paths.values()):
        return {"written": False, "human_summary": f"Все кейсы и так в файле — грузите {shown_path}.{_edited_words(published, shown_path)}"}
    if published.unloaded and record is not None and not record["dropped"] and not record["source"] and (applied(published.project, published.root, published.state) or {}).get("csv"):
        return {"written": True, "left": []}  # every case is back already, and its files stand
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
    if record is not None:  # kept, with no case and no source: a later run that carries nothing must not tell of an older choice
        _store(published.project, published.root, _record(published, {}, None, {}))
    elif (lies := _read(published.project, published.root, published.root / RECORD)) is not None:
        confined_output.remove_confined_bytes_if_equal(published.project, published.root, published.root / RECORD, lies)
    return {"written": True, "left": foreign}


def _file_to_load(published: Published) -> tuple[str, str]:
    """``(the file the person loads now, the words of a file by the template that is not there)`` — where the project has a template, the file by it is built
    here, so the person need not ask for it; the decision of the file is ``zephyr_file``'s, as in every place."""
    from tools.zephyr_template_export import ZephyrTemplateError, export_import_csv, files_to_load, not_built_words, template_is_set, zephyr_file  # the export is above this module: loaded where a file by the template is built or named

    project, root = published.project, published.root
    if template_is_set(project):
        chosen = csv_path(published) if csv_path(published).is_file() else published.full
        try:
            export_import_csv(project, root.name, chosen)
        except (ZephyrTemplateError, KeyError, OSError, TypeError, ValueError):
            pass  # the state below says it is not built and how to build it
    found = zephyr_file(project, root, published.full)
    if found is None:
        return published.full.relative_to(project).as_posix(), ""
    return files_to_load(found)[0], f" {not_built_words(found, str, found.get('command'))}" if found["state"] == "set" else ""


def _said_of_a_repeat(published: Published, manifest: Mapping[str, Any]) -> str | None:
    """The line of ``finish`` and ``status`` for a run that took cases of an earlier one: which of its two files to load depends on whether the earlier set is in Zephyr; None for any other run."""
    from tools.carry import carries, whole_set_source  # above this module: loaded by the command
    from tools.run_facts import run_outcome_facts  # the same

    if not carries(published.root, published.attempt_id, published.state) and not whole_set_source(published.root, published.attempt_id, published.state):
        return None
    return run_outcome_facts(published.project, published.root, published.attempt_id, manifest, published.state, True).get("human_summary")


def _refuse_moved(project: Path, run_id: str) -> None:
    from tools.run_store import run_project_move  # the store of the runs: loaded by the command

    if len(run_id) == 32 and set(run_id) <= _HEX and run_project_move(project, Path(project).resolve() / ".pilot-runs" / run_id) is not None:
        raise SelectionRefused("SELECTION_PROJECT_MOVED", "прогон сделан в другой папке: выбор меняется только там или в новом прогоне")


def _unnamed_run(project: Path, choice: Choice | None) -> str:
    """The run of a choice given without one: the run the line of the page names, else the newest closed run of cases with an accepted set."""
    from tools.model_records import as_recorded  # the journal is read where a run has a choice
    from tools.run_pipeline import read_run_coordinate  # the one reader of a run of a command: above this module
    from tools.run_store import run_roots  # the runs of the project: listed where none is named

    if choice is not None and choice.run is not None:  # the person's own words name the run: nothing is guessed beside them
        named = [root.name for root in run_roots(project) if len(root.name) == 32 and root.name.startswith(choice.run)]
        if len(named) != 1:
            raise SelectionRefused("SELECTION_OTHER_RUN", "прогона из этой строки в проекте нет")
        return named[0]
    from tools.open_runs import closed_cases  # above this module

    for run_id in closed_cases(project):
        _refuse_moved(project, run_id)
        root, _run, state = read_run_coordinate(project, run_id)
        try:
            with as_recorded(root):
                published_set(project, root, state, csv=False)
        except SelectionRefused:
            continue
        return run_id
    raise SelectionRefused("SELECTION_NO_RUN", "в проекте нет закрытого прогона «Только кейсы» с принятым набором")


def select(project: Path, run_id: str | None, *, line: str | None = None, drop: str | None = None, keep_all: bool = False, yes: bool = False) -> dict[str, Any]:
    """``select`` of the pipeline: read the choice (the line of the page, the numbers of a phrase or «keep all»), say what it does and, with ``yes``, write it."""
    from tools.model_records import as_recorded  # the journal is read where a run has a choice
    from tools.names import PROFILE_CASES_ONLY  # the profile of a run: read by the command only
    from tools.run_pipeline import read_run_coordinate  # the one reader of a run of a command: above this module

    choice = None if keep_all else parse_line(line) if line is not None else parse_drop(drop or "")
    run_id = run_id or _unnamed_run(project, choice)
    _refuse_moved(project, run_id)
    root, run, state = read_run_coordinate(project, run_id)
    if check_kind(run["manifest"]):
        raise _not_accepted()  # a check run accepts nothing: it has no set to choose from
    if run["manifest"]["policy_profile"] != PROFILE_CASES_ONLY:
        raise SelectionRefused("SELECTION_MODE", "выбор кейсов пока только для «Только кейсы»")
    if not state["attempts"] or state["attempts"][-1]["state"] != "TERMINAL":
        raise SelectionRefused("SELECTION_NOT_CLOSED", "прогон ещё не закрыт: сначала finish")
    with as_recorded(root):  # a closed run is read as it was recorded, as its export reads it
        published = published_set(project, root, state)
        if choice is None:
            answer = _keep_all(published, yes)
        else:
            labels, mark = page_numbers(published)
            total = len(published.document["test_cases"])
            if choice.run is not None:
                if choice.run != root.name[:8]:
                    raise SelectionRefused("SELECTION_OTHER_RUN", "это строка другого прогона")
                if choice.mark != mark or choice.total != total - len(choice.drop):
                    raise SelectionRefused("SELECTION_OTHER_SET", "набор изменился после того, как открыта страница")
            if choice.run is not None and not choice.drop:  # «весь основной набор» of the page: every case back, as «keep all»
                choice, answer = None, _keep_all(published, yes)
            else:
                dropped = resolve(published.document, labels, choice)
                removed = in_order(published.document, list(dropped))
                answer = {"dropped": [labels[case_id] for case_id in removed], "written": yes}
                if not yes:
                    _record, before, _derived = _previous(published)
                    rows = derive(published, removed)[2]
                    run_said = "" if choice.run is not None else f"Прогон {root.name[:8]}, в наборе {total} {_cases(total)}. "  # a phrase carries no mark of the page: the human sees which run it is
                    return {**answer, "run_id": run_id, "waiting_for": "human", "human_summary": run_said + _asked(published, labels, dropped, before, rows)}
                write_choice(published, dropped, removed)
    if not answer["written"]:
        if not yes and choice is None and line is None and "Записать?" in answer["human_summary"]:  # «keep all» of a phrase: it asks, and names its run
            answer = {**answer, "waiting_for": "human", "human_summary": f"Прогон {root.name[:8]}. {answer['human_summary']}"}
        return {**answer, "run_id": run_id}
    path, not_built = _file_to_load(published)
    beside = ""
    if published.resaved and path != published.full.relative_to(project).as_posix():
        from tools.zephyr_template_export import resaved_words  # as ``_file_to_load``

        beside = f" {resaved_words([published.full.name])}"
    beside += _edited_words(published, path)
    with as_recorded(root):
        repeat = _said_of_a_repeat(published, run["manifest"])
        found = applied(project, root, state)
    if choice is None:
        left = answer.pop("left", None)
        kept = f" Изменённые руками файлы не трогаю: {', '.join(left)}." if left else ""
        return {**answer, "run_id": run_id, "file": path,
                "human_summary": f"Все кейсы снова в файле. {repeat}{beside}{kept}" if repeat else f"Все кейсы снова в файле — грузите {path}.{not_built}{beside}{kept}"}
    if not found or "csv" not in found:
        raise SelectionRefused("SELECTION_FILE_FOREIGN", "файл выбора не записался тем, что собрал пакет")
    if repeat:
        return {**answer, "run_id": run_id, "file": path, "human_summary": f"Готово. {repeat}{beside}"}
    return {**answer, "run_id": run_id, "file": path, "human_summary": (f"Готово: сняты {listed(found['dropped'])}, в файле {found['kept']} из {found['total']} {_of_cases(found['total'])} — грузите {path}."
                                                      f"{not_built}{beside} Набор, принятый ревью, не изменён. Вернуть — «верни все кейсы».{_restored_words(found['restored'])}")}
