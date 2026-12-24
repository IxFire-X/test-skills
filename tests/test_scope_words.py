"""The words the refusal ``SCOPE_PENDING`` gives the person (``human``) say the reason the run stands on — one of five, or several — and the texts of the delivery name all five."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import submit_plan
from tests.test_c12_pause import GAP, TBD, _run
from tools import fixes, scope_pause

ROOT = Path(__file__).resolve().parents[1]
CAUSES = [code for code, _text in scope_pause.REASONS]
OLD = fixes.HUMAN["SCOPE_PENDING"]  # «нет видимого результата»: the words of a gap, the one reason of the five that was ever said


def _human(cause: str) -> str:
    return fixes.envelope_human("SCOPE_PENDING", "", cause)


def test_the_words_of_each_reason_are_its_own() -> None:
    words = {code: _human(code) for code in CAUSES}
    assert len(set(words.values())) == len(CAUSES) and words["gap"] == OLD
    assert all(code == "gap" or "нет видимого результата" not in said for code, said in words.items())


@pytest.mark.parametrize(("cause", "named"), [("tbd", "помечена как неясные"), ("theme", "статусом или текстом"), ("named", "названного раздела"), ("request", "показать разметку")])
def test_the_words_name_the_reason(cause: str, named: str) -> None:
    assert named in _human(cause) and "Скажите агенту" in _human(cause)


def test_several_reasons_are_all_named() -> None:
    said = _human("gap,tbd,named")
    assert [text in said for _code, text in scope_pause.REASONS if _code in ("gap", "tbd", "named")] == [True, True, True] and "theme" not in said and "request" not in said


def test_no_reason_is_the_words_of_the_code() -> None:
    assert _human("") == OLD and _human("unknown") == OLD


def test_the_refusal_of_a_plan_says_the_reason_the_run_stands_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, refused = submit_plan(capsys, _run(tmp_path, monkeypatch, capsys, [], TBD))  # a mark of «unset» only
    assert code == 2 and refused["code"] == "SCOPE_PENDING" and refused["human"] == _human("tbd") and OLD not in refused["human"]


def test_the_refusal_of_a_plan_names_the_reasons_that_hold_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, refused = submit_plan(capsys, _run(tmp_path, monkeypatch, capsys, [GAP], TBD))
    assert code == 2 and refused["human"] == _human("gap,tbd")


def test_the_reasons_of_the_stop_reach_the_exception() -> None:
    assert scope_pause.ScopePending("m", "gap,tbd").cause == "gap,tbd" and scope_pause.ScopePending("m").cause == ""


def test_the_texts_of_the_delivery_name_the_fifth_reason() -> None:
    """Why the texts are held to the code: the list of the reasons they gave lagged behind the code by one («из названного раздела не взято ни одного требования»), and nothing told."""
    named = dict(scope_pause.REASONS)["named"]
    assert named in (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    assert "named section" in (ROOT / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
