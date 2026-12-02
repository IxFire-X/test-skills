from pathlib import Path

import pytest

from tests.helpers_cli import reset_process_state
from tools import run_lock

run_lock.disable()  # the run lock belongs to the commands, not to the fixtures; the subprocesses of the tests keep it


@pytest.fixture(scope="session")
def pack_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _no_state_between_tests():
    """What a command left in globals does not reach the next test of this process (tests/helpers_cli.py)."""
    yield
    reset_process_state()
