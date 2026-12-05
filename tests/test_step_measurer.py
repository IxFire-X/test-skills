"""The measurer of the steps takes the accepted set of an attempt only by the strict reader of the journal."""
from __future__ import annotations

import json
from pathlib import Path

from tests.helpers_mode_b import cases_only_effective
from tools import pilot_state, step_size


def _measured(run_root: Path, attempt_id: str) -> "step_size._Journal":
    return step_size._Journal(run_root.parents[1], run_root, pilot_state.derive_state(run_root), attempt_id)


def test_an_accepted_set_no_event_stands_behind_names_no_file(tmp_path: Path) -> None:
    run_root, attempt_id = cases_only_effective(tmp_path)
    path = pilot_state.receipt_target(run_root, attempt_id, "effective-canonical")
    value = json.loads(path.read_bytes())
    digest = pilot_state.read_effective_canonical(run_root, attempt_id)["document_digest"]
    honest = _measured(run_root, attempt_id)
    assert honest.documents[digest] == path and digest in honest.bundled
    planted = run_root.parents[1] / "planted-bundle.json"
    planted.write_text("{}", encoding="utf-8")
    value["effective_bundle_receipt"] = {**value["effective_bundle_receipt"], "json_path": str(planted)}
    path.write_text(json.dumps(value), encoding="utf-8")  # the seal no longer fits these bytes
    measured = _measured(run_root, attempt_id)
    # the assembled candidate keeps the digest in the journal, with no file; neither the carrier nor the bundle it names is taken
    assert measured.documents.get(digest) is None and digest not in measured.bundled and measured.document(digest) != planted
