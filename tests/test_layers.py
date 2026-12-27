"""Ratchet: at the top of a module the package imports only what is below it in the layers of ARCHITECTURE.md § 2.

What the other tests already hold, and this one does not repeat: the cycle of the journal and the patch through the facade
(``test_journal_facade``), the imports inside functions (``test_import_reasons``), the core never takes mode B (``test_exec_split``,
``test_mode_b_split``).  This one holds the direction of the imports at the top of a module (also inside ``if`` and ``try``, never inside
a function): a module of a layer takes only modules of its own layer or below; in the journal the chain runs left to right.
Not seen, and said once here: an import in the body of a class or of a loop, and one through ``importlib`` or ``__import__``; an import under
``if TYPE_CHECKING:`` is not counted either — it runs for the type checker and never for the program.
The modules that § 2 does not name (``…``) are placed here by the table of the same shape; mode B and the tools of development stand
outside the layers.  The upward imports that are still there are listed in ``KNOWN`` — the list only shrinks: a pair that is gone leaves it.
The base and the journal are held by more: no import upward at all, also inside a function, but the named ones (``JOURNAL_KEPT``)."""
from __future__ import annotations

import ast
from pathlib import Path

from tests.test_module_knot import graph
from tools import execution_gate

TOOLS = Path(__file__).resolve().parents[1] / "tools"

COMMANDS = ("api", "run_pipeline", "run_status", "run_scan", "scan_plan", "run_facts", "trust_facts", "run_report", "ready", "doctor", "assemble_sections", "zephyr_template_export", "code_files")
STEPS = ("stage_steps", "next_step", "scope_pause", "step_size", "requirements_file", "pause_text", "review_fit", "review_steps", "check_run", "doc_check", "change_check", "open_runs")
SUBJECT = ("canonical_document", "answer_normalizer", "batch_assembly", "carry", "carry_records", "orchestrate_test_case_revision", "revision_selection", "review_view",
           "review_canaries", "case_projections", "publish_test_case_bundle", "cases_import", "requirement_lines", "build_context",
           "existing_tests",
           # not named by § 2 (its «…»): placed by what they are
           "api_contract", "cases_scope", "code_skeleton", "context_marker_merge", "context_marker_parts", "discover_project",
           "doc_pictures", "finalize_attempt", "init_skillsrc", "marker_notes", "pult", "pult_page", "reference_match", "report_canon", "review_edits", "stand", "style_samples", "design_hints",
           "zephyr_csv", "case_selection", "selection_line", "collection_postman", "collection_file", "check_page", "case_audit", "complement", "run_outcome", "zephyr_template", "load_advice", "zephyr_fates", "zephyr_words", "set_trust", "call_trace", "refusal_log", "named_docs",
           # the steps of the model: they stand on the journal and know what lies in it, so they are no part of it
           "stages", "step_limits", "model_records", "accepted_set", "effective_canonical", "run_closure", "model_inputs", "reuse_evidence", "model_steps", "execution_journal", "validate_artifact")
JOURNAL = ("project_inventory", "run_store", "run_journal", "run_receipts", "review_ledger", "pilot_state")  # a module takes only the ones to its left
BASE = ("confined_output", "output_guard", "schema_validation", "schema_engine", "digests", "clock", "run_lock", "json_cli", "fixes", "command_text", "secret_rules",
        # not named by § 2: the helpers the journal and the base take
        "doc_sections", "drift_scan", "java_text", "module_ids", "names", "openspec_headings", "openspec_scope", "scan_rules", "skillsrc_manifest",
        "stack_catalog", "execution_gate", "pack_registry")
OUTSIDE = ("automation_acceptance", "automation_text", "automation_validation", "autotest_guard", "repair_circle", "repair_shown", "failure_triage", "defect_source", "autotest_hints", "build_trace_document", "code_slices", "execution_adapters", "quarantine",
           "trace_check", "exec_commands", "exec_runner", "run_tests", "generated_delta",  # mode B: the core takes it only through the gate
           "ci_gate", "contract_check", "release_manifest", "render_contract_docs")  # the tools of development: nothing of the package takes them

LAYERS: dict[str, tuple[int, int]] = {
    **{name: (0, 0) for name in COMMANDS}, **{name: (1, 0) for name in STEPS}, **{name: (2, 0) for name in SUBJECT},
    **{name: (3, place) for place, name in enumerate(JOURNAL)}, **{name: (4, 0) for name in BASE},
}

# (importer, imported): the upward imports at the top of a module that are there today; the list only shrinks.
KNOWN: set[tuple[str, str]] = set()

# The two statements of v0.12, over every import, the ones inside a function too (``test_module_knot.graph``):
# 1. the base takes nobody but the base; 2. the journal takes nobody but itself and the base: it does not know what lies in it.
# Not seen: a module that ``execution_gate`` loads by its name: one of mode B, or an owner of a kind of receipt (``JOURNAL_LATE``).
# The one exception of the second statement, with its reason.
JOURNAL_KEPT = {
    # the facade gives the names of the modules above it and carries a patch of a test to each of them: it goes when the facade goes
    **{("pilot_state", name): "facade" for name in ("model_records", "accepted_set", "effective_canonical", "run_closure", "model_inputs", "model_steps")},
}
# A link no import shows, and named here for that: ``run_receipts`` has a receipt judged by the module that owns its kind, and the gate loads
# that module at the check itself (``execution_gate.RECEIPT_OWNERS``).  An owner more is a line here.
JOURNAL_LATE = ("effective_canonical", "run_closure", "model_inputs", "carry")


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def _top_imports(tree: ast.Module, modules: set[str]) -> set[str]:
    """The modules of ``tools/`` a module takes at its top: its statements, and those inside ``if``/``try``/``with`` — not inside a function or a class."""
    found: set[str] = set()

    def visit(body: list[ast.stmt]) -> None:
        for node in body:
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[1] for alias in node.names if alias.name.startswith("tools."))
            elif isinstance(node, ast.ImportFrom):
                parts = (node.module or "").split(".")
                if node.level == 0 and parts[0] == "tools" and len(parts) > 1:
                    found.add(parts[1])
                elif (node.level == 0 and parts == ["tools"]) or (node.level == 1 and not node.module):
                    found.update(alias.name for alias in node.names if alias.name in modules)
                elif node.level == 1 and node.module:
                    found.add(parts[0])
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                for field in ("body", "orelse", "finalbody"):
                    if field == "body" and isinstance(node, ast.If) and _is_type_checking(node.test):
                        continue  # runs for the type checker only; the ``else`` of it runs
                    visit(getattr(node, field, []))
                for handler in getattr(node, "handlers", []):
                    visit(handler.body)

    visit(tree.body)
    return found


def violations(tools: Path, layers: dict[str, tuple[int, int]]) -> set[tuple[str, str]]:
    """The pairs (importer, imported) where a module takes, at its top, a module of a higher layer, or a later one of the chain of the journal."""
    modules = {path.stem for path in tools.glob("*.py")}
    found: set[tuple[str, str]] = set()
    for path in sorted(tools.glob("*.py")):
        if path.stem not in layers:
            continue
        for target in _top_imports(ast.parse(path.read_text(encoding="utf-8")), modules):
            if target == path.stem or target not in layers:
                continue
            (layer, place), (target_layer, target_place) = layers[path.stem], layers[target]
            if target_layer < layer or (layer == target_layer == 3 and target_place > place):
                found.add((path.stem, target))
    return found


def test_no_module_takes_a_higher_layer_at_its_top_but_the_known_ones() -> None:
    assert violations(TOOLS, LAYERS) - KNOWN == set()


def test_a_known_upward_import_that_is_gone_leaves_the_list() -> None:
    assert KNOWN - violations(TOOLS, LAYERS) == set()


def test_every_module_of_tools_has_a_layer_or_stands_outside() -> None:
    assert {path.stem for path in TOOLS.glob("*.py")} - set(LAYERS) - set(OUTSIDE) == set()
    assert (set(LAYERS) | set(OUTSIDE)) - {path.stem for path in TOOLS.glob("*.py")} == set()  # a module that is gone leaves the table


def outward(takes: dict[str, set[str]], inside: set[str]) -> set[tuple[str, str]]:
    """The pairs (importer, imported) where a module of *inside* takes one that is not of it."""
    return {(name, target) for name in inside & set(takes) for target in takes[name] - inside}


def test_the_base_takes_nobody_above_it_even_inside_a_function() -> None:
    assert outward(graph(TOOLS), set(BASE)) == set()


def test_the_journal_does_not_know_what_lies_in_it() -> None:
    found = outward(graph(TOOLS), set(JOURNAL) | set(BASE))
    assert {pair for pair in found if pair[0] in JOURNAL} == set(JOURNAL_KEPT)  # an exception that is gone leaves the list


def test_the_owners_the_journal_asks_through_the_gate_are_the_named_ones() -> None:
    assert execution_gate.RECEIPT_OWNERS == JOURNAL_LATE


def test_an_upward_import_inside_a_function_is_a_pair_that_goes_out(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {"low": "def later():\n    from tools import high\n", "lower": "from tools import low\n", "high": "from tools import low\n"})
    assert outward(graph(folder), {"low", "lower"}) == {("low", "high")}


def _tree(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir()
    for name, text in files.items():
        (folder / f"{name}.py").write_text(text, encoding="utf-8")
    return folder


SMALL = {"low": (3, 0), "middle": (2, 0), "high": (0, 0), "first": (3, 1), "second": (3, 2)}


def test_a_lower_module_that_takes_a_higher_one_is_a_violation_in_each_form_of_import(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {"low": "from tools import high\n", "middle": "from tools.high import x\n", "high": "", "first": "import tools.high\n", "second": ""})
    assert violations(folder, SMALL) == {("low", "high"), ("middle", "high"), ("first", "high")}


def test_a_module_that_takes_a_lower_or_an_equal_layer_is_clean(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {"low": "", "middle": "from tools import low\n", "high": "from tools import middle, low\nfrom tools.middle import y\n", "first": "", "second": ""})
    assert violations(folder, SMALL) == set()


def test_in_the_journal_the_chain_runs_left_to_right(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {"low": "", "middle": "", "high": "", "first": "from tools import second\n", "second": "from tools import first\n"})
    assert violations(folder, SMALL) == {("first", "second")}


def test_an_import_in_a_try_or_an_if_counts_and_one_inside_a_function_does_not(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {"low": "try:\n    from tools import high\nexcept ImportError:\n    pass\n", "middle": "if True:\n    import tools.high\n",
                                          "high": "", "first": "def later():\n    from tools import high\n", "second": ""})
    assert violations(folder, SMALL) == {("low", "high"), ("middle", "high")}


def test_a_relative_import_is_a_violation_in_each_form(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {"low": "from . import high\n", "middle": "from .high import x\n", "high": "", "first": "from .second import y\n", "second": ""})
    assert violations(folder, SMALL) == {("low", "high"), ("middle", "high"), ("first", "second")}


def test_an_import_under_type_checking_does_not_count_and_the_else_of_it_does(tmp_path: Path) -> None:
    folder = _tree(tmp_path / "tools", {
        "low": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from tools import high\n",
        "middle": "import typing\nif typing.TYPE_CHECKING:\n    import tools.high\n",
        "high": "", "first": "if TYPE_CHECKING:\n    pass\nelse:\n    from tools import second\n", "second": ""})
    assert violations(folder, SMALL) == {("first", "second")}
