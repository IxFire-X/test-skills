"""The write rights the header of the orchestrate skill declares are the places the commands of the package write to — seen in the project, not
read in the code: every changed file lies in a declared place, every declared place is met."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Callable

import pytest

from tests.helpers_cli import run_cli
from tests.helpers_mode_b import prepared_project
from tests.helpers_review import opened_review, review_cycle, verdict_file, verdict_to_slot
from tests.p4_flow import ingest, junit, materialize, word, write_report
from tests.test_skillsrc_human_keys import _project, _stale
from tools import api, call_trace, pack_registry, project_inventory, run_journal
from tools.init_skillsrc import ensure_skillsrc

ROOT = Path(__file__).resolve().parents[1]
RUN = r"\.pilot-runs/(?!init/|\.)[^/]+/"
PLACES = (  # (the path of a file from the project, the words of ``write`` that declare it)
    (RUN + r"(?!published/)", "<project>/.pilot-runs/<run_id>/"),
    (RUN + r"published/", "publication directory: <run>/published"),
    (r"\.pilot-runs/\.trace/", "<project>/.pilot-runs/.trace/"),
    (r"\.pilot-runs/init/", "<project>/.pilot-runs/init/"),
    (r"\.skillsrc$", "<project>/.skillsrc"),
    (r"evidence/[^/]+\.skillsrc$", "--immutable-evidence-dir inside the project"),
    (r"docs/to_do/", "below <project>/docs/to_do/"),
    (r"tests/", "the generated test files in the test root of the module"),
)


def _files(project: Path) -> dict[str, bytes]:
    return {path.relative_to(project).as_posix(): path.read_bytes() for path in project.rglob("*") if path.is_file()}


def _written(project: Path, command: Callable[[], object]) -> set[str]:
    before = _files(project)
    command()
    after = _files(project)
    return {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}


def _init(project: Path, *args: str) -> dict:
    return json.loads(run_cli("tools.init_skillsrc", "--project", project, *args).stdout)


def _by_init(folder: Path) -> set[str]:
    """init that waits for an answer, the answers file where its hint says (the agent's own write), init with a report, an approved replacement."""
    project = _project(folder)
    hinted = re.search(r"\(например (\S+?)\)", _init(project, "--write")["fix"]).group(1)

    def answer() -> None:
        (project / hinted).parent.mkdir(parents=True, exist_ok=True)
        (project / hinted).write_text(json.dumps({"module:root:test.framework": "pytest"}), encoding="utf-8")

    written = _written(project, answer)
    written |= _written(project, lambda: _init(project, "--answers", hinted, "--write", "--output", "docs/to_do/init.json"))
    _stale(project)
    proposal = ensure_skillsrc(project, {}, write=False)["proposal"]
    approval = project / hinted.rsplit("/", 1)[0] / "approval.json"
    approval.write_text(json.dumps({"approval_id": "rights", **{key: proposal[key] for key in ("original_digest", "proposed_digest")}}), encoding="utf-8")
    (project / "evidence").mkdir()
    return written | _written(project, lambda: _init(project, "--write", "--replacement-approval", approval.relative_to(project).as_posix(),
                                                     "--immutable-evidence-dir", str(project / "evidence")))


def _by_mode_b(folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """materialize, a failed report the human's run left, ingest, and a command with the trace of the calls on."""
    project, run_root, _attempt_id = prepared_project(folder)
    suite: list = []
    written = _written(project, lambda: suite.append(word(materialize(project, run_root, capsys))))
    report = junit([("tests.test_generated", "test_selected")], suite=suite[0]).replace('failures="0"', 'failures="1"').replace(
        'time="0.01"/>', 'time="0.01"><failure message="assert 1 == 2">assert 1 == 2</failure></testcase>')
    write_report(project / "test-results/pytest.xml", report)
    written |= _written(project, lambda: ingest(project, run_root, capsys))
    for module, name in ((project_inventory, "_build_inventory"), (run_journal, "_events_full"), (pack_registry, "scan_disk")):
        monkeypatch.setattr(module, name, getattr(module, name))  # the counters of the trace wrap them: put back after the test
    monkeypatch.setattr(call_trace, "_SCANNED", [])
    monkeypatch.setenv(call_trace.FLAG, "1")
    monkeypatch.setattr(sys, "argv", ["x", "status", "--run-root", str(run_root)])
    return written | _written(project, lambda: call_trace.run("api", lambda: api.main(sys.argv[1:])))


def _by_review(folder: Path) -> set[str]:
    """The submit of an accepting verdict: the case set is published."""
    run = opened_review(folder)
    verdict_to_slot(run, verdict_file(run))
    return _written(Path(run["project"]), lambda: review_cycle("submit", run))


def test_the_commands_write_where_the_header_declares_and_nowhere_else(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    skill = (ROOT / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    declared = next(line for line in skill.splitlines() if line.startswith("  write: "))
    written = _by_init(tmp_path / "init") | _by_mode_b(tmp_path / "mode-b", capsys, monkeypatch) | _by_review(tmp_path / "review")
    assert [name for name in sorted(written) if not any(re.match(place, name) for place, _words in PLACES)] == []
    assert [words for place, words in PLACES if not any(re.match(place, name) for name in written)] == []  # every place is met
    assert [words for _place, words in PLACES if words not in declared] == []
