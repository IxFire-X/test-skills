"""v0.9, B5: the cases of an accepted run carried into a run whose requirements changed while the code of its context did not; the review still
sees the whole set (the user: «Весь набор»).

Here what is carried — the print of a requirement, the groups the cases tie, which of the groups go, the fragment of a carried batch (pure) — and what
keeps two runs from having the same code (reads only; nothing here writes).  Doubt is never a carry: a group goes whole or not at all, and only when every requirement of it is found again, exactly once on both sides.
The number of a requirement and the lines of its document are no part of its print: a requirement put in before it changes nothing of it.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tools.digests import json_digest

MOST_AFFECTED = 0.5  # with over this share of the requirements of the new run affected nothing is carried: the whole run is simpler and no dearer


def document_of(mark: object) -> str:
    """The document of a provenance mark «path:line — text», without its lines; a mark that names no line is its own document."""
    head = str(mark).split(" — ", 1)[0].strip()
    found = re.match(r"(.+?):\d", head)
    return found.group(1) if found else head


def requirement_print(requirement: Mapping[str, Any]) -> str:
    """What makes a source requirement of two runs the same one: its text and the documents it comes from — computed by the code, never named by a model."""
    return json_digest({"documents": sorted({document_of(mark) for mark in requirement["provenance"]}), "text": requirement["text"]})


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


def carry_plan(source: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Which groups of *source* — an accepted canonical document — are carried into a run whose marker names *requirements*, its source requirements:

    ``carried``  — ``{requirements: {id in the source → id in the new run}, case_ids}`` of each group carried whole;
    ``left``     — ``{source_requirement_ids, case_ids, gone}`` of each group of the source that is not: ``gone`` are its requirements the new run
                   does not name any more (removed or changed);
    ``affected`` — the requirements of the new run the generator writes, in their order;
    ``share``    — their share of the requirements of the new run; over :data:`MOST_AFFECTED` nothing is carried and every requirement is affected."""
    old = {row["source_requirement_id"]: requirement_print(row) for row in source["source_requirements"]}
    new = {row["source_requirement_id"]: requirement_print(row) for row in requirements}
    seen, named = Counter(old.values()), Counter(new.values())
    again = {mark: item for item, mark in new.items() if named[mark] == 1 and seen[mark] == 1}  # the print → the one requirement of the new run
    carried: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    for sources, cases in tied_groups(source):
        if cases and all(old[item] in again for item in sources):
            carried.append({"requirements": {item: again[old[item]] for item in sources}, "case_ids": cases})
        else:
            left.append({"source_requirement_ids": sources, "case_ids": cases, "gone": [item for item in sources if old[item] not in named]})
    taken = {item for group in carried for item in group["requirements"].values()}
    affected = [item for item in new if item not in taken]
    share = len(affected) / len(new) if new else 1.0
    if share > MOST_AFFECTED:
        carried, affected = [], list(new)
    return {"carried": carried, "left": left, "affected": affected, "share": round(share, 3)}


def _called(cases: Sequence[Mapping[str, Any]]) -> set[str]:
    """The operations of the project the steps and the setup of the cases call."""
    return {operation["capability_id"] for case in cases for holder in (*case.get("setup", ()), *case["steps"])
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


def cut_fragment(canon: Mapping[str, Any], answered: Mapping[str, Any], carried: Mapping[str, str], plan: Mapping[str, Any],
                 batch: Mapping[str, Any], receipt: Mapping[str, Any]) -> dict[str, Any]:
    """The fragment of a carried batch, written by the code: cut from *canon*, the effective canonical document of the source run, and bound to *batch* of
    the new *plan* (it keeps the namespace of its source batch) with its context *receipt* — ``validate_fragment`` checks it whole, as an answer of a model.
    *carried* — the source requirements of the batch, id in the source → id in the new run; *answered* — the fragment the source batch recorded.  Taken:
    the canonical requirements they map to, the cases of those, the operations the cases call and those *answered* declared that no case of the source calls,
    its questions to the analyst about the requirements taken and its diagnostics (``_diagnostics``).  Of a case only ``display_order`` changes."""
    from tools.batch_assembly import with_digest

    mapped = [{**row, "source_requirement_id": carried[row["source_requirement_id"]]}
              for row in canon["source_to_canonical_mappings"] if row["source_requirement_id"] in carried]
    own = {item for row in mapped for item in row["canonical_requirement_ids"]}
    requirements = [row for row in canon["requirements"] if row["requirement_id"] in own]
    cases = [case for case in canon["test_cases"] if own.intersection(case["requirement_ids"])]  # one that reaches outside is refused by the check, never dropped
    taken = _called(cases) | ({row["capability_id"] for row in answered["operation_capabilities"]} - _called(canon["test_cases"]))
    questions = [{**row, "requirement_ids": named} for row in answered.get("analyst_questions", ())
                 if (named := [item for item in row["requirement_ids"] if item in own])]
    return with_digest({
        "schema_version": "1.0.0", "status": "COMPLETE", "batch_id": batch["batch_id"], "namespace": batch["namespace"], "plan_digest": plan["digest"],
        "header_digest": batch["header_digest"], "context_receipt_digest": batch["context_receipt_digest"], "context_receipt": dict(receipt),
        "owned_source_requirement_ids": list(batch["owned_source_requirement_ids"]), "source_to_canonical_mappings": mapped,
        "requirements": [{**row, "display_order": place} for place, row in enumerate(requirements, 1)],
        "operation_capabilities": [row for row in canon["operation_capabilities"] if row["capability_id"] in taken],
        "test_cases": [{**case, "display_order": place} for place, case in enumerate(cases, 1)],
        "diagnostics": _diagnostics(answered, {*carried, *own, *(case["case_id"] for case in cases)}), **({"analyst_questions": questions} if questions else {}),
    })


def task_documents(project: Path, root: Path) -> set[str]:
    """The documents of the task of a run, as project paths: the whole files its scan took by ``--docs``.  A file named by a section is not one of
    them — the model reads only the section, so an edit anywhere in the file keeps a repeat from carrying."""
    from tools.doc_sections import resolve_spec
    from tools.pilot_state import read_run

    base, found = Path(project).resolve(), set()
    for raw in (read_run(root)["manifest"].get("scan_request") or {}).get("docs") or []:
        path, heading = resolve_spec(base, raw)
        whole = (base / path).resolve()  # an absolute path stays as it is
        if heading is None and whole.is_relative_to(base):
            found.add(whole.relative_to(base).as_posix())
    return found


def _frozen_files(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], *, live: bool) -> dict[str, list[Any]]:
    """What an attempt froze of each project file: its row of the inventory, as «the same project» of a reuse reads it, and what every context
    receipt says of it — read with these bytes, or skipped and why."""
    from tools.model_inputs import comparable_inventory
    from tools.model_records import read_context_selection
    from tools.pilot_state import frozen_baseline, frozen_inventory

    inventory = comparable_inventory(project, frozen_inventory(project, root, str(frozen_baseline(root, attempt)["inventory_digest"])))
    found: dict[str, list[Any]] = {}
    for row in (*inventory["files"], *inventory["exclusions"]):
        found.setdefault(str(row["project_path"]), []).append({key: value for key, value in row.items() if key != "opaque_id"})
    selected = (str(event["artifact_digest"]) for event in state["events"]
                if event.get("attempt_id") == attempt["attempt_id"] and event["event_type"] == "CONTEXT_SELECTED")
    for digest in dict.fromkeys(selected):
        receipt = read_context_selection(root, str(attempt["attempt_id"]), digest, live=live)
        for row in receipt["files"]:
            found.setdefault(str(row["project_path"]), []).append(("read", row["content_digest"]))
        for row in receipt.get("skipped", []):
            if row["reason"] != "CONTEXT_OWN_TEST":  # a test the package wrote itself is no part of the project, as a reuse reads it
                found.setdefault(str(row["project_path"]), []).append(("skipped", row["reason"]))
    return found


def code_differences(project: Path, root: Path, state: Mapping[str, Any], attempt: Mapping[str, Any], source: Mapping[str, Any]) -> list[str]:
    """What keeps the cases of *source* — an earlier run as a reuse reads it: ``run_id``, ``root``, ``state``, ``attempt`` — out of this run besides
    the documents of the task: the inputs of the baseline other than the requirements and the inventory (``.skillsrc``, the profile, the module),
    then every project file the two runs froze otherwise, in the inventory or in the context, the documents of either task aside.  Empty — the
    code of the context is the same."""
    from tools.model_inputs import input_differences

    other = [row["input"] for row in input_differences(source, root, attempt)
             if row["input"] != "requirements" and not row["input"].startswith("inventory")]
    aside = task_documents(project, root) | task_documents(project, source["root"])
    mine = _frozen_files(project, root, state, attempt, live=True)
    theirs = _frozen_files(project, source["root"], source["state"], source["attempt"], live=False)
    return other + sorted(path for path in mine.keys() | theirs.keys() if path not in aside and mine.get(path) != theirs.get(path))
