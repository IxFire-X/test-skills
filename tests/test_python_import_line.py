"""``quarantine._python_import_line``: where ``import pytest`` goes into a Python test file — after the leading comments, the docstring and the ``from __future__``
imports (review 2.1 item 17).  The three inputs the function reads differently."""
from __future__ import annotations

from tools.quarantine import _python_import_line


def _at(text: str) -> str:
    """The line the import would be put before, or the end of the file."""
    lines = text.splitlines()
    index = _python_import_line(lines)
    return lines[index] if index < len(lines) else "<end>"


def test_python_import_line_after_a_long_docstring() -> None:
    assert _at('# header\n\n"""A docstring\nof two lines\n"""\nimport os\n') == "import os"


def test_python_import_line_after_a_one_line_docstring() -> None:
    assert _at('"""One line."""\nimport os\n') == "import os"


def test_python_import_line_after_a_multiline_future_import() -> None:
    assert _at('"""Doc."""\nfrom __future__ import (\n    annotations,\n)\nimport os\n') == "import os"
