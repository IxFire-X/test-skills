"""№ 148: a numbered statement the marker did not take is named by its number and line, and no text says every requirement has a case while the numbers differ."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_requirement_labels as labels
from tests.test_openspec_selection import _scan
from tests.test_requirement_labels import DOC, _marker, _project
from tools import review_canaries, set_trust
from tools.requirement_lines import missing_numbers
from tools.run_report import _acceptance_lines, _outputs, build_report, render_markdown

TEXT = "# Требования\n\nВведение.\n\n" + "".join(f"O{n:02d}. Поле {n} обязательно.\n\n" for n in range(1, 15))  # O<n> stands on line 3 + 2n
EVERY = "у каждого требования есть кейс"


def _taken(monkeypatch: pytest.MonkeyPatch, numbers: list[int], text=lambda n: f"O{n:02d}. Поле {n}", line=lambda n: 3 + 2 * n) -> None:
    rows = [{"source_requirement_id": f"SREQ-{i:04d}", "display_order": i, "text": text(n), "provenance": [f"{DOC}:{line(n)}"], "digest": ""} for i, n in enumerate(numbers, 1)]
    monkeypatch.setattr(labels, "_rows", lambda _count: rows)


def _run(tmp_path, monkeypatch, capsys, numbers, document: str = TEXT, **how):
    project = _project(tmp_path, document)
    scan = _scan(project, monkeypatch, [DOC])
    _taken(monkeypatch, numbers, **how)
    code, out = _marker(project, scan, len(numbers), capsys)
    assert code == 0, out
    return project, scan, out["result"]


def test_a_skipped_number_is_named_with_its_line(tmp_path: Path, monkeypatch, capsys) -> None:
    project, scan, result = _run(tmp_path, monkeypatch, capsys, [n for n in range(1, 15) if n != 6])
    assert "номеров 14, требований в разметке 13: нет O06 (строка 15)" in result["requirement_labels"]
    report, _ = build_report(project, scan["run_id"])
    assert report["requirement_labels"]["missing"] == [{"path": DOC, "label": "O06", "line": 15}]
    text = render_markdown(report)
    assert f"> **Внимание: в документе {DOC} номеров 14, требований в разметке 13: нет O06 (строка 15).**" in text and "  - нет O06 (строка 15)" in text


@pytest.mark.parametrize("numbers", [[1, *(n for n in range(1, 15) if n != 6)], [1, 1, 2, 2, *(n for n in range(3, 15) if n != 6)]], ids=["as-many", "more"])
def test_a_skipped_number_is_named_though_another_was_split(tmp_path: Path, monkeypatch, capsys, numbers: list[int]) -> None:
    project, scan, result = _run(tmp_path, monkeypatch, capsys, numbers)  # one statement is two requirements: the counts agree, O06 is still gone
    assert f"номеров 14, требований в разметке {len(numbers)}: нет O06 (строка 15) — сверьте" in result["requirement_labels"]
    assert f"требований в разметке {len(numbers)}: нет O06 (строка 15).**" in render_markdown(build_report(project, scan["run_id"])[0])


def test_the_number_is_found_by_the_text_where_the_line_is_not_its_own(tmp_path: Path, monkeypatch, capsys) -> None:
    _, _, result = _run(tmp_path, monkeypatch, capsys, [n for n in range(1, 15) if n != 6], line=lambda n: 3)
    assert "нет O06 (строка 15)" in result["requirement_labels"]


def test_numbers_that_cannot_be_matched_are_not_guessed(tmp_path: Path, monkeypatch, capsys) -> None:
    project, scan, result = _run(tmp_path, monkeypatch, capsys, list(range(1, 14)), text=lambda n: f"Поле {n}", line=lambda n: 2 + 2 * n)  # blank lines
    assert "требований в разметке 13 — сверьте" in result["requirement_labels"]
    assert "missing" not in build_report(project, scan["run_id"])[0]["requirement_labels"]


def test_five_are_named_and_the_rest_counted(tmp_path: Path, monkeypatch, capsys) -> None:
    _, _, result = _run(tmp_path, monkeypatch, capsys, list(range(1, 9)))
    assert "нет O09 (строка 21), O10 (строка 23), O11 (строка 25), O12 (строка 27), O13 (строка 29) и ещё 1 — сверьте" in result["requirement_labels"]


@pytest.mark.parametrize("document", [TEXT, "# Требования\n\nПервое.\n\nВторое.\n"])
def test_nothing_is_said_where_the_numbers_agree_or_there_are_none(tmp_path: Path, monkeypatch, capsys, document: str) -> None:
    project, scan, result = _run(tmp_path, monkeypatch, capsys, list(range(1, 15)), document)
    assert "requirement_labels" not in result
    text = render_markdown(build_report(project, scan["run_id"])[0])
    assert "номеров" not in text and "Ревьюер об этом" not in text


def test_the_words_of_the_reviewer_about_the_number_reach_the_report_without_a_password(tmp_path: Path, monkeypatch, capsys) -> None:
    project, scan, _ = _run(tmp_path, monkeypatch, capsys, [n for n in range(1, 15) if n != 6])
    said = ["O06 не покрыт: подтвердить у человека. <b>", "O06: password=Qw7!kd93Lm", "O060 про другое", "Замечание не про номера"]
    monkeypatch.setattr(review_canaries, "recorded_answer", lambda *_args: {"warnings": said})
    text = _outputs(project, scan["run_id"])[0]["report.md"].decode("utf-8")
    assert "> Ревьюер об этом (его слова): «O06 не покрыт: подтвердить у человека. \\<b" in text or "> Ревьюер об этом (его слова): «O06 не покрыт: подтвердить у человека. &lt;b" in text
    assert "Qw7!kd93Lm" not in text and "O060" not in text and "не про номера" not in text
    assert "Ревьюер об этом" not in _outputs(project, scan["run_id"])[0]["report.json"].decode("utf-8")


def test_the_trust_line_does_not_say_every_requirement_has_a_case_while_the_numbers_differ() -> None:
    canaries = {"caught": 4, "seeded": 4}
    assert EVERY in set_trust.said([], canaries)[1]
    assert EVERY not in set_trust.said([], canaries, every=False)[1]


def test_the_page_and_the_report_take_the_line_with_no_such_words_from_build() -> None:
    from tests.test_pult_data import _facts, _report

    differ = {"documents": [{"path": DOC, "labels": 12}], "requirements": 4}
    assert EVERY in _facts()["summary"]["trust"]["line"]
    facts = _facts(report=_report(requirement_labels=differ))
    assert EVERY not in facts["summary"]["trust"]["line"] and EVERY not in facts["data"]["says"]["why"]


def test_the_partial_block_does_not_say_every_requirement_kept_a_case_while_the_numbers_differ() -> None:
    from tests.test_partial_report import _acceptance

    report = {"acceptance": {**_acceptance(), "coverage_gaps": []}, "review_canaries": None, "reviewer_isolation_state": "verified", "quarantine": [], "counts": {"automation": False}}
    said = "У каждого требования остался принятый кейс"
    assert said in "\n".join(_acceptance_lines(report))
    assert said not in "\n".join(_acceptance_lines({**report, "requirement_labels": {"documents": [{"path": DOC, "labels": 12}], "requirements": 9}}))


@pytest.mark.parametrize("document, places, cited, missing", [
    ("# Требования\n\nO01 Раз.\nO02 Два.\n\n### O03 Удаление\n\nСистема удаляет.\n", [(3, "O01"), (4, "O02"), (6, "O03")], [3, 6], ["O02"]),
    ("# Требования\n\nO01 Раз.\nO02 Два.\n\n## Отчёты\n\nO03 Три.\nO04 Четыре.\n", [(3, "O01"), (4, "O02"), (8, "O03"), (9, "O04")], [3, 6], ["O02"]),
], ids=["the heading of a number", "a heading over numbers: none of them is guessed missing"])
def test_a_row_that_cites_a_heading_does_not_silence_the_list(document: str, places: list, cited: list[int], missing: list[str]) -> None:
    rows = [{"text": "Система делает дело.", "provenance": [f"a.md:{line}"]} for line in cited]
    assert [row["label"] for row in missing_numbers(rows, {"a.md": places}, {"a.md": document})] == missing


ORDERS = "# Д\n## Заказы\nREQ-1 Создаёт.\nREQ-2 Отменяет.\nREQ-3 Показывает.\n## REQ-4 Отчёт\nСистема строит отчёт.\n"


@pytest.mark.parametrize("rows, missing", [
    pytest.param([("Делает.", [3]), ("Делает.", [5]), ("Делает.", [7])], ["REQ-2"], id="by the words"),
    pytest.param([("Делает.", [3, 4, 5, 7])], [], id="every number cited"),
    pytest.param([("REQ-1, REQ-3 и REQ-4.", [])], ["REQ-2"], id="by the written numbers"),
    pytest.param([("Делает.", [3]), ("Делает.", [])], [], id="a row that names nothing guesses nothing"),
    pytest.param([("Делает.", [3]), ("Делает.", [5]), ("Заказы.", [2]), ("Делает.", [7])], [], id="a row of a heading alone stands for its section"),
    pytest.param([("Делает.", [3]), ("Делает.", [6])], ["REQ-2", "REQ-3"], id="a heading that is a number, cited alone"),
    pytest.param([("Делает.", [3, 6])], ["REQ-2", "REQ-3"], id="a heading that is a number, cited with other words"),
    pytest.param([("Делает.", [2, 3]), ("Делает.", [5]), ("Делает.", [7])], ["REQ-2"], id="words and the heading"),
    pytest.param([("REQ-1 Создаёт.", [2]), ("Делает.", [7])], ["REQ-2", "REQ-3"], id="a written number and the heading"),
])
def test_a_number_is_taken_by_its_own_line(rows: list, missing: list[str]) -> None:
    marked = [{"text": said, "provenance": [f"a.md:{line}" for line in lines]} for said, lines in rows]
    places = {"a.md": [(3, "REQ-1"), (4, "REQ-2"), (5, "REQ-3"), (6, "REQ-4")]}
    assert [row["label"] for row in missing_numbers(marked, places, {"a.md": ORDERS})] == missing
