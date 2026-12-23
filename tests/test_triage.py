"""V6, part A: the triage of the failed tests to the place in the code — the input the model reads, the check of its answer and the command over a closed run.

The failed rows below are values: the code that groups and checks them runs nothing.  The end-to-end tests use a real failed run of the fixture project."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.p4_flow import ingest
from tests.snapshots import restored
from tests.test_repair_offer import _failed_run
from tools import failure_triage as ft
from tools import run_pipeline

NAMES = {"F::a": "T.a", "F::b": "T.b", "F::c": "T.c"}
CASES = {"F::a": ["TC-1"], "F::b": ["TC-2"], "F::c": ["TC-3"]}
REQUIREMENTS = {"TC-1": [("R1", "An owner is created with the answer 201.")], "TC-2": [("R2", "A pet is listed.")], "TC-3": [("R3", "A visit is saved.")]}
KINDS = {"src/app/Owners.java": "app", "tests/test_owners.py": "test"}
LINES = {"src/app/Owners.java": 80, "tests/test_owners.py": 40}


def _row(node: str, failure_class: str = "check", message: str = "expected: <201> but was: <200>", failure_type: str = "AssertionFailedError") -> dict:
    return {"nodeid": node, "kind": "assertion_failed", "failure_class": failure_class, "failure_type": failure_type, "message": message, "place": "Owners.java:12"}


def _asked(rows: list[dict], judged: dict | None = None) -> tuple[dict, int]:
    asked, _groups, silent = ft.build_input(rows, names=NAMES, cases=CASES, requirements=REQUIREMENTS, judged=judged or {}, test_files=["tests/test_owners.py"],
                                            source_files=["src/app/Owners.java"])
    return asked, silent


def _verdict(group: str, **changes) -> dict:
    return {"group": group, "side": "application", "confidence": "high", "file": "src/app/Owners.java", "line": 12, "symbol": "Owners.create", "title": "Owner is not created",
            "wrong": "the answer is 200", "requirement": "R1", **changes}


def _codes(groups: list[str], verdicts: list[dict], lines=LINES.get) -> list[str]:
    asked = {"groups": [{"group": group} for group in groups]}
    return [row["code"] for row in ft.check_answer(asked, {"verdicts": verdicts, "warnings": []}, kinds=KINDS, lines=lines, requirement_ids={"R1", "R2"})]


# --- the input -------------------------------------------------------------------------------------------------------------------------------

def test_a_verdict_of_the_repair_is_not_asked_again() -> None:
    asked, _silent = _asked([_row("F::a", "setup", "403"), _row("F::b", "setup", "404"), _row("F::c")], judged={"F::a": "test", "F::b": "application"})

    assert sorted(name for group in asked["groups"] for name in group["tests"]) == ["T.b", "T.c"]
    assert [group.get("side") for group in asked["groups"] if group["tests"] == ["T.b"]] == ["application"]


def test_a_silent_stand_is_not_sent_to_the_model() -> None:
    asked, silent = _asked([_row("F::a", "setup", "java.net.ConnectException: Connection refused", "SetupFailed"), _row("F::b")])

    assert silent == 1 and [group["tests"] for group in asked["groups"]] == [["T.b"]]


def test_the_input_holds_the_requirements_of_the_cases_of_a_group_and_masks_the_address() -> None:
    asked, _silent = _asked([_row("F::a", message="expected 201 but was 200 from http://stand.local:8080/owners")])

    group = asked["groups"][0]
    assert group["requirements"] == ["R1"] and asked["requirements"] == {"R1": "An owner is created with the answer 201."}
    assert "stand.local" not in group["message"] and "<адрес>" in group["message"]


def test_every_failed_test_is_a_group_until_there_are_too_many_then_equal_failures_join(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row("F::a"), _row("F::b"), _row("F::c", message="expected: <1> but was: <9> in ownerName")]
    assert [group["count"] for group in _asked(rows)[0]["groups"]] == [1, 1, 1]

    monkeypatch.setattr(ft, "MAX_GROUPS", 2)
    assert [group["count"] for group in _asked(rows)[0]["groups"]] == [2, 1]

    monkeypatch.setattr(ft, "MAX_GROUPS", 1)
    asked = _asked(rows)[0]
    assert [group["count"] for group in asked["groups"]] == [2] and asked["groups_omitted"] == 1


# --- the answer ------------------------------------------------------------------------------------------------------------------------------

def test_every_failed_method_gets_one_verdict() -> None:
    assert _codes(["G1", "G2"], [_verdict("G1"), _verdict("G2")]) == []
    assert _codes(["G1", "G2"], [_verdict("G1")]) == ["TRIAGE_GROUP_MISSING"]
    assert _codes(["G1"], [_verdict("G1"), _verdict("G1")]) == ["TRIAGE_GROUP_TWICE"]
    assert _codes(["G1"], [_verdict("G1"), _verdict("G7")]) == ["TRIAGE_GROUP_UNKNOWN"]


@pytest.mark.parametrize("file", ["../../etc/hosts", "/etc/hosts", "C:/Windows/win.ini", ".env", "src/app/OWNERS.java", "./src/app/Owners.java"])
def test_a_place_outside_the_project_is_refused(file: str) -> None:
    opened: list[str] = []

    codes = _codes(["G1"], [_verdict("G1", file=file)], lines=lambda path: opened.append(path) or 10)

    assert codes == ["TRIAGE_PLACE_UNKNOWN"] and opened == []  # a path the model wrote is looked up, never opened


def test_a_place_of_the_application_is_not_a_test_and_a_place_of_the_test_is() -> None:
    assert _codes(["G1"], [_verdict("G1", file="tests/test_owners.py")]) == ["TRIAGE_PLACE_SIDE"]
    assert _codes(["G1"], [_verdict("G1", side="test")]) == ["TRIAGE_PLACE_SIDE"]
    assert _codes(["G1"], [_verdict("G1", side="test", file="tests/test_owners.py", line=3)]) == []


@pytest.mark.parametrize("line", [0, 81, -1])
def test_a_line_the_file_does_not_have_is_refused(line: int) -> None:
    assert _codes(["G1"], [_verdict("G1", line=line)]) == ["TRIAGE_PLACE_LINE"]


def test_a_place_may_be_left_out() -> None:
    assert _codes(["G1"], [_verdict("G1", file=None, line=None, symbol=None)]) == []


def test_a_requirement_the_set_does_not_have_is_refused() -> None:
    assert _codes(["G1"], [_verdict("G1", requirement="R9")]) == ["TRIAGE_REQUIREMENT"]
    assert _codes(["G1"], [_verdict("G1", requirement=None)]) == []


@pytest.mark.parametrize("broken", [{"side": "broken"}, {"confidence": "sure"}, {"line": "12"}, {"extra": "x"}, {"wrong": "w" * 2000}, {"title": "t" * 300}])
def test_an_answer_of_another_form_is_refused(broken: dict) -> None:
    assert _codes(["G1"], [_verdict("G1", **broken)]) == ["TRIAGE_ANSWER_FORM"]


# --- the command over a closed run -----------------------------------------------------------------------------------------------------------

def _closed(tmp_path: Path, capsys) -> tuple[Path, Path]:
    """A closed run of the fixture project whose one test failed on its check."""
    def build(home: Path) -> Path:
        home.rmdir()  # ``_failed_run`` copies the fixture project to this very folder
        project, run_root, _attempt = _failed_run(home.parent, capsys)
        code, _output = ingest(project, run_root, capsys)
        assert code == 1
        return run_root

    return restored(tmp_path, "triage-closed-run", build)


def _triage(project: Path, run_root: Path, capsys, *flags: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = run_pipeline.main(["triage", "--project", str(project), "--run", run_root.name, *flags])
    return code, json.loads(capsys.readouterr().out)


def _files(run_root: Path) -> dict[str, bytes]:
    return {path.relative_to(run_root).as_posix(): path.read_bytes() for path in sorted(run_root.rglob("*")) if path.is_file()}


def _answer(asked_output: dict, **changes) -> None:
    group = json.loads((Path(asked_output["read"][1])).read_text(encoding="utf-8"))["asked"]["groups"][0]
    verdict = {"group": group["group"], "side": "application", "confidence": "medium", "file": "src/sample.py", "line": 2, "symbol": "combine", "title": "combine drops a part",
               "wrong": "the answer is 403", "requirement": None, **changes}
    slot = Path(asked_output["answer_slot"])
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_text(json.dumps({"verdicts": [verdict], "warnings": []}), encoding="utf-8")


def test_the_journal_is_byte_for_byte(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    journal = (run_root / "events.jsonl").read_bytes()

    code, asked = _triage(project, run_root, capsys)
    assert code == 0, asked
    _answer(asked, line=999)
    code, refused = _triage(project, run_root, capsys, "--submit")
    assert code != 0 and "TRIAGE_PLACE_LINE" in json.dumps(refused)
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")
    assert code == 0, done

    assert (run_root / "events.jsonl").read_bytes() == journal and not (run_root / "refusals.jsonl").exists()


def test_triage_writes_only_its_names(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    before = _files(run_root)

    _code, asked = _triage(project, run_root, capsys)
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")
    assert code == 0, done

    after = _files(run_root)
    changed = {name for name in after if before.get(name) != after[name]}
    assert changed == {"triage.json", "incoming/triage.json"} and set(before) <= set(after)
