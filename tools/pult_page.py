"""The page of the acceptance (C22): the one HTML file the report leads to, built from the data of ``tools.pult``.

The look is a file, ``pult_page.html``, that a browser opens and a designer edits; the data of one run stand in it in a block of JSON, ``<`` and the two line separators of a
text written as escapes, so that nothing the project wrote can close the block or become markup.  The page has no address of a network, starts nothing, and shows the text of the
project only as text, with what reads as a password hidden (``hide_values``)."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools.cases_import import hide_values

_TEMPLATE = Path(__file__).resolve().parent / "pult_page.html"
_SLOT = "/*DATA*/"


def page(data: Mapping[str, Any]) -> bytes:
    """The bytes of the page of ``data`` (``tools.pult.build(...)["data"]``): the same data, the same bytes."""
    block = json.dumps(hide_values(data), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return _TEMPLATE.read_text(encoding="utf-8").replace(_SLOT, block, 1).encode("utf-8", errors="replace")
