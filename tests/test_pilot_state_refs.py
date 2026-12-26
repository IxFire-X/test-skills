"""Ratchet: how often a module of ``tools/`` reaches for the facade ``pilot_state``.

The facade stays only until the modules take their names from the owners (ARCHITECTURE.md § 3).  The count per module is read from the
syntax tree — a name ``pilot_state``, the attribute ``.pilot_state`` of ``tools``, a name taken by ``from tools.pilot_state import …``
(one for each), ``from tools import pilot_state``, ``import tools.pilot_state`` and the string ``"tools.pilot_state"`` — so a comment or a
docstring is no reference.  A module may not reach more often than ``KNOWN`` says; one that reaches less takes the smaller number into
``KNOWN`` in the same change.  The new numbers are printed by ``python -B -m tests.test_pilot_state_refs`` (paste them into ``KNOWN``)."""
from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
FACADE = "pilot_state"
KNOWN: dict[str, int] = {
    "assemble_sections.py": 5,
    "automation_validation.py": 5,
    "batch_assembly.py": 1,
    "carry.py": 38,
    "carry_records.py": 6,
    "cases_import.py": 23,
    "context_marker_parts.py": 15,
    "contract_check.py": 2,
    "effective_canonical.py": 14,
    "exec_commands.py": 25,
    "exec_runner.py": 1,
    "execution_journal.py": 28,
    "existing_tests.py": 16,
    "finalize_attempt.py": 68,
    "generated_delta.py": 20,
    "init_skillsrc.py": 1,
    "model_inputs.py": 27,
    "model_records.py": 25,
    "model_steps.py": 22,
    "open_runs.py": 4,
    "orchestrate_test_case_revision.py": 58,
    "refusal_log.py": 6,
    "requirement_lines.py": 1,
    "reuse_evidence.py": 3,
    "review_canaries.py": 20,
    "review_steps.py": 28,
    "review_view.py": 13,
    "run_closure.py": 13,
    "run_facts.py": 47,
    "run_pipeline.py": 27,
    "run_report.py": 49,
    "run_scan.py": 14,
    "run_status.py": 6,
    "run_tests.py": 7,
    "scope_pause.py": 26,
    "stage_steps.py": 76,
    "stand.py": 2,
    "step_size.py": 31,
    "zephyr_template_export.py": 7,
}


def count_refs(text: str) -> int:
    """The references to the facade in the text of a module."""
    count = 0
    tree = ast.parse(text)
    names = {FACADE} | {alias.asname for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names
                        if alias.asname and alias.name in (FACADE, f"tools.{FACADE}")}  # ``from tools import pilot_state as pilot``: ``pilot`` is the facade
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in names:
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr == FACADE:
            count += 1
        elif isinstance(node, ast.ImportFrom):
            if node.module == f"tools.{FACADE}":
                count += len(node.names)
            elif node.module == "tools":
                count += sum(1 for alias in node.names if alias.name == FACADE)
        elif isinstance(node, ast.Import):
            count += sum(1 for alias in node.names if alias.name == f"tools.{FACADE}")
        elif isinstance(node, ast.Constant) and node.value in (FACADE, f"tools.{FACADE}"):
            count += 1
    return count


def current() -> dict[str, int]:
    counts = {path.name: count_refs(path.read_text(encoding="utf-8")) for path in sorted(TOOLS.glob("*.py")) if path.stem != FACADE}
    return {name: count for name, count in counts.items() if count}


def test_no_module_reaches_for_the_facade_more_often_than_recorded() -> None:
    grown = {name: (KNOWN.get(name, 0), now) for name, now in current().items() if now > KNOWN.get(name, 0)}
    assert not grown, f"more references to pilot_state (was, now): {grown} — take the name from its owner"


def test_a_module_that_reaches_less_often_takes_the_smaller_number() -> None:
    now = current()
    fell = {name: (was, now.get(name, 0)) for name, was in KNOWN.items() if now.get(name, 0) < was}
    assert not fell, f"lower KNOWN (was, now): {fell}"


def test_a_comment_and_a_docstring_are_no_reference() -> None:
    assert count_refs('"""pilot_state is the facade."""\n# pilot_state.derive_state\nx = 1\n') == 0


def test_every_form_of_the_reference_counts_once() -> None:
    assert count_refs("from tools import pilot_state\nfrom tools.pilot_state import a, b\nimport tools.pilot_state\n") == 4
    assert count_refs("pilot_state.derive_state(x)\ntools.pilot_state.read_run(y)\nz = 'tools.pilot_state'\n") == 3


def test_a_reference_through_a_new_name_of_the_facade_counts_too() -> None:
    assert count_refs("from tools import pilot_state as pilot\npilot.a()\npilot.b()\n") == 3


def test_one_more_reference_makes_the_count_one_more() -> None:
    assert count_refs("pilot_state.a()\npilot_state.b()\n") == count_refs("pilot_state.a()\n") + 1


if __name__ == "__main__":
    print("KNOWN: dict[str, int] = {")
    for name, count in current().items():
        print(f'    "{name}": {count},')
    print("}")
