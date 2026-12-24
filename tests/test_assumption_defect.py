"""A failed test whose expectation stands on an assumption is a question for the analyst, not a defect: code knows an assumption by its line of the file of answers."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_triage import _answer, _closed, _groups, _row, _triage, _verdict
from tools import failure_triage as ft
from tools.doc_sections import ASSUMED

DOC, ANSWERS = "docs/r.md", "docs/otvety.md"
HEAD = f"Ответ к C03 ({DOC}, строка 3): "
GUESS = "нечисловой id отвечает 404."
WHOLE = "Ожидание — допущение, а не ответ аналитика: «нечисловой id отвечает 404». Сначала спросите аналитика."
PART = "Часть этого требования — допущение, а не ответ аналитика: «нечисловой id отвечает 404». Если тест упал на этой части, сначала спросите аналитика."


def _document(creqs: dict[str, list[str]], source: list[str] | None = None) -> dict:
    """One requirement of the documents (R1), its canonical rows with their marks, and a case TC-n for each row."""
    return {"source_requirements": [{"source_requirement_id": "R1", "provenance": source or [f"{DOC}:3", f"{ANSWERS}:1"]}],
            "source_to_canonical_mappings": [{"source_requirement_id": "R1", "canonical_requirement_ids": list(creqs)}],
            "requirements": [{"requirement_id": key, "provenance": marks} for key, marks in creqs.items()],
            "test_cases": [{"case_id": f"TC-{number}", "requirement_ids": [key]} for number, key in enumerate(creqs, 1)]}


def _assumed(document: dict, line: str) -> dict:
    return ft.assumed(document, {DOC: "a\nb\nC03. Без токена — 401.\n".encode(), ANSWERS: line.encode()})


def _lines(assumed: dict, confidence: str = "high") -> tuple[str, str]:
    """The line of the report and the draft of a failure of TC-1."""
    groups = _groups(_row("F::a"))
    result = {"causes": ft.causes({"verdicts": [_verdict("G1", confidence=confidence)]}, groups, assumed)}
    return "\n".join(ft.report_section(result)), ft.draft_text(result["causes"][0], {})


def test_an_assumption_is_a_question_and_not_a_sure_defect() -> None:
    report, draft = _lines(_assumed(_document({"C1": [f"{DOC}:3-3", f"{ANSWERS}:1-1"], "C2": [f"{DOC}:3-3"]}), f"{HEAD}{ASSUMED}: {GUESS}\n"))

    assert "D1 — не дефект, а вопрос аналитику" in report and WHOLE in report and "высокая" not in report and "виновато" not in report
    assert WHOLE in draft and "высокая" not in draft


def test_the_part_the_document_says_stays_an_ordinary_defect() -> None:
    assumed = _assumed(_document({"C1": [f"{DOC}:3-3"], "C2": [f"{ANSWERS}:1"]}), f"{HEAD}{ASSUMED}: {GUESS}\n")

    assert assumed.keys() == {"TC-2"}
    report, draft = _lines(assumed)
    assert "виновато приложение (уверенность высокая)" in report and "допущение" not in report + draft


def test_two_lines_of_one_requirement_are_marked_as_a_part() -> None:
    both = [f"{DOC}:3", f"{ANSWERS}:1"]
    report, draft = _lines(_assumed(_document({"C1": both}), f"{HEAD}{ASSUMED}: {GUESS}\n"))

    assert "D1 — виновато приложение: " in report and PART in report and PART in draft and "высокая" not in report + draft


def test_a_requirement_of_the_assumption_alone_is_wholly_one() -> None:
    report, _draft = _lines(_assumed(_document({"C1": [f"{ANSWERS}:1"]}, [f"{ANSWERS}:1"]), f"{ASSUMED}: {GUESS}\n"))

    assert WHOLE in report


@pytest.mark.parametrize("line", [f"{HEAD}{GUESS}", f"{HEAD}аналитик сказал, что это не {ASSUMED}: {GUESS}"])
def test_an_answer_of_the_analyst_changes_nothing(line: str) -> None:
    assumed = _assumed(_document({"C1": [f"{DOC}:3", f"{ANSWERS}:1"]}), line)

    assert assumed == {}
    assert _lines(assumed) == _lines({})


def test_a_record_of_an_earlier_triage_is_read() -> None:
    cause = {"side": "application", "confidence": "high", "file": "src/app/Owners.java", "line": 12, "symbol": "", "title": "t", "wrong": "w", "requirements": [], "tests": ["T.a"],
             "cases": [], "messages": [], "id": "D1"}

    assert ft.Draft202012Validator(ft._KEPT).is_valid({"refused": [], "result": {"causes": [cause]}})
    assert "виновато приложение (уверенность высокая)" in "\n".join(ft.report_section({"causes": [cause]}))


def test_the_command_reads_the_file_of_answers(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root = _closed(tmp_path, capsys)
    read = ft.read_effective_canonical

    def answered(*args) -> dict:
        found = read(*args)
        for row in found["document"]["source_requirements"]:
            row["provenance"] = [*row["provenance"], f"{ANSWERS}:1"]
        return found

    monkeypatch.setattr(ft, "read_effective_canonical", answered)
    monkeypatch.setattr(ft, "run_documents", lambda *_args, **_kwargs: {ANSWERS: f"{HEAD}{ASSUMED}: {GUESS}\n".encode()})
    _code, asked = _triage(project, run_root, capsys)
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")

    assert code == 0 and PART in done["for_human"], done
    assert PART in (run_root / "published" / "defects" / "D1.md").read_text(encoding="utf-8").replace("\\", "")


def test_a_value_in_a_guess_is_hidden() -> None:
    report, draft = _lines(_assumed(_document({"C1": [f"{ANSWERS}:1"]}, [f"{ANSWERS}:1"]), f"{ASSUMED}: password = Zq7#kP2mX9\n"))

    assert "Zq7#kP2mX9" not in report + draft and "Ожидание — допущение" in report
