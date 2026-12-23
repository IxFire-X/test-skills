"""An exclusion that no stop of the scope asked about is not said to be the human's decision: the run was asked nothing, and the words say so (experiment No. 148)."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import submit_plan, submit_scope
from tests.test_c12_pause import ASK, EDITED, GAP, TBD, TEXT, _run
from tools import run_report, scope_pause

WORDS = "исключено без вопроса к вам"
EXCLUDE = {"decision": "exclude", "excluded": ["SREQ-0002"], "reason": "в документе помечено: не проверять"}


def _excluded(project: Path, capsys: pytest.CaptureFixture[str], root: Path) -> tuple[dict, dict]:
    """The answer of the slot to an exclusion and the report of the run after it."""
    code, out = submit_scope(capsys, root, EXCLUDE)
    assert code == 0, out
    report, _warnings = run_report.build_report(project, root.name)
    return out["result"], report


@pytest.mark.parametrize("warnings, flags", [([ASK], {}), ([GAP], {"no_pause": True})], ids=["nothing to stop on", "no-pause"])
def test_an_exclusion_with_no_stop_is_said_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str], flags: dict) -> None:
    root = _run(tmp_path, monkeypatch, capsys, warnings, **flags)
    result, report = _excluded(tmp_path, capsys, root)
    assert WORDS in result["for_human"].lower() and "SREQ-0002" in result["for_human"] and "scan --new-run" in result["for_human"]
    assert report["scope"]["unasked"] is True and report["scope"]["answer"].endswith(WORDS)
    assert f"ответ человека: {report['scope']['answer']}" in run_report.render_markdown(report)
    assert f"без кейса: {WORDS}" in (root / "requirements.md").read_text(encoding="utf-8")


def test_an_exclusion_after_a_round_let_the_run_go_on_is_unasked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys, [GAP])
    root = _run(tmp_path, monkeypatch, capsys, [GAP], EDITED)
    result, report = _excluded(tmp_path, capsys, root)
    assert WORDS in result["for_human"].lower() and report["scope"]["unasked"] is True
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    assert run_report.build_report(tmp_path, root.name)[0]["scope"]["unasked"] is True  # a published plan does not make the run a stopped one


@pytest.mark.parametrize("warnings, text", [([GAP], TEXT), ([], TBD)], ids=["a gap", "a mark the exclusion takes out"])
def test_an_exclusion_at_a_stop_stays_the_human_s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str], text: str) -> None:
    root = _run(tmp_path, monkeypatch, capsys, warnings, text)
    for _repeat in range(2):  # the same decision again, once it is recorded
        result, report = _excluded(tmp_path, capsys, root)
        assert "for_human" not in result and "unasked" not in report["scope"] and report["scope"]["answer"] == "исключены"
        assert "без кейса: исключено вами" in (root / "requirements.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("unasked, said", [(True, WORDS), (False, "исключено по решению человека")], ids=["no stop", "a stop"])
def test_every_line_of_an_excluded_requirement_says_who_decided(unasked: bool, said: str) -> None:
    scope = {"out_of_scope": [{"source_requirement_id": "SREQ-0003", "reason": "не наше"}], **({"unasked": True} if unasked else {})}
    page = {"facts": {"summary": {"scope": {"requirements": 2, "without": ["№ 3"], "part": []}}, "said": {"SREQ-": {"SREQ-0003": "№ 3"}}}}
    assert f"№ 3 — {said}: не наше." in run_report._scope_headline({"scope": scope, "page": page})[0]
    counted = run_report._scope_headline({"scope": scope, "counts": {"requirements": 3}, "unconfirmed": {"without_case": ["SREQ-0001"], "cut_marks": {"SREQ-0001": "TBD"}}})[0]
    assert (f"ещё 1 — {WORDS}: не наше." in counted) if unasked else ("ещё 1 — по решению человека." in counted)
    [row] = run_report.left_out({"scope": scope}, [{"source_requirement_id": "SREQ-0003", "text": "Слова"}], set())
    assert row["why"] == f"{said}: не наше"


def test_the_forms_of_the_answer_say_whose_the_decision_is() -> None:
    assert "слова самого человека" in scope_pause.FORMS and "не решение" in scope_pause.FORMS
