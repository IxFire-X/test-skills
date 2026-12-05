"""v0.9, B5: the cases of an accepted run carried into a run whose requirements changed while the code of its context did not; the review still
sees the whole set (the user: «Весь набор»).

Here what is carried — the print of a requirement and of its places in the documents, the groups the cases tie, which of the groups go, the fragment
of a carried batch (pure) —, the receipt ``requirement-blocks`` of every run (only prints) and what keeps two runs from having the same code (reads
only).  Doubt is never a carry: a group goes whole or not at all, and only when every requirement of it is found again, exactly once on both sides,
under the same lines of the documents.  The number of a requirement and the numbers of its lines are no part of a print: a requirement put in before
it changes nothing of it.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from tools.digests import json_digest
from tools.doc_sections import headings
from tools.requirement_lines import document_lines, mark_place, recorded_from_line, requirement_marks, run_documents
from tools.schema_validation import schema_diagnostics

MOST_AFFECTED = 0.5  # with over this share of the requirements of the new run affected nothing is carried: the whole run is simpler and no dearer
BLOCKS_KIND = "requirement-blocks"  # the receipt of every run whose plan stands: ``{blocks: {marker_digest, documents, requirements}}``
_BLOCK_ENDS = 3  # a heading of levels 1–3 ends a block; a deeper one is a line of it
_PACK_ROOT = Path(__file__).resolve().parents[1]
_BLOCKS_SCHEMA = _PACK_ROOT / "schemas" / "requirement-blocks.schema.json"


def requirement_print(requirement: Mapping[str, Any]) -> str:
    """What makes a source requirement of two runs the same one: its text and the documents it comes from — computed by the code, never named by a model."""
    return json_digest({"documents": sorted({mark_place(mark)[0] for mark in requirement["provenance"]}), "text": requirement["text"]})


def _lines_at(lines: Sequence[str], numbers: Sequence[int]) -> list[str]:
    return [lines[at - 1].rstrip() for at in numbers if lines[at - 1].strip()]


def _divided(lines: Sequence[str], cited: Collection[int]) -> tuple[dict[int, str], str]:
    """``({cited line: the print of its block}, the print of the rest)`` of one document.  A block starts on a cited line and ends before the next cited
    one or the next heading of levels 1–3; its print takes its lines and the headings it stands under.  The rest is every line outside every block;
    blank lines and trailing blanks count nowhere."""
    levels = {at: level for at, level, _title in headings("\n".join(lines))}
    stops = sorted({*cited, *(at for at, level in levels.items() if level <= _BLOCK_ENDS)})
    blocks, inside = {}, set()
    for start in cited:
        end = next((at for at in stops if at > start), len(lines) + 1)
        under: list[int] = []  # the headings the block stands under, the outermost first
        for at in sorted(at for at in levels if at < start):
            under = [above for above in under if levels[above] < levels[at]] + [at]
        under = [above for above in under if levels[above] < levels.get(start, 7)]  # a cited heading stands under the higher ones only
        blocks[start] = json_digest({"under": _lines_at(lines, under), "lines": _lines_at(lines, range(start, end))})
        inside.update(range(start, end))
    return blocks, json_digest(_lines_at(lines, [at for at in range(1, len(lines) + 1) if at not in inside]))


def requirement_blocks(requirements: Sequence[Mapping[str, Any]], documents: Mapping[str, bytes]) -> dict[str, list[dict[str, Any]]]:
    """The prints of the places of *requirements* in *documents* (project path → bytes), nothing of their texts:

    ``documents``    — by path: the print of the ``rest`` and the ``order`` the requirements stand in it;
    ``requirements`` — in their order: the print of the record, whether it stands word for word on a line it cites (``verbatim``) and the ``blocks``
                       of its lines (``_divided``); a mark that names no line of a document has none."""
    texts = {path: document_lines(documents[path]) for path in sorted(documents)}
    places = [(row, [(path, line) for path, line in requirement_marks(row, texts) if 0 < line <= len(texts[path])]) for row in requirements]
    divided = {path: _divided(lines, {line for _row, found in places for at, line in found if at == path}) for path, lines in texts.items()}
    first = {path: [(min(line for at, line in found if at == path), index, row["source_requirement_id"])
                    for index, (row, found) in enumerate(places) if any(at == path for at, _line in found)] for path in texts}
    return {
        "documents": [{"path": path, "rest": divided[path][1], "order": [item for _line, _index, item in sorted(first[path])]} for path in texts],
        "requirements": [{"source_requirement_id": row["source_requirement_id"], "print": requirement_print(row),
                          "verbatim": any(recorded_from_line(row["text"], texts[path], line) for path, line in found),
                          "blocks": sorted(({"path": path, "digest": divided[path][0][line]} for path, line in found), key=lambda block: (block["path"], block["digest"]))}
                         for row, found in places],
    }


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


def _found_again(source: Sequence[Mapping[str, Any]], requirements: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """``{id in the source → id in the new run}`` of the requirements whose print stands exactly once on both sides."""
    old = {row["source_requirement_id"]: requirement_print(row) for row in source}
    new = {row["source_requirement_id"]: requirement_print(row) for row in requirements}
    seen, named = Counter(old.values()), Counter(new.values())
    once = {mark: item for item, mark in new.items() if named[mark] == 1}
    return {item: once[mark] for item, mark in old.items() if seen[mark] == 1 and mark in once}


def carry_plan(source: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]],
               same: Callable[[str, str], bool] = lambda _old, _new: True) -> dict[str, Any]:
    """Which groups of *source* — an accepted canonical document — are carried into a run whose marker names *requirements*, its source requirements:

    ``carried``  — ``{requirements: {id in the source → id in the new run}, case_ids}`` of each group carried whole: it has cases, and each of its
                   requirements is found again by its print, exactly once on both sides, and holds *same* (id in the source, id in the new run);
    ``left``     — ``{source_requirement_ids, case_ids, gone}`` of each group of the source that is not: ``gone`` are its requirements the new run
                   does not name any more (removed or changed);
    ``affected`` — the requirements of the new run the generator writes, in their order;
    ``share``    — their share of the requirements of the new run; over :data:`MOST_AFFECTED` nothing is carried and every requirement is affected."""
    old = {row["source_requirement_id"]: requirement_print(row) for row in source["source_requirements"]}
    named = {requirement_print(row) for row in requirements}
    matched = _found_again(source["source_requirements"], requirements)
    carried: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    for sources, cases in tied_groups(source):
        if cases and all(item in matched and same(item, matched[item]) for item in sources):
            carried.append({"requirements": {item: matched[item] for item in sources}, "case_ids": cases})
        else:
            left.append({"source_requirement_ids": sources, "case_ids": cases, "gone": [item for item in sources if old[item] not in named]})
    taken = {item for group in carried for item in group["requirements"].values()}
    new = [row["source_requirement_id"] for row in requirements]
    affected = [item for item in new if item not in taken]
    share = len(affected) / len(new) if new else 1.0
    if share > MOST_AFFECTED:
        carried, affected = [], new
    return {"carried": carried, "left": left, "affected": affected, "share": round(share, 3)}


def _documents_differ(source: Mapping[str, Any], blocks: Mapping[str, Any], matched: Mapping[str, str]) -> str | None:
    """Why the documents of the two runs (``requirement-blocks``) let nothing be carried, or None."""
    before = {row["path"]: row for row in source["documents"]}
    after = {row["path"]: row for row in blocks["documents"]}
    if before.keys() != after.keys():
        return "другой набор документов задачи"
    for path, row in after.items():
        if row["rest"] != before[path]["rest"]:
            return f"изменены строки вне блоков требований: {path}"
        order = [matched[item] for item in before[path]["order"] if item in matched and matched[item] in row["order"]]
        if order != [item for item in row["order"] if item in order]:
            return f"общие требования стоят в другом порядке: {path}"
    return None


def carry_choice(source: Mapping[str, Any], source_blocks: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]],
                 blocks: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`carry_plan` held by the documents: *source_blocks* and *blocks* are the ``requirement-blocks`` of the source and of the new run.  Nothing is
    carried — ``reason`` says why — where the set of documents, a line outside every block or the order of the shared requirements differs, or over
    half is affected; a requirement goes only when its record stands word for word on a line it cites, on both sides, with the same blocks."""
    reason = _documents_differ(source_blocks, blocks, _found_again(source["source_requirements"], requirements))
    prints = {row["source_requirement_id"]: requirement_print(row) for row in source["source_requirements"]}
    theirs = {row["source_requirement_id"]: row for row in source_blocks["requirements"]}
    mine = {row["source_requirement_id"]: row for row in blocks["requirements"]}

    def same(old: str, new: str) -> bool:
        before, after = theirs.get(old), mine.get(new)
        return (reason is None and before is not None and after is not None and before["print"] == prints[old]
                and before["verbatim"] and after["verbatim"] and bool(after["blocks"]) and before["blocks"] == after["blocks"])

    plan = carry_plan(source, requirements, same)
    return plan if plan["carried"] else {**plan, "reason": reason or "затронуто больше половины требований"}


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


def run_blocks(root: Path, attempt_id: str, state: Mapping[str, Any], requirements: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """:func:`requirement_blocks` over the documents of a run as its receipts hold them; None where one of them is changed or gone — nothing is proved then."""
    documents = run_documents(root, attempt_id, state)
    return None if None in documents.values() else requirement_blocks(requirements, documents)


def _marker_answers(state: Mapping[str, Any], attempt_id: str) -> list[str]:
    return [str(event["artifact_digest"]) for event in state["events"] if event.get("attempt_id") == attempt_id
            and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"]


def publish_blocks(root: Path) -> None:
    """Write the receipt ``requirement-blocks`` of a run whose plan stands, once; the repeat of a call cut after the plan writes it.  A run that cannot
    have it — closed, left, a document changed, no plan — goes on without: it is no source of a carry, and no command of it fails for that."""
    from tools import pilot_state
    from tools.run_store import project_of

    try:
        root = Path(root).resolve()
        state = pilot_state.derive_state(root)
        attempt = state["attempts"][-1]
        attempt_id = str(attempt["attempt_id"])
        if attempt["state"] == "TERMINAL" or pilot_state.publication_in(state, attempt_id, BLOCKS_KIND) is not None:
            return
        pilot_state.refuse_left(state["events"], attempt_id)
        plan = pilot_state.generator_input(project_of(root), root, state, attempt_id, "plan")
        blocks = run_blocks(root, attempt_id, state, plan["source_requirements"])
        if blocks is not None:
            pilot_state.publish_bound(root, attempt_id, BLOCKS_KIND, {"blocks": {"marker_digest": _marker_answers(state, attempt_id)[0], **blocks}})
    except (IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        return


def _check_requirement_blocks(project: Path, root: Path, attempt: Mapping[str, Any], kind: str, receipt: Mapping[str, Any], state: Mapping[str, Any],
                              common: set[str], identity_matches: bool) -> None:
    value = receipt.get("blocks")
    if (set(receipt) != common | {"blocks"} or not identity_matches or schema_diagnostics(value, _BLOCKS_SCHEMA, _PACK_ROOT)
            or value["marker_digest"] not in _marker_answers(state, str(attempt["attempt_id"]))):
        raise ValueError(f"invalid {kind} receipt")


# a kind -> its check (``pilot_state._validate_factual_receipt`` takes it from here)
RECEIPT_CHECKS = {BLOCKS_KIND: _check_requirement_blocks}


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
