"""The plan of the parts needs the size of each code map alone: a command makes a map once for a run, the next one takes its size from the run."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import shared_parts_run
from tests.test_marker_parts import _publish_requirements
from tools import api, code_skeleton, run_pipeline
from tools.context_marker_parts import plan, records_map_sizes
from tools.model_records import ContextDrifted

SIZES = "marker-views/code-map-sizes.json"


def _unrecorded(tmp_path: Path) -> Path:
    root, attempt_id, baseline, _receipts = shared_parts_run(tmp_path)
    _publish_requirements(root, attempt_id, baseline)
    (root / SIZES).unlink(missing_ok=True)
    return root


def _planned(tmp_path: Path) -> tuple[Path, list]:
    root = _unrecorded(tmp_path)
    with records_map_sizes(True):
        return root, plan(root)["parts"]


def _tree(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def test_status_leaves_the_run_as_it_was(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _unrecorded(tmp_path)
    before = _tree(root)
    assert run_pipeline.main(["status", "--project", str(root.parent.parent), "--run", root.name]) == 0
    assert '"context-marker:batch-001"' in capsys.readouterr().out and _tree(root) == before  # the plan of the parts was made, nothing was written


def test_prepare_records_the_sizes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _unrecorded(tmp_path)
    assert api.main(["prepare", "--run-root", str(root), "--stage", "context-marker:batch-001", "--model-id", "m", "--invocation-id", "i"]) == 0
    assert (root / SIZES).is_file()


def _made(monkeypatch: pytest.MonkeyPatch) -> list:
    made, real = [], code_skeleton.view_bytes
    monkeypatch.setattr(code_skeleton, "view_bytes", lambda *args, **kwargs: made.append(1) or real(*args, **kwargs))
    return made


def test_the_next_plan_makes_no_map_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, first = _planned(tmp_path)
    made = _made(monkeypatch)
    assert (plan(root)["parts"], made) == (first, [])


def test_a_changed_file_still_refuses_the_plan(tmp_path: Path) -> None:
    root, _first = _planned(tmp_path)
    changed = sorted((root.parent.parent / "src").rglob("*.py"))[0]
    changed.write_bytes(changed.read_bytes() + b"# more\n")
    with pytest.raises(ContextDrifted):
        plan(root)


def test_an_edited_record_is_not_believed(tmp_path: Path) -> None:
    root, first = _planned(tmp_path)
    record = json.loads((root / SIZES).read_bytes())
    record["sizes"] = dict.fromkeys(record["sizes"], 1)
    (root / SIZES).write_text(json.dumps(record), encoding="utf-8")
    assert plan(root)["parts"] == first


def test_a_record_of_other_map_rules_is_not_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import context_marker_parts

    root, _first = _planned(tmp_path)
    monkeypatch.setattr(context_marker_parts, "_map_rules", lambda: "sha256:" + "0" * 64)
    made = _made(monkeypatch)
    plan(root)
    assert made


def test_a_size_that_is_no_number_is_made_again(tmp_path: Path) -> None:
    from tools.run_store import canonical_bytes, sealed

    root, first = _planned(tmp_path)
    record = json.loads((root / SIZES).read_bytes())
    (root / SIZES).write_bytes(canonical_bytes(sealed({"rules": record["rules"], "sizes": dict.fromkeys(record["sizes"], "много")})))
    assert plan(root)["parts"] == first


def test_a_record_nested_too_deep_is_made_again(tmp_path: Path) -> None:
    root, first = _planned(tmp_path)
    (root / SIZES).write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    assert plan(root)["parts"] == first
