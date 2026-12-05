"""v0.9, B5: the cases of an accepted run carried into a run whose requirements changed while the code of its context did not; the review still
sees the whole set (the user: «Весь набор»).

Here the pure part — the print of a requirement, the groups the cases tie, which of the groups are carried.  Nothing reads a run or writes.
Doubt is never a carry: a group goes whole or not at all, and only when every requirement of it is found again, exactly once on both sides.
The number of a requirement and the lines of its document are no part of its print: a requirement put in before it changes nothing of it.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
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
