"""The report of a finished run whose document was edited afterwards: the report reads the journal of the run, and the edit is no part of it."""
from __future__ import annotations

import json
from pathlib import Path

from tests import test_profile_flows as flows
from tests.test_pack_profile import copy_profile


def test_the_report_of_a_finished_run_is_built_after_its_document_was_edited(tmp_path: Path) -> None:
    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    flows._cases_to_effective(pack, run)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    code, finished = flows._cli(pack, "tools.run_pipeline", "finish", *coordinates)
    assert code in (0, 1), finished
    code, reported = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    assert code == 0, reported

    document = run["project"] / "docs" / "requirements.md"
    document.write_text(document.read_text(encoding="utf-8") + "REQ-2 Новая строка после прогона.\n", encoding="utf-8")

    code, again = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    assert code == 0, json.dumps({"exit": code, "answer": again}, ensure_ascii=False)
