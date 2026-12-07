"""A stage answer read as recorded is not remembered for the live read of the same closure: the cache holds a check only for the read that makes it."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.test_au5_single_checks import SPEC, SPEC_PATH, PACK_ROOT, _request_requirements, _spec_run
from tests.test_marker_parts import _marker, _publish_part
from tools import pilot_state
from tools.build_context import build_context
from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER
from tools.context_marker_parts import merge_parts


def _marked_run(tmp_path: Path) -> tuple[Path, str, str]:
    root, attempt_id, baseline, receipts = _spec_run(tmp_path)
    entry = {"path": SPEC_PATH, "content": SPEC, "sha256": "sha256:" + hashlib.sha256(SPEC.encode("utf-8")).hexdigest()}
    rows = build_context(PACK_ROOT, docs_snapshot=[entry])["artifacts"]["analytics_documentation"]["requirements"]
    _request_requirements(root, attempt_id, baseline)
    requirements = pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", _marker([REQUIREMENTS_PLACEHOLDER], requirements=rows))
    for index, receipt in enumerate(receipts, start=1):
        _publish_part(root, attempt_id, baseline, index, receipt, requirements, _marker([f"src/part{index - 1}.py — x"], requirements=rows))
    return root, attempt_id, merge_parts(root)["content_digest"]


def test_a_marker_read_as_recorded_is_read_live_again_in_the_same_closure(tmp_path: Path) -> None:
    root, attempt_id, digest = _marked_run(tmp_path)
    (tmp_path / SPEC_PATH).write_bytes((SPEC + "\nchanged\n").encode("utf-8"))
    with pilot_state.closure_cache():
        with pilot_state.as_recorded(root):
            pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", digest)
        with pytest.raises(ValueError):
            pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", digest)

