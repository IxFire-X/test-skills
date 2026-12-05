"""C1 (Б6, Б9): one print of a JSON answer and one reading of a JSONL file of the run, in ``tools.json_cli``."""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from tools import json_cli


class _Gone(io.StringIO):
    def write(self, text: str) -> int:
        raise BrokenPipeError


def test_a_reader_that_went_away_fails_no_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", _Gone())
    json_cli.emit_json({"status": "ok"})
