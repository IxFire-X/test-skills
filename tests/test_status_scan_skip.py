"""v0.9 B1: ``status`` compares an open attempt with its baseline without running the content scanner over the bytes the scan passed —
the scanner of this package sees every new and every changed byte; ``scan``, ``materialize`` and ``ingest`` judge every byte, as before."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_first_run import _python_project
from tests.test_inventory_cache import _counted
from tests.test_scan_guard import _scan, _status
from tools import drift_scan, pilot_state, project_inventory, run_scan
from tools.digests import digest_bytes
from tools.project_inventory import build_inventory, inventory_cache

APP = "services/api/src/app.py"
SECRET = ('KEY = "' + "AKIA" + "ABCDEFGH12345678" + '"\n').encode("ascii")  # put together here: no key lies in the repository


def _scanned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, dict, dict]:
    project = _python_project(tmp_path, runtime=False)
    code, payload = _scan(project, monkeypatch)
    assert code == 0, payload
    root = Path(payload["run_root"])
    attempt = pilot_state.derive_state(root)["attempts"][-1]
    return project, root, pilot_state.frozen_baseline(root, attempt), attempt


def _inventory(project: Path, **extra) -> dict:
    return build_inventory(project, project / "services" / "api", generated_roots=(project / ".pilot-runs",), **extra)


def _content_scans(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The project paths whose bytes went through the content rules of the scanner."""
    seen: list[str] = []
    real = project_inventory._secret_rule

    def spy(path, contents, project_path=None):
        if contents and project_path:
            seen.append(project_path)
        return real(path, contents, project_path)

    monkeypatch.setattr(project_inventory, "_secret_rule", spy)
    return seen


def test_the_baseline_of_a_scan_names_its_scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project, _root, baseline, _attempt = _scanned(tmp_path, monkeypatch)
    assert baseline["scanner_digest"] == drift_scan.scanner_digest()


def test_status_scans_no_byte_the_scan_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _baseline, _attempt = _scanned(tmp_path, monkeypatch)
    seen = _content_scans(monkeypatch)
    answer = _status(project, root.name, monkeypatch)
    assert "drift" not in answer and "drift_check_error" not in answer, answer
    assert not [path for path in seen if path.startswith("services/api/")], seen


@pytest.mark.parametrize("target", [APP, "services/api/src/new.py"], ids=["changed", "new"])
def test_a_secret_in_a_byte_the_scan_did_not_pass_is_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str) -> None:
    project, _root, baseline, _attempt = _scanned(tmp_path, monkeypatch)
    (project / target).write_bytes(SECRET)
    found = _inventory(project, scanned=baseline["inputs"])
    assert [row["reason_code"] for row in found["exclusions"] if row["project_path"] == target] == ["SECRET_SUSPECTED"], found["exclusions"]


def test_an_unchanged_project_gives_the_inventory_of_the_full_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, _root, baseline, _attempt = _scanned(tmp_path, monkeypatch)
    assert _inventory(project, scanned=baseline["inputs"]) == _inventory(project)


def test_status_scans_every_byte_when_the_baseline_names_another_scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _baseline, _attempt = _scanned(tmp_path, monkeypatch)
    monkeypatch.setattr(drift_scan, "scanner_digest", lambda: "sha256:" + "0" * 64)  # the package was updated after the scan
    seen = _content_scans(monkeypatch)
    _status(project, root.name, monkeypatch)
    assert APP in seen, seen


def test_a_baseline_without_the_scanner_skips_nothing() -> None:
    assert drift_scan.passed_inputs({"inputs": [{"project_path": APP, "content_digest": "sha256:" + "0" * 64}]}) is None


def test_the_comparison_of_scan_scans_every_byte(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _baseline, attempt = _scanned(tmp_path, monkeypatch)
    seen = _content_scans(monkeypatch)
    run_scan.baseline_check(project, root, attempt, project / "services" / "api")  # as scan compares its unfinished runs
    assert APP in seen, seen


def test_the_comparison_of_materialize_and_ingest_scans_every_byte(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _baseline, attempt = _scanned(tmp_path, monkeypatch)
    monkeypatch.setattr(pilot_state, "read_attempt_receipt", lambda *args: {"record": {"delta": {"files": []}}})  # the delta materialize wrote
    seen = _content_scans(monkeypatch)
    request = SimpleNamespace(adapter_id="pytest:selected-symbols-v1", build_profile="default", typed_parameters={}, executable=None)
    with pytest.raises(ValueError, match="runtime"):  # the fixture has no runtime: refused after the inventory
        run_scan.baseline_check(project, root, attempt, project / "services" / "api", request)
    assert APP in seen, seen


def test_the_cache_of_a_command_hands_no_shortcut_to_a_full_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, _root, _baseline, _attempt = _scanned(tmp_path, monkeypatch)
    (project / APP).write_bytes(SECRET)
    forged = [{"project_path": APP, "content_digest": digest_bytes(SECRET)}]  # marked as passed, never scanned
    with inventory_cache():
        _inventory(project, scanned=forged)
        full = _inventory(project)
    assert APP not in [row["project_path"] for row in full["files"]]


def test_status_builds_the_inventory_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _baseline, _attempt = _scanned(tmp_path, monkeypatch)
    built = _counted(monkeypatch)
    _status(project, root.name, monkeypatch)
    assert built["built"] == 1, built
