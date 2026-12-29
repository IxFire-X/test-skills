"""v0.9, B5: the cases of an accepted run carried into a run whose requirements changed while the code of its context did not; the review still
sees the whole set (the user: «Весь набор»).

Here what is carried — the print of a requirement and of its places in the documents, the groups the cases tie, which of the cases and of the requirements
go (``case_verdict``), the fragment of a carried batch (pure) —, the receipt ``requirement-blocks`` of every run (only prints), the source of a carry
with every condition on it (reads only), the receipt ``carried-cases`` of what is taken from it, proved against the source read anew, and the plan of a
repeat: the carried batches and the batches written anew.  Doubt is never a carry: a case goes only when every requirement it checks is found again,
exactly once on both sides, under the same lines of the documents, and the lines its checks cite stand; a requirement goes only when it is found again
the same; what it lost of its cases (a kind, a canonical requirement without a case) is named to the generator, who writes it.  The number of a requirement and the numbers of its lines are no
part of a print: a requirement put in before it changes nothing of it.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import itertools
import json
import os
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any, NamedTuple

from tools import model_records
from tools.canonical_document import WITHOUT_CASE, asked_without_case, leaves, shown_setup_handles, unheld_root_literals, with_digest, without_case_limit
from tools.carry_records import (CARRIED_KIND, REASONS, SAMPLES_INPUT, Refusal, batch_row, by_the_template_alone as _by_the_template_alone, by_the_tests_alone as _by_the_tests_alone, carried_rows as _listed, content_digest,
                                 earlier_runs, half_said, pasted_digest, reason_for, recorded_carry as _recorded_carry, requested_documents, say, volume_note)
from tools.clock import local_day
from tools.confined_output import read_confined_bytes
from tools.digests import json_digest
from tools.doc_sections import code_blocks, headings, is_answers_file, text_lines
from tools.model_records import as_recorded, read_model_request_with_state, of_run
from tools.names import PROFILE_CASES_ONLY, TITLED, titles_by_number, with_titles
from tools.refusal_log import stage_refused
from tools.requirement_lines import document_lines, mark_place, placed, recorded_from_line, requirement_marks, run_documents, run_views, still_written, text_before_rename
from tools.revision_selection import coverage_gaps
from tools.scan_rules import is_code
from tools.schema_validation import schema_diagnostics
from tools.zephyr_template import read_template
from tools.stack_catalog import inside_unlinked

MOST_AFFECTED = 0.5  # with over this share of the requirements of the new run affected and over this share of the cases of the source left nothing is carried: the whole run is simpler and no dearer
BLOCKS_KIND = "requirement-blocks"  # the receipt of every run whose plan stands: ``{blocks: {marker_digest, documents, requirements}}``
BLOCKS_ERROR = "requirement_blocks_error"  # the key an answer about the plan carries where that receipt cannot be written
_BLOCK_ENDS = 3  # a heading of levels 1–3 ends a block; a deeper one is a line of it
_DAY = r"(?:\d{1,2}\.\d{1,2}\.\d{2,4}|\d{4}-\d\d-\d\d|\d{1,2} [а-яёa-z]{3,9} \d{4})(?: ?г\.)?"
_PERSON = r"(?:(?:[А-ЯЁA-Z]\. ?){1,2}[А-ЯЁA-Z][а-яёa-z-]{1,30}|[А-ЯЁA-Z][а-яёa-z-]{1,30}(?: [А-ЯЁA-Z][а-яёa-z-]{1,30}| [А-ЯЁA-Z]\.(?: ?[А-ЯЁA-Z]\.)?){1,2})"  # one word may name a role: «Администратор»
_LABEL = r"(?:версия(?: документа)?|ревизия|редакция(?: от)?|дата(?: документа| изменения| последнего изменения| обновления| создания| утверждения)?|последнее изменение|изменено|обновлено|(?:document )?version|revision|date|updated|last (?:updated|modified))"
_OF_VERSION = re.compile(rf"{_LABEL}(?: ?[:—–] ?| )(?:(?:v\.? ?)?\d{{1,4}}(?:\.\d{{1,4}}){{0,3}}(?:,? (?:(?:от|of) )?{_DAY})?|{_DAY})(?: \((?:черновик|проект|draft)\))?\.?",
                         re.IGNORECASE)  # «Версия: 1.2», «Версия 2 от 27.12.2026.», «Дата последнего изменения: 27.12.2026»
_OF_WRITER = re.compile(rf"(?i:автор|составил|author) ?[:—–] ?{_PERSON}\.?")
_UNIT = re.compile(r"\b(?:служба|отдел|департамент|управление|команда|группа|центр|бюро|сектор|дирекция|team|department|service|group|office|unit|division|support)\b", re.IGNORECASE)  # no name of a person
_HISTORY = frozenset({"история изменений", "история изменений документа", "история версий", "история правок", "журнал изменений", "лист изменений", "лист регистрации изменений",
                      "changelog", "change log", "revision history", "version history"})  # the titles of a list of the changes of a document
_ABOUT = frozenset({"о документе", "сведения о документе", "карточка документа", "document information"})  # of a section that says of the document
_COLUMNS = frozenset({"№", "номер", "версия", "дата", "автор", "кто изменил", "описание", "изменение", "изменения", "что изменено", "описание изменения", "описание изменений",
                      "комментарий", "комментарии", "примечание", "version", "date", "author", "description", "changes"})  # of a table of the versions
_OF_VERSIONS = {"версия": 0, "version": 0, "дата": 1, "date": 1, "автор": 2, "author": 2, "изменение": 3, "изменения": 3, "что изменено": 3, "описание изменений": 3, "changes": 3}  # two of these four at least make a table one of versions
_ENTRY = re.compile(rf"(?:[-+*] |\d{{1,3}}[.)] )(?:(?:(?:версия |version |v\.? ?)?\d{{1,4}}(?:\.\d{{1,4}}){{0,3}})(?: ?[—–,(-] ?| )(?:от )?)?{_DAY}", re.IGNORECASE)  # «- 1.1 (27.12.2026) — …»: with a day
_CARD = frozenset({"автор", "составил", "author", "документ", "название", "номер документа", "код документа", "статус", "проект", "продукт", "заказчик", "исполнитель", "владелец", "ответственный", "отдел",
                   "подразделение", "согласовано", "утверждено", "утвердил", "согласовал", "title", "document", "status", "project", "product", "owner", "tags", "id", "language"})  # with ``_LABEL``: the labels a card of a document has
# the fingerprints (``skill_pack_digest``) of the releases before 0.11.0 that have the receipt requirement-blocks — 0.9.0, 0.9.1, 0.9.2, 0.10.0, 0.10.1 —: nothing is carried from their sets
BEFORE_0_11 = frozenset("sha256:" + value for value in (
    "fb35f0019cf2430ff3584f77f82371475aa5164aacbc8c8a642218bccfbea23b", "c5666725b20cb4f3eb9312d2ee71d1a14f8e902bb1c9e0461ab3ea6a0ec85e95",
    "a0980232f228866dec02fca3dc3ffd714c3f0be9164c0c30d9d4e2452d9cec78", "c067c0f321912b1427dfd163ba5bd58b87e05beafadf873915a79b980ac58a13",
    "024281ac5eb1a83f8e3c3180402603222ff548eba7b270e8626b039f86468e1a"))
OTHER_VERSION = "Прежний набор сделан другой версией пакета; перенесённые из него кейсы ревьюер проверяет вместе с новыми."
_PACK_ROOT = Path(__file__).resolve().parents[1]
_BLOCKS_SCHEMA = _PACK_ROOT / "schemas" / "requirement-blocks.schema.json"
_CARRIED_SCHEMA = _PACK_ROOT / "schemas" / "carried-cases.schema.json"
_NAMED = 8  # so many of the differing inputs a reason names
_PATHS = 10  # so many paths — and rows of differences — an answer carries, the count of the rest beside them: a project of six hundred changed files is no answer of forty thousand characters
_UNREADABLE = (IndexError, KeyError, OSError, StopIteration, TypeError, ValueError)  # a journal, a receipt, a lock, a refusal that does not read: that run says nothing and the search goes on
_OF_THE_RUN = frozenset({"NO_CARRY_CSV", "NO_SOURCE", "DOCS_SET", "DOCS_OUTSIDE", "DOCS_ORDER", "DOC_GONE", "CANON_BROKEN", "MOSTLY_PARAPHRASED", "ALL_PARAPHRASED",
                         "NO_GROUP_CONFIRMED", "OVER_HALF_CHANGED", "SEARCH_FAILED", "CASES_OF_OTHER_RUN"})  # said as they are: no earlier run is named, the reason is about this run or about the groups


def reason_line(run_id: str, refused: Refusal) -> str:
    """What ``scan`` and ``next`` print: the reason, with the earlier run it is about where it is about one."""
    return say(refused) if refused.code in _OF_THE_RUN else f"прогон {run_id}: {say(refused)}"  # (``_line``: the same rule where only the text is at hand)


def _numbered(item: str) -> tuple[str, str] | None:
    """*item* as ``(what stands before its number, the number as written)``: the digits it ends with; None where it ends with none.  One pass: no pattern to backtrack on a long id."""
    head = item.rstrip("0123456789")
    return (head, item[len(head):]) if len(head) < len(item) else None


def id_ranges(ids: Sequence[str]) -> str:
    """*ids* in their order, three or more of one pattern that follow one another as a range — of one width where the numbers are padded, ``TC-B4-0001…0011``, else by their
    value, ``ТК-9…12``."""
    said: list[str] = []
    run: list[tuple[str, int, str]] = []  # (what stands before the number, the number, the number as written)

    def flush() -> None:
        said.extend([f"{run[0][0]}{run[0][2]}…{run[-1][2]}"] if len(run) >= 3 else [f"{head}{text}" for head, _number, text in run])
        run.clear()

    for item in ids:
        found = _numbered(item)
        if found is None:
            flush()
            said.append(item)
            continue
        head, text = found
        if not (run and run[-1][0] == head and (len(run[-1][2]) == len(text) or not (run[-1][2].startswith("0") or text.startswith("0"))) and run[-1][1] + 1 == int(text)):
            flush()
        run.append((head, int(text), text))
    flush()
    return ", ".join(said)


def requirement_print(requirement: Mapping[str, Any], views: Mapping[str, str] | None = None) -> str:
    """What makes a source requirement of two runs the same one: its text and the documents it comes from — computed by the code, never named by a model.  *views*: the views of
    the sections of the run the requirement is of (``run_views``) — a requirement cited in a view comes from its file."""
    return json_digest({"documents": sorted({mark_place(mark, views)[0] for mark in requirement["provenance"]}), "text": requirement["text"]})


def case_digest(case: Mapping[str, Any]) -> str:
    """What a carry keeps of a case: all of it but ``display_order``, the one thing a cut changes."""
    return json_digest({key: value for key, value in case.items() if key != "display_order"})


THROUGH = "сквозной"  # the kind of a case that checks canonical requirements of more than one source requirement: a set must not lose it


def _kinds(case: Mapping[str, Any]) -> frozenset[str]:
    """The kinds of a case — its categories and its technique, ``OTHER`` none: what a requirement must keep of the cases it had, however many of them go."""
    technique = case.get("technique", "OTHER")
    return frozenset({*case.get("categories", ()), *(() if technique == "OTHER" else (technique,))})


def _lines_at(lines: Sequence[str], numbers: Sequence[int]) -> list[str]:
    return [lines[at - 1].rstrip() for at in numbers if lines[at - 1].strip()]


def _spans(lines: Sequence[str], cited: Collection[int], levels: Mapping[int, int], answers: Sequence[tuple[int, int]] | None = None) -> dict[int, range]:
    """``{cited line: the lines of its block}`` of one document with the headings *levels* (``{line: level}``), as :func:`_divided` cuts them."""
    stops = sorted({*cited, *(at for at, level in levels.items() if level <= _BLOCK_ENDS)})
    spans = {}
    for line in cited:
        start, end = line, next((at for at in stops if at > line), len(lines) + 1)
        if answers is not None:
            start, end = next(((first, last + 1) for first, last in answers if first <= line <= last), (line, line + 1))
        spans[line] = range(start, end)
    return spans


def _property(line: str) -> bool:
    """Whether *line* says of the document itself: its whole label is a word of the closed list, its value a number of a version, a day or — of an author — a name."""
    text = re.sub(r"^(?:(?:[-+>]|\*(?= )) ?){1,4}", "", " ".join(line.split()))  # an item of a list, a quotation
    if len(text) > 120:
        return False
    if text.startswith("|"):
        cells = [cell.strip() for cell in text.strip("|").split("|")]
        if len(cells) != 2:
            return False
        text = f"{cells[0]}: {cells[1]}"
    bold = text.startswith(("**", "__"))  # «**Автор** Анна Смирнова»: the bold ends the label
    text = " ".join(re.sub(r"\*|(?<!\w)_+|_+(?!\w)|[\"'`]", "", text).split())
    return bool(_OF_VERSION.fullmatch(text) or (_OF_WRITER.fullmatch(text) or bold and _OF_WRITER.fullmatch(text.replace(" ", ": ", 1))) and not _UNIT.search(text))


def _versions_head(lines: Sequence[str], at: int) -> bool:
    """Whether the line *at* is the head of a table of the versions of a document: every column a word of the closed list, two of the version, the day, the writer and the changes among them."""
    head, dashes = lines[at - 1].strip(), lines[at].strip() if at < len(lines) else ""
    cells = {" ".join(re.sub(r"[*_`]", "", cell).split()).casefold() for cell in head.strip("|").split("|")}
    return head.startswith("|") and cells <= _COLUMNS and len({_OF_VERSIONS[cell] for cell in cells & _OF_VERSIONS.keys()}) > 1 and "-" in dashes and set(dashes) <= set("|-: ")


def _label(label: str) -> bool:
    """Whether *label* is one a card of a document has: a word of the closed lists."""
    name = " ".join(re.sub(r"[*`\"']|__", "", label).replace("_", " ").split()).casefold()
    return name in _CARD or re.fullmatch(_LABEL, name) is not None


def _card_line(line: str) -> bool:
    """Whether *line* may stand in a card of a document: a property, a value or a row of two columns under a label of such a card, or a line that says nothing."""
    plain = re.sub(r"\*|(?<!\w)_+|_+(?!\w)|`", "", line).strip(" >+-")
    if plain.startswith("|"):
        cells = [cell.strip() for cell in plain.strip("|").split("|")]
        return all(not cell.strip("-: ") for cell in cells) or len(cells) == 2 and _label(cells[0])
    label, colon, _value = plain.partition(":")
    return not plain or _property(line) or bool(colon) and _label(label)


def _of_front_matter(lines: Sequence[str]) -> set[int]:
    """The properties of the front matter — of one whose every key is a label of a card of a document."""
    closing = next((at for at in range(2, len(lines) + 1) if lines[at - 1].strip() == "---"), 1) if lines and lines[0].strip() == "---" else 1
    keys = [key for line in lines[1:closing - 1] for key, colon, _value in [line.strip().removeprefix("- ").partition(":")] if colon and not key.startswith("#")]
    return {at for at in range(2, closing) if _property(lines[at - 1])} if all(_label(key) for key in keys) else set()


def _of_card(lines: Sequence[str], span: range, code: Collection[int]) -> set[int]:
    """The lines of *span* — the head of a document — that say of it: the properties of a paragraph that is a card of the document (``_card_line``, each of its lines: one label of another thing, or a
    line of a text, and the properties beside it are of that), and the table of the versions before any other line."""
    own: set[int] = set()
    text = False  # a line that is neither blank nor own stood above
    for filled, group in itertools.groupby(span, key=lambda at: bool(lines[at - 1].strip())):
        if not filled:
            continue
        block = list(group)
        if not text and _versions_head(lines, block[0]) and all(lines[at - 1].strip().startswith("|") for at in block):
            own.update(block)
            continue
        if not set(block) & set(code) and all(_card_line(lines[at - 1]) for at in block):
            own.update(at for at in block if _property(lines[at - 1]))
        text = text or not own.issuperset(block)
    return own


def _log(lines: Sequence[str], span: range) -> bool:
    """Whether *span* is nothing but a list of the changes: a table of versions, or items each with its day.  Any other line — a heading, a sentence, code — and the section is a rule."""
    filled = [at for at in span if lines[at - 1].strip() not in ("", "---")]
    if not filled:
        return True
    if lines[filled[0] - 1].strip().startswith("|"):
        return _versions_head(lines, filled[0]) and all(lines[at - 1].strip().startswith("|") for at in filled)
    return all(_ENTRY.match(re.sub(r"\*\*|__|`", "", lines[at - 1].strip())) for at in filled)


def _own_lines(lines: Sequence[str], cited: Collection[int]) -> set[int]:
    """The lines of a document that are no rules of the product: the properties and the table of versions of its head — a front matter, the lines from its title, the one heading of level 1, to
    the first heading under it, a section about the document (``_ABOUT``) — and a list of the changes (``_log``), each where no requirement stands.  In doubt a line is a rule."""
    found = headings("\n".join(lines))
    code = {at for first, last in code_blocks(text_lines("\n".join(lines)))[0] for at in range(first, last + 1)}
    own = _of_front_matter(lines)
    if found and found[0][1] == 1 and sum(level == 1 for _at, level, _title in found) == 1:
        head = range(found[0][0] + 1, found[1][0] if len(found) > 1 else len(lines) + 1)
        if not any(at in head for at in cited):
            own |= _of_card(lines, head, code)
    for at, level, title in found:
        name = re.sub(r"^\d{1,3}(?:\.\d{1,3}){0,4}[.)]? ", "", " ".join(re.sub(r"[*_`]", "", title).split()).casefold()).rstrip(":. ")
        end = next((other for other, deeper, _other in found if other > at and deeper <= level), len(lines) + 1)
        if name not in _ABOUT | _HISTORY or any(at <= line < end for line in cited):
            continue
        if name in _ABOUT:
            said = _of_card(lines, range(at + 1, end), code)
            own |= set(range(at, end)) if all(line in said or not lines[line - 1].strip() for line in range(at + 1, end)) else said
        elif _log(lines, range(at + 1, end)):
            own.update(range(at, end))
    return own


def _divided(lines: Sequence[str], cited: Collection[int], former: bool = False, answers: Sequence[tuple[int, int]] | None = None,
             aside: Collection[int] = ()) -> tuple[dict[int, str], str]:
    """``({cited line: the print of its block}, the print of the rest)`` of one document.  A block starts on a cited line and ends before the next cited
    one or the next heading of levels 1–3; its print takes its lines and the headings it stands under.  The rest is every line outside every block;
    blank lines and trailing blanks count nowhere.  *former*: the headings as up to 0.12 (``doc_sections.headings``).  *answers* — of a file of answers, ``(first, last)`` line of each: the block of a
    cited line is the answer it stands in, else that line alone — what follows it is another answer and no part of this one; *aside* — lines left out of the rest."""
    levels = {at: level for at, level, _title in headings("\n".join(lines), former)}
    blocks, inside = {}, set()
    for line, span in _spans(lines, cited, levels, answers).items():
        under: list[int] = []  # the headings the block stands under, the outermost first
        for at in sorted(at for at in levels if at < span.start):
            under = [above for above in under if levels[above] < levels[at]] + [at]
        under = [above for above in under if levels[above] < levels.get(span.start, 7)]  # a cited heading stands under the higher ones only
        blocks[line] = json_digest({"under": _lines_at(lines, under), "lines": _lines_at(lines, span)})
        inside.update(span)
    return blocks, json_digest(_lines_at(lines, [at for at in range(1, len(lines) + 1) if at not in inside and at not in aside]))


def _sections(lines: Sequence[str]) -> list[tuple[list[str], str, range]]:
    """``(the prints of the headings it stands under, its own the last; its title; its lines)`` of every section of a document — from a heading to the next one of any level; the lines before the
    first heading are a section of their own, under none."""
    found = headings("\n".join(lines))
    ends = [at for at, _level, _title in found] + [len(lines) + 1]
    sections: list[tuple[list[str], str, range]] = [([], "", range(1, ends[0]))]
    under: list[tuple[int, str]] = []  # (level, print) of the headings above and its own
    for (at, level, title), end in zip(found, ends[1:]):
        under = [row for row in under if row[0] < level] + [(level, json_digest(lines[at - 1].rstrip()))]
        sections.append(([digest for _level, digest in under], title, range(at, end)))
    return sections


def _below(chain: Sequence[str], other: Sequence[str]) -> bool:
    """Whether the section under *other* is that of *chain* or stands in it; the lines before the first heading hold no section."""
    return list(other) == list(chain) or bool(chain) and list(other[:len(chain)]) == list(chain)


def requirement_blocks(requirements: Sequence[Mapping[str, Any]], documents: Mapping[str, bytes],
                       views: Mapping[str, str] | None = None, former: bool = False) -> dict[str, list[dict[str, Any]]]:
    """The prints of the places of *requirements* in *documents* (project path → bytes), nothing of their texts; *views* — those of the run of the requirements (``run_views``):

    ``documents``    — by path: the print of the ``rest``, of a document with lines that are no rules (``_own_lines``) the print of its ``body`` — the rest without them —, the ``order`` the requirements stand in it, of a file of answers — not *former* — what :func:`_said_rest` says of it, of any other its ``sections``: the headings each stands
                       under (``at``, their prints), the print of its lines outside every block (``rest``) and the requirements whose block starts in it (``holds``);
    ``requirements`` — in their order: the print of the record, whether it stands word for word on a line it cites (``verbatim``) and the ``blocks``
                       of its lines (``_divided``); a mark that names no line of a document has none.  A file of answers is divided by its answers, and an answer no line of which the requirement it is
                       said of is taken from stands among the blocks of that one; one said of nobody is of the ``rest``.  *former*: as a receipt of an earlier version divides."""
    texts, places, spans = _places(requirements, documents, views, former)
    divided = {path: _divided(lines, {line for _row, found in places for at, line in found if at == path}, former, spans[path]) for path, lines in texts.items()}
    first = {path: [(min(line for at, line in found if at == path), index, row["source_requirement_id"])
                    for index, (row, found) in enumerate(places) if any(at == path for at, _line in found)] for path in texts}
    cited = {path: {line for _row, found in places for at, line in found if at == path} for path in texts}
    own = {path: set() if former or is_answers_file(path) else _own_lines(texts[path], cited[path]) for path in texts}
    return {
        "documents": [{"path": path, "rest": divided[path][1], "order": [item for _line, _index, item in sorted(first[path])],
                       **({"body": _divided(texts[path], cited[path], aside=own[path])[1], "own": [{"at": at, "print": json_digest(texts[path][at - 1].strip())} for at in sorted(own[path]) if texts[path][at - 1].strip()]}
                          if own[path] else {}),
                       **({} if former else _said_rest(texts[path], places, path, spans[path]) if is_answers_file(path) else {"sections": _sectioned(texts[path], sorted((line, index, row["source_requirement_id"]) for index, (row, found) in enumerate(places)
                                                                                                for at, line in found if at == path), own[path])})} for path in texts],
        "requirements": [{"source_requirement_id": row["source_requirement_id"], "print": requirement_print(row, views),
                          "verbatim": any(_word_for_word(text, texts, found, former) for text in (row["text"], text_before_rename(row, texts)) if text is not None),
                          "blocks": sorted(({"path": path, "digest": divided[path][0][line]} for path, line in found), key=lambda block: (block["path"], block["digest"]))}
                         for row, found in places],
    }


def _said_rest(lines: Sequence[str], places: Sequence[tuple[Mapping[str, Any], list[tuple[str, int]]]], path: str,
               answers: Sequence[tuple[int, int]] | None) -> dict[str, Any]:
    """``{said, asked}`` of a file of answers: the print of its rest but the lines that answer nothing (``scope_pause.no_answers``) — a greeting and the date under a name are new at every
    round —, and the prints of the questions among those, in their order: a bare «да» means what the question above it asks.  Of a copy of the file of questions the lines are those the reader takes
    (``scope_pause.taken_lines``): a line of the package and a ready line with no words are no part of the rest."""
    from tools.scope_pause import no_answers, taken_lines  # as ``answers_of``

    lines = taken_lines(lines)
    aside = no_answers(lines)
    cited = {line for _row, found in places for at, line in found if at == path}
    return {"said": _divided(lines, cited, False, answers, aside)[1], "asked": [json_digest(lines[at - 1].strip()) for at in sorted(aside) if "?" in lines[at - 1]]}


def _same_text(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """Whether the lines outside the requirements — of a document or of a section, in two receipts — say the same: all of them, or all but those that are no rules (``body``).  A receipt of before
    has the whole alone: it proves a document nobody edited and no change of a property."""
    return before.get("rest") == after.get("rest") or before.get("body", before.get("rest")) == after.get("body", after.get("rest"))


def property_edits(source: Mapping[str, Any], blocks: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The edits of lines that are no rules, by two receipts: ``{path, lines}`` of each document where such a line of *blocks* is new or changed — ``lines`` its numbers — or, with no number, one
    was taken away.  A receipt of before names no line: it tells them only of a document that differs in nothing else."""
    theirs = {row["path"]: row for row in source["documents"]}
    found = []
    for row in blocks["documents"]:
        old = theirs.get(row["path"])
        if old is None or old["rest"] == row["rest"] or "own" not in old and not _same_text(old, row):
            continue
        was = {item["print"] for item in old.get("own", ())}
        lines = [item["at"] for item in row.get("own", ()) if item["print"] not in was]
        if lines or was - {item["print"] for item in row.get("own", ())} and _same_text(old, row):
            found.append({"path": row["path"], "lines": lines})
    return found


def properties_said(edits: Sequence[Mapping[str, Any]], blocks: Mapping[str, Any]) -> list[str]:
    """What the report and the check of a document say of *edits* (``property_edits``): the person sees that an edit was read and taken for no rule."""
    several = sum(1 for row in blocks["documents"] if not is_answers_file(row["path"])) > 1
    said = []
    for row in edits:
        where, lines = f" в {row['path']}" if several else "", [str(at) for at in row["lines"]]
        said.append(f"Правку {'строки' if len(lines) == 1 else 'строк'} {said_list(lines)}{where} (свойства документа) правилом не считаю." if lines
                    else f"Убранные строки свойств документа{where} правилом не считаю.")
    return said


def _same_rest(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """Whether the lines of a document outside its blocks say the same in two receipts; of a file of answers also where only lines that answer nothing differ, no question of before gone,
    worded anew or moved past another.  A receipt of before says the whole rest alone."""
    if _same_text(before, after):
        return True
    now = iter(after.get("asked") or ())
    return "said" in before and before["said"] == after.get("said") and all(question in now for question in before["asked"])


def _word_for_word(text: str, texts: Mapping[str, Sequence[str]], found: Sequence[tuple[str, int]], former: bool) -> bool:
    """Whether the wording of a requirement stands word for word on a line it cites, or — not *former* — is put together of whole lines of it, in parts that each stand so from one of the
    places it cites, three words or more, in the order of the document and no place left out but an answer: a marking joins two paragraphs of a document into one requirement."""
    if any(recorded_from_line(text, texts[path], line) for path, line in found):
        return True
    rest = [] if former else text.splitlines()
    parts = len(rest)
    for path, line in sorted(set(found)):
        taken = next((count for count in range(len(rest), 0, -1) if recorded_from_line("\n".join(rest[:count]), texts[path], line)), 0)
        if len(" ".join(rest[:taken]).split()) < 3 and not is_answers_file(path):  # a word or two stand anywhere
            return False
        rest = rest[taken:]
    return parts > 0 and not rest


def _places(requirements: Sequence[Mapping[str, Any]], documents: Mapping[str, bytes], views: Mapping[str, str] | None, former: bool = False) -> tuple[
        dict[str, list[str]], list[tuple[Mapping[str, Any], list[tuple[str, int]]]], dict[str, list[tuple[int, int]] | None]]:
    """``(the lines of each document, (requirement, the ``(path, line)`` it stands on) in their order, the answers of each file of answers or None)`` — what :func:`requirement_blocks` divides."""
    from tools.scope_pause import answers_of  # the one reader of a file of answers; the pause is above this module: loaded where the files are read

    texts = {path: document_lines(documents[path]) for path in sorted(documents)}
    places = [(row, [(path, line) for path, line in requirement_marks(row, texts, views) if 0 < line <= len(texts[path])]) for row in requirements]
    answers = [] if former else answers_of(placed(requirements, views), texts)
    for path, first_line, last_line, whose in answers:
        for _row, found in places:
            if whose.intersection(found) and not any(at == path and first_line <= line <= last_line for at, line in found):
                found.append((path, first_line))
    spans = {path: None if former or not is_answers_file(path) else [(first_line, last_line) for at, first_line, last_line, _whose in answers if at == path] for path in texts}
    return texts, places, spans


def _block_texts(requirements: Sequence[Mapping[str, Any]], pages: Pages | None) -> dict[str, str]:
    """``{requirement of the new run: its text and the lines of its blocks}``; the text alone where *pages* of the run are not read."""
    found_in = {row["source_requirement_id"]: [str(row.get("text") or "")] for row in requirements}
    read = pages() if pages else None
    if read:
        texts, places, answers = _places(*read)
        for path, lines in texts.items():
            levels = {at: level for at, level, _title in headings("\n".join(lines))}
            spans = _spans(lines, {line for _row, found in places for at, line in found if at == path}, levels, answers[path])
            for row, found in places:
                found_in.get(row["source_requirement_id"], []).extend(lines[number - 1] for at, line in found if at == path for number in spans[line])
    return {item: "\n".join(parts) for item, parts in found_in.items()}


def _numbers(rows: Sequence[Mapping[str, Any]], views: Mapping[str, str] | None) -> dict[str, str]:
    """:func:`requirement_labels` of the *rows* a document numbers: a line number is no name another line would use."""
    return {item: label for item, label in requirement_labels(rows, views).items() if not label.startswith(("строка ", "—"))}


# a Latin letter and the Cyrillic one that looks like it, both small
_CYRILLIC_TWIN = dict(zip("abcehkmoptxy", "\u0430\u0432\u0441\u0435\u043d\u043a\u043c\u043e\u0440\u0442\u0445\u0443"))
_TO_LATIN = str.maketrans({cyrillic: latin for latin, cyrillic in _CYRILLIC_TWIN.items()})


def _spelled(number: str) -> str:
    """*number* whatever its case and whichever of two letters that look alike it is written with."""
    return number.casefold().translate(_TO_LATIN)


def _any_spelling(number: str) -> str:
    """The pattern of *number* as a hand may write it (``_spelled``); one of one or two characters only as it is, or ``/api/v1/`` would name «V1»."""
    if len(number) < 3:
        return re.escape(number)
    letters = (f"[{letter}{_CYRILLIC_TWIN[letter]}]" if letter in _CYRILLIC_TWIN else re.escape(letter) for letter in _spelled(number))
    return f"(?i:{''.join(letters)})"


def naming_along(texts: Mapping[Any, str], numbers: Mapping[Any, str | None], own: Mapping[Any, str], gone: Collection[str]) -> set[Any]:
    """Which of *texts* name one of the numbers *gone*, or the number of one that does, along the chain; *numbers* — the number each is known by, *own* — the one that is no reference in it."""
    naming, sought = set(), set(gone)
    while sought:
        named = re.compile(_naming(sought, _any_spelling))
        more = {item for item, text in texts.items() if item not in naming and {_spelled(found) for found in named.findall(text)} - {_spelled(own.get(item) or "")}}
        naming |= more
        sought = sought | {number for item in more if (number := numbers.get(item))} if more else set()
    return naming


def _referring(source: Sequence[Mapping[str, Any]], stands: Collection[str], requirements: Sequence[Mapping[str, Any]], found: Mapping[str, str],
               views: Views | None, pages: Pages | None) -> set[str]:
    """The requirements of the new run that stand as they were and name the number of a requirement of the *source* that does not (*stands*: its ids that do), along the chain: A04 that
    says «по правилам A01» is another requirement where A01 is changed or gone, and so is A05 that names A04.  *found*: ``{id in the source: id in the new run}``."""
    before = _numbers(source, (views or (None, None))[0])
    gone = {label for item, label in before.items() if item not in stands}
    if not gone:
        return set()
    held = {found[item]: before.get(item) for item in stands if item in found}
    texts = _block_texts(requirements, pages)
    return naming_along({item: texts[item] for item in held}, held, _numbers(requirements, (views or (None, None))[1]), gone)


def _sectioned(lines: Sequence[str], cited: Sequence[tuple[int, int, str]], own: Collection[int] = ()) -> list[dict[str, Any]]:
    """The ``sections`` of a document of ``requirement_blocks``; *cited* — ``(line, place, id)`` of every line a requirement cites in it, in the order of the lines."""
    levels = {at: level for at, level, _title in headings("\n".join(lines))}
    inside = {at for span in _spans(lines, {line for line, _index, _item in cited}, levels).values() for at in span}
    return [{"at": chain, "rest": json_digest(_lines_at(lines, [at for at in span if at not in inside])), "holds": list(dict.fromkeys(item for line, _index, item in cited if line in span)),
             **({"body": json_digest(_lines_at(lines, [at for at in span if at not in inside and at not in own]))} if any(at in own for at in span) else {}),
             **({"history": True} if span and all(at in own for at in span) else {})}
            for chain, _title, span in _sections(lines)]


def tied_groups(document: Mapping[str, Any]) -> list[tuple[list[str], list[str]]]:
    """The groups of the source requirements of a canonical document — ``(source requirement ids, case ids)``, each in the order of the document.
    Two requirements are tied by a canonical requirement both map to, by a case that checks both, by the cases of one ``param_group``; a
    requirement no case checks is a group without cases."""
    order = [row["source_requirement_id"] for row in document["source_requirements"]]
    group_of = {source: {source} for source in order}

    def tie(sources: Sequence[str]) -> None:
        merged = set().union(*(group_of[source] for source in sources))
        group_of.update(dict.fromkeys(merged, merged))

    owners: dict[str, list[str]] = {}  # canonical requirement → the source requirements that map to it
    for mapping in document["source_to_canonical_mappings"]:
        for canonical in mapping["canonical_requirement_ids"]:
            owners.setdefault(canonical, []).append(mapping["source_requirement_id"])
    checked = {case["case_id"]: [source for canonical in case["requirement_ids"] for source in owners[canonical]] for case in document["test_cases"]}
    variants: dict[str, list[str]] = {}
    for case in document["test_cases"]:
        if "param_group" in case:
            variants.setdefault(case["param_group"], []).extend(checked[case["case_id"]])
    for sources in (*owners.values(), *checked.values(), *variants.values()):
        tie(sources)
    found: dict[int, tuple[list[str], list[str]]] = {}
    for source in order:
        found.setdefault(id(group_of[source]), ([], []))[0].append(source)
    for case_id, sources in checked.items():
        found[id(group_of[sources[0]])][1].append(case_id)
    return list(found.values())


Views = tuple[Mapping[str, str] | None, Mapping[str, str] | None]  # the views of the sections of the source run and of the new run (``run_views``)


_A_MARK = re.compile(r"\A\W*[^\W\d_]{1,8}-?\d[\d.]*")  # «FR-2», «P03» at the head of a record: the mark of the requirement, no number of a rule


def answered_again(source: Sequence[Mapping[str, Any]], source_blocks: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]], blocks: Mapping[str, Any]) -> dict[str, str]:
    """``{id in the source → id in the new run}`` of the requirements an answer of the file of answers is written into, where neither the line of the document nor the answer changed.  The marking
    writes the answer into the text of the requirement, so its record is never the line of the document, and two runs word it differently: such a requirement is told by its places alone.  Taken where
    both records are the marking's own words, both stand on the same blocks, a line of a document and an answer among them, no other requirement of its run stands on any of these (a line may have been
    two requirements and be one now), the two records name the same numbers in the same order, and nothing tells them apart (:func:`_says_more`): what the earlier marking left out of the answer has no
    case.  A doubt is no carry."""
    def told(rows: Sequence[Mapping[str, Any]], held: Mapping[str, Any]) -> dict[tuple[Any, ...], tuple[str, str]]:
        texts = {row["source_requirement_id"]: str(row["text"]) for row in rows}
        places = {row["source_requirement_id"]: tuple((block["path"], block["digest"]) for block in row["blocks"]) for row in held["requirements"]}
        stood = Counter(place for found in places.values() for place in set(found))
        worded = [row["source_requirement_id"] for row in held["requirements"] if not row["verbatim"] and row["source_requirement_id"] in texts]
        return {places[item]: (item, texts[item]) for item in worded if len({is_answers_file(path) for path, _digest in places[item]}) == 2 and all(stood[place] == 1 for place in places[item])}

    def numbers(text: str) -> list[str]:  # in their order: «5 попыток за 10 минут» is not «10 попыток за 5 минут»
        return re.findall(r"\d+", _A_MARK.sub("", text))

    theirs, mine = told(source, source_blocks), told(requirements, blocks)
    return {old: mine[places][0] for places, (old, text) in theirs.items() if places in mine and numbers(text) == numbers(mine[places][1]) and not _says_more(text, mine[places][1])}


_DENIALS = frozenset({"не", "нет", "ни", "без", "no", "not"})
_WORD = re.compile(r"[^\W\d_]+")
_SIGNS = re.compile(r"!=|<>|[<>≤≥≠]=?|=|[%‰±≈~+×÷]|(?<![\w)])[-−](?=\d)")  # what a record says besides its words and numbers: a comparison, an operator, a percent, a minus («HTTP-404» and «1-5» have none)


def _same_word(one: str, other: str) -> bool:
    """Whether two words are one word whatever its ending: they begin alike for all but three letters of the shorter, four at least («отменить» is not «отметить»); a shorter one whole («до» and «от», «мин» and «сек»)."""
    short = min(len(one), len(other))
    return one == other or short >= 4 and one[:max(4, short - 3)] == other[:max(4, short - 3)]


def _says_more(before: str, now: str) -> bool:
    """Whether the record *now* may say another thing than *before*, two wordings of one answer: a word the earlier has not, or has fewer times (:func:`_same_word`), another count of denials,
    other operators, comparisons, percents or minuses (``_SIGNS``), or the very same words in another order («администратор видит всё, пользователь своё»)."""
    bare = [_A_MARK.sub("", text) for text in (before, now)]
    was, new = (_WORD.findall(text.casefold()) for text in bare)
    left = list(was)
    for word in sorted(new, key=lambda word: word not in was):  # the words found whole take theirs first
        found = word if word in left else next((other for other in left if _same_word(word, other)), None)
        if found is None:
            return True
        left.remove(found)
    was4, new4 = ([word[:4] for word in words] for words in (was, new))
    return (sum(word in _DENIALS for word in was) != sum(word in _DENIALS for word in new) or _SIGNS.findall(bare[0]) != _SIGNS.findall(bare[1])
            or was4 != new4 and Counter(was4) == Counter(new4))


def _found_again(source: Sequence[Mapping[str, Any]], requirements: Sequence[Mapping[str, Any]], views: Views | None = None, answered: Mapping[str, str] | None = None) -> dict[str, str]:
    """``{id in the source → id in the new run}`` of the requirements whose print stands exactly once on both sides, and of those told by their places (*answered*, :func:`answered_again`)."""
    theirs, mine = views or (None, None)
    old = {row["source_requirement_id"]: requirement_print(row, theirs) for row in source}
    new = {row["source_requirement_id"]: requirement_print(row, mine) for row in requirements}
    seen, named = Counter(old.values()), Counter(new.values())
    once = {mark: item for item, mark in new.items() if named[mark] == 1}
    return {item: once[mark] for item, mark in old.items() if seen[mark] == 1 and mark in once} | dict(answered or {})


def _names(canon: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``({source requirement → the source requirements its texts name}, {case → those the case names})`` — what a carry takes along that a new run would read as
    another requirement: the canonical requirements of the requirement, the questions and the diagnostics of *answers* (the fragments of the source) about it,
    and the cases checking it (carried word for word)."""
    ids = _naming([row["source_requirement_id"] for row in canon["source_requirements"]])
    canonical = {row["requirement_id"]: row for row in canon.get("requirements", ())}
    mapped = {row["source_requirement_id"]: set(row["canonical_requirement_ids"]) for row in canon["source_to_canonical_mappings"]}
    named: dict[str, set[str]] = {}
    for item, own in mapped.items():
        texts = [text for name in own if name in canonical for text in (canonical[name]["text"], *map(_after_path, canonical[name]["provenance"]))]
        checking = {case["case_id"] for case in canon["test_cases"] if own.intersection(case["requirement_ids"])}
        for part in answers:
            if item in part["owned_source_requirement_ids"]:
                texts += [row["question"] for row in part.get("analyst_questions", ()) if own.intersection(row["requirement_ids"])]
                texts += [f"{row['code']} {row['message']}" for row in _diagnostics(part, {item, *own, *checking})]
        named[item] = set(re.findall(ids, "\n".join(texts)))
    return named, {case["case_id"]: set(re.findall(ids, "\n".join(leaves(case)))) for case in canon["test_cases"]}


_SPAN = re.compile(r"(\d+)(?:\s*-\s*(\d+))?")  # «47», «47-52» (a list is several of them)


def _provenance_marks(value: Any) -> list[str]:
    """The marks of ``provenance`` and ``type_provenance`` anywhere inside *value*: the places of the documents a step, a type, a schema or a blocker rests on."""
    if isinstance(value, Mapping):
        return [*(str(mark) for key in ("provenance", "type_provenance") for mark in (value.get(key) if isinstance(value.get(key), list) else ())),
                *(mark for item in value.values() for mark in _provenance_marks(item))]
    if isinstance(value, list):
        return [mark for item in value for mark in _provenance_marks(item)]
    return []


def _lean_places(source: Mapping[str, Any], views: Mapping[str, str] | None = None) -> Callable[[Iterable[Any]], set[str]]:
    """The function that reads marks: the source requirements whose block holds a line one of the marks cites.  A line goes to the nearest requirement of its
    document at or above it; a range goes to the owner of its first line and every requirement that starts inside it (intervals, never the lines one by one).
    The places are looked for by the paths of the documents of the requirements (as ``mark_place`` reads them), not by a list of suffixes.  *views*: the views of the sections
    the run of *source* took — a cite of a view is the cite of its file, in the requirements and in the marks (a step cites the file the generator was given, a requirement
    the view the marker read)."""
    starts: dict[str, list[tuple[int, str]]] = {}
    for row in source["source_requirements"]:
        for path, line in (mark_place(mark, views) for mark in row["provenance"]):
            if line is not None:
                starts.setdefault(path, []).append((line, row["source_requirement_id"]))
    for path in starts:
        starts[path].sort()
    if not starts:
        return lambda _marks: set()
    aliases = {f"doc-sections/{name}": path for name, path in (views or {}).items() if path in starts}  # the view stands after the folders of the run in a mark: its tail is the key
    paths = re.compile(r"(?<![\w.-])(?:\./)?(" + "|".join(re.escape(path) for path in sorted((*starts, *aliases), key=len, reverse=True)) + r"):\s*(\d[\d,\-\s]*)", re.IGNORECASE)
    named = {name.casefold(): path for name, path in {**{path: path for path in starts}, **aliases}.items()}

    def owners(path: str, low: int, high: int) -> set[str]:
        rows = starts[path]
        before = [item for at, item in rows if at <= low]
        return {*before[-1:], *(item for at, item in rows if low < at <= high)}

    def places(marks: Iterable[Any]) -> set[str]:
        found: set[str] = set()
        for mark in marks:
            for place in paths.finditer(str(mark).replace("\\", "/").replace("–", "-")):
                for span in _SPAN.finditer(place.group(2)):
                    low = int(span.group(1))
                    found |= owners(named[place.group(1).casefold()], low, int(span.group(2) or low))
        return found

    return places


_VERBS = frozenset(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"))


def _segments(path: str) -> tuple[str, ...]:
    """The segments of a path, a parameter (``:x``, ``{x}``, ``<x>``) as one mark: the line of a document and a step bracket it each in its way; a query is no part of it."""
    return tuple("*" if part[:1] in (":", "{", "<") else part for part in path.split("?")[0].split("/") if part)


def _named_requests(text: str) -> set[tuple[str, tuple[str, ...]]]:
    """The requests a text names: an HTTP verb and, right after it, a word that begins with «/» — read by words, no pattern over the text of a document; the bars of a table stand between
    words, they are none."""
    words = [word for part in text.replace("|", " ").split() if (word := part.strip("`*_()[],;\"'«»"))]
    return {(verb, _segments(path.rstrip(".:;,"))) for verb, path in zip(words, words[1:]) if verb in _VERBS and path.startswith("/")}


def _words(text: str) -> frozenset[str]:
    """The words of a text, by letters and digits: «204» of «возвращает 204, без тела»."""
    return frozenset("".join(char if char.isalnum() else " " for char in text.casefold()).split())


def _step_values(step: Mapping[str, Any]) -> list[frozenset[str]]:
    """What a direct request checks and sends, as sets of words: the whole number or the string an ``equals`` or a ``length_equals`` assertion expects (a status is one), the key of
    the query and the last name of the pointer of the body the step sends."""
    found: list[Any] = []
    for expectation in step.get("expectations") or ():
        for assertion in expectation.get("assertions") or ():
            expected = assertion.get("expected") or {}
            if assertion.get("operator") in ("equals", "length_equals") and expected.get("kind") == "literal":
                found.append(expected.get("value"))
    for item in step.get("inputs") or ():
        target = item.get("target") or {}
        found.append(target.get("name") if target.get("location") == "query" else str(target.get("pointer") or "").rsplit("/", 1)[-1] if target.get("location") == "body" else None)
    return [words for value in found if (isinstance(value, str) or type(value) is int) and (words := _words(str(value)))]


def _direct_requests(source: Mapping[str, Any], new_texts: Mapping[str, str]) -> tuple[set[str], dict[str, set[str]], dict[str, list[str]]]:
    """``(the cases that check or send what a changed line stopped naming, {request «METHOD path» → the changed requirements whose lines name it}, {request → the cases that send it})``
    over the steps of *source* that are direct requests: marks of places say nothing of a status, so a step rests on a line where the line names its method and its path.  *new_texts*
    — the new text of each changed requirement that something stands in place of (a removed one has none: no rule for it)."""
    old = {row["source_requirement_id"]: row["text"] for row in source["source_requirements"] if row["source_requirement_id"] in new_texts}
    named = {item: _named_requests(text) for item, text in old.items()}
    stale: set[str] = set()
    rests: dict[str, set[str]] = {}
    sent: dict[str, list[str]] = {}
    for case in source["test_cases"]:
        for step in case.get("steps") or ():
            operation = step.get("operation") or {}
            if operation.get("kind") != "http":
                continue
            name, call = f"{operation['method']} {operation['path']}", (operation["method"], _segments(operation["path"]))
            if case["case_id"] not in sent.setdefault(name, []):
                sent[name].append(case["case_id"])
            for item in (item for item, calls in named.items() if call in calls):
                rests.setdefault(name, set()).add(item)
                if _vanished(step, old[item], new_texts[item]):
                    stale.add(case["case_id"])
    return stale, rests, sent


def _vanished(step: Mapping[str, Any], old: str, new: str) -> bool:
    """Whether the step checks or sends a value the *old* text of a line named and the *new* one does not."""
    before, after = _words(old), _words(new)
    return any(value <= before and not value <= after for value in _step_values(step))


def _stale_operations(source: Mapping[str, Any], operations: Mapping[str, set[str] | None], new_texts: Mapping[str, str]) -> set[str]:
    """The cases with a step that calls an operation of the project (a capability) whose description cites a place on a changed line — the places of ``operations``, none where they
    are in doubt — and expects a value that line no longer names (``_vanished``): what the operation gives is the line's to say, as the status of a request is.  *new_texts*: as
    for ``_direct_requests``."""
    old = {row["source_requirement_id"]: row["text"] for row in source["source_requirements"] if row["source_requirement_id"] in new_texts}
    return {case["case_id"] for case in source["test_cases"] for step in (*case.get("setup", ()), *case.get("steps", ()))
            if (name := (step.get("operation") or {}).get("capability_id")) and any(_vanished(step, old[item], new_texts[item]) for item in (operations.get(name) or set()) & set(old))}


_Held = tuple[set[str] | None, bool]  # what the receipt recorded a case or an operation rests on (None: nothing is known), and whether it is the one the receipt carried


def _carried_leaning(source: Mapping[str, Any], earlier: Mapping[str, Any] | None) -> tuple[dict[str, _Held], dict[str, _Held], dict[str, set[str]]]:
    """``({case id → _Held}, {operation id → _Held}, {canonical requirement id → the source requirements it rests on})`` of what the source carried itself — found by its
    id in the receipt *earlier*.  The marks of such a case name lines of the document of the run it was written in, not of the source: what it rests on is what the receipt
    recorded in the numbers of the source (``leaning``).  A case under the same id with other bytes (a letter mended by the reviewer) is not the one the receipt carried: its
    record and its marks are read together (``_leaned_on``).  A canonical requirement a carry placed cites the lines of its requirement: where it rested on another, the receipt says."""
    if earlier is None:
        return {}, {}, {}
    said = earlier.get("leaning") or {}
    cases = {row["case_id"]: row["digest"] for batch in earlier["batches"] for row in batch["cases"]}
    operations = {row["capability_id"]: row["digest"] for batch in earlier["batches"] for row in batch["operations"]}
    return ({case["case_id"]: (set(said["cases"][case["case_id"]]) if case["case_id"] in said.get("cases", {}) else None, case_digest(case) == cases[case["case_id"]])
             for case in source["test_cases"] if case["case_id"] in cases},
            {row["capability_id"]: (set(said["operations"][row["capability_id"]]) if row["capability_id"] in said.get("operations", {}) else None,
                                    json_digest(row) == operations[row["capability_id"]])
             for row in source.get("operation_capabilities", ()) if row["capability_id"] in operations},
            {name: set(ids) for name, ids in (said.get("requirements") or {}).items()})


def _leaned_on(source: Mapping[str, Any], earlier: Mapping[str, Any] | None = None, views: Mapping[str, str] | None = None) -> tuple[dict[str, set[str] | None], dict[str, set[str] | None], dict[str, set[str]]]:
    """``({operation id → the source requirements whose block holds a line its description cites}, {case id → those whose block holds a line its types,
    schemas, blockers or steps cite, or the canonical requirements it checks}, {canonical requirement id → those whose block holds a line it cites})``.  The first a reviewer
    is told of, the other two keep a case or a requirement out: a check or a datum written from a line that has changed is old, so is a requirement written from it, an
    operation is a description a reviewer reads again.  Of what the source carried itself, what its receipt *earlier* recorded (None: nothing is known of it); where the same
    id stands with other bytes, the record and the marks together."""
    places = _lean_places(source, views)
    held_cases, held_operations, held_creqs = _carried_leaning(source, earlier)
    canonical = {row["requirement_id"]: row for row in source.get("requirements", ())}

    def read(held: _Held | None, marks: Callable[[], set[str]]) -> set[str] | None:
        if held is None:
            return marks()  # the source wrote it: its marks are lines of its own document
        record, exact = held
        return record if exact else marks() | (record or set())

    creqs = {name: places(row.get("provenance", ())) | held_creqs.get(name, set()) for name, row in canonical.items()}
    operations = {row["capability_id"]: read(held_operations.get(row["capability_id"]), lambda row=row: places(row.get("provenance", ())))
                  for row in source.get("operation_capabilities", ())}
    cases = {case["case_id"]: read(held_cases.get(case["case_id"]),
                                   lambda case=case: places([*_provenance_marks([*case.get("setup", ()), *case.get("steps", ())]),
                                                             *(mark for name in case["requirement_ids"] for mark in canonical.get(name, {}).get("provenance", ()))])
                                   | set().union(*(held_creqs.get(name, set()) for name in case["requirement_ids"])))
             for case in source["test_cases"]}
    return operations, cases, creqs


def leaning_whole(source: Mapping[str, Any], earlier: Mapping[str, Any] | None = None, views: Mapping[str, str] | None = None) -> dict[str, Any]:
    """``leaning`` of the receipt of a run that takes *source* whole under the same numbers of the requirements (a complement): without it the next repeat knows of no carried case
    what it rests on, carries none of them and takes an older set in silence."""
    operations, cases, creqs = _leaned_on(source, earlier, views)
    resting = {name: sorted(lean) for name, lean in creqs.items() if lean}
    return {"cases": {name: sorted(lean) for name, lean in cases.items() if lean is not None}, "operations": {name: sorted(lean) for name, lean in operations.items() if lean is not None},
            **({"requirements": resting} if resting else {})}


def _refused_now(cases: Mapping[str, Mapping[str, Any]]) -> set[str]:
    """The cases of an accepted set that this version refuses where it answers a batch by code: the two checks of a new answer. A case taken by an earlier release may fail them;
    pasted into such a batch it would stop the run, so it is not carried."""
    held = [case for case in cases.values() if "management" in case]  # a case whole, as an accepted document holds it
    written = {case["case_id"] for case in held}
    return {held[int(path.split("/")[2])]["case_id"] for check in (unheld_root_literals, shown_setup_handles) for path, _message in check(held, written)}


def case_verdict(source: Mapping[str, Any], matched: Mapping[str, str], changed: Collection[str], answers: Sequence[Mapping[str, Any]] = (),
                 earlier: Mapping[str, Any] | None = None, removed: Collection[str] = (), new_texts: Mapping[str, str] | None = None,
                 views: Mapping[str, str] | None = None, waits: bool = True, rechecked: bool = True) -> dict[str, Any]:
    """Which cases and which source requirements of *source*, an accepted canonical document, are carried into a run that found *matched* again (id in the source →
    id in the new run) and holds *changed* — the requirements not found exactly once or not the same — changed.  A case goes when every requirement it
    checks goes, no check of it rests on a line a changed requirement owns (an operation does not count: ``operations``), no text of it names a requirement the
    carry leaves out or renumbers, and all the cases of its group of parameters go.  A requirement goes when it is not changed, no canonical requirement it maps to
    cites a line of a changed requirement or maps to one (its text goes with it, and a case is asked for it), each canonical requirement it maps to was checked by a case of
    the source or left without one for a question to the analyst (*waits* off: not enough, as before v1.0), some case of it goes, and no text taken along for it names a requirement of its group that does not go (what it lost of its cases — a kind, a canonical
    requirement none of whose cases goes — is ``needs``).  Both are asked until nothing moves: ``{requirements, cases, why, operations, leaning, needs, fewer, had, through,
    creq_leaning}`` — the sets that go, ``why`` the code of every case that does not (``CASE_REQ_REMOVED``: every requirement of it that does not go is one of *removed* — the
    generator has nothing to write for it), ``operations`` the operations of the carried cases whose description rests on a changed line, ``leaning`` the changed lines a case
    rests on, ``needs`` ``{requirement: {kinds, creq}}`` what a requirement that goes lost: the kinds of case it had and the canonical requirements none of whose cases goes — the
    generator is told, the requirement is not written anew —, ``fewer`` the requirements that go with fewer cases than they had, ``had`` how many every requirement had,
    ``through`` the requirements whose lost through case linked them with which, ``creq_leaning`` the requirements each canonical requirement rests on.
    *new_texts* — the new text of the changed requirements that something stands in place of: a direct request that a changed line names (``_direct_requests``), or a call of an
    operation whose description cites a place on it (``_stale_operations``), that checks or sends what the new text does not name is ``CASE_STALE_CHECK``; the others are told to the
    reviewer, as the operations are.  *views*: the views of the sections the run of *source* took (``_lean_places``)."""
    cases = {case["case_id"]: case for case in source["test_cases"]}
    touched = set(changed)
    refused = _refused_now(cases) if rechecked else set()
    mapped = {row["source_requirement_id"]: list(row["canonical_requirement_ids"]) for row in source["source_to_canonical_mappings"]}
    order = [row["source_requirement_id"] for row in source["source_requirements"]]
    owners: dict[str, list[str]] = {}
    for item, names in mapped.items():
        for name in names:
            owners.setdefault(name, []).append(item)
    checked = {name for case in cases.values() for name in case["requirement_ids"]}
    asked = set(source.get(WITHOUT_CASE) or ()) - checked if waits else set()  # asked about in the accepted set: no case is due, and the question goes along (``cut_fragment``)
    of_case = {case_id: {item for name in case["requirement_ids"] for item in owners[name]} for case_id, case in cases.items()}
    of_item = {item: [case_id for case_id in cases if item in of_case[case_id]] for item in order}
    group_of = {item: set(sources) for sources, _cases in tied_groups(source) for item in sources}
    def kinds_of(case_id: str) -> frozenset[str]:
        return _kinds(cases[case_id]) | (frozenset({THROUGH}) if len(of_case[case_id]) > 1 else frozenset())

    kinds = {item: frozenset().union(*(kinds_of(case_id) for case_id in of_item[item])) for item in order}
    operations, leaning, creq_leaning = _leaned_on(source, earlier, views)
    stale_check, rests, sent = _direct_requests(source, new_texts or {})
    stale_check |= _stale_operations(source, operations, new_texts or {})
    named_by_item, named_by_case = _names(source, answers)
    out = {item: "CASE_REQ_CHANGED" for item in order if item in touched}  # a requirement that does not go, and the code of why
    out |= {item: "CASE_NO_COVER" for item in order if item not in out and not (mapped.get(item) and (checked | asked).issuperset(mapped[item]))}  # a successor by subtraction, or one that maps nowhere
    stale = {name for name, lean in creq_leaning.items() if lean & touched}  # a canonical requirement written from a line a changed requirement owns: its text is old
    out |= {item: "CASE_STALE_LINE" for item in order if item not in out and any(name in stale or touched.intersection(owners[name]) for name in mapped.get(item, ()))}
    why = {case_id: "CASE_REQ_CHANGED" if of_case[case_id] & touched else "CASE_LINES_UNKNOWN" if leaning[case_id] is None else "CASE_STALE_LINE" if leaning[case_id] & touched else "CASE_STALE_CHECK"
           for case_id in cases if of_case[case_id] & touched or leaning[case_id] is None or leaning[case_id] & touched or case_id in stale_check}
    anew = {item for case_id in refused for item in of_case[case_id] if item not in out}  # written anew with all their cases
    out |= dict.fromkeys(anew, "CASE_NEW_CHECKS")
    why |= {case_id: "CASE_NEW_CHECKS" for case_id in refused if case_id not in why}
    variants: dict[str, list[str]] = {}
    for case_id, case in cases.items():
        if "param_group" in case:
            variants.setdefault(case["param_group"], []).append(case_id)
    alive, live, moved = set(order) - out.keys(), set(cases) - why.keys(), True
    while moved:
        moved = False
        stay = {item for item in alive if matched.get(item) == item}
        for case_id in [case_id for case_id in cases if case_id in live]:
            gone = next((item for item in sorted(of_case[case_id]) if item not in alive), None)
            code = out.get(gone, "CASE_REQ_CHANGED") if gone is not None else None if named_by_case[case_id] <= stay else "CASE_NAMED_ID"
            if code:
                why[case_id], moved = code, True
                live.discard(case_id)
        for ids in variants.values():
            if any(case_id not in live for case_id in ids):
                for case_id in [case_id for case_id in ids if case_id in live]:
                    why[case_id], moved = "CASE_VARIANT", True
                    live.discard(case_id)
        for item in [item for item in order if item in alive]:
            code = ("CASE_NAMED_ID" if not named_by_item.get(item, set()) <= alive & group_of[item]
                    else "CASE_NO_COVER" if not any(case_id in live for case_id in of_item[item]) else None)  # one that keeps no case has nothing to paste: it is written anew
            if code:
                out[item], moved = code, True
                alive.discard(item)
    covered = {name for case_id in live for name in cases[case_id]["requirement_ids"]}
    fewer: dict[str, int] = {}  # a requirement that goes with fewer cases than it had, and how many it had
    needs: dict[str, dict[str, list[str]]] = {}  # what a requirement that goes lost: step 1 wrote it anew; now the generator is told (the missing kinds, the canonical requirements without a case)
    for item in order:
        if item in alive:
            now = frozenset().union(*(kinds_of(case_id) for case_id in of_item[item] if case_id in live))
            lost = {"kinds": sorted(kinds[item] - now), "creq": sorted(name for name in mapped[item] if name not in covered and name not in asked)}
            if lost["kinds"] or lost["creq"]:
                needs[item] = lost
            if sum(1 for case_id in of_item[item] if case_id in live) < len(of_item[item]):
                fewer[item] = len(of_item[item])  # how many it had: the answer is counted against it (``fewer_cases``)
    gone = set(removed)
    for case_id in why:  # a case none of whose requirements that stay is left: nothing for a generator to write
        out_of = of_case[case_id] - alive
        if out_of and out_of <= gone:
            why[case_id] = "CASE_REQ_REMOVED"
    through = {item: sorted({other for case_id in of_item[item] if case_id not in live and len(of_case[case_id]) > 1 for other in of_case[case_id] - {item}})
               for item, lost in needs.items() if THROUGH in lost["kinds"]}  # the requirements a lost through case linked it with
    calls = {case_id: _called([cases[case_id]]) for case_id in cases if case_id in live}
    to_check = {name: callers for name, lean in sorted(operations.items())
                if (lean is None or lean & touched) and (callers := [case_id for case_id in cases if name in calls.get(case_id, ())])}  # None: in doubt, the reviewer reads it
    to_check |= {name: callers for name in sorted(rests) if (callers := [case_id for case_id in sent[name] if case_id in live])}  # a request the line names: told, as an operation is
    return {"requirements": alive, "cases": live, "why": why, "operations": to_check, "leaning": leaning, "op_leaning": {**operations, **rests}, "needs": needs, "fewer": fewer,
            "had": {item: len(of_item[item]) for item in order if of_item[item]}, "through": through, "creq_leaning": creq_leaning, "refused": anew}


def stood_in_place(order: Sequence[str], new_order: Sequence[str], matched: Mapping[str, str], changed: Collection[str]) -> tuple[dict[str, list[str]], list[list[str]]]:
    """``({a requirement of the source that changed → the requirements of the new run that stand where it stood}, the groups of requirements of which some are gone)``: the one
    the run found again but not the same, else those no requirement of the source matches between the places of its nearest neighbours that stay (none where it was removed).
    Between two neighbours that stay: as many old requirements as new ones — they stand in place of each other, in order; more old ones than new — one or more are gone and
    which is not told (the group, with the old ones in order; each of them is credited with all the new ones, as before, but none is counted against them: ``had`` of two would
    be summed on one); more new ones than old — as it always was, none is counted."""
    taken = set(matched.values())
    place = {item: at for at, item in enumerate(new_order)}
    stay = [item for item in order if item in matched and item not in changed]
    found: dict[str, list[str]] = {}
    between: dict[tuple[int, int], list[str]] = {}
    for at, item in enumerate(order):
        if item in matched:
            found[item] = [matched[item]]
            continue
        before = next((matched[other] for other in reversed(order[:at]) if other in stay), None)
        after = next((matched[other] for other in order[at + 1:] if other in stay), None)
        low, high = place[before] if before in place else -1, place[after] if after in place else len(new_order)
        found[item] = [new for new in new_order[low + 1:high] if new not in taken]
        between.setdefault((low, high), []).append(item)
    unsure: list[list[str]] = []
    for olds in between.values():
        news = found[olds[0]]
        if len(olds) == len(news):
            found.update({old: [new] for old, new in zip(olds, news)})
        elif news and len(olds) > len(news):
            unsure.append(olds)
    return found, unsure


def carry_plan(source: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]],
               same: Callable[[str, str], bool] = lambda _old, _new: True, answers: Sequence[Mapping[str, Any]] = (),
               earlier: Mapping[str, Any] | None = None, views: Views | None = None, orders: tuple[Sequence[str], Sequence[str]] | None = None,
               outside: Collection[str] = (), answered: Mapping[str, str] | None = None, waits: bool = True, rechecked: bool = True) -> dict[str, Any]:
    """Which cases of *source* — an accepted canonical document — are carried into a run whose marker names *requirements*, its source requirements (``case_verdict``):

    ``carried``  — ``{requirements: {id in the source → id in the new run}, case_ids}`` of each group the cases tie, of the requirements that go and the cases
                   that go with them; a requirement goes only if it is found again by its print, exactly once on both sides, or by its places (*answered*), and holds *same* (id in the source,
                   id in the new run), and no text taken along names a requirement wrong (``_names``, which reads *answers*, the fragments of the source);
    ``left``     — ``{source_requirement_ids, case_ids, gone}`` of what of each group does not go: ``gone`` are its requirements the new run does not name any
                   more (removed or changed), ``reason`` where a check of a case rests on a line of a changed requirement;
    ``items``    — a row ``{case_id, taken, code}`` of every case of the source, ``code`` (of ``REASONS``) the reason of a case that does not go;
    ``cases``    — ``{total, kept}``: the cases of the source and those that go;
    ``operations_to_check`` — ``{operation id → carried case ids}`` of the operations whose description rests on a line a change touched: the reviewer is told;
    ``needs``    — ``{id in the new run: {kinds, creq}}`` of the requirements that go with less than they had (the generator is told what to add);
    ``fewer``    — ``{id in the new run: how many cases it had}`` of the requirements that go with fewer cases than they had and of those written again in place of one that
                   had cases (the answer is counted against it);
    ``through_with`` — ``{id in the new run: the ids of the new run that stand where the requirements its lost through case linked it with stood}``: a through case is asked
                   for only where one of them is in the batch;
    ``changed``  — the requirements of the new run that are not what they were (edited, new), ``removed`` — ``{id, text}`` of those of the source no requirement of the new run
                   stands in place of: what the reviewer is told apart; ``removed_among`` — ``{count, of: [{id, text}]}`` where, between two requirements that stay, there are
                   more old ones than new ones: not fewer than ``count`` of ``of`` are gone, which of them the package cannot tell (no count is made against the new ones);
    ``outside``  — ``{id, text}`` of those the document still holds and the new run leaves out of its scope (*outside*, :func:`_left_outside`): nothing is written for them, and they are not removed;
    ``operation_requirements`` — ``{operation id → the requirements of the new run whose lines the operation rested on}`` of the operations to check;
    ``waiting``  — the requirements of the new run that stand and had a part left without a case for a question to the analyst (*waits*, :func:`case_verdict`);
    ``leaning``  — ``{cases, operations, requirements}``: the requirements of the new run each carried case, operation and canonical requirement rests on (the next repeat
                   reads it, not the marks);
    ``affected`` — the requirements of the new run the generator writes, in their order;
    ``share``    — their share of the requirements of the new run; over :data:`MOST_AFFECTED` of them and of the cases of the source left, nothing is carried and every
                   requirement is affected.  *earlier* — the receipt ``carried-cases`` of the source, if it carried (``_carried_leaning``)."""
    theirs, mine = views or (None, None)
    old = {row["source_requirement_id"]: requirement_print(row, theirs) for row in source["source_requirements"]}
    named = {requirement_print(row, mine) for row in requirements}
    matched = _found_again(source["source_requirements"], requirements, views, answered)
    changed = {item for item in old if item not in matched or not same(item, matched[item])}
    new = [row["source_requirement_id"] for row in requirements]
    stood, stands = orders or ([row["source_requirement_id"] for row in source["source_requirements"]], new)
    outside = changed.intersection(outside)
    replaced, unsure = stood_in_place([item for item in stood if item not in outside], stands, matched, changed)
    removed = {item for item in changed if item not in outside and not replaced.get(item)}  # nothing of the new run stands where it stood
    text = {row["source_requirement_id"]: row["text"] for row in requirements}
    new_texts = {item: "\n".join(text[new_id] for new_id in replaced[item] if new_id in text) for item in changed if replaced.get(item)}  # what stands in place of a changed line
    verdict = case_verdict(source, matched, changed, answers, earlier, removed | outside, new_texts, theirs, waits, rechecked)
    without = set(source.get(WITHOUT_CASE) or ()) if waits else set()
    waiting = sorted(matched[row["source_requirement_id"]] for row in source["source_to_canonical_mappings"]
                     if row["source_requirement_id"] not in changed and without.intersection(row["canonical_requirement_ids"]))
    if outside:  # nothing is written for a case of them either, and the reason is not that its requirement is gone
        owners = _owners(source)
        for case in source["test_cases"]:
            if verdict["why"].get(case["case_id"]) == "CASE_REQ_REMOVED" and not _requirements_of(case, owners) & removed:
                verdict["why"][case["case_id"]] = "CASE_REQ_OUTSIDE"
    alive, live = verdict["requirements"], verdict["cases"]
    carried: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    for sources, cases in tied_groups(source):
        if any(item in alive for item in sources):
            carried.append({"requirements": {item: matched[item] for item in sources if item in alive}, "case_ids": [case_id for case_id in cases if case_id in live]})
        rest, rest_cases = [item for item in sources if item not in alive], [case_id for case_id in cases if case_id not in live]
        if rest or rest_cases:
            stale = sorted(changed & set().union(*(verdict["leaning"][case_id] or set() for case_id in rest_cases)))  # a case rests on a line of a changed requirement: its text is old
            left.append({"source_requirement_ids": rest, "case_ids": rest_cases, "gone": [item for item in rest if old[item] not in named and item not in matched],
                         **({"reason": "кейс опирается на строку изменённого требования: " + ", ".join(stale)} if stale else {})})
    taken = {item for group in carried for item in group["requirements"].values()}
    affected = [item for item in new if item not in taken]
    share = len(affected) / len(new) if new else 1.0
    total, kept = len(source["test_cases"]), len(live)
    items = [{"case_id": row["case_id"], "taken": row["case_id"] in live, "code": verdict["why"].get(row["case_id"])} for row in source["test_cases"]]
    operations = verdict["operations"]
    needs = {matched[item]: lost for item, lost in verdict["needs"].items()}
    fewer = {matched[item]: was for item, was in verdict["fewer"].items()}
    unsettled = {item for group in unsure for item in group}  # one of them is gone, and which is not known: the cases they had are no count of the new one
    for item, had in verdict["had"].items():  # a requirement written again counts what the one it stands in place of had: where one stands in place of it
        if item not in alive and len(replaced.get(item, ())) == 1 and item not in unsettled:
            fewer[replaced[item][0]] = fewer.get(replaced[item][0], 0) + had
    new_checks = sorted(matched[item] for item in verdict["refused"] if item in matched)
    through_with = {matched[item]: sorted({new_id for other in others for new_id in replaced.get(other, ())}) for item, others in verdict["through"].items()}
    unchanged = {matched[item] for item in matched if item not in changed}
    for_operation = {name: sorted({new_id for item in (verdict["op_leaning"][name] or set()) & changed for new_id in replaced.get(item, ())}) for name in operations}
    canon_of = {row["source_requirement_id"]: row["canonical_requirement_ids"] for row in source["source_to_canonical_mappings"]}
    resting = {name for item in alive for name in canon_of.get(item, ())}
    leaning = {"cases": {row["case_id"]: sorted(matched[item] for item in verdict["leaning"][row["case_id"]]) for row in source["test_cases"] if row["case_id"] in live},
               "operations": {name: sorted(matched[item] for item in lean) for name, lean in verdict["op_leaning"].items() if lean is not None and not lean & changed}}
    by_requirement = {name: sorted(matched[item] for item in lean if item in matched) for name, lean in verdict["creq_leaning"].items() if name in resting and lean}
    if by_requirement:
        leaning["requirements"] = by_requirement
    now = [item for item in new if item not in unchanged]
    texts = {row["source_requirement_id"]: row["text"] for row in source["source_requirements"]}
    gone = [{"id": item, "text": _head(texts[item])} for item in old if item in removed]
    aside = [{"id": item, "text": _head(texts[item])} for item in old if item in outside]
    among = [{"count": len(group) - len(replaced[group[0]]), "of": [{"id": item, "text": _head(texts[item])} for item in group]} for group in unsure]
    if share > MOST_AFFECTED and ((total - kept) / total if total else 1.0) > MOST_AFFECTED:
        carried, affected, operations, needs, fewer, for_operation, leaning, through_with = [], new, {}, {}, {}, {}, {"cases": {}, "operations": {}}, {}
    return {"carried": carried, "left": left, "affected": affected, "share": round(share, 3), "cases": {"total": total, "kept": kept}, "items": items,
            "operations_to_check": operations, "operation_requirements": for_operation, "needs": needs, "fewer": fewer, "leaning": leaning,
            "through_with": through_with, "changed": now, "removed": gone, **({"removed_among": among} if among else {}), **({"outside": aside} if aside else {}), **({"waiting": waiting} if waiting else {}), **({"new_checks": new_checks} if new_checks else {})}


_SECTION_CHANGED = "изменились строки вне требований"
_SECTION_MOVED = "строки, которые были вне требований, стали требованиями"
_MOVED_TRIED = 10  # the new requirements of one section whose lines are tried as moved out of the rest, every set of them
_MOVED_SETS = 4000  # and of a whole document, whatever the number of its sections: a command answers in a second, a proof not found by then writes the cases anew

Pages = Callable[[], tuple[Sequence[Mapping[str, Any]], Mapping[str, bytes], Mapping[str, str] | None] | None]  # ``run_pages``: what proves that lines only moved
Anew = tuple[set[str], list[dict[str, str]]]  # the requirements of the new run to write again, and ``{section, why}`` for the report


def _moved_into(rest: str, page: tuple[list[str], list[tuple[int, str]]], digests: Collection[str], within: Sequence[str] | None = None) -> Anew | None:
    """What the print *rest* of the source run proves of the lines outside every block now, or None where no section proves it: they and lines that are the blocks of requirements of one section
    now — lines that stood outside the requirements and are requirements, nothing else: that section is written again —, or, of a whole document, they without the lines of a section every
    requirement of which is new — a section added with requirements of its own: nothing is written again.  *page*: the lines of the document of the new run
    and ``(line, id)`` of what its requirements cite; *digests*: the blocks of the source run, which were requirements then.  *within*: *rest* is that of the lines of the section under it alone,
    not of the document."""
    lines, cited = page
    levels = {at: level for at, level, _title in headings("\n".join(lines))}
    spans = _spans(lines, {line for line, _item in cited}, levels)
    blocks = _divided(lines, spans.keys())[0]
    inside = {at for span in spans.values() for at in span}
    sections = _sections(lines)
    own_lines = _own_lines(lines, {line for line, _item in cited})

    def proves(numbers: Collection[int]) -> bool:
        return rest in (json_digest(_lines_at(lines, sorted(numbers))), json_digest(_lines_at(lines, sorted(set(numbers) - own_lines))))

    tried = 0
    for chain, title, span in sorted(sections, key=lambda row: sum(len(other[2]) for other in sections if _below(row[0], other[0]))):  # the smallest section that proves it
        if within is not None and chain != list(within):
            continue
        holds = {at for other, _title, part in sections if _below(chain, other) for at in part}
        own = set(span) if within is not None else holds  # the lines the rest of the source is compared over
        new = [line for line in spans if line in own and blocks[line] not in digests]
        if not new:
            continue
        outside = {at for at in (own if within is not None else range(1, len(lines) + 1)) if at not in inside}
        if within is None and chain and len(new) == sum(line in holds for line in spans) and proves(outside - holds):
            return set(), []
        if len(new) > _MOVED_TRIED:
            continue
        sets = itertools.chain.from_iterable(itertools.combinations(new, size) for size in (len(new), *range(1, len(new))))  # all of them first: a section read as requirements for the first time
        for picked in itertools.islice(sets, _MOVED_SETS - tried):
            tried += 1
            if proves(outside.union(*(set(spans[line]) & own for line in picked))):
                return {item for line, item in cited if line in holds}, [{"section": title or "начало документа", "why": _SECTION_MOVED}]
    return None


def _anew_of(before: Mapping[str, Any], after: Mapping[str, Any], page: tuple[list[str], list[tuple[int, str]]] | None, digests: Collection[str]) -> Anew | None:
    """What a difference of one document outside the blocks asks to write again, or None where no section explains it: then nothing is carried.  *before*, *after*: its rows of the two receipts.
    A new section and one that is gone, each with requirements of its own, ask nothing; a section whose lines outside the requirements changed asks its requirements and those of the sections in it.
    A receipt of before has no sections: only lines that moved into requirements and a section added with requirements of its own are told (:func:`_moved_into`)."""
    ids: set[str] = set()
    said: list[dict[str, str]] = []
    if "sections" not in before or "sections" not in after:
        return _moved_into(before.get("body", before["rest"]), page, digests) if page else None
    theirs, mine = ({tuple(row["at"]): row for row in held["sections"]} for held in (before, after))
    if len(theirs) != len(before["sections"]) or len(mine) != len(after["sections"]):  # two sections of one name: which is which is not told
        return None
    titles = {tuple(chain): title for chain, title, _span in _sections(page[0])} if page else {}
    every = {item for row in mine.values() for item in row["holds"]}

    def holds(table: Mapping[tuple[str, ...], Mapping[str, Any]], chain: tuple[str, ...]) -> set[str]:
        return {item for other, row in table.items() if _below(chain, other) for item in row["holds"]}

    told = False  # some section says why the print of the whole differs
    for chain in [*mine, *(chain for chain in theirs if chain not in mine)]:
        if chain not in theirs or chain not in mine:
            told = True
            if not (mine.get(chain) or theirs[chain]).get("history") and not holds(mine if chain in mine else theirs, chain):
                return None
            continue
        if _same_text(theirs[chain], mine[chain]):
            continue
        told = True
        moved = _moved_into(theirs[chain].get("body", theirs[chain]["rest"]), page, digests, chain) if page else None
        if moved is not None:
            anew, why = moved[0], _SECTION_MOVED
        elif chain and holds(theirs, chain) and holds(mine, chain):
            anew, why = holds(mine, chain), _SECTION_CHANGED
        else:
            return None
        if anew >= every:  # the whole document is written again: that is said as of the document
            return None
        ids |= anew
        said.append({"section": titles.get(chain) or "начало документа", "why": why})
    return (ids, said) if told else None


def _outside_differs(source: Mapping[str, Any], blocks: Mapping[str, Any], cases: int | None = None, pages: Pages | None = None) -> Refusal | Anew:
    """Why the documents of two runs differ besides the blocks of the requirements — the set of them or a line outside every block that no section explains (:func:`_anew_of`) —, or what the
    sections that do ask to write again, mostly nothing: the two receipts ``requirement-blocks`` say it, and *pages* of the new run where lines only moved into requirements and whose each
    answer is.  A first file of answers every answer of which is said of a requirement is no other set of documents: the blocks say what it writes anew.  Where only files of answers
    differ, the words say so, with the count of the cases of the source (*cases*) where it is known, and name the first answer said of no requirement."""
    before = {row["path"]: row for row in source["documents"]}
    after = {row["path"]: row for row in blocks["documents"]}
    read, unplaced = pages() if pages else None, []
    if read:
        from tools.scope_pause import answers_of  # the one reader of a file of answers; loaded where the files are read, as in ``_places``

        texts = {name: document_lines(data) for name, data in read[1].items()}
        unplaced = [(path, line) for path, line, _last, whose in answers_of(placed(read[0], read[2]), texts) if not whose]
        heard = {path for path in after.keys() - before.keys() if is_answers_file(path)} - {path for path, _line in unplaced}
        after = {path: row for path, row in after.items() if path not in heard}
    differing = [path for path in {*before, *after} if not _same_rest(before.get(path) or {}, after.get(path) or {})]
    if differing and before.keys() <= after.keys() and all(is_answers_file(path) for path in differing):
        named = next((f". Строка {line} файла {path} не отнесена ни к одному требованию: укажите в ней, к какому требованию ответ" for path, line in unplaced if path in differing), "")
        return reason_for("ANSWERS_CHANGED", count="" if cases is None else f" (в прошлом наборе их {cases})", unplaced=named)
    if before.keys() != after.keys():
        return reason_for("DOCS_SET")
    ids: set[str] = set()
    said: list[dict[str, str]] = []
    for path, row in after.items():
        if path not in differing:
            continue
        page = None
        if read and path in read[1]:
            rows, documents, views = read
            texts = {name: document_lines(data) for name, data in documents.items()}
            page = texts[path], sorted((line, item["source_requirement_id"]) for item in rows for name, line in requirement_marks(item, texts, views)
                                       if name == path and 0 < line <= len(texts[path]))
        digests = {block["digest"] for item in source["requirements"] for block in item["blocks"] if block["path"] == path}
        found = None if is_answers_file(path) else _anew_of(before[path], row, page, digests)
        if found is None:
            return reason_for("DOCS_OUTSIDE", path=path)
        ids |= found[0]
        said += found[1]
    return ids, said


def _room_for_waiting(source: Mapping[str, Any], plan: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the parts left to the analyst that *plan* carries fit what a set and a batch may leave without a case (``without_case_limit``, two of a batch), with one more to ask about where a model
    writes something: a set over the limit is refused, and a model that finds no room for a question of its own can only make an outcome up."""
    held = {item for group in plan["carried"] for item in group["requirements"]}
    waiting = {name for row in source["source_to_canonical_mappings"] if row["source_requirement_id"] in held for name in row["canonical_requirement_ids"]} & set(source.get(WITHOUT_CASE) or ())
    spare = 1 if plan["affected"] else 0
    return not waiting or (len(waiting) + spare <= without_case_limit(len(requirements))
                           and all(len(waiting.intersection(row["requirement_id"] for row in part["requirements"])) + spare <= 2 for part in answers))


def moved_documents(source: Mapping[str, Any], blocks: Mapping[str, Any]) -> dict[str, str]:
    """``{path in the source run → path now}`` where two runs (``requirement-blocks``) stand on the same paper under another name: one document gone and one come, the same lines outside
    the requirements in both, and over half of the requirements of the source word for word here.  {} otherwise."""
    before, after = ({row["path"]: row for row in held["documents"] if not is_answers_file(row["path"])} for held in (source, blocks))
    gone, came = list(before.keys() - after.keys()), list(after.keys() - before.keys())
    if len(gone) != 1 or len(came) != 1 or not _same_text(before[gone[0]], after[came[0]]):
        return {}
    stand, here = (Counter(tuple(sorted(block["digest"] for block in row["blocks"])) for row in held["requirements"] if row["verbatim"] and row["blocks"]) for held in (source, blocks))
    return {gone[0]: came[0]} if 2 * sum((stand & here).values()) > len(source["requirements"]) else {}


def _repathed(value: Any, moved: Mapping[str, str]) -> Any:
    """*value* with the documents under their names of now (:func:`moved_documents`) in every text that names one; a longer path that only holds such a name is left."""
    if isinstance(value, str):
        for old, new in moved.items():
            if old in value:
                value = re.sub(rf"(?<![\w./-]){re.escape(old)}(?![\w/-])", lambda _found: new, value)
        return value
    if isinstance(value, Mapping):
        return {key: _repathed(item, moved) for key, item in value.items()}
    return [_repathed(item, moved) for item in value] if isinstance(value, list) else value


def _documents_differ(source: Mapping[str, Any], blocks: Mapping[str, Any], matched: Mapping[str, str], cases: int | None = None,
                      pages: Pages | None = None) -> Refusal | Anew:
    """Why the documents of the two runs (``requirement-blocks``) let nothing be carried, or what their sections ask to write again (:func:`_outside_differs`)."""
    outside = _outside_differs(source, blocks, cases, pages)
    if isinstance(outside, Refusal):
        return outside
    before = {row["path"]: row["order"] for row in source["documents"]}
    for row in blocks["documents"]:
        order = [matched[item] for item in before.get(row["path"], ()) if item in matched and matched[item] in row["order"]]  # none of a first file of answers
        if order != [item for item in row["order"] if item in order]:
            return reason_for("DOCS_ORDER", path=row["path"])
    return outside


def _in_document_order(blocks: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The ids of *rows* in the order they stand in the documents (``requirement-blocks``) — a run of 0.10.1 numbered the requirements of OpenSpec by the alphabet; the order of
    *rows* where not each of them stands on a line of one document."""
    ids = [row["source_requirement_id"] for row in rows]
    stand = [item for document in blocks["documents"] for item in document["order"]]
    return stand if sorted(stand) == sorted(ids) else ids


def _left_outside(source: Sequence[Mapping[str, Any]], prints: Mapping[str, str], blocks: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]],
                  orders: tuple[Sequence[str], Sequence[str]]) -> set[str]:
    """The requirements of the *source* that the document of the new run still holds and its scope does not: *blocks* are of the whole marking, *requirements* of the scope alone.  One is
    found by its print (*prints*, by id), an edited one by its place: only requirements out of the scope stand where it stood."""
    scope = {row["source_requirement_id"] for row in requirements}
    aside = {row["print"]: row["source_requirement_id"] for row in blocks["requirements"] if row["source_requirement_id"] not in scope}
    if not aside:
        return set()
    here = {row["print"]: row["source_requirement_id"] for row in blocks["requirements"]}
    matched = {row["source_requirement_id"]: here[mark] for row in source if (mark := prints[row["source_requirement_id"]]) in here}
    full = [item for document in blocks["documents"] for item in document["order"]]
    marked = [row["source_requirement_id"] for row in blocks["requirements"]]
    stands, _unsure = stood_in_place(orders[0], full if sorted(full) == sorted(marked) else marked, matched, ())
    out = set(aside.values())
    return {item for item, places in stands.items() if places and out.issuperset(places)}


def carry_choice(source: Mapping[str, Any], source_blocks: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]],
                 blocks: Mapping[str, Any], answers: Sequence[Mapping[str, Any]] = (), earlier: Mapping[str, Any] | None = None, views: Views | None = None,
                 scoped: bool = True, answers_told: bool = True, waits: bool = True, rechecked: bool = True, pages: Pages | None = None) -> dict[str, Any]:
    """:func:`carry_plan` held by the documents: *source_blocks* and *blocks* are the ``requirement-blocks`` of the source and of the new run.  Nothing is
    carried — ``reason`` says why — where the set of documents, a line outside every block or the order of the shared requirements differs, over half
    is affected or the canonical document of the source does not hang together; a requirement goes only when its record stands word for word on a
    line it cites, on both sides, with the same blocks, or is told by them (:func:`answered_again`; ``answered`` names those — the ids of the new run).  Nothing is carried, too, where over half of the requirements are affected and over half of the
    cases of the source stay out.  *scoped* off: a requirement out of the scope of the new run counts as removed, *answers_told* off: one with an answer counts as changed, *waits* off: one
    that waits for the analyst in part is written anew, *rechecked* off: a case is taken whatever the checks of a new answer say of it — as a receipt of before v1.0 says it.  Where a section
    appeared, went or changed outside its requirements (:func:`_anew_of`), the requirements it asks are written again and ``anew_sections`` says which and why; *pages* of the new run prove that lines
    only moved."""
    try:
        referring: set[str] = set()  # the ones that stand as they were and name one that does not
        answered = answered_again(source["source_requirements"], source_blocks, requirements, blocks) if answers_told else {}
        differs = _documents_differ(source_blocks, blocks, _found_again(source["source_requirements"], requirements, views, answered), len(source["test_cases"]), pages)
        reason, (anew, sections_anew) = (differs, (set(), [])) if isinstance(differs, Refusal) else (None, differs)
        prints = {row["source_requirement_id"]: requirement_print(row, (views or (None, None))[0]) for row in source["source_requirements"]}
        theirs = {row["source_requirement_id"]: row for row in source_blocks["requirements"]}
        mine = {row["source_requirement_id"]: row for row in blocks["requirements"]}

        def same(old: str, new: str) -> bool:
            before, after = theirs.get(old), mine.get(new)
            return (reason is None and new not in anew and new not in referring and before is not None and after is not None and before["print"] == prints[old]
                    and (after["verbatim"] and (before["verbatim"] or after["print"] == before["print"]) or answered.get(old) == new)  # an earlier receipt held two places as other words
                    and bool(after["blocks"]) and before["blocks"] == after["blocks"])

        orders = _in_document_order(source_blocks, source["source_requirements"]), _in_document_order(blocks, requirements)  # what stands in place of what
        aside = _left_outside(source["source_requirements"], prints, blocks, requirements, orders) if scoped else ()
        found = _found_again(source["source_requirements"], requirements, views, answered)
        if reason is None:
            stands = {old for old, new in found.items() if same(old, new)}
            stands |= {old for old in aside if any(row["print"] == prints[old] and row["blocks"] == (theirs.get(old) or {}).get("blocks") for row in mine.values())}
            referring = _referring(source["source_requirements"], stands, requirements, found, views, pages)
        plan = carry_plan(source, requirements, same, answers, earlier, views, orders, aside, answered, waits, rechecked)
        if waits and not _room_for_waiting(source, plan, requirements, answers):
            plan = carry_plan(source, requirements, same, answers, earlier, views, orders, aside, answered, False, rechecked)
        whole = {row["source_requirement_id"] for row in requirements}
        removed = max(0, len({row["source_requirement_id"] for row in source["source_requirements"]} - found.keys() - set(aside)) - len(whole - set(found.values())))  # named no more, and no edit of another
        confirmed = len({new for old, new in found.items() if same(old, new)})  # the requirements that stand as they were
        changed = len(whole) - confirmed + removed  # the requirements that are not what they were, by themselves
        said = len(whole) - sum(1 for item in whole if (mine.get(item) or {}).get("verbatim") or item in answered.values())  # the ones the marking wrote in its own words, an answer aside
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:  # doubt is never a carry, and no command fails for it
        broken = reason_for("CANON_BROKEN", error=f"{type(error).__name__}: {str(error)[:200]}")
        return {"carried": [], "left": [], "affected": [row["source_requirement_id"] for row in requirements], "share": 1.0, "reason": say(broken), "code": broken.code}
    if plan["carried"]:
        return {**plan, **({"answered": sorted(answered.values())} if answered else {}), **({"anew_sections": sections_anew} if sections_anew else {}),
                **({"referring": sorted(referring)} if referring else {})}
    verbatim = f"{len(whole) - said} из {len(whole)} ({round(100 * (len(whole) - said) / len(whole))} %)" if whole else ""
    if whole and (said == len(whole) or not any(row["verbatim"] for row in theirs.values()) and not answered):  # no record to compare by, here or in the source: nothing else is true to say
        refused = reason_for("ALL_PARAPHRASED")
        return {**plan, "reason": say(refused), "code": refused.code}
    if whole and 0 < len(whole) - said and said * 2 > len(whole):  # most of them in the words of the marking, some verbatim: said before the documents, whatever else differs
        refused = reason_for("MOSTLY_PARAPHRASED", verbatim=verbatim)
        return {**plan, "reason": say(refused), "code": refused.code}
    rest = {row["path"]: row for row in source_blocks["documents"]}
    edited = [row["path"] for row in blocks["documents"] if not is_answers_file(row["path"]) and not _same_text(rest.get(row["path"]) or {}, row)]  # their lines outside the requirements
    if reason is None and edited and (not confirmed or 2 * len(anew & whole) > len(whole)):  # they are why nothing goes: said in the words a person can act on
        reason = reason_for("DOCS_OUTSIDE", path=edited[0])
    refused = reason or (reason_for("NO_GROUP_CONFIRMED") if not confirmed else None)
    if refused is None:  # named by the labels of the documents: a ``SREQ-n`` stands in no document of the person
        now, before = requirement_labels(requirements, views[1] if views else None), requirement_labels(source["source_requirements"], views[0] if views else None)
        edited = [now[row["source_requirement_id"]] for row in requirements if row["source_requirement_id"] not in {new for old, new in found.items() if same(old, new)}]
        gone = [before[name] for name in before if name not in found and name not in aside and before[name] not in edited] if removed else []
        refused = reason_for("OVER_HALF_CHANGED", **half_said(edited, gone, changed, len(whole) + (removed if changed > len(whole) else 0)))
    return {**plan, "reason": say(refused), "code": refused.code}  # nothing is carried: the documents, the groups or the limit


def _called(cases: Sequence[Mapping[str, Any]]) -> set[str]:
    """The operations of the project the steps and the setup of the cases call."""
    return {operation["capability_id"] for case in cases for holder in (*case.get("setup", ()), *case.get("steps", ()))
            if "capability_id" in (operation := holder.get("operation") or {})}


def _diagnostics(answered: Mapping[str, Any], taken: set[str]) -> list[dict[str, Any]]:
    """The diagnostics of the source batch a cut takes, as recorded: every one but those that name, of the requirements and cases of the batch, only ones
    outside *taken* — what cannot be attributed goes along.  Of a batch carried whole nothing is outside, so it takes them all."""
    own = {*answered["owned_source_requirement_ids"], *(row["requirement_id"] for row in answered["requirements"]),
           *(case["case_id"] for case in answered["test_cases"])}
    found = []
    for row in answered.get("diagnostics", ()):
        named = {item for item in own if re.search(rf"(?<![\w-]){re.escape(item)}(?![\w-])", f"{row['code']} {row['message']}")}
        if not named or named & taken:
            found.append(dict(row))
    return found


def _taken(canon: Mapping[str, Any], answered: Mapping[str, Any], carried: Mapping[str, str], only: Collection[str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """What a cut takes of *canon* for the source requirements *carried* (id in the source → id in the new run) of the batch that recorded *answered*:
    ``mappings`` (to the new ids), the canonical ``requirements`` they name, the ``cases`` of those — *only* the ones of this list, where it is given — and the
    ``operations`` the cases call and those *answered* declared that no case of the source calls."""
    mapped = [{**row, "source_requirement_id": carried[row["source_requirement_id"]]}
              for row in canon["source_to_canonical_mappings"] if row["source_requirement_id"] in carried]
    own = {item for row in mapped for item in row["canonical_requirement_ids"]}
    cases = [case for case in canon["test_cases"] if own.intersection(case["requirement_ids"]) and (only is None or case["case_id"] in only)]  # one that reaches outside is refused by the check, never dropped
    called = _called(cases) | ({row["capability_id"] for row in answered["operation_capabilities"]} - _called(canon["test_cases"]))
    return {"mappings": mapped, "requirements": [row for row in canon["requirements"] if row["requirement_id"] in own], "cases": cases,
            "operations": [row for row in canon["operation_capabilities"] if row["capability_id"] in called]}


def _naming(ids: Collection[str], written: Callable[[str], str] = re.escape) -> str:
    """The pattern of one of *ids* where a text names it: no part of a longer word, and not the name of a file."""
    either = "|".join(map(written, sorted(ids, key=len, reverse=True)))
    return rf"(?<![\w-])(?:{either})(?![\w-]|[.:]\w)"


def _after_path(mark: str) -> str:
    """A mark of ``provenance`` after the path of its file — an id inside the path is part of the name; the whole of a mark of no file."""
    path, line = mark_place(mark)
    return mark[len(path):] if line is not None or "/" in path else mark


def _renumbered(text: str, numbers: Mapping[str, str]) -> str:
    """*text* with the ids of source requirements as the new run names them (*numbers*, id in the source → id in the new run), in one pass: an id moved
    onto another moves once; an id not carried stays the source's."""
    if not numbers:
        return text
    return re.sub(_naming(numbers), lambda found: numbers[found.group()], text)


def _placed(requirement: Mapping[str, Any], olds: Sequence[str], before: Mapping[str, Any], after: Mapping[str, Any], numbers: Mapping[str, str],
            documents: Collection[str]) -> dict[str, Any]:
    """A canonical requirement of the source as the new run holds it; *olds* are the source requirements that map to it, *before* and *after* the source
    requirements of the two documents by id.  Where each keeps its id and its ``provenance`` it stands as it is.  Else every mark of its ``provenance``
    that names a document of the task, or a source requirement outside a mark of a file, gives way — in the place of the first of them — to the
    ``provenance`` of its source requirements in the new run; the marks of the code stay, and the ids in them after the path of the file and in the text
    are the new ones."""
    if all(numbers[old] == old and after[old]["provenance"] == before[old]["provenance"] for old in olds):
        return dict(requirement)
    fresh = [mark for old in olds for mark in after[numbers[old]]["provenance"]]
    marks: list[str] = []
    placed = False
    for mark in requirement["provenance"]:
        path, line = mark_place(mark)
        if path in documents or (re.search(r"(?<![\w-])SREQ-\w", mark) and line is None and "/" not in path):
            marks.extend(() if placed else fresh)
            placed = True
        else:
            rest = _after_path(mark)
            marks.append(mark[:len(mark) - len(rest)] + _renumbered(rest, numbers))
    return {**requirement, "text": _renumbered(requirement["text"], numbers), "provenance": list(dict.fromkeys(marks))}


_VALUE = re.compile(r"(?<![\w.])(?<![^\W\d_]-)(\d+(?:[.,]\d+)?)\s+([^\W\d_]{3,})")  # a number and what it counts («500 символов»): not the one of a mark («FR-2», «HTTP-404»), not a bare code


def _values(text: str) -> set[tuple[str, str]]:
    """The limits a *text* says, each by its number and the first letters of the word after it: «400 или 403» of a question is no limit of another requirement."""
    return {(value, word[:4].casefold()) for value, word in _VALUE.findall(text)}


def cut_fragment(canon: Mapping[str, Any], answered: Mapping[str, Any], carried: Mapping[str, str], plan: Mapping[str, Any],
                 batch: Mapping[str, Any], receipt: Mapping[str, Any], numbers: Mapping[str, str] | None = None,
                 documents: Collection[str] = (), only: Collection[str] | None = None, keep_quotes: bool = False) -> dict[str, Any]:
    """The fragment of a carried batch, written by the code: cut from *canon*, the effective canonical document of the source run, and bound to *batch* of
    the new *plan* (it keeps the namespace of its source batch) with its context *receipt* — ``validate_fragment`` checks it whole, as an answer of a model.
    *carried* — the source requirements of the batch, id in the source → id in the new run; *answered* — the fragment the source batch recorded;
    *numbers* — the same pairs of every carried batch, *documents* — the documents of the task: what the ``provenance`` of a canonical requirement
    (``_placed``), the questions and the diagnostics name is written as the new run names it; *only* — the cases that go (``_taken``).  Taken: what ``_taken`` takes, the questions of
    *answered* to the analyst about the requirements taken alone — one that names a requirement left out goes to the generator (``ready_view``), and where the code alone answers the
    batch it stays with the requirements taken.  One that quotes a limit («500 символов») the requirements of the source said and no requirement of the new run says is about a line the
    document no longer has: it goes nowhere, but for a requirement that has no case (*keep_quotes*: a receipt of before that rule).  And its diagnostics (``_diagnostics``).  Of a case only ``display_order`` changes.  Laid
    out as ``submit`` lays out an answer: what is cut is what is recorded."""
    from tools.batch_assembly import fill_fragment_mechanics, normalize_fragment

    part = _taken(canon, answered, carried, only)
    mapped, cases = part["mappings"], part["cases"]
    numbers = {**(numbers or {}), **carried}
    before, after = ({row["source_requirement_id"]: row for row in held["source_requirements"]} for held in (canon, plan))
    requirements = [_placed(row, [item["source_requirement_id"] for item in canon["source_to_canonical_mappings"]
                                  if item["source_requirement_id"] in carried and row["requirement_id"] in item["canonical_requirement_ids"]],
                            before, after, numbers, documents) for row in part["requirements"]]
    own = {item for row in mapped for item in row["canonical_requirement_ids"]}
    alone = set(batch["owned_source_requirement_ids"]) <= set(carried.values())  # no generator writes in this batch: a question it is not given is asked by nobody
    said, says = (set().union(*(_values(_A_MARK.sub("", str(row.get("text") or ""))) for row in held.values())) for held in (before, after))
    lost = set() if keep_quotes else said - says
    checked = {item for case in cases for item in case["requirement_ids"]}  # one without a case waits for the answer: its question stays, whatever it quotes
    questions = [{**row, "question": _renumbered(row["question"], numbers), "requirement_ids": held} for row in answered.get("analyst_questions", ())
                 if (held := [item for item in row["requirement_ids"] if item in own]) and (alone or held == row["requirement_ids"]) and not (checked.issuperset(held) and lost & _values(row["question"]))]
    diagnostics = [{**row, "code": _renumbered(row["code"], numbers), "message": _renumbered(row["message"], numbers)}
                   for row in _diagnostics(answered, {*carried, *own, *(case["case_id"] for case in cases)})]
    body = {
        "schema_version": "1.0.0", "status": "COMPLETE", "batch_id": batch["batch_id"], "namespace": batch["namespace"], "plan_digest": plan["digest"],
        "header_digest": batch["header_digest"], "context_receipt_digest": batch["context_receipt_digest"], "context_receipt": dict(receipt),
        "owned_source_requirement_ids": list(batch["owned_source_requirement_ids"]), "source_to_canonical_mappings": mapped,
        "requirements": [{**row, "display_order": place} for place, row in enumerate(requirements, 1)],
        "operation_capabilities": part["operations"],
        "test_cases": [{**case, "display_order": place} for place, case in enumerate(cases, 1)],
        "diagnostics": diagnostics, **({"analyst_questions": questions} if questions else {}),
    }
    return with_digest(fill_fragment_mechanics(normalize_fragment(body)[0])[0])


def run_pages(root: Path, attempt_id: str, state: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, bytes], dict[str, str]] | None:
    """What :func:`requirement_blocks` reads of a run: the requirements its marker names, its documents as the receipts hold them and the views of their sections; None where a document is
    changed or gone, or the run has no marker yet."""
    from tools.model_records import read_model_stage_artifact  # at the call: a test puts its own in the owner

    marked = _marker_answers(state, attempt_id)
    if not marked:
        return None
    answer = read_model_stage_artifact(root, attempt_id, "context-marker:baseline", marked[-1], state)
    documents = run_documents(root, attempt_id, state)
    if None in documents.values():
        return None
    return answer["artifact"]["artifacts"]["analytics_documentation"]["requirements"], documents, run_views(root)


def run_blocks(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, Any] | None:
    """:func:`requirement_blocks` of every requirement the marker of a run names — one left out of the scope cuts a block too, or its lines would count
    to its neighbour — over the documents as the receipts of the run hold them; None where one of them is changed or gone, or the run has no marker yet:
    nothing is proved then.  A run whose receipt was written by the former reading of the headings keeps that reading."""
    from tools.run_receipts import publication_in, read_attempt_receipt  # the owner of the receipts

    subject = run_pages(root, attempt_id, state)
    if subject is None:
        return None
    blocks = requirement_blocks(*subject)
    if publication_in(state, attempt_id, BLOCKS_KIND) is not None:
        held = {key: value for key, value in read_attempt_receipt(root, attempt_id, BLOCKS_KIND, "ARTIFACT_PUBLISHED")["record"]["blocks"].items() if key != "marker_digest"}
        if not any("sections" in row for row in held["documents"]):  # a receipt of before
            blocks = {**blocks, "documents": [{key: value for key, value in row.items() if key != "sections"} for row in blocks["documents"]]}
        whole = {**blocks, "documents": [{**{key: value for key, value in row.items() if key not in ("body", "own")},
                                          **({"sections": [{key: value for key, value in part.items() if key not in ("body", "history")} for part in row["sections"]]} if "sections" in row else {})}
                                         for row in blocks["documents"]]}  # as a receipt written before the lines that are no rules were told apart
        if held not in (blocks, whole) and held == (former := requirement_blocks(*subject, former=True)):
            return former
    return blocks


def _marker_answers(state: Mapping[str, Any], attempt_id: str) -> list[str]:
    return [str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id
            and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"]


def publish_blocks(root: Path, state: Mapping[str, Any] | None = None) -> dict[str, str]:
    """Write the receipt ``requirement-blocks`` of a run whose plan stands, once; the repeat of a call cut after the plan writes it.  *state*: the journal
    the caller has derived, with nothing written since.  ``{}`` — written, there already or none is due (the attempt is closed or left);
    ``{BLOCKS_ERROR: why}`` — the run goes on without it: it is no source of a carry then.  Never raises: the plan it describes already stands."""
    from tools import run_journal, run_receipts
    from tools.run_store import project_of

    try:
        root = Path(root).resolve()
        state = state if state is not None else run_journal.derive_state(root)
        attempt = state["attempts"][-1]
        attempt_id = str(attempt["attempt_id"])
        if attempt["state"] == "TERMINAL" or run_journal.is_left(state["events"], attempt_id) or run_receipts.publication_in(state, attempt_id, BLOCKS_KIND) is not None:
            return {}
        model_records.generator_input(project_of(root), root, state, attempt_id, "plan")  # no plan, no receipt
        blocks = run_blocks(root, attempt_id, state)
        if blocks is None:
            return {BLOCKS_ERROR: "документ прогона изменён или пропал после начала прогона"}
        run_receipts.publish_bound(root, attempt_id, BLOCKS_KIND, {"blocks": {"marker_digest": _marker_answers(state, attempt_id)[-1], **blocks}})
    except Exception as error:  # noqa: BLE001 — soft: whatever keeps the receipt from being written, a defect of ours too, is said in the answer and fails no command
        return {BLOCKS_ERROR: f"{type(error).__name__}: {error}"[:300]}
    return {}


def _check_requirement_blocks(project: Path, root: Path, attempt: Mapping[str, Any], kind: str, receipt: Mapping[str, Any], state: Mapping[str, Any],
                              common: set[str], identity_matches: bool) -> None:
    value = receipt.get("blocks")
    if (set(receipt) != common | {"blocks"} or not identity_matches or schema_diagnostics(value, _BLOCKS_SCHEMA, _PACK_ROOT)
            or value["marker_digest"] not in _marker_answers(state, str(attempt["attempt_id"]))):
        raise ValueError(f"invalid {kind} receipt")


def _check_carried_cases(project: Path, root: Path, attempt: Mapping[str, Any], kind: str, receipt: Mapping[str, Any], state: Mapping[str, Any],
                         common: set[str], identity_matches: bool) -> None:
    """The form alone: against its source the receipt is proved where its cases are taken (``proved_carry``), not at every read of it."""
    if set(receipt) != common | {"carried"} or not identity_matches or schema_diagnostics(receipt.get("carried"), _CARRIED_SCHEMA, _PACK_ROOT):
        raise ValueError(f"invalid {kind} receipt")


# a kind -> its check (``run_receipts`` takes it from here)
RECEIPT_CHECKS = {BLOCKS_KIND: _check_requirement_blocks, CARRIED_KIND: _check_carried_cases}


def _named_documents(project: Path, root: Path) -> tuple[set[str], set[str]]:
    """``(the whole files, the files named by a section)`` its scan took by ``--docs``, as project paths."""
    from tools.doc_sections import resolve_spec
    from tools.run_store import read_run

    base, whole, named = Path(project).resolve(), set(), set()
    for raw in (read_run(root)["manifest"].get("scan_request") or {}).get("docs") or []:
        path, heading = resolve_spec(base, raw)
        if (found := inside_unlinked(base, path)) is not None:
            (whole if heading is None else named).add(found.relative_to(base).as_posix())
    return whole, named - whole


def task_documents(project: Path, root: Path) -> set[str]:
    """The documents of the task of a run, as project paths: the whole files its scan took by ``--docs``.  A file named by a section is not one of
    them — an edit outside its sections keeps a repeat from carrying (:func:`section_documents`)."""
    return _named_documents(project, root)[0]


def section_documents(project: Path, root: Path) -> set[str]:
    """The files its scan took by a section (``--docs file#Section``): an edit of one outside the sections keeps a carry out, one inside them does not."""
    return _named_documents(project, root)[1]


def _outside_marks(root: Path) -> dict[str, str]:
    """What the run recorded of the files its scan took by section (``outside_sections``); nothing where it recorded none or its manifest does not read."""
    from tools.run_store import read_run  # the owner of the name; the store takes no module above it

    try:
        return dict(read_run(root)["manifest"].get("outside_sections") or {})
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def _frozen_files(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], *, live: bool) -> dict[str, list[Any]]:
    """What an attempt froze of each project file: its row of the inventory, as «the same project» of a reuse reads it, and what every context
    receipt says of it — read with these bytes, or skipped and why."""
    from tools.model_records import read_context_selection  # at the call: a test puts its own in the owner
    from tools.model_inputs import comparable_inventory
    from tools.run_journal import frozen_baseline, frozen_inventory

    inventory = comparable_inventory(project, frozen_inventory(project, root, str(frozen_baseline(root, attempt)["inventory_digest"])))
    found: dict[str, list[Any]] = {}
    for row in (*inventory["files"], *inventory["exclusions"]):
        found.setdefault(str(row["project_path"]), []).append({key: value for key, value in row.items() if key != "opaque_id"})
    events = [event for event in state["events"] if event.get("attempt_id") == attempt["attempt_id"]]
    first_request = min((event["seq"] for event in events if event["event_type"] == "MODEL_REQUESTED"), default=None)
    selected = (str(event["artifact_digest"]) for event in events  # the scan publishes its receipts before the first model request; a receipt after it is evidence given to the reviewer, whose bytes the inventory row holds
                if event["event_type"] == "CONTEXT_SELECTED" and (first_request is None or event["seq"] < first_request))
    for digest in dict.fromkeys(selected):
        receipt = read_context_selection(root, str(attempt["attempt_id"]), digest, live=live)
        for row in receipt["files"]:
            found.setdefault(str(row["project_path"]), []).append(("read", row["content_digest"]))
        for row in receipt.get("skipped", []):
            if row["reason"] != "CONTEXT_OWN_TEST":  # a test the package wrote itself is no part of the project, as a reuse reads it
                found.setdefault(str(row["project_path"]), []).append(("skipped", row["reason"]))
    return found


class _Own(NamedTuple):
    """What is read of the run that carries, each at its first use and once — however many earlier runs a search asks."""
    files: Callable[[], dict[str, list[Any]]]  # ``_frozen_files``, its context receipts read against the project
    blocks: Callable[[], dict[str, Any] | None]  # ``run_blocks``
    pages: Pages  # ``run_pages``


def _own(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any]) -> _Own:
    return _Own(functools.cache(lambda: _frozen_files(project, root, state, attempt, live=True)),
                functools.cache(lambda: run_blocks(root, str(attempt["attempt_id"]), state)),
                functools.cache(lambda: run_pages(root, str(attempt["attempt_id"]), state)))


def _zephyr_template(project: Path, root: Path, attempt: Mapping[str, Any]) -> tuple[str | None, Mapping[str, Any]]:
    """``(the project path of the template of Zephyr, the settings)`` of a run: the key ``projection.zephyr.template`` of the ``.skillsrc`` the run froze, where it names a file the
    export reads as a template (a ``.csv`` that ``read_template`` passes — a file of the code, a path outside the project, a file that is no CSV of fields is none); ``(None, {})`` otherwise, and
    where the ``.skillsrc`` of the project is not the one the run froze."""
    from tools.run_journal import frozen_skillsrc_matches  # the journal of the run: loaded where the settings it froze are asked

    if frozen_skillsrc_matches(project, root, attempt) is not True:
        return None, {}
    try:
        settings = json.loads((Path(project) / ".skillsrc").read_bytes())
        path = read_template(project, settings["projection"]["zephyr"]["template"]).path
        return (path, settings) if path.casefold().endswith(".csv") else (None, {})  # the first line of a source can pass for the header of an export: the name cannot
    except (AttributeError, KeyError, OSError, TypeError, ValueError):  # ``ZephyrTemplateError`` is a ``ValueError``
        return None, {}


def _tests_were_added(project: Path, root: Path, attempt: Mapping[str, Any], differences: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the ``.skillsrc`` the run froze is that of the source with the settings of the autotests added and nothing else (``by_the_tests_alone``)."""
    from tools.run_journal import frozen_skillsrc_matches  # as in ``_zephyr_template``

    try:
        settings = json.loads((Path(project) / ".skillsrc").read_bytes()) if frozen_skillsrc_matches(project, root, attempt) is True else {}
        return any(row["input"] == ".skillsrc" and _by_the_tests_alone(settings, row["source"]) for row in differences)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def _source_files(project: Path, source: Mapping[str, Any]) -> dict[str, list[Any]]:
    """``_frozen_files`` of the earlier run *source*, its context receipts read as recorded."""
    from tools.model_inputs import strict_read  # up the layers only inside a function

    return strict_read(source["run_id"], "context-selections", lambda: _frozen_files(project, source["root"], source["state"], source["attempt"], live=False))


def code_differences(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], source: Mapping[str, Any],
                     files: Callable[[], dict[str, list[Any]]] | None = None, theirs: Callable[[], dict[str, list[Any]]] | None = None) -> list[str]:
    """What keeps the cases of *source* — an earlier run as a reuse reads it: ``run_id``, ``root``, ``state``, ``attempt`` — out of this run besides
    the documents of the task: the inputs of the baseline other than the requirements and the inventory (``.skillsrc``, the profile, the module),
    then every project file the two runs froze otherwise, in the inventory or in the context, the documents of either task aside, and so is the template of the fields
    of Zephyr (``_zephyr_template``) with the one key of ``.skillsrc`` that names it (``_by_the_template_alone``).  Empty — the code of the context is the same."""
    from tools.model_inputs import input_differences

    differences = input_differences(source, root, attempt)
    other = [row["input"] for row in differences if row["input"] != "requirements" and not row["input"].startswith("inventory")]
    aside = task_documents(project, root) | task_documents(project, source["root"])
    template, settings = _zephyr_template(project, root, attempt)  # the template of the fields of Zephyr is read by the export alone: the cases do not rest on it
    mine = files() if files else _frozen_files(project, root, state, attempt, live=True)
    theirs = theirs() if theirs else _source_files(project, source)
    if template is not None:
        if not any(isinstance(row, tuple) and row[0] == "read" for row in theirs.get(template, ())):  # a file the models of the source were given is no template alone: the cases may rest on it, its change stays one of the code
            aside = {*aside, template}
        if any(row["input"] == ".skillsrc" and _by_the_template_alone(settings, row["source"]) for row in differences):
            other, aside = [name for name in other if name != ".skillsrc"], {*aside, ".skillsrc"}
    if ".skillsrc" in other and attempt.get("policy_profile") == PROFILE_CASES_ONLY and _tests_were_added(project, root, attempt, differences):
        other, aside = [name for name in other if name != ".skillsrc"], {*aside, ".skillsrc"}
    return list(dict.fromkeys([*other, *sorted(path for path in mine.keys() | theirs.keys() if path not in aside and mine.get(path) != theirs.get(path))]))  # a name once: ``.skillsrc`` is an input of the baseline and a file of the inventory


def _other_folder(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], source: Mapping[str, Any], changed: list[str],
                  files: Callable[[], dict[str, list[Any]]] | None) -> dict[str, str | None]:
    """``{"was_target": …, "now_target": …}`` — the folder of «Код:» of the source and of this run — where they are two and nothing else differs: every name of *changed* is a file that stands in
    both inventories as it was, only what the runs read of it differs.  {} otherwise, and where a manifest does not read."""
    from tools.model_inputs import strict_read  # up the layers only inside a function

    try:
        was, now = (json.loads(read_confined_bytes(Path(project), Path(run), Path(run) / "run-manifest.json") or b"{}").get("scan_request", {}).get("target") for run in (source["root"], root))
    except (AttributeError, OSError, TypeError, ValueError):
        return {}
    if was == now:
        return {}
    mine = files() if files else _frozen_files(project, root, state, attempt, live=True)
    theirs = strict_read(source["run_id"], "context-selections", lambda: _frozen_files(project, source["root"], source["state"], source["attempt"], live=False))

    def held(found: Mapping[str, list[Any]], path: str) -> list[Any]:
        return [row for row in found.get(path, ()) if isinstance(row, Mapping)]  # the rows of the inventory, not what a context says of them

    if any((path not in mine and path not in theirs) or held(mine, path) != held(theirs, path) for path in changed):
        return {}
    return {"was_target": was, "now_target": now}


def code_refusal(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], source: Mapping[str, Any],
                 files: Callable[[], dict[str, list[Any]]] | None = None, theirs: Callable[[], dict[str, list[Any]]] | None = None) -> Refusal | None:
    """:func:`code_differences` as a reason: a file named by a section that was edited is its own reason — the person edited a document, not code —, any other file the code
    differs by, the style samples the last: they are an input of every batch beside the code."""
    changed = code_differences(project, root, state, attempt, source, files, theirs)
    samples, changed = SAMPLES_INPUT in changed, [item for item in changed if item != SAMPLES_INPUT]
    sectioned = section_documents(project, root) | section_documents(project, source["root"])
    if sectioned.intersection(changed):  # an edit inside the named sections alone is none: what they hide stands as both runs recorded it
        mine, theirs = _outside_marks(root), _outside_marks(source["root"])
        changed = [path for path in changed if not (path in sectioned and mine.get(path) and mine.get(path) == theirs.get(path))]
    if changed and not set(changed) - sectioned:
        return reason_for("SECTION_DOC_EDITED", path=changed[0], paths=changed[:_PATHS], count=len(changed))
    if changed:
        return reason_for("CODE_DIFFERS", names=", ".join(changed[:_NAMED]) + (f" и ещё {len(changed) - _NAMED}" if len(changed) > _NAMED else ""),
                          files={"count": len(changed), "paths": changed[:_PATHS]}, **_other_folder(project, root, state, attempt, source, changed, files))
    return reason_for("SAMPLES_DIFFER") if samples else None


# ---- the source of a carry and what is taken from it --------------------------------------------------------------------------------------

def _csv_given(root: Path) -> bool:
    from tools.run_store import read_run

    return bool((read_run(root)["manifest"].get("scan_request") or {}).get("cases"))


def _of_defect(root: Path) -> bool:
    """A run of a description of a defect takes nothing from an earlier one: its requirement is of its own copy, an answer of another run would be refused."""
    from tools.run_store import read_run  # the owner of the name; the store takes no module above it

    return bool((read_run(root)["manifest"].get("scan_request") or {}).get("defect"))


def cases_never_carried(root: Path) -> Refusal | None:
    """A run that takes no cases from an earlier run, whatever changed: one with the cases of a file (``--cases``).  A run with autotests carries its cases as
    a run of cases alone does — the autotests are written anew: the profile says nothing here."""
    return reason_for("NO_CARRY_CSV") if _csv_given(root) else None


def _said(run_id: str, refused: Refusal, *, decided: bool = False) -> dict[str, Any]:
    return {"reason": reason_line(run_id, refused), "code": refused.code, **({"decided": True} if decided else {})}


def _case_count(source_root: Path, attempt_id: str) -> int | None:
    """The cases of the accepted set of the source, for the words; None where it does not read."""
    from tools.accepted_set import read_effective_canonical  # the set a run published: taken at the call, a test patches it through the facade

    try:
        return len(read_effective_canonical(source_root, attempt_id)["document"]["test_cases"])
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def cheap_refusal(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], source: Mapping[str, Any], own: _Own,
                  *, documents: bool = True) -> tuple[Refusal | None, Mapping[str, Any] | None]:
    """Every condition on the earlier run *source* (read with ``run_source(whole=False)``, inside ``as_recorded``) that asks no answer of it: the module, the review, the
    drift, the cases of a file, the release that made it (:data:`BEFORE_0_11` — a set of any other version of the package is carried: the review
    reads the whole set anew), the receipt of its documents, the code of the context, the style samples, the outcome of its review —
    the one list ``scan`` and ``next`` both read.  ``(why not, the receipt of the blocks of the source as read)``; the second only with *documents*: what the
    scan has not got yet — the marking of this run — is the documents' part, and the choice of the groups follows it.  A source of a refusal that
    decides it for any marking (the documents of the two differ outside the blocks) is a ``DOCS_*`` reason."""
    from tools import model_inputs, run_receipts  # the journal takes this module: up the layers only inside a function

    run_id, satt = str(source["run_id"]), str(source["attempt"]["attempt_id"])
    refused = model_inputs.source_refusal(source, str(attempt.get("module")), "plan")
    refused = refused or (reason_for("SOURCE_CSV") if _csv_given(source["root"]) else None)
    refused = refused or (reason_for("PACK_OLD", source_pack=source["pack"]) if source["pack"] in BEFORE_0_11 else None)
    if refused is None and run_receipts.publication_in(source["state"], satt, BLOCKS_KIND) is None:
        refused = reason_for("NO_BLOCKS")
    held = None
    if refused is None and documents:
        held = model_inputs.strict_read(run_id, BLOCKS_KIND, lambda: run_receipts.read_attempt_receipt(source["root"], satt, BLOCKS_KIND, "ARTIFACT_PUBLISHED"))
        if (mine := own.blocks()) is not None and (moved := moved_documents(held["record"]["blocks"], mine)):  # the same paper under another name: read by its names of now
            held = {**held, "moved": moved, "record": {**held["record"], "blocks": _repathed(held["record"]["blocks"], moved)}}
        if mine is not None and isinstance(outside := _outside_differs(held["record"]["blocks"], mine, pages=own.pages), Refusal):
            if outside.code == "ANSWERS_CHANGED":
                outside = _outside_differs(held["record"]["blocks"], mine, _case_count(source["root"], satt), own.pages)
            return outside, held  # as the choice would say after the source was read whole
    theirs = functools.cache(lambda: _source_files(project, source))  # read once, by the comparison of the code and by the question whether it came at all
    refused = refused or code_refusal(project, root, state, attempt, source, own.files, theirs) or _no_set(source)
    if refused is not None and refused.code in ("OTHER_MODULE", "CODE_DIFFERS") and _code_came(theirs, own.files):
        refused = reason_for("CODE_ADDED")  # the module and the files that differ are how the code came: the person is told the one thing
    return refused, held


def _code_came(theirs: Callable[[], dict[str, list[Any]]], files: Callable[[], dict[str, list[Any]]]) -> bool:
    """Whether the models of the earlier run were given files (*theirs*) and none of them code, and those of this run (*files*) are given some."""

    def read(found: Mapping[str, list[Any]]) -> list[str]:
        return [path for path, rows in found.items() if any(isinstance(row, tuple) and row[0] == "read" for row in rows)]

    before = read(theirs())
    return bool(before) and not any(map(is_code, before)) and any(map(is_code, read(files())))


def _no_set(source: Mapping[str, Any]) -> Refusal | None:
    """Why *source* published no accepted set to carry from; None where it did — accepted whole, reworked, or with the rejected cases taken out: a carry reads the accepted set alone, and
    what the review rejected is not in it.  A repeat of the whole run asks more (``model_inputs.outcome_refusal``): it takes the answer of the review too."""
    from tools import model_inputs  # the journal takes this module: up the layers only inside a function
    from tools.accepted_set import read_effective_canonical_if_present  # the set a run published: taken at the call, as in ``_case_count``

    if (refused := model_inputs.outcome_refusal(source, "plan")) is None:
        return None
    satt = str(source["attempt"]["attempt_id"])
    return refused if model_inputs.strict_read(source["run_id"], "effective-canonical", lambda: read_effective_canonical_if_present(source["root"], satt)) is None else None


def read_source(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], run_id: str, own: _Own,
                wait: float | None = None) -> dict[str, Any]:
    """The run *run_id* as the source of a carry into this run, every condition on it checked, reads only — those of a reuse of a plan, the code of the
    context in place of «the same inputs»; what one receipt of it says of the documents comes before the code, and the code after what needs no file of
    the two runs (``next`` asks every earlier run of the project):
    ``{source, effective, blocks, blocks_digest, answers}`` (the fragments its batches recorded), or
    ``{reason, code}`` — why nothing is carried from it.  A file of the source that does not read as its journal binds it is REUSE_SOURCE_INVALID, and a run
    that is no run to read MODEL_REUSE_REFUSED, as for a reuse.  *wait*: for the lock of that run (``run_lock.for_one_read``)."""
    from tools import accepted_set, model_inputs
    from tools.orchestrate_test_case_revision import journal_assembly

    if run_id == root.name:
        raise model_inputs.ModelReuseRefused("MODEL_REUSE_REFUSED: тот же прогон — переиспользуется только прошлый прогон")
    if (never := cases_never_carried(root)) is not None:
        return _said(run_id, never)
    with model_records.as_recorded(Path(project) / ".pilot-runs" / run_id):  # its documents may have changed: the files of the code are compared apart (``code_differences``)
        source = model_inputs.run_source(project, run_id, whole=False, wait=wait)
        refused, held = cheap_refusal(project, root, state, attempt, source, own)
        if refused is not None and refused.code in _DECIDED:
            return _said(run_id, refused, decided=True)
        if refused is None:
            source = model_inputs.run_source(project, run_id, wait=wait)  # the whole journal and every answer, strictly — after the refusals that need none
            source["aside"] = {row["path"] for row in held["record"]["blocks"]["documents"]} | set(held.get("moved", ())) if own.blocks() is not None else set()  # the blocks of these are proved above
            refused = model_inputs.cases_refusal(project, root, state, str(attempt["attempt_id"]), source, "plan")
        if refused is not None:
            return _said(run_id, refused)  # the fingerprints are for the log (``details``), not for the human
        satt = str(source["attempt"]["attempt_id"])
        effective = model_inputs.strict_read(run_id, "effective-canonical", lambda: accepted_set.read_effective_canonical(source["root"], satt))
        answers = model_inputs.strict_read(run_id, "tc-generator answers", lambda: journal_assembly(source["root"], satt)[2])
        blocks, views = held["record"]["blocks"], run_views(source["root"])
        if moved := held.get("moved"):
            document, views = _repathed(effective["document"], moved), _repathed(views, moved)
            again = {requirement_print(old, run_views(source["root"])): requirement_print(new, views) for old, new in zip(effective["document"]["source_requirements"], document["source_requirements"])}
            blocks = {**blocks, "requirements": [{**row, "print": again.get(row["print"], row["print"])} for row in blocks["requirements"]]}  # a print holds the names of its documents
            effective, answers = {**effective, "document": document}, _repathed(answers, moved)
        return {"source": source, "effective": effective, "blocks": blocks, "blocks_digest": held["digest"], "answers": answers, "source_views": views}


def carry_from(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], run_id: str,
               requirements: Sequence[Mapping[str, Any]], wait: float | None = None, own: _Own | None = None, **former: bool) -> dict[str, Any]:
    """What a plan of this run that plans *requirements* — those of its marker left in the scope — carries from run *run_id*: the source
    (:func:`read_source`) and ``choice`` (:func:`carry_choice`), or ``reason`` (and its ``code``) alone.  *own*: of a search that asks many runs; *former*: ``scoped``, ``answers_told`` and ``waits`` of :func:`carry_choice`, off for a receipt of before v1.0."""
    if model_records.of_run(root):  # «дополни набор»: its one source is taken whole — the manifest names it
        return complement_found(project, root, run_id, wait)
    own = own or _own(project, root, state, attempt)
    found = read_source(project, root, state, attempt, run_id, own, wait)
    if "reason" in found:
        return found
    blocks = own.blocks()
    if blocks is None:
        return _said(run_id, reason_for("DOC_GONE"))
    earlier = _earlier(project, found["source"])
    views = (found["source_views"], run_views(root))  # a requirement cited in the view of a section stands in the file the section is of, in each of the two runs
    choice = carry_choice(found["effective"]["document"], found["blocks"], requirements, blocks, found["answers"], earlier, views, pages=own.pages, **former)
    return {**found, "choice": choice, "earlier": earlier, "views": views} if choice["carried"] else {"reason": choice["reason"], "code": choice["code"], "decided": True}  # decided: a source that reads, the choice refused


def _earlier(project: Path, source: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The receipt ``carried-cases`` of the run *source*: what it carried into itself, and what those cases rest on — None where it carried nothing."""
    from tools import model_inputs  # up the layers only inside a function: the journal takes this module
    from tools.run_receipts import publication_in  # the owner of the name, not the facade (test_pilot_state_refs: no more references)

    attempt_id = str(source["attempt"]["attempt_id"])
    if publication_in(source["state"], attempt_id, CARRIED_KIND) is None:
        return None
    plan = model_inputs.strict_read(source["run_id"], "batch-plan", lambda: model_records.generator_input(project, source["root"], source["state"], attempt_id, "plan"))
    return model_inputs.strict_read(source["run_id"], CARRIED_KIND, lambda: _recorded_carry(source["root"], attempt_id, source["state"], plan["digest"]))


earlier_of = _earlier  # for a complement, which builds the source of a carry itself


_DECIDED = frozenset({"DOCS_SET", "DOCS_OUTSIDE", "ANSWERS_CHANGED"})  # the refusals of ``cheap_refusal`` the choice would make after the source was read whole


def plan_source(run_root: Path, only: str | None = None, runs: Sequence[Path] | None = None) -> tuple[str | None, str | None]:
    """``(run, None)``: the newest earlier run of the project whose cases the plan of this run carries (:func:`carry_from`); ``(None, reason)``: there
    is none — *reason* is that of the newest earlier run that reads and whose cases the choice refuses, else of the newest that says one; ``(None, None)``: no earlier run, or nothing to say.  Only reads; a run that is
    busy, does not read or carries nothing is passed over, and whatever fails here leaves the ordinary plan.  *only*: that one earlier run; *runs*: the earlier
    runs a caller has searched (:func:`earlier_runs`) already."""
    from tools import model_inputs, run_journal
    from tools.batch_assembly import in_scope_requirements
    from tools.run_store import project_of

    root, said, decided = Path(run_root).resolve(), None, None
    with contextlib.suppress(*_UNREADABLE), run_journal.closure_cache():
        project, state = project_of(root), run_journal.derive_state(root)
        attempt = state["attempts"][-1]
        found = earlier_runs(project, root, only) if runs is None else [path for path in runs if only in (None, path.name)]
        if not found or _of_defect(root):
            return None, None
        if (never := cases_never_carried(root)) is not None:
            return None, say(never)  # nothing is carried into such a run: nothing more is read
        inputs = model_inputs.plan_inputs(root, str(attempt["attempt_id"]), state)
        wanted = in_scope_requirements(inputs["requirements"], {"out_of_scope": inputs["out_of_scope"]})
        own = _own(project, root, state, attempt)
        for path in found:
            with contextlib.suppress(*_UNREADABLE):
                got = carry_from(project, root, state, attempt, path.name, wanted, wait=1.0, own=own)
                if "reason" not in got:
                    return path.name, None
                said = said or str(got["reason"])
                decided = decided or (str(got["reason"]) if got.get("decided") else None)
    return None, decided or said


def _block_digests(blocks: Mapping[str, Any]) -> set[str]:
    return {block["digest"] for row in blocks["requirements"] if row["verbatim"] for block in row["blocks"]}


def requirement_places(run: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """``{requirement of the marking: the prints of its places}`` of a run, those that stand word for word alone, by its receipt ``requirement-blocks``; ``{}`` of a run without one."""
    from tools.run_receipts import publication_in, read_attempt_receipt  # the owner of the receipts

    if publication_in(state, attempt_id, BLOCKS_KIND) is None:
        return {}
    blocks = read_attempt_receipt(run, attempt_id, BLOCKS_KIND, "ARTIFACT_PUBLISHED")["record"]["blocks"]
    return {row["source_requirement_id"]: frozenset(block["digest"] for block in row["blocks"]) for row in blocks["requirements"] if row["verbatim"]}


def _same_ground(project: Path, root: Path, run: Path, own: _Own) -> bool:
    """Whether the earlier *run* stands on the documents of this one: the scan of both took the same (a file of answers aside), or a requirement of it stands word for word here — the prints
    of the blocks name no file, so a document under a new name is found too."""
    from tools.run_journal import derive_state  # the journal takes this module: up the layers only inside a function

    mine = requested_documents(project, root)
    if mine and requested_documents(project, run) == mine:
        return True
    state = derive_state(run)
    theirs = requirement_places(run, str(state["attempts"][-1]["attempt_id"]), state)
    return (blocks := own.blocks()) is not None and bool(_block_digests(blocks) & set().union(*theirs.values()))


def _passed_over(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], run_id: str, wanted: Sequence[Mapping[str, Any]], own: _Own) -> dict[str, str] | None:
    """``{run_id, reason}`` of the newest run with an accepted set that is newer than *run_id*, whose cases are carried, and gives none itself: the newest run is taken or named.  Only a
    run of the same module on the ground of this one (:func:`_same_ground`): in a project led by sections the run of another section is none passed over.  None where there is none, and
    where it could be carried from: the older one was asked for."""
    from tools.accepted_set import read_effective_canonical_if_present  # the set a run published: taken at the call, as in ``_case_count``
    from tools.run_journal import check_kind, derive_state  # the journal takes this module: up the layers only inside a function
    from tools.run_store import read_run  # the owner of the name; the store takes no module above it

    for path in earlier_runs(project, root):
        if path.name == run_id:
            return None
        with contextlib.suppress(*_UNREADABLE):
            with as_recorded(path):
                theirs = derive_state(path)["attempts"][-1]
                if (check_kind(read_run(path)["manifest"]) or theirs.get("module") != attempt.get("module") or not _same_ground(project, root, path, own)
                        or read_effective_canonical_if_present(path, str(theirs["attempt_id"])) is None):
                    continue
            got = carry_from(project, root, state, attempt, path.name, wanted, wait=1.0, own=own)
            return {"run_id": path.name, "reason": str(got["reason"]).removeprefix(f"прогон {path.name}: ")} if "reason" in got else None
    return None


def _taken_from(run_root: Path) -> tuple[str, bool, str | None]:
    """The attempt of the run and where it took its stages from, by its own journal: whether a model stage was asked, the run of the newest such request, None for
    an ordinary one.  A request of the code (an import, a carried batch) is no stage taken or done anew."""
    from tools import run_journal

    state = run_journal.derive_state(run_root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    asked = [row for row in state["events"] if row.get("attempt_id") == attempt_id and row["event_type"] == "MODEL_REQUESTED"]
    for row in reversed(asked):
        request = model_records.read_model_request(run_root, attempt_id, str(row["stage_instance_id"]), str(row["artifact_digest"]))
        if not str(request.get("model_id") or "").startswith("controller:"):
            reuse = request.get("reuse")
            return attempt_id, True, str(reuse["run_id"]) if isinstance(reuse, Mapping) else None
    return attempt_id, False, None


def reuse_advice(run_root: Path, verb: str, stage: str, offer: Mapping[str, Any] | None = None,
                 searched: dict[str, Any] | None = None) -> tuple[str, str | None, str | None]:
    """What ``next`` adds to its command, for the plan with no source the reason it carries nothing (:func:`plan_source`), and the words of a source that was
    left before its review, as ``(flag, reason, note)``;
    the flag: ``--reuse-from`` of the run the suggestion of the scan (``marker_reuse_suggestion``) offers for *stage*, and for the
    plan, where it offers none, the run the plan carries cases from (:func:`plan_source`).  Only the scan searches the earlier runs (its suggestion is
    *offer*); after it the source is the run the journal of this run took its last model stage from, asked again for that run alone, and a stage done
    anew takes no flag on.  *searched*: what a command that asks for several stages of one run keeps between them — the search is made once.  Before any model stage was asked the search is the scan's again.  No source, no flag.  The earlier runs are searched once, for both."""
    from tools import model_inputs
    from tools.command_text import command_token
    from tools.run_store import project_of  # as ``plan_source`` takes it

    found = reason = note = None
    runs: list[Path] | None = None
    if model_records.of_run(run_root):  # its source is the manifest's and the code takes it itself: no flag to add
        return "", None, None
    if verb == "prepare" and model_inputs.reuse_family(stage) is not None:
        with contextlib.suppress(IndexError, KeyError, OSError, TypeError, ValueError):
            searched = {} if searched is None else searched
            if "suggestion" not in searched:  # kept only when the whole search went through: a run that failed to read is asked again
                root = Path(run_root).resolve()
                runs = earlier_runs(project_of(root), root)
                suggestion = offer
                if suggestion is None and runs:
                    attempt_id, asked, source = _taken_from(run_root)
                    suggestion = marker_reuse_suggestion(run_root, attempt_id, only=source, runs=runs) if source else None if asked else marker_reuse_suggestion(run_root, attempt_id, runs=runs)
                searched.update(runs=runs, suggestion=suggestion)
            runs, suggestion = searched["runs"], searched["suggestion"]
            found = (suggestion or {}).get("run_id") if any(row.get("stage") == stage and row.get("by") != "code" for row in (suggestion or {}).get("stages") or []) else None
            note = suggestion.get("left") if found else None
            if note and (cases := suggestion.get("cases")):  # where the cases come from, or why none come
                note = f"{note}; {cases['reason']}"
        if not found and stage == "plan":
            found, reason = plan_source(run_root, runs=runs)
    return (f" --reuse-from {command_token(found)}" if found else ""), reason, note


# ---- what a repeat takes: the verdict ------------------------------------------------------------------------------------------------------

KINDS = ("marker", "cases", "review", "automation")  # what an earlier run gives: the marking, the plan and the batches of cases, the review of them, the autotests
_REVIEW_STAGES = ("tc-reviewer:canonical", "tc-generator:rework-1", "tc-reviewer:rework-1")


def _kind(taken: str, refused: Refusal | None = None, stages: Sequence[Mapping[str, Any]] = (), **details: Any) -> dict[str, Any]:
    return {"taken": taken, "code": refused.code if refused else None, "text": say(refused) if refused else None,
            "details": {**(refused.details if refused else {}), **details}, "stages": list(stages)}


def repeat_verdict(run_root: Path, *, only: str | None = None, attempt_id: str | None = None, runs: Sequence[Path] | None = None) -> dict[str, Any]:
    """What this run takes from the earlier runs of its project — decided once, over one search of them (:func:`earlier_runs`), by the same conditions ``next`` reads
    (:func:`cheap_refusal`) and in the same words (``REASONS``):

    ``{run_id, tried, kinds}`` — ``run_id``: the run whose marker (and what follows it) the scan offers, None where none is; ``tried``: the earlier run the answer is about —
    the one offered, else the newest that fits a carry of groups, else the newest that read —; ``kinds``: of each of ``KINDS`` ``{taken, code, text, details, stages}``,
    ``taken`` — ``all``, ``none``, or ``later``: the inputs differ — an edited document —, or the cases are an older run's: the groups are told by ``next`` once the marking is
    there.  The first run that fits wins; a reason is told only where none does.
    *only*: that one earlier run; *runs*: the earlier runs a caller has searched already."""
    from tools import model_inputs  # up the layers only inside a function
    from tools.run_journal import closure_cache, derive_state  # the same
    from tools.run_store import project_of  # as ``plan_source`` takes it

    root = Path(run_root).resolve()
    with closure_cache():
        project, state = project_of(root), derive_state(root)
        attempt = model_inputs.attempt_of(state, attempt_id) if attempt_id else state["attempts"][-1]
        found = [] if _of_defect(root) else earlier_runs(project, root, only) if runs is None else [path for path in runs if only in (None, path.name)]
        current, pack = model_inputs.marker_inputs(root, state, attempt), model_inputs.skill_pack_digest()

        def read_all() -> Iterator[dict[str, Any]]:  # the earlier runs one after the other, newest first, each read when it is asked for
            for path in found:
                if (read := model_inputs.marker_offer(project, root, state, attempt, path.name, current, pack)) is not None:
                    yield read

        older, reads, offered = read_all(), [], None  # ``older``: the runs not read yet — what the first loop leaves of the generator
        for read in older:
            reads.append(read)
            if read["refusal"] is None:
                if not (read["source"].get("left") or read["source"].get("check")):
                    offered = read
                    break
                if offered is None or offered["source"].get("check") and read["source"].get("left"):  # a run left before the review, then a check of a document: offered only
                    offered = read  # where no run with a review is
        never = cases_never_carried(root) if found else None
        own = _Own(functools.cache(lambda: _frozen_files(project, root, state, attempt, live=True)), lambda: None, lambda: None)  # no marking yet: its documents are told by ``next``

        def carries(read: Mapping[str, Any]) -> Refusal | None:  # the conditions of a carry that need no marking: None — the groups are told after it
            if never is not None:
                return never
            if read["source"].get("check"):
                return reason_for("CHECK_NO_CASES")
            try:
                with as_recorded(read["source"]["root"]):
                    return cheap_refusal(project, root, state, attempt, read["source"], own, documents=False)[0]
            except model_records.ReuseSourceInvalid as error:
                return reason_for("SOURCE_INVALID", text=str(error))

        answered, why, other = offered, None, None
        if offered is not None:
            why = offered["flag"].get("cases")
            # the whole reuse needs the same inputs, the groups of a carry the same code; where the cases of the run are refused — or no carry of its own — ``next`` asks the runs one by one, so does this.
            # Where no case is ever carried (``never``) the reason of the whole reuse stays: the documents are the same, nothing was edited
            for read in itertools.chain(reads, older) if why is not None and never is None else ():
                try:
                    here = carries(read)
                except _UNREADABLE:  # a source that does not read says nothing: the offer of the marker stays
                    continue
                if here is None:
                    why, other = (None, None) if read is offered else (why, read["run_id"])
                    break
                if read is offered and why.code == "INPUTS_DIFFER":
                    why = here
        else:
            for read in reads:
                try:
                    here = carries(read)
                except _UNREADABLE:  # a source that does not read says nothing and the search goes on
                    continue
                if answered is None or here is None:
                    answered, why = read, here
                if here is None:
                    break
        if answered is None:
            why = never
        return _verdict(project, root, attempt, offered, answered, why, other)


def _verdict(project: Path, root: Path, attempt: Mapping[str, Any], offered: dict[str, Any] | None, answered: dict[str, Any] | None, why: Refusal | None,
             other: str | None = None) -> dict[str, Any]:
    """The ``kinds`` of :func:`repeat_verdict` from what the earlier runs said: *offered* the run whose marker is taken, *answered* the run the answer is about, *why* the
    refusal of a carry that needs no marking — None: there is none, the groups are told after it —, *other* the older run whose groups carry where the offered run's cases do not."""
    from tools import model_inputs  # up the layers only inside a function

    rows, flag = (offered["rows"], offered["flag"]) if offered else ([], {})
    marker_refused = answered["refusal"] if answered is not None and offered is None else None
    differences, files = (answered["differences"] if marker_refused is not None else []), None
    if marker_refused is not None and marker_refused.code == "INPUTS_DIFFER" and any(str(row["input"]).startswith("inventory") for row in differences):
        said, files = model_inputs.changed_files(project, root, attempt, answered["source"])  # which files differ is the better words of «входы иные»
        marker_refused = reason_for("INPUTS_DIFFER", **{**marker_refused.details, **({"names": said[2:]} if said else {})})
    by_inputs = marker_refused if offered is None else flag.get("cases")  # the inputs differ: the whole reuse is not, the groups of a carry may be
    by_inputs = by_inputs if by_inputs is not None and by_inputs.code == "INPUTS_DIFFER" else None
    if offered is not None and flag.get("cases") is None:
        taken, said_why = "all", None
    elif other is not None:
        taken, said_why = "later", reason_for("CASES_OF_OTHER_RUN", run=other)
    elif why is None and by_inputs is not None:
        taken, said_why = "later", reason_for("DOC_EDITED_LATER", **by_inputs.details)
    elif why is None and offered is not None and flag["cases"].code == "REVIEW_NOT_ACCEPTED":  # the whole is not repeated, its accepted set is carried from (``_no_set``)
        taken, said_why = "later", reason_for("SET_IN_PART", **flag["cases"].details)
    else:
        taken, said_why = "none", why if why is not None else flag.get("cases")
    marker_rows = [row for row in rows if row["stage"].startswith("context-marker:")]
    review_rows = [row for row in rows if row["stage"] in _REVIEW_STAGES]
    automation_rows = [row for row in rows if row["stage"] == "tc-to-autotest:r1"]
    cases_rows = [row for row in rows if not (row in marker_rows or row in review_rows or row in automation_rows)]
    kinds = {
        "marker": _kind("all" if offered else "none", marker_refused, marker_rows, **({"differences": differences[:_PATHS]} if differences else {}),
                         **({"differences_count": len(differences)} if len(differences) > _PATHS else {}), **({"files": files} if files else {})),
        "cases": _kind(taken, said_why, cases_rows),
        "review": _kind("all" if review_rows else "none", None, review_rows),
        "automation": _kind("all" if automation_rows else "none", flag.get("automation"), automation_rows),
    }
    return {"run_id": offered["run_id"] if offered else None, "tried": answered["run_id"] if answered else None, "kinds": kinds,
            **({"left": True} if offered and offered["source"].get("left") else {})}


# what the offer of a run left before the review says beside its stages (v0.11, В24): no word here calls its cases accepted
LEFT_SAID = "из оставленного прогона, ревью не было: разметка, план и готовые пачки берутся без вызова модели, ревью идёт по всему набору"
LEFT_MARKING_SAID = "из оставленного прогона, ревью не было: разметка берётся без вызова модели"  # no plan of it is offered


def reuse_as_scan_answer(verdict: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`repeat_verdict` as the ``reuse`` of the answer of ``scan``: ``run_id`` and ``stages`` of an offer, else ``source_run_id``, the ``reason`` of the marker and
    its ``differences`` and ``files``; ``cases`` and ``automation`` where those are not offered, each with its ``code``, ``details`` and — for the cases — ``taken``."""
    kinds, tried = verdict["kinds"], verdict["tried"]
    marker = kinds["marker"]
    answer: dict[str, Any] = {"run_id": verdict["run_id"]}
    if verdict.get("left"):
        answer["left"] = LEFT_SAID if kinds["cases"]["stages"] else LEFT_MARKING_SAID
    if verdict["run_id"] is not None:
        answer["stages"] = [row for name in KINDS for row in kinds[name]["stages"]]
    elif tried is None:
        answer.update(reason=REASONS["NO_SOURCE"], code="NO_SOURCE")
    else:
        details = dict(marker["details"])
        answer.update(source_run_id=tried, reason=_line(tried, marker["code"], marker["text"]), code=marker["code"], details={key: value for key, value in details.items() if key not in ("differences", "files")},
                      **{key: details[key] for key in ("differences", "files") if key in details})
    cases = kinds["cases"]
    if cases["code"] and (verdict["run_id"] is not None or cases["code"] != answer.get("code") or cases["taken"] == "later"):
        answer["cases"] = {"reused": False, "taken": cases["taken"], "code": cases["code"], "reason": _line(tried, cases["code"], cases["text"]), "details": cases["details"]}
    if kinds["automation"]["code"]:
        answer["automation"] = {"reused": False, "code": kinds["automation"]["code"], "reason": _line(tried, kinds["automation"]["code"], kinds["automation"]["text"]), "details": kinds["automation"]["details"]}
    return answer


def _line(run_id: str | None, code: str, text: str) -> str:
    return text if run_id is None or code in _OF_THE_RUN else f"прогон {run_id}: {text}"


def _written_by(source: Mapping[str, Any], batch_id: str, earlier: Mapping[str, Any] | None) -> dict[str, Any]:
    """Who wrote the cases of a batch of the source: the run and the model that wrote the batch — those of the run it was first written in, where the
    source carried it itself (*earlier*, its row of the receipt) —, the labels of every generator session that wrote them, a rework included, and the sha256
    of the control words those sessions got (a rework gets none).  A batch the source carried *mixed* was written by its own session too: its request joins
    what it carried (the model after those of the sources, the label and the word beside theirs)."""
    stages = source["stages"]
    request = stages[f"tc-generator:{batch_id}"][0]
    first = earlier["origin"] if earlier is not None else {"run_id": source["run_id"], "model": str(request.get("model_id") or "—"), "labels": [str(request["invocation_id"])],
                                                             "nonces": [str(request["nonce_sha256"])] if request.get("nonce_sha256") else []}
    labels, nonces, model = [*first["labels"]], [*first["nonces"]], first["model"]
    if earlier is not None and earlier.get("kind") == "mixed":
        labels.append(str(request["invocation_id"]))
        nonces.extend([str(request["nonce_sha256"])] if request.get("nonce_sha256") else [])
        own = str(request.get("model_id") or "—")
        model = model if own in model.split(", ") else f"{model}, {own}"
    again = [str(row["invocation_id"]) for stage, (row, _response) in stages.items() if stage.startswith("tc-generator:rework")]
    return {"run_id": first["run_id"], "model": model, "labels": sorted({*labels, *again}), "nonces": list(dict.fromkeys(nonces))}


def carried_batches(project: Path, found: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The batches of the source that hold carried requirements, in the order of its plan: ``{batch, fragment, pairs, case_ids, origin, planned}`` — the batch
    as planned there, the fragment it recorded, its requirements carried (id in the source → id in the new run, in the order of the batch), the cases that
    go (those of the whole carry: a cut takes of them the ones of its requirements), who wrote its cases (``_written_by``) and the whole plan of the source."""
    from tools import model_inputs

    source = found["source"]
    run_id, sroot, state, satt = source["run_id"], source["root"], source["state"], str(source["attempt"]["attempt_id"])
    plan = model_inputs.strict_read(run_id, "batch-plan", lambda: model_records.generator_input(project, sroot, state, satt, "plan"))
    own = {row["batch_id"]: row for row in (found["earlier"] or {}).get("batches", ())}
    pairs = {old: new for group in found["choice"]["carried"] for old, new in group["requirements"].items()}
    carried_ids = frozenset(case_id for group in found["choice"]["carried"] for case_id in group["case_ids"])
    codes = {row["case_id"]: row["code"] for row in found["choice"].get("items", ()) if not row["taken"]}
    wanted = found["choice"].get("needs", {})
    return [{"batch": batch, "fragment": fragment, "pairs": mine, "case_ids": carried_ids, "origin": _written_by(source, batch["batch_id"], own.get(batch["batch_id"])), "planned": plan,
             "dropped": dropped_for_model(fragment, codes),
             "needs": _need_rows({new: wanted[new] for new in mine.values() if new in wanted})}
            for batch, fragment in zip(plan["batches"], found["answers"], strict=True)
            if (mine := {item: pairs[item] for item in batch["owned_source_requirement_ids"] if item in pairs})]


def dropped_for_model(fragment: Mapping[str, Any], codes: Mapping[str, str]) -> list[dict[str, str]]:
    """The cases of a source batch that do not go and that a generator has something to write for: ``{case_id, code}`` — not the ones every requirement of which is removed."""
    return [{"case_id": case["case_id"], "code": codes[case["case_id"]]} for case in fragment["test_cases"] if codes.get(case["case_id"], "CASE_REQ_REMOVED") not in ("CASE_REQ_REMOVED", "CASE_REQ_OUTSIDE")]


def asked_of(rows: Sequence[Mapping[str, Any]], through_with: Mapping[str, Sequence[str]], owned: Collection[str]) -> list[dict[str, Any]]:
    """The rows of ``needs`` a generator can meet: a through case is asked for (``THROUGH`` among the kinds of a requirement) only where the batch holds one of the
    requirements the lost case linked it with (*through_with*, ``carry_plan``), else the kind is left out and a row without a kind is gone.  A requirement the plan does
    not name keeps its rows (a receipt of before)."""
    kept: list[dict[str, Any]] = []
    for row in rows:
        if "kinds" in row and THROUGH in row["kinds"] and row["requirement"] in through_with and not set(through_with[row["requirement"]]) & set(owned):
            kinds = [kind for kind in row["kinds"] if kind != THROUGH]
            if kinds:
                kept.append({**row, "kinds": kinds})
        else:
            kept.append(dict(row))
    return kept


def _need_rows(wanted: Mapping[str, Mapping[str, Sequence[str]]]) -> list[dict[str, Any]]:
    """The rows of ``needs`` of the receipt from ``{requirement: {kinds, creq}}``: a row of kinds a requirement lacks, a row a canonical requirement without a case."""
    rows: list[dict[str, Any]] = []
    for item, lost in wanted.items():
        if lost["kinds"]:
            rows.append({"requirement": item, "kinds": list(lost["kinds"])})
        rows.extend({"creq": name, **({"taken_out": taken[name]} if name in (taken := lost.get("taken_out", {})) else {})} for name in lost["creq"])
    return rows


def _cut(found: Mapping[str, Any], plan: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], row: Mapping[str, Any], batch: Mapping[str, Any],
         receipt: Mapping[str, Any]) -> dict[str, Any]:
    """The fragment of the carried batch *batch* of *plan*, cut from the source batch of *row*, one of *rows* (:func:`carried_batches` of *found*)."""
    numbers = {old: new for item in rows for old, new in item["pairs"].items()}
    return cut_fragment(found["effective"]["document"], row["fragment"], row["pairs"], plan, batch, receipt, numbers,
                        [item["path"] for item in found["blocks"]["documents"]], row["case_ids"], found.get("keep_quotes", False))


def _carried_entry(found: Mapping[str, Any], plan: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], row: Mapping[str, Any],
                   batch: Mapping[str, Any]) -> dict[str, Any]:
    """What the receipt says of *batch*, the carried batch of the new plan cut from the source batch of *row* (:func:`carried_batches`): who wrote it,
    its requirements with their prints, the cases and operations the cut takes from the canon of the source, by id and digest, and the digest of all the
    cut says."""
    owned, carried = list(batch["owned_source_requirement_ids"]), set(row["pairs"].values())
    if not carried <= set(owned):
        raise ValueError(f"пачка {batch['batch_id']} плана держит не те требования, что переносятся из источника")
    fresh = [item for item in owned if item not in carried]
    canon = found["effective"]["document"]
    part = _taken(canon, row["fragment"], row["pairs"], row["case_ids"])
    prints = {item["source_requirement_id"]: requirement_print(item, (found.get("views") or (None, None))[0]) for item in canon["source_requirements"]}
    cut = _cut(found, plan, rows, row, batch, {"digest": batch["context_receipt_digest"]})
    needs = asked_of(row["needs"], found.get("choice", {}).get("through_with", {}), owned)  # a through case is asked for where the batch holds the other requirement of it
    fragment = row["fragment"]
    mixed = bool(fresh or needs or row["dropped"] or "base" in found.get("choice", {}))  # a case of the batch that does not go is its generator's to write again, whatever the
    # requirements say; in a complement every batch is asked for what it lacks
    entry = {"batch_id": batch["batch_id"], "namespace": batch["namespace"], "origin": row["origin"],
             "content": pasted_digest(cut, carried, {case["case_id"] for case in part["cases"]}, {item["capability_id"] for item in part["operations"]}) if mixed else content_digest(cut),
             "requirements": [{"source_requirement_id": new, "carried_from": old, "print": prints[old]} for old, new in row["pairs"].items()],
             "cases": [{"case_id": case["case_id"], "digest": case_digest(case)} for case in part["cases"]],
             "operations": [{"capability_id": item["capability_id"], "digest": json_digest(item)} for item in part["operations"]]}
    if mixed:  # a batch the code answers alone says nothing of these: its bytes are what they were
        entry.update({"kind": "mixed", "fresh": fresh, "dropped": row["dropped"], "needs": needs, "next_numbers": next_numbers(cut, batch["namespace"], held_ids(fragment))})
    return entry


def carried_value(found: Mapping[str, Any], plan: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The value of the receipt ``carried-cases`` for the plan *plan* of this run: the source and what its batches *rows* (:func:`carried_batches`)
    give, each to the batch of the plan that keeps its namespace."""
    source, effective = found["source"], found["effective"]
    batches = {batch["namespace"]: batch for batch in plan["batches"]}
    choice = found["choice"]
    named = choice.get("operation_requirements", {})
    to_check = [{"capability_id": name, "case_ids": list(ids), **({"requirement_ids": list(named[name])} if named.get(name) else {})}
                for name, ids in sorted(choice.get("operations_to_check", {}).items())]
    leaning = choice.get("leaning") or {}
    fewer = [{"requirement": item, "was": was} for item, was in sorted(choice.get("fewer", {}).items())]
    removed = [dict(row) for row in choice.get("removed", ())]
    among = [{"count": row["count"], "of": [dict(item) for item in row["of"]]} for row in choice.get("removed_among", ())]
    outside = [dict(row) for row in choice.get("outside", ())]
    from tools.model_inputs import skill_pack_digest  # the journal takes this module: up the layers only inside a function

    other = found["other_version"] if "other_version" in found else source["pack"] != skill_pack_digest()  # said once, as the plan is published
    return {"source": {"run_id": source["run_id"], "attempt_id": str(source["attempt"]["attempt_id"]), "effective_digest": effective["digest"],
                       "document_digest": effective["document_digest"], "ledger_digest": effective["reviewer_session_digest"],
                       "blocks_digest": found["blocks_digest"]},
            "plan_digest": plan["digest"], "batches": [_carried_entry(found, plan, rows, row, batches[row["batch"]["namespace"]]) for row in rows],
            "affected": choice["affected"], "share": choice["share"], **({"passed_over": dict(found["passed_over"])} if found.get("passed_over") else {}), **({"operations_to_check": to_check} if to_check else {}),
            **({"leaning": leaning} if leaning.get("cases") or leaning.get("operations") or leaning.get("requirements") else {}), **({"fewer": fewer} if fewer else {}),
            **({"changed": list(choice["changed"])} if "changed" in choice else {}), **({"removed": removed} if removed else {}), **({"removed_among": among} if among else {}),
            **({"outside": outside} if outside else {}), **({name: list(choice[name]) for name in ("answered", "waiting", "new_checks") if choice.get(name)}), **({"sections_anew": choice["anew_sections"]} if choice.get("anew_sections") else {}), **({"other_version": True} if other else {})}


def proved_carry(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any]) -> dict[str, Any] | None:
    """The carry of this run proved against its source read anew: ``{carried, found, rows}``; None where its published plan carries nothing.  The whole
    receipt is built again from the source and compared: a changed field of it, a changed case of the source or a source that is none any more is
    MODEL_REUSE_MISMATCH."""
    from tools import run_lock, run_receipts
    from tools.fixes import CLOSE_RUN_FIX

    attempt_id = str(attempt["attempt_id"])
    if run_receipts.publication_in(state, attempt_id, CARRIED_KIND) is None:
        return None
    try:
        plan = model_records.generator_input(project, root, state, attempt_id, "plan")
        recorded = _recorded_carry(root, attempt_id, state, plan["digest"])
        if recorded is None:
            return None
        # a rule the receipt names nothing by was not there yet (before v1.0 the requirement out of the scope was counted as removed, one with an answer as changed, one that waits in part was written
        # anew) or had nothing to say: it is off from the start — a first look with it on may hide one rule behind another (k1, 27.12: 238 of 3875 receipts)
        former = {flag: False for flag, name in (("scoped", "outside"), ("answers_told", "answered"), ("waits", "waiting"), ("rechecked", "new_checks")) if name not in recorded}
        found = carry_from(project, root, state, attempt, recorded["source"]["run_id"], plan["source_requirements"], **former)
        if "reason" in found:
            raise ValueError(found["reason"])
        if "passed_over" in recorded:  # what the search of that time said of a newer run: told to the person, proved by nothing of the source
            found["passed_over"] = recorded["passed_over"]
        found["other_version"] = "other_version" in recorded  # as said then: the package may have been updated since
        rows = carried_batches(project, found)
        if carried_value(found, plan, rows) != recorded:
            found["keep_quotes"] = True  # a receipt written before the questions of a changed line were left out (``cut_fragment``): built from the same source, with them
        if found.get("keep_quotes") and carried_value(found, plan, rows) != recorded:
            raise ValueError(f"квитанция {CARRIED_KIND} не та, что строится по источнику")
    except run_lock.JournalRefusal:  # another command works with one of the two runs: to be repeated, nothing is wrong
        raise
    except (IndexError, KeyError, OSError, TypeError, ValueError) as error:
        said = str(error).partition("; fix: ")[0][:300]  # its own way out would stand before ours, and the family is told by it
        raise model_records.ModelReuseMismatch(f"MODEL_REUSE_MISMATCH: перенесённые кейсы расходятся с источником: {said}; fix: {CLOSE_RUN_FIX}") from error
    return {"carried": recorded, "found": found, "rows": rows}


# ---- a batch that mixes what the code carries with what a model writes -------------------------------------------------------------------

READY_TEXT = 80  # the characters of a text of the file of ready cases: the generator reads the whole ones in the documents and the code
UNMET_SHOWN = 20  # the rows of what the generator did not write that the report data names; the count is whole
_GLUED = (("source_to_canonical_mappings", "source_requirement_id"), ("requirements", "requirement_id"), ("operation_capabilities", "capability_id"), ("test_cases", "case_id"))
_GLUED_NAMES = {"test_cases": "кейсов", "requirements": "канонических требований", "source_to_canonical_mappings": "привязок", "operation_capabilities": "операций"}
_TECHNIQUE_KINDS = frozenset({"EP", "BVA", "DT", "PAIRWISE"})  # the techniques of a case (the schema of the canonical document; ``OTHER`` is none): a kind of these goes in ``technique``, any other in ``categories``


def assign_fresh(order: Sequence[Mapping[str, Any]], home: Mapping[str, str], fits: Callable[[str, list[str]], bool],
                 views: Mapping[str, str] | None = None) -> tuple[dict[str, list[str]], list[str]]:
    """Where the requirements of the new run that the code does not carry are written: ``({namespace: [ids]}, [ids of the ones for a batch of their own])``.
    *order* — the requirements of the new run in their order (``source_requirement_id``, ``provenance``), *home* — each carried one (id in the new run) and the
    namespace of its source batch.  The code cannot tell a requirement edited in place from one put in: either goes to the batch of the carried requirement before
    it in its own document, else of the one after it, none in the document — a batch of its own; so does one that *fits* does not (``fits(namespace, ids)``: the
    batch with these written in it).  No batch is refused for it.  *views*: those of the run of *order* (``run_views``): the document of a requirement cited in a view is its file."""
    ids = [row["source_requirement_id"] for row in order]
    documents = [mark_place(row["provenance"][0], views)[0] if row.get("provenance") else "" for row in order]
    given: dict[str, list[str]] = {}
    rest: list[str] = []
    for at, item in enumerate(ids):
        if item in home:
            continue
        near = next((home[ids[k]] for k in [*range(at - 1, -1, -1), *range(at + 1, len(ids))] if documents[k] == documents[at] and ids[k] in home), None)
        if near is not None and fits(near, [*given.get(near, ()), item]):
            given.setdefault(near, []).append(item)
        else:
            rest.append(item)
    return given, rest


def glue(cut: Mapping[str, Any], answer: Any) -> tuple[Any, list[str]]:
    """The answer of a model for a batch that mixes carried cases with its own, with the carried part *cut* (``cut_fragment``) glued to it — before any check, so what
    is checked is what is recorded.  ``(value, filled)``: the part of the cut first (in its order), then what the answer wrote of its own; a row of the answer that
    carries an id of the cut is the code's — the copy of the same bytes is told (``перенесённое восстановлено ×N``), another text under the same id is told too
    (``модель изменила перенесённое: …``: the person learns the model did not agree), the version of the code stands; the operations written again with the
    same bytes are none of it.  The orders are numbered over the union, the questions and the diagnostics of both kept once, the digest of the cut is dropped
    and the owned requirements are the plan's: the code puts them.  An answer that is no completed object is left to the checks; a row whose id is no text is
    the schema's to refuse.  What of the answer takes an id of the cut with other bytes is refused before this (``occupied_rows``), so that only a copy or a mapping reaches it."""
    if not isinstance(answer, dict) or answer.get("status") != "COMPLETE":
        return answer, []
    value = deepcopy(answer)
    again, changed = 0, {}
    for key, ident in _GLUED:
        mine = value.get(key) if isinstance(value.get(key), list) else []
        ready = {row[ident]: row for row in cut.get(key, ())}
        kept, altered = [], 0
        for row in mine:
            row_id = row.get(ident) if isinstance(row, dict) else None
            if isinstance(row_id, str) and row_id in ready:
                if {name: item for name, item in row.items() if name != "display_order"} != {name: item for name, item in ready[row_id].items() if name != "display_order"}:
                    altered += 1
                elif key != "operation_capabilities":
                    again += 1
                continue
            kept.append(row)
        if altered:
            changed[key] = altered
        glued = [*deepcopy(list(cut.get(key, ()))), *kept]
        value[key] = [{**row, "display_order": place} if key in ("requirements", "test_cases") and isinstance(row, dict) else row for place, row in enumerate(glued, 1)]
    for key in ("diagnostics", "analyst_questions"):
        if key in cut or key in value:
            ours = list(cut.get(key, ()))
            value[key] = [*deepcopy(ours), *(row for row in (value.get(key) if isinstance(value.get(key), list) else []) if row not in ours)]
    if "owned_source_requirement_ids" in cut:
        value["owned_source_requirement_ids"] = list(cut["owned_source_requirement_ids"])  # the plan's: what a model names here is its mistake to make, not a refusal
    value.pop("digest", None)
    return value, [*([f"перенесённое восстановлено ×{again}"] if again else []), *([f"модель изменила перенесённое: {', '.join(f'{_GLUED_NAMES[key]} {changed[key]}' for key in _GLUED_NAMES if key in changed)}; взяты прежние версии"] if changed else [])]


def next_numbers(cut: Mapping[str, Any], namespace: str, held: Iterable[str] = ()) -> dict[str, int]:
    """The numbers the new cases and canonical requirements of a batch are numbered from: one above the highest number the carried part holds under the namespace, or the
    ids *held* — those of the source batch that do not go: a number of them is not taken again."""
    def above(ids: Iterable[Any], prefix: str) -> int:
        found = (re.fullmatch(rf"{prefix}-{re.escape(namespace)}-(\d{{1,9}})", str(item)) for item in ids)  # a number longer than nine digits is no number the code numbers by
        return max((int(match.group(1)) for match in found if match), default=0) + 1

    kept = list(held)
    return {"case": above([*(row.get("case_id") for row in cut.get("test_cases", ())), *kept], "TC"),
            "requirement": above([*(row.get("requirement_id") for row in cut.get("requirements", ())), *kept], "CREQ")}


def held_ids(fragment: Mapping[str, Any]) -> list[str]:
    """The ids of the cases and canonical requirements the source batch *fragment* held: those the code did not carry are not given again, by the file of ready cases and by a refusal alike."""
    return [*(case["case_id"] for case in fragment.get("test_cases", ())), *(item["requirement_id"] for item in fragment.get("requirements", ()))]


def _bare(row: Mapping[str, Any]) -> dict[str, Any]:
    return {name: item for name, item in row.items() if name != "display_order"}


def occupied_rows(cut: Mapping[str, Any], answer: Any, namespace: str, held: Iterable[str] = (), fresh: Iterable[str] = ()) -> list[dict[str, str]]:
    """The rows of ``diagnostics`` for what the *answer* of a generator wrote under an id the carried part *cut* holds, with other bytes: a case, a canonical requirement, an
    operation.  The id is taken: «номер занят перенесённым …; новые — с N» (``next_numbers``) — never swapped for the cut's quietly, which loses what the model wrote.  The
    same bytes are the copy of one (``glue`` restores it); a mapping is no number the model picks; an id that is no text is the schema's to refuse.  *held* — the ids of the source
    batch (``held_ids``): the number named goes past them, as the file's ``next_numbers`` does.  A canonical requirement is taken only where the answer binds a requirement the
    batch must write (*fresh*) to its number: a ready one the answer repeats as the file shows it (the text cut, no provenance) is a repeat — ``glue`` puts the ready one back."""
    if not isinstance(answer, dict) or answer.get("status") != "COMPLETE":
        return []
    first = next_numbers(cut, namespace, held)
    cases, creqs = f"TC-{namespace}-{first['case']:04d}", f"CREQ-{namespace}-{first['requirement']:04d}"
    asked = set(fresh)
    bound = {name for row in answer.get("source_to_canonical_mappings") if isinstance(row, dict) and row.get("source_requirement_id") in asked
             for name in (row.get("canonical_requirement_ids") if isinstance(row.get("canonical_requirement_ids"), list) else ())} if isinstance(answer.get("source_to_canonical_mappings"), list) else set()
    rows: list[dict[str, str]] = []
    for key, ident in _GLUED[1:]:
        ready = {row[ident]: row for row in cut.get(key, ())}
        for place, row in enumerate(answer.get(key) if isinstance(answer.get(key), list) else ()):
            row_id = row.get(ident) if isinstance(row, dict) else None
            if not isinstance(row_id, str) or row_id not in ready or _bare(row) == _bare(ready[row_id]) or (key == "requirements" and row_id not in bound):
                continue
            if key == "operation_capabilities":
                rows.append({"code": "BATCH_CAPABILITY_CONFLICT", "path": f"/{key}/{place}",
                             "message": f"операция {row_id} описана в перенесённой части, а в ответе описана иначе",
                             "fix": f"возьми описание операции {row_id} слово в слово из `operations` файла готовых кейсов (или не описывай её: она уже в наборе); нужна другая — заведи новую с другим `action`"})
            elif key == "test_cases":
                rows.append({"code": "BATCH_ID_CONFLICT", "path": f"/{key}/{place}",
                             "message": f"номер {row_id} занят перенесённым кейсом «{ready[row_id].get('title')}»; новые кейсы — с {cases}",
                             "fix": f"новому кейсу дай номер {cases} или выше (`next_numbers` в файле готовых кейсов); повтор перенесённого — убери строку из ответа: он уже в наборе"})
            else:
                rows.append({"code": "BATCH_ID_CONFLICT", "path": f"/{key}/{place}",
                             "message": f"номер {row_id} занят перенесённым каноническим требованием; новые канонические требования — с {creqs}",
                             "fix": f"новому каноническому требованию дай номер {creqs} или выше (`next_numbers` в файле готовых кейсов); повтор перенесённого — убери строку из ответа: оно уже в наборе"})
    return rows


def refused_with(rows: Sequence[Mapping[str, str]], error: BaseException | None = None) -> Exception:
    """The one refusal of an answer: *rows*, then the diagnostics of *error* — what the check of the fragment found besides —, the code of the first row."""
    from tools.batch_assembly import BatchAssemblyError  # up the layers: the plan takes this module at its top

    every = [*(dict(row) for row in rows), *(getattr(error, "diagnostics", None) or ())]
    count = len(every)
    return BatchAssemblyError(every[0]["code"], every[0]["message"] if count == 1 else f"{every[0]['message']}; всего диагностик {count} — все в diagnostics, у каждой свой fix", every,
                              every[0]["fix"] if count == 1 else f"исправь все {count} диагностик из diagnostics за один заход (у каждой свой fix) и подай фрагмент ещё раз")


def unmet_needs(needs: Sequence[Mapping[str, Any]], fragment: Mapping[str, Any]) -> list[dict[str, str]]:
    """What of *needs* the fragment (the carried part glued to the answer) does not hold: ``{requirement, kind}`` — no case that cites a canonical requirement of
    the requirement has the kind —, ``{creq}`` — no case cites the canonical requirement."""
    of = {row["source_requirement_id"]: set(row["canonical_requirement_ids"]) for row in fragment.get("source_to_canonical_mappings") or ()}
    owners: dict[str, set[str]] = {}
    for item, names in of.items():
        for name in names:
            owners.setdefault(name, set()).add(item)
    cases = [case for case in fragment.get("test_cases") or () if isinstance(case, dict)]
    asked = _asked_in(fragment)  # a canonical requirement asked about needs no case: the generator told to write one may ask instead
    unmet: list[dict[str, str]] = []
    for row in needs:
        if "creq" in row:
            gone = {item["id"] for item in row.get("taken_out", ())}  # the person took them out of the file: they are no case of it
            if row["creq"] not in asked and not any(row["creq"] in case.get("requirement_ids", ()) and case.get("case_id") not in gone for case in cases):
                unmet.append({"creq": row["creq"]})
            continue
        held = frozenset().union(*(_kinds(case) | (frozenset({THROUGH}) if len({item for name in case.get("requirement_ids", ()) for item in owners.get(name, ())}) > 1 else frozenset())
                                   for case in cases if of.get(row["requirement"], set()) & set(case.get("requirement_ids", ()))))
        unmet.extend({"requirement": row["requirement"], "kind": kind} for kind in row["kinds"] if kind not in held)
    return unmet


def unmet_fresh(entry: Mapping[str, Any], fragment: Mapping[str, Any]) -> list[str]:
    """The requirements the generator of a mixed batch must write (``fresh``) none of whose cases is its own: a case of the fragment — not one of those the code pasted — that
    checks a canonical requirement they map to.  A carried case of another requirement does not stand for it."""
    pasted = {row["case_id"] for row in entry.get("cases", ())}
    mapped = {row["source_requirement_id"]: set(row.get("canonical_requirement_ids") or ()) for row in fragment.get("source_to_canonical_mappings") or () if isinstance(row, dict)}
    own = [set(case.get("requirement_ids") or ()) for case in fragment.get("test_cases") or () if isinstance(case, dict) and case.get("case_id") not in pasted]
    asked = _asked_in(fragment)
    return [item for item in entry.get("fresh", ()) if not (mapped.get(item) and mapped[item] <= asked) and not any(mapped.get(item, set()) & checked for checked in own)]


def _asked_in(value: Mapping[str, Any]) -> set[str]:
    """The canonical requirements of a fragment — or of a built document, which lists them — that need no case: asked about."""
    return set(value.get(WITHOUT_CASE) or ()) | set(asked_without_case([row for row in value.get("requirements") or () if isinstance(row, dict)],
                                                                      [case for case in value.get("test_cases") or () if isinstance(case, dict)], value.get("analyst_questions")))


def unmet_rows(unmet: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """The rows of ``diagnostics`` of the refusal of an answer that lacks what was named to its generator: what is missing, and the one way to put it right."""
    rows = []
    for row in unmet:
        if "fresh" in row:
            rows.append({"code": "BATCH_UNCOVERED_REQUIREMENT", "path": "/test_cases",
                         "message": f"у требования {row['fresh']} нет собственного кейса: кейсы с номерами перенесённых не в счёт — они чужие",
                         "fix": f"напиши для {row['fresh']} кейс под новым номером (`next_numbers` в файле готовых кейсов), в `requirement_ids` — его каноническое требование, и подай фрагмент ещё раз"})
            continue
        if "creq" in row:
            rows.append({"code": "BATCH_SEMANTIC_CONFLICT", "path": "/test_cases",
                         "message": f"у канонического требования {row['creq']} нет ни одного кейса: перенесённые кейсы его не проверяют",
                         "fix": f"добавь хотя бы один кейс, где {row['creq']} стоит в `requirement_ids`, и подай фрагмент ещё раз"})
            continue
        if row["kind"] == THROUGH:
            rows.append({"code": "BATCH_SEMANTIC_CONFLICT", "path": "/test_cases",
                         "message": f"у требования {row['requirement']} не осталось сквозного кейса: в прошлом прогоне он был, перенесённые кейсы его не дают",
                         "fix": f"добавь кейс, который проверяет требование {row['requirement']} вместе с другим требованием этой пачки (в `requirement_ids` — канонические требования обоих) "
                                "и подай фрагмент ещё раз"})
            continue
        where = "technique" if row["kind"] in _TECHNIQUE_KINDS else "categories"
        rows.append({"code": "BATCH_SEMANTIC_CONFLICT", "path": "/test_cases",
                     "message": f"у требования {row['requirement']} не осталось кейса вида {row['kind']}: в прошлом прогоне он был, перенесённые кейсы его не дают",
                     "fix": f"добавь для требования {row['requirement']} кейс вида {row['kind']} (в `{where}`) со ссылкой на его каноническое требование в `requirement_ids` и подай фрагмент ещё раз"})
    return rows


def fewer_cases(was: Mapping[str, int], document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The requirements of *was* (``{requirement: how many cases it had}``) that have fewer cases in *document* — an answer glued, a candidate: ``{requirement, was, now}``.
    A case counts for a requirement when it checks a canonical requirement the requirement maps to."""
    of = {row["source_requirement_id"]: set(row["canonical_requirement_ids"]) for row in document.get("source_to_canonical_mappings") or ()}
    cases = [case for case in document.get("test_cases") or () if isinstance(case, dict)]
    rows = [{"requirement": item, "was": count, "now": sum(1 for case in cases if of.get(item, set()) & set(case.get("requirement_ids", ())))} for item, count in sorted(was.items())]
    return [row for row in rows if row["now"] < row["was"]]


def refuse_unmet(unmet: Sequence[Mapping[str, str]]) -> None:
    """The refusal of an answer that lacks what was named to its generator: one error, every row in ``diagnostics`` (``BATCH_SEMANTIC_CONFLICT``)."""
    from tools.batch_assembly import BatchAssemblyError  # up the layers: the plan takes this module at its top

    rows = unmet_rows(unmet)
    count = len(rows)
    raise BatchAssemblyError("BATCH_SEMANTIC_CONFLICT", rows[0]["message"] if count == 1 else f"{rows[0]['message']}; всего диагностик {count} — все в diagnostics, у каждой свой fix", rows,
                             rows[0]["fix"] if count == 1 else f"исправь все {count} диагностик из diagnostics за один заход (у каждой свой fix) и подай фрагмент ещё раз")


def _head(text: Any) -> str:
    """The first ``READY_TEXT`` characters of *text*, «…» after a longer one: the whole texts are in the documents and the code the generator reads anyway."""
    text = str(text or "")
    return text if len(text) <= READY_TEXT else text[:READY_TEXT - 1] + "…"


TAKEN_OUT_NOTE = "человек снял эти кейсы из файла (`why` — причина): напиши новый кейс вместо них и не повторяй снятый как неверный"  # beside a row of ``needs`` with ``taken_out``


def ready_view(cut: Mapping[str, Any], dropped: Sequence[Mapping[str, Any]], needs: Sequence[Mapping[str, Any]], numbers: Mapping[str, int],
               questions: Sequence[Mapping[str, Any]] = (), *, elsewhere: Sequence[Mapping[str, Any]] = (), changed: Sequence[Mapping[str, Any]] = (),
               groups: Sequence[str] = ()) -> dict[str, Any]:
    """The file of ready cases a generator of a mixed batch reads — data, no instruction: the carried part by its headers (the cases without their steps, the texts cut
    to ``READY_TEXT`` but the text of a canonical requirement a case is asked for), the operations — whole: what a case calls it must call as it is described —, those the
    code pastes into the other batches of the plan (*elsewhere*: whole too; to call one the answer copies it word for word) and, of both, those whose line the edit changed
    (*changed*: ``{id, requirements}``; they stay as they were, a new one has another ``action``), the cases of the source batch that do not go (*dropped*: the cases with
    their ``code``) with the reason of the table, what the answer must hold, where the numbers start, and the questions of the source to the analyst that name a
    requirement carried and one that is not (*questions*: not carried with the cut; the generator asks them again or does not), and the names of the groups of parameters the code
    pastes into the other batches (*groups*: a group lives in one batch, so a name of them is no name for this one)."""
    asked = {row["creq"] for row in needs if "creq" in row}
    titles = {case["case_id"]: _head(case.get("title")) for case in cut.get("test_cases", ())}
    wanted = [{**row, "taken_out": [{**item, "title": titles.get(item["id"], "")} for item in row["taken_out"]], "note": TAKEN_OUT_NOTE} if "taken_out" in row else dict(row) for row in needs]
    return {"requirements": [{"id": row["requirement_id"], "text": str(row.get("text") or "") if row["requirement_id"] in asked else _head(row.get("text"))} for row in cut.get("requirements", ())],
            "operations": [dict(row) for row in cut.get("operation_capabilities", ())],
            "cases": [{"id": case["case_id"], "title": _head(case.get("title")), "kinds": sorted(_kinds(case)), "creq": list(case.get("requirement_ids", ()))} for case in cut.get("test_cases", ())],
            "dropped": [{"id": case["case_id"], "title": _head(case.get("title")), "kinds": sorted(_kinds(case)), "creq": list(case.get("requirement_ids", ())),
                         "reason": REASONS[case["code"]]} for case in dropped],
            "needs": wanted, "next_numbers": dict(numbers), **({"questions": [dict(row) for row in questions]} if questions else {}),
            **({"operations_elsewhere": [dict(row) for row in elsewhere]} if elsewhere else {}), **({"operations_changed": [dict(row) for row in changed]} if changed else {}),
            **({"param_groups_elsewhere": list(groups)} if groups else {})}


# ---- a carried batch, answered by the code -------------------------------------------------------------------------------------------------


def carried_listed(root: Path, attempt_id: str, state: Mapping[str, Any], plan_digest: str) -> dict[str, Mapping[str, Any]]:
    """``{batch_id: its row of the receipt carried-cases}`` — the batches of the plan *plan_digest* the code answers alone (whole ones: a mixed batch is asked of
    a model); the journal says it, no label of a request.  A run that carries nothing reads nothing for it."""
    return {batch_id: row for batch_id, row in _listed(root, attempt_id, state, plan_digest).items() if row.get("kind", "whole") == "whole"}


def _receipt_of(root: Path, attempt_id: str, state: Mapping[str, Any]) -> Mapping[str, Any]:
    """The receipt ``carried-cases`` of the published plan of this run; empty where the run carries nothing (nothing else is read then)."""
    from tools.run_receipts import publication_in  # the owner of the name, not the facade (test_pilot_state_refs)
    from tools.run_store import project_of  # as ``plan_source`` takes it

    if publication_in(state, attempt_id, CARRIED_KIND) is None:
        return {}
    return _recorded_carry(root, attempt_id, state, model_records.generator_input(project_of(root), root, state, attempt_id, "plan")["digest"]) or {}


def _rows_of(root: Path, attempt_id: str, state: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every row of the receipt ``carried-cases`` of the published plan of this run; [] where the run carries nothing."""
    return list(_receipt_of(root, attempt_id, state).get("batches", ()))


def _mixed_entry(root: Path, attempt_id: str, state: Mapping[str, Any], batch_id: str) -> Mapping[str, Any] | None:
    """The row of the receipt ``carried-cases`` of *batch_id* where the batch is a mixed one, else None; a run that carries nothing reads nothing for it."""
    return next((row for row in _rows_of(root, attempt_id, state) if row["batch_id"] == batch_id and row.get("kind", "whole") == "mixed"), None)


class Pasted(NamedTuple):
    """The answer of a model with the carried part glued to it: ``value``, what the glue told (``filled``), the rows of the refusal for what the answer wrote under an id
    that is taken (``occupied``) and what the answer is checked against besides (``checks``, the keywords of ``validate_fragment``): the operations (``carried_operations``)
    and the cases (``carried_cases``, by batch) the code pastes into the other batches of the plan — one rule: what the code pastes is judged at the submit of the model."""
    value: Any
    filled: list[str]
    occupied: list[dict[str, str]]
    checks: dict[str, Any]


def paste_checked(root: Path, attempt_id: str, state: Mapping[str, Any], batch_id: str, value: Any) -> Pasted:
    """The answer of a model for the batch *batch_id* with the carried part glued to it where the batch is a mixed one (``glue``; the part is cut anew from the
    source proved whole, once) — before any check of the answer; any other answer as it is."""
    entry = _mixed_entry(root, attempt_id, state, batch_id)
    if entry is None:
        return Pasted(value, [], [], {})
    from tools import complement  # the modules of the review come with it: loaded by a run that complements another

    cut, row, proved = _cut_of(root, attempt_id, batch_id)
    glued, filled = glue(cut, value)
    other = row["batch"]["namespace"]
    beyond = complement.beyond_base_rows(entry, cut, value) if model_records.of_run(root) else []
    return Pasted(glued, filled, [*occupied_rows(cut, value, str(cut["namespace"]), held_ids(row["fragment"]), entry.get("fresh", ())), *beyond],
                  {"carried_operations": pasted_operations(proved, other), "carried_cases": pasted_cases(proved, other)})


def check_needs(root: Path, attempt_id: str, state: Mapping[str, Any], batch_id: str, value: Mapping[str, Any], transport_attempts: Any) -> None:
    """The answer for a mixed batch (the part glued) holds a case of its own for every requirement it must write (``unmet_fresh``: refused on the retry too) and what was
    named to its generator, or it is refused once (``refuse_unmet``); the one retry the stage has (``--transport-attempts 2``, or an answer after any refusal of the stage:
    ``submit --follow`` names no flag) is not refused for the second: what is still missing is said to the reviewer (``unmet_after``) and in the report, the run goes on."""
    entry = _mixed_entry(root, attempt_id, state, batch_id)
    if entry is None:
        return
    if fresh := unmet_fresh(entry, value):  # no retry mends a set that lacks a requirement: the same rule as the coverage of the batch
        rows = unmet_rows([{"fresh": item} for item in fresh])
        raise refused_with(rows)
    if (transport_attempts != 2 and (unmet := unmet_needs(entry.get("needs", ()), value))
            and not stage_refused(root, f"tc-generator:{batch_id}", attempt_id, events=state["events"])):
        refuse_unmet(unmet)


def unmet_after(root: Path, attempt_id: str, state: Mapping[str, Any], document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What the generators of the mixed batches of a run were asked and the set *document* (the candidate, the canonical document) still lacks:
    ``unmet_needs`` of every row of ``needs`` of the receipt, and the requirements that have fewer cases than they had (``fewer_cases``: ``{requirement, was, now}``);
    empty where the run carries nothing."""
    recorded = _receipt_of(root, attempt_id, state)
    return [*unmet_needs([row for entry in recorded.get("batches", ()) for row in entry.get("needs", ())], document),
            *fewer_cases({row["requirement"]: row["was"] for row in recorded.get("fewer", ())}, document)]


def pasted_operations(proved: Mapping[str, Any], skip: str | None = None) -> list[dict[str, Any]]:
    """The operations, whole, the code pastes into the batches of the carry *proved* — those but the batch of the namespace *skip* —, by id."""
    canon = proved["found"]["effective"]["document"]
    found = {item["capability_id"]: item for row in proved["rows"] if row["batch"]["namespace"] != skip
             for item in _taken(canon, row["fragment"], row["pairs"], row["case_ids"])["operations"]}
    return [found[name] for name in sorted(found)]


def pasted_cases(proved: Mapping[str, Any], skip: str | None = None) -> list[dict[str, Any]]:
    """The cases the code pastes into the batches of the carry *proved* but the batch of the namespace *skip*: ``{namespace, test_cases}`` of each, in the order of the plan — what an
    answer is checked against for the names that are the set's, not a batch's (a group of parameters, a setup)."""
    canon = proved["found"]["effective"]["document"]
    return [{"namespace": row["batch"]["namespace"], "test_cases": cases} for row in proved["rows"] if row["batch"]["namespace"] != skip
            and (cases := _taken(canon, row["fragment"], row["pairs"], row["case_ids"])["cases"])]


def pasted_groups(parts: Sequence[Mapping[str, Any]]) -> list[str]:
    """The names of the groups of parameters in *parts* (``pasted_cases``), once each, sorted: the file of ready cases shows them, so that a model takes none."""
    return sorted({case["param_group"] for part in parts for case in part["test_cases"] if "param_group" in case})


def _cut_of(root: Path, attempt_id: str, batch_id: str) -> tuple[dict[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    """``(cut, the row of the source batch, the carry proved)`` of the carried batch *batch_id* of this run, cut anew from the source proved whole (:func:`proved_carry`)."""
    from tools import run_journal
    from tools.run_store import project_of

    project, state = project_of(root), run_journal.derive_state(root)
    proved = proved_carry(project, root, state, next(row for row in state["attempts"] if row["attempt_id"] == attempt_id))
    plan = model_records.generator_input(project, root, state, attempt_id, "plan")
    batch = next(row for row in plan["batches"] if row["batch_id"] == batch_id)
    row = next(row for row in proved["rows"] if row["batch"]["namespace"] == batch["namespace"])
    receipt = model_records.read_context_selection(root, attempt_id, str(batch["context_receipt_digest"]))
    return _cut(proved["found"], plan, proved["rows"], row, batch, receipt), row, proved


def code_fragment(root: Path, attempt_id: str, batch_id: str) -> tuple[dict[str, Any], str]:
    """``(fragment, run id of the source)`` — the answer of the carried batch *batch_id* of this run, cut anew from the source proved whole
    (:func:`proved_carry`); reads only.  Of a mixed batch: the carried part, which :func:`glue` puts before the answer of the model."""
    cut, _row, proved = _cut_of(root, attempt_id, batch_id)
    return cut, proved["found"]["source"]["run_id"]


def ready_file(root: Path, attempt_id: str, state: Mapping[str, Any], batch_id: str) -> dict[str, Any] | None:
    """What the generator of the batch *batch_id* reads of what is ready (:func:`ready_view`); None where the batch is no mixed one."""
    entry = _mixed_entry(root, attempt_id, state, batch_id)
    if entry is None:
        return None
    cut, row, _proved = _cut_of(root, attempt_id, batch_id)
    here = {item["capability_id"] for item in cut.get("operation_capabilities", ())}
    elsewhere = [item for item in pasted_operations(_proved, row["batch"]["namespace"]) if item["capability_id"] not in here]
    touched = {item["capability_id"]: list(item.get("requirement_ids", ())) for item in _receipt_of(root, attempt_id, state).get("operations_to_check", ())}
    changed = [{"id": name, "requirements": touched[name]} for name in sorted(touched) if name in here | {item["capability_id"] for item in elsewhere}]
    codes = {item["case_id"]: item["code"] for item in entry["dropped"]}
    own, carried = {item["requirement_id"] for item in cut["requirements"]}, {old: new for item in _proved["rows"] for old, new in item["pairs"].items()}
    asked = [{**item, "question": _renumbered(item["question"], carried)} for item in row["fragment"].get("analyst_questions", ())
             if set(item["requirement_ids"]) & own and not set(item["requirement_ids"]) <= own]  # one that names a requirement left out as well as one carried
    return ready_view(cut, [{**case, "code": codes[case["case_id"]]} for case in row["fragment"]["test_cases"] if case["case_id"] in codes], entry["needs"], entry["next_numbers"], asked,
                      elsewhere=elsewhere, changed=changed, groups=pasted_groups(pasted_cases(_proved, row["batch"]["namespace"])))


REQUIREMENTS_SHOWN = 10  # the requirements the report names to the human; the rest is counted
CASES_SHOWN = 40  # the numbers of cases the report names to the human, as ranges; the rest is counted
# the part of the name of the second CSV of a repeat (the cases written anew, and no other): short, so its file by the template fits under ``confined_output.LONGEST_BELOW_ROOT``
NEW_ONLY = "новые"
NEW_ONLY_BEFORE = "только-новые"  # the part before v0.11: a run made then has its file under it


def cases_said(count: int) -> str:
    """«1 кейс», «2 кейса», «5 кейсов»."""
    word = "кейс" if count % 10 == 1 and count % 100 != 11 else "кейса" if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14 else "кейсов"
    return f"{count} {word}"


def said_list(items: Sequence[str], limit: int = REQUIREMENTS_SHOWN) -> str:
    """*items* one after another, the first *limit* of them, the rest counted."""
    return ", ".join(items[:limit]) + (f" и ещё {len(items) - limit}" if len(items) > limit else "")


def case_numbers_said(labels: Sequence[str], limit: int = CASES_SHOWN, titles: Mapping[str, str] | None = None) -> str:
    """The numbers of the cases *labels* (``ТК-n``): with their *titles* where they are few, else as ranges, the first *limit* of them, the rest counted."""
    if titles and len(labels) <= TITLED:
        return ", ".join(with_titles(labels, titles))
    return id_ranges(list(labels)[:limit]) + (f" и ещё {len(labels) - limit}" if len(labels) > limit else "")


def requirement_label(row: Mapping[str, Any], documents: int = 1, views: Mapping[str, str] | None = None) -> str:
    """What the human calls a requirement: the number its document gives it («P03», «FR-12.4») where its text starts with one, else its line («строка 47», with the file where
    the run has more than one document).  The ``SREQ-n`` of the package stands in no document of the human's."""
    from tools.build_context import document_labels  # a plain reader of the numbers of a document; the context is not above this module, the import is the one place that reads them

    first = next(iter(str(row.get("text") or "").strip().splitlines()), "").lstrip(" \t>#*-").replace("*", "")  # under the marking of markdown («- **FR-12.4** Текст», «## FR-3», «> P03.») the number is the same
    if found := document_labels(first):
        return found[0]
    path, line = next(((path, line) for path, line in (mark_place(mark, views) for mark in row.get("provenance") or ()) if line is not None), ("", None))
    return "—" if line is None else f"строка {line}" + (f" ({path.rsplit('/', 1)[-1]})" if documents > 1 else "")


def requirement_labels(rows: Sequence[Mapping[str, Any]], views: Mapping[str, str] | None = None) -> dict[str, str]:
    """``{id of the source requirement: requirement_label}`` of *rows*; *views*: those of their run (``run_views``) — the file a requirement cited in a view stands in is named."""
    many = len({mark_place(mark, views)[0] for row in rows for mark in row.get("provenance") or ()}) > 1
    return {row["source_requirement_id"]: requirement_label(row, 2 if many else 1, views) for row in rows}


def old_cases_left(source: Mapping[str, Any], standing: Collection[str], removed: Collection[str]) -> tuple[list[str], list[str]]:
    """The cases of the source set that do not stand in the new one, in its order: ``(gone, replaced)`` — *gone*: every requirement the case checks is among *removed*, nothing
    is written in its place; *replaced*: the others (a requirement it checks is written again, or it checks a requirement that stays too).  *standing*: the ids of the cases carried."""
    owners = _owners(source)
    gone: list[str] = []
    replaced: list[str] = []
    for case in source.get("test_cases") or ():
        if case["case_id"] in standing:
            continue
        (gone if (of := _requirements_of(case, owners)) and of <= set(removed) else replaced).append(case["case_id"])
    return gone, replaced


def earlier_split(source: Mapping[str, Any], recorded: Mapping[str, Any], standing: Collection[str]) -> dict[str, list[str]]:
    """The cases of the earlier set *source* that do not stand, by what the receipt *recorded* says of their requirements: ``{gone, replaced, with_removed, absent}``, and ``outside`` where the run left requirements out of its scope
    (:func:`old_cases_left`, :func:`split_left`) — the requirements the run carried (``carried_from``), those known to be removed and those of which one of several is."""
    removed = {row["id"] for row in recorded.get("removed") or ()}
    gone, left = old_cases_left(source, standing, removed)
    carried = {row["carried_from"] for entry in recorded["batches"] for row in entry["requirements"]}
    aside, stay = {row["id"] for row in recorded.get("outside") or ()}, []
    if aside:  # of the cases left, those whose requirements stand in the document and only the scope of the run left out: nothing replaces them, nothing is wrong with them
        owners = _owners(source)
        stay = [case["case_id"] for case in source["test_cases"] if case["case_id"] in set(left) and (of := _requirements_of(case, owners)) & aside and of <= aside | carried]
        left = [case_id for case_id in left if case_id not in set(stay)]
    replaced, with_removed, absent = split_left(source, left, removed, carried | aside, {item["id"] for row in recorded.get("removed_among") or () for item in row["of"]})
    return {"gone": gone, "replaced": replaced, "with_removed": with_removed, "absent": absent, **({"outside": stay} if stay else {})}


def _owners(source: Mapping[str, Any]) -> dict[str, set[str]]:
    """``{canonical requirement → the source requirements it stands for}`` of a set."""
    owners: dict[str, set[str]] = {}
    for mapping in source.get("source_to_canonical_mappings") or ():
        for name in mapping["canonical_requirement_ids"]:
            owners.setdefault(name, set()).add(mapping["source_requirement_id"])
    return owners


def _requirements_of(case: Mapping[str, Any], owners: Mapping[str, set[str]]) -> set[str]:
    """The source requirements a case checks."""
    return set().union(*(owners.get(name, set()) for name in case.get("requirement_ids", ())))


def split_left(source: Mapping[str, Any], left: Sequence[str], removed: Collection[str], carried: Collection[str], unsure: Collection[str] = ()) -> tuple[list[str], list[str], list[str]]:
    """The cases *left* of the earlier set (the second of :func:`old_cases_left`) by what the new set holds in their place, each in the order of *left*: ``(replaced, with_removed,
    absent)``.  *replaced*: a requirement of the case is written again (it is not carried, not removed, not in doubt) — the new cases stand where it stood; *with_removed*: its
    requirements are carried or removed and one is removed — nothing is written in its place; *absent*: the rest (its requirements stand, or one is of those of which one is gone and
    which one is not known): the code knows that the case is not in the new set and nothing else."""
    owners, by_case = _owners(source), {case["case_id"]: case for case in source.get("test_cases") or ()}
    replaced: list[str] = []
    with_removed: list[str] = []
    absent: list[str] = []
    for case_id in left:
        of = _requirements_of(by_case[case_id], owners)
        if of - set(carried) - set(removed) - set(unsure):
            replaced.append(case_id)
        elif not of & set(unsure) and of & set(removed):
            with_removed.append(case_id)
        else:
            absent.append(case_id)
    return replaced, with_removed, absent


def new_case_ids(document: Mapping[str, Any], listed: Collection[tuple[str, str]]) -> list[str]:
    """The ids of the cases of *document* that are not carried — the receipt names a carried case by ``(id, digest)`` — in its order: what was written anew."""
    return [case["case_id"] for case in document["test_cases"] if (case["case_id"], case_digest(case)) not in listed]


def new_only_name(document: Mapping[str, Any], count: int, part: str = NEW_ONLY) -> str:
    """The name of the second CSV: beside the CSV of the set, the cases written anew, *count* of them."""
    return f"{document['document_id']}.r{document['revision']}.zephyr-scale.{part}-{count}.csv"


def new_only_path(folder: Path, document: Mapping[str, Any], count: int) -> Path:
    """The second CSV of *count* cases in *folder*: under the name of a run made before v0.11 where something lies under it, else under today's name."""
    before = folder / new_only_name(document, count, NEW_ONLY_BEFORE)
    return before if os.path.lexists(before) else folder / new_only_name(document, count)


def new_only_csv(document: Mapping[str, Any], ids: Sequence[str], profile: str, naming: tuple[str, str] | None, setup_shown: bool = False, *, mode_b: bool = False) -> bytes:
    """The CSV of *document* with the cases *ids* alone, as the CSV of the set renders them."""
    from tools.case_projections import render_zephyr_csv_validated  # the files of a set are above this module: up the layers only inside a function

    return render_zephyr_csv_validated({**document, "test_cases": [case for case in document["test_cases"] if case["case_id"] in set(ids)]}, profile, naming, setup_shown=setup_shown, mode_b=mode_b).payload


def _receipt_on_disk(root: Path, attempt_id: str) -> bool:
    """Whether the file of the receipt ``carried-cases`` of the attempt is on the disk."""
    from tools.run_receipts import receipt_target  # the owner, taken where it is read

    try:
        return receipt_target(Path(root), attempt_id, CARRIED_KIND).is_file()
    except (OSError, ValueError):
        return False


def taken_whole(steps: Sequence[Mapping[str, Any]]) -> str | None:
    """The run whose set of cases a run took whole — every step of the generator and of the review answered from it, with no model call, and from one run; else None.  A batch written anew or a
    review asked again may make another set, and then the CSV is a new one.  *steps*: ``{stage, by, reused_from}`` of the model calls (the report) or of the requests (``whole_set_source``)."""
    steps = [row for row in steps if str(row["stage"]).startswith(("tc-generator:", "tc-reviewer:"))]
    sources = {str(row.get("reused_from") or "") for row in steps}
    taken = any(str(row["stage"]).startswith("tc-generator:") for row in steps) and any(str(row["stage"]).startswith("tc-reviewer:") for row in steps)
    return next(iter(sources)) if taken and len(sources) == 1 and "" not in sources and all(row.get("by") == "reuse" for row in steps) else None


def carried_from(root: Path, attempt_id: str, state: Mapping[str, Any]) -> tuple[str, dict[str, str]] | None:
    """``(the earlier run, {case id → the digest of the case as this run carried it})`` of a run that carries cases: what a choice of cases of that run applies to; None
    where the run carries nothing."""
    from tools.run_store import project_of  # the store of the runs: the same

    if not carries(root, attempt_id, state):
        return None
    recorded = _recorded_carry(root, attempt_id, state, model_records.generator_input(project_of(root), root, state, attempt_id, "plan")["digest"])
    if recorded is None:
        return None
    return str(recorded["source"]["run_id"]), {row["case_id"]: row["digest"] for batch in recorded["batches"] for row in batch["cases"]}


def of_another_version(root: Path, attempt_id: str) -> bool:
    """Whether the receipt ``carried-cases`` of the run says its source was made by another version of the package. For a line a person reads, of an accepted set, whose carry is
    proved where its cases are taken: the file is read as it lies, the journal is not — the commands of a repeat read it no more for this; False where there is no such file or it does not read."""
    from tools.run_receipts import receipt_target  # the owner, taken where it is read

    try:
        return "other_version" in json.loads(receipt_target(Path(root), attempt_id, CARRIED_KIND).read_bytes())["carried"]
    except (IndexError, KeyError, OSError, TypeError, ValueError):
        return False


def whole_set_source(root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """:func:`taken_whole` of a run from its journal (*state*): the last request of each step of the generator and of the review says whether its answer is an earlier run's.  The review is looked at
    first: a run whose review was asked of a model — most runs — is no repeat of the whole set, and that is one request read."""
    from tools.run_store import project_of  # the store of the runs: the same

    last: dict[str, str] = {}
    for event in state["events"]:
        if event.get("event_type") == "MODEL_REQUESTED" and event.get("attempt_id") == attempt_id and str(event.get("stage_instance_id")).startswith(("tc-generator:", "tc-reviewer:")):
            last[str(event["stage_instance_id"])] = str(event["artifact_digest"])
    review = "tc-reviewer:canonical"

    def step(stage: str) -> dict[str, Any]:
        try:
            reuse = read_model_request_with_state(project_of(root), root, state, attempt_id, stage, last[stage]).get("reuse")
        except (KeyError, OSError, TypeError, ValueError):
            reuse = None
        return {"stage": stage, "by": "reuse" if isinstance(reuse, Mapping) else "model", "reused_from": reuse.get("run_id") if isinstance(reuse, Mapping) else None}

    if review not in last or step(review)["by"] != "reuse":
        return None
    return taken_whole([step(stage) for stage in last])


def carries(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> bool:
    """Whether the attempt published the receipt ``carried-cases``.  A run that carries nothing — most runs — has no such file: it is looked for on the disk first, and the journal is
    read (*state*, or the one of the run) only where the file is, so the commands of a run that carries nothing read no more than they did."""
    if not _receipt_on_disk(root, attempt_id):
        return False
    from tools.run_journal import derive_state  # the journal of a run is above this module: up the layers only inside a function
    from tools.run_receipts import publication_in  # the owner of the receipts

    return publication_in(state if state is not None else derive_state(Path(root)), attempt_id, CARRIED_KIND) is not None


def carry_state(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> Mapping[str, Any] | None:
    """The state of the run for what asks of the carry after: *state* where given; else, where the receipt ``carried-cases`` of the attempt is on the disk, the state of the run, read
    once — so that :func:`carries` and :func:`earlier_run_said` do not read the journal each for itself; None where the run carries nothing (its journal is not read for it)."""
    if state is not None:
        return state
    if not _receipt_on_disk(root, attempt_id):
        return None
    from tools.run_journal import derive_state  # the journal of a run is above this module: up the layers only inside a function

    return derive_state(Path(root))


def written_anew(root: Path, attempt_id: str, effective: Mapping[str, Any]) -> list[str] | None:
    """The ids of the cases of *effective* that a run which carries cases wrote anew — not those the receipt ``carried-cases`` names by id and digest — in the order of the set: the cases of the second CSV
    and of the file by the template of Zephyr built from it.  None where the run carries nothing, the receipt is for another plan or nothing was written anew."""
    from tools.run_journal import derive_state  # the journal of a run is above this module: the same
    from tools.run_store import project_of  # the store of the runs: the same

    if not carries(root, attempt_id):
        return None
    state = derive_state(root)
    recorded = _recorded_carry(root, attempt_id, state, model_records.generator_input(project_of(root), root, state, attempt_id, "plan")["digest"])
    if recorded is None:
        return None
    return new_case_ids(effective, {(case["case_id"], case["digest"]) for row in recorded["batches"] for case in row["cases"]}) or None


def write_new_only_bound(root: Path, attempt_id: str, effective: Mapping[str, Any], profile: str, naming: tuple[str, str] | None, setup_shown: bool = False) -> tuple[Path, str] | None:
    """The second CSV of a repeat that carries, beside the CSV of the set: only the cases of *effective* written anew (by the id and digest the receipt ``carried-cases`` names), in the
    folder of the set, created once — the same bytes again are the file that is there.  None where the run carries nothing or nothing was written anew; ``(path, digest of its bytes)`` where it is:
    the digest the effective set names (``new_only_sha256``), as it names ``csv_sha256`` of the first file."""
    from tools.confined_output import create_confined_bytes_exclusive  # the files of a set are above this module: the same
    from tools.orchestrate_test_case_revision import published_dir  # the review is above this module: up the layers only inside a function
    from tools.run_store import project_of  # the store of the runs: the same

    ids = written_anew(root, attempt_id, effective)
    if not ids:
        return None
    from tools.orchestrate_test_case_revision import run_mode_b  # the same

    target = new_only_path(published_dir(root), effective, len(ids))
    data = new_only_csv(effective, ids, profile, naming, setup_shown, mode_b=run_mode_b(root, attempt_id))
    create_confined_bytes_exclusive(project_of(root), root, target, data)
    return target, "sha256:" + hashlib.sha256(data).hexdigest()


def write_new_only(root: Path, attempt_id: str, effective: Mapping[str, Any], profile: str, naming: tuple[str, str] | None, setup_shown: bool = False) -> Path | None:
    """:func:`write_new_only_bound` for the caller that wants the path alone."""
    written = write_new_only_bound(root, attempt_id, effective, profile, naming, setup_shown)
    return None if written is None else written[0]


def new_only_changed(bundle: Mapping[str, Any], data: bytes) -> bool:
    """Whether the second CSV (*data*) is another file than the one the package wrote: the bundle receipt of the effective set names its digest.  A set of the release before names none, and then
    nothing is told — it reads as it did."""
    named = bundle.get("new_only_sha256")
    return isinstance(named, str) and "sha256:" + hashlib.sha256(data).hexdigest() != named


def new_only_file_changed(root: Path, attempt_id: str, path: Path, state: Mapping[str, Any] | None = None) -> bool:
    """Whether the file *path* of a run is a second CSV that is not the one its effective set names; False where the set does not read, names none or the file is not there.  With the *state*
    of the journal the caller holds, the set is read against it and the journal is not read once more."""
    from tools.accepted_set import read_effective_canonical_if_present, read_effective_canonical_with_state  # the set a run published: taken at the call, as in ``_case_count``
    from tools.run_store import project_of  # the store of the runs: the same

    try:
        record = read_effective_canonical_if_present(root, attempt_id) if state is None else read_effective_canonical_with_state(project_of(root), root, state, attempt_id)
        data = read_confined_bytes(project_of(root), root, path)
    except (KeyError, OSError, TypeError, ValueError):
        return False
    return record is not None and data is not None and new_only_changed(record["effective_bundle_receipt"], data)


def paraphrase_counts(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, int] | None:
    """Of the requirements of the marking of this run, how many stand word for word on a line of their document (``verbatim``) and how many there are (``total``), from its receipt
    ``requirement-blocks``: what the next repeat can carry is that.  The journal is the one the report holds (*state*).  None where the run has no such receipt or it does not read."""
    from tools.run_receipts import read_attempt_receipt_with_state  # the owner, taken where it is read
    from tools.run_store import run_root_of  # the owner, taken where it is read

    try:
        project, run = run_root_of(root)
        rows = read_attempt_receipt_with_state(project, run, state, attempt_id, BLOCKS_KIND, "ARTIFACT_PUBLISHED")["record"]["blocks"]["requirements"]
        return {"verbatim": sum(1 for row in rows if row["verbatim"] or any(is_answers_file(block["path"]) for block in row["blocks"])), "total": len(rows)}  # an answer written in is no retelling
    except (KeyError, OSError, TypeError, ValueError):
        return None


def report_facts(root: Path, attempt_id: str, state: Mapping[str, Any], accepted: Mapping[str, Any] | None,
                 taken_out: Callable[[Path, Path], tuple[Mapping[str, str], Collection[str]]]) -> dict[str, Any] | None:
    """What the report says of a carry: of the cases of the accepted set *accepted*, how many stand as carried (by the id and digest the receipt
    carried-cases names), from which run and written by which models, the requirements the carry found changed (``affected``), the ids of the cases written anew
    (``anew``), ``operation_cases`` — how many of the carried cases call an operation whose line the edit changed —, ``fewer`` and ``fewer_count`` — the requirements that
    have fewer cases than they had (``fewer_cases``) — and, where the generator of a mixed batch was asked for what the carry lost and the set still lacks it, ``unmet`` — the rows
    (``unmet_needs``, at most ``UNMET_SHOWN``) and ``unmet_count`` — the records of this run; the earlier run is read only for what the human needs of its set (``_earlier_facts``: the file of its
    document of cases and the numbers of its cases) and nothing of it where it does not read; None for a run that carries nothing, or without an accepted set.
    *taken_out*: ``case_selection.taken_out``, given by the caller — the choice of a person stands above this module."""
    from tools.orchestrate_test_case_revision import shown_numbers  # the review is above this module: up the layers only inside a function
    from tools.run_receipts import publication_in  # the owner of the receipts: the facade is not reached for more often (test_pilot_state_refs)
    from tools.run_store import project_of

    if accepted is None or publication_in(state, attempt_id, CARRIED_KIND) is None:
        return None
    try:
        recorded = _recorded_carry(root, attempt_id, state, model_records.generator_input(project_of(root), root, state, attempt_id, "plan")["digest"])
        if recorded is None:
            return None
        listed = {(case["case_id"], case["digest"]): row for row in recorded["batches"] for case in row["cases"]}
        rows = [listed[key] for case in accepted["test_cases"] if (key := (case["case_id"], case_digest(case))) in listed]
        anew = [case["case_id"] for case in accepted["test_cases"] if (case["case_id"], case_digest(case)) not in listed]
    except (KeyError, OSError, TypeError, ValueError):
        return None
    unmet = unmet_needs([row for entry in recorded["batches"] for row in entry.get("needs", ())], accepted)
    fewer = fewer_cases({row["requirement"]: row["was"] for row in recorded.get("fewer", ())}, accepted)
    standing = {case["case_id"] for case in accepted["test_cases"] if (case["case_id"], case_digest(case)) in listed}  # the cases carried keep their ids
    carried_ids = {case_id for case_id, _digest in listed} - standing  # carried, and written over by the round of rework: the id is the same, the case is not
    called = len({case_id for row in recorded.get("operations_to_check", ()) for case_id in row["case_ids"] if case_id in standing})  # carried cases whose operation's line changed
    try:  # the person finds a case by the number of the document of cases — the ids of the package are in the record, not in the text
        numbers = shown_numbers(root, attempt_id, accepted)
        labels = list(dict.fromkeys(f"ТК-{numbers[case_id]}" for case_id in anew))
        titled = {label: title for label, title in titles_by_number(accepted, numbers).items() if label in labels}
    except (KeyError, OSError, TypeError, ValueError):
        numbers, labels, titled = {}, None, {}  # the line says how many were written anew, not which
    mended = {case["case_id"]: f"ТК-{numbers[case['case_id']]}" for case in accepted["test_cases"] if case["case_id"] in carried_ids and case["case_id"] in numbers}
    named = requirement_labels(accepted["source_requirements"], run_views(root))  # the requirements as the document of the human numbers them, never as the package
    owner = {name: item for item, row in ((row["source_requirement_id"], row) for row in accepted.get("source_to_canonical_mappings") or ()) for name in row["canonical_requirement_ids"]}
    fewer = [{**row, "id": row["requirement"], "requirement": named.get(row["requirement"], row["requirement"])} for row in fewer]  # the id stays beside the label: the report names the requirement as the page does
    unmet = [{"creq": f"пункт требования {named.get(owner.get(row['creq']), '—')}", **({"id": owner[row["creq"]]} if row["creq"] in owner else {})} if "creq" in row
             else {**row, "id": row["requirement"], "requirement": named.get(row["requirement"], row["requirement"])} for row in unmet]
    changed = [item for item in recorded.get("changed", recorded["affected"]) if item in named]
    asked = [named[item] for item in changed]
    return {"run_id": recorded["source"]["run_id"], "cases": len(accepted["test_cases"]), "carried": len(rows), "affected": list(recorded["affected"]), "anew": anew,
            **({"anew_labels": labels} if labels is not None else {}), **({"titles": titled} if titled and len(titled) <= TITLED else {}), "models": ", ".join(dict.fromkeys(row["origin"]["model"] for row in rows or recorded["batches"])),
            **({"operation_cases": called} if called else {}), **({"fewer": fewer[:UNMET_SHOWN], "fewer_count": len(fewer)} if fewer else {}),
            **({"unmet": unmet[:UNMET_SHOWN], "unmet_count": len(unmet)} if unmet else {}), "changed": asked, "changed_ids": changed,
            **({"passed_over": passed_over_said(Path(project_of(root)), recorded["passed_over"], str(recorded["source"]["run_id"]))} if recorded.get("passed_over") else {}),
            **({"other_version": True} if "other_version" in recorded else {}), **({"new_checks": [named[item] for item in recorded["new_checks"] if item in named]} if "new_checks" in recorded else {}),
            **({"properties": edited} if (edited := _edited_said(root, attempt_id, state, recorded)) else {}),
            **_set_facts(root, accepted, numbers, len(anew), attempt_id, state), **_earlier_facts(root, recorded, standing, taken_out, mended, _not_written(root, attempt_id, state, accepted))}


def _blocks_file(run: Path, attempt_id: str) -> Mapping[str, Any]:
    """The receipt ``BLOCKS_KIND`` of the run *run* as its file holds it."""
    from tools.run_receipts import receipt_target  # the owner, taken where it is read

    return json.loads(receipt_target(run, attempt_id, BLOCKS_KIND).read_bytes())


def recorded_blocks(run: Path, attempt_id: str) -> Mapping[str, Any] | None:
    """What the run *run* recorded of the places of its requirements (``requirement_blocks``); None where that does not read."""
    try:
        return _blocks_file(run, attempt_id)["blocks"]
    except (KeyError, OSError, TypeError, ValueError):
        return None


def _edited_said(root: Path, attempt_id: str, state: Mapping[str, Any], recorded: Mapping[str, Any]) -> list[str]:
    """``properties_said`` of this run against the run it carried from (*recorded*: its receipt ``carried-cases``); nothing where the source receipt is not the one it names.  A line of the report
    and nothing more: the two receipts are not proved against their journals again, which the report has read as often as it may."""
    from tools.run_store import project_of  # as ``plan_source`` takes it

    try:
        source = Path(project_of(root)) / ".pilot-runs" / str(recorded["source"]["run_id"])
        held = _blocks_file(source, str(recorded["source"]["attempt_id"]))
        pages = run_pages(root, attempt_id, state)
        if pages is None or held["digest"] != recorded["source"]["blocks_digest"]:
            return []
        mine = requirement_blocks(*pages)
        return properties_said(property_edits(held["blocks"], mine), mine)
    except (KeyError, OSError, TypeError, ValueError):
        return []


def _set_facts(root: Path, accepted: Mapping[str, Any], numbers: Mapping[str, int], anew: int, attempt_id: str | None = None, state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The files of the set the human loads: the CSV of the whole set and its cases, and the second CSV where something was written anew (and where the file lies in the run);
    ``csv_numbers`` — the numbers the document of cases gives them, said where they are fewer than the cases (a group of parameters is one number)."""
    from tools.orchestrate_test_case_revision import published_dir  # the review is above this module: up the layers only inside a function

    name, full = new_only_name(accepted, anew), f"{accepted['document_id']}.r{accepted['revision']}.zephyr-scale.csv"
    try:
        folder = published_dir(root)
        name = new_only_path(folder, accepted, anew).name
        lies, there = anew > 0 and (folder / name).is_file(), (folder / full).is_file()
    except OSError:
        lies = there = False
    changed = bool(lies and attempt_id and new_only_file_changed(root, attempt_id, folder / name, state))  # not the file the package wrote: not offered, and the report says so
    return {**({"csv_file": full} if there else {}), "csv_cases": len(accepted["test_cases"]), "new_cases": anew,  # no file of the set in the folder: no word of what to load of it
            **({"csv_numbers": len(set(numbers.values()))} if numbers else {}), **({"new_file": name} if lies and not changed else {}), **({"new_changed": name} if changed else {})}


def _not_written(root: Path, attempt_id: str, state: Mapping[str, Any], accepted: Mapping[str, Any]) -> Callable[[Mapping[str, str]], set[str]]:
    """``{id: text}`` of requirements the carry counts removed → those of them the documents of this run still hold and no record of it does: not told removed."""
    return lambda texts: still_written(root, attempt_id, state, texts, accepted.get("source_requirements") or ()) or set()


def _earlier_facts(root: Path, recorded: Mapping[str, Any], standing: Collection[str],
                   taken_out: Callable[[Path, Path], tuple[Mapping[str, str], Collection[str]]], mended: Mapping[str, str] | None = None,
                   not_written: Callable[[Mapping[str, str]], set[str]] = lambda _texts: set()) -> dict[str, Any]:
    """What the human needs of the set of the earlier run, read from the run itself (its set, its numbers): the file of its document of cases, the numbers of its cases that do
    not stand — ``gone`` (the requirements are gone), ``replaced`` (written again) — and the removed requirements by their labels.  Nothing of it where that run does not read.
    *mended* — the cases carried and then put right by the rework, with their numbers here: ``mended`` and, where the person took the new one out, ``mended_out``, each an earlier case and its new number.
    A case the person took out there is not in force: ``taken_out`` — in no file to load, so nothing is asked about it —, ``taken_out_loaded`` — out of the scope, an earlier file held it."""
    from tools.accepted_set import read_effective_canonical  # the set a run published: taken at the call, a test patches it through the facade
    from tools.orchestrate_test_case_revision import published_dir, shown_numbers  # the review is above this module: the same
    from tools.run_store import project_of  # the store of the runs: the same

    removed_rows, among_rows = list(recorded.get("removed") or ()), list(recorded.get("removed_among") or ())

    def said(names: Mapping[str, str], kept: Collection[str] = ()) -> dict[str, Any]:
        """The removed requirements by the labels of their document (*names*; where the earlier run does not read: by the start of the text) — those known to be gone, and those of which some are."""
        def label(row: Mapping[str, Any]) -> str:
            return names.get(row["id"]) or (found if (found := requirement_label({"text": row["text"]})) != "—" else f"«{row['text'][:30]}…»")

        gone, there = [row for row in removed_rows if row["id"] not in kept], [row for row in removed_rows if row["id"] in kept]
        return {**({"removed": [label(row) for row in gone]} if gone else {}), **({"unnamed": [label(row) for row in there]} if there else {}),
                **({"outside": [label(row) for row in recorded["outside"]]} if recorded.get("outside") else {}),
                **({"removed_among": [{"count": row["count"], "of": [label(item) for item in row["of"]]} for row in among_rows]} if among_rows else {})}

    shown = said({})
    project = Path(project_of(root))
    source = project / ".pilot-runs" / recorded["source"]["run_id"]
    day = ended_on(project, source)  # the earlier set is told apart from this one by its run and the day it ended: its file has this one's name
    shown = {**shown, **({"previous_day": day} if day else {})}
    try:
        satt = str(recorded["source"]["attempt_id"])
        with as_recorded(source):
            document = read_effective_canonical(source, satt)["document"]
            before = shown_numbers(source, satt, document)
        base = f"{document['document_id']}.r{document['revision']}"
        cases = earlier_split(document, recorded, standing)
        dropped, never = taken_out(project, source)
        out = {"taken_out": [case_id for ids in cases.values() for case_id in ids if case_id in never],
               "taken_out_loaded": [case_id for case_id in cases.get("outside", ()) if case_id in dropped and case_id not in never]}
        cases = {kind: [case_id for case_id in ids if case_id not in (dropped if kind == "outside" else never)] for kind, ids in cases.items()}
        put_right = [case_id for ids in cases.values() for case_id in ids if case_id in (mended or {})]
        cases = {kind: [case_id for case_id in ids if case_id not in put_right] for kind, ids in cases.items()}
        kept = not_written({row["source_requirement_id"]: row["text"] for row in document["source_requirements"] if row["source_requirement_id"] in {one["id"] for one in removed_rows}})
        shown = {key: value for key, value in shown.items() if key != "removed"}
        shown = {**shown, **said(requirement_labels(document["source_requirements"], run_views(source)), kept)}
        titles = {case["case_id"]: case["title"] for case in document["test_cases"]}
        if aside := cases.pop("outside", None):
            shown["outside_cases"] = [f"ТК-{before[case_id]}" for case_id in aside]
        shown = {**shown, **{key: [dropped[case_id] for case_id in titles if case_id in ids] for key, ids in out.items() if ids}}
        if put_right:
            out_here = taken_out(project, root)[0]
            for key, ids in (("mended", [item for item in put_right if item not in out_here]), ("mended_out", [item for item in put_right if item in out_here])):
                shown = {**shown, **({key: [f"ТК-{before[item]} → {(mended or {})[item]}" for item in ids]} if ids else {})}
        labels = lambda ids: list(dict.fromkeys(f"ТК-{before[case_id]}" for case_id in ids))  # noqa: E731  (a case of a group has the number of its group)
        folder = published_dir(source)
        file = next((f"{base}{suffix}" for suffix in (".html", ".md") if (folder / f"{base}{suffix}").is_file()), None)
        said_kinds = {kind: labels(ids) for kind, ids in cases.items() if ids}
        named = titles_by_number(document, before)
        few = {label: named[label] for kind in said_kinds.values() if len(kind) <= TITLED for label in kind if label in named}
        return {**({"previous_file": file} if file else {}), **said_kinds, **({"previous_titles": few} if few else {}), **shown}
    except (KeyError, OSError, TypeError, ValueError):
        return shown


def ended_on(project: Path, run: Path) -> str | None:
    """``дд.мм.гггг`` — the day of the last line of the journal of *run* (``observed_at``) by the clock of the person: the day that run ended; None where its journal does not read."""
    try:
        data = read_confined_bytes(project, run, run / "events.jsonl")
        last = next(line for line in reversed((data or b"").decode("utf-8").splitlines()) if line.strip())
        year, month, day = local_day(str(json.loads(last)["observed_at"])).split("-")
    except (KeyError, OSError, StopIteration, TypeError, ValueError):
        return None
    return f"{day}.{month}.{year}" if (year + month + day).isdigit() and (len(year), len(month), len(day)) == (4, 2, 2) else None


def _accepted_runs(project: Path, root: Path) -> Iterator[tuple[Path, Mapping[str, Any], str, dict[str, Any], dict[Any, Any]]]:
    """``(run, source, attempt, effective canon, numbers «ТК-n» by case)`` of every accepted run of the project, the newest first, read only and strictly (v0.11
    В18-У2).  A run that is a check, is not closed, was not accepted by its review, drifted, does not read or is busy is passed by."""
    from tools import model_inputs  # the journal takes this module: up the layers only inside a function
    from tools.accepted_set import read_effective_canonical_if_present  # the same
    from tools.orchestrate_test_case_revision import shown_numbers  # the numbers «ТК-n» of the set as its document shows them

    for run in earlier_runs(project, root):
        try:
            with as_recorded(run):  # its documents may have changed since: its cases stand for what they were
                source = model_inputs.run_source(project, run.name, whole=False, wait=0.5)
                if source["check"] or source["drift"] or source["attempt"].get("state") != "TERMINAL" or source["verdict"] not in (*model_inputs.ACCEPTED_REVIEW, "ТРЕБУЕТ ДОРАБОТКИ"):
                    continue
                source = model_inputs.run_source(project, run.name, wait=0.5)  # the whole journal and every answer, strictly
                attempt_id = str(source["attempt"]["attempt_id"])
                effective = read_effective_canonical_if_present(source["root"], attempt_id)
                if effective is None:
                    continue
                numbers = shown_numbers(source["root"], attempt_id, effective["document"])
        except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):  # a refusal of the journal is a ValueError too
            continue
        yield run, source, attempt_id, effective["document"], numbers


def accepted_links(project: Path, root: Path, wanted: Collection[tuple[str, str]], taken_out: Callable[[Path], Mapping[str, str]]) -> list[dict[str, Any]]:
    """The accepted runs (:func:`_accepted_runs`), the newest first, each of which is the newest that has a case for some requirement of *wanted* (``(capability, name)`` of OpenSpec): the
    sets of two areas are two runs.  A run is ``{run_id, day, total, rows, titles, taken}``, a row ``(«ТК-n», the requirements the case stands for)`` in the order of the set.
    *taken_out*: ``{id: «ТК-n»}`` of the cases of a run the choice of the person left nowhere (``case_selection.ids_held_out``) — none of them is in its rows, so a group stays
    while a variant of it does; ``taken`` holds them apart, a ``(«ТК-n», title, the requirements of *wanted* it stands for)`` each."""
    from tools.cases_scope import identities  # it takes the composition of OpenSpec: asked only for the cases a change makes stale

    sets, left = [], set(wanted)
    for run, _source, _attempt, document, numbers in _accepted_runs(project, root) if left else ():
        try:
            names = {row["source_requirement_id"]: identities(row) for row in document["source_requirements"]}
            stands: dict[str, set[tuple[str, str]]] = {}
            for row in document["source_to_canonical_mappings"]:
                for requirement in row["canonical_requirement_ids"]:
                    stands.setdefault(requirement, set()).update(names.get(row["source_requirement_id"], ()))
            of = {case["case_id"]: (numbers[case["case_id"]], set().union(*(stands.get(requirement, ()) for requirement in case["requirement_ids"]))) for case in document["test_cases"]}
        except (KeyError, TypeError, ValueError):
            continue
        if held := left & set().union(*(names for _number, names in of.values())):  # of every case: an older set never stands in for one taken out of a newer
            gone = taken_out(run)
            stay = [case for case in document["test_cases"] if case["case_id"] not in gone]
            cases: dict[int, set[tuple[str, str]]] = {}
            for case in stay:  # a group of cases is one «ТК-n»
                number, names = of[case["case_id"]]
                cases.setdefault(number, set()).update(names & held)  # what a newer set has is its own, its cases taken out too
            sets.append({"run_id": run.name, "day": ended_on(project, run), "total": len(cases), "rows": [(f"ТК-{number}", sorted(cases[number])) for number in sorted(cases)],
                         "titles": titles_by_number({"test_cases": stay}, numbers),
                         "taken": [(gone[case["case_id"]], case["title"], sorted(of[case["case_id"]][1] & held)) for case in document["test_cases"] if case["case_id"] in gone]})
            left -= held
            if not left:
                break
    return sets


_EDIT_UNTOLD = frozenset({"DOCS_SET", "DOCS_OUTSIDE", "DOCS_ORDER", "ANSWERS_CHANGED", "MOSTLY_PARAPHRASED", "ALL_PARAPHRASED", "CANON_BROKEN"})  # no case of the two documents can be told apart


def _standing(held: Mapping[str, Any], mine: Mapping[str, Any]) -> bool:
    """Whether two receipts ``requirement-blocks`` of the same files say the documents are the same: the text outside the blocks (``_same_text``) and the blocks the requirements stand on, whatever
    their ids."""
    theirs = {row["path"]: row for row in held["documents"]}
    blocks = [sorted(tuple(block["digest"] for block in row["blocks"]) for row in one["requirements"]) for one in (held, mine)]
    return blocks[0] == blocks[1] and all(_same_text(theirs.get(row["path"]) or {}, row) for row in mine["documents"])


def stale_by_edit(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, requirements: Sequence[Mapping[str, Any]],
                  taken_out: Callable[[Path], Mapping[str, str]]) -> dict[str, Any] | None:
    """What an edit of the documents leaves stale of the newest accepted run of the same documents, by the reading of a carry — the check of a plain document (v0.11 В18):
    ``{run_id, day, total, stale: [«ТК-n»], titles, taken: {«ТК-n»: title}}`` (``taken`` — the cases the person took out that would be stale), with ``reason`` in place of ``stale``
    and ``taken`` where the cases cannot be told apart; None where no accepted run has these
    documents, they have not changed since, or this run does not say where its requirements stand.  *requirements*: those of the marking of this run; *taken_out*: as of
    :func:`accepted_links`."""
    from tools.model_inputs import strict_read  # as ``cheap_refusal``
    from tools.orchestrate_test_case_revision import journal_assembly  # the answers of the batches of the source, as ``read_source`` takes them
    from tools.run_journal import frozen_baseline  # the journal takes this module: the digest of the documents of a run
    from tools.run_receipts import publication_in, read_attempt_receipt  # the same: the receipt of the blocks of the source

    mine = run_blocks(root, attempt_id, state)
    if mine is None:
        return None
    documents = frozen_baseline(root, state["attempts"][-1])["requirements"]["digest"]
    for run, source, satt, document, numbers in _accepted_runs(project, root):
        try:
            with as_recorded(run):
                if _csv_given(source["root"]) or publication_in(source["state"], satt, BLOCKS_KIND) is None:
                    continue
                held = strict_read(run.name, BLOCKS_KIND, lambda: read_attempt_receipt(source["root"], satt, BLOCKS_KIND, "ARTIFACT_PUBLISHED"))["record"]["blocks"]
                if {row["path"] for row in held["documents"]} != {row["path"] for row in mine["documents"]}:
                    continue
                standing, edited = _standing(held, mine), properties_said(property_edits(held, mine), mine)
                if frozen_baseline(source["root"], source["attempt"])["requirements"]["digest"] == documents or standing and not edited:
                    return None  # the same documents, though the marking of today may cut them otherwise
                choice = {"items": []} if standing else carry_choice(document, held, requirements, mine, strict_read(run.name, "tc-generator answers", lambda: journal_assembly(source["root"], satt)[2]),
                                                                     _earlier(project, source), (run_views(source["root"]), run_views(root)),
                                                                     pages=functools.partial(run_pages, root, state["attempts"][-1]["attempt_id"], state))  # as ``carry_from`` reads it
        except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
            continue
        gone = taken_out(run)
        stay = [case for case in document["test_cases"] if case["case_id"] not in gone]
        found = {"run_id": run.name, "day": ended_on(project, run), "total": len({numbers[case["case_id"]] for case in stay}), **({"properties": edited} if edited else {})}
        if choice.get("code") in _EDIT_UNTOLD:
            return {**found, "reason": str(choice["reason"])}
        touched = {row["case_id"] for row in choice["items"] if not row["taken"]}
        stale = {numbers[case_id] for case_id in touched if case_id not in gone}
        return {**found, "stale": [f"ТК-{number}" for number in sorted(stale)], "titles": titles_by_number({"test_cases": stay}, numbers),
                "taken": {gone[case["case_id"]]: case["title"] for case in document["test_cases"] if case["case_id"] in touched and case["case_id"] in gone}}
    return None


def taken_said(parts: Sequence[tuple[str, Sequence[str], Mapping[str, str] | None]]) -> str:
    """What both checks say of the cases the person took out that an edit touches — *parts*: ``(the run, their «ТК-n», their titles)`` of every set read.  They are not counted, yet
    said: whoever loaded the file before taking them out has them in Zephyr.  "" where there are none."""
    count = sum(len(labels) for _run, labels, _titles in parts)
    if not count:
        return ""
    named = [(run, case_numbers_said(labels, len(labels), titles)) for run, labels, titles in parts if labels]
    cases = "(" + "; ".join(f"в прогоне {run} — {text}" for run, text in named) + ")" if len(parts) > 1 else named[0][1]  # a number «ТК-n» is of its own set
    if count == 1:
        return f"Снятый вами {cases} не считаю; если он остался в Zephyr, правка касается и его."
    return f"Снятые вами {cases} не считаю; если они остались в Zephyr, правка касается и их."


def earlier_said(run_id: str, day: str | None) -> str:
    """How the report and ``finish`` call the set of the earlier run: by the run (eight characters) and the day it ended — its CSV has the name of this run's, the same document and revision."""
    return f"{run_id[:8]}, {day}" if day else run_id[:8]


def passed_over_said(project: Path, row: Mapping[str, str], taken: str) -> str:
    """The line of the newer run that gave no case (*row*, ``_passed_over``) and of the run *taken* in its place, each by its day and its number."""
    def called(run_id: str) -> tuple[str, str]:
        day = ended_on(Path(project), Path(project) / ".pilot-runs" / run_id)
        return (f" от {day}" if day else ""), run_id[:8]

    (newer, number), (older, other) = called(row["run_id"]), called(taken)
    return f"Прогон{newer} ({number}) новее, но кейсы взяты из прогона{older} ({other}): {row['reason'].partition('; fix: ')[0].rstrip('.')}."


def earlier_run_said(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> str | None:
    """:func:`earlier_said` of the run the set of *attempt_id* was carried from, by the receipt ``carried-cases``; None for a run that carries nothing or where the receipt does not read."""
    from tools.run_journal import derive_state  # the journal of a run is above this module: up the layers only inside a function
    from tools.run_store import project_of  # as ``plan_source`` takes it

    try:
        recorded = _receipt_of(root, attempt_id, state if state is not None else derive_state(root))
        run_id = str(recorded["source"]["run_id"]) if recorded else None
        project = Path(project_of(root))
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return earlier_said(run_id, ended_on(project, project / ".pilot-runs" / run_id)) if run_id else None


# ---- the tests of earlier runs -----------------------------------------------------------------------------------------------------------

OWN_TESTS_SHOWN = 20  # the paths named to the human; the count is whole


def own_tests_from(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The tests the package wrote in earlier runs, from the skipped rows of a scan (``CONTEXT_OWN_TEST``): ``{"files": the first twenty paths in order, "total": N}``;
    ``{}`` where there are none.  The package deletes and replaces nothing of them: it names them, the human decides."""
    paths = sorted({str(row["project_path"]) for row in rows if row.get("reason") == "CONTEXT_OWN_TEST"})
    return {"files": paths[:OWN_TESTS_SHOWN], "total": len(paths)} if paths else {}


def skipped_rows(root: Path, attempt_id: str, state: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """What the scan of this run left out of the context, by its receipts; [] where there are none or a receipt does not read.  ``state``: of a caller that
    already holds the journal."""
    from tools.model_records import read_context_selection  # at the call: a test puts its own in the owner
    from tools.run_journal import derive_state  # the same

    state = derive_state(root) if state is None else state
    digests = dict.fromkeys(str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id and event["event_type"] == "CONTEXT_SELECTED")
    try:
        return [row for digest in digests for row in read_context_selection(root, attempt_id, digest, live=False).get("skipped", [])]
    except (KeyError, OSError, TypeError, ValueError):
        return []


def own_tests_left(root: Path, attempt_id: str) -> dict[str, Any]:
    """The same, from the receipts of this run alone (what its scan hid from the context) — no earlier run is read; ``{}`` where there are none or a receipt does not read."""
    return own_tests_from(skipped_rows(root, attempt_id))


# ---- the plan of a repeat ----------------------------------------------------------------------------------------------------------------


def carry_left(choice: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The cases of the source that do not go, by the reason, in the order the reasons first meet: ``{code, reason, case_ids, count}`` — the numbers of the cases are
    the agent's (a field of its own in the answer of the plan), the note the human reads has none."""
    left: dict[str, list[str]] = {}
    for row in choice["items"]:
        if not row["taken"]:
            left.setdefault(row["code"], []).append(row["case_id"])
    return [{"code": code, "reason": say(reason_for(code)), "case_ids": ids, "count": len(ids)} for code, ids in left.items()]


def carried_note(choice: Mapping[str, Any]) -> str:
    """The note of a plan that carries — the human reads it as it is: how many cases of the source go, how many requirements are written anew, and how many cases do not
    go, by the reason (:func:`carry_left` names them)."""
    if "base" in choice:
        return f"Дополняется набор прошлого прогона: кейсов {len(choice['base'])} берутся как есть, дописывается только недостающее."
    why = "; ".join(f"{row['reason']}: {row['count']}" for row in carry_left(choice))
    return f"Кейсов переносится: {choice['cases']['kept']} из {choice['cases']['total']}; требований пишется заново: {len(choice['affected'])}." + (f" Не идут — {why}." if why else "")


def operations_to_check(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, list[str]]:
    """``{operation id → the carried cases that call it}`` of the operations whose description the edit touched, from the receipt ``carried-cases`` of the run —
    what the reviewer is told of (``review_view``); empty where the run carries nothing or the receipt names none."""
    return {row["capability_id"]: list(row["case_ids"]) for row in _receipt_of(root, attempt_id, state).get("operations_to_check", ())}


def review_facts(root: Path, attempt_id: str, state: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the reviewer of a run that carries is told of the carry, from its receipt: ``operations`` (:func:`operations_to_check`), ``requirements`` — those of
    the new run whose lines each of them rested on —, ``cases`` carried and ``changed``, the requirements written anew.  None for a run that carries nothing;
    ``{unbuilt}`` where the run carries and the receipt does not read: the reviewer is told that, not left to take its silence for «nothing to check»."""
    from tools.run_receipts import publication_in  # the owner of the name, not the facade (test_pilot_state_refs)

    if publication_in(state, attempt_id, CARRIED_KIND) is None:
        return None
    try:
        recorded = _receipt_of(root, attempt_id, state)
        if not recorded:
            return None
        return {"operations": operations_to_check(root, attempt_id, state),
                "requirements": {row["capability_id"]: list(row.get("requirement_ids", ())) for row in recorded.get("operations_to_check", ())},
                "cases": sum(len(batch["cases"]) for batch in recorded["batches"]), "changed": list(recorded.get("changed", recorded["affected"])),  # a receipt of before: all it wrote again
                **({"removed": [dict(row) for row in recorded["removed"]]} if recorded.get("removed") else {}),
                **({"removed_among": [dict(row) for row in recorded["removed_among"]]} if recorded.get("removed_among") else {})}
    except (KeyError, OSError, TypeError, ValueError):
        return {"unbuilt": True}


class Carrying(NamedTuple):
    """What ``publish_plan`` takes of a carry: ``plan`` builds its plan in place of ``plan_batches_for_project``, ``record`` writes the receipt
    ``carried-cases`` of that plan — after every check of it, before the header and the plan."""
    plan: Callable[..., Any]
    record: Callable[[Mapping[str, Any]], None]


def _plan_builder(found: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> Callable[..., Any]:
    """``plan_batches_for_project`` of a plan that carries *rows* (``carried_batches`` of *found*): the carried batches first, in the order of the plan of
    the source and under its namespaces — each holds, beside the requirements it carries, those of the affected ones that go to it (``assign_fresh``: the carried
    requirement before them in their document, if the plan of the affected requirements keeps them in one batch: what the model writes of a mixed batch is the
    affected ones alone, so the limits of a batch are theirs), a batch that mixes the two —, then the batches of the affected requirements that go to none,
    planned alone, under namespaces after every one of the source.  The context and the notes are those of the plan of the affected requirements — of all of
    them where none is affected."""
    def build(requirements: list[dict[str, Any]], evidence: Mapping[str, Any], project: Path, files: list[Path], receipts: Any, imported: Any,
              out_of_scope: Any, sources: Sequence[str], modes: tuple[str, ...] = (), views: Mapping[str, str] | None = None) -> Any:
        from tools.batch_assembly import BatchPlan, plan_batches, plan_batches_for_project

        scope = plan_batches(requirements, evidence, out_of_scope=out_of_scope)  # the requirements in scope, numbered, and the exclusions, as every plan holds them
        place = {row["source_requirement_id"]: row["display_order"] for row in scope["source_requirements"]}
        affected = set(found["choice"]["affected"])
        def planned(ids: Collection[str]) -> Any:  # the plan of these requirements alone (all of the scope where there are none)
            asked = [row for row in scope["source_requirements"] if row["source_requirement_id"] in ids] or scope["source_requirements"]
            return plan_batches_for_project([{**row, "display_order": at} for at, row in enumerate(asked, 1)], evidence, project, files, receipts, imported,
                                            None, sources, modes=modes, views=views)

        basis, given = planned(affected), {}
        rest = [row["source_requirement_id"] for row in scope["source_requirements"] if row["source_requirement_id"] in affected]
        if rest:  # a requirement goes to the batch of its neighbour only where the plan of the affected ones keeps it with those that go there: one batch is what a model writes
            together = {item: number for number, batch in enumerate(basis["batches"]) for item in batch["owned_source_requirement_ids"]}
            home = {new: row["batch"]["namespace"] for row in rows for new in row["pairs"].values()}
            given, rest = assign_fresh(scope["source_requirements"], home, lambda _namespace, owned: len({together.get(item) for item in owned}) == 1,
                                       (found.get("views") or (None, None))[1])
            if given and rest:
                basis = planned(rest)
        source = rows[0]["planned"]
        last = max(int(batch["namespace"][1:]) for batch in source["batches"])
        members = [(row["batch"]["namespace"], sorted([*row["pairs"].values(), *given.get(row["batch"]["namespace"], ())], key=place.__getitem__)) for row in rows]
        members += [(f"B{last + at}", batch["owned_source_requirement_ids"]) for at, batch in enumerate(basis["batches"] if rest else (), 1)]
        body = {key: value for key, value in basis.items() if key not in ("digest", "out_of_scope")}
        body.update({key: scope[key] for key in ("source_requirements", "out_of_scope") if key in scope})
        body["batches"] = [batch_row(ordinal, namespace, owned, evidence["header_digest"], evidence["context_receipt_digest"])
                           for ordinal, (namespace, owned) in enumerate(members, 1)]
        if affected or "order" in source:  # batches written anew stand among the carried ones, as the source's did
            body["order"] = "requirements"
        if "base" in found["choice"]:  # «дополни набор»: the base stands as it was, what is added after it
            body["base_cases"] = list(found["choice"]["base"])
        plan = BatchPlan(with_digest(body))
        said = [passed_over_said(project, found["passed_over"], str(found["source"]["run_id"]))] if found.get("passed_over") else []
        plan.notes = [*(basis.notes[:-1] if affected else ()), carried_note(found["choice"]), *said, volume_note(plan)]
        return plan

    return build


def plan_complement(run_root: Path, attempt_id: str) -> dict[str, Any]:
    """``prepare --stage plan`` of a run that complements another: the batches of the source, every one mixed, under the scope the source had — the code's work, no
    model is asked."""
    from tools import complement, model_inputs, scope_pause  # as in ``complement_found``
    from tools.run_journal import derive_state  # lazy: of the stage of a complement alone
    from tools.run_receipts import publish_bound  # lazy: of the stage of a complement alone
    from tools.run_store import project_of  # as ``plan_source`` takes it

    root = Path(run_root).resolve()
    run_id = str(model_records.of_run(root)["run_id"])
    project, state = project_of(root), derive_state(root)
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
    found = carry_from(project, root, state, attempt, run_id, ())
    source = found["source"]
    satt = str(source["attempt"]["attempt_id"])
    with as_recorded(source["root"]):
        decision = scope_pause.read_decision(source["root"], satt)
        header = model_inputs.strict_read(run_id, "generator-header", lambda: model_records.generator_input(project, source["root"], source["state"], satt, "header"))
    if decision and scope_pause.read_decision(root, attempt_id) is None:  # what the person left out of the source stays out
        scope_pause.take(root, attempt_id, complement.scope_answer(decision), False)
    rows = carried_batches(project, found)

    def record(plan: Mapping[str, Any]) -> None:
        publish_bound(root, attempt_id, CARRIED_KIND, {"carried": carried_value(found, plan, rows)})

    shown = model_inputs.publish_plan(root, attempt_id, {"subject": header["metadata"]["subject"]["name"]}, carried=Carrying(_plan_builder(found, rows), record))
    return {"answered": True, "model_call": False, "reused_from": run_id, **{key: shown[key] for key in ("plan", "notes", "for_human", "context") if key in shown}}


def plan_from(run_root: Path, attempt_id: str, run_id: str) -> dict[str, Any]:
    """``prepare --stage plan --reuse-from <run_id>``: the plan of the source repeated exactly (``reuse_plan``: the same inputs); else the plan that
    carries the cases of the unchanged requirements — ``answered``, ``carry: {carried: true}``; where nothing is carried, ``{carry: {carried: false,
    reason}}`` alone, nothing written: the ordinary plan is asked."""
    from tools import model_inputs, run_journal, run_receipts
    from tools.batch_assembly import in_scope_requirements
    from tools.run_store import project_of

    try:
        return model_inputs.reuse_plan(run_root, attempt_id, run_id)
    except model_inputs.ModelReuseRefused:  # other inputs, or a source that carried: what carries is decided anew, on conditions of its own
        pass
    root = Path(run_root).resolve()
    project, state = project_of(root), run_journal.derive_state(root)
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
    inputs = model_inputs.plan_inputs(root, attempt_id, state)
    wanted, own = in_scope_requirements(inputs["requirements"], {"out_of_scope": inputs["out_of_scope"]}), _own(project, root, state, attempt)
    found = carry_from(project, root, state, attempt, run_id, wanted, own=own)
    if "reason" in found:
        return {"carry": {"carried": False, "reason": found["reason"]}}
    found["passed_over"] = _passed_over(project, root, state, attempt, run_id, wanted, own)
    source, rows = found["source"], carried_batches(project, found)
    header = model_inputs.strict_read(run_id, "generator-header", lambda: model_records.generator_input(
        project, source["root"], source["state"], str(source["attempt"]["attempt_id"]), "header"))

    def record(plan: Mapping[str, Any]) -> None:
        run_receipts.publish_bound(root, attempt_id, CARRIED_KIND, {"carried": carried_value(found, plan, rows)})

    shown = model_inputs.publish_plan(root, attempt_id, {"subject": header["metadata"]["subject"]["name"]}, carried=Carrying(_plan_builder(found, rows), record),
                                      header_date=None if found["choice"]["affected"] else header["metadata"]["date"])  # nothing written anew: the document of the source, its date too
    return {"answered": True, "model_call": False, "reused_from": run_id, **{key: shown[key] for key in ("plan", "notes", "for_human", "context") if key in shown},
            "carry": {"carried": True, **({"left": left} if (left := carry_left(found["choice"])) else {})}}


def choice(canon: Mapping[str, Any], rewrite: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """What a carry takes where it takes everything: every group and case; ``needs`` — the canonical requirements the review left without a case, and those of *rewrite*
    (``complement.rewrites``) with the cases the person took out; ``base`` — the ids in order."""

    owners = {name: row["source_requirement_id"] for row in canon["source_to_canonical_mappings"] for name in row["canonical_requirement_ids"]}
    needs: dict[str, dict[str, Any]] = {}
    for creq in coverage_gaps(dict(canon)):
        needs.setdefault(owners[creq], {"kinds": [], "creq": []})["creq"].append(creq)
    for row in rewrite:
        need = needs.setdefault(owners[row["creq"]], {"kinds": [], "creq": []})
        need["creq"].append(row["creq"])
        need.setdefault("taken_out", {})[row["creq"]] = [dict(item) for item in row["taken_out"]]
    ids = [case["case_id"] for case in canon["test_cases"]]
    return {"carried": [{"requirements": {item: item for item in sources}, "case_ids": list(cases)} for sources, cases in tied_groups(canon)],
            "left": [], "affected": [], "share": 0.0, "cases": {"total": len(ids), "kept": len(ids)},
            "items": [{"case_id": case_id, "taken": True, "code": None} for case_id in ids], "needs": needs, "base": ids}


def complement_found(project: Path, root: Path, run_id: str, wait: float | None = None) -> dict[str, Any]:
    """The source of a complement as a carry reads one (``carry.read_source``, ``carry_choice``): every base case carried."""
    from tools import complement, model_inputs  # the modules of the review come with them: loaded by a run that complements another
    from tools.complement import CHANGED, ComplementRefused, NOT_ACCEPTED, ONLY_CASES  # the same
    from tools.orchestrate_test_case_revision import journal_assembly  # the same
    from tools.run_receipts import read_attempt_receipt  # the receipt of the blocks of the source

    of = of_run(root)
    if of is None or run_id != of["run_id"]:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Дополняется прогон {of and of['run_id']}, а не {run_id}.")
    source, _request, effective = complement.read_source(project, run_id, wait)
    if effective["document_digest"] != of["base_digest"]:
        raise ComplementRefused(CHANGED, f"набор прогона {run_id} не тот, что при scan")
    satt = str(source["attempt"]["attempt_id"])
    with as_recorded(source["root"]):
        held = model_inputs.strict_read(run_id, BLOCKS_KIND, lambda: read_attempt_receipt(source["root"], satt, BLOCKS_KIND, "ARTIFACT_PUBLISHED"))
        answers = model_inputs.strict_read(run_id, "tc-generator answers", lambda: journal_assembly(source["root"], satt)[2])
        earlier = earlier_of(project, source)
    views = (run_views(source["root"]), run_views(root))
    return {"source": source, "effective": effective, "blocks": held["record"]["blocks"], "blocks_digest": held["digest"], "answers": answers,
            "choice": {**choice(effective["document"], of.get("rewrite", ())), "leaning": leaning_whole(effective["document"], earlier, views[0])}, "earlier": earlier, "views": views}


def marker_reuse_suggestion(run_root: Path, attempt_id: str, only: str | None = None, runs: Sequence[Path] | None = None) -> dict[str, Any]:
    """The suggestion of the earlier runs of the project (``carry.repeat_verdict``, in the words of the scan's answer); *only*: of that one run alone (the run this run has
    taken its stages from); *runs*: the earlier runs a caller has searched already."""
    return reuse_as_scan_answer(repeat_verdict(run_root, only=only, attempt_id=attempt_id, runs=runs))
