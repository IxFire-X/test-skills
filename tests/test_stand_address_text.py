"""fx26 (handoff/rnd/76, 5 В): the human is told what the value of the stand address is — the base address from which the paths of the
document are given, with the prefix when it has one (the README of an application names the address without it)."""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.contract
VALUE = "базовый адрес, от которого в документе даны пути, с префиксом, если он есть"
ROOT = Path(__file__).resolve().parents[1]


def test_the_manual_says_what_the_value_of_the_address_variable_is() -> None:
    assert VALUE in (ROOT / "HOW-TO-USE-MODE-B.md").read_text(encoding="utf-8")


def test_the_note_beside_the_command_says_what_the_value_of_the_address_variable_is() -> None:
    assert VALUE in (ROOT / "tools" / "exec_commands.py").read_text(encoding="utf-8")
