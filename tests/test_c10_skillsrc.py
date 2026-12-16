"""c10, step 2 (review of the whole stack): a value like a password in ``.skillsrc`` stops the plan with a reason of its own — ``ready`` and ``scan`` say it once, the run folder is not made —,
and the delivered texts promise nothing ``ready`` no longer prints.

Each test is red on the tip of the stack."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_project import csv_project
from tests.test_scan_plan_table import _scan, _stops, agree
from tools import fixes, ready, run_scan

CODE = "SKILLSRC_NOT_IN_INVENTORY"
DOC = "docs/req.md"
VALUE = "Zq9xK2mWp1"  # the value the tester wrote: it is never said back
FORMS: dict[str, Callable[[dict[str, Any]], None]] = {
    "project.name": lambda document: document["project"].update(name=f"password = {VALUE}"),
    "name_template": lambda document: document.update(projection={"zephyr": {"name_template": f"{{название}} password={VALUE}"}}),
}
ROOT = Path(__file__).resolve().parent.parent


def _project_with_password(tmp_path: Path, form: str) -> tuple[Path, int]:
    """A project whose ``.skillsrc`` holds the value in *form*, written on lines of its own; the number of the line that holds it."""
    project = csv_project(tmp_path)
    path = project / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    FORMS[form](document)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return project, next(number for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1) if VALUE in line)


@pytest.mark.parametrize("form", list(FORMS))
def test_a_password_in_skillsrc_is_the_same_stop_of_ready_and_scan_and_leaves_no_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project, _line = _project_with_password(tmp_path, form)
    agree(project, monkeypatch, CODE, docs=[DOC])


@pytest.mark.parametrize("form", list(FORMS))
def test_the_stop_names_the_file_the_line_and_the_reason_and_never_the_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project, line = _project_with_password(tmp_path, form)
    report = ready.check(project, [DOC], "cases-only-v1", None, None, None, None)
    _code, refusal = _scan(project, monkeypatch, docs=[DOC])
    first = _stops(report)[0]
    assert f"в .skillsrc, строка {line}, значение похоже на пароль: файл не войдёт в прогон" in first["message"], first["message"]
    assert first["fix"] == "уберите его или впишите имя переменной окружения и повторите команду", first["fix"]
    assert VALUE not in json.dumps([report, refusal], ensure_ascii=False)


def test_a_rule_of_the_inventory_other_than_the_password_is_said_in_its_words(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    inventory = {"files": [{"project_path": "pyproject.toml"}], "exclusions": [{"project_path": ".skillsrc", "reason_code": "SECRET_SUSPECTED", "scanner_rule_id": "secret-filename-v1"}]}
    stop = run_scan.skillsrc_left_out(project, inventory)
    assert stop is not None and stop.code == CODE and ".skillsrc исключён правилом secret-filename-v1: файл не войдёт в прогон" in str(stop), stop


def test_a_skillsrc_the_inventory_holds_is_no_stop(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    assert run_scan.skillsrc_left_out(project, {"files": [{"project_path": ".skillsrc"}], "exclusions": []}) is None


def test_no_skillsrc_on_disk_is_no_stop(tmp_path: Path) -> None:
    project = csv_project(tmp_path)
    (project / ".skillsrc").unlink()
    assert run_scan.skillsrc_left_out(project, {"files": [], "exclusions": []}) is None


def test_the_code_has_its_fix_and_asks_the_person() -> None:
    assert fixes.FIXES[CODE] and fixes.FAMILY[CODE] == "ASK_HUMAN" and fixes.HUMAN[CODE]


@pytest.mark.parametrize("path, promise", [
    ("HOW-TO-USE.md", "готовую команду `scan` с `--target` `ready` печатает сам"),
    ("skills/orchestrate/references/scan.md", "`ready` prints a ready `scan` command"),
    ("skills/orchestrate/SKILL.md", "`review:isolation` in `ready` hints whether the CLI has a subagent"),
])
def test_the_texts_promise_nothing_ready_no_longer_prints(path: str, promise: str) -> None:
    assert promise not in (ROOT / path).read_text(encoding="utf-8")
