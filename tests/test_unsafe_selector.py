"""С19, круг 2: a name of a test file that the selector of a command cannot carry (a bracket, ``%``, ``!``…) is refused at ``submit`` by the very check the request of ``materialize`` makes."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_accept import GENERATOR, python_answer, python_run
from tests.test_stage_steps import _events
from tools import execution_adapters


def _submit(tmp_path: Path, path: str) -> tuple[int, dict]:
    run = python_run(tmp_path)
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    before = _events(run["root"])
    answer = submit_stage(run["root"], GENERATOR, python_answer(run, (path,)), "--dry-run")
    assert _events(run["root"]) == before
    return answer


@pytest.mark.parametrize("path", ["tests/test_products(1).py", "tests/test_100%.py", "tests/test_a!b.py"])
def test_a_file_whose_name_the_selector_cannot_carry_is_refused_at_submit(tmp_path: Path, path: str) -> None:
    code, out = _submit(tmp_path, path)
    assert code == 2 and "RUNNER_REQUEST" in out["message"] and path in out["fix"], out


def test_one_sign_in_the_name_of_a_file_is_one_refusal(tmp_path: Path) -> None:
    code, out = _submit(tmp_path, "tests/test_a$b.py")
    assert code == 2 and "RUNNER_REQUEST" in out["message"] and "RUNNER_COMMAND_NOT_PRINTABLE" not in str(out), out


def test_a_name_with_a_space_or_a_dash_is_taken(tmp_path: Path) -> None:
    assert _submit(tmp_path, "tests/my tests/test-products.py")[0] == 0


def test_submit_and_the_request_of_materialize_refuse_by_one_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execution_adapters, "unsafe_selector", lambda selector: "zzz" in selector)  # a mark of no shell: only the one check can say it
    code, out = _submit(tmp_path, "tests/test_zzz.py")
    assert code == 2 and "RUNNER_REQUEST" in out["message"], out
    with pytest.raises(execution_adapters.AdapterRequestError):
        execution_adapters._selectors([{"selector": "tests/test_zzz.py::test_x"}])
