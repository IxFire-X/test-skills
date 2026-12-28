"""One run says one count of the disagreements of the code and the document: the pause, the file of questions and the report take it from one calculation, a requirement being a line of the
document as the page numbers it — two rows of the marking on one line are one (live, 28.12: «9 расхождений в 8 требованиях» at the pause, «в 6 требованиях из 25» in the report)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.test_c12_pause import TEXT, _rows, _scan
from tests.test_differences_shown import TITLE, _questions
from tests.test_pult_data import _document, _facts
from tests.helpers_run import api_with_capsys
from tools.marker_notes import marker_notes
from tools.run_report import write_report

DOC = "docs/requirements.md"
PAIRS = ["SREQ-0001: телефон — по документу: a; по коду: b (почему: c; src/A.java:1)",
         "SREQ-0002: код страны — по документу: d; по коду: e (почему: f; src/B.java:1)",
         "SREQ-0003: список — по документу: g; по коду: h (почему: i; src/C.java:1)"]
ONE = "3 расхождения в 2 требованиях из 3"


SHARED = TEXT.replace(".\nFR-02.", ". FR-02.")  # the second requirement on the line of the first: three lines of the document, four rows of the marking


def _marking(shared: bool) -> tuple[str, list[dict]]:
    if not shared:
        return TEXT, _rows(TEXT)
    digest = "sha256:" + hashlib.sha256(SHARED.encode("utf-8")).hexdigest()
    words = [line for line in TEXT.splitlines() if line.startswith("FR-")]
    return SHARED, [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": words[n - 1], "provenance": [f"{DOC}:{max(3, n + 1)}"], "digest": digest} for n in range(1, 5)]


def _marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str, rows: list[dict]) -> tuple[Path, str]:
    root = _scan(tmp_path, monkeypatch, capsys, text)
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": PAIRS, "artifacts": {
        "analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    return root, out["result"]["differences_text"]


def _report_line(text: str, rows: list[dict], left_out: int = 0) -> str:
    """The line of the report about the code by the same rows and pairs; *left_out*: that many of the last rows the plan does not hold."""
    cases = [(f"TC-{at}", [row["source_requirement_id"]], ["positive"], "HIGH") for at, row in enumerate(rows[:len(rows) - left_out], 1)]
    document = {**_document(cases), "source_requirements": rows[:len(rows) - left_out]}
    known = {row["source_requirement_id"] for row in rows}
    facts = _facts(document=document, sources={DOC: text.encode("utf-8")}, notes=marker_notes(PAIRS, known), left_out=[{**row, "why": "вы исключили"} for row in rows[len(rows) - left_out:]])
    return facts["summary"]["code"]["line"]


def test_pause_questions_and_report_say_one_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text, rows = _marking(shared=True)
    root, pause = _marked(tmp_path, monkeypatch, capsys, text, rows)
    assert pause.startswith(f"Код расходится с документом: {ONE} (по чтению кода"), pause
    assert _questions(root).startswith(TITLE + ONE + ".\n\n- "), _questions(root)  # the draft of the stop
    write_report(tmp_path, root.name)
    assert _questions(root).startswith(TITLE + ONE + ".\n\n- "), _questions(root)
    for left_out in (0, 1):  # a requirement the person left out stays a requirement of the document
        line = _report_line(text, rows, left_out)
        assert line.startswith(f"Код расходится с документом: {ONE} ("), line


def test_one_disagreement_a_requirement_keeps_the_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text, rows = _marking(shared=False)
    root, pause = _marked(tmp_path, monkeypatch, capsys, text, rows)
    assert pause.startswith("Код расходится с документом в 3 требованиях (по чтению кода"), pause
    assert _questions(root).startswith(TITLE + "- "), _questions(root)
    line = _report_line(text, rows)
    assert line.startswith("Код расходится с документом в 3 требованиях из 4 ("), line
