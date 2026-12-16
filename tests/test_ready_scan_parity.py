"""What of the pairs ``ready`` / ``scan`` the table of the plan (``test_scan_plan_table``) does not hold: how ``ready`` takes the verdicts of the plan — an error of a stage that has a code of its own
keeps it, a document that changes under the check is the stop of the inventory, the command of the review carries the request."""
from __future__ import annotations

from pathlib import Path

from tests.helpers_project import csv_project
from tools import ready, scan_plan


def _stops(report: dict) -> list[dict]:
    return [row for row in report["checks"] if row["level"] == "STOP" and row["id"] != "pack"]  # the pack row is the manifest of the delivery, rebuilt by its own commit


def _check(project: Path, docs: list[str], **kwargs: str) -> dict:
    return ready.check(project, docs, "cases-only-v1", **kwargs)


def _the_stop(report: dict, code: str) -> None:
    [row] = _stops(report)
    assert report["status"] == "BLOCKED" and code in row["message"] and row["fix"], row


def test_a_document_that_changes_under_the_check_is_the_inventory_stop_of_scan(tmp_path: Path, monkeypatch) -> None:
    project = csv_project(tmp_path)
    preflight_of = scan_plan.preflight_verdicts

    def then_the_document_changes(*args, **kwargs):  # after the request was read, before the inventory is built
        result = preflight_of(*args, **kwargs)
        (project / "docs" / "req.md").write_text("# Сумма\n\nthe bytes of another moment\n", encoding="utf-8")
        return result

    monkeypatch.setattr(scan_plan, "preflight_verdicts", then_the_document_changes)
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


def test_a_coded_error_of_the_check_keeps_its_code_and_fix(tmp_path: Path, monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise ValueError("SOME_CODE: the text; fix: the fix of the code")

    monkeypatch.setattr(scan_plan, "check_context", refuse)
    [row] = _stops(_check(csv_project(tmp_path), ["docs/req.md"]))
    assert row["message"] == "SOME_CODE: the text" and row["fix"] == "the fix of the code"
