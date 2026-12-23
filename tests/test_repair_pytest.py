"""The repair of a pytest run: there is no guard for Python, so the file rules hold, the reviewer is told, and the report says only the second model checked the change."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.p4_flow import ingest
from tests.test_repair_offer import REPORT, _as_setup, _failed_run
from tests.test_repair_shown import _Circle
from tools import pilot_state, repair_circle as rc

PATH = "tests/test_generated.py"
BEFORE = "def test_selected():\n    reply = client.post('/x')\n    assert reply.status_code == 201\n"
AFTER = BEFORE.replace("'/x'", "'/y'")
QUOTE = "An owner is created with a city."
ONLY_REVIEWED = "Для pytest правку проверяла только вторая модель: перед применением убедитесь, что проверки и ожидаемые значения не тронуты."


def _context(language: str = "python") -> dict:
    """What the answer of the repair is held against, as ``_read_context`` gives it for one failed set-up of one test."""
    group = {"group": "G1", "count": 1, "class": "setup", "cases": ["TC-1"], "tests": ["test_selected"], "message": "403", "type": "SetupFailed", "place": "", "more": 0}
    return {"document": {"groups": [group], "groups_omitted": 0, "selected_count": 1, "warnings": []}, "rows": [], "groups": [group], "requirements": {"TC-1": [QUOTE]}, "case_texts": {},
            "tables": {"names": {f"F1::S1": "test_selected"}, "cases": {}, "setup": frozenset(), "setup_cases": {}}, "main_types": frozenset(), "stand_env": None,
            "before": {PATH: ("F1", BEFORE)}, "language": language}


def _answer(content: str = AFTER, path: str = PATH) -> dict:
    verdict = {"group": "G1", "side": "test", "case_id": "TC-1", "quote": QUOTE, "reason": "the address was wrong"}
    return {"artifacts": {"verdicts": [verdict], "files": [{"file_id": "F1", "path": path, "content": content}]}}


def test_a_pytest_answer_is_not_judged_by_the_java_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("guard", "junit_tests", "new_surface", "helper_reach", "new_signatures", "new_calls"):
        monkeypatch.setattr(rc.autotest_guard, name, lambda *args, **kwargs: pytest.fail("the guard of Java was asked about a Python file"))
    context, answer = _context(), _answer()["artifacts"]
    monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: context)
    monkeypatch.setattr(rc, "answer_of", lambda root, attempt: answer)

    assert rc.answer_rows("project", "root", "A", _answer()) == []
    assert rc.without_closed(context, answer) == answer and rc._shared_helpers(context, answer, {PATH: AFTER}) == []
    assert rc.review_view_bytes("project", "root", "A")


def test_a_java_answer_is_still_judged_by_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: _context("java"))

    assert rc.answer_rows("project", "root", "A", _answer()) != []  # the guard does not read a Python file as Java: it refuses what it is not sure of


@pytest.mark.parametrize("answer, code", [(_answer(path="tests/other.py"), "REPAIR_FILE_UNKNOWN"), (_answer(content=BEFORE), "REPAIR_FILE_UNCHANGED"),
                                          (_answer(content=BEFORE + "#" * rc.MAX_FILE), "REPAIR_FILE_TOO_BIG"), (_answer(content=BEFORE + "#" * rc.MAX_DIFF), "REPAIR_DIFF_TOO_LONG")])
def test_a_pytest_answer_keeps_the_file_rules(monkeypatch: pytest.MonkeyPatch, answer: dict, code: str) -> None:
    monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: _context())

    assert code in [row["code"] for row in rc.answer_rows("project", "root", "A", answer)]


def test_the_review_view_of_pytest_says_no_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: _context())
    monkeypatch.setattr(rc, "answer_of", lambda root, attempt: _answer()["artifacts"])

    view = rc.review_view_bytes("project", "root", "A").decode("utf-8")

    assert "охранника для pytest нет" in view and "охранник пропустил" not in view and "+    reply = client.post('/y')" in view


@pytest.mark.parametrize("self_review, said", [(False, ONLY_REVIEWED), (True, "Для pytest правку проверяло только ревью в той же сессии (SELF): перед применением убедитесь")])
def test_a_shown_pytest_change_says_who_alone_checked_it(monkeypatch: pytest.MonkeyPatch, self_review: bool, said: str) -> None:
    circle = _Circle(monkeypatch, self_review=self_review)
    python = {**rc._read_context("project", "root", "A"), "language": "python"}
    monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: python)

    assert said in circle.text()


def test_a_shown_java_change_says_nothing_of_pytest(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "pytest" not in _Circle(monkeypatch).text()


def test_pytest_input_masks_the_canary(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    """Security V3-U3: of the report of pytest only the type and the text of a failure go into the input, and the text through the scan of secrets."""
    token = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"  # built in pieces: a token by its signature
    _as_setup(monkeypatch)
    project, run_root, attempt_id = _failed_run(tmp_path, capsys, message=f"expected 201 but was 403 at https://stand.local:8080/owners&#10;Authorization: Bearer {token}")
    report = project / REPORT
    text = report.read_text(encoding="utf-8").replace("<testcase ", '<properties><property name="p" value="CANARY-PROPERTY"/></properties><testcase ', 1)
    report.write_text(text.replace("</testcase>", "<system-out>CANARY-OUT</system-out><system-err>CANARY-ERR</system-err></testcase>"), encoding="utf-8")

    code, output = ingest(project, run_root, capsys)

    assert code == 0 and "repair" in output, output
    given = str(pilot_state.read_attempt_receipt(run_root, attempt_id, "repair-input", "ARTIFACT_PUBLISHED")["record"]["payload"])
    assert "403" in given and not [mark for mark in (token, "stand.local", "CANARY-PROPERTY", "CANARY-OUT", "CANARY-ERR") if mark in given]
