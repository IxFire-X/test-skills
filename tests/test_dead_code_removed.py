"""A4-1: code that no entry point of the package reaches does not come back to ``tools/``."""
from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
REMOVED = frozenset((
    "render_zephyr_xml",  # the XML export is off; the CSV one is the export
    "atomic_write_confined_bytes",  # only the ``_at_root`` writer is used
    "generator_input_digest",  # the public wrapper had no caller; ``_generator_input_digest`` stays
    "cases_scope_files", "skillsrc_preflight",  # public aliases of ``_cases_scope_files`` / ``_skillsrc_preflight`` in run_scan; no caller
    "java_class_holds_its_tests",  # no caller; ``java_class_test_count`` is what the callers use
    "run_phase_one_spine", "resume_phase_one_spine", "finalize_phase_one_spine",  # the tests build a run through tests/spine_helpers.py
))


def test_removed_functions_are_not_defined_in_tools() -> None:
    found = []
    for path in sorted(TOOLS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (node.name in REMOVED or (path.name == "test_case_projections.py" and node.name.startswith("_xml_"))):
                found.append(f"{path.name}:{node.name}")
            if isinstance(node, ast.Assign):  # an alias ``name = _name`` brings a removed name back too
                found.extend(f"{path.name}:{target.id}" for target in node.targets if isinstance(target, ast.Name) and target.id in REMOVED)
    assert not found
