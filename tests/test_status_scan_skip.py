"""v0.9 B1: ``status`` compares an open attempt with its baseline without running the content scanner over the bytes the scan passed —
the scanner of this package sees every new and every changed byte; ``scan``, ``materialize`` and ``ingest`` judge every byte, as before."""
from __future__ import annotations

import ast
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
TOOLS = Path(__file__).resolve().parents[1] / "tools"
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


def _tools_imports(nodes) -> dict[str, set[str]]:
    """``{local name: files of tools/}`` of the imports among ``nodes`` that bring in a module of the package."""
    found: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "tools":
            for alias in node.names:
                module = node.module.split(".")[1] if "." in node.module else alias.name
                found.setdefault(alias.asname or alias.name, set()).add(module + ".py")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("tools."):
                    found.setdefault(alias.asname or "tools", set()).add(alias.name.split(".")[1] + ".py")
    return found


def _modules_the_content_rules_read() -> set[str]:
    """The files of ``tools/`` the rules of the content read: from ``_secret_rule`` through every definition of the inventory it names, and
    every import of the other modules of the digest."""
    tree = ast.parse((TOOLS / "project_inventory.py").read_text(encoding="utf-8"))
    own = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            own.update({name.id: node for name in ast.walk(node) if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)})
    imported, reached, waiting, seen = _tools_imports(tree.body), set(), ["_secret_rule"], set()
    while waiting:
        name = waiting.pop()
        if name in seen:
            continue
        seen.add(name)
        reached |= imported.get(name, set())
        inside = list(ast.walk(own[name])) if name in own else []
        reached.update(*_tools_imports(inside).values())  # an import inside a rule counts too
        waiting += [node.id for node in inside if isinstance(node, ast.Name)]
    for module in set(drift_scan._SCANNER_MODULES) - {"project_inventory.py"}:
        reached.update(*_tools_imports(ast.walk(ast.parse((TOOLS / module).read_text(encoding="utf-8")))).values())
    return reached


def test_the_rules_of_the_content_stay_inside_the_digest_of_the_scanner() -> None:
    """A rule that reads a module outside the digest would change without changing it, and ``status`` would pass bytes the new rule refuses."""
    reached = _modules_the_content_rules_read()
    assert "scan_rules.py" in reached, reached  # the walk does find what the rules read
    outside = reached - set(drift_scan._SCANNER_MODULES)
    assert not outside, f"add {sorted(outside)} to tools/drift_scan._SCANNER_MODULES (scanner_digest): the rules of the content read it"
