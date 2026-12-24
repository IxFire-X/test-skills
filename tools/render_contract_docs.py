#!/usr/bin/env python3
"""Render deterministic human projections of Pipeline 4.0 machine truth."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from tools.json_cli import JsonArgumentParser
from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT
from tools.stages import ROLES


MARKER = "Generated from `contracts/pipeline.json`. Do not edit manually."
RUNTIME_SIGNATURE_ORDER = ("create_run", "append_event", "create_attempt", "derive_state", "terminal_result", "exit_code")
RESULT_AXIS_ORDER = ("attempt_state", "completion", "verification", "coverage", "reason_code", "accepted")
DURABILITY = ("A run recovers after the process of a command is cut off: the journal is replaced whole, so it is the old one or the new one, "
              "and a journal head one event behind it is finished by the next command that writes. A crash of the operating system and a power "
              "loss are not promised.")
POLICY_ORDER = (PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT)
ADAPTER_ORDER = ("pytest:selected-symbols-v1", "maven-wrapper:selected-symbols-v1", "maven:selected-symbols-v1", "gradle-wrapper:selected-symbols-v1")
STAGE_ORDER = ("orchestrate", *ROLES)


def _table(rows: list[Mapping[str, Any]], columns: list[tuple[str, str]]) -> list[str]:
    header = "| " + " | ".join(title for title, _ in columns) + " |"
    divider = "|" + "|".join("---" for _ in columns) + "|"
    body = ["| " + " | ".join(f"`{row[key]}`" for _, key in columns) + " |" for row in rows]
    return [header, divider, *body]


def _rendered_files(contract: Mapping[str, Any]) -> dict[str, str]:
    contracts = ["# Contract Reference", "", MARKER, "", "## Core Skills", ""]
    contracts.extend(f"- `{name}` — `{contract['skill_files'][name]}`" for name in contract["core_skills"])
    autotest = [row["stage"] for row in contract["stage_registry"] if row["stage"] in contract["core_skills"] and set(row["profiles"]) == {PROFILE_LOCAL_PILOT}]  # the skills of the autotests: not in a delivery of cases only
    if autotest:
        contracts.extend(["", f"{', '.join(f'`{name}`' for name in autotest)}: in the delivery of the profile `cases-and-autotests` only (the delivery of `cases-only` has no file of them)."])
    artifact_rows = [{**row, "component_state": row.get("component_state", "-")} for row in contract["artifact_registry"]]
    schema_rows = [{**row, "component_state": row.get("component_state", "-")} for row in contract["schema_registry"]]
    stages = {row["stage"]: {**row, "profiles": ", ".join(row["profiles"])} for row in contract["stage_registry"]}
    contracts.extend(["", "## Model stage registry", "", *_table([stages[name] for name in STAGE_ORDER], [("Stage", "stage"), ("Role", "role"), ("Role policy", "role_policy"), ("Cardinality", "cardinality"), ("Profiles", "profiles")])])
    contracts.extend(["", "## Projection profiles", "", *_table(contract["projection_profiles"], [("Profile", "id"), ("Format", "format"), ("Mode", "mode"), ("Tenant status", "tenant_status")])])
    contracts.extend(["", "## Artifact registry", "", *_table(artifact_rows, [("Artifact", "id"), ("Phase", "phase"), ("Status", "implementation_status"), ("Semantic ready", "semantic_ready"), ("Component state", "component_state")]), "", "## Schema registry", "", *_table(schema_rows, [("Schema", "id"), ("Phase", "phase"), ("Status", "implementation_status"), ("Target version", "target_version"), ("Semantic ready", "semantic_ready"), ("Component state", "component_state")]), ""])
    pipeline = [f"# Pipeline: {contract['pipeline']}", "", MARKER, "", f"Version: `{contract['version']}`", "", "## Phase 1 public runtime seam", ""]
    pipeline.extend(f"- `{name}{contract['runtime_signatures'][name]}`" for name in RUNTIME_SIGNATURE_ORDER)
    pipeline.extend(["", "## Event order", "", " → ".join(f"`{event['event_type']}`" for event in contract["event_order"]), "", "## Global ordering constraints", ""])
    pipeline.extend(f"- `{constraint['before']} → {constraint['after']}`" + (" (narrow exception)" if constraint.get("narrow_exception") else "") for constraint in contract["global_event_constraints"])
    reviewer = contract["reviewer_session_contract"]
    pipeline.extend(["", "## Reviewer session", "", f"- one session; evidence pairs `{reviewer['evidence_pairs']['minimum']}..{reviewer['evidence_pairs']['maximum']}`; successful verdicts `{reviewer['successful_verdicts']}`", f"- terminal pre-verdict abort verdicts `{reviewer['pre_verdict_abort']['verdicts']}`", f"- forbidden: `{', '.join(reviewer['forbidden'])}`", "", "## Physical lifecycle", "", " → ".join(f"`{step}`" for step in contract["physical_lifecycle"]), "", "## Result axes", ""])
    for name in RESULT_AXIS_ORDER:
        axis = contract["result_axes"][name]
        if name in {"accepted", "reason_code"}:
            pipeline.append(f"- `{name}`: preterminal `{axis['preterminal']}`; terminal `{axis['terminal']}`")
        else:
            pipeline.append(f"- `{name}`: `{', '.join(axis['values'])}`; nullable `{axis['nullable']}`")
    pipeline.extend(["", "## Normative result tuples", ""])
    pipeline.extend(f"- `{name}`: `{json.dumps(contract['result_tuples'][name], ensure_ascii=False, sort_keys=True)}`" for name in ("complete_fail", "execution_unknown", "pre_execution_rework", "early_fatal", "review_context_limit", "invalid_finalization", "partial_automation"))
    policies = {row["id"]: row for row in contract["policy_profiles"]}
    adapters = {row["id"]: row for row in contract["adapter_registry"]}
    pipeline.extend(["", "## Policies", "", *_table([policies[name] for name in POLICY_ORDER], [("Policy", "id"), ("Version", "version"), ("Semantic ready", "semantic_ready")]), "", "## Adapters", "", *_table([adapters[name] for name in ADAPTER_ORDER], [("Adapter", "id"), ("Phase", "phase"), ("Status", "implementation_status"), ("Version", "version")]), "", "## Acceptance predicates", ""])
    for profile in POLICY_ORDER:
        predicates = contract["acceptance_predicates"][profile]
        pipeline.append(f"- `{profile}`: `{', '.join(predicates)}`")
    pipeline.extend(["", "## Exit priority", ""])
    pipeline.extend(f"- `{rule['when']} => {rule['code']}`" for rule in contract["exit_priority"])
    release = contract["release_qualification"]
    pipeline.extend([
        "", "## Release qualification", "",
        f"- package: `{release['package_version']}` via `{release['manifest_path']}`",
        f"- execution profile: `{release['execution_profile_version']}`",
        f"- component state: `{release['component_state']}`; ready tuple: `{json.dumps(release['ready_tuple'])}`",
        f"- core-pilot N/A: `{', '.join(release['not_applicable'])}`",
    ])
    pipeline.append("")
    contracts.extend(["", "## Durability", "", DURABILITY])
    return {contract["projections"]["contracts"]: "\n".join(contracts), contract["projections"]["pipeline"]: "\n".join(pipeline)}


def main() -> int:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    parser.add_argument("--check", action="store_true")
    arguments = parser.parse_args()
    root = Path(arguments.root).resolve()
    contract = json.loads((root / "contracts" / "pipeline.json").read_text(encoding="utf-8"))
    drift: list[str] = []
    for relative_path, contents in _rendered_files(contract).items():
        path = root / relative_path
        if arguments.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != contents:
                drift.append(relative_path)
        else:
            path.write_text(contents, encoding="utf-8", newline="\n")
    if drift:
        print("projection drift: " + ", ".join(drift))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
