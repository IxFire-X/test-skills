"""Ratchet: the circles of modules that import each other do not grow while they are being untangled.

``test_layers`` holds the direction of the imports at the top of a module; this one holds the circles over all of them: at the top, inside
``if``/``try``, inside a function or a class.  A circle is a strongly connected part of more than one module.  Under ``if TYPE_CHECKING:``
an import is not counted, in the ``else`` of it it is.  Not seen, and said once here: an import through ``importlib`` or ``__import__``.
The circles of today are listed in ``KNOWN`` — the list only shrinks: a module that left its circle leaves the list."""
from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"

KNOWN: tuple[frozenset[str], ...] = (
    frozenset((
        "answer_normalizer api_contract batch_assembly build_context call_trace canonical_document carry case_audit case_projections "
        "case_selection cases_import change_check check_page check_run code_skeleton collection_file collection_postman complement "
        "confined_output context_marker_parts discover_project doc_check doc_pictures doc_sections doctor effective_canonical "
        "existing_tests finalize_attempt fixes init_skillsrc json_cli model_inputs model_records model_steps next_step open_runs "
        "orchestrate_test_case_revision output_guard pause_text pilot_state project_inventory publish_test_case_bundle pult ready "
        "requirement_lines requirements_file reuse_evidence review_canaries review_edits review_fit review_ledger review_view "
        "revision_selection run_closure run_facts run_journal run_lock run_pipeline run_receipts run_report run_scan run_store scan_plan "
        "scope_pause skillsrc_manifest stack_catalog stage_steps stand step_size style_samples validate_artifact zephyr_csv "
        "zephyr_template_export"
    ).split()),
    frozenset("execution_journal generated_delta quarantine repair_circle run_tests".split()),
    frozenset("contract_check release_manifest".split()),
)


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def _imports(node: ast.AST, modules: set[str]) -> set[str]:
    """The modules of ``tools/`` taken anywhere inside ``node``."""
    if isinstance(node, ast.Import):
        return {alias.name.split(".")[1] for alias in node.names if alias.name.startswith("tools.")} & modules
    if isinstance(node, ast.ImportFrom):
        path = (["tools"] if node.level == 1 else []) + (node.module.split(".") if node.module else [])
        if node.level > 1 or path[0] != "tools":
            return set()
        return ({path[1]} if len(path) > 1 else {alias.name for alias in node.names}) & modules
    runs = node.orelse if isinstance(node, ast.If) and _is_type_checking(node.test) else ast.iter_child_nodes(node)
    return set().union(*(_imports(child, modules) for child in runs))


@cache
def graph(tools: Path) -> dict[str, set[str]]:
    paths = sorted(tools.glob("*.py"))
    modules = {path.stem for path in paths}
    return {path.stem: _imports(ast.parse(path.read_text(encoding="utf-8")), modules) - {path.stem} for path in paths}


def circles(takes: dict[str, set[str]]) -> set[frozenset[str]]:
    def reached(start: str) -> set[str]:
        seen: set[str] = set()
        queue = [start]
        while queue:
            new = takes[queue.pop()] - seen
            seen |= new
            queue += new
        return seen

    reach = {name: reached(name) for name in takes}
    return {frozenset(other for other in reach[name] if name in reach[other]) for name in takes if name in reach[name]}


def grown(takes: dict[str, set[str]], known: tuple[frozenset[str], ...]) -> list[str]:
    """One line for each module that stands in a circle of today and not in the recorded circle nearest to it."""
    lines = []
    for circle in circles(takes):
        home = max(known, key=lambda one: len(one & circle), default=frozenset()) & circle
        for name in sorted(circle - home):
            takers = sorted(other for other in circle if name in takes[other])
            lines.append(f"{name}: takes {', '.join(sorted(takes[name] & circle))}; is taken by {', '.join(takers)}")
    return sorted(lines)


def left(takes: dict[str, set[str]], known: tuple[frozenset[str], ...]) -> list[str]:
    """The recorded modules that are out of what remains of their circle; with ``grown`` empty too, the record equals the circles of today."""
    now = circles(takes)
    return sorted(name for one in known for name in one - max(now, key=lambda circle: len(circle & one), default=frozenset()))


def test_no_circle_grows_and_no_two_of_them_merge() -> None:
    lines = grown(graph(TOOLS), KNOWN)
    assert not lines, "new in a circle of imports:\n" + "\n".join(lines)


def test_a_module_that_left_its_circle_leaves_the_list() -> None:
    lines = left(graph(TOOLS), KNOWN)
    assert not lines, f"no longer in the recorded circle, take them out of KNOWN: {lines}"


def _tree(tmp_path: Path, **files: str) -> dict[str, set[str]]:
    for name, text in files.items():
        (tmp_path / f"{name}.py").write_text(text, encoding="utf-8")
    return graph(tmp_path)


def test_each_form_of_import_counts_also_inside_a_function_and_a_try(tmp_path: Path) -> None:
    takes = _tree(tmp_path, low="", a="def later():\n    from tools import low\n", b="try:\n    from tools.low import x\nexcept ImportError:\n    pass\n",
                  c="if True:\n    import tools.low\n", d="from . import low\n", e="from .low import x\n", f="import json\nfrom pathlib import Path\n")
    assert takes == {"low": set(), "a": {"low"}, "b": {"low"}, "c": {"low"}, "d": {"low"}, "e": {"low"}, "f": set()}


def test_an_import_under_type_checking_does_not_count_and_the_else_of_it_does(tmp_path: Path) -> None:
    takes = _tree(tmp_path, a="if TYPE_CHECKING:\n    from tools import b\nelse:\n    from tools import c\n", b="", c="")
    assert takes["a"] == {"c"}


def test_two_modules_that_take_each_other_are_a_circle_and_a_chain_is_not(tmp_path: Path) -> None:
    takes = _tree(tmp_path, a="from tools import b\n", b="def later():\n    from tools import a\n", c="from tools import a, d\n", d="")
    assert circles(takes) == {frozenset({"a", "b"})}


def test_a_new_module_in_a_circle_and_a_merge_of_two_circles_are_named() -> None:
    known = (frozenset("abc"), frozenset("de"))
    takes = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"e"}, "e": {"d"}, "f": {"a"}}
    assert grown(takes, known) == []
    assert grown({**takes, "c": {"a", "f"}}, known) == ["f: takes a; is taken by c"]
    assert grown({**takes, "c": {"a", "d"}, "e": {"d", "a"}}, known) == ["d: takes e; is taken by c, e", "e: takes a, d; is taken by d"]


def test_a_module_that_left_and_a_circle_that_is_gone_are_named() -> None:
    known = (frozenset("abc"), frozenset("de"))
    assert left({"a": {"b"}, "b": {"a"}, "c": {"a"}, "d": {"e"}, "e": set()}, known) == ["c", "d", "e"]
    assert left({"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"e"}, "e": {"d"}}, known) == []
