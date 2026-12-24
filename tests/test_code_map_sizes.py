"""The plan of the parts needs the size of each code map alone: a command makes a map once for a run, the next one takes its size from the run."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import shared_parts_run
from tests.test_marker_parts import _publish_requirements
from tools import code_skeleton
from tools.context_marker_parts import plan
from tools.model_records import ContextDrifted

SIZES = "marker-views/code-map-sizes.json"


def _planned(tmp_path: Path) -> tuple[Path, list]:
    root, attempt_id, baseline, _receipts = shared_parts_run(tmp_path)
    _publish_requirements(root, attempt_id, baseline)
    (root / SIZES).unlink(missing_ok=True)
    return root, plan(root)["parts"]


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
