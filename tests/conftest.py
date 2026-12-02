from pathlib import Path

import pytest

# the builders the tests of many files share keep pytest's assertion messages: registered before any of them is imported
pytest.register_assert_rewrite("tests.helpers_canon", "tests.helpers_project", "tests.helpers_run", "tests.helpers_review", "tests.helpers_mode_b")

from tests import helpers_run  # noqa: E402,F401 — notes the functions of a run's build before any test patched them
from tests.helpers_cli import reset_process_state  # noqa: E402
from tools import run_lock  # noqa: E402

run_lock.disable()  # the run lock belongs to the commands, not to the fixtures; the subprocesses of the tests keep it


@pytest.fixture(scope="session")
def pack_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _no_state_between_tests():
    """What a command left in globals does not reach the next test of this process (tests/helpers_cli.py)."""
    yield
    reset_process_state()
