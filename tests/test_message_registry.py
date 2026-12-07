"""v0.9 fx9: the one registry of the messages that quote the input (a cell of the CSV, a heading, a line of a document).  A message that quotes the input
passes the one owner of the text a person is shown (``hide_text``, ``quoted_line_rule``, ``hide_passwords``) or is a row here; the watch reddens on a new one."""
from __future__ import annotations

import ast
import csv
import io
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.test_openspec_change_only import CHANGE, DELTA
from tests.test_openspec_selection import _project
from tests.test_task_docs_context import _write
from tools import run_pipeline
from tools.cases_import import refuse_secrets
from tools.style_samples import select
from tools.zephyr_csv import parse_zephyr_csv

TOKEN, VALUE = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2", "Qw" + "erty" + "-9137x"  # a token by its signature, a password by its word: built in pieces
ROOT = Path(__file__).resolve().parent.parent
OWNERS = {"hide_text", "quoted_line_rule", "hide_passwords"}
SCOPE = ("cases_import zephyr_csv doc_sections requirements_file zephyr_template_export cases_scope openspec_scope style_samples "
         "reference_match requirement_lines").split()
B, S, R, T = "test_secret_bypasses::", "test_secret_replace_third::", "test_cases_import::", "test_message_registry::"
# (kind, "module:function,function", the owner a closed row calls, the tests that hold it, why, the number of its quoting interpolations).  Kinds: closed — through the owner; upstream — the text
# of a file the inventory or ``refuse_secrets`` judged first; id — numbers, digests, codes, closed words, paths; carrier — the error class; pattern — no message; debt — v0.10.
ROWS = (
    ("closed", "zephyr_csv:parse_zephyr_csv", "hide_text", (B + "test_no_steps_refusal_does_not_print_a_token_of_the_name", S + "test_a_header_that_is_a_token_of_a_service_is_not_printed"), "Name, header cells", 4),
    ("closed", "doc_sections:find_section", "quoted_line_rule", (B + "test_missing_section_listing_does_not_print_a_heading_with_a_secret",), "headings of a missing section", 6),
    ("closed", "requirements_file:_cell", "quoted_line_rule", ("test_requirements_file::test_a_line_the_inventory_would_call_a_secret_is_not_shown",), "lines quoted in requirements.md", 0),
    ("closed", "cases_import:refuse_secrets,password_cells", "hide_passwords", (B + "test_a_key_that_is_a_value_hidden_in_another_cell_is_refused",), "row and column, never the value", 8),
    ("closed", "cases_import:refuse_repeated_keys,report_lines,_named", "", (R + "test_a_repeated_key_that_is_a_secret_is_the_secret_refusal_and_never_quoted",), "Key, in its form of a Key, after refuse_secrets", 7),
    ("upstream", "style_samples:select,hint_lines,_within", "", (T + "test_a_long_sample_is_named_by_a_title_with_the_password_hidden",), "cases after refuse_secrets", 6),
    ("upstream", "openspec_scope:_regression,_regression_line,lines,summary_tail,question", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "names of a scanned document", 30),
    ("upstream", "doc_sections:view", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "headings of a scanned document", 5),
    ("upstream", "requirement_lines:_block", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "lines of a scanned document", 2),
    ("id", "cases_import:read_cases", "", (), "words of the closed set _SERVICE_EXPECTED", 1),
    ("id", "cases_import:slice_value,_pinned,import_requirements", "", (), "digest, rule id, attempt id", 3),
    ("id", "requirements_file:_render,_row,_where", "", (), "requirement ids, table layout, numbers", 5),
    ("id", "requirement_lines:changed_document_lines", "", (), "a path (see debt: file names)", 2),
    ("id", "zephyr_template_export:export_import_csv", "", (), "a path of the package", 1),
    ("carrier", "cases_import:__init__", "", (), "code and detail are judged where raised", 1),
    ("carrier", "zephyr_csv:__init__", "", (), "code and detail are judged where raised", 1),
    ("carrier", "zephyr_template_export:__init__", "", (), "code and detail are judged where raised", 1),
    ("pattern", "cases_import:_alternation,_masked,_quoted,hide_passwords,tree", "", (), "builds a regex or a view, no message", 6),
    ("debt", "cases_import:_verdict_errors,require_case_links", "", (), "v0.10: ids of the model answer returned in IMPORT_CASE_LINKS (answers are not scanned)", 8),
    ("debt", "requirements_file:write_requirements_file", "", (), "v0.10: the text of an exception of the render in requirements_file_error", 2),
    ("debt", "*:Key", "", (), "v0.10: a password under six characters is no secret; as a Key it is printed by the repeat of a Key", None),
    ("debt", "*:file names", "", (), "v0.10: a token in the name of a CSV or a document is printed with its path", None),
    ("debt", "*:clean replaced by clean", "", (), "v0.10: a CSV replaced by a CSV without a secret between check and read", None),
    ("debt", "*:zephyr template", "", (), "v0.10: the template of the Zephyr export is not scanned, its column names are printed", None),
)


def _defs(path: Path) -> dict[str, ast.AST]:
    return {node.name: node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _own(node: ast.AST):
    """The nodes of a function, those of the functions inside it left to them."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        item = stack.pop()
        yield item
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(item))


def _safe(e: ast.AST) -> bool:
    """A number, a place, a constant, a length, a digest, a name of capitals or an owner's call: the interpolation that quotes no text of the input."""
    if isinstance(e, ast.Constant):
        return True
    if isinstance(e, ast.Name):
        return e.id in {"row", "number", "column", "shown", "wide", "cap", "code", "delimiter", "batch_id", "attempt_id", "path", "rel", "unread", "empty"} or e.id.lstrip("_").isupper()
    if isinstance(e, ast.Call):
        name = e.func.id if isinstance(e.func, ast.Name) else e.func.attr if isinstance(e.func, ast.Attribute) else ""
        args = [*e.args, *(k.value for k in e.keywords)]
        return name in OWNERS | {"len", "hexdigest"} or name in {"str", "min", "max", "join", "format"} and all(_safe(a) for a in args) or name == "get" and len(args) == 1 and isinstance(args[0], ast.Constant) and args[0].value == "row"
    if isinstance(e, ast.Subscript):
        return isinstance(e.slice, ast.Constant) and e.slice.value == "row"
    if isinstance(e, ast.BinOp):
        return _safe(e.left) and _safe(e.right)
    if isinstance(e, ast.IfExp):
        return _safe(e.body) and _safe(e.orelse)
    if isinstance(e, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
        return _safe(e.elt)
    return isinstance(e, ast.JoinedStr) and all(_safe(v.value) for v in e.values if isinstance(v, ast.FormattedValue))


def _quoting(node: ast.AST) -> list[str]:
    out = []
    for item in _own(node):
        if isinstance(item, ast.FormattedValue):
            parts = [item.value]
        elif isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == "format":
            parts = [*item.args, *(k.value for k in item.keywords)]
        elif isinstance(item, ast.BinOp) and isinstance(item.op, (ast.Add, ast.Mod)) and isinstance(item.left, ast.Constant) and isinstance(item.left.value, str):
            parts = [item.right]
        else:
            continue
        out += [ast.unparse(part) for part in parts if not _safe(part)]
    return out


def _modules() -> list[str]:
    """``SCOPE`` and any other module of ``tools`` that imports an owner: it reads the input and answers about it."""
    auto = {path.stem for path in (ROOT / "tools").glob("*.py") if any(
        isinstance(n, ast.ImportFrom) and any(a.name in OWNERS for a in n.names) for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))}
    return sorted(set(SCOPE) | auto)


def _rows() -> set[str]:
    return {f"{where.split(':')[0]}:{name}" for _kind, where, *_rest in ROWS if not where.startswith("*") for name in where.split(":")[1].split(",")}


def test_every_function_that_quotes_a_text_of_the_input_has_a_row() -> None:
    found = {f"{m}:{name}" for m in _modules() for name, node in _defs(ROOT / "tools" / f"{m}.py").items() if _quoting(node)}
    assert sorted(found - _rows()) == [], "a message that quotes the input and has no row in ROWS: through hide_text / quoted_line_rule, or a row"


def test_no_row_names_a_function_that_is_gone() -> None:
    gone = [row for row in sorted(_rows()) if row.split(":")[1] not in _defs(ROOT / "tools" / (row.split(":")[0] + ".py"))]
    assert gone == []


def test_a_row_holds_the_number_of_quoting_interpolations_it_was_written_for() -> None:
    """A new ``f"…{text}"`` in a function that has a row is a new message: through the owner, then the number here changes with it."""
    now = {where: sum(len(_quoting(_defs(ROOT / "tools" / f"{where.split(':')[0]}.py")[name])) for name in where.split(":")[1].split(",")) for _k, where, *_ in ROWS if where[0] != "*"}
    assert now == {where: n for _k, where, *_, n in ROWS if where[0] != "*"}


def test_a_closed_row_calls_its_owner() -> None:
    for kind, where, owner, *_ in ROWS:
        if kind == "closed" and owner:
            module, names = where.split(":")
            calls = {n.func.id for name in names.split(",") for n in ast.walk(_defs(ROOT / "tools" / f"{module}.py")[name]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            assert owner in calls, where


def test_a_debt_names_its_version() -> None:
    assert all("v0.10" in why for kind, _where, _owner, _tests, why, _n in ROWS if kind == "debt")


def _tests() -> list[str]:
    return sorted({ref for _kind, _where, _owner, tests, *_ in ROWS for ref in tests})


def test_the_tests_a_row_names_exist() -> None:
    absent = [ref for ref in _tests() if ref.split("::")[1] not in _defs(ROOT / "tests" / (ref.split("::")[0] + ".py"))]
    assert absent == []


def test_the_tests_a_row_names_hold() -> None:
    ids = [f"tests/{ref.split('::')[0]}.py::{ref.split('::')[1]}" for ref in _tests() if not ref.startswith(T)]
    done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", *ids], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout[-1500:]


def test_a_long_sample_is_named_by_a_title_with_the_password_hidden() -> None:
    steps = [f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result")]
    out = io.StringIO(newline="")
    csv.writer(out).writerows([["Name", *steps], ["Вход пароль: " + VALUE, "x" * 2200, "—", "Вход выполнен"]])
    data = out.getvalue().encode()
    cases, _note = refuse_secrets(Path("."), "s.csv", data, parse_zephyr_csv(data), "style.samples ")
    said = " ".join(select(cases, "s.csv")[1])
    assert "длиннее 2 КБ" in said and VALUE not in said


@pytest.mark.parametrize("path, docs", [(DELTA, CHANGE), ("docs/req.md", ["docs/req.md#Нет такого"])])
def test_a_document_with_a_token_is_refused_by_its_name_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, docs: list[str]) -> None:
    project, out = _project(tmp_path), []
    _write(project, path, f"## MODIFIED Requirements\n### Requirement: Токен {TOKEN}\ntext\n#### Scenario: Ok\n- WHEN a\n- THEN b\n")
    monkeypatch.setattr(run_pipeline, "_print", out.append)
    args = types.SimpleNamespace(project=str(project), module=None, target=None, docs=docs, profile="cases-only-v1", new_run=True)
    assert run_pipeline.cmd_scan(args) == 2 and TOKEN not in json.dumps(out[-1], ensure_ascii=False)
