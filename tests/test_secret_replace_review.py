"""What the review of security found in the replacement of a password in a cell of a CSV of cases (`Security/security-review-test-skills-bd7419b4.md`):
a signature of a token in a ``{…}`` is no parameter of Zephyr (1); the requirement file quotes no raw line of the CSV (2); the step of the requirements reads the
bytes the run pins, not the file as it is now (3)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import csv_project, csv_row
from tests.helpers_run import csv_scan
from tests.test_secret_replace import V, _holders

TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0"  # invented: the shape of a token of GitHub
IN_BRACES = f"заголовок {{{TOKEN}}}"


def _said(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def test_a_scan_refuses_a_csv_with_a_signature_of_a_token_in_braces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=IN_BRACES)), monkeypatch)
    assert code != 0 and "IMPORT_CSV_SECRET" in _said(scan) and TOKEN not in _said(scan), scan
    assert _holders(tmp_path / "project" / ".pilot-runs", TOKEN) == []


def test_a_scan_with_documents_refuses_it_too_the_model_reads_no_raw_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=IN_BRACES)), monkeypatch, docs=["docs/req.md"])
    assert code != 0 and "IMPORT_CSV_SECRET" in _said(scan), scan
    assert _holders(tmp_path / "project" / ".pilot-runs", TOKEN) == []


def test_the_style_samples_and_the_reference_with_it_are_refused_and_reach_no_file_of_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_first_run import _python_project
    from tests.test_scan_guard import _scan
    from tests.test_style_samples import SAMPLES_PATH, _with_style

    project = _python_project(tmp_path, runtime=False)
    _with_style(project)
    (project / SAMPLES_PATH).write_bytes(csv_row(data=IN_BRACES).encode("utf-8"))
    code, scan = _scan(project, monkeypatch)
    assert code != 0 and TOKEN not in _said(scan), scan
    (project / SAMPLES_PATH).unlink()
    (project / "services/api/docs/reference.csv").write_bytes(csv_row(data=IN_BRACES).encode("utf-8"))
    code, scan = _scan(project, monkeypatch, reference="services/api/docs/reference.csv")
    assert code != 0 and TOKEN not in _said(scan), scan
    assert _holders(project / ".pilot-runs", TOKEN) == []


def _documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    from tools.pilot_state import derive_state
    from tools.requirement_lines import receipt_documents

    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=f"password: {V}")), monkeypatch, docs=["docs/req.md"])
    assert code == 0, scan
    root = Path(scan["run_root"])
    state = derive_state(root)
    return receipt_documents(root, state["attempts"][-1]["attempt_id"], state)


def test_a_mark_that_cites_a_line_of_the_csv_quotes_no_line_of_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.requirement_lines import requirement_source

    documents = _documents(tmp_path, monkeypatch)
    source = requirement_source({"provenance": ["cases/zephyr.csv:2"]}, documents, csv="cases/zephyr.csv")
    assert V.encode() not in documents["cases/zephyr.csv"] and V not in json.dumps(source, ensure_ascii=False)
    assert source["text"] is None and source["missing"] == "csv_line"  # v0.10: only the cells the package reads are quoted, never a line of the file


def _requirement_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: str) -> tuple[Path, Path]:
    code, scan = csv_scan(csv_project(tmp_path, csv_row(data=data)), monkeypatch, docs=["docs/req.md"])
    assert code == 0, scan
    return tmp_path / "project", Path(scan["run_root"])


def _prepare(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    from tools import api

    capsys.readouterr()
    code = api.main(["prepare", "--run-root", str(root), "--stage", "context-marker:requirements"])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("data", [f"password: {V}", "—"])
def test_a_csv_changed_after_the_scan_is_refused_at_the_request_of_the_requirements_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], data: str) -> None:
    project, root = _requirement_files(tmp_path, monkeypatch, data)
    (project / "cases" / "zephyr.csv").write_bytes(csv_row(data=f"password: {V}9").encode("utf-8"))
    code, said = _prepare(root, capsys)
    assert code != 0 and "IMPORT_CSV_CHANGED" in said and _holders(root, V + "9") == [] and not (root / "doc-sections").exists()  # no view of the new bytes


def test_a_csv_the_inventory_left_out_is_never_a_file_of_the_step_even_with_no_value_to_hide(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.step_size import journal_files

    project, root = _requirement_files(tmp_path, monkeypatch, "password: {user_password}")  # a parameter of Zephyr: no value, and the rule of the file still leaves the CSV out
    assert _prepare(root, capsys)[0] == 0
    files = journal_files(project, root.name, "context-marker:requirements", None)
    assert not any(path.suffix == ".csv" for path in files) and [path.parent.name for path in files if path.parent.name == "doc-sections"] == ["doc-sections"]


def test_a_listing_of_the_files_of_the_step_writes_no_view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.step_size import journal_files

    project, root = _requirement_files(tmp_path, monkeypatch, f"password: {V}")
    journal_files(project, root.name, "context-marker:requirements", None)
    assert not (root / "doc-sections").exists()  # a measurement writes no view: the request does, once, from the bytes the run binds


def test_the_report_of_a_run_reads_the_view_the_request_made_whatever_the_csv_is_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.step_size import stage_inputs

    project, root = _requirement_files(tmp_path, monkeypatch, f"password: {V}")
    assert _prepare(root, capsys)[0] == 0
    [view] = list((root / "doc-sections").iterdir())
    kept = view.read_bytes()
    (project / "cases" / "zephyr.csv").unlink()
    found = stage_inputs(root, "context-marker:requirements", write_views=False)
    assert view in [Path(row["path"]) for row in found["files"]] and view.read_bytes() == kept
    assert [path.name for path in (root / "doc-sections").iterdir()] == [view.name]


AWS = "AKIA" + "ABCDEFGHIJKLMNO1"  # invented: the shape of a key of AWS, with a «1» in it


def _two_rows(first: str, second: str) -> str:
    from tests.helpers_project import HEADER, ROW

    return HEADER + chr(13) + chr(10) + "".join(ROW.format(objective="Проверить", step="Шаг", data=data, expected="Готово") for data in (first, second))


def _refused_on_every_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, secret: str, rule: str) -> None:
    """``--cases``, ``style.samples`` and ``--reference`` all take the one check: the CSV is refused at the scan, by the rule, and the secret reaches no file."""
    from tests.test_first_run import _python_project
    from tests.test_scan_guard import _scan
    from tests.test_style_samples import SAMPLES_PATH, _with_style

    code, scan = csv_scan(csv_project(tmp_path / "cases", text), monkeypatch)
    assert code != 0 and rule in _said(scan) and secret not in _said(scan), scan
    project = _python_project(tmp_path / "other", runtime=False)
    _with_style(project)
    (project / SAMPLES_PATH).write_bytes(text.encode("utf-8"))
    code, scan = _scan(project, monkeypatch)
    assert code != 0 and rule in _said(scan) and secret not in _said(scan), scan
    (project / SAMPLES_PATH).unlink()
    (project / "services/api/docs/reference.csv").write_bytes(text.encode("utf-8"))
    code, scan = _scan(project, monkeypatch, reference="services/api/docs/reference.csv")
    assert code != 0 and rule in _said(scan) and secret not in _said(scan), scan
    assert _holders(tmp_path / "cases" / "project" / ".pilot-runs", secret) == [] and _holders(project / ".pilot-runs", secret) == []  # the files of the user stay as they are


def test_a_short_value_hidden_in_one_cell_does_not_hide_a_key_of_aws_in_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _refused_on_every_path(tmp_path, monkeypatch, _two_rows("pwd: 1", f"ключ {AWS}"), AWS, "aws-key-v1")


def test_an_address_with_a_login_and_a_password_under_a_key_is_refused_at_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _refused_on_every_path(tmp_path, monkeypatch, csv_row(data="password: https://u:Secr3t9@stand.local"), "Secr3t9", "url-credentials-v1")


@pytest.mark.parametrize("data", [f"password: {V}", f"логин anna пароль: {V}", '{"password": "Ab1!x"}'])
def test_what_the_scan_took_the_run_does_not_refuse_by_the_rule_of_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], data: str) -> None:
    project, root = _requirement_files(tmp_path, monkeypatch, data)  # scan took it (a docs run: the step reads the view)
    code, said = _prepare(root, capsys)
    assert code == 0 and "IMPORT_CSV_SECRET" not in said, said
