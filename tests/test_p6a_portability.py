"""P6a (bugs B-4, B-6 of the review of 02.11): a project moved to another folder, a package whose line endings were changed.

Before: a copied project lost all its runs (``EXECUTION_COORDINATES`` without a fix: the manifest holds the absolute path
and is compared byte for byte), and a CRLF package failed ``doctor`` with "does not match runtime bytes"."""
from __future__ import annotations

import builtins
import contextlib
import hashlib
import io
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_mode_b import prepared_project
from tests.helpers_project import junction
from tests.test_p4_ingest import _args, _human_run
from tests.test_review_notes import _selected_run, _two_notes
from tools import exec_commands, open_runs, ready, run_journal, run_outcome, run_pipeline, run_receipts, run_report, run_store
from tools.doctor import inspect_environment
from tools.run_pipeline import HostStop, _read_run_coordinate

ROOT = Path(__file__).resolve().parents[1]


def _terminal_run(tmp_path: Path) -> Path:
    from tests.helpers_mode_b import build_finished_run  # built in this folder: the module fixture keeps it (no snapshot)

    return build_finished_run(tmp_path)


def _open_run(tmp_path: Path) -> Path:
    return _selected_run(tmp_path, _two_notes)[0]


@pytest.fixture(scope="module")
def made_runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Path, str]]:
    """One project with a run per kind, made once (a run takes a minute); each test moves a copy of it."""
    runs = {}
    for name, make in (("terminal", _terminal_run), ("open", _open_run)):
        source = tmp_path_factory.mktemp(name) / "work" / "petclinic"
        source.mkdir(parents=True)
        runs[name] = (source, make(source).name)
    return runs


def _moved(tmp_path: Path, runs: dict[str, tuple[Path, str]], kind: str) -> tuple[Path, Path, str]:
    source, run_id = runs[kind]
    target = tmp_path / "colleague" / "PetClinic-copy"
    target.parent.mkdir()
    shutil.copytree(source, target)
    return source, target, run_id


def _call(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    capsys.readouterr()
    code = run_pipeline.main(argv)
    return code, json.loads(capsys.readouterr().out.split("\nrun_id:")[0])


@pytest.mark.parametrize("kind", ["terminal", "open"])
def test_status_of_a_moved_project_works_and_says_it_was_moved(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs, kind: str) -> None:
    source, target, run_id = _moved(tmp_path, made_runs, kind)
    code, status = _call(["status", "--project", str(target), "--run", run_id], capsys)
    assert code == 0 and status["status"] == "ok" and status["run_id"] == run_id, status
    [warning] = [item for item in status["warnings"] if "PROJECT_MOVED" in str(item)]
    assert str(source) in warning and str(target) in warning
    assert status["project_moved"]["code"] == "PROJECT_MOVED" and status["project_moved"]["fix"].startswith("проект перенесён:")
    # the answer is the one of the place where the run was made
    _, home = _call(["status", "--project", str(source), "--run", run_id], capsys)
    assert not [item for item in home.get("warnings", []) if "PROJECT_MOVED" in str(item)] and "project_moved" not in home
    assert status["attempt_state"] == home["attempt_state"]


def test_status_of_a_moved_open_attempt_makes_no_baseline_comparison(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    """The baseline binds the folder name and path of the scan: compared in a moved project it would report a drift of no file."""
    source, target, run_id = _moved(tmp_path, made_runs, "open")
    _, home = _call(["status", "--project", str(source), "--run", run_id], capsys)
    assert home["attempt_state"] != "TERMINAL" and "drift" not in home and "drift_check_error" not in home, home
    code, status = _call(["status", "--project", str(target), "--run", run_id], capsys)
    assert code == 0 and status["project_moved"]["code"] == "PROJECT_MOVED", status
    assert "drift" not in status and "drift_check_error" not in status, status
    assert "сверка файлов с baseline" in status["project_moved"]["fix"]
    # finish and exec keep the old refusal on the moved project
    with pytest.raises(HostStop) as stop:
        _read_run_coordinate(target, run_id)
    assert stop.value.code == "EXECUTION_COORDINATES" and stop.value.fix.startswith("проект перенесён:")


@pytest.mark.parametrize("look", [open_runs.closed_cases, lambda project: open_runs.sections_beside(project, {"run_id": "0" * 32, "scan_request": {"docs": ["docs/a.md#One"]}})],
                         ids=["the closed runs", "the sections beside"])
def test_a_command_that_looks_at_an_older_run_of_a_moved_project_is_not_refused_for_it(tmp_path: Path, made_runs, look) -> None:
    _source, target, _run_id = _moved(tmp_path, made_runs, "terminal")
    with run_journal.closure_cache():  # as «убери кейс» and «дополни набор» ask: the run is another's, the command works with its own
        look(target)


def test_a_run_made_elsewhere_does_not_move_the_run_made_here_beside_it(tmp_path: Path, made_runs, monkeypatch: pytest.MonkeyPatch) -> None:
    """The folder of a project was renamed between two runs: the report of the second looks at the first (the advice on Zephyr) and still reads its own launch of the tests."""
    project, run_id = made_runs["terminal"]
    own, older, asked = project / ".pilot-runs" / run_id, project / ".pilot-runs" / ("a" * 32), run_store.run_project_move
    moved = {"recorded": str(tmp_path / "old-name"), "current": str(project), "same_structure": True, "missing": []}
    monkeypatch.setattr(run_store, "run_project_move", lambda where, root: moved if Path(root) == older else asked(where, root))
    with run_store.moved_project_allowed(), run_journal.closure_cache():
        assert run_store._moved_project_ok(project, older) and run_store.moved_recorded(project, older) == moved["recorded"]
        attempt = run_journal.derive_state(own)["attempts"][-1]["attempt_id"]
        assert run_receipts.read_attempt_receipt(own, attempt, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["stats"]["total"]
        assert run_store.moved_recorded(project, own) is None


def test_a_moved_run_is_still_refused_by_a_command_that_works_with_it(tmp_path: Path, made_runs) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    with pytest.raises(ValueError, match="PROJECT_MOVED"), run_journal.closure_cache():
        open_runs.closed_cases(target)  # the look before gives no permission
        run_store.read_run(target / ".pilot-runs" / run_id)


def test_report_of_a_moved_project_is_written(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    code, report = _call(["report", "--project", str(target), "--run", run_id], capsys)
    assert code == 0 and report["status"] == "ok", report
    assert any("PROJECT_MOVED" in str(item) for item in report["warnings"]), report
    assert (target / ".pilot-runs" / run_id / "report.md").is_file()


def test_the_run_files_of_a_moved_project_are_not_rewritten(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    run_root = target / ".pilot-runs" / run_id
    before = {path.relative_to(run_root): path.read_bytes() for path in run_root.rglob("*") if path.is_file()}
    _call(["status", "--project", str(target), "--run", run_id], capsys)
    after = {path.relative_to(run_root): path.read_bytes() for path in run_root.rglob("*") if path.is_file()}
    assert after == before


def test_a_changed_structure_is_refused_with_the_fix(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    inventory = json.loads(next((target / ".pilot-runs" / run_id / "inventories").glob("*.json")).read_text(encoding="utf-8"))
    gone = inventory["files"][0]["project_path"]  # the fixture project is small: its inventory is .skillsrc and little else
    (target / gone).unlink()
    for command in ("status", "report"):
        code, answer = _call([command, "--project", str(target), "--run", run_id], capsys)
        assert code != 0 and answer["reason"] == "EXECUTION_COORDINATES", answer
        assert answer["fix"].startswith("проект перенесён:") and gone in answer["fix"] and str(source) in answer["fix"], answer


def test_finish_and_exec_keep_the_old_refusal_but_now_with_the_fix(tmp_path: Path, made_runs) -> None:
    source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    with pytest.raises(HostStop) as stop:
        _read_run_coordinate(target, run_id)
    assert stop.value.code == "EXECUTION_COORDINATES" and stop.value.fix and stop.value.fix.startswith("проект перенесён:")
    assert str(source) in stop.value.fix and "scan" in stop.value.fix


def test_a_run_that_does_not_exist_keeps_the_plain_refusal(tmp_path: Path) -> None:
    with pytest.raises(HostStop) as stop:
        _read_run_coordinate(tmp_path, "0" * 32)
    assert stop.value.code == "EXECUTION_COORDINATES" and not (stop.value.fix or "").startswith("проект перенесён")


# --- B-6: CRLF in the package folder, said in words -------------------------------------------------------------

def _pack_copy(tmp_path: Path) -> Path:
    pack = tmp_path / "pack"
    for name in ("contracts", "schemas", "skills", "tools", "release"):
        shutil.copytree(ROOT / name, pack / name, ignore=shutil.ignore_patterns("__pycache__"))
    from tools.release_manifest import _canonical, build_release_manifest

    (pack / "release" / "manifest.json").write_bytes(_canonical(build_release_manifest(pack)) + b"\n")  # the copy is self-consistent
    return pack


def _to_crlf(path: Path) -> None:
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


def test_doctor_says_crlf_in_words_and_names_the_gitattributes_fix(tmp_path: Path) -> None:
    pack = _pack_copy(tmp_path)
    assert inspect_environment(pack)["status"] == "PASS"
    converted = [pack / "tools" / "doctor.py", pack / "skills" / next(p.name for p in (ROOT / "skills").iterdir() if p.is_dir()) / "SKILL.md"]
    for path in converted:
        _to_crlf(path)
    report = inspect_environment(pack)
    assert report["status"] == "NOT_RUNNABLE" and "invalid:release/manifest.json" in report["integrity"]["missing"]
    text = " ".join(report["messages"])
    assert "переносы строк" in text and "CRLF" in text and "* -text" in text and ".gitattributes" in text, text
    assert "tools/doctor.py" in text and "2 файл" in text
    assert report["crlf"]["count"] == 2 and "tools/doctor.py" in report["crlf"]["examples"]


def test_doctor_keeps_the_byte_check_for_a_real_change(tmp_path: Path) -> None:
    """Not a weakening: a changed byte that is not a line ending is still "does not match", with no CRLF explanation."""
    pack = _pack_copy(tmp_path)
    target = pack / "tools" / "doctor.py"
    target.write_bytes(target.read_bytes() + b"# changed\r\n")
    report = inspect_environment(pack)
    assert report["status"] == "NOT_RUNNABLE" and "invalid:release/manifest.json" in report["integrity"]["missing"]
    assert "CRLF" not in " ".join(report["messages"]) and "crlf" not in report
    assert "does not match runtime bytes" in " ".join(report["messages"])


def test_ready_pack_row_carries_the_crlf_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pack = _pack_copy(tmp_path)
    _to_crlf(pack / "tools" / "doctor.py")
    monkeypatch.setattr(ready, "PACK", pack)
    row = ready.check_pack()
    assert row["level"] == "STOP" and "* -text" in row["fix"] and "переносы строк" in row["message"], row


# --- V9b: a tools.api command (prepare) on a moved project ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["terminal", "open"])
def test_a_tools_api_command_on_a_moved_project_names_the_move_and_the_fix(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs, kind: str) -> None:
    """Before: ``ValueError: invalid run boundary`` with ``fix: null`` on every command (status and report said PROJECT_MOVED)."""
    from tools import api

    source, target, run_id = _moved(tmp_path, made_runs, kind)
    run_root = target / ".pilot-runs" / run_id
    capsys.readouterr()
    code = api.main(["prepare", "--run-root", str(run_root), "--stage", "tc-reviewer:canonical"])
    answer = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert code == 2 and answer["status"] == "error" and answer["code"] == "PROJECT_MOVED", answer
    assert str(source) in answer["message"] and str(target) in answer["message"], answer
    assert answer["fix"] and "scan" in answer["fix"] and "status" in answer["fix"], answer
    # the run of the home project still answers as before
    home_code = api.main(["prepare", "--run-root", str(source / ".pilot-runs" / run_id), "--stage", "tc-reviewer:canonical"])
    assert "PROJECT_MOVED" not in capsys.readouterr().out and home_code in (0, 1, 2)


# --- В21: the report of a moved project (the receipt of the run names the folder it was made in) ---

def _report(project: Path, run_id: str, capsys: pytest.CaptureFixture[str]) -> tuple[dict, str]:
    """``report`` at *project*: report.json and report.md."""
    code, answer = _call(["report", "--project", str(project), "--run", run_id], capsys)
    assert code == 0, answer
    root = project / ".pilot-runs" / run_id
    return json.loads((root / "report.json").read_text(encoding="utf-8")), (root / "report.md").read_text(encoding="utf-8")


def test_the_report_of_a_moved_project_keeps_the_numbers(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    home, _ = _report(source, run_id, capsys)
    moved, _ = _report(target, run_id, capsys)
    assert home["execution_stats"] and moved["execution_stats"] == home["execution_stats"], moved["execution_stats"]
    assert "moved_run" not in home


def test_the_report_of_a_moved_project_says_so_itself(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    report, text = _report(target, run_id, capsys)
    assert report["moved_run"] == {"changed": 0, "ran": True}
    assert "Запуск был в другой папке" in "\n".join(text.splitlines()[:8]) and str(tmp_path.name) not in text, text[:600]


def test_another_project_with_the_same_names_shows_no_result(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    path = target / "tests" / "test_generated.py"
    path.write_bytes(path.read_bytes() + b"\n")
    report, text = _report(target, run_id, capsys)
    assert report["moved_run"] == {"changed": 1, "ran": True} and report["execution_stats"] is None and report["counts"]["execution"] is None, report["counts"]
    assert not report["quarantine"] and not report["execution_source"]
    head = "\n".join(text.splitlines()[:8])
    assert "изменено 1) — его результат к ним не относится" in head and "упал" not in head and "не запускались" not in head, head


@pytest.fixture(scope="module")
def ingested(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """A pytest run taken by ``ingest``: its inventory holds the sources of the project (the made runs hold ``.skillsrc`` alone)."""
    project, run_root, _attempt_id = prepared_project(tmp_path_factory.mktemp("ingested"))
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert exec_commands.cmd_materialize(_args(project, run_root)) == 0
    _human_run(project, json.loads(out.getvalue()))
    with contextlib.redirect_stdout(io.StringIO()):
        exec_commands.cmd_ingest(_args(project, run_root))
    return project, run_root.name


@pytest.mark.parametrize("name, changed", [(None, 0), ("src/sample.py", 1)], ids=["as it was", "a source of the project changed"])
def test_the_files_of_the_inventory_are_held_against_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], ingested, name: str | None, changed: int) -> None:
    source, run_id = ingested
    target = tmp_path / "copy"
    shutil.copytree(source, target)
    if name:
        (target / name).write_bytes((target / name).read_bytes() + b"\n")
    report, _text = _report(target, run_id, capsys)
    assert report["moved_run"] == {"changed": changed, "ran": True} and bool(report["execution_stats"]) is (changed == 0), report["moved_run"]
    assert report["counts"]["execution"] == (None if changed else "PASS"), report["counts"]


@pytest.mark.parametrize("unread", [False, True], ids=["other files", "unread record"])
def test_report_and_status_tell_the_outcome_by_the_same_record_of_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], ingested, monkeypatch: pytest.MonkeyPatch, unread: bool) -> None:
    source, run_id = ingested
    target = tmp_path / "copy"
    shutil.copytree(source, target)
    if unread:
        [record] = (target / ".pilot-runs" / run_id / "receipts").glob("*.execution-receipt.json")
        record.write_bytes(b"{}")
    else:
        (target / "src/sample.py").write_bytes((target / "src/sample.py").read_bytes() + b"\n")
    told: list[tuple] = []
    monkeypatch.setattr(run_outcome, "ask", lambda facts, path: told.append((facts["moved_run"], bool(facts["run_record_unread"]))) or path)
    for verb in ("report", "status"):
        _call([verb, "--project", str(target), "--run", run_id], capsys)
    assert told == [({"changed": 0 if unread else 1, "ran": True}, unread)] * 2


def test_the_recorded_folder_is_never_touched(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs, monkeypatch: pytest.MonkeyPatch) -> None:
    source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    old = os.path.normcase(str(source))
    asked: list[str] = []

    def watched(real):
        def call(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and os.path.normcase(os.fspath(path)).startswith(old):
                asked.append(os.fspath(path))
            return real(path, *args, **kwargs)
        return call

    with monkeypatch.context() as patch:
        for module, name in ((os, "stat"), (os, "lstat"), (os, "open"), (os, "scandir"), (os, "listdir"), (os.path, "realpath"), (io, "open"), (builtins, "open")):
            patch.setattr(module, name, watched(getattr(module, name)))
        report, _text = _report(target, run_id, capsys)
    assert not asked and report["execution_stats"], asked[:5]


@pytest.mark.parametrize("root", [r"\\host\share\work\petclinic", "/home/dev/work/petclinic", r"D:\work\petclinic"], ids=["a share", "posix", "windows"])
def test_the_paths_of_a_recorded_folder_are_compared_as_words(root: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.execution_journal import _recorded_paths

    separator = "/" if root.startswith("/") else "\\"
    request = SimpleNamespace(executable=separator.join((root, "api", "mvnw.cmd")), cwd=separator.join((root, "api")))

    def touched(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"the disk was asked: {args[:1]}")

    with monkeypatch.context() as patch:
        for module, name in ((os, "stat"), (os, "lstat"), (os.path, "realpath"), (builtins, "open")):
            patch.setattr(module, name, touched)
        module, expected, executable, cwd = _recorded_paths(root, "api", "mvnw.cmd", request)
    assert executable == expected and cwd == module and str(module) == separator.join((root, "api"))


def test_status_of_a_moved_run_does_not_send_to_materialize(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = prepared_project(tmp_path)
    target = tmp_path / "copy"
    shutil.copytree(project, target)
    code, answer = _call(["status", "--project", str(target), "--run", run_root.name], capsys)
    assert code == 0 and answer["next"]["verb"] == "scan", answer.get("next")


def test_a_link_in_place_of_a_folder_of_the_run_is_not_read(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    outside = tmp_path / "outside"
    (target / "tests").rename(outside)
    junction(target / "tests", outside)  # the bytes are the same: only the link makes the file another one
    report, _text = _report(target, run_id, capsys)
    assert report["moved_run"] == {"changed": 1, "ran": True} and report["execution_stats"] is None, report["moved_run"]


@pytest.mark.parametrize("name", ["../outside.txt", "/outside.txt", "C:/outside.txt", "a\\..\\..\\outside.txt"], ids=["up", "root", "drive", "backslash"])
def test_a_name_that_leaves_the_project_is_not_read(tmp_path: Path, name: str) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (tmp_path / "outside.txt").write_bytes(b"x")
    assert not run_report._same_file(project, name, "sha256:" + hashlib.sha256(b"x").hexdigest())


def test_what_the_run_left_of_its_tests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    written = [{"path": name, "content_digest": "sha256:" + name, "materialization": how}
               for name, how in (("kept.py", "MATERIALIZED"), ("marked.py", "MATERIALIZED"), ("out.py", "MATERIALIZED"), ("never.py", "NOT_MATERIALIZED"))]
    closed = [{"path": "marked.py", "disposition": "QUARANTINED", "quarantined_digest": "sha256:q"}, {"path": "out.py", "disposition": "CLEANED"}]
    records = {"generated-delta": {"delta": {"files": written}}, "disposition-receipt": {"payload": {"files": closed}}}
    monkeypatch.setattr(run_report, "read_attempt_receipt", lambda root, attempt_id, kind, *args: {"record": records[kind]})
    assert run_report._tests_left(tmp_path, {"module": "api", "attempt_id": "a"}) == {"api/kept.py": "sha256:kept.py", "api/marked.py": "sha256:q", "api/out.py": None}


def test_a_file_the_run_took_out_differs_when_it_is_there(tmp_path: Path) -> None:
    assert run_report._same_file(tmp_path, "a.py", None)
    (tmp_path / "a.py").write_bytes(b"x")
    assert not run_report._same_file(tmp_path, "a.py", None)


def test_a_file_of_the_run_that_is_not_here_differs(tmp_path: Path) -> None:
    assert not run_report._same_file(tmp_path, "tests/test_generated.py", "sha256:" + "0" * 64)


def test_a_run_whose_files_cannot_be_read_back_shows_no_result(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs, monkeypatch: pytest.MonkeyPatch) -> None:
    def unreadable(*args: object) -> dict:
        raise ValueError("invalid receipt")

    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    monkeypatch.setattr(run_report, "_tests_left", unreadable)
    report, text = _report(target, run_id, capsys)
    head = "\n".join(text.splitlines()[:8])
    assert report["moved_run"] == {"changed": None, "ran": True} and report["execution_stats"] is None and "сверить нельзя" in head, head


def test_the_repair_of_a_run_is_not_told_of_other_files(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs, monkeypatch: pytest.MonkeyPatch) -> None:
    _source, target, run_id = _moved(tmp_path, made_runs, "terminal")
    (target / "tests" / "test_generated.py").write_bytes(b"")
    monkeypatch.setattr(run_report, "_repair_facts", lambda *args: {"asked": True})
    report, _text = _report(target, run_id, capsys)
    assert "repair" not in report, report["repair"]


def test_a_run_that_was_not_run_has_no_unread_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = prepared_project(tmp_path)
    with contextlib.redirect_stdout(io.StringIO()):
        assert exec_commands.cmd_materialize(_args(project, run_root)) == 0
    report, text = _report(project, run_root.name, capsys)
    assert "run_record_unread" not in report and "не читается" not in text, report.get("counts")


@pytest.mark.parametrize("facts, words", [
    ({"moved_run": {"changed": 1, "ran": True}}, "результат запуска из другой папки к этим файлам не относится"),
    ({"moved_run": {"changed": 1, "ran": False}}, "запуск не выполнен"),
    ({"run_record_unread": True}, "запуск был, но запись о нём не читается"),
], ids=["other files", "other files and no run", "unread record"])
def test_the_words_of_the_tests_where_no_result_is_shown(facts: dict, words: str) -> None:
    assert run_outcome.tests_said({"counts": {"automation": True}, "policy_profile": "local-pilot-v1", **facts})[0] == words


def test_the_system_maven_of_a_recorded_run_is_the_one_its_baseline_names() -> None:
    from tools.execution_journal import _recorded_paths

    launcher = r"C:\tools\maven\bin\mvn.cmd"
    request = SimpleNamespace(executable=launcher, cwd=r"D:\work\petclinic")
    _module, expected, executable, _cwd = _recorded_paths(r"D:\work\petclinic", ".", launcher, request)
    assert str(expected) == str(executable) == launcher


def test_an_unreadable_record_of_the_run_is_said(tmp_path: Path, capsys: pytest.CaptureFixture[str], made_runs, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state

    source, _target, run_id = _moved(tmp_path, made_runs, "terminal")
    real = pilot_state.read_attempt_receipt

    def broken(root, attempt_id, kind, *args):
        if kind == "execution-receipt":
            raise ValueError("invalid execution receipt")
        return real(root, attempt_id, kind, *args)

    monkeypatch.setattr(pilot_state, "read_attempt_receipt", broken)
    report, text = _report(source, run_id, capsys)
    head = "\n".join(text.splitlines()[:8])
    assert report["run_record_unread"] is True and "Запуск был, но запись о нём не читается" in head and "не получены" not in head and "не запускались" not in head, head


NOT_RUN_WORDS = ("автотесты не запускались", "ещё не запускались", "не запустились", "Автотестов в нём нет")


@pytest.mark.parametrize("cause", ["unread record", "other files"])
def test_a_report_that_hides_the_result_does_not_call_the_run_not_made(tmp_path: Path, capsys: pytest.CaptureFixture[str], ingested, monkeypatch: pytest.MonkeyPatch, cause: str) -> None:
    from tools import pilot_state

    project, run_id = ingested
    note = {"kind": "pair", "topic": "Тема", "doc": "отказ", "code": "создаёт", "why": "", "places": [], "ask": "", "text": ""}
    monkeypatch.setattr(run_report, "marker_notes", lambda _warnings, known=(): [{**note, "number": sorted(known)[0]}])  # a divergence read in the code: the runs of the tests name none
    if cause == "other files":
        shutil.copytree(project, tmp_path / "copy")
        project = tmp_path / "copy"
        (project / "src/sample.py").write_bytes((project / "src/sample.py").read_bytes() + b"\n")
    else:
        real = pilot_state.read_attempt_receipt

        def broken(root, attempt_id, kind, *args):
            if kind == "execution-receipt":
                raise ValueError("invalid execution receipt")
            return real(root, attempt_id, kind, *args)

        monkeypatch.setattr(pilot_state, "read_attempt_receipt", broken)
    _facts, text = _report(project, run_id, capsys)
    assert "Код расходится с документом" in text and "запуск тестов был, но его результат здесь не показан" in text, text[:1500]
    assert [words for words in NOT_RUN_WORDS if words in text] == []


def test_a_moved_run_that_was_never_run_keeps_its_line_of_not_run_yet() -> None:
    line = "Прогон ещё не закончен: автотесты написаны, ещё не запускались"
    facts = {"summary": {"tests_state": "pending"}, "data": {"result": {"state": "open", "line": line}}}
    assert f"{line}." in run_report._first_lines({"moved_run": {"changed": 1, "ran": False}, "page": {"facts": facts}})
