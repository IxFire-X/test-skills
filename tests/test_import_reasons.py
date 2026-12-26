"""Ratchet: an import inside a function says why it is not at the top of the module, or it is one of the old ones counted here.

The reason is what the code already writes: a ``#`` comment on the line of the import, or a comment line right above it.  The count of the
imports without one, per module of ``tools/``, may only fall: a new import inside a function without a reason is refused, and a module whose
count fell takes the smaller number into ``KNOWN`` in the same change.  A function nested in a function is counted once (by file and line)."""
from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
KNOWN = {
    "accepted_set.py": 2,
    "api.py": 1,
    "api_contract.py": 1,
    "assemble_sections.py": 12,
    "automation_text.py": 1,
    "automation_validation.py": 3,
    "autotest_hints.py": 2,
    "batch_assembly.py": 9,
    "build_context.py": 4,
    "build_trace_document.py": 8,
    "call_trace.py": 5,
    "carry.py": 28,
    "cases_import.py": 13,
    "code_skeleton.py": 4,
    "confined_output.py": 5,
    "context_marker_parts.py": 1,
    "contract_check.py": 3,
    "discover_project.py": 3,
    "doc_sections.py": 2,
    "doctor.py": 4,
    "effective_canonical.py": 8,
    "exec_commands.py": 52,
    "exec_runner.py": 5,
    "execution_adapters.py": 1,
    "execution_journal.py": 1,
    "existing_tests.py": 14,
    "finalize_attempt.py": 3,
    "generated_delta.py": 20,
    "init_skillsrc.py": 9,
    "json_cli.py": 1,
    "model_inputs.py": 25,
    "model_records.py": 17,
    "model_steps.py": 26,
    "open_runs.py": 3,
    "orchestrate_test_case_revision.py": 55,
    "pilot_state.py": 1,
    "project_inventory.py": 5,
    "publish_test_case_bundle.py": 2,
    "quarantine.py": 2,
    "ready.py": 6,
    "refusal_log.py": 6,
    "release_manifest.py": 1,
    "requirement_lines.py": 1,
    "requirements_file.py": 3,
    "reuse_evidence.py": 1,
    "review_canaries.py": 13,
    "review_edits.py": 6,
    "review_steps.py": 25,
    "review_view.py": 22,
    "revision_selection.py": 5,
    "run_closure.py": 2,
    "run_facts.py": 16,
    "run_journal.py": 5,
    "run_lock.py": 4,
    "run_pipeline.py": 32,
    "run_receipts.py": 2,
    "run_report.py": 62,
    "run_scan.py": 27,
    "run_status.py": 17,
    "run_store.py": 1,
    "run_tests.py": 24,
    "scope_pause.py": 16,
    "skillsrc_manifest.py": 3,
    "stage_steps.py": 18,
    "stand.py": 8,
    "step_size.py": 45,
    "style_samples.py": 1,
    "case_projections.py": 1,
    "trace_check.py": 5,
    "validate_artifact.py": 4,
    "zephyr_template.py": 1,
    "zephyr_template_export.py": 10,
}


def _without_reason(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    found = {node.lineno for function in ast.walk(ast.parse(text)) if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
             for node in ast.walk(function) if isinstance(node, (ast.Import, ast.ImportFrom))}
    return sum(1 for number in found if "#" not in lines[number - 1] and not (number > 1 and lines[number - 2].strip().startswith("#")))


def test_no_module_gets_more_imports_inside_functions_without_a_reason() -> None:
    grown = {path.name: (KNOWN.get(path.name, 0), now) for path in sorted(TOOLS.glob("*.py")) if (now := _without_reason(path)) > KNOWN.get(path.name, 0)}
    assert not grown, f"an import inside a function with no reason beside it (was, now): {grown}"


def test_a_module_that_lost_old_imports_takes_the_smaller_number() -> None:
    fell = {name: (was, now) for name, was in KNOWN.items() if (now := _without_reason(TOOLS / name)) < was}
    assert not fell, f"lower KNOWN (was, now): {fell}"
