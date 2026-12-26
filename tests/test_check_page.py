"""v0.11 В5, step 2: the page of a check run (``tools.check_page``) — the answer of the model by its sections, as text only, in the look of the acceptance page."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tests.test_check_run import _answered, _closed, _command, _marked
from tools import case_audit, check_page, pause_text

TOOLS = Path(__file__).resolve().parents[1] / "tools"
TITLES = ["1. Требования без кейсов", "2. Ветки внутри требований без кейса", "3. Повторы", "4. Кейсы, которые не следуют из требований",
          "5. Кейсы, которые противоречат требованиям", "6. Слабые проверки", "7. Главные вопросы аналитику"]


def _answer(**items: str) -> str:
    return "\n\n".join(f"## {title}\n{items.get('s' + title[0], '- нет')}" for title in TITLES)


def _data(page: bytes) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', page.decode("utf-8"), re.S).group(1))


def _page(answer: str) -> bytes:
    """The page of an answer with no set and no document to check it against."""
    text, hidden = check_page.readable(answer)
    return check_page.page(case_audit.person(case_audit.sort_out(text, [], []), None), "", hidden)


def _style(html: str) -> str:
    return html.split("<style>", 1)[1].split("</style>", 1)[0]


def test_the_page_shows_the_remarks_by_their_kind() -> None:
    data = _data(_page(_answer(s3="- KEY-T1 повторяет KEY-T2\n- KEY-T3 повторяет KEY-T4")))
    assert [(row["label"], row["text"]) for row in data["main"]] == [("повтор", "KEY-T1 повторяет KEY-T2"), ("повтор", "KEY-T3 повторяет KEY-T4")]
    assert data["fold"] == [] and data["questions"] == []  # «- нет» is nothing


def test_the_page_counts_what_the_model_wrote_outside_the_list() -> None:
    data = _data(_page("Вступление\n\n" + _answer(s6="KEY-T9 без ожидаемого результата")))
    assert "Строк вне пунктов: 2 — они в check-answer.txt." in data["notes"] and data["main"] == []


def test_the_page_shows_text_as_text() -> None:
    page = _page(_answer(s1='- </script><img src=x onerror="alert(1)">')).decode("utf-8")
    assert "<img" not in page and "\\u003c/script>\\u003cimg" in page
    assert not re.search(r"innerHTML|insertAdjacentHTML|document\.write", (TOOLS / "check_page.html").read_text(encoding="utf-8"))
    assert "default-src 'none'" in page


def test_a_password_in_the_answer_is_not_on_the_page() -> None:
    assert b"Zorro2024" not in _page(_answer(s7="- The password is Zorro2024?"))


def test_the_page_says_these_are_the_words_of_a_model() -> None:
    assert "это её слова, не приёмка" in _data(_page(_answer()))["said"]


def test_the_page_has_the_styles_of_the_acceptance_page() -> None:
    shared = _style((TOOLS / "pult_page.html").read_text(encoding="utf-8"))
    assert _style(_page(_answer()).decode("utf-8")).startswith(shared)


def test_the_page_carries_the_dark_ground_and_the_print_the_shared_style_leaves_to_the_acceptance() -> None:
    """The acceptance page paints its ground by the harp and prints only its ``#paper``: this page has neither, so light words stood on white and the print was empty."""
    page = _style(_page(_answer()).decode("utf-8"))
    own = page[len(_style((TOOLS / "pult_page.html").read_text(encoding="utf-8"))):]
    assert ".hero{background:var(--night)" in own and "@media print{body>.hero,body>main{display:block!important}" in own


def test_the_report_of_a_check_of_cases_leads_to_its_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    code, told = _command(capsys, "report", root)
    said = Path(told["report_md"]).read_text(encoding="utf-8")
    assert code == 0 and (root / "check.html").is_file() and f".pilot-runs/{root.name}/check.html" in said, said


FORMER = ("Документ или выгрузку изменили после начала проверки: замечания — о прежней версии. Нужна проверка новой — скажите агенту проверить ещё раз.")


@pytest.mark.parametrize(("waiting", "changed"), [(_answered, "docs/spec.md"), (_answered, "cases/zephyr.csv"), (_marked, "docs/spec.md")],
                         ids=["cases-document", "cases-csv", "doc-document"])
def test_a_change_after_the_start_of_a_check_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                     waiting, changed: str) -> None:
    root = waiting(tmp_path, monkeypatch, capsys)
    target = root.parents[1] / changed
    target.write_bytes(target.read_bytes() + b"\n")
    code, done = _command(capsys, "finish", root)
    assert code == 0 and FORMER in done["human_summary"], done
    code, told = _command(capsys, "report", root)
    assert code == 0 and FORMER in Path(told["report_md"]).read_text(encoding="utf-8"), told
    if waiting is _answered:
        assert _data((root / "check.html").read_bytes())["note"] == FORMER


def test_an_unchanged_check_says_nothing_of_a_former_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    _code, done = _command(capsys, "finish", root)
    _code, told = _command(capsys, "report", root)
    assert "прежней версии" not in done["human_summary"] + Path(told["report_md"]).read_text(encoding="utf-8")
    assert _data((root / "check.html").read_bytes())["note"] == ""


def test_the_page_is_built_of_the_recorded_answer_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _closed(tmp_path, monkeypatch, capsys)
    (root / "check-answer.json").write_text('{"page": "Чужой текст"}', encoding="utf-8")
    code, told = _command(capsys, "report", root)
    page = root / "check.html"
    assert not page.exists() or "Чужой текст" not in page.read_text(encoding="utf-8"), told


def test_the_places_where_the_code_does_otherwise_keep_the_look_the_page_reads_as_a_list() -> None:
    """``written`` of ``check_page.html`` tells the points of this text by the number and their lines by three spaces: another look would be shown as one piece, in silence."""
    lines = [f"Правило {at}." for at in range(1, 13)]
    rows = [{"source_requirement_id": f"SREQ-{at:04d}", "display_order": at, "text": line, "provenance": [f"docs/a.md:{at}"],
             "digest": "sha256:" + hashlib.sha256(line.encode()).hexdigest()} for at, line in enumerate(lines, 1)]
    marker = {"artifacts": {"analytics_documentation": {"requirements": rows}},
              "warnings": [f"SREQ-{at:04d}: счётчик {at} — по документу: a{at}; по коду: b{at} (почему: c{at}; src/A{at}.js:1)" for at in range(1, 13)]}
    points = pause_text.differences(marker, {"docs/a.md": "\n".join(lines).encode()}, [], None).split("\n")[1:]
    numbered = [line for line in points if re.match(r"\d+\. .", line)]
    assert points[0].startswith("1. ") and len(numbered) == pause_text.CAUSES
    assert all(line.startswith("   ") and line[3] != " " for line in points[:-1] if line not in numbered) and not points[-1].startswith(" "), points
    page = (TOOLS / "check_page.html").read_text(encoding="utf-8")
    assert r"/^\d+\. (.+)$/" in page and r"/^ {3}\S/" in page
