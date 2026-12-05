"""A finished run whose document was edited afterwards: report and status read the run as it was recorded — the edit is no part of it, and the report says
what it could not check in that document."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tests import test_profile_flows as flows
from tests.test_pack_profile import copy_profile
from tests.test_requirement_labels import DOC
from tools import requirement_lines

APPROVED = "Документ {path} изменён после начала прогона или не читается: номера требований и пометки о неясном в его строках не сверены."  # the user, 05.12


def _finished_then_edited(tmp_path: Path) -> tuple[Path, dict, tuple[str, ...], dict]:
    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    flows._cases_to_effective(pack, run)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    code, finished = flows._cli(pack, "tools.run_pipeline", "finish", *coordinates)
    assert code in (0, 1), finished
    code, reported = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    assert code == 0, reported
    before = json.loads((run["run_root"] / "report.json").read_bytes())
    document = run["project"] / DOC
    document.write_text(document.read_text(encoding="utf-8") + "REQ-2 Новая строка после прогона.\n", encoding="utf-8")
    return pack, run, coordinates, before


def test_report_and_status_answer_after_the_document_of_a_finished_run_changed(tmp_path: Path) -> None:
    pack, run, coordinates, before = _finished_then_edited(tmp_path)
    code, again = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    assert code == 0, json.dumps({"exit": code, "answer": again}, ensure_ascii=False)
    after = json.loads((run["run_root"] / "report.json").read_bytes())
    assert after["changed_documents"] == [DOC] and "changed_documents" not in before
    assert "- " + APPROVED.format(path=DOC) in (run["run_root"] / "report.md").read_text(encoding="utf-8").splitlines()
    code, status = flows._cli(pack, "tools.run_pipeline", "status", *coordinates)
    assert code == 0 and status["attempt_state"] == "TERMINAL" and "drift" not in status, status


def test_a_rewritten_receipt_of_the_run_still_refuses_the_report(tmp_path: Path) -> None:
    pack, run, coordinates, _before = _finished_then_edited(tmp_path)
    document = (run["project"] / DOC).read_bytes()
    [target] = (run["run_root"] / "context-selections").glob("*/*.json")
    receipt = json.loads(target.read_text(encoding="utf-8"))
    [row] = [item for item in receipt["files"] if item["project_path"].endswith("requirements.md")]
    row["content_digest"], row["size"] = "sha256:" + hashlib.sha256(document).hexdigest(), len(document)  # as if the run had read the edited file
    for resealed in (False, True):  # with the old seal of the body, then with a new one: the journal binds the receipt either way
        if resealed:
            body = json.dumps({key: value for key, value in receipt.items() if key != "digest"}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            receipt["digest"] = "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()
        target.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        code, refused = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
        assert code == 2 and "context selection" in refused["message"], (resealed, refused)


def test_the_line_of_a_changed_document_is_the_approved_one_with_its_path_escaped() -> None:
    assert requirement_lines.CHANGED_LINE == APPROVED
    assert requirement_lines.changed_document_lines(["docs/a*b|c.md"]) == ["- " + APPROVED.format(path="docs/a\\*b|c.md")]
