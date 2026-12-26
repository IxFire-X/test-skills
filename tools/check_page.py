"""The page of a check run: the answer of the model by its sections, in the look of the acceptance page (the ``<style>`` of ``pult_page.html``).

The template is ``check_page.html``.  The answer stands in it in a block of JSON with ``<`` and the two line separators written as escapes, so that no text of the model or of the
project can close the block or become markup; a value that reads as a password is hidden."""
from __future__ import annotations

import json
from pathlib import Path
from collections.abc import Mapping
from typing import Any

from tools import case_audit
from tools.cases_import import hide_document, hide_values
from tools.names import shown

_TEMPLATE, _LOOK = Path(__file__).resolve().parent / "check_page.html", Path(__file__).resolve().parent / "pult_page.html"
ANSWER_HEAD = "Ниже — ответ модели на проверку: это её слова, не приёмка."
MARKING_HEAD = "Ниже — пометки и вопросы разметки модели рядом со словами вашего документа: это не приёмка."
HIDDEN_LINES = "В ответе проверки скрыты значения, похожие на пароль: строк — {}."


def readable(answer: str) -> tuple[str, int]:
    """``(text, lines)``: the answer as a person reads it — each line with no sign that turns the text over or hides in it and no control sign, what reads as a password
    hidden — and how many lines had something hidden."""
    return hide_document("\n".join(shown(line, len(line) + 1) for line in answer.split("\n")))


def page(view: Mapping[str, Any], note: str = "", hidden: int = 0) -> bytes:
    """The bytes of the page of a check: what the code sorted of the model's page (``case_audit.person``); *note*: what the person must know before reading it
    (the document changed since)."""
    rows = {window: [{"label": case_audit.LABELS[row["section"]], "text": row["text"], "doubt": row["doubt"]} for row in view[window]] for window in ("main", "fold")}
    return _render({"said": ANSWER_HEAD, "note": note, "hidden": HIDDEN_LINES.format(hidden) if hidden else "",
                    "summary": view["summary"], "notes": view["notes"], "questions": view["questions"], **rows})


def document_page(view: Mapping[str, Any], note: str = "") -> bytes:
    """The bytes of the page of a check of a document or of a change: what the code sorted (``doc_check``, ``change_check``), in its groups."""
    return _render({"title": view.get("title", "Проверка документа"), "lead": view.get("lead", ""), "said": view.get("said", MARKING_HEAD), "note": note,
                    "summary": view["summary"], "notes": view["notes"], "groups": view["groups"]})


def _render(data: Mapping[str, Any]) -> bytes:
    block = json.dumps(hide_values(data), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    look = _LOOK.read_text(encoding="utf-8").split("<style>", 1)[1].split("</style>", 1)[0]
    return _TEMPLATE.read_text(encoding="utf-8").replace("/*STYLE*/", look, 1).replace("/*DATA*/", block, 1).encode("utf-8", errors="replace")
