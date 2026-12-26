"""The context marker in parts: which receipts go to which part (``parts_of``) and which parts may go at the same time (``ready_parts``), with the attempt, its receipts and
its answers as the plan and the merge read them.

A part is the receipts in a row whose worst case fits the model window; what one is asked with is bound by its request.  Not here: the plan of the steps of the marker with their
sizes (``step_size.plan``) and the merge of the answers by code (``stage_steps.merge_parts``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from tools import model_records, run_journal


def _attempt(root: Path) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    state = run_journal.derive_state(root)
    if not state["attempts"]:
        raise ValueError("the run has no attempt yet")
    return state, state["attempts"][-1]


def _receipts(root: Path, state: Mapping[str, Any], attempt_id: str) -> list[Mapping[str, Any]]:
    return model_records.context_receipts(root, attempt_id, state)


def _responses(state: Mapping[str, Any], attempt_id: str) -> dict[str, str]:
    return {str(event["stage_instance_id"]): str(event["artifact_digest"]) for event in state["events"]
            if event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED"
            and str(event.get("stage_instance_id") or "").startswith("context-marker:")}


def _groups(root: Path, attempt_id: str, receipts: list[Mapping[str, Any]], asked: Mapping[str, str], code: Callable[[str, Mapping[str, Any]], int],
            head: list[str], fixed: int, limit: int, budget: int) -> list[list[Mapping[str, Any]]]:
    """The receipts of each part, in publication order.  A part asked keeps the receipts its request binds; any other takes receipts
    in a row while its worst case — ``fixed`` (the requirements view and the role), the maps and every file of its receipts whole —
    stays within ``limit``, the share of the model window of the generator's batches (the model may open every file of its map), and what it
    is sure to read — ``fixed`` and the maps — within ``budget``, the step budget: a group never makes a part that one receipt would not.
    Recorded bytes only (the byte counts of the receipts, the maps of their files); a window of 0 keeps one receipt a part."""
    from tools.model_records import part_receipts

    by_digest = {str(receipt["digest"]): receipt for receipt in receipts}
    bound = {stage: part_receipts(model_records.read_model_request(root, attempt_id, stage, digest)["input_digests"], head)
             for stage, digest in asked.items() if stage.startswith("context-marker:batch-")}
    held = {digest for digests in bound.values() for digest in digests}  # a receipt of a part asked is no other part's
    groups: list[list[Mapping[str, Any]]] = []
    at = 0
    while at < len(receipts):
        stage = f"context-marker:batch-{len(groups) + 1:03d}"
        group = [by_digest[digest] for digest in bound[stage]] if stage in bound else [receipts[at]]
        if group != receipts[at:at + len(group)]:  # a part asked, then the parts before it regrouped (limits or role changed): a receipt would fall out
            names = lambda rows: ", ".join(f"batch-{int(row['batch_index']):03d}" for row in rows)
            start = receipts.index(group[0])
            lost = receipts[at:start] if start > at else group  # skipped by every part, or taken by a part before this one too
            raise ValueError(f"CONTEXT_MARKER_PARTS_REGROUPED: часть {stage} спрошена с квитанциями {names(group)}, а по порядку ей идут "
                             f"{names(receipts[at:at + len(group)])}: квитанции {names(lost)} не попали бы ни в одну часть (лимиты или роль "
                             "изменились после запроса части); fix: начните разметку заново — scan --new-run")
        while (stage not in bound and limit and at + len(group) < len(receipts) and str(receipts[at + len(group)]["digest"]) not in held
               and fixed + sum(code(stage, row) + int(row["byte_count"]) for row in [*group, receipts[at + len(group)]]) <= limit
               and fixed + sum(code(stage, row) for row in [*group, receipts[at + len(group)]]) <= budget):
            group.append(receipts[at + len(group)])
        groups.append(group)
        at += len(group)
    return groups


def _ready(parts: list[Mapping[str, Any]], asked: Mapping[str, str], limit: int) -> list[dict[str, str]]:
    """The parts that may go at the same time, as ``status`` says them (``limits.parts_at_once``, five with no key; at 1 the plan has no ``ready`` and ``status`` says nothing more than ``next``): the parts with no answer,
    those asked first, as they are in flight, then by the order of the plan, at most *limit*; the first is the step ``next`` names.  The requirements step before the parts is the lead's own work — its
    questions go to the person: nothing is ready beside it.  No part is made up; the merge, by the order of the plan, takes the answers in whatever order they came."""
    pending = [str(part["stage"]) for part in parts if not part["done"]]
    if not pending:
        return [{"verb": "submit", "stage": str(parts[-1]["stage"])}]  # every part answered, the merge not: submit repeats it
    ordered = sorted(pending, key=lambda stage: stage not in asked)  # stable
    rows = [{"verb": "submit" if stage in asked else "prepare", "stage": stage} for stage in ordered]
    waiting = any("waits" in part for part in parts)  # the requirements step has no answer: whatever else is asked, no part may go
    return rows[:limit] if ordered[0].startswith("context-marker:batch-") and not waiting else []


# Public names for the plan (``step_size``) and the merge (``stage_steps``): the same objects under names without an underscore.
attempt_of, receipts_of, responses_of = _attempt, _receipts, _responses
parts_of, ready_parts = _groups, _ready
