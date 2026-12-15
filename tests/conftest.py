from pathlib import Path

import pytest

# the builders the tests of many files share keep pytest's assertion messages: registered before any of them is imported
pytest.register_assert_rewrite("tests.helpers_canon", "tests.helpers_project", "tests.helpers_run", "tests.helpers_review", "tests.helpers_mode_b")

from tests import helpers_run, snapshots  # noqa: E402,F401 — helpers_run notes the functions of a run's build before any test patched them
from tests.helpers_cli import reset_process_state  # noqa: E402
from tools import run_lock  # noqa: E402

run_lock.disable()  # the run lock belongs to the commands, not to the fixtures; the subprocesses of the tests keep it


@pytest.fixture(scope="session")
def pack_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """The test whose body runs: a shared run asks whether it patched anything (tests/snapshots.shared)."""
    snapshots.RUNNING = item
    try:
        return (yield)
    finally:
        snapshots.RUNNING = None


@pytest.fixture(autouse=True)
def _no_state_between_tests():
    """What a command left in globals does not reach the next test of this process (tests/helpers_cli.py)."""
    yield
    reset_process_state()


# ---- fixtures that several test files take ------------------------------------------------------------------------------------------
# One definition here, not a fixture imported from another test file: an imported fixture is redefined by every test that takes it by its
# name (ruff F811), and two fixtures of one name that mean different things shadow each other.  The helpers they need are imported when the
# fixture runs, so that a run that does not use them does not load those test files.

@pytest.fixture(scope="module")
def mode_b_pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the delivery of mode B."""
    from tests.test_pack_profile import copy_profile

    return copy_profile(tmp_path_factory.mktemp("mb1") / "pack", "mode-b")


@pytest.fixture(scope="module")
def cases_only_pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the delivery of cases (the files that declare a pack of their own say so by their own definition)."""
    from tests.test_pack_profile import copy_profile

    return copy_profile(tmp_path_factory.mktemp("co1") / "pack", "cases-only")


@pytest.fixture
def three(tmp_path: Path):
    """A run with three context batches in a project that has one test of its own: ``(project, run_root, attempt_id, baseline, receipts)``."""
    from tests.test_marker_parts import _run

    (tmp_path / "tests").mkdir()  # a project test, for the map of existing tests (FaT-EC)
    (tmp_path / "tests" / "test_part0.py").write_text("from part0 import X\n\n\ndef test_x():\n    assert X == 1\n", encoding="utf-8")
    root, attempt_id, baseline, receipts = _run(tmp_path, files=3)
    assert len(receipts) == 3
    return tmp_path, root, attempt_id, baseline, receipts


@pytest.fixture(scope="module")
def accepted(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """A run whose cases the review accepted whole (``test_reuse_cases``)."""
    from tests.test_reuse_cases import _source

    return _source(tmp_path_factory.mktemp("accepted"))


@pytest.fixture(scope="module")
def reworked(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """A run whose first review sent a case back, the generator reworked it and the second round accepted it (``test_reuse_rework``)."""
    from tests.test_reuse_rework import _shared

    return _shared(tmp_path_factory, "accepted")
