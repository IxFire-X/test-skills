"""«Дополни набор»: a new run takes an accepted «Только кейсы» set whole, byte for byte, and writes only the checks it lacks.

The base is the effective canon of the source run, read from its journal.  The new run is a carry (``tools.carry``) whose every batch of the source's plan is
mixed: the code pastes the base cases into the answer, the generator writes what is missing.  The canon names the base (``base_cases``): the review takes out only
what was added (``revision_selection``), and the added cases stand after the base."""
from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools import model_inputs, run_lock, run_outcome
from tools.accepted_set import read_effective_canonical_if_present
from tools.model_records import as_recorded, of_run
from tools.names import NO_CASE_NAMED, PROFILE_CASES_ONLY, one_line, titles_by_number, with_titles
from tools.orchestrate_test_case_revision import journal_assembly, shown_numbers
from tools.pult import case_kinds
from tools.review_canaries import verify
from tools.revision_selection import blocking_named
from tools.run_store import read_run
from tools.secret_rules import shown_words

WRONG = "неверный"  # the one reason of ``selection_line.WHY`` that leaves the requirement to be checked anew
NOT_ACCEPTED, CHANGED = "COMPLEMENT_SOURCE_NOT_ACCEPTED", "COMPLEMENT_SOURCE_CHANGED"
LAST = "last"  # ``scan --complement`` given no run: the newest accepted run of cases
BY_EXPORT = "это прогон по вашей выгрузке: новые проверки к нему не дописываются"
ONLY_CASES = "Дополнить можно только принятый набор «Только кейсы»."
NOTES_SHOWN, NOTE_CHARS = 10, 300  # the notes of the review to the base the report carries


class ComplementRefused(ValueError):
    """``cause`` ``export``: the run *run* took the cases of the person's file; ``has_set``: it left an accepted set."""

    def __init__(self, code: str, message: str, cause: str = "", run: str = "", has_set: bool = False) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.said, self.cause, self.run, self.has_set = code, message, cause, run, has_set


def kind_refused(run: Mapping[str, Any]) -> str | None:
    """Why a run of this kind is no source (``profile``, ``check``, ``cases`` of its manifest); None for an ordinary run of cases."""
    if run.get("check"):
        return "это прогон проверки, а не набор"
    if run.get("cases"):
        return BY_EXPORT
    return None if run.get("profile") == PROFILE_CASES_ONLY else "это прогон с автотестами"


def read_source(project: Path, run_id: str, wait: float | None = None) -> tuple[dict[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    """``(source, its scan request, its effective canon)`` of an accepted run of cases, read strictly under its lock; reads only."""

    run = Path(project) / ".pilot-runs" / run_id
    if not re.fullmatch(r"[0-9a-f]{32}", run_id) or not (run / "events.jsonl").is_file():
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Нет такого прогона.")
    by_export, source, effective = False, None, None
    try:
        with as_recorded(run):  # its documents may have changed since: compared apart
            manifest = read_run(run)["manifest"]  # its kind first: a run of a check holds no answers a source is made of
            request = manifest.get("scan_request") or {}
            why = kind_refused({"profile": manifest.get("policy_profile"), "check": request.get("check"), "cases": request.get("cases")})
            by_export = why == BY_EXPORT  # refused whatever it holds; whether it left a set tells whether it may be passed over
            source = None if why and not by_export else model_inputs.run_source(project, run_id, wait=wait)
            if source is not None and source["attempt"].get("state") != "TERMINAL":
                why = "Тот прогон не закрыт: сначала `finish`."
            accepted = source is not None and (by_export or not why) and source["verdict"] in (*model_inputs.ACCEPTED_REVIEW, "ТРЕБУЕТ ДОРАБОТКИ")
            effective = read_effective_canonical_if_present(source["root"], str(source["attempt"]["attempt_id"])) if accepted else None
    except run_lock.JournalRefusal:
        raise
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration) as error:
        if not by_export:
            raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} {str(error).partition('; fix: ')[0][:200]}") from error
    if by_export:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Прогон {run_id[:8]}: {BY_EXPORT}.", cause="export", run=run_id, has_set=effective is not None)
    if effective is None:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} {why or 'Ревью того прогона набор не приняло.'}")
    return source, request, effective


def _owners(document: Mapping[str, Any]) -> dict[str, list[str]]:
    """Canonical requirement → every source requirement it stands for: one check may answer for several."""
    owners: dict[str, list[str]] = {}
    for row in document["source_to_canonical_mappings"]:
        for name in row["canonical_requirement_ids"]:
            owners.setdefault(name, []).append(row["source_requirement_id"])
    return owners


def rewrites(document: Mapping[str, Any], taken: Mapping[str, str | None]) -> list[dict[str, Any]]:
    """The canonical requirements to write a case for though the set has one: every case of their requirement was taken out by the person (*taken*: case id -> why), and one of them as a wrong
    one.  A requirement whose cases were all said to be needless or doubles, or taken out with no reason, is left as the person left it."""
    owners = _owners(document)
    checked: dict[str, dict[str, None]] = {}  # the cases of a requirement, in the order of the set
    for case in document["test_cases"]:
        for name in case["requirement_ids"]:
            for owner in owners[name]:
                checked.setdefault(owner, {})[case["case_id"]] = None
    again = {item for item, cases in checked.items() if set(cases) <= set(taken) and any(taken[name] == WRONG for name in cases)}
    rows = [(name, [case["case_id"] for case in document["test_cases"] if name in case["requirement_ids"]]) for name in owners if again & set(owners[name])]
    return [{"creq": name, "taken_out": [{"id": item, **({"why": taken[item]} if taken[item] else {})} for item in cases]} for name, cases in rows if cases]


def how_reviewed(of: Mapping[str, Any]) -> str:
    return "в свежем контексте" if of.get("base_review") == "fresh" else "в той же сессии (SELF)"


def review_words(of: Mapping[str, Any], acceptance: Mapping[str, Any] | None, closed: bool, none: bool = False) -> str:
    """Who accepted what, for the report, ``status`` and the page: the base by the review of the source, what is added by the review of this run — once it has answered."""
    return f"Основа принята ревью прогона {str(of['run_id'])[:8]} ({how_reviewed(of)}), {run_outcome.added_said(acceptance, closed, none)}."


def closes(document: Mapping[str, Any], base: set[str]) -> dict[str, list[list[str]]]:
    """Added case id -> ``[source requirement id, kind]``: the kinds of check the requirement had none of in the base (``none``: no case at all).  Code alone counts it."""

    owners = _owners(document)

    def sources(case: Mapping[str, Any]) -> list[str]:
        return list(dict.fromkeys(owner for name in case["requirement_ids"] for owner in owners.get(name, ())))

    had: dict[str, set[str]] = {}
    for case in document["test_cases"]:
        if case["case_id"] in base:
            for item in sources(case):
                had.setdefault(item, set()).update(case_kinds(case["categories"]))
    found: dict[str, list[list[str]]] = {}
    for case in document["test_cases"]:
        if case["case_id"] in base:
            continue
        gaps = [[item, kind] for item in sources(case) for kind in (case_kinds(case["categories"]) if item in had else ["none"]) if item not in had or kind not in had[item]]
        if gaps:
            found[case["case_id"]] = gaps
    return found


def _base_notes(root: Path, attempt_id: str, answer: Mapping[str, Any] | None, base: set[str], numbers: Mapping[str, int]) -> list[str]:
    """The blocking findings that take nothing out: those that name cases of the base and no other, and where nothing was added those that name no case (else such a one takes out all that
    was added and is said with those cases).  The person is told: the words of the reviewer, one line, cut."""
    report = ((answer or {}).get("artifacts") or {}).get("validation_report")
    if not isinstance(report, Mapping):
        return []
    candidate = journal_assembly(Path(root), attempt_id)[0]
    titles = titles_by_number(candidate, numbers)
    added, notes = {case["case_id"] for case in candidate["test_cases"]} - base, []
    for finding, named in blocking_named(candidate, dict(report), verify(Path(root), attempt_id) or ()):
        if named <= base and (named or not added):
            who = ", ".join(with_titles([f"ТК-{numbers[item]}" for item in sorted(named) if item in numbers], titles))
            notes.append((f"{who or '—'}: " if named else NO_CASE_NAMED) + shown_words(one_line(finding.get('message') or ''))[:NOTE_CHARS])  # the secrets rule reads the whole line, the cut comes after it
    return notes[:NOTES_SHOWN]


def report_facts(root: Path, attempt_id: str, document: Mapping[str, Any] | None, answer: Mapping[str, Any] | None, acceptance: Mapping[str, Any] | None = None, closed: bool = True) -> dict[str, Any] | None:
    """``complement`` of the report: the source, who reviewed what and — for an accepted set — what was added, what gaps it closes and the notes to the base."""

    of = of_run(root)
    if of is None:
        return None
    facts: dict[str, Any] = {"from": of["run_id"], "base_review": of.get("base_review") or "self", "review": review_words(of, acceptance, closed),
                             **({"base_canaries": of["base_canaries"]} if of.get("base_canaries") else {})}  # none in a complement begun by a package before
    base = set((document or {}).get("base_cases") or ())
    if not base:
        return facts
    if acceptance and acceptance.get("outcome") == "PARTIAL" and acceptance.get("accepted") == len(base):  # nothing of what was written was taken
        facts["review"] = review_words(of, acceptance, closed, True)
    try:
        numbers = shown_numbers(Path(root), attempt_id, document)
        added = [case["case_id"] for case in document["test_cases"] if case["case_id"] not in base]
        if refused := {case["case_id"] for case in journal_assembly(Path(root), attempt_id)[0]["test_cases"]} - {case["case_id"] for case in document["test_cases"]} - base:
            facts["refused"] = len(refused)
        facts.update(kept=len(base), added=added, labels=[f"ТК-{numbers[item]}" for item in added], titles=titles_by_number({"test_cases": [case for case in document["test_cases"] if case["case_id"] in added]}, numbers), closes=closes(document, base))
        if notes := _base_notes(root, attempt_id, answer, base, numbers):
            facts["base_notes"] = notes
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        pass  # the words of who reviewed what stay; the report says no number it does not know
    return facts


def scope_answer(decision: Mapping[str, Any]) -> dict[str, Any]:
    """The human's decision on the scope as recorded in the source, in the form ``submit --stage scope`` takes it."""
    if decision["decision"] == "exclude":
        return {"decision": "exclude", "excluded": [row["source_requirement_id"] for row in decision["excluded"]], "reason": decision["excluded"][0]["reason"]}
    return {"decision": "continue", **({"keep": list(decision["keep"])} if decision.get("keep") else {})}


def beyond_base_rows(entry: Mapping[str, Any], cut: Mapping[str, Any], answer: Any) -> list[dict[str, str]]:
    """The rows of the refusal for what an answer of a complement may not write: a case numbered below ``next_numbers``, a canonical requirement of its own."""
    if not isinstance(answer, Mapping) or answer.get("status") != "COMPLETE":
        return []
    namespace, first = str(entry["namespace"]), int(entry["next_numbers"]["case"])
    pasted = {name: {row[key] for row in cut.get(name, ())} for name, key in (("test_cases", "case_id"), ("requirements", "requirement_id"))}
    rows: list[dict[str, str]] = []
    for place, case in enumerate(answer.get("test_cases") if isinstance(answer.get("test_cases"), list) else ()):
        number = re.fullmatch(rf"TC-{re.escape(namespace)}-(\d{{1,9}})", str(case.get("case_id"))) if isinstance(case, Mapping) else None
        if number and int(number.group(1)) < first and case["case_id"] not in pasted["test_cases"]:
            rows.append({"code": "BATCH_ID_CONFLICT", "path": f"/test_cases/{place}", "message": f"номер {case['case_id']} не после основы: новые кейсы — с TC-{namespace}-{first:04d}",
                         "fix": f"новому кейсу дай номер TC-{namespace}-{first:04d} или выше (`next_numbers` в файле готовых кейсов)"})
    for place, row in enumerate(answer.get("requirements") if isinstance(answer.get("requirements"), list) else ()):
        if isinstance(row, Mapping) and row.get("requirement_id") not in pasted["requirements"]:
            rows.append({"code": "BATCH_ID_CONFLICT", "path": f"/requirements/{place}", "message": "дополнение не заводит новых канонических требований",
                         "fix": "убери строку из `requirements`: новый кейс ссылается на каноническое требование из файла готовых кейсов"})
    return rows
