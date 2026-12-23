"""«Дополни набор»: a new run takes an accepted «Только кейсы» set whole, byte for byte, and writes only the checks it lacks.

The base is the effective canon of the source run, read from its journal.  The new run is a carry (``tools.carry``) whose every batch of the source's plan is
mixed: the code pastes the base cases into the answer, the generator writes what is missing.  The canon names the base (``base_cases``): the review takes out only
what was added (``revision_selection``), and the added cases stand after the base."""
from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools.run_store import read_run

NOT_ACCEPTED, CHANGED = "COMPLEMENT_SOURCE_NOT_ACCEPTED", "COMPLEMENT_SOURCE_CHANGED"
ONLY_CASES = "Дополнить можно только принятый набор «Только кейсы»."
MOVED_ON = "Документ или код изменились после того прогона. Сначала обычный повтор, потом «дополни набор»."
UPDATED = "Пакет обновился после того прогона. Сначала обычный повтор, потом «дополни набор»."
PROFILE = "cases-only-v1"
TAKEN = ("--docs", "--module", "--profile", "--target", "--cases", "--reference")  # what a complement takes from its source: not given beside --complement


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
    return None if run.get("profile") == PROFILE else "это прогон с автотестами"


def read_source(project: Path, run_id: str, wait: float | None = None) -> tuple[dict[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    """``(source, its scan request, its effective canon)`` of an accepted run of cases, read strictly under its lock; reads only."""
    from tools import model_inputs, pilot_state, run_lock

    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Нет такого прогона.")
    try:
        with pilot_state.as_recorded(Path(project) / ".pilot-runs" / run_id):  # its documents may have changed since: compared apart
            source = model_inputs.run_source(project, run_id, wait=wait)
            manifest = read_run(source["root"])["manifest"]
            effective = pilot_state.read_effective_canonical(source["root"], str(source["attempt"]["attempt_id"]))
    except run_lock.JournalRefusal:
        raise
    except (OSError, KeyError, TypeError, ValueError, IndexError, StopIteration) as error:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} {str(error).partition('; fix: ')[0][:200]}") from error
    request = manifest.get("scan_request") or {}
    why = kind_refused({"profile": manifest.get("policy_profile"), "check": request.get("check"), "cases": request.get("cases")})
    if not why and source["attempt"].get("state") != "TERMINAL":
        why = "Тот прогон не закрыт: сначала `finish`."
    if why or source["verdict"] not in (*model_inputs.ACCEPTED_REVIEW, "ТРЕБУЕТ ДОРАБОТКИ"):
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} {why or 'Ревью того прогона набор не приняло.'}".strip())
    return source, request, effective


def adopt(project: Path, args: Any) -> None:
    """``scan --complement RUN``: every condition on the source before a run is made (reads only), then the request of the source as the request of the new run."""
    from tools import model_inputs
    from tools.run_scan import HostStop, _baseline_check

    given = [flag for flag in TAKEN if getattr(args, flag[2:], None)]
    if given:
        raise HostStop("INVALID_ARGUMENT", f"argument error: с --complement не даются {', '.join(given)}: всё берётся из того прогона", "scan --project <проект> --complement <RUN>")
    run_id = str(args.complement)
    try:
        source, request, effective = read_source(project, run_id)
    except ComplementRefused as refused:
        raise HostStop(refused.code, refused.said) from refused
    module = str(source["attempt"].get("module"))
    try:
        moved = source["drift"] or _baseline_check(project, source["root"], source["attempt"], project if module == "." else project.joinpath(*module.split("/")), of_status=True).get("status") != "UNCHANGED"
    except (OSError, KeyError, TypeError, ValueError):
        moved = True
    if moved:
        raise HostStop(CHANGED, MOVED_ON)
    if model_inputs.skill_pack_digest() != source["pack"]:
        raise HostStop(CHANGED, UPDATED)
    args.docs, args.module, args.target, args.reference = list(request.get("docs") or []), request.get("module"), request.get("target"), request.get("reference")
    args.profile, args.no_pause, args.pause = PROFILE, True, False  # the scope is the source's: nothing to stop for
    args.accept_self_review = bool(args.accept_self_review or request.get("accept_self_review"))
    args.complement = {"run_id": run_id, "base_digest": effective["document_digest"]}


def choice(canon: Mapping[str, Any]) -> dict[str, Any]:
    """What a carry takes where it takes everything: every group and case; ``needs`` — the canonical requirements the review left without a case; ``base`` — the ids in order."""
    from tools.carry import tied_groups
    from tools.revision_selection import coverage_gaps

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
    from tools import model_inputs, pilot_state
    from tools.carry import BLOCKS_KIND, _earlier
    from tools.orchestrate_test_case_revision import journal_assembly
    from tools.requirement_lines import run_views

    of = of_run(root)
    if of is None or run_id != of["run_id"]:
        raise ComplementRefused(NOT_ACCEPTED, f"{ONLY_CASES} Дополняется прогон {of and of['run_id']}, а не {run_id}.")
    source, _request, effective = read_source(project, run_id, wait)
    if effective["document_digest"] != of["base_digest"]:
        raise ComplementRefused(CHANGED, f"набор прогона {run_id} не тот, что при scan")
    satt = str(source["attempt"]["attempt_id"])
    with pilot_state.as_recorded(source["root"]):
        held = model_inputs.strict_read(run_id, BLOCKS_KIND, lambda: pilot_state.read_attempt_receipt(source["root"], satt, BLOCKS_KIND, "ARTIFACT_PUBLISHED"))
        answers = model_inputs.strict_read(run_id, "tc-generator answers", lambda: journal_assembly(source["root"], satt)[2])
        earlier = _earlier(project, source)
    return {"source": source, "effective": effective, "blocks": held["record"]["blocks"], "blocks_digest": held["digest"], "answers": answers,
            "choice": choice(effective["document"]), "earlier": earlier, "views": (run_views(source["root"]), run_views(root))}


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
