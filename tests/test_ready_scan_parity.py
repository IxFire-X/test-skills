"""``ready`` stops where ``scan`` stops: the checks scan makes before it creates a run are one function, ``ready`` calls it."""
from __future__ import annotations

import json
from pathlib import Path

from tests.helpers_project import csv_project, csv_row
from tools import ready


def _stops(report: dict) -> list[dict]:
    return [row for row in report["checks"] if row["level"] == "STOP" and row["id"] != "pack"]  # the pack row is the manifest of the delivery, rebuilt by its own commit


def _check(project: Path, docs: list[str], **kwargs: str) -> dict:
    return ready.check(project, docs, "cases-only-v1", **kwargs)


def test_a_zephyr_csv_named_as_a_document_is_a_stop(tmp_path: Path) -> None:
    report = _check(csv_project(tmp_path), ["cases/zephyr.csv"])
    [row] = _stops(report)
    assert report["status"] == "BLOCKED" and "DOCS_ZEPHYR_CSV" in row["message"] and row["fix"]


def test_a_file_and_its_own_section_are_a_stop(tmp_path: Path) -> None:
    report = _check(csv_project(tmp_path), ["docs/req.md", "docs/req.md#Сумма"])
    [row] = _stops(report)
    assert report["status"] == "BLOCKED" and "TASK_DOC_SECTION_CONFLICT" in row["message"] and row["fix"]


def test_any_stop_of_the_context_preview_is_a_stop(tmp_path: Path, monkeypatch) -> None:
    from tools.run_scan import HostStop

    def refuse(*_args, **_kwargs):
        raise HostStop("SOME_NEW_CODE", "the preview stops", fix="the fix of scan")

    monkeypatch.setattr("tools.run_scan.context_preview", refuse)
    report = _check(csv_project(tmp_path), ["docs/req.md"])
    [row] = _stops(report)
    assert "SOME_NEW_CODE" in row["message"] and row["fix"] == "the fix of scan"


def _with_samples(project: Path, name: str, text: str | None = None) -> None:
    manifest = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    (project / ".skillsrc").write_text(json.dumps({**manifest, "style": {"samples": name}}), encoding="utf-8")
    if text is not None:
        (project / name).write_text(text, encoding="utf-8")


def _the_stop(report: dict, code: str) -> None:
    [row] = _stops(report)
    assert report["status"] == "BLOCKED" and code in row["message"] and row["fix"], row


def test_style_samples_that_do_not_exist_are_a_stop(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _with_samples(project, "cases/missing.csv")
    _the_stop(_check(project, ["docs/req.md"]), "SNAPSHOT_DOCS")


def test_style_samples_that_are_no_csv_are_a_stop(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _with_samples(project, "docs/req.md")
    _the_stop(_check(project, ["docs/req.md"]), "ZEPHYR_CSV_NOT_CSV")


def test_style_samples_with_a_secret_are_a_stop(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _with_samples(project, "cases/style.csv", csv_row(data="token ghp_" + "a1B2c3D4" * 5))
    _the_stop(_check(project, ["docs/req.md"]), "IMPORT_CSV_SECRET")


def test_a_reference_that_does_not_exist_is_a_stop(tmp_path: Path, capsys) -> None:
    code = ready.main(["--project", str(csv_project(tmp_path)), "--docs", "docs/req.md", "--profile", "cases-only-v1", "--reference", "cases/missing.csv"])
    report = json.loads(capsys.readouterr().out.splitlines()[0])
    assert code == 2
    _the_stop(report, "SNAPSHOT_DOCS")


def test_a_document_that_changes_under_the_check_is_the_inventory_stop_of_scan(tmp_path: Path, monkeypatch) -> None:
    project = csv_project(tmp_path)
    inventory_of = ready.check_scan

    def then_the_document_changes(*args, **kwargs):
        result = inventory_of(*args, **kwargs)
        (project / "docs" / "req.md").write_text("# Сумма\n\nthe bytes of another moment\n", encoding="utf-8")
        return result

    monkeypatch.setattr(ready, "check_scan", then_the_document_changes)
    from tools.fixes import fix_for

    report = _check(project, ["docs/req.md"])
    _the_stop(report, "INVENTORY_INVALID")
    assert _stops(report)[0]["fix"] == fix_for("INVENTORY_INVALID") and "ValueError" not in _stops(report)[0]["message"]


def test_the_self_review_command_carries_the_reference(tmp_path: Path) -> None:
    report = _check(csv_project(tmp_path), ["docs/req.md"], reference="cases/zephyr.csv")
    row = next(row for row in report["checks"] if row["id"] == "review:isolation")
    assert '--reference "cases/zephyr.csv"' in row["details"]["self_review_scan"]


def test_a_reference_no_shell_takes_as_it_is_is_a_stop_of_the_command(tmp_path: Path) -> None:
    report = _check(csv_project(tmp_path), ["docs/req.md"], reference="cases/a`b.csv")
    assert [row["id"] for row in _stops(report)] == ["command"]


def test_ready_writes_nothing_into_the_project(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _with_samples(project, "cases/missing.csv")

    def tree() -> dict[str, bytes]:
        return {path.relative_to(project).as_posix(): path.read_bytes() for path in sorted(project.rglob("*")) if path.is_file()}

    before = tree()
    _check(project, ["docs/req.md"], cases="cases/zephyr.csv", reference="cases/zephyr.csv")
    assert tree() == before and not (project / ".pilot-runs").exists()


def test_a_document_that_is_not_utf8_has_one_stop_row_and_no_inventory_row(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    (project / "docs" / "w.md").write_bytes("# Сумма\n\nСлучай\n".encode("cp1251"))
    report = _check(project, ["docs/w.md"])
    assert [row["id"] for row in _stops(report)] == ["docs:docs/w.md"]


def test_a_coded_error_of_the_check_keeps_its_code_and_fix(tmp_path: Path, monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise ValueError("SOME_CODE: the text; fix: the fix of the code")

    monkeypatch.setattr(ready, "check_context", refuse)
    [row] = _stops(_check(csv_project(tmp_path), ["docs/req.md"]))
    assert row["message"] == "SOME_CODE: the text" and row["fix"] == "the fix of the code"


def test_the_preflight_row_names_the_code_once(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    _with_samples(project, "cases/style.csv", csv_row(data="token ghp_" + "a1B2c3D4" * 5))
    [row] = _stops(_check(project, ["docs/req.md"]))
    assert row["message"].count("IMPORT_CSV_SECRET") == 1
