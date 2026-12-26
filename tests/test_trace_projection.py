"""v0.9 A3: the execution trace and its audit are projected from the facts of the attempt, never stored; the frozen pre-finalization
trace carries what the projection was."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_mode_b import execution_result_facts as _facts, publish_execution as _publish_execution, trace_branch as _branch
from tests.spine_helpers import finalize_phase_one_spine
from tests.test_execution_receipt import _execution_facts
from tools import finalize_attempt, pilot_state
from tools.execution_journal import execution_trace_of


class _Cut(RuntimeError):
    pass


@pytest.fixture
def frozen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, dict]:
    """A passed execution cut before the pre-finalization trace was written: ``(run root, attempt id, the trace about to be frozen)``."""
    root, attempt_id, report, request, durable = _execution_facts(tmp_path)
    _publish_execution(root, attempt_id, report, request=request)
    original, built = finalize_attempt.publish_closure_artifact, []

    def stop(run_root: Path, attempt: str, kind: str, artifact: Any) -> Any:
        built.append(json.loads(json.dumps(artifact)))
        raise _Cut

    monkeypatch.setattr(finalize_attempt, "publish_closure_artifact", stop)
    with pytest.raises(_Cut):
        finalize_phase_one_spine(root, _branch(root, attempt_id, durable), durable["delta"], verification="PASS",
                                 facts=_facts(root, attempt_id, verification="PASS", retained=1, exact_target_pass=True))
    monkeypatch.setattr(finalize_attempt, "publish_closure_artifact", original)
    return root, attempt_id, built[0]


@pytest.mark.parametrize("change", [lambda binding: binding.update(trace_sha256="sha256:" + "0" * 64),
                                    lambda binding: binding.update(audit_valid=False)], ids=["trace", "audit"])
def test_a_pre_trace_that_does_not_say_what_the_projection_is_is_refused(frozen: tuple, change: Callable) -> None:
    root, attempt_id, pre = frozen
    body = json.loads(json.dumps(pre))
    body.pop("digest")
    change(body["execution_trace"])
    with pytest.raises(ValueError, match="pre-finalization execution trace binding is invalid"):
        finalize_attempt.publish_closure_artifact(root, attempt_id, "pre_finalization_trace", pilot_state.sealed(body))


def test_the_projection_is_the_same_each_time_and_writes_nothing(frozen: tuple) -> None:
    root, attempt_id, pre = frozen
    before = pilot_state.derive_state(root)["events"]
    first = execution_trace_of(root, attempt_id)
    assert execution_trace_of(root, attempt_id) == first and first["trace_sha256"] == pre["execution_trace"]["trace_sha256"]
    assert pilot_state.derive_state(root)["events"] == before


def test_the_projection_refuses_sources_that_do_not_bind_the_generated_delta(frozen: tuple) -> None:
    root, attempt_id, _pre = frozen
    inputs = pilot_state.read_attempt_receipt(root, attempt_id, "execution-inputs", "ARTIFACT_PUBLISHED")["record"]
    other = json.loads(json.dumps(inputs["automation_artifact"]))
    other["artifacts"]["automation_revision"] = 2
    with pytest.raises(ValueError, match="authoritative execution trace cannot be built"):
        execution_trace_of(root, attempt_id, (other, inputs["autotest_review"]))
