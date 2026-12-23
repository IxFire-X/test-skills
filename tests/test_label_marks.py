"""A label in a table, in bold, in a quote or before a no-break space: the plain reading of the numbers does not see it, so the view of the marker named its line «без номера»
(context, not a requirement) and no warning counted it.  The view names these lines apart and every warning counts them; the refusal of a marker far short of the numbers
counts the plain ones alone — a table of error codes looks like labels."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import record_scope, submit_plan
from tests.test_openspec_selection import _scan
from tests.test_requirement_labels import DOC, _marker, _project
from tools import build_context, pilot_state
from tools.run_report import build_report

NUMBERS = "# Требования\n\n" + "".join(f"1.{n}. Общее положение {n}.\n\n" for n in range(1, 9))  # eight numbers the plain reading sees
TABLE = NUMBERS + "## Правила\n\n| Код | Правило |\n|---|---|\n" + "".join(f"| FR-{n} | Правило {n}. |\n" for n in range(1, 7))
TABLE_LINES = [number for number, line in enumerate(TABLE.split("\n"), 1) if line.startswith("| FR-")]
NAMED = "номера в таблице, жирным или с неразрывным пробелом"


def _listed(ranges: str) -> set[int]:
    """The line numbers of a listing «3, 5–7»."""
    ends = [part.strip().split("–") for part in ranges.split(",")]
    return {number for pair in ends for number in range(int(pair[0]), int(pair[-1]) + 1)}


def test_labels_in_a_table_in_bold_in_a_quote_and_before_a_no_break_space_are_found() -> None:
    text = "| FR-1 | а |\n| **FR-2** | б |\n**ER-1.** в\n- **ER-2**: г\n1. __US-1__ д\n> US-2 е\nAC-1\xa0ж\nAC-2.\xa0з\n"
    assert build_context.marked_labels(text) == [(1, "FR-1"), (2, "FR-2"), (3, "ER-1"), (4, "ER-2"), (5, "US-1"), (6, "US-2"), (7, "AC-1"), (8, "AC-2")]


@pytest.mark.parametrize("text", ["**UTF-8** кодировка\n| SHA-256 | хеш |\n", "| MP3 | звук |\n**H2** база\n", "A4 формат\nA5 формат\n", "## FR-1 Заголовок\n## FR-2 Заголовок\n",
                                  "| int32 | целое |\n| int64 | длинное |\n"], ids=["names", "one of its letters", "no mark", "headings", "types in small letters"])
def test_a_name_alone_of_its_letters_a_line_without_a_mark_and_a_heading_are_no_labels(text: str) -> None:
    assert build_context.marked_labels(text) == []


def test_the_view_of_the_marker_names_them_apart(tmp_path: Path) -> None:
    view = build_context.numbering_view({DOC: TABLE}, tmp_path)
    assert f"строки {TABLE_LINES[0]}–{TABLE_LINES[-1]} — {NAMED} (FR-1…FR-6): это тоже требования" in view
    assert not _listed(view.split("строки без номера: ")[1].split(";")[0]) & set(TABLE_LINES)


def test_a_document_labelled_only_so_is_named_beside_a_numbered_one(tmp_path: Path) -> None:
    view = build_context.numbering_view({DOC: NUMBERS, "docs/rules.md": "| FR-1 | а |\n| FR-2 | б |\n"}, tmp_path)
    assert f"- docs/rules.md: строки 1–2 — {NAMED} (FR-1…FR-2): это тоже требования" in view


def test_a_document_without_such_labels_has_the_view_it_had(tmp_path: Path) -> None:
    text = "# Требования\n\n" + "".join(f"- FR-{n:02d}. Требование {n}.\n" for n in range(1, 11)) + "\nПримечание без номера.\n"
    assert build_context.numbering_view({DOC: text}, tmp_path) == (
        "Номера документа, как их читает код: требование — пункт с номером; строки без номера — контекст, не требования.\n\n"
        f"- {DOC}: пунктов с номерами 10: FR-01…FR-10 (строки 3–15); строки без номера: нет\n")


def test_the_warning_of_the_submit_counts_them_and_no_refusal_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, TABLE)
    scan = _scan(project, monkeypatch, [DOC])
    code, out = _marker(project, scan, 5, capsys)  # over half of the eight plain numbers, under half of the fourteen
    assert code == 0 and "номеров 14, требований в разметке 5" in out["result"]["requirement_labels"], out


def test_the_report_counts_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, TABLE)
    scan = _scan(project, monkeypatch, [DOC])
    assert _marker(project, scan, 8, capsys)[0] == 0
    root = Path(scan["run_root"])
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    assert pilot_state.requirement_label_counts(root, attempt_id, 8) == {"documents": [{"path": DOC, "labels": 14}], "requirements": 8}
    assert build_report(project, scan["run_id"])[0]["requirement_labels"]["documents"] == [{"path": DOC, "labels": 14}]


def test_the_plan_of_a_row_per_label_warns_of_no_extra_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, TABLE)
    scan = _scan(project, monkeypatch, [DOC])
    assert _marker(project, scan, 14, capsys)[0] == 0
    root = Path(scan["run_root"])
    record_scope(root, str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"]), excluded=[], reason=None, proceed=True)
    code, out = submit_plan(capsys, root)
    assert code == 0 and "лишние ряды" not in json.dumps(out, ensure_ascii=False), out
