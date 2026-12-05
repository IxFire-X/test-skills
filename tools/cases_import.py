"""Ready test cases from a Zephyr CSV (``scan --cases``) become the source of a run.

The CSV is the requirement document of the run.  ``prepare --stage context-marker:requirements`` answers that marker step
by code, not by a model: one source requirement per case, its text the case objective
(else its name) as written, provenance ``<csv>#строка N``, digest the sha256 of the CSV bytes; the journal records the
step with the model id ``controller:cases-import``.  A CSV exported by the package in profile v4 carries the machine
model in Test Data and is refused: machine text never becomes a human field.

With ``--docs`` the model answers ``context-marker:requirements`` from the documents as in any run
and links every case of the CSV to the source requirements it checks (``analytics_documentation.case_links``), checked
before the write.  The merged marker keeps every requirement of the answer and adds one code-made requirement per case linked
to none («вне документов»); a document requirement no case links is a gap: the generator writes new cases for it
beside the imported ones (the skeleton of its batch lists it in ``write``, the new cases have no Key), the report names it.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER
from tools.fixes import FIXES, fix_for
from tools.output_guard import project_file
from tools.zephyr_csv import ZephyrCsvError, parse_zephyr_csv, require_human_csv
from tools.run_store import project_of

IMPORT_MODEL_ID = "controller:cases-import"
_FIXES = {code: FIXES[code] for code in (
    "IMPORT_CASE_LINKS",
    "IMPORT_LINKS_NOT_ANSWERED",
    "IMPORT_CSV_V4",
    "ZEPHYR_CSV_COLUMNS",
    "ZEPHYR_CSV_ROWS",
    "IMPORT_CSV_SECRET",
    "ZEPHYR_CSV_ENCODING",
    "ZEPHYR_CSV_NOT_CSV",
    "ZEPHYR_CSV_DELIMITER",
    "IMPORT_NOT_CASES_RUN",
    "IMPORT_CSV_CHANGED",
    "IMPORT_REQUIREMENTS_INVALID",
)}  # the texts live in tools.fixes


class CasesImportError(ValueError):
    def __init__(self, code: str, detail: str, cause: str = "") -> None:
        self.code, self.cause, self.fix = code, cause, fix_for(code, cause) or _FIXES[code]  # the fix of the cause, when it is named (fixes.CSV_REASONS)
        super().__init__(f"{code}: {detail}")


_HTTP_LINE = re.compile(r"HTTP [1-5]\d\d ")
# v5 joins the expectations of a step with one blank line; a cell of a CSV saved on Windows keeps its CRLF (zephyr_csv reads cells byte for byte)
_BLANKS = re.compile(r"(\r?\n\r?\n)")


def split_expected(text: str) -> list[str]:
    """The expectations of a v5 Expected Result cell: v5 joins them with a blank line (``\\r\\n`` too); an ``HTTP <code> <reason>`` part
    belongs to the expectation before it (the canonical HTTP form «result, blank line, status»), joined by the blank line of the cell."""
    parts: list[str] = []
    pieces = _BLANKS.split(text)
    for part, blank in zip(pieces[::2], ["", *pieces[1::2]]):
        if parts and _HTTP_LINE.match(part):
            parts[-1] += blank + part
        elif part.strip():
            parts.append(part)
    return parts


# a password as plain text in a cell of an import — key, «:» or «=», a value; only for the CSV of --cases
_CELL_PASSWORD = re.compile(r"(?i)(?<![\w-])(?P<key>пароль|password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*(?P<value>[^\s,;]+)")
_NOT_A_VALUE = re.compile(r"^(?:—|-|\*+|<[\w./:|-]*>?)$")  # a name in angles holds no other sign: «<P@ss…>» is a value
_CELL_KEY = r"(?:пароль|password|passwd|pwd|secret|token|api[_-]?key)"
_CELL_VALUE = r"""["'“”«»„`*]{0,3}(?P<value>[^\s,;"'“”«»„`|]+)"""
# a key with a prefix or a tail (userPassword, db_password) and a key in quotes: a value of any length.  The word is read once, whole and from
# its start, after a look ahead for a key in it: a lazy prefix tried from every letter of a long word was n squared
_CELL_WIDE = re.compile(r"(?i)(?<![\w-])(?=[\w-]*?" + _CELL_KEY + r""")(?P<word>[\w-]++)(?P<quote>["'”»`]?)\s*[:=]\s*""" + _CELL_VALUE)
_CELL_KEY_INSIDE = re.compile("(?i)" + _CELL_KEY)
# what stands for «:» in prose (a dash, an arrow, a pipe of a table, «is», words between) and the keys «pass», «passphrase», «passwort»
_CELL_PROSE = re.compile(r"(?i)(?<![\w-])(?:(?P<key>" + _CELL_KEY + r")(?:[*_`]{0,3}[ \t]*(?:—|–|=>|->|→|\|)\s*|\s+-\s+|\s+(?:is|равен)\s+)"
                         r"|(?P<phrase>пароль|password)(?:[ \t]+[\w-]+){1,3}[ \t]*:(?!//)\s*|(?P<other>pass|passphrase|passwort)\s*[:=]\s*)"
                         + _CELL_VALUE)


def _other_forms(text: str, titled: bool) -> list[tuple[str, str]]:
    """(key, value) of the cell by the two forms above.  A value of letters alone under a key with a prefix or a tail, or after a form of prose,
    is a word; one of digits alone under a tail (``maxTokens: 4096``) or after a form of prose is a count."""
    from tools.project_inventory import TITLE_WORD, text_word

    found = []
    for match in _CELL_WIDE.finditer(text):
        value, word = match.group("value"), match.group("word")
        key = _CELL_KEY_INSIDE.search(word)  # the first key of the word: what stands before it is the prefix, after it the tail
        head, tail = word[:key.start()], word[key.end():]
        if head or tail:
            passed = text_word(value) or bool(tail) and value.strip(".)").isdigit()
        else:  # the key itself, read only in quotes: judged as the key with no quotes
            passed = not match.group("quote") or titled and bool(TITLE_WORD.match(value))
        if not passed:
            found.append((key.group(), value))
    for match in _CELL_PROSE.finditer(text):
        value = match.group("value")
        if not (text_word(value) or value.strip("().%").isdigit() or "://" in value):  # the last: an address, not a value
            found.append((match.group("key") or match.group("phrase") or match.group("other"), value))
    return found


def password_cells(cases: list[dict[str, Any]]) -> list[str]:
    """«строка N, колонка X: похоже на пароль (ключ …)» for each cell with an explicit secret value — never the value.
    A placeholder (``${VAR}``, ``<…>``, asterisks, «—») or a mention without a value («ввести пароль») is no secret; the
    value rule is the inventory's ``_secret_value``. Every cell with a text is read; outside the script a value in no quotes
    made of Cyrillic letters alone is a word of a title («Вход без password: отказ»): the inventory's ``TITLE_WORD``.
    ``_other_forms`` reads the wider keys and the forms of prose."""
    from tools.project_inventory import TITLE_WORD, _secret_value

    cells = [(*cell, False) for cell in _cells(cases, ("Precondition",))] + [(*cell, True) for cell in _beside_the_script(cases)]
    found: list[str] = []
    for row, column, text, titled in sorted(cells, key=lambda cell: cell[0]):
        plain = [(match.group("key"), match.group("value")) for match in _CELL_PASSWORD.finditer(text or "")
                 if not (titled and TITLE_WORD.match(match.group("value")))]
        keys = [key for key, value in plain + _other_forms(text or "", titled) if not _NOT_A_VALUE.match(value) and _secret_value(value.encode("utf-8"))]
        if keys:
            found.append(f"строка {row}, колонка {column}: похоже на пароль (ключ «{keys[0]}»)")
    return found


_MANAGED_COLUMNS = {"status": "Status", "folder": "Folder", "owner": "Owner", "estimated_time": "Estimated Time",
                    "components": "Component", "labels": "Labels", "issues": "Coverage (Issues)", "pages": "Coverage (Pages)"}


def _beside_the_script(cases: list[dict[str, Any]]) -> list[tuple[int, str, str]]:
    """The cells outside the Precondition and the steps: Name, Objective, the columns of management, the custom fields, Key."""
    cells: list[tuple[int, str, str]] = []
    for case in cases:  # a custom field is already named by its column
        management = case["management"]  # listed, not merged: a custom field named like another column would replace its cell
        fields = [("Name", case["title"]), ("Objective", case["objective"])]
        fields += [(_MANAGED_COLUMNS.get(field, field), value) for field, value in management.items() if field != "custom_fields"]
        fields += [*management["custom_fields"].items(), ("Key", case["key"])]
        cells += [(case["row"], column, ", ".join(value) if isinstance(value, list) else value) for column, value in fields]
    return cells


def secret_cell(cases: list[dict[str, Any]], rule_id: str) -> str | None:
    """«строка N, колонка X» of the first cell the inventory's content rule ``rule_id`` finds, its quotes doubled as in the CSV — never the value."""
    from tools.project_inventory import quoted_line_rule

    cells = _cells(cases, ("Name", "Objective", "Precondition")) + _beside_the_script(cases)
    for row, column, text in sorted(cells, key=lambda cell: cell[0]):
        if quoted_line_rule(".csv", (text or "").replace('"', '""')) == rule_id:
            return f"строка {row}, колонка {column}"
    return None


def refuse_secrets(project: Path, rel: str, data: bytes, cases: list[dict[str, Any]], name: str = "") -> None:
    """A CSV the model would read (``--cases``; ``style.samples``, said by ``name``) with a secret is refused: ``IMPORT_CSV_SECRET``, by row and column, never the value."""
    from tools.project_inventory import _secret_rule

    passwords = password_cells(cases)  # a plain password in a cell, by row and column, never the value
    if passwords:
        raise CasesImportError("IMPORT_CSV_SECRET", f"{name}{rel}: " + "; ".join(passwords[:5]))
    secret = _secret_rule(project / rel, data, rel)  # the rule the inventory would leave the CSV out by
    if secret is not None:
        cell = secret_cell(cases, secret[0])  # and the cell it is in, as for a password
        raise CasesImportError("IMPORT_CSV_SECRET", f"{name}{rel}: " + (f"{cell}: " if cell else "")
                               + f"правило секретов {secret[0]} ({secret[1]}) — файл не войдёт в опись")


def _cells(cases: list[dict[str, Any]], case_columns: tuple[str, ...]) -> list[tuple[int, str, str]]:
    fields = {"Name": "title", "Objective": "objective", "Precondition": "preconditions"}
    cells = [(case["row"], column, case[fields[column]]) for case in cases for column in case_columns]
    cells += [(step["row"], column, step[field]) for case in cases for step in case["steps"]
              for column, field in (("Step", "action"), ("Test Data", "test_data"), ("Expected Result", "expected"))]
    return sorted(cells, key=lambda cell: cell[0])


def read_cases(data: bytes) -> list[dict[str, Any]]:
    """The cases of the CSV; a v4 export of the package is refused by the one check of the reference and import readers (``require_human_csv``).

    A cell no faithful answer could keep is refused by row — an empty Step or Expected Result, a service mark
    as the expected result (the canonical rule ``service_expected``); a CSV with no case at all (only the header, or no row with a Name) is
    refused whole — with no case the run has no requirement, and scan and ready say so before a run, with ``--docs`` or without."""
    from tools.canonical_document import service_expected

    try:
        cases = parse_zephyr_csv(data)
        require_human_csv(cases)
    except ZephyrCsvError as error:
        raise CasesImportError(error.code, str(error).split(": ", 1)[1]) from None
    errors: list[str] = [] if cases else ["в CSV нет ни одного кейса: нет строки с заполненным Name"]  # no case, no requirement of the run: refused here, before any run
    for case in cases:
        for step in case["steps"]:
            if not step["action"].strip():
                errors.append(f"строка {step['row']}: пустой Step")
            expectations = split_expected(step["expected"])
            if not expectations:
                errors.append(f"строка {step['row']}: пустой Expected Result")
            errors += [f"строка {step['row']}: служебный ожидаемый результат «{_BLANKS.split(text)[0].strip()}»"
                       for text in expectations if service_expected(_BLANKS.split(text)[0])]
    if errors:
        raise CasesImportError("ZEPHYR_CSV_ROWS", "; ".join(errors), "" if cases else "no-cases")
    return cases


def source_requirements(path: str, data: bytes, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    return [{"source_requirement_id": f"SREQ-{number:04d}", "display_order": number,
             "text": case["objective"] if case["objective"].strip() else case["title"],
             "provenance": [f"{path}#строка {case['row']}"], "digest": digest}
            for number, case in enumerate(cases, start=1)]


OUTSIDE = "SREQ-CSV-"  # the requirement code makes for a case linked to no document requirement («вне документов»)
OBSOLETE_LABEL = "устарел"  # the one label code puts on a case of the CSV: its requirement was removed (verdict ``obsolete``)


def case_sources(case: Mapping[str, Any]) -> list[str]:
    """The source requirements a skeleton case traces to — its links (stage 2) or its own row's one (stage 1)."""
    return list(case["source_requirement_ids"]) if "source_requirement_ids" in case else [str(case["source_requirement_id"])]


def is_new_case(case: Mapping[str, Any], mappings: list[Mapping[str, Any]], write: set[str]) -> bool:
    """A case of a candidate is new — written by the generator, not the human — when every source requirement it traces to
    (its canonical requirements through ``mappings``) is one no case of the CSV links (``write``).  The one rule the batch
    check and the review of an import use."""
    ids = set(case.get("requirement_ids") or [])
    found = {mapping.get("source_requirement_id") for mapping in mappings if ids & set(mapping.get("canonical_requirement_ids") or [])}
    return bool(found) and found <= write


def planned_gaps(root: Path, attempt_id: str, imported: Mapping[str, Any]) -> list[str]:
    """The gaps the generator writes new cases for: those the published plan owns — the human may exclude one on the pause
    (``SCOPE_PENDING``); before the plan every gap."""
    from tools.pilot_state import read_attempt_receipt

    found = [row["source_requirement_id"] for row in imported.get("gaps") or []]
    try:
        plan = read_attempt_receipt(Path(root), attempt_id, "batch-plan", "ARTIFACT_PUBLISHED")["record"]["plan"]
    except (KeyError, OSError, ValueError):
        return found
    owned = {item for batch in plan["batches"] for item in batch["owned_source_requirement_ids"]}
    return [item for item in found if item in owned]


def canonical_management(case: Mapping[str, Any]) -> dict[str, Any]:
    """The canonical management of an imported case — Key, folder, labels, custom fields as the skeleton has them (the CSV's, and the label of an obsolete case)."""
    management = case["management"]
    return {"status": management["status"], "folder": management["folder"], "components": management["components"],
            "labels": management["labels"], "owner": management["owner"], "estimated_time": management["estimated_time"],
            "external_keys": {"zephyr_scale": case["key"]} if case["key"] else {},
            "external_links": {"issues": management["issues"], "pages": management["pages"]},
            "custom_fields": management["custom_fields"]}


def _verdict_errors(links: list[Mapping[str, Any]], requirements: list[Mapping[str, Any]], found: Any) -> list[str]:
    """The verdict rules of an answer: a row the scope judges has one, ``rewrite`` and ``obsolete`` only inside the scope, ``obsolete`` only for a requirement the delta removes."""
    from tools.cases_scope import identities, judged_rows, unmatched

    missing = unmatched(requirements, found)
    if found.affected and len(missing) == len(found.affected):
        return ["имена дельты не найдены среди требований: " + ", ".join(f"{cap}/{name}" for cap, name in missing[:5]) + " — повторите scan: он назовёт причину"]  # the scan stops on it before the model; no advice the model cannot do
    judged, errors = set(judged_rows(links, requirements, found)), []
    added = {str(item["source_requirement_id"]) for item in requirements if identities(item) & found.added}
    for link in links:
        row, verdict, ids = link["row"], link.get("verdict"), link["source_requirement_ids"]
        removed = link.get("removed") or {}
        errors += [f"строка {row}: {', '.join(item for item in ids if item in added)} добавлено изменением, у добавленного требования старых кейсов нет — убери его из связей строки"] * bool(added & set(ids))
        if verdict is None:
            errors += [f"строка {row}: нет verdict"] * (row in judged)
        elif verdict != "fits" and row not in judged:
            errors.append(f"строка {row}: verdict {verdict} вне области")
        elif verdict == "rewrite":
            errors += [f"строка {row}: rewrite без требований"] * (not ids) + [f"строка {row}: rewrite без reason"] * (not str(link.get("reason") or "").strip())
        elif verdict == "obsolete":
            errors += ([f"строка {row}: obsolete со связями"] * bool(ids) + [f"строка {row}: obsolete без reason"] * (not str(link.get("reason") or "").strip())
                       + [f"строка {row}: removed не среди удалённых дельтой"] * ((removed.get("capability"), removed.get("name")) not in found.gone))
        if removed and verdict != "obsolete":
            errors.append(f"строка {row}: removed без obsolete")
    return errors


def require_case_links(cases: list[dict[str, Any]], requirements: list[Mapping[str, Any]], links: Any, found: Any = None) -> None:
    """One link per case row of the CSV, to source requirements of the answer; no requirements only with a reason.  With the
    scope of the run (``found``, ``tools.cases_scope``) the verdicts too."""
    known = {str(item["source_requirement_id"]) for item in requirements}
    rows = [case["row"] for case in cases]
    if not isinstance(links, list) or not all(isinstance(link, Mapping) for link in links):
        raise CasesImportError("IMPORT_CASE_LINKS", "нет analytics_documentation.case_links")
    given = [link.get("row") for link in links]
    errors = [f"строка {row}: нет связи" for row in rows if row not in given]
    errors += [f"строка {row}: связей {given.count(row)}" for row in dict.fromkeys(given) if given.count(row) > 1]
    errors += [f"строка {row}: не строка кейса CSV" for row in dict.fromkeys(given) if row not in rows]
    for link in links:
        ids = link.get("source_requirement_ids")
        if not isinstance(ids, list):
            errors.append(f"строка {link.get('row')}: нет source_requirement_ids")
            continue
        errors += [f"строка {link.get('row')}: {item} не SREQ ответа" for item in ids if item not in known]
        if not ids and not str(link.get("reason") or "").strip():
            errors.append(f"строка {link.get('row')}: пусто без reason")
    if found is not None and all(isinstance(link.get("source_requirement_ids"), list) and "row" in link for link in links):
        errors += _verdict_errors(links, requirements, found)  # with the links: the one retry of the stage has to name everything
    if errors:
        by_cause: dict[str, list[str]] = {}  # the rows of one cause in one entry, none cut off: «строки 2, 3: нет verdict»
        for error in errors:
            head, _, cause = error.partition(": ")
            by_cause.setdefault(cause if head.startswith("строка ") else error, []).append(head.removeprefix("строка ") if head.startswith("строка ") else "")
        raise CasesImportError("IMPORT_CASE_LINKS", "; ".join((f"строк{'и' if len(rows) > 1 else 'а'} {', '.join(rows)}: {cause}" if rows[0] else cause)
                                                              for cause, rows in list(by_cause.items())[:12]))


def marker_requirements(path: str, data: bytes, requirements: list[Mapping[str, Any]], links: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The requirements of the merged marker of an import with documents — every requirement of the answer in its
    order (one no case links stays: new cases are written for it), then one per case linked to none (text the objective,
    else the name, provenance ``<csv>#строка N``); ``display_order`` 1..N again, as the plan requires."""
    kept = sorted((dict(item) for item in requirements), key=lambda item: item["display_order"])
    by_row = {link["row"]: link for link in links}
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    outside = [{"source_requirement_id": f"{OUTSIDE}{case['row']}", "text": case["objective"] if case["objective"].strip() else case["title"],
                "provenance": [f"{path}#строка {case['row']}"], "digest": digest}
               for case in read_cases(data) if not by_row[case["row"]]["source_requirement_ids"]]
    return [{**item, "display_order": number} for number, item in enumerate([*kept, *outside], start=1)]


def gaps(requirements: list[Mapping[str, Any]], links: list[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The document requirements no case of the CSV links — the gaps of the import: the generator writes new cases for them,
    the report and the analyst name them."""
    linked = {item for link in links for item in link["source_requirement_ids"]}
    return [{"source_requirement_id": str(item["source_requirement_id"]), "text": str(item["text"])}
            for item in requirements if item["source_requirement_id"] not in linked]


def outside_rows(imported: Mapping[str, Any]) -> list[int]:
    """The CSV rows of the cases linked to no document requirement («вне документов»)."""
    return [int(case["row"]) for case in imported["cases"] if any(source.startswith(OUTSIDE) for source in case_sources(case))]


def _cut(value: Any) -> Any:
    """A text of the model in the skeleton, which the generator reads, is not longer than 2000 signs (shorter ones stay as they are)."""
    return value[:2000] if isinstance(value, str) else {key: _cut(item) for key, item in value.items()} if isinstance(value, Mapping) else value


def _verdict_keys(link: Mapping[str, Any]) -> dict[str, Any]:
    """What the skeleton keeps of a verdict — only when the answer gave one, so a run without verdicts has the bytes it always had."""
    if not link.get("verdict"):
        return {}
    return {"verdict": link["verdict"], **{key: _cut(link[source]) for key, source in (("verdict_reason", "reason"), ("removed", "removed")) if link.get(source)}}


def verdict_groups(imported: Mapping[str, Any]) -> dict[str, list[int]]:
    """The rows of the CSV by what the update makes of their case: ``rewritten``, ``obsolete``, ``manual`` (a linked case that fits, with a
    doubt in its reason), ``outside`` (linked to no document requirement), ``unchanged``."""
    groups: dict[str, list[int]] = {name: [] for name in ("rewritten", "obsolete", "manual", "outside", "unchanged")}
    outside = set(outside_rows(imported))
    for case in imported["cases"]:
        verdict = case.get("verdict")
        name = ("rewritten" if verdict == "rewrite" else "obsolete" if verdict == "obsolete" else "outside" if case["row"] in outside
                else "manual" if case.get("verdict_reason") else "unchanged")
        groups[name].append(int(case["row"]))
    return groups


def _found(case: Mapping[str, Any], mappings: list[Mapping[str, Any]]) -> set[Any]:
    ids = set(case.get("requirement_ids") or [])
    return {mapping.get("source_requirement_id") for mapping in mappings if ids & set(mapping.get("canonical_requirement_ids") or [])}


def is_rewritten(case: Mapping[str, Any], mappings: list[Mapping[str, Any]], imported: Mapping[str, Any], peers: Sequence[Mapping[str, Any]] = ()) -> bool:
    """A case of a candidate is the rewrite of an old one when it has the Key of the one imported case with the verdict ``rewrite`` (the Key
    a rewrite keeps), else traces to exactly the source requirements of that case — its text is the generator's, its ``priority`` and
    ``management`` stay the human's.  Without a Key and with several imported cases of the same sources (a positive and a negative case of one
    requirement) the k-th such case of the candidate by ``display_order`` is the k-th by row (``peers``: the cases of the candidate)."""
    same = rows_of(case, mappings, imported, peers)
    return len(same) == 1 and same[0].get("verdict") == "rewrite"


def rows_of(case: Mapping[str, Any], mappings: list[Mapping[str, Any]], imported: Mapping[str, Any], peers: Sequence[Mapping[str, Any]] = ()) -> list[Mapping[str, Any]]:
    """The skeleton rows an imported case may be: by its Key, else by exactly its sources, of several the k-th by row for the k-th such case (``peers``); several when that cannot tell."""
    found = _found(case, mappings)
    key = ((case.get("management") or {}).get("external_keys") or {}).get("zephyr_scale")
    same = [item for item in imported["cases"] if key and item["key"] == key] or [item for item in imported["cases"] if set(case_sources(item)) == found]
    if len(same) > 1 and not key:
        mates = sorted((peer for peer in peers if _found(peer, mappings) == found), key=lambda peer: peer.get("display_order", 0))
        same = [sorted(same, key=lambda item: item["row"])[mates.index(case)]] if len(mates) == len(same) and case in mates else same
    return same


def restored_rows(candidate: Mapping[str, Any], out: Sequence[str], imported: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """``(case_id, skeleton row)`` of the imported cases the set left out (``out``), by row — the human's cases the export keeps; a new case is not among them; rows that
    cannot be told apart are all kept (a duplicate in Zephyr is better than a lost case)."""
    mappings, gaps = candidate.get("source_to_canonical_mappings") or [], {row["source_requirement_id"] for row in imported.get("gaps") or []}
    cases = candidate["test_cases"]
    found = {row["row"]: (case["case_id"], row) for case in cases if case["case_id"] in out and not is_new_case(case, mappings, gaps) for row in rows_of(case, mappings, imported, cases)}
    return [found[number] for number in sorted(found)]


def _labelled(management: Mapping[str, Any], link: Mapping[str, Any]) -> Mapping[str, Any]:  # the label of an obsolete case last, unless an element is that label already
    labels = management["labels"]
    obsolete = link.get("verdict") == "obsolete" and not any(item.casefold() == OBSOLETE_LABEL for item in labels)
    return {**management, "labels": [*labels, OBSOLETE_LABEL]} if obsolete else management


def imported_value(path: str, data: bytes, links: list[Mapping[str, Any]] | None = None,
                   requirements: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """The skeleton of the import: the human fields of every case as the CSV has them (one exception: the label ``OBSOLETE_LABEL`` that code
    puts on a case with the verdict ``obsolete``), one source requirement per case.

    Preconditions are one element (the cell), the expected result of a step is cut at blank lines (v5 joins the
    expectations with one), an empty priority is MEDIUM.  The model completes only the machine part around it.

    With the links of an import with documents a case traces to ``source_requirement_ids`` (its links, else its
    «вне документов» requirement) and the skeleton names the ``gaps``; without links it is the skeleton of stage 1."""
    from tools.batch_assembly import with_digest

    cases = read_cases(data)
    by_row = {link["row"]: link for link in links or []}
    rows = []
    normalized: list[dict[str, Any]] = []  # the cells code fills in one way only; the check compares with them
    for requirement, case in zip(source_requirements(path, data, cases), cases):
        if not case["objective"].strip():
            normalized.append({"row": case["row"], "field": "objective"})
        normalized += [{"row": step["row"], "field": "test_data"} for step in case["steps"] if not step["test_data"].strip()]
        sources = ({"source_requirement_ids": list(by_row[case["row"]]["source_requirement_ids"]) or [f"{OUTSIDE}{case['row']}"]}
                   if links is not None else {"source_requirement_id": requirement["source_requirement_id"]})
        link = by_row.get(case["row"]) or {}
        rows.append({
            **sources, **_verdict_keys(link), "row": case["row"], "key": case["key"],
            "title": case["title"], "objective": case["objective"] if case["objective"].strip() else case["title"],
            "preconditions": [case["preconditions"]] if case["preconditions"].strip() else [],
            "priority": case["priority"] or "MEDIUM", "management": _labelled(case["management"], link),
            "steps": [{"row": step["row"], "action": step["action"], "test_data": step["test_data"] if step["test_data"].strip() else "—",
                       "expectations": split_expected(step["expected"])}
                      for step in case["steps"]],
        })
    return with_digest({"schema_version": "1.0.0", "csv": path, "csv_digest": "sha256:" + hashlib.sha256(data).hexdigest(), "cases": rows,
                        **({"normalized": normalized} if normalized else {}),
                        **({"gaps": gaps(requirements or [], links)} if links is not None else {})})


def slice_value(imported: Mapping[str, Any], plan: Mapping[str, Any], batch_id: str) -> dict[str, Any]:
    """The skeleton of one batch — the imported cases it owns, in the order of the plan, and the normalized cells
    of their rows only.  The last tc-generator input of that batch; the whole skeleton is no batch's input."""
    from tools.batch_assembly import with_digest

    batch = next((row for row in plan.get("batches") or [] if row.get("batch_id") == batch_id), None)
    if batch is None:
        raise ValueError(f"{batch_id} is not a batch of the plan {plan.get('digest')}")
    owned = batch["owned_source_requirement_ids"]
    order = {source: index for index, source in enumerate(owned)}
    cases = sorted((case for case in imported["cases"] if set(case_sources(case)) & set(owned)),  # by its first source
                   key=lambda case: (min(order.get(source, len(order)) for source in case_sources(case)), case["row"]))
    rows = {case["row"] for case in cases} | {step["row"] for case in cases for step in case["steps"]}
    normalized = [cell for cell in imported.get("normalized") or [] if cell["row"] in rows]
    write = write_sources(imported, owned)
    return with_digest({"schema_version": "1.0.0", "csv": imported["csv"], "csv_digest": imported["csv_digest"], "plan_digest": plan["digest"],
                        "batch_id": batch_id, "cases": cases, **({"normalized": normalized} if normalized else {}),
                        **({"write": write} if write else {})})


def write_sources(imported: Mapping[str, Any], owned: list[str]) -> list[str]:
    """The owned source requirements no case of the CSV links — the batch writes new cases for them."""
    gaps = {row["source_requirement_id"] for row in imported.get("gaps") or []}
    return [source for source in owned if source in gaps]


def run_csv(root: Path, attempt: Mapping[str, Any]) -> tuple[str, bytes] | None:
    """``(path, bytes)`` of the CSV of an import run, the bytes as the inventory of the attempt binds them; None otherwise."""
    from tools import pilot_state
    from tools.project_inventory import read_inventory_receipt

    root = Path(root).resolve()
    path = cases_path(root)
    if path is None:
        return None
    baseline = pilot_state.frozen_baseline(root, attempt)
    inventory = read_inventory_receipt(project_of(root), root, root / "inventories" / (str(baseline["inventory_digest"]).removeprefix("sha256:") + ".json"))
    row = next((item for item in inventory["files"] if item["project_path"] == path), None)  # bytes bound by the inventory
    secret = next((item for item in inventory.get("exclusions") or [] if item.get("project_path") == path and item.get("reason_code") == "SECRET_SUSPECTED"), None)
    if row is None:  # nothing of the inventory binds the bytes: refused before anything is read
        if secret is not None:  # left out by a secret rule — not a changed file
            raise CasesImportError("IMPORT_CSV_SECRET", f"{path}: правило секретов {secret.get('rule_id')} — файл не вошёл в опись")
        raise CasesImportError("IMPORT_CSV_CHANGED", path)
    data = project_file(project_of(root), path).read_bytes()
    if row["content_digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
        raise CasesImportError("IMPORT_CSV_CHANGED", path)
    return path, data


def _manifest(root: Path) -> dict[str, Any]:
    """The manifest of the run the strict way (sealed, with its schema, the boundary of the run) — not a second raw read of the file."""
    from tools import pilot_state

    return dict(pilot_state.read_run(Path(root))["manifest"])


def cases_path(root: Path) -> str | None:
    manifest = _manifest(root)
    value = (manifest.get("scan_request") or {}).get("cases")
    return str(value) if value else None


def requirements_artifact(path: str, data: bytes) -> dict[str, Any]:
    """The answer of ``context-marker:requirements`` code builds from the CSV of an import: one requirement per case."""
    return {
        "schema_version": "5.0.0", "stage": "context-marker",
        "artifacts": {"analytics_documentation": {"requirements": source_requirements(path, data, read_cases(data))},
                      "source_code_and_diff": {"sources": [REQUIREMENTS_PLACEHOLDER]}},
        "warnings": [],
    }


def is_code_requirements(root: Path, attempt: Mapping[str, Any], value: Mapping[str, Any]) -> bool:
    """A fact of the journal, not a label — an import without documents whose requirements answer is byte for
    byte the one code builds from the CSV the inventory binds.  Such requirements are the cases, not an OpenSpec reading."""
    root = Path(root).resolve()
    if cases_path(root) is None:
        return False
    manifest = _manifest(root)
    if (manifest.get("scan_request") or {}).get("docs"):
        return False
    try:
        found = run_csv(root, attempt)
    except (CasesImportError, OSError, ValueError):
        return False
    return found is not None and dict(value) == requirements_artifact(*found)


def docs_run(root: Path) -> bool:
    """An import with documents (``scan --cases`` with ``--docs``) — the model answers the requirements step."""
    if cases_path(root) is None:
        return False
    manifest = _manifest(root)
    return bool((manifest.get("scan_request") or {}).get("docs"))


def requirements_answer(root: Path, attempt_id: str) -> Mapping[str, Any]:
    """The recorded answer of ``context-marker:requirements``; refused while there is none."""
    from tools import pilot_state

    answered = [event for event in pilot_state.derive_state(root)["events"] if event.get("attempt_id") == attempt_id
                and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:requirements"]
    if not answered:
        raise CasesImportError("IMPORT_LINKS_NOT_ANSWERED", "нет ответа context-marker:requirements")
    return pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:requirements", str(answered[-1]["artifact_digest"]))["artifact"]


def answer_links(answer: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    documentation = answer["artifacts"]["analytics_documentation"]
    return list(documentation["requirements"]), list(documentation.get("case_links") or [])


def run_skeleton(root: Path, attempt: Mapping[str, Any]) -> dict[str, Any] | None:
    """The skeleton of an import run as its CSV (and, with documents, the links of the requirements answer) gives it."""
    found = run_csv(root, attempt)
    if found is None:
        return None
    if not docs_run(root):
        return imported_value(*found)
    requirements, links = answer_links(requirements_answer(root, str(attempt["attempt_id"])))
    return imported_value(*found, links=links, requirements=requirements)


def run_marker_requirements(root: Path, attempt: Mapping[str, Any], answer: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The requirements of the merged marker of an import with documents; None for any other run (the answer's own)."""
    if not docs_run(root):
        return None
    found = run_csv(root, attempt)
    requirements, links = answer_links(answer)
    return marker_requirements(*found, requirements, links)


def check_requirements_answer(root: Path, attempt: Mapping[str, Any], value: Mapping[str, Any], scope: Any = None) -> None:
    """The links of a model answer of the requirements step of an import with documents, before the write; ``scope`` gives
    the ``tools.cases_scope.Scope`` of the run (called only for such a run) the verdicts are checked against."""
    from tools.cases_scope import ScopeSourceError

    if not docs_run(root):
        return
    path, data = run_csv(root, attempt)
    requirements = value["artifacts"]["analytics_documentation"]["requirements"]
    try:
        found = scope() if scope else None
    except ScopeSourceError as error:  # the file went out of the snapshots after the scan: the scan refuses it first
        raise CasesImportError("IMPORT_CASE_LINKS", str(error)) from None
    require_case_links(read_cases(data), requirements, value["artifacts"]["analytics_documentation"].get("case_links"), found)


def import_requirements(run_root: Path, attempt_id: str) -> Mapping[str, Any]:
    """Answer ``context-marker:requirements`` by code from the CSV of the run; again on an answered step changes nothing."""
    from tools import pilot_state

    root = Path(run_root).resolve()
    path = cases_path(root)
    if path is None:
        raise CasesImportError("IMPORT_NOT_CASES_RUN", "у прогона нет --cases")
    state = pilot_state.derive_state(root)
    attempt = next(item for item in state["attempts"] if item["attempt_id"] == attempt_id)
    stage = "context-marker:requirements"
    if docs_run(root):  # with documents the model answers the requirements and the links, never the code
        raise CasesImportError("IMPORT_LINKS_NOT_ANSWERED", "с --docs требования и связи отвечает модель")
    answered = [event for event in state["events"] if event.get("attempt_id") == attempt_id
                and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == stage]
    if answered:
        result = dict(pilot_state.read_model_stage_artifact(root, attempt_id, stage, str(answered[-1]["artifact_digest"])))
        return {**result, "imported": pilot_state.publish_imported_cases(root, attempt_id)}
    baseline = pilot_state.frozen_baseline(root, attempt)
    path, data = run_csv(root, attempt)
    pilot_state.publish_imported_cases(root, attempt_id)  # the skeleton: the last tc-generator input
    artifact = requirements_artifact(path, data)
    try:  # the answer is checked before its request is written — a refusal leaves no orphan request behind
        pilot_state.check_model_stage_artifact("context-marker:requirements", artifact)
    except ValueError as error:
        raise CasesImportError("IMPORT_REQUIREMENTS_INVALID", str(error)) from None
    pilot_state.publish_code_step_request(root, attempt_id, stage, model_id=IMPORT_MODEL_ID, invocation_id=f"cases-import-{attempt_id[:12]}",
                                          input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"]])  # an import cut here goes on
    published = dict(pilot_state.publish_model_stage_artifact(root, attempt_id, stage, artifact))
    published["warning"] = None  # the import is code, not a model answer
    published["imported"] = pilot_state.publish_imported_cases(root, attempt_id)
    return published
