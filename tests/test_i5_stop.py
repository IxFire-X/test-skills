"""I5, probe 7: who the stop holds and who is asked does not depend on whose words the mark is — the marker's own, the document's, or a line that cannot be read."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import cases_import, scope_pause

LINE = "FR-01. Размер страницы не задан окончательно.\n"
KINDS = {"document": ("FR-01. Размер — TBD.", "FR-01. Размер — TBD.\n"), "marker": ("FR-01. Размер — требует уточнения.", LINE), "unseen": ("FR-01. Размер — TBD.", None)}


def _marker(text: str) -> dict:
    rows = [{"source_requirement_id": f"SREQ-{n}", "display_order": n, "text": body, "provenance": [f"docs/a.md:{n}"]} for n, body in enumerate((text, "FR-02. Оплата картой.", "FR-03. Возврат."), 1)]
    return {"warnings": [], "artifacts": {"analytics_documentation": {"requirements": rows}}}


def _texts(line: str | None) -> dict[str, str]:
    return {} if line is None else {"docs/a.md": line + "FR-02. Оплата картой.\nFR-03. Возврат.\n"}


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_the_requirement_the_marker_marked_unset_is_held_and_asked_whoever_the_mark_is(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    text, line = KINDS[kind]
    marker, texts = _marker(text), _texts(line)
    monkeypatch.setattr(scope_pause, "document_texts", lambda *_args: texts)
    monkeypatch.setattr(cases_import, "run_skeleton", lambda *_args: {})
    requirements = scope_pause.requirements_of(marker)
    assert scope_pause.unset_ids(requirements, texts) == {"SREQ-1"}
    assert [row["source_requirement_id"] for row in scope_pause.cut_rows(requirements, set(), None, texts)] == ["SREQ-1"]
    assert [row["source_requirement_ids"] for row in scope_pause.cut_gaps(marker, Path("."), "a", {"attempts": []}, set())] == [["SREQ-1"]]
    assert [row["source_requirement_id"] for row in scope_pause.unclear_of(marker, texts)] == ["SREQ-1"]


def test_the_reason_a_plan_keeps_for_a_requirement_left_out_is_the_one_a_run_begun_before_the_words_changed_wrote() -> None:
    assert scope_pause.UNCLEAR_REASON == "ожидаемый результат не задан (в документе помечено неясным)"  # the journal compares it by equality
