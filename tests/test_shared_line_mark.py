"""A line of the document with a mark of «unset» may hold several requirements: the mark has an owner, it is never lost, and the person is asked about the line once."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import pause_text, scope_pause

DAY = "Дата вида «2020-01-31», будущая даёт 400; а 30 февраля переносится на 1 марта, и это я считаю открытым вопросом."
TEXTS = ("Дата вида «2020-01-31», будущая даёт 400.", "Будущая дата даёт 400.", "30 февраля переносится на 1 марта.")
ZONE = "SREQ-2 вопрос границы (docs/a.md:1) — день зависит от пояса сервера — какой пояс?"
MARK = "SREQ-3 вопрос границы (docs/a.md:1) — перенос назван открытым вопросом — принимать такой день?"
OTHER = "SREQ-2 вопрос (docs/a.md:2) — срок не назван — какой срок?"
ANSWER = "Ответ (docs/a.md, строка 1): отклонять с 400.\n"


def _marker(*warnings: str, texts: tuple[str, ...] = TEXTS, cited: int = 0) -> dict:
    rows = [{"source_requirement_id": f"SREQ-{n}", "display_order": n, "text": text, "provenance": ["docs/a.md:1", *(["docs/otvety.md:1"] if n == cited else [])]} for n, text in enumerate(texts, 1)]
    rows.append({"source_requirement_id": "SREQ-9", "display_order": 9, "text": "Оплата картой.", "provenance": ["docs/a.md:2"]})
    return {"warnings": list(warnings), "artifacts": {"analytics_documentation": {"requirements": rows}}}


def _unset(marker: dict, texts: dict[str, str] | None = None) -> set[str]:
    return scope_pause.unset_ids(pause_text.requirements_of(marker), texts or {"docs/a.md": f"{DAY}\nОплата картой.\n"}, marker["warnings"])


def _gaps(marker: dict, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    monkeypatch.setattr(scope_pause, "document_texts", lambda *_args: {"docs/a.md": f"{DAY}\nОплата картой.\n"})
    monkeypatch.setattr(scope_pause, "run_skeleton", lambda *_args: {})
    return scope_pause.cut_gaps(marker, Path("."), "a", {"attempts": []}, set())


@pytest.mark.parametrize(("marker", "owners"), [
    (_marker(MARK, texts=(*TEXTS[:2], "30 февраля — под вопросом.")), {"SREQ-3"}), (_marker(ZONE, texts=(TEXTS[0], "Будущая дата — TBD.", TEXTS[2])), {"SREQ-2"}),
    (_marker(MARK), {"SREQ-3"}), (_marker(ZONE, MARK), {"SREQ-3"}), (_marker(ZONE), {"SREQ-1", "SREQ-2", "SREQ-3"}),
    (_marker(), {"SREQ-1", "SREQ-2", "SREQ-3"}), (_marker(OTHER), {"SREQ-1", "SREQ-2", "SREQ-3"}),
], ids=["its text", "its text before a question", "asked", "asked of the mark itself", "asked of something else on the line", "nobody", "asked of another line"])
def test_the_mark_of_a_shared_line_has_an_owner(marker: dict, owners: set[str]) -> None:
    assert _unset(marker) == owners


def test_a_shared_line_with_no_mark_holds_nobody() -> None:
    assert _unset(_marker(MARK), {"docs/a.md": "Дата вида «2020-01-31».\nОплата картой.\n"}) == set()


def test_the_answer_to_a_shared_line_lifts_its_mark_from_all_of_it() -> None:
    assert _unset(_marker(cited=3), {"docs/a.md": f"{DAY}\nОплата картой.\n", "docs/otvety.md": ANSWER}) == set()


def test_the_answer_about_something_else_on_the_line_leaves_the_mark() -> None:
    """The marker asked about the zone and about the day: the person answered the first, the day is still open."""
    assert _unset(_marker(ZONE, MARK, cited=2), {"docs/a.md": f"{DAY}\nОплата картой.\n", "docs/otvety.md": ANSWER}) == {"SREQ-3"}


@pytest.mark.parametrize("edited", [DAY, f"Дополнено.\n{DAY}"], ids=["the same document", "a line added above"])
def test_a_shared_line_the_person_was_asked_about_does_not_stop_the_next_run(edited: str, monkeypatch: pytest.MonkeyPatch) -> None:
    before, texts = _marker(MARK), {"docs/a.md": f"{edited}\nОплата картой.\n"}
    marker = _marker(MARK)
    for row in pause_text.requirements_of(marker):
        path, line = row["provenance"][0].rsplit(":", 1)
        row["provenance"] = [f"{path}:{int(line) + edited.count(chr(10))}"]
    marker["warnings"] = [MARK.replace("a.md:1", f"a.md:{1 + edited.count(chr(10))}")]
    old = _gaps(before, monkeypatch)
    monkeypatch.setattr(scope_pause, "document_texts", lambda *_args: texts)
    new = scope_pause.cut_gaps(marker, Path("."), "a", {"attempts": []}, set())
    monkeypatch.setattr(scope_pause, "cut_gaps", lambda *_args: old)
    assert [row["source_requirement_ids"] for row in new] == [["SREQ-3"]] and scope_pause.fresh_rows(new, marker, texts, (Path("."), ({}, "a", before))) == []


def test_dont_know_lifts_no_mark_of_a_shared_line() -> None:
    assert _unset(_marker(MARK, cited=3), {"docs/a.md": f"{DAY}\nОплата картой.\n", "docs/otvety.md": "Ответ (docs/a.md, строка 1): не знаю.\n"}) == {"SREQ-3"}


def test_a_shared_line_is_asked_about_once(monkeypatch: pytest.MonkeyPatch) -> None:
    marker = _marker()
    (row,) = _gaps(marker, monkeypatch)
    assert row["source_requirement_ids"] == ["SREQ-1", "SREQ-2", "SREQ-3"]
    view = scope_pause.compose(marker, ["причина"], [row], {"docs/a.md": f"{DAY}\nОплата картой.\n".encode()}, [], None, None)
    (item,) = view["pause_items"]
    assert item["requirements"] == row["source_requirement_ids"] and "\n2. " not in view["pause_text"], view["pause_text"]


def test_one_answer_keeps_every_requirement_of_the_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from tools import run_journal

    marker = _marker()
    _gaps(marker, monkeypatch)
    monkeypatch.setattr(run_journal, "derive_state", lambda _root: {"attempts": []})
    monkeypatch.setattr(scope_pause, "_marker", lambda *_args: marker)
    monkeypatch.setattr(scope_pause, "read_decision", lambda *_args: None)
    assert scope_pause.prepare_decision(tmp_path, "a", {"decision": "continue", "keep": ["SREQ-1"]})["keep"] == ["SREQ-1", "SREQ-2", "SREQ-3"]
