"""The facade of the journal stays small (W2 of the external review): a rule of the structure, not a ceiling of size — the module is the thin
place the readers of the journal go through.  Quick to run before a delivery: ``python -m pytest -q tests/test_module_size.py``."""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.contract
TOOLS = Path(__file__).resolve().parents[1] / "tools"

FACADE = {"pilot_state.py": 400}  # W2: the facade of the journal stays small


def _lengths() -> dict[str, int]:
    return {path.name: len(path.read_text(encoding="utf-8").splitlines()) for path in sorted(TOOLS.glob("*.py"))}


def test_the_facade_stays_small() -> None:
    lengths = _lengths()
    assert {name: lengths[name] for name, ceiling in FACADE.items() if lengths[name] > ceiling} == {}
