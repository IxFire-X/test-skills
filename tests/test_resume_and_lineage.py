import json
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import phase_two_baseline

import tools.pilot_state as state
from tools import pilot_state
from tools.pilot_state import append_event, create_attempt, create_run, derive_state, module_selection_digest
from tests.journal_helpers import journal_events, rewrite_journal
from tests.test_pilot_state import _append_synthetic_terminal, _append_synthetic_unknown


DIGEST = "sha256:" + "a" * 64
AUTH = {"request_id": "request-1", "execution_requested": False}


def _selected_run(tmp_path: Path):
    run = create_run(tmp_path, "cases-only-v1", AUTH)
    root = Path(run["run_root"])
    append_event(root, "MODULE_SELECTED", actor="controller", artifact_digest=module_selection_digest(tmp_path, "."))
    return root


def _identity(tmp_path: Path, **extra: object) -> dict:
    return {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "cases-only-v1", **extra}


def _artifact_snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    return {str(path.relative_to(root)): (path.read_bytes(), path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file()}


def test_attempt_binds_baseline_and_new_process_reloads_waiting_without_regeneration(tmp_path: Path) -> None:
    root = _selected_run(tmp_path)
    attempt = create_attempt(root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    append_event(root, "WAITING_FOR_MODEL", actor="controller", attempt_id=attempt["attempt_id"], artifact_digest=DIGEST)
    before = (root / "attempts" / f"{attempt['attempt_id']}.json").stat().st_mtime_ns
    code = "from pathlib import Path; from tools.pilot_state import derive_state; import json,sys; print(json.dumps(derive_state(Path(sys.argv[1])), sort_keys=True))"
    output = subprocess.check_output([sys.executable, "-c", code, str(root)], cwd=Path(__file__).parents[1], text=True)
    reloaded = json.loads(output)
    assert reloaded["attempts"][0]["state"] == "WAITING_FOR_MODEL"
    assert reloaded["attempts"][0]["digest"] == attempt["digest"]
    assert (root / "attempts" / f"{attempt['attempt_id']}.json").stat().st_mtime_ns == before


def test_attempt_rejects_raw_baseline_rewrite_and_cross_identity_child(tmp_path: Path) -> None:
    root = _selected_run(tmp_path)
    first = create_attempt(root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    attempt_path = root / "attempts" / f"{first['attempt_id']}.json"
    attempt_path.write_bytes(attempt_path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="invalid attempt"):
        derive_state(root)


def test_resume_validation_rejects_an_installed_finalization_frontier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _selected_run(tmp_path)
    attempt = create_attempt(
        root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)),
    )
    monkeypatch.setattr(pilot_state, "read_resume_validation_if_present", lambda *_args: None)
    monkeypatch.setattr(
        pilot_state, "read_closure_artifact_if_present", lambda *_args: {"installed": True},
    )

    with pytest.raises(ValueError, match="already froze"):
        pilot_state.publish_resume_validation(
            root, attempt["attempt_id"], "BASELINE_DRIFT",
        )


def test_an_attempt_whose_execution_is_unknown_takes_no_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _selected_run(tmp_path)
    first = create_attempt(root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    _append_synthetic_unknown(root, first["attempt_id"], DIGEST)
    _append_synthetic_terminal(root, first["attempt_id"], DIGEST, monkeypatch)
    with pytest.raises(ValueError, match="terminal"):
        append_event(root, "WAITING_FOR_MODEL", actor="controller", attempt_id=first["attempt_id"], artifact_digest=DIGEST)
    with pytest.raises(ValueError, match="process-stop"):
        create_attempt(root, _identity(tmp_path, parent_attempt_id=first["attempt_id"], retry_reason="retry-1"), phase_two_baseline(root, tmp_path, _identity(tmp_path, parent_attempt_id=first["attempt_id"], retry_reason="retry-1")))


def test_attempt_rejects_unsafe_module_and_cross_project_policy_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _selected_run(tmp_path)
    for module in ("", "..", "nested/../escape", "C:/escape", "//server/share"):
        with pytest.raises(ValueError, match="module"):
            create_attempt(root, _identity(tmp_path, module=module), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    first = create_attempt(root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    _append_synthetic_terminal(root, first["attempt_id"], DIGEST, monkeypatch)
    (tmp_path / "nested").mkdir()
    with pytest.raises(ValueError, match="identity|module selection"):
        create_attempt(root, _identity(tmp_path, module="nested", parent_attempt_id=first["attempt_id"], retry_reason="retry-1"), phase_two_baseline(root, tmp_path, _identity(tmp_path, parent_attempt_id=first["attempt_id"], retry_reason="retry-1")))
    with pytest.raises(ValueError, match="identity"):
        create_attempt(root, {"project": str(tmp_path), "module": ".", "policy_profile": "local-pilot-v1", "parent_attempt_id": first["attempt_id"], "retry_reason": "retry-1"}, phase_two_baseline(root, tmp_path, _identity(tmp_path, parent_attempt_id=first["attempt_id"], retry_reason="retry-1")))


def test_attempt_event_failure_leaves_no_orphan_attempt_and_retry_is_possible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _selected_run(tmp_path)

    baseline = phase_two_baseline(root, tmp_path, _identity(tmp_path))
    original = state._append_event
    monkeypatch.setattr(state, "_append_event", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("event failed")))
    with pytest.raises(OSError):
        create_attempt(root, _identity(tmp_path), baseline)
    assert not list((root / "attempts").glob("*.json"))
    monkeypatch.setattr(state, "_append_event", original)
    manifest = json.loads((root / "run-manifest.json").read_text(encoding="utf-8"))
    orphan = state.publish_artifact_value(root.parent.parent, root, root / "attempts" / f"{'b' * 32}.json", {"schema_version": "1.0.0", "run_id": manifest["run_id"], "attempt_id": "b" * 32, "project": str(tmp_path.resolve()), "module": ".", "policy_profile": "cases-only-v1", "baseline_digest": baseline["digest"]}, "attempt")
    assert (root / "attempts" / f"{orphan['attempt_id']}.json").exists()
    assert create_attempt(root, _identity(tmp_path), baseline)["attempt_id"]
    assert not (root / "attempts" / f"{orphan['attempt_id']}.json").exists()


def test_fresh_process_resume_is_exactly_read_only(tmp_path: Path) -> None:
    root = _selected_run(tmp_path)
    attempt = create_attempt(root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    append_event(root, "WAITING_FOR_MODEL", actor="controller", attempt_id=attempt["attempt_id"], artifact_digest=DIGEST)
    before = _artifact_snapshot(root)
    code = "from pathlib import Path;from tools.pilot_state import derive_state;import json,sys;print(json.dumps(derive_state(Path(sys.argv[1])),sort_keys=True))"
    result = json.loads(subprocess.check_output([sys.executable, "-c", code, str(root)], cwd=Path(__file__).parents[1], text=True))
    assert result["attempts"] == [{**attempt, "state": "WAITING_FOR_MODEL"}]
    assert _artifact_snapshot(root) == before


def test_attempt_identity_and_lineage_shape_is_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _selected_run(tmp_path)
    baseline = phase_two_baseline(root, tmp_path, _identity(tmp_path))
    before = _artifact_snapshot(root)
    invalid = [
        {"project": str(tmp_path.resolve()), "module": ".", "policy_profile": "cases-only-v1", "extra": True},
        _identity(tmp_path, parent_attempt_id="a" * 32, retry_reason="retry-1"),
        _identity(tmp_path, parent_attempt_id="a" * 32),
    ]
    for identity in invalid:
        with pytest.raises(ValueError):
            create_attempt(root, identity, baseline)
        assert _artifact_snapshot(root) == before
    first = create_attempt(root, _identity(tmp_path), baseline)
    before_active = _artifact_snapshot(root)
    with pytest.raises(ValueError, match="active attempt"):
        create_attempt(root, _identity(tmp_path), phase_two_baseline(root, tmp_path, _identity(tmp_path)))
    assert _artifact_snapshot(root) == before_active
    _append_synthetic_terminal(root, first["attempt_id"], DIGEST, monkeypatch)
    for parent, retry in ((None, "retry-1"), ("a" * 32, "retry-1"), (first["attempt_id"], "unsafe token")):
        with pytest.raises(ValueError):
            create_attempt(root, _identity(tmp_path, parent_attempt_id=parent, retry_reason=retry), phase_two_baseline(root, tmp_path, _identity(tmp_path)))


def test_a_forged_child_of_an_unknown_execution_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _selected_run(tmp_path)
    parent_baseline = phase_two_baseline(root, tmp_path, _identity(tmp_path))
    parent = create_attempt(root, _identity(tmp_path), parent_baseline)
    _append_synthetic_unknown(root, parent["attempt_id"], DIGEST)
    _append_synthetic_terminal(root, parent["attempt_id"], DIGEST, monkeypatch)
    manifest = json.loads((root / "run-manifest.json").read_text(encoding="utf-8"))
    child = state.publish_artifact_value(tmp_path, root, root / "attempts" / f"{'b' * 32}.json", {"schema_version": "1.0.0", "run_id": manifest["run_id"], "attempt_id": "b" * 32, "project": str(tmp_path.resolve()), "module": ".", "policy_profile": "cases-only-v1", "baseline_digest": parent_baseline["digest"], "parent_attempt_id": parent["attempt_id"], "retry_reason": "retry-1"}, "attempt")
    events = journal_events(root)
    events.append({"schema_version": "1.0.0", "event_type": "ATTEMPT_CREATED", "run_id": manifest["run_id"], "actor": "controller", "observed_at": "2026-08-26T00:00:00.000000Z", "attempt_id": child["attempt_id"], "artifact_digest": child["digest"]})
    rewrite_journal(root, events)
    with pytest.raises(ValueError, match="invalid attempt"):
        derive_state(root)


def test_lineage_authority_matrix_accepts_only_the_exact_immediate_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Public creation rejects every alternate child binding before publication."""
    variants = ("missing", "wrong", "unpaired", "module", "policy", "unknown")
    for variant in variants:
        project = tmp_path / variant
        project.mkdir()
        root = _selected_run(project)
        parent = create_attempt(root, _identity(project), phase_two_baseline(root, project, _identity(project)))
        if variant == "unknown":
            _append_synthetic_unknown(root, parent["attempt_id"], DIGEST)
        _append_synthetic_terminal(root, parent["attempt_id"], DIGEST, monkeypatch)
        if variant == "missing":
            identity = _identity(project)
        elif variant == "wrong":
            identity = _identity(project, parent_attempt_id="a" * 32, retry_reason="retry-1")
        elif variant == "unpaired":
            identity = _identity(project, parent_attempt_id=parent["attempt_id"])
        elif variant == "module":
            (project / "child").mkdir()
            identity = _identity(project, module="child", parent_attempt_id=parent["attempt_id"], retry_reason="retry-1")
        elif variant == "policy":
            identity = {**_identity(project, parent_attempt_id=parent["attempt_id"], retry_reason="retry-1"), "policy_profile": "local-pilot-v1"}
        else:
            identity = _identity(project, parent_attempt_id=parent["attempt_id"], retry_reason="retry-1")
        before = _artifact_snapshot(root)
        with pytest.raises(ValueError):
            create_attempt(root, identity, phase_two_baseline(root, project, _identity(project)))
        assert _artifact_snapshot(root) == before, variant

    project = tmp_path / "exact"
    project.mkdir()
    root = _selected_run(project)
    parent = create_attempt(root, _identity(project), phase_two_baseline(root, project, _identity(project)))
    _append_synthetic_terminal(root, parent["attempt_id"], DIGEST, monkeypatch)
    child = create_attempt(root, _identity(project, parent_attempt_id=parent["attempt_id"], retry_reason="retry-1"), phase_two_baseline(root, project, _identity(project, parent_attempt_id=parent["attempt_id"], retry_reason="retry-1")))
    assert child["parent_attempt_id"] == parent["attempt_id"]
