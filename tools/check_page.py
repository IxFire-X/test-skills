"""The page of a check run: the answer of the model by its sections, in the look of the acceptance page (the ``<style>`` of ``pult_page.html``).

The template is ``check_page.html``.  The answer stands in it in a block of JSON with ``<`` and the two line separators written as escapes, so that no text of the model or of the
project can close the block or become markup; a value that reads as a password is hidden."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.cases_import import hide_text

_TEMPLATE, _LOOK = Path(__file__).resolve().parent / "check_page.html", Path(__file__).resolve().parent / "pult_page.html"
ANSWER_HEAD = "Ниже — ответ модели на проверку: это её слова, не приёмка."


def _sections(answer: str) -> tuple[list[str], list[dict[str, Any]]]:
    """``(the lines before the first heading, the sections of the «## » headings)``: of a section the list items («- ») and every other line, «- нет» is nothing."""
    lead: list[str] = []
    sections: list[dict[str, Any]] = []
    for line in filter(None, (raw.strip() for raw in answer.splitlines())):
        if line.startswith("## "):
            sections.append({"title": line[3:].strip(), "items": [], "text": []})
        elif not sections:
            lead.append(line)
        elif not line.startswith("- "):
            sections[-1]["text"].append(line)
        elif line[2:].strip().rstrip(".").lower() != "нет":
            sections[-1]["items"].append(line[2:].strip())
    return lead, sections


def page(answer: str, note: str = "") -> bytes:
    """The bytes of the page of the answer; *note*: what the person must know before reading it (the document changed since)."""
    lead, sections = _sections(hide_text(answer))
    data = {"said": ANSWER_HEAD, "note": note, "lead": lead, "sections": sections}
    block = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    look = _LOOK.read_text(encoding="utf-8").split("<style>", 1)[1].split("</style>", 1)[0]
    return _TEMPLATE.read_text(encoding="utf-8").replace("/*STYLE*/", look, 1).replace("/*DATA*/", block, 1).encode("utf-8", errors="replace")
