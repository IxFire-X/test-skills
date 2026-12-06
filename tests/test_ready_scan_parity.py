"""``ready`` stops where ``scan`` stops: the checks scan makes before it creates a run are one function, ``ready`` calls it."""
from __future__ import annotations

from pathlib import Path

from tests.helpers_project import csv_project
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
