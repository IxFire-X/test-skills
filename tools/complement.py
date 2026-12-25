"""«Дополни набор»: a new run takes an accepted «Только кейсы» set whole, byte for byte, and writes only the checks it lacks.

The base is the effective canon of the source run, read from its journal.  The new run is a carry (``tools.carry``) whose every batch of the source's plan is
mixed: the code pastes the base cases into the answer, the generator writes what is missing.  The canon names the base (``base_cases``): the review takes out only
what was added (``revision_selection``), and the added cases stand after the base."""
from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools import model_inputs, run_lock
from tools.carry import BLOCKS_KIND, changed_by_the_template, earlier_of, leaning_whole, tied_groups
from tools.effective_canonical import read_effective_canonical_if_present
from tools.fixes import COMPLEMENT_SETTINGS_HUMAN as SETTINGS
from tools.fixes import COMPLEMENT_UPDATED_HUMAN as UPDATED
from tools.model_records import as_recorded
from tools.names import PROFILE_CASES_ONLY
from tools.orchestrate_test_case_revision import journal_assembly, shown_numbers
from tools.pult import case_kinds
from tools.requirement_lines import run_views
from tools.review_canaries import verify
from tools.revision_selection import blocking_named, coverage_gaps
from tools.run_journal import closure_cache
from tools.run_receipts import read_attempt_receipt
from tools.run_store import read_run

NOT_ACCEPTED, CHANGED = "COMPLEMENT_SOURCE_NOT_ACCEPTED", "COMPLEMENT_SOURCE_CHANGED"
LAST = "last"  # ``scan --complement`` given no run: the newest accepted run of cases
ONLY_CASES = "Дополнить можно только принятый набор «Только кейсы»."
MOVED_ON = "Документ или код изменились после того прогона. Сначала обычный повтор, потом «дополни набор»."
KIND_WORDS = {"neg": "проверки отказа", "edge": "проверки границы", "pos": "проверки обычного случая", "none": "ни одной проверки"}  # «закрывает пропуск: у LIST-2 не было …»
NOTES_SHOWN, NOTE_CHARS = 10, 300  # the notes of the review to the base the report carries
TAKEN = ("--docs", "--module", "--profile", "--target", "--cases", "--check", "--reference", "--pause")  # what a complement takes from its source: not given beside --complement


class ComplementRefused(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.said = code, message


def of_run(root: Path) -> Mapping[str, Any] | None:
    """``{run_id, base_digest}`` of a run that complements another, from its manifest; None for any other run (and where the manifest does not read)."""
    try:
        found = read_run(Path(root))["manifest"].get("scan_request", {}).get("complement")
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None
    return found if isinstance(found, Mapping) else None


def kind_refused(run: Mapping[str, Any]) -> str | None:
    """Why a run of this kind is no source (``profile``, ``check``, ``cases`` of its manifest); None for an ordinary run of cases."""
    if run.get("check"):
        return "это прогон проверки, а не набор"
    if run.get("cases"):
        return "это прогон по готовым кейсам из CSV"
    return None if run.get("profile") == PROFILE_CASES_ONLY else "это прогон с автотестами"


def read_source(project: Path, run_id: str, wait: float | None = None) -> tuple[dict[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    """``(source, its scan request, its effective canon)`` of an accepted run of cases, read strictly under its lock; reads only."""

    run = Path(project) / ".pilot-runs" / run_id
    if not re.fullmatch(r"[0-9a-f]{32}", run_id) or not (run / "events.jsonl").is_file():
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Нет такого прогона.")
    try:
        with as_recorded(run):  # its documents may have changed since: compared apart
            manifest = read_run(run)["manifest"]  # its kind first: a run of a check holds no answers a source is made of
            request = manifest.get("scan_request") or {}
            why = kind_refused({"profile": manifest.get("policy_profile"), "check": request.get("check"), "cases": request.get("cases")})
            source = None if why else model_inputs.run_source(project, run_id, wait=wait)
            if source is not None and source["attempt"].get("state") != "TERMINAL":
                why = "Тот прогон не закрыт: сначала `finish`."
            accepted = not why and source["verdict"] in (*model_inputs.ACCEPTED_REVIEW, "ТРЕБУЕТ ДОРАБОТКИ")
            effective = read_effective_canonical_if_present(source["root"], str(source["attempt"]["attempt_id"])) if accepted else None
    except run_lock.JournalRefusal:
        raise
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration) as error:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} {str(error).partition('; fix: ')[0][:200]}") from error
    if effective is None:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} {why or 'Ревью того прогона набор не приняло.'}")
    return source, request, effective


def _named_source(project: Path, run_id: str) -> tuple[str, dict[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    """``(the run, *read_source of it)``; ``LAST``: the newest closed run of cases that is a source."""
    if run_id != LAST:
        return (run_id, *read_source(project, run_id))
    from tools.open_runs import closed_cases  # lazy: up the layers

    for found in closed_cases(project):
        with contextlib.suppress(ComplementRefused):
            return (found, *read_source(project, found))
    raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} В проекте такого прогона нет.")


def _settings_alone(project: Path, source: Mapping[str, Any], changed: set[str]) -> bool:
    """Whether the files *changed* since the scan of *source* are ``.skillsrc`` alone, or it and the template of Zephyr it names, new since then: both put back, the set is taken again."""
    from tools.run_journal import frozen_baseline, frozen_inventory  # as ``changed_by_the_template``
    from tools.zephyr_template_export import read_template  # as there

    if changed == {".skillsrc"}:
        return True
    try:
        named = read_template(project, json.loads((project / ".skillsrc").read_bytes())["projection"]["zephyr"]["template"]).path
        files = frozen_inventory(project, source["root"], str(frozen_baseline(source["root"], source["attempt"])["inventory_digest"]))["files"]
        return changed == {named, ".skillsrc"} and all(row["project_path"] != named for row in files)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def _moved_on(project: Path, source: Mapping[str, Any]) -> str | None:
    """Why the set of *source* is not taken as the project is now — the words of the refusal; None where it is taken."""
    from tools.run_scan import baseline_check  # lazy: a command module is a layer above this one

    module = str(source["attempt"].get("module"))
    try:
        found = {} if source["drift"] else baseline_check(project, source["root"], source["attempt"], project if module == "." else project.joinpath(*module.split("/")), of_status=True)
    except (OSError, KeyError, TypeError, ValueError):
        found = {}
    if found.get("rules_changed"):  # a file the rules of this version read otherwise: nobody edited anything
        return UPDATED
    settings = False
    if found.get("status") != "UNCHANGED" and not (found.get("changed") and changed_by_the_template(project, source, found["changed"])):
        settings = _settings_alone(Path(project), source, set(found.get("changed") or ()))
        if not settings:
            return MOVED_ON
    if model_inputs.skill_pack_digest() != source["pack"]:  # before the settings: put back, they would not help
        return UPDATED
    return SETTINGS if settings else None


def adopt(project: Path, args: Any) -> None:
    """``scan --complement RUN``: every condition on the source before a run is made (reads only), then the request of the source as the request of the new run."""
    from tools.run_scan import HostStop  # lazy: a command module is a layer above this one

    given = [flag for flag in TAKEN if getattr(args, flag[2:], None)]
    if given:
        raise HostStop("INVALID_ARGUMENT", f"argument error: с --complement не даются {', '.join(given)}: всё берётся из того прогона", "scan --project <проект> --complement <RUN>")
    try:
        run_id, source, request, effective = _named_source(project, str(args.complement))
    except ComplementRefused as refused:
        raise HostStop(refused.code, refused.said) from refused
    if why := _moved_on(project, source):
        raise HostStop(CHANGED, why, cause={UPDATED: "updated", SETTINGS: "settings"}.get(why, ""))
    args.docs, args.module, args.target, args.reference = list(request.get("docs") or []), request.get("module"), request.get("target"), request.get("reference")
    args.profile, args.no_pause = PROFILE_CASES_ONLY, True  # the scope is the source's: nothing to stop for; a consent to a review in the same session is of this run alone
    args.complement = {"run_id": run_id, "base_digest": effective["document_digest"], "base_review": _review_of(project, source)}


def _review_of(project: Path, source: Mapping[str, Any]) -> str:
    """``fresh`` or ``self``: what the report of the source says of its review, frozen into the manifest — ``self`` where it does not say or does not read."""
    from tools.run_report import build_report  # lazy: run_report imports this module

    try:
        with closure_cache(), as_recorded(source["root"]):
            said = build_report(project, str(source["run_id"]))[0]["review"]
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        return "self"
    return "fresh" if said and "SELF" not in said else "self"


def how_reviewed(of: Mapping[str, Any]) -> str:
    return "в свежем контексте" if of.get("base_review") == "fresh" else "в той же сессии (SELF)"


def review_words(of: Mapping[str, Any]) -> str:
    """Who accepted what, for the report, ``status`` and the page: the base by the review of the source, what is added by the review of this run."""
    return f"Основа принята ревью прогона {str(of['run_id'])[:8]} ({how_reviewed(of)}), дописанное — ревью этого прогона."


def closes(document: Mapping[str, Any], base: set[str]) -> dict[str, list[list[str]]]:
    """Added case id -> ``[source requirement id, kind]``: the kinds of check the requirement had none of in the base (``none``: no case at all).  Code alone counts it."""

    owners = {name: row["source_requirement_id"] for row in document["source_to_canonical_mappings"] for name in row["canonical_requirement_ids"]}

    def sources(case: Mapping[str, Any]) -> list[str]:
        return list(dict.fromkeys(owners[name] for name in case["requirement_ids"] if name in owners))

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


def gap_words(gaps: list[list[str]], names: Mapping[str, str]) -> list[str]:
    return [f"у {names.get(item, '—')} не было {KIND_WORDS[kind]}" for item, kind in gaps]


def _base_notes(root: Path, attempt_id: str, answer: Mapping[str, Any] | None, base: set[str], numbers: Mapping[str, int]) -> list[str]:
    """The blocking findings that name cases of the base and no other: they take nothing out, the person is told (the words of the reviewer: one line, cut)."""
    from tools.pause_text import one_line, shown_words  # lazy: the words of a pause are a layer above this one

    report = ((answer or {}).get("artifacts") or {}).get("validation_report")
    if not isinstance(report, Mapping):
        return []
    candidate = journal_assembly(Path(root), attempt_id)[0]
    notes = []
    for finding, named in blocking_named(candidate, dict(report), verify(Path(root), attempt_id) or ()):
        if named and named <= base:
            who = ", ".join(f"ТК-{numbers[item]}" for item in sorted(named) if item in numbers)
            notes.append(f"{who or '—'}: {shown_words(one_line(finding.get('message') or ''))[:NOTE_CHARS]}")  # the secrets rule reads the whole line, the cut comes after it
    return notes[:NOTES_SHOWN]


def report_facts(root: Path, attempt_id: str, document: Mapping[str, Any] | None, answer: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """``complement`` of the report: the source, who reviewed what and — for an accepted set — what was added, what gaps it closes and the notes to the base."""

    of = of_run(root)
    if of is None:
        return None
    facts: dict[str, Any] = {"from": of["run_id"], "base_review": of.get("base_review") or "self", "review": review_words(of)}
    base = set((document or {}).get("base_cases") or ())
    if not base:
        return facts
    try:
        numbers = shown_numbers(Path(root), attempt_id, document)
        added = [case["case_id"] for case in document["test_cases"] if case["case_id"] not in base]
        if refused := {case["case_id"] for case in journal_assembly(Path(root), attempt_id)[0]["test_cases"]} - {case["case_id"] for case in document["test_cases"]} - base:
            facts["refused"] = len(refused)
        facts.update(kept=len(base), added=added, labels=[f"ТК-{numbers[item]}" for item in added], closes=closes(document, base))
        if notes := _base_notes(root, attempt_id, answer, base, numbers):
            facts["base_notes"] = notes
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration):
        pass  # the words of who reviewed what stay; the report says no number it does not know
    return facts


def nothing_added(facts: Mapping[str, Any]) -> str:
    """The words of a complement that left the set as it was: nothing was lacking, or the review took none of what was written."""
    same = f"набор тот же, что в прогоне {str(facts['from'])[:8]}."
    return f"Дописано кейсов: {facts['refused']}, ревью их не приняло — {same}" if facts.get("refused") else f"Недостающих проверок не нашлось: {same}"


def lacking(project: Path, run_id: str) -> int:
    """How many requirements of the accepted set of the run ``run_id`` have no case — what «дополни набор» would write; 0 where the run is no source of it."""
    try:
        source, _request, effective = read_source(project, run_id)
        count = len(choice(effective["document"])["needs"])
        return count if count and not _moved_on(project, source) else 0  # the word is offered only where it would not be refused
    except (OSError, KeyError, TypeError, ValueError):  # ``ComplementRefused`` among them: a run that is no source gets no offer
        return 0


def choice(canon: Mapping[str, Any]) -> dict[str, Any]:
    """What a carry takes where it takes everything: every group and case; ``needs`` — the canonical requirements the review left without a case; ``base`` — the ids in order."""

    owners = {name: row["source_requirement_id"] for row in canon["source_to_canonical_mappings"] for name in row["canonical_requirement_ids"]}
    needs: dict[str, dict[str, list[str]]] = {}
    for creq in coverage_gaps(dict(canon)):
        needs.setdefault(owners[creq], {"kinds": [], "creq": []})["creq"].append(creq)
    ids = [case["case_id"] for case in canon["test_cases"]]
    return {"carried": [{"requirements": {item: item for item in sources}, "case_ids": list(cases)} for sources, cases in tied_groups(canon)],
            "left": [], "affected": [], "share": 0.0, "cases": {"total": len(ids), "kept": len(ids)},
            "items": [{"case_id": case_id, "taken": True, "code": None} for case_id in ids], "needs": needs, "base": ids}


def found(project: Path, root: Path, run_id: str, wait: float | None = None) -> dict[str, Any]:
    """The source of a complement as a carry reads one (``carry.read_source``, ``carry_choice``): every base case carried."""

    of = of_run(root)
    if of is None or run_id != of["run_id"]:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Дополняется прогон {of and of['run_id']}, а не {run_id}.")
    source, _request, effective = read_source(project, run_id, wait)
    if effective["document_digest"] != of["base_digest"]:
        raise ComplementRefused(CHANGED, f"набор прогона {run_id} не тот, что при scan")
    satt = str(source["attempt"]["attempt_id"])
    with as_recorded(source["root"]):
        held = model_inputs.strict_read(run_id, BLOCKS_KIND, lambda: read_attempt_receipt(source["root"], satt, BLOCKS_KIND, "ARTIFACT_PUBLISHED"))
        answers = model_inputs.strict_read(run_id, "tc-generator answers", lambda: journal_assembly(source["root"], satt)[2])
        earlier = earlier_of(project, source)
    views = (run_views(source["root"]), run_views(root))
    return {"source": source, "effective": effective, "blocks": held["record"]["blocks"], "blocks_digest": held["digest"], "answers": answers,
            "choice": {**choice(effective["document"]), "leaning": leaning_whole(effective["document"], earlier, views[0])}, "earlier": earlier, "views": views}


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
