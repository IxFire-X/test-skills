"""One document by sections, one request: where the runs stand, and one Zephyr CSV of them.

``python -m tools.assemble_sections --project <abs> --doc <path>`` reads the runs of the project (their journals) and says, for each section the document is told
apart by (the sections ``ready`` names), whether a run has passed it (closed, its set published and its CSV the one the receipt of the publication stands for),
has no CSV (``UNREVIEWED``, rejected, not closed — with the code) or was not started; a passed section edited since is ``changed`` and the line ``changed``
says so.  Nothing is written.
A section belongs to one run, the newest that has a CSV of it: of an older run that took more than the section — several of them, or the whole file — the cases of the section are left out,
and so are a case on this and another section the newer run wrote again under the same name, and one where a requirement of the section it checks has changed (``left_out`` names those: the file lacks their checks until their sections are run again).
With ``--write`` — or with ``--run <id>`` (once for each run, in the order of the CSV) — the CSVs of the runs are put into one: one header, the records of every
run in order, byte for byte as published (of runs named by ``--run`` every record: what two of them hold of one section is said in ``both``, with who loads which file then, and what was edited since a run in ``changed``).  It lies, with the summary (numbers, codes, run ids and the sections as the scans recorded them — no text of a case or
of a requirement), in ``<last run>/assembled/``.  The files of the runs never change.  Where the settings name the template of Zephyr, the file to load is made the same way of
the files by the template of the runs (one that has none yet gets it by its own export, as ``finish`` makes it): ``output`` is that file, ``fields`` says what stands in it.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, NamedTuple, Sequence

from tools import run_lock, run_store
from tools.fixes import fix_for
from tools.json_cli import JsonArgumentParser
from tools.names import GAP_WORDS, shown
from tools.run_lock import JournalRefusal
from tools.run_store import relative_to_project, run_roots
from tools.secret_rules import shown_words
from tools.zephyr_csv import STAYED, for_zephyr, nothing_to_load, records as _records

_BOM = b"\xef\xbb\xbf"
_HINTS = {
    "ASSEMBLE_ARGUMENTS": "--doc <документ> (где мы; с --write — сборка по разделам документа) или --run <id> … --write (сборка названных прогонов)",
    "ASSEMBLE_DOC": "--doc — Markdown-файл внутри проекта, обычный файл в UTF-8",
    "ASSEMBLE_SECTIONS_MISSING": "разделы без прогона: проведи по ним прогоны (scan --docs путь#Раздел …) и повтори; собрать только то, что есть, — явным списком --run",
    "ASSEMBLE_NOTHING": "ни у одного прогона нет CSV для Zephyr: сводка называет причину по каждому",
    "ASSEMBLE_CSV_MISMATCH": "CSV прогона не тот, что опубликован, или шапки прогонов разные: ничего не правь руками; повтори `submit --stage tc-reviewer:canonical` прогона, а если прогон испорчен — проведи его заново",
    "ASSEMBLE_CONFLICT": "в <прогон>/assembled/ уже лежит другой файл с таким именем (путь — в сообщении): покажи этот путь человеку — переименовать или удалить файл, если он больше не нужен, может только он",
    "ASSEMBLE_RUN": "прогон не читается (занят другой командой или повреждён): подожди и повтори, id берётся из вывода scan",
    "ASSEMBLE_RUN_UNREADABLE": "часть прогонов проекта не читается (заняты или повреждены): раздел, который такой прогон покрывал, нельзя считать не начатым; подожди и повтори, повреждённый прогон проведи заново",
}


class AssembleRefused(ValueError):
    def __init__(self, code: str, detail: str = "", hint: str | None = None) -> None:
        self.code, self.hint = code, hint or _HINTS[code]
        super().__init__(f"{code}: {detail or self.hint}")


_LINK_HINT = ("на месте файла в <прогон>/assembled/ лежит ссылка (junction) или папка: код её не открывал и ничего туда не записал; "
              "агент ничего не правит — человек удаляет её (путь — в сообщении) и повторяет ту же команду")


def _already_there(root: Path, target: Path, payload: bytes) -> bool:
    """Whether the file is already there with these bytes; anything else on its place is a refusal (a link or a folder is not opened)."""
    if not (target.is_symlink() or target.exists()):
        return False
    if target.is_symlink() or not target.is_file():
        raise AssembleRefused("ASSEMBLE_CONFLICT", str(target), _LINK_HINT)
    if run_store.input_file(target, root).read_bytes() != payload:
        raise AssembleRefused("ASSEMBLE_CONFLICT", str(target))
    return True


def _numbers(root: Path, attempt_id: str) -> dict[str, Any]:
    """The few numbers of the review the summary keeps, recomputed from the journal by the functions of the report — the report file of a run is no
    source; numbers, codes and the names of the classes, never a line of text."""
    from tools import review_canaries
    from tools.orchestrate_test_case_revision import acceptance_summary

    answer = acceptance = None
    with contextlib.suppress(KeyError, OSError, TypeError, ValueError):  # as in the report: what cannot be read gives no numbers
        answer = review_canaries.recorded_answer(root, attempt_id)
        acceptance = acceptance_summary(root, attempt_id, answer)
    if answer is None:  # before the answer of the review there are none
        return {}
    found: dict[str, Any] = {key: acceptance[key] for key in ("generated", "accepted", "outcome")} if acceptance else {}
    canaries = review_canaries.summary(root, attempt_id, answer)
    if canaries["caught"] is not None:
        found["canaries"] = {"seeded": canaries["seeded"], "caught": canaries["caught"], "missed_classes": canaries.get("missed_classes", [])}
    return found


def _facts(project: Path, run_id: str, *, numbers: bool = False) -> dict[str, Any]:
    """What one run says by its journal: its ``--docs``, the CSV of its accepted set — read where the publication was and compared with what its receipt stands for — or why it has none;
    ``numbers``: those of its review too, for the summary."""
    from tools import accepted_set, run_closure
    from tools.orchestrate_test_case_revision import published_csv_of, saved_again, stays_in_zephyr
    from tools.open_runs import read_run_coordinate as _read_run_coordinate

    try:
        root, _run, state = _read_run_coordinate(project, run_id)
        manifest = run_store.read_run(root)["manifest"]
        docs = [str(item) for item in (manifest.get("scan_request") or {}).get("docs") or []]
    except JournalRefusal:  # a busy run or a damaged journal says so, by its own code
        raise
    except Exception:  # noqa: BLE001 - any other run that cannot be read is one answer
        raise AssembleRefused("ASSEMBLE_RUN", run_id) from None
    from tools.run_journal import check_kind  # read with the manifest; lazy, as the journal is read by this command only

    fact: dict[str, Any] = {"run_id": run_id, "docs": docs, "started": str(state["events"][0]["observed_at"]), "csv": None, "code": None, "titles": [], "names": [],
                            "check": bool(check_kind(manifest))}
    if state["attempts"]:  # what tells whether the document was edited since
        fact.update(root=str(root), baseline=str(state["attempts"][-1].get("baseline_digest")))
    if not state["attempts"] or state["attempts"][-1]["state"] != "TERMINAL":
        return {**fact, "code": "NOT_CLOSED"}
    from tools.model_records import as_recorded  # a closed run is read as it was recorded (like its report): a file of the project edited since is no part of it; lazy: read by this command only

    attempt = str(state["attempts"][-1]["attempt_id"])
    with as_recorded(root):
        try:
            effective = accepted_set.read_effective_canonical_if_present(root, attempt)
            result = run_closure.read_terminal_result(root, attempt)
        except (OSError, ValueError, KeyError):
            return {**fact, "code": "RUN_DAMAGED"}
        if not effective:
            return {**fact, "code": str(result.get("reason_code") or result.get("completion") or "NO_ACCEPTED_SET"), **(_numbers(root, attempt) if numbers else {})}
        receipt, document = effective["effective_bundle_receipt"], effective["document"]
        accepted = document  # what the review left without a case; what the person took out is said by the choice
        try:  # the set is the one the journal published; its CSV is the file of the publication, and what is taken is what the set and its tail of the human's cases build and the receipt names
            data = run_store.input_file(root / "published" / Path(str(receipt["csv_path"])).name, root).read_bytes()
            expected = published_csv_of(root, attempt, document, receipt)
            valid = receipt["csv_sha256"] in {"sha256:" + hashlib.sha256(one).hexdigest() for one in (expected, data)}  # an untouched file stands, whatever a later version builds
            if saved_again(data, expected, receipt):  # saved anew by a person: the accepted set is the journal's, and what the file holds beside it gets nowhere
                fact["resaved"] = Path(str(receipt["csv_path"])).name
            data = expected
            if stays := stays_in_zephyr(root, attempt, receipt.get("setup_shown")):  # joined by the places of the cases: from the whole file, the rule applied to what is written
                fact["stays"], data = stays, published_csv_of(root, attempt, document, receipt, everything=True)
        except Exception:  # noqa: BLE001 - a missing, linked or historical-profile bundle is a CSV that does not stand
            valid = False
        if not valid:
            return {**fact, "code": "CSV_MISMATCH"}
        chosen, repeats, total = None, 0, 0
        if os.path.lexists(root / "selection.json"):  # the person took cases out of this run: its file in the assembly is the one of the choice
            from tools import case_selection  # the choice is read where a run has one
            from tools.selection_line import DOUBLE  # the reason of a case taken out as a repeat: the same

            found = case_selection.applied(project, root, state)
            if found and ("broken" in found or "ignored" in found):
                return {**fact, "code": "CHOICE_BROKEN"}
            if found and "csv" in found:
                data, document = found["whole"] if fact.get("stays") else found["data"], found["document"]
            chosen = None if not found else case_selection.words(found)
            repeats, total = sum(why == DOUBLE for _label, why in (found or {}).get("dropped") or ()), (found or {}).get("total")
        names = _names(data)
        return {**fact, "csv": data, "bundle": str(root / "published" / Path(str(receipt["csv_path"])).name), "titles": [" ".join(str(case["title"]).split()).casefold() for case in document["test_cases"]], "names": names,
                "document": document, "attempt_id": attempt,
                **(_numbers(root, attempt) if numbers else {}), **_uncovered(accepted, _disputed(root, attempt) if accepted.get("requirements_without_case") else set()), **({"chosen": chosen} if chosen else {}), **({"doubles": repeats, "doubles_of": total} if repeats else {}),
                **({"taken_out": taken} if document is not accepted and (taken := sorted({" ".join(str(case["title"]).split()).casefold() for case in accepted["test_cases"]}
                                                                                         - {" ".join(str(case["title"]).split()).casefold() for case in document["test_cases"]})) else {})}


def _disputed(root: Path, attempt_id: str) -> set[str]:
    """The requirements left without a case that the reviewer disputes; none where the review of the run cannot be read."""
    from tools import review_canaries  # the disputes of a review, as the report of its run reads them
    from tools.orchestrate_test_case_revision import acceptance_summary  # the same acceptance the report counts

    with contextlib.suppress(KeyError, OSError, TypeError, ValueError):
        rows = (acceptance_summary(root, attempt_id, review_canaries.recorded_answer(root, attempt_id)) or {}).get("awaiting") or []
        return {row["requirement"] for row in rows if row.get("disputed")}
    return set()


def _uncovered(document: Mapping[str, Any], disputed: set[str] = frozenset()) -> dict[str, Any]:
    """The requirements of the accepted set with no case (the rule of «Пробелы покрытия»), each by its id and its number in the document («4.3.4»); ``without_words`` — how the answer calls them
    and those that wait (the number, else the first words): never in the summary."""
    from tools.canonical_document import WITHOUT_CASE, awaiting_rows, section_number  # the words and the numbers of a requirement without a case: the canon's
    from tools.revision_selection import coverage_gaps

    gone, texts = set(coverage_gaps(dict(document))), {row["source_requirement_id"]: str(row["text"]) for row in document["source_requirements"]}
    bare = gone | set(document.get(WITHOUT_CASE) or ())  # a line one of whose requirements waits and another was left out has no case either
    gaps = [{"requirement": sid, "number": section_number(texts.get(sid, ""))}
            for row in document["source_to_canonical_mappings"] if (sid := row["source_requirement_id"]) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}", sid)
            and gone.intersection(row["canonical_requirement_ids"]) and bare.issuperset(row["canonical_requirement_ids"])]
    waiting = [{**row, **({"disputed": True} if row["requirement"] in disputed else {})} for row in awaiting_rows(document)]
    called = {row["requirement"]: _called(row["number"], texts.get(row.get("source", row["requirement"]), "")) for row in [*gaps, *waiting]}
    return {**({"uncovered": gaps} if gaps else {}), **({"awaiting": waiting} if waiting else {}), **({"without_words": called} if called else {})}


def _called(number: str | None, text: str) -> str:
    """A requirement as the person finds it: the number its document gives it, else its first words."""
    from tools.build_context import document_labels  # the reader of the numbers of a document, as ``carry.requirement_label``

    line = " ".join(text.split()).lstrip(">#*- ")
    if number:
        return f"п. {number}"
    return found[0] if (found := document_labels(line.replace("*", ""))) and line.replace("*", "").startswith(found[0]) else f"«{shown(shown_words(line), GAP_WORDS)}»"


def _named_by(project: Path, rel: str, text: str, runs: Sequence[Mapping[str, Any]]) -> list[Any]:
    """The sections the runs name of this document with ``path#heading`` (a name of the whole file is none), in the order of the document."""
    from tools.doc_sections import SectionMissing, find_section, resolve_spec  # as ``_covers``

    found = {}
    for fact in runs:
        for spec in fact["docs"]:
            try:
                path, heading = resolve_spec(project, spec)
                if heading is None or relative_to_project(project.resolve(), path) != rel:
                    continue
                section = find_section(text, heading)
            except (OSError, ValueError, SectionMissing):
                continue  # a path or a heading of the old run that no longer resolves names no section
            found[section.first, section.last] = section
    return [found[key] for key in sorted(found)]


def _outermost(sections: Sequence[Any]) -> list[Any]:
    """The sections that stand in no other of *sections*, in the order of the document."""
    return [item for item in sorted(sections, key=lambda item: item.first)
            if not any(other.first <= item.first and item.last <= other.last and (other.first, other.last) != (item.first, item.last) for other in sections)]


def _refine(text: str, lines: Sequence[int], leaf: tuple[str | None, int, int, int], named: Sequence[Any], held: Sequence[Any]) -> list[tuple[str | None, int, int, int]]:
    """The leaf, or the sections below it: a section no run with a CSV holds whole is told apart by its headings while a run names a part of it — each part by the same rule, so that
    one chapter may be shown whole and its neighbour by its subsections (the cap of ``ready`` is no limit to it: the plan of a run with autotests cuts finer).  *named*: the sections
    the runs name; *held*: those of them whose run has a CSV — a run that ended without a set holds nothing whole (its chapter was led by parts after the window stop)."""
    from tools.doc_sections import find_section, split_sections  # as ``_leaves``: read when a document is looked at

    title, first, last, number = leaf
    if any(item.first <= first and last <= item.last for item in held) or not any(first <= item.first and item.last <= last and (item.first, item.last) != (first, last) for item in named):
        return [leaf]
    parts = split_sections(text, lines, number - 1, [find_section(text, title)] if title else ())  # one level down: the parts of this leaf alone
    if not parts or len(parts) < 2:
        led = _outermost([item for item in named if first <= item.first and item.last <= last])
        if any(first <= line <= last and not any(item.first <= line <= item.last for item in led) for line in lines):
            return [leaf]  # a number no run was led for
        return [(item.heading, item.first, item.last, sum(item.first <= line <= item.last for line in lines)) for item in led]  # nothing to count tells the parts apart: the runs do
    below = [(name, find_section(text, str(name)), count) for name, count in parts]
    return [done for name, part, count in below for done in _refine(text, lines, (name, part.first, part.last, count), named, held)]


def _run_again(project: Path, rel: str, text: str, lines: Sequence[int], leaf: tuple[str | None, int, int, int], runs: Sequence[Mapping[str, Any]]) -> list[tuple[str | None, int, int, int]]:
    """The parts of the *leaf* run again with a CSV after the newest run that holds it whole, each by the same rule, and after them what is left of that run; the leaf alone where there are none."""
    title, first, last, number = leaf
    held = [fact for fact in runs if fact.get("csv") is not None]
    over = max((fact["started"] for fact in held if _covers(project, fact, rel, text, first, last)), default=None)
    led = [] if over is None else _outermost([item for item in _named_by(project, rel, text, [fact for fact in held if fact["started"] > over])
                                             if first <= item.first and item.last <= last and (item.first, item.last) != (first, last)])
    parts = [(item.heading, item.first, item.last, sum(item.first <= line <= item.last for line in lines)) for item in led]
    return [*(done for part in parts for done in _run_again(project, rel, text, lines, part, runs)), (title, first, last, number - sum(part[3] for part in parts))]


def _leaves(project: Path, doc: str, runs: Sequence[Mapping[str, Any]] = ()) -> tuple[str, list[tuple[str | None, int, int, int]]]:
    """The document's path in the project and the sections ``ready`` tells it apart by: ``(heading or None for the whole file, first line, last line, numbers)``.
    The cap of one run cuts it; where the runs of the project name sections (``path#heading``) the human led it by them, and they are the sections shown, whatever the cap — down to
    the depth each went.  A run of the whole file with a CSV is the document: it is not told apart."""
    from tools.build_context import counted_labels, review_cap
    from tools.doc_sections import find_section, split_sections, text_lines

    try:
        path = run_store.input_file(doc, project, base=project)
        text = path.read_bytes().decode("utf-8")
    except (OSError, ValueError):
        raise AssembleRefused("ASSEMBLE_DOC", doc) from None
    lines = sorted(line for line, _label in counted_labels(text))
    rel, whole = path.relative_to(project.resolve()).as_posix(), (None, 1, len(text_lines(text)), len(lines))
    if any(fact["csv"] is not None and _covers(project, fact, rel, text, 1, whole[2]) for fact in runs):
        return rel, _run_again(project, rel, text, lines, whole, runs)
    cap = review_cap(project)  # the runs of ``ready`` are cut by the same number: what the review of the step budget holds
    found = split_sections(text, lines, cap) if len(lines) > cap else None
    leaves = [whole] if found is None else [(title, (section := find_section(text, str(title))).first, section.last, number) for title, number in found]
    named, held = _named_by(project, rel, text, runs), _named_by(project, rel, text, [fact for fact in runs if fact.get("csv") is not None])
    return rel, [part for leaf in leaves for one in _refine(text, lines, leaf, named, held) for part in _run_again(project, rel, text, lines, one, runs)]


def _covers(project: Path, fact: Mapping[str, Any], rel: str, text: str, first: int, last: int) -> bool:
    """Whether a run's ``--docs`` named the file whole or a section that holds the lines *first*–*last*; a run without a CSV answers for what it named itself, those very lines, and for no part of it."""
    from tools.doc_sections import SectionMissing, find_section, resolve_spec, text_lines

    exact = fact.get("csv") is None  # a run with no CSV answers for the lines it named
    for doc in fact["docs"]:
        try:
            path, heading = resolve_spec(project, doc)
            if relative_to_project(project.resolve(), path) != rel:
                continue
        except (OSError, ValueError):
            continue  # a path of the old run that no longer resolves in the project covers nothing
        if heading is None:
            if not exact or (first, last) == (1, len(text_lines(text))):
                return True
            continue
        try:
            section = find_section(text, heading)
        except SectionMissing:
            continue  # the document has changed since: that run names a section it no longer has
        if section.first <= first and last <= section.last and (not exact or (section.first, section.last) == (first, last)):
            return True
    return False


def _section_lines(text: str, heading: str) -> list[str]:
    from tools.doc_sections import find_section, text_lines  # as ``_leaves``: read when a document is looked at

    section = find_section(text, heading)
    return "\n".join(line.rstrip() for line in text_lines(text)[section.first - 1:section.last]).rstrip().split("\n")


def _edited(project: Path, fact: Mapping[str, Any], rel: str, raw: bytes, title: str | None) -> bool:
    """Whether the lines of the section *title* (None: of the whole file) are no longer those the run *fact* read.  The file the run froze — no.  Else: of a run of the
    whole file — yes; of a run of sections — by the view of them in its folder.  What cannot be told is said as edited: it is a warning, no refusal."""
    from tools.confined_output import read_confined_bytes  # as ``_covers``: read when a document is looked at
    from tools.doc_sections import resolve_spec, view_name  # as ``_covers``
    from tools.project_inventory import frozen_digests  # as ``_covers``

    try:
        root, headings = Path(fact["root"]), []
        if frozen_digests(project, root, fact["baseline"]).get(rel) == "sha256:" + hashlib.sha256(raw).hexdigest():
            return False
        for doc in fact["docs"]:
            path, heading = resolve_spec(project, doc)
            if relative_to_project(project.resolve(), path) == rel:
                if heading is None:
                    return True
                headings += [heading] * (heading not in headings)
        view = read_confined_bytes(project, root, root / "doc-sections" / view_name(rel, headings))
        if view is None:
            return True
        then, now = view.decode("utf-8"), raw.decode("utf-8")
        return any(_section_lines(then, name) != _section_lines(now, name) for name in ([title] if title else headings))
    except (KeyError, OSError, ValueError):  # a section or a file of the run that is gone
        return True


def _changed_line(titles: Sequence[str | None]) -> str:
    one = len(titles) == 1
    named = "документ изменён" if titles == [None] else f"{'раздел' if one else 'разделы'} {', '.join(f'«{title}»' if title else 'остальной документ' for title in titles)} {'изменён' if one else 'изменены'}"
    return f"{named} после прогона: кейсы по прежнему тексту"


def _state_of(fact: Mapping[str, Any]) -> str:
    return "passed" if fact["csv"] is not None else "no_csv"


def where(project: Path, doc: str) -> dict[str, Any]:
    """Each section of the document: the latest run that covers it (a run with a CSV first) and its state."""
    from tools.doc_sections import not_led  # as ``_leaves``
    from tools.run_journal import closure_cache  # as in ``assemble``

    project = project.resolve()
    rel, leaves = _leaves(project, doc)
    raw = run_store.input_file(doc, project, base=project).read_bytes()
    text = raw.decode("utf-8")
    runs, unreadable = [], []
    for item in run_roots(project):
        if re.fullmatch(r"[0-9a-f]{32}", item.name):
            try:
                with run_lock.for_one_read(project, item.resolve()), closure_cache():  # for this read only: the command does not keep every run of the project
                    fact = _facts(project, item.name)
                runs += [] if fact["check"] else [fact]  # a check of a section writes nothing for Zephyr: it covers none
            except (AssembleRefused, JournalRefusal, ValueError) as error:  # a run that cannot be read now (busy, damaged, changed while it was read) may have been the answer to a section: said, with its code
                unreadable.append({"run_id": item.name, "code": str(getattr(error, "code", "ASSEMBLE_RUN"))})
    runs.sort(key=lambda fact: fact["started"])
    if runs:  # the sections the runs name, and a run of the whole file with a CSV, decide what is shown
        rel, leaves = _leaves(project, doc, runs)
    sections, changed = [], []
    for title, first, last, number in leaves:
        covering = [fact for fact in runs if _covers(project, fact, rel, text, first, last)]
        best = next((fact for fact in reversed(covering) if fact["csv"] is not None), covering[-1] if covering else None)
        state = _state_of(best) if best else "not_started"
        if state == "passed" and (_rest_edited(project, best, rel, raw, title, first, last, again) if (again := _parts_of(leaves, title, first, last)) else _edited(project, best, rel, raw, title)):
            state = "changed"
            changed.append(title)
        sections.append({"section": title, "numbers": number, "state": state, "run_id": best["run_id"] if best else None, "code": best["code"] if best else None})
    held = [fact for fact in runs if fact["run_id"] in {row["run_id"] for row in sections}]
    parted = _parted(project, held, rel, raw, [(title, first, last) for title, first, last, _number in leaves])
    complete = all(row["state"] == "passed" for row in sections) and not unreadable and not any(part["stale"] or part["outside_changed"] for part in parted.values())
    return {"document": rel, "sections": sections, "unreadable": unreadable, "complete": complete, **({"changed": _changed_line(changed)} if changed else {}),
            **({"not_led": beside} if (beside := not_led(text, leaves)) else {}), **({"left_out": said} if (said := " ".join(filter(None, (_no_set(sections), _left_out(parted))))) else {})}


class _Stands(NamedTuple):
    """Where a requirement of an older run stands among the sections a newer run took, and whether it stands as it was."""

    touches: bool  # a line of it lies in one of them
    within: bool  # every line of it does
    same: bool  # word for word, under the same headings and with the same lines below it
    lines: tuple[int, ...]  # its lines in the document as it is now; empty where they are not found


def _stands(project: Path, fact: Mapping[str, Any], rel: str, raw: bytes, retaken: Sequence[str]) -> dict[str, _Stands]:
    """:class:`_Stands` of every requirement of the run *fact* that comes from the document *rel* (its bytes now: *raw*), against the sections *retaken*.  The document as the run read it is
    the file where it is the same, the view of its sections otherwise; of a run of the whole file edited since nothing is left but the requirements: each is looked for word for word, then by its number, and one
    that is not found stands where its neighbours do.  In doubt it is a changed one of the section: its cases are left out and named, never kept in silence."""
    from tools.build_context import counted_labels  # as ``_leaves``
    from tools.carry import BLOCKS_KIND, requirement_blocks, requirement_label  # the prints of a requirement and of its places, as a carry reads them
    from tools.confined_output import read_confined_bytes  # as ``_edited``
    from tools.doc_sections import SectionMissing, find_section, headings, resolve_spec, view_name  # as ``_covers``
    from tools.project_inventory import frozen_digests  # as ``_edited``
    from tools.requirement_lines import document_lines, requirement_marks, run_views  # the places a requirement cites
    from tools.run_receipts import read_attempt_receipt  # the owner of the receipts

    def ranges(text: str) -> list[tuple[int, int]]:
        found = []
        for heading in retaken:
            with contextlib.suppress(SectionMissing):
                section = find_section(text, heading)
                found.append((section.first, section.last))
        return found

    root, lines, views = Path(fact["root"]), document_lines(raw), run_views(Path(fact["root"]))
    def cited(requirements: Sequence[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], list[int]]]:
        found = [(row, sorted(line for _path, line in requirement_marks(row, {rel}, views))) for row in requirements]
        return sorted(((row, marks) for row, marks in found if marks), key=lambda item: item[1][0])

    rows = cited(fact["document"]["source_requirements"])
    here = ranges(raw.decode("utf-8"))
    def inside(line: int, places: Sequence[tuple[int, int]]) -> bool:
        return any(first <= line <= last for first, last in places)

    before = None
    with contextlib.suppress(KeyError, OSError, ValueError):
        if frozen_digests(project, root, fact["baseline"]).get(rel) == "sha256:" + hashlib.sha256(raw).hexdigest():
            return {row["source_requirement_id"]: _Stands(any(inside(line, here) for line in marks), all(inside(line, here) for line in marks), True, tuple(marks)) for row, marks in rows}
        named = [heading for path, heading in (resolve_spec(project, doc) for doc in fact["docs"]) if heading is not None and relative_to_project(project.resolve(), path) == rel]
        before = read_confined_bytes(project, root, root / "doc-sections" / view_name(rel, list(dict.fromkeys(named)))) if named else None
    then, there = (document_lines(before), ranges(before.decode("utf-8"))) if before is not None else (None, [])
    titled = {line for line, _level, _title in headings(raw.decode("utf-8"))}
    try:
        held = read_attempt_receipt(root, fact["attempt_id"], BLOCKS_KIND, "ARTIFACT_PUBLISHED")["record"]["blocks"]["requirements"]
        was = {row["source_requirement_id"]: sorted(block["digest"] for block in row["blocks"] if block["path"] == rel) for row in held}
    except (KeyError, OSError, TypeError, ValueError):  # a run of before the receipt: the lines alone say it
        was = {}
    every = cited([*fact["document"]["source_requirements"], *_outside_scope(fact)])  # one the plan left out cuts a block too (``carry.run_blocks``)
    seen = counted_labels(raw.decode("utf-8"))
    numbered = {label: line for line, label in seen if sum(label == other for _line, other in seen) == 1}
    stood: dict[str, tuple[int, ...]] = {}
    same: set[str] = set()
    for of_heading, former in ((False, False), (True, False), *(((False, True), (True, True)) if headings(raw.decode("utf-8")) != headings(raw.decode("utf-8"), True) else ())):  # the words of a requirement begin on its line, or on the heading above it, as the marking cited it: the reading whose prints are the run's holds; the last two — a run of up to 0.12
        placed = _found_lines(every, then, lines, titled if of_heading else set(), titled, lambda line: inside(line, there), lambda line: inside(line, here))
        cuts = {**_written_anew(every, placed, numbered), **placed}
        moved = [{**row, "provenance": [f"{rel}:{at}" for at in cuts[row["source_requirement_id"]]]} for row, _marks in every if row["source_requirement_id"] in cuts]
        now = {row["source_requirement_id"]: sorted(block["digest"] for block in row["blocks"]) for row in requirement_blocks(moved, {rel: raw}, former=former)["requirements"]}
        held_so = {item for item in placed if now[item] == was.get(item, now[item])} - same
        stood.update({item: places for item, places in placed.items() if item in held_so or item not in stood})
        same |= held_so
    owned = {line for item in same for line in stood[item]}  # by its print and the headings over it: the same words of another section, edited since, are no line of it
    stood = {item: places for item, places in stood.items() if item in same or not owned.intersection(places)}
    order, answer = [row["source_requirement_id"] for row, _marks in rows], {}
    for at, (row, marks) in enumerate(rows):
        item = row["source_requirement_id"]
        if item in stood:
            answer[item] = _Stands(any(inside(line, here) for line in stood[item]), all(inside(line, here) for line in stood[item]), item in same, stood[item])
        elif (line := numbered.get(requirement_label(row))) is not None:  # its words are others now, its number is where it was
            answer[item] = _Stands(inside(line, here), inside(line, here), False, (line,))
        elif then is not None:
            answer[item] = _Stands(any(inside(line, there) for line in marks), all(inside(line, there) for line in marks), False, ())
        else:  # between its neighbours that are found: a section taken again that begins or ends there may hold it
            low = next((max(stood[other]) for other in reversed(order[:at]) if other in stood), 1)
            high = next((min(stood[other]) for other in order[at + 1:] if other in stood), len(lines))
            near = any(first <= high and low <= last for first, last in here)
            answer[item] = _Stands(near, near and inside(low, here) and inside(high, here), False, ())
    return answer


def _found_lines(rows: Sequence[tuple[Mapping[str, Any], Sequence[int]]], then: Sequence[str] | None, lines: Sequence[str], first: Collection[int], titled: Collection[int],
                 was_in: Callable[[int], bool], is_in: Callable[[int], bool]) -> dict[str, tuple[int, ...]]:
    """``{requirement: its lines}`` in the document *lines* as it is now: each line it cited, where the document of the run is there (*then*), else the line its words begin on; a line of *first*
    (the headings) before the others where given, else a heading (*titled*) after them.  One found nowhere is left out, and so is a line of a section taken again (*was_in*: in the
    document of the run) that stands outside of it now (*is_in*): the same words elsewhere are of another requirement."""
    from tools.requirement_lines import recorded_from_line  # the reading of the words of a requirement

    stood: dict[str, tuple[int, ...]] = {}
    reached = 0
    for row, marks in rows:
        places = []
        for mark in marks if then is not None else marks[:1]:
            found = [at for at, line in enumerate(lines, 1) if (line.strip() == then[mark - 1].strip() and line.strip() if then is not None and mark <= len(then) else recorded_from_line(row["text"], lines, at))]
            if then is not None:
                found = [at for at in found if is_in(at) == was_in(mark)]
            if not found:
                break
            after = [at for at in found if at > reached] or found
            places.append(next((at for at in after if at in first), None) or next((at for at in after if at not in titled), after[0]))
        else:
            stood[row["source_requirement_id"]] = tuple(places)
            reached = max(places)
    return stood


def _written_anew(rows: Sequence[tuple[Mapping[str, Any], Sequence[int]]], placed: Mapping[str, Sequence[int]], numbered: Mapping[str, int]) -> dict[str, tuple[int, ...]]:
    """``{requirement not found by its words: the lines it starts on now}``, so that the block above it ends where it did: the line of its number, else as far below the nearest found one
    above as it was — only where the nearest found one below moved as far, or none is.  Where neither says it, the block above takes its lines and counts as changed."""
    from tools.carry import requirement_label  # as ``_stands``

    shifts = [placed[row["source_requirement_id"]][0] - marks[0] if row["source_requirement_id"] in placed else None for row, marks in rows]
    found: dict[str, tuple[int, ...]] = {}
    for at, (row, marks) in enumerate(rows):
        item = row["source_requirement_id"]
        if item in placed:
            continue
        above = next((shift for shift in reversed(shifts[:at]) if shift is not None), None)
        below = next((shift for shift in shifts[at + 1:] if shift is not None), above)
        if (line := numbered.get(requirement_label(row))) is not None:
            found[item] = (line,)
        elif above is not None and above == below:
            found[item] = tuple(mark + above for mark in marks)
    return found


def _parts_of(leaves: Sequence[tuple[str | None, int, int, int]], title: str | None, first: int, last: int) -> list[str]:
    """The sections of *leaves* that lie in the section *title*: newer runs took them from it."""
    return [str(name) for name, start, end, _number in leaves if name is not None and name != title and first <= start and end <= last]


def _rest_edited(project: Path, fact: Mapping[str, Any], rel: str, raw: bytes, title: str | None, first: int, last: int, retaken: Sequence[str]) -> bool:
    """Whether what a run still answers for of the section *title* (None: of the whole file), the lines *first*–*last* — all but the sections *retaken* by newer runs — has changed since: a requirement
    of it stands otherwise, or a numbered line there is no line of its requirements."""
    from tools.build_context import counted_labels  # as ``_leaves``
    from tools.doc_sections import find_section  # as ``_leaves``

    if not (edited := _edited(project, fact, rel, raw, title)) or not fact.get("document"):
        return edited
    stands, text = _stands(project, fact, rel, raw, retaken), raw.decode("utf-8")
    places = [find_section(text, heading) for heading in retaken]
    cited = {line for item in stands.values() for line in item.lines}
    return (any(not item.same for item in stands.values() if not item.touches and (not item.lines or first <= item.lines[0] <= last))
            or any(first <= line <= last and line not in cited and not any(place.first <= line <= place.last for place in places) and not any(at < line and not _heading_between(text, at, line) for at in cited)
                   for line, _label in counted_labels(text)))


def _heading_between(text: str, first: int, last: int) -> bool:
    from tools.doc_sections import headings  # as ``_leaves``

    return any(first < line <= last and level <= 3 for line, level, _title in headings(text))


def _owners(document: Mapping[str, Any]) -> dict[str, set[str]]:
    """``{canonical requirement: the requirements of the marking it comes from}``."""
    owners: dict[str, set[str]] = {}
    for row in document["source_to_canonical_mappings"]:
        for name in row["canonical_requirement_ids"]:
            owners.setdefault(name, set()).add(row["source_requirement_id"])
    return owners


def _stood(project: Path, fact: Mapping[str, Any]) -> tuple[dict[str, set[tuple[str, int]]], dict[str, str]]:
    """Of the requirements of the marking of the run, in the documents as they are now: ``{requirement: its lines}`` — one a line of which is not found has no entry —, and those
    that no longer stand as the run read them, each with its document."""
    from tools.requirement_lines import mark_place, run_views  # the places a requirement cites

    views = run_views(Path(fact["root"]))
    marks = {row["source_requirement_id"]: {place for mark in row.get("provenance") or () if (place := mark_place(mark, views))[1] is not None} for row in fact["document"]["source_requirements"]}
    stood = {}
    for rel in {rel for cited in marks.values() for rel, _line in cited}:
        with contextlib.suppress(OSError, ValueError):
            stood[rel] = _stands(project, fact, rel, run_store.input_file(rel, project, base=project).read_bytes(), ())
    found = {item: {(rel, line) for rel in {rel for rel, _line in cited} if rel in stood and item in stood[rel] for line in stood[rel][item].lines} for item, cited in marks.items()}
    return ({item: lines for item, lines in found.items() if lines and len(lines) == len(marks[item])},
            {item: rel for rel, answers in stood.items() for item, place in answers.items() if not place.same})


def _cased(fact: Mapping[str, Any]) -> set[str]:
    """The requirements of the marking of the run that a case of it in the file checks."""
    owners = _owners(fact["document"])
    return {item for at, case in enumerate(fact["document"]["test_cases"]) if at not in fact.get("out", ()) for name in case["requirement_ids"] for item in owners.get(name, ())}


def _covered_beside(project: Path, facts: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The runs of the one file without the requirements "with no case" that the cases of the other runs stand on.  Two markings of one document name a requirement each its own way,
    so their lines are compared; one whose lines are not found stays said."""
    held = [fact for fact in facts if fact.get("document")]
    if len(held) < 2 or not any(fact.get("uncovered") or fact.get("awaiting") for fact in held):
        return list(facts)
    lines = {fact["run_id"]: _stood(project, fact)[0] for fact in held}
    cased = {fact["run_id"]: {line for item in _cased(fact) for line in lines[fact["run_id"]].get(item, ())} for fact in held}

    def bare(run_id: str, row: Mapping[str, Any]) -> bool:
        at = lines.get(run_id, {}).get(row.get("source", row["requirement"]))
        return not at or not at <= set().union(*(found for other, found in cased.items() if other != run_id))

    return [{**fact, **{key: [row for row in fact[key] if bare(fact["run_id"], row)] for key in ("uncovered", "awaiting") if key in fact}} for fact in facts]


def _stale(project: Path, facts: Sequence[Mapping[str, Any]]) -> str:
    """Of runs named one by one: the requirements their cases check that stand otherwise in the document now — the file holds those cases as they were written — and the way to
    update a set already loaded; "" where there is none."""
    from tools.carry import requirement_labels, said_list  # as ``_parted``; a list cut as the report cuts it
    from tools.requirement_lines import run_views  # the same

    said = []
    for fact in facts:
        if not fact.get("document"):
            continue
        turned, cased = _stood(project, fact)[1], _cased(fact)
        if documents := sorted({rel for item, rel in turned.items() if item in cased}):
            names, run = requirement_labels(fact["document"]["source_requirements"], run_views(Path(fact["root"]))), fact["run_id"][:8]
            said.append(f"Документ меняли после прогона {run}: {said_list([names[item] for item in names if item in turned and item in cased])} — его кейсы по изменённым требованиям "
                        f"могли устареть, а сборка берёт их как есть. Набор прогона {run} уже в Zephyr — скажите «обнови кейсы из <выгрузка из Zephyr> по {' и '.join(documents)}».")
    return " ".join(said)


def _parted(project: Path, runs: Sequence[Mapping[str, Any]], rel: str, raw: bytes, leaves: Sequence[tuple[str | None, int, int]] = ()) -> dict[str, dict[str, Any]]:
    """``{run id: {out, stale, total, within, changed, again, bare}}`` of the *runs* of the document a newer one took a section from: ``out`` — the places (in the set) of the cases that do not go into the
    one file —, ``stale`` — how many of them checked another section too and rest on a requirement of the section that changed; ``within`` — the requirements of the run that lie in the section, by both of their numbers (one that waits for the analyst is named by the canonical one); ``changed`` — those requirements by their number, ``again`` — the
    sections to run again for these checks, ``bare`` — the requirements of the other sections left with no case, ``outside`` and ``outside_changed`` — those of the section the newer run left out of
    its scope and no case is left of, as they were and edited since; a case on such requirements alone, as they were, stays.  A case all of whose requirements lie in the section, and one the newer run wrote again under
    the same name, is the newer run's to check."""
    from tools.carry import ended_on, requirement_labels  # the day a run ended, the number a document gives a requirement
    from tools.requirement_lines import run_views  # the texts the run read

    held, found = sorted((fact for fact in runs if fact.get("csv") is not None and fact.get("document")), key=lambda fact: fact["started"]), {}
    text = raw.decode("utf-8")
    for at, fact in enumerate(held):
        newer = held[at + 1:]
        retaken = [item.heading for item in _named_by(project, rel, text, newer) if _covers(project, fact, rel, text, item.first, item.last)]
        if not retaken:
            continue
        document, stands = fact["document"], _stands(project, fact, rel, raw, retaken)
        owners = _owners(document)
        names, cases = requirement_labels(document["source_requirements"], run_views(Path(fact["root"]))), []
        for case in document["test_cases"]:
            cases.append(set().union(*(owners.get(name, set()) for name in case["requirement_ids"])))
        within = {item for item, place in stands.items() if place.within}
        turned = {item for item, place in stands.items() if place.touches and not place.same}
        in_newer = {title for other in newer for title in other["titles"]}  # a run of the same section calls the same check by the same name: the newer one stands for both
        again_written = in_newer.union(*(other.get("taken_out", ()) for other in newer))  # one the person took out of the newer run does not come back from the older
        touching = {item for item, place in stands.items() if place.touches}
        same_name = {index for index, of in enumerate(cases) if of & touching and fact["titles"][index] in again_written}
        aside = _aside(project, rel, raw, newer)
        beside = {item for item in touching if stands[item].lines and aside.keys() >= set(stands[item].lines)}  # the newer run holds them and was not asked for them: a case on them alone, as they were, stays
        stay = {index for index, of in enumerate(cases) if of & touching and of & touching <= beside - turned} - same_name
        whole = {index for index, of in enumerate(cases) if of and of <= within and index not in stay} | same_name
        stale = {index for index, of in enumerate(cases) if index not in whole and of & turned}
        given = {name for other in newer for name in other["names"]}  # a case of ``--cases`` the CSV of a run gives back stands after its set: the newer run's file has it already
        back = {place for place, (name, _record) in enumerate(_records(fact["csv"])[1]) if place >= len(cases) and " ".join(name.split()).casefold() in given}
        if not whole and not stale and not back:
            continue
        others = set().union(*(cases[index] for index in stale)) - touching if stale else set()
        shown = [(title, first, last) for title, first, last in leaves if title is not None and title not in retaken] or [
            (item.heading, item.first, item.last) for item in _named_by(project, rel, text, [fact]) if item.heading not in retaken]
        again = [title for title, first, last in shown if any(first <= line <= last for item in others if item in stands for line in stands[item].lines)]
        if not again:  # a run of the whole file: the sections by the headings the lines stand under
            again = _headings_over(text, sorted(line for item in others if item in stands for line in stands[item].lines), retaken)
        kept = set().union(*(of for index, of in enumerate(cases) if index not in whole | stale or index in same_name and fact["titles"][index] in in_newer))  # a requirement a case of the same name checked has it in the newer run
        lost = [item for item in names if item in beside and any(item in of for of in cases) and not any(item in cases[index] for index in stay)]
        bare = [item for item in names if item not in touching and item not in kept and any(item in of for of in cases)]
        found[fact["run_id"]] = {"out": whole | stale | back, "stale": len(stale), "total": len(cases), "within": within | {name for name, of in owners.items() if of <= within}, "day": ended_on(project, Path(fact["root"])), "sections": retaken, "again": again,
                                 "changed": [names[item] for item in names if item in turned and any(item in cases[index] for index in stale)], "bare": [names[item] for item in bare],
                                 "outside": [names[item] for item in lost if item not in turned], "outside_changed": [names[item] for item in lost if item in turned]}
    return found


def _outside_scope(fact: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The requirements the marking of the run *fact* holds and its scope does not: left out by the person, or cut as unset; none where the marking does not read."""
    from tools import model_inputs, run_journal  # what the plan of a run was built from: read where a newer run took a section
    from tools.model_records import as_recorded  # as ``_facts``

    root, scope = Path(fact["root"]), {row["source_requirement_id"] for row in fact["document"]["source_requirements"]}
    with contextlib.suppress(AttributeError, IndexError, KeyError, OSError, StopIteration, TypeError, ValueError), as_recorded(root):
        return [row for row in model_inputs.plan_inputs(root, fact["attempt_id"], run_journal.derive_state(root))["placed"] if row["source_requirement_id"] not in scope]
    return []


def _aside(project: Path, rel: str, raw: bytes, newer: Sequence[Mapping[str, Any]]) -> dict[int, str]:
    """``{line of the document as it is now: the number of a requirement there}`` of those the *newer* runs left out of their scope; a line answers to the newest run that took its section."""
    from tools.carry import requirement_labels  # as ``_parted``

    text, taken, found = raw.decode("utf-8"), [], {}
    for other in reversed(newer):
        spans = _named_by(project, rel, text, [other])
        if rows := _outside_scope(other):
            names, held = requirement_labels(rows), {**other, "document": {**other["document"], "source_requirements": rows}}
            stood = _stands(project, held, rel, raw, [item.heading for item in spans])
            found.update({line: names[item] for item, place in stood.items() if place.within for line in place.lines if not any(first <= line <= last for first, last in taken)})
        taken += [(item.first, item.last) for item in spans]
    return found


def _headings_over(text: str, lines: Sequence[int], retaken: Sequence[str]) -> list[str]:
    """The sections of the second level (the first where there is none) the *lines* stand in, in the order of the document, but those *retaken*."""
    from tools.doc_sections import headings  # as ``_leaves``

    rows = headings(text)
    level = 2 if any(depth == 2 for _line, depth, _title in rows) else 1
    tops = [(line, title) for line, depth, title in rows if depth == level]
    return [title for title in dict.fromkeys(next((title for at, title in reversed(tops) if at <= line), "") for line in lines) if title and title not in retaken]


def _left_out(parted: Mapping[str, Mapping[str, Any]]) -> str:
    """What the person is told where the file lacks checks: the cases of an older run on several sections that a change of one of them made stale, and what to run for them; "" where there is none."""
    from tools.carry import cases_said, said_list  # a list cut as the report cuts it

    said = []
    for run_id, part in parted.items():
        if part["stale"]:
            one = len(part["sections"]) == 1
            what = f"в {'разделе' if one else 'разделах'} {_quoted(part['sections'])} изменилось: {said_list(part['changed'])}"
            again = f" Прогоните {'раздел' if len(part['again']) == 1 else 'разделы'} {_quoted(part['again'])}, чтобы эти проверки вернулись." if part["again"] else " Прогоните документ целиком, чтобы эти проверки вернулись."
            said.append(f"Файл неполный. Из прогона{' от ' + part['day'] if part['day'] else ''} ({run_id[:8]}) {'не вошёл' if part['stale'] % 10 == 1 and part['stale'] % 100 != 11 else 'не вошли'} {cases_said(part['stale'])} из {part['total']}: {what}.{again}")
        if part["bare"]:
            said.append(f"Без кейсов остались: {said_list(part['bare'])}.")
        for key, why in (("outside", ""), ("outside_changed", ", документ с тех пор изменён")):
            if part[key]:
                said.append(f"Без кейса: {said_list(part[key])} — вне охвата нового прогона{why}.")
    return " ".join(said)


def _no_set(sections: Sequence[Mapping[str, Any]]) -> str:
    """The sections whose run gave no set, by why; "" where every one has it."""
    said = []
    for open_, one, many in ((True, "прогон не закрыт", "прогоны не закрыты"), (False, "прогон закончился без принятых кейсов", "прогоны закончились без принятых кейсов")):
        titles = [row["section"] for row in sections if row["state"] == "no_csv" and (row["code"] == "NOT_CLOSED") is open_]
        if titles:
            named = "этого документа" if titles == [None] else f"{'раздела' if len(titles) == 1 else 'разделов'} {_quoted([title or 'остальной документ' for title in titles])}"
            said.append(f"Файл неполный: в нём нет {named} — {one if len(titles) == 1 else many}.")
    return " ".join(said)


def _quoted(titles: Sequence[str]) -> str:
    return ", ".join(f"«{title}»" for title in titles)


def _names(data: bytes) -> list[str]:
    """The names of the cases of a CSV, as the person sees them: the column of the file that is assembled; the rows of the steps hold none."""
    return [name for row in csv.DictReader(io.StringIO(bytes(data).removeprefix(_BOM).decode("utf-8"), newline="")) if (name := " ".join(row.get("Name", "").split()).casefold())]


def _to_load(fact: Mapping[str, Any]) -> Mapping[str, Any]:
    """The run as the joined file holds it: without the cases of the person that stay in Zephyr as they were."""
    if not fact.get("stays") or fact["csv"] is None:
        return fact
    data = for_zephyr(fact["csv"], fact["stays"])
    held = len(_records(data)[1])
    return {**fact, "csv": data, "names": _names(data), "in_file": held, "stayed": len(_records(fact["csv"])[1]) - held}


def _without(data: bytes, out: Collection[int]) -> bytes:
    """The CSV without the cases that stand at the places *out*."""
    head, cases = _records(data)
    return _BOM + (head + "".join(records for place, (_name, records) in enumerate(cases) if place not in out)).encode("utf-8")


DO_NOT_LOAD = "Общий файл не грузите"  # said where the fields did not get into the joined file: no other line then offers it


def _with_fields(project: Path, included: Sequence[Mapping[str, Any]]) -> tuple[bytes | None, str]:
    """``(the file of the runs by the template of Zephyr or None, what the person is told of its fields)``.  The file by the template of each run is the one ``zephyr_file`` names as built — its record
    and its bytes hold —, else its export makes it now; a run that gets none leaves the joined file bare, and the words name it."""
    from tools.model_records import as_recorded  # as ``_facts``
    from tools import zephyr_template_export as export  # the files by the template: asked at the end alone
    from tools.zephyr_template import NO_FIELDS, THREE_STEPS, read_template, template_setting  # the same

    states = []
    for fact in included:
        root, code = Path(fact["root"]), None
        with as_recorded(root):
            found = export.zephyr_file(project, root, Path(fact["bundle"]))
            if found is not None and found["state"] == "set":
                try:
                    export.export_import_csv(project, fact["run_id"], project / found["file"])
                    found = export.zephyr_file(project, root, Path(fact["bundle"]))
                except (OSError, ValueError, KeyError) as error:  # what the export refuses, it says itself when it is run for that run
                    code = str(getattr(error, "code", "ZEPHYR_EXPORT_FAILED"))
        states.append((fact, found, code))
    if all(found is not None and found["state"] == "none" for _fact, found, _code in states):
        return None, "" if all(found.get("filled") for _fact, found, _code in states) else f"{NO_FIELDS} {THREE_STEPS}"
    for fact, found, code in states:
        if found is None or found["state"] != "built":
            return None, (f"Поля Zephyr в общий файл не попали: у прогона {fact['run_id'][:8]} не собрался файл с полями{f' ({code})' if code else ''}. "
                          f"{DO_NOT_LOAD} — поля в нём пустые; загрузите файлы прогонов по одному.")
    delimiter = read_template(project, str(template_setting(project))).delimiter
    tables = [_kept_rows(list(csv.reader(io.StringIO((project / found["file"]).read_bytes().decode("utf-8-sig"), newline=""), delimiter=delimiter)), fact) for fact, found, _code in states]
    if any(table[0] != tables[0][0] for table in tables):
        return None, f"Поля Zephyr в общий файл не попали: колонки файлов у прогонов разные. {DO_NOT_LOAD} — поля в нём пустые; загрузите файлы прогонов по одному."
    buffer = io.StringIO(newline="")
    csv.writer(buffer, delimiter=delimiter, quotechar='"', lineterminator="\r\n").writerows([tables[0][0], *(row for table in tables for row in table[1:])])
    named = states[0][1].get("template")
    return buffer.getvalue().encode("utf-8-sig"), f"Поля — из шаблона {named}." if named else "Поля — из вашего шаблона."


def _kept_rows(table: list[list[str]], fact: Mapping[str, Any]) -> list[list[str]]:
    """The rows of the file by the template of a run without the cases that are ``out`` of it: the file holds the cases of the CSV in its order, some of the person's own left out."""
    if not fact.get("out"):
        return table
    column, order, place, kept = table[0].index("Name"), fact["order"], -1, [table[0]]
    for row in table[1:]:
        if row[column]:
            place = order.index(row[column], place + 1)
        if place not in fact["out"]:
            kept.append(row)
    return kept


def _both(project: Path, facts: Sequence[Mapping[str, Any]], fields: str) -> str:
    """Of runs named one by one: what two of them took — the file, a section, a section of the one the other took —, both of whose cases the file holds, and who loads which file then:
    the joined one is for a person who loaded none of them, to one who loaded the earlier run it gives copies.  "" where no two took the same."""
    from tools.doc_sections import SectionMissing, find_section, resolve_spec, text_lines  # as ``_covers``

    taken: dict[tuple[str, str | None], tuple[int, int] | None] = {}  # what the runs named → its lines in the document as it is now; None where they are not found
    runs: dict[str, set[tuple[str, str | None]]] = {}
    for fact in facts:
        for doc in fact["docs"]:
            with contextlib.suppress(OSError, ValueError):
                path, heading = resolve_spec(project, doc)
                spec = (relative_to_project(project.resolve(), path), heading)
                runs.setdefault(fact["run_id"], set()).add(spec)
                if spec not in taken:
                    taken[spec] = None
                    text = run_store.input_file(spec[0], project, base=project).read_bytes().decode("utf-8")
                    with contextlib.suppress(SectionMissing):
                        taken[spec] = (1, len(text_lines(text))) if heading is None else find_section(text, heading)[2:]

    def holds(outer: tuple[str, str | None], inner: tuple[str, str | None]) -> bool:
        if outer == inner or outer[0] == inner[0] and outer[1] is None:
            return True
        over, under = taken[outer], taken[inner]
        return outer[0] == inner[0] and None not in (over, under) and over[0] <= under[0] and under[1] <= over[1]

    twice = {spec: [run for run, named in runs.items() if any(holds(other, spec) for other in named)] for spec in taken}
    twice = {spec: found for spec, found in twice.items() if len(found) > 1}
    said = [f"{'раздел «' + spec[1] + '»' if spec[1] else spec[0]} — прогоны {', '.join(run[:8] for run in found)}" for spec, found in twice.items()
            if not any(other != spec and holds(other, spec) and not holds(spec, other) and twice[other] == found for other in twice)]  # said once, of the larger one
    if not said:
        return ""
    began = {fact["run_id"]: fact["started"] for fact in facts}
    earlier = {run for found in twice.values() for run in sorted(found, key=began.__getitem__)[:-1]}
    shared = {run for found in twice.values() for run in found}
    later = [fact for fact in facts if fact["run_id"] not in earlier]
    own = [fact for fact in later if fact.get("doubles") or fact["run_id"] not in shared]  # its own file holds nothing of the earlier one
    files = ", ".join(f"{_own_file(project, fact)} (прогон {fact['run_id'][:8]})" for fact in own)
    take = [f"грузите только {files}"] if own else []
    take += [f"что грузить из прогона {fact['run_id'][:8]}, сказано в его отчёте, раздел «Что делать в Zephyr»" for fact in later if fact not in own]
    left = [f"Повторы в прогоне {fact['run_id'][:8]} не сняты: кейсы обоих прогонов по одним требованиям лежат в файле рядом. Снять их — скажите «сравни с прежним набором и оставь только новое»."
            for fact in later if fact not in own]
    left += [f"В файле прогона {fact['run_id'][:8]} снято как повтор {fact['doubles']} из {fact['doubles_of']} кейсов; все ли повторы прежнего набора сняты, пакет не проверяет — остались, будут копии. "
             "Снять их — скажите «сравни с прежним набором и оставь только новое»." for fact in own if fact.get("doubles") and fact["run_id"] in shared]
    gone = [fact["run_id"][:8] for fact in facts if fact["run_id"] in earlier]
    return " ".join([f"В файле кейсы обоих прогонов: {'; '.join(said)}.",
                     f"Кейсы {'прогона' if len(gone) == 1 else 'прогонов'} {', '.join(gone)} уже в Zephyr — общий файл не грузите, будут копии: {'; '.join(take)}.", *left,
                     *([] if DO_NOT_LOAD in fields else ["Ничего не грузили — грузите общий файл."])])


def _own_file(project: Path, fact: Mapping[str, Any]) -> str:
    """The file that is loaded of one run alone: of its choice where cases were taken out, by the template of Zephyr where that is built."""
    from tools.model_records import as_recorded  # as ``_facts``
    from tools.zephyr_template_export import zephyr_file  # as ``_with_fields``

    root = Path(fact["root"])
    with as_recorded(root):
        return str(project / (zephyr_file(project, root, Path(fact["bundle"])) or {}).get("file", fact["bundle"]))  # None: the settings do not read and there is no choice


def _not_in_the_file(project: Path, facts: Sequence[Mapping[str, Any]]) -> list[str]:
    """Of the file of a document: the run whose cases were taken out as repeats of an earlier set it holds no case of — what is in it of that run, and where the earlier cases are."""
    from tools.load_advice import earlier_sets  # the sets of the project that may lie in Zephyr

    held, said = {fact["run_id"] for fact in facts}, []
    for fact in facts:
        if fact.get("doubles") and (beside := [found.run_id for found in earlier_sets(project, Path(fact["root"])) if found.run_id not in held]):
            said.append(f"Из прогона {fact['run_id'][:8]} в файле только кейсы, оставленные после снятия повторов; кейсы прежнего набора в него не входят — они в Zephyr или в файле прогона {beside[0][:8]}.")
    return said


def assemble(project: Path, run_ids: list[str], *, doc: str | None = None) -> dict[str, Any]:
    """The one CSV of the runs (the runs of a document's sections when *run_ids* is empty), written below the last run, and its summary."""
    from tools.confined_output import atomic_write_confined_bytes_at_root
    from tools.run_journal import closure_cache
    from tools.open_runs import read_run_coordinate as _read_run_coordinate

    project = project.resolve()
    where_found = where(project, doc) if doc else None
    if where_found is not None and not run_ids:
        if where_found["unreadable"]:
            raise AssembleRefused("ASSEMBLE_RUN_UNREADABLE", ", ".join(f"{row['run_id']} ({row['code']})" for row in where_found["unreadable"]))
        missing = [row["section"] for row in where_found["sections"] if row["state"] == "not_started"]
        if missing:
            raise AssembleRefused("ASSEMBLE_SECTIONS_MISSING", f"{len(missing)} из {len(where_found['sections'])}: " + "; ".join(str(title) for title in missing))
        run_ids = list(dict.fromkeys(row["run_id"] for row in where_found["sections"]))
    run_ids = list(dict.fromkeys(run_ids))  # a run named twice is one run, in the place of its first mention
    with closure_cache():  # the numbers of a run read its journal again and again
        facts = [_facts(project, run_id, numbers=True) for run_id in run_ids]
    if any(fact["code"] == "CSV_MISMATCH" for fact in facts):
        raise AssembleRefused("ASSEMBLE_CSV_MISMATCH", ", ".join(fact["run_id"] for fact in facts if fact["code"] == "CSV_MISMATCH"))
    if any(fact["code"] == "CHOICE_BROKEN" for fact in facts):  # never the whole set in silence for the file of a choice that does not stand
        raise AssembleRefused("ASSEMBLE_CSV_MISMATCH", "выбор кейсов не применён — запись или файл не тот: " + ", ".join(fact["run_id"] for fact in facts if fact["code"] == "CHOICE_BROKEN"))
    parted: dict[str, dict[str, Any]] = {}
    if where_found is not None:  # the runs of a document: of each section the cases of its newest run alone
        raw = run_store.input_file(doc, project, base=project).read_bytes()
        rel = where_found["document"]
        parted = _parted(project, facts, rel, raw, [(title, first, last) for title, first, last, _number in _leaves(project, doc, facts)[1]])
        facts = [_cut(fact, parted[fact["run_id"]]["out"], parted[fact["run_id"]]["within"]) if fact["run_id"] in parted else fact for fact in facts]
    facts = _covered_beside(project, facts)  # "without a case" is said of the file, not of a run
    facts = [_to_load(fact) for fact in facts]  # after the places of the cases are done with: what stays in Zephyr is in no file
    included = [fact for fact in facts if fact["csv"] is not None]
    if not included:
        raise AssembleRefused("ASSEMBLE_NOTHING")
    headers, parts = set(), []
    for fact in included:
        head, _, rest = bytes(fact["csv"]).removeprefix(_BOM).decode("utf-8").partition("\r\n")
        headers.add(head)
        parts.append(rest if rest.endswith("\r\n") or not rest else rest + "\r\n")
    if len(headers) != 1:
        raise AssembleRefused("ASSEMBLE_CSV_MISMATCH", "шапки прогонов разные: " + ", ".join(fact["run_id"] for fact in included))
    data = _BOM + (headers.pop() + "\r\n" + "".join(parts)).encode("utf-8")
    seen: set[str] = set()
    runs = []
    for fact in facts:
        repeats = sum(name in seen for name in fact["names"])  # by the Name of the CSV: what the person sees in Zephyr, with the system and the code before the title
        seen.update(fact["names"])
        runs.append({"run_id": fact["run_id"], "docs": fact["docs"], "csv": "none" if fact["csv"] is None else "included", "code": fact["code"], "cases": fact.get("in_file", len(fact["titles"])),
                     "title_repeats": repeats, **{key: fact[key] for key in ("outcome", "generated", "accepted", "canaries", "uncovered", "awaiting", "chosen") if key in fact},
                     **({"left_out": len(parted[fact["run_id"]]["out"]), "stale": parted[fact["run_id"]]["stale"]} if fact["run_id"] in parted else {})})
    filled = [fact for fact in included if fact["names"]] or included  # a run newer ones replaced whole has nothing in the file: its fields and its own file are nobody's trouble
    by_template, fields = _with_fields(project, filled)
    if resaved := [fact["resaved"] for fact in filled if "resaved" in fact]:
        from tools.zephyr_template_export import resaved_words  # as ``_with_fields``

        fields = f"{fields} {resaved_words(resaved)}".strip()
    if stayed := sum(fact.get("stayed", 0) for fact in included):
        fields = f"{fields} {STAYED.format(count=stayed) if any(fact['names'] for fact in included) else nothing_to_load(stayed)}".strip()
    stem = "sections-" + hashlib.sha256("\n".join(f"{fact['run_id']}:{hashlib.sha256(bytes(fact['csv'])).hexdigest()}" for fact in included).encode("utf-8") + (hashlib.sha256(by_template).digest() if by_template else b"")).hexdigest()[:12]  # other fields are another file: the one assembled before stays
    summary = {"schema": "sections-assembly/1", "document": where_found and where_found["document"], "csv_sha256": "sha256:" + hashlib.sha256(data).hexdigest(), "cases": sum(row["cases"] for row in runs if row["csv"] == "included"),
               "title_repeats": sum(row["title_repeats"] for row in runs), "runs": runs, "template": "built" if by_template else None}
    root = _read_run_coordinate(project, run_ids[-1])[0]
    for name, payload in ((f"{stem}.zephyr-scale.csv", data), *([(f"{stem}.zephyr-import.csv", by_template)] if by_template else []), (f"{stem}.summary.json", json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8") + b"\n")):
        target = root / "assembled" / name
        if _already_there(root, target, payload):
            continue
        atomic_write_confined_bytes_at_root(project, root, target, payload)
    lost = _no_set(where_found["sections"]) if where_found is not None else ""
    beside = _not_in_the_file(project, included) if where_found is not None else []
    said = " ".join(filter(None, (lost, _left_out(parted), *beside)))
    much = bool(lost or beside) or any(part["stale"] * 10 > part["total"] for part in parted.values())  # over a tenth of a set: said before the name of the file
    lacking = {**({"complete": False} if lost or any(part["stale"] or part["outside_changed"] for part in parted.values()) else {}), "left_out": said} if said else {}
    changed, both = (_stale(project, included), _both(project, included, fields)) if where_found is None else ("", "")  # of runs named one by one; a document by sections says its own
    return {"status": "ok", **(lacking if much else {}), **({"changed": changed} if changed else {}), **({"both": both} if both else {}), **({} if stayed and not any(fact["names"] for fact in included) else {"output": str(root / "assembled" / f"{stem}.zephyr-{'import' if by_template else 'scale'}.csv")}), **({"fields": fields} if fields else {}), "summary": str(root / "assembled" / f"{stem}.summary.json"), **{key: summary[key] for key in ("cases", "title_repeats")},
            "runs": [{key: row[key] for key in ("run_id", "csv", "code")} for row in runs], **_without_case([{**row, "without_words": fact.get("without_words")} for row, fact in zip(runs, facts)]),
            **({key: where_found[key] for key in ("changed", "not_led") if key in where_found} if where_found else {}), **lacking,
            **({"chosen": "; ".join(f"прогон {row['run_id'][:8]}: {row['chosen']}" for row in runs if "chosen" in row)} if any("chosen" in row for row in runs) else {})}


def _cut(fact: Mapping[str, Any], out: Collection[int], within: Collection[str]) -> dict[str, Any]:
    """The run *fact* without the cases at the places *out* of its set, and without the requirements *within* the section a newer run answers for among those that have no case: its CSV, its titles and its names; ``order`` keeps the names of all, for the file by the template."""
    _head, cases = _records(fact["csv"])
    kept = [name for place, (name, _records_of) in enumerate(cases) if place not in out]
    return {**fact, "csv": _without(fact["csv"], out), "out": set(out), **{key: [row for row in fact[key] if row["requirement"] not in within] for key in ("uncovered", "awaiting") if key in fact}, "order": [name for name, _records_of in cases], "names": [" ".join(name.split()).casefold() for name in kept if name],
            "titles": [title for place, title in enumerate(fact["titles"]) if place not in out]}


def _without_case(runs: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """``without_case``: the requirements with no case in the file (``_covered_beside``) — the ones the accepted set lacks, then the ones that wait for the analyst — each by its number or its first words, its run and why."""
    said = [f"{row['without_words'][gap['requirement']]} (прогон {number} — {why}{', ревьюер спорит' if gap.get('disputed') else ''})"
            for key, why in (("uncovered", "нет принятого кейса"), ("awaiting", "ждёт ответа аналитика")) for number, row in enumerate(runs, 1) for gap in row.get(key) or ()]
    return {"without_case": "без кейса: " + "; ".join(said)} if said else {}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = JsonArgumentParser(description="Where the runs of a document's sections stand, and one Zephyr CSV of them.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--doc", help="the document told apart by sections: where the runs stand; with --write, the CSV of the runs of its sections")
    parser.add_argument("--run", action="append", default=[], help="a run id, in the order of the CSV (with --write)")
    parser.add_argument("--write", action="store_true", help="write the one CSV and its summary below the last run")
    args = parser.parse_args(argv)
    try:
        if bool(args.doc) == bool(args.run) or (args.run and not args.write):
            raise AssembleRefused("ASSEMBLE_ARGUMENTS")
        result = assemble(Path(args.project), args.run, doc=args.doc) if args.write else where(Path(args.project), args.doc)
    except AssembleRefused as error:
        print(json.dumps({"status": "error", "code": error.code, "hint": error.hint, "detail": str(error)}, ensure_ascii=False))
        return 2
    except Exception as error:  # noqa: BLE001 - one JSON, code 2
        code = getattr(error, "code", None)
        code = code if isinstance(code, str) and code else "ASSEMBLE_FAILED"
        print(json.dumps({"status": "error", "code": code, "hint": str(error) or type(error).__name__, **({"fix": fix_for(code)} if fix_for(code) else {})}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    from tools import call_trace

    raise SystemExit(call_trace.run("assemble_sections", main))  # TRASSA_TRACE=1: the line of this command in the trace of its run
