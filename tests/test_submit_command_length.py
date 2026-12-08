"""fx19: a command the model's automation would print too long is refused at ``submit`` of tc-to-autotest, while nothing is written into the project and the model can redo it."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import automation, shared_autotest_run
from tests.test_stage_steps import _events
from tools import exec_commands, fixes

GENERATOR = "tc-to-autotest:r1"


def _with_extra_test(run: dict) -> dict:
    """The answer of the generator whose file holds a second test that no relation names: the file cannot be listed by itself in a command."""
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    file = artifact["artifacts"]["generated_files"][0]
    file["content"] += "\n\ndef test_extra():\n    assert True\n"
    file["content_digest"] = "sha256:" + hashlib.sha256(file["content"].encode("utf-8")).hexdigest()
    return artifact


def test_a_command_over_the_limit_is_refused_at_submit_and_nothing_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    monkeypatch.setattr(exec_commands, "_LINE_LIMIT", 10)
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, _with_extra_test(run))
    assert code == 2 and "RUNNER_COMMAND_TOO_LONG" in str(out) and "предел 10" in str(out) and _events(run["root"]) == before
    assert not (tmp_path / "tests" / "test_products.py").exists()


def test_the_message_registry_knows_the_code() -> None:
    assert "RUNNER_COMMAND_TOO_LONG" in fixes.FIXES and "меньше" in fixes.FIXES["RUNNER_COMMAND_TOO_LONG"]
