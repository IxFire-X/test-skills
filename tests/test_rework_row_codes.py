"""v0.9 B4: a refused rework keeps the code of every check of r3 beside REWORK_INVALID — the refusal and the report name what to mend."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_http_mechanics import _step
from tests.test_rework_selection import _answer, _first, r1_document
from tests.test_rework_stage import STAGE, _prepared_rework, _reworked
from tests.test_stage_steps import _call, _put
from tools import canonical_document, run_report
from tools.json_cli import jsonl_rows
from tools.revision_selection import SelectionError, check_rework


def test_every_row_of_r3_gives_its_code_not_only_the_five_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    document = r1_document()
    found = [{"path": f"/test_cases/0/steps/{index}", "code": f"SEMANTIC_ROW_{index}", "message": "m"} for index in range(7)]
    monkeypatch.setattr(canonical_document, "validate_canonical_document", lambda _document: found)
    with pytest.raises(SelectionError) as raised:
        check_rework(document, _first(document, 3), _answer(document, 3))
    assert [row["code"] for row in raised.value.diagnostics] == ["REWORK_INVALID"] * 5
    assert [row["check_code"] for row in raised.value.diagnostics] == [row["code"] for row in found[:5]]
    assert list(raised.value.row_codes) == [row["code"] for row in found]


def test_the_report_names_the_check_under_rework_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    _put(root, STAGE, _reworked(run, steps=[_step("/owners", text="Вернётся ошибка 404.")]))
    code, out = _call(capsys, "submit", root, STAGE)
    assert code == 2 and out["code"] == "REWORK_INVALID" and "SEMANTIC_HUMAN_HTTP_RESULT_FORMAT" in [row.get("check_code") for row in out["diagnostics"]], out
    line = jsonl_rows(root / "refusals.jsonl")[-1]
    assert {"REWORK_INVALID", "SEMANTIC_HUMAN_HTTP_RESULT_FORMAT"} <= set(line["codes"]) and line["rows"] >= len(out["diagnostics"])
    counted = run_report.refusals(root)
    assert counted["row_codes"]["SEMANTIC_HUMAN_HTTP_RESULT_FORMAT"] == 1 and counted["by_code"]["REWORK_INVALID"] == 1
