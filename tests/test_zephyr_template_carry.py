"""The template of the fields of Zephyr is no code of the project: the file ``projection.zephyr.template`` names and the one key of ``.skillsrc`` are set aside when the cases of an earlier run are
carried, the cases do not read them.  Any other difference of ``.skillsrc`` stays one of the code, and so does a key that names no file the export reads as a template."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_project import python_project, write
from tests.helpers_run import scan_nested
from tools import carry, model_inputs, run_journal
from tools.pilot_state import derive_state

TEMPLATE = "zephyr/stubs.csv"
OLD = {"version": "1", "modules": [{"id": "app", "limits": {"generator_context": "own"}}]}
WITH = {**OLD, "projection": {"zephyr": {"template": TEMPLATE}}}


def _bytes(document: dict[str, Any]) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _differences(project: Path, monkeypatch: pytest.MonkeyPatch, now: bytes | dict[str, Any], before: bytes | dict[str, Any], *, files: tuple[str, ...] = (TEMPLATE,), changed: str | None = None,
                 template: str | None = "Name,АС\nзаглушка,АС-1\n", frozen: bool | None = True) -> list[str]:
    """``code_differences`` of a run whose ``.skillsrc`` is *now* against a source whose ``.skillsrc`` was *before*; the project files in *files* differ by their bytes.  *changed*: the
    differing file named too; *frozen*: whether the file of the project is the one the run froze."""
    now, before = (item if isinstance(item, bytes) else _bytes(item) for item in (now, before))
    (project / ".skillsrc").write_bytes(now)
    if template is not None:
        (project / TEMPLATE).parent.mkdir(exist_ok=True)
        (project / TEMPLATE).write_text(template, encoding="utf-8")
    rows = [{"input": ".skillsrc", "given": _digest(now), "source": _digest(before)}] if now != before else []
    mine = {".skillsrc": ["new"], **{name: ["new"] for name in files}} if now != before else {name: ["new"] for name in files}
    theirs = {".skillsrc": ["old"]} if now != before else {}
    monkeypatch.setattr(model_inputs, "input_differences", lambda *_args: rows)
    monkeypatch.setattr(carry, "task_documents", lambda *_args: set())
    monkeypatch.setattr(carry, "section_documents", lambda *_args: set())
    monkeypatch.setattr(carry, "_frozen_files", lambda _project, root, _state, _attempt, live: theirs if root == "theirs" else mine)
    monkeypatch.setattr(run_journal, "frozen_skillsrc_matches", lambda *_args: frozen)
    return carry.code_differences(project, "mine", {}, {}, {"run_id": "earlier", "root": "theirs", "state": {}, "attempt": {}})


def test_a_template_set_after_the_earlier_run_is_no_difference_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _differences(tmp_path, monkeypatch, WITH, OLD) == []


def test_another_key_of_the_settings_that_differs_stays_a_difference_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = {**WITH, "modules": [{"id": "app", "limits": {"generator_context": "full"}}]}
    assert _differences(tmp_path, monkeypatch, other, OLD) == [".skillsrc"]  # the template file is set aside, the settings are not


def test_the_name_of_the_case_in_the_projection_stays_a_difference_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = {**OLD, "projection": {"zephyr": {"name": "Имя"}}}
    now = {**OLD, "projection": {"zephyr": {"name": "Иначе", "template": TEMPLATE}}}
    assert _differences(tmp_path, monkeypatch, now, before) == [".skillsrc"]


def test_a_template_that_changed_under_the_same_settings_is_no_difference_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _differences(tmp_path, monkeypatch, WITH, WITH) == []


def test_a_key_that_names_a_file_the_export_cannot_read_is_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code = {**OLD, "projection": {"zephyr": {"template": "src/app.py"}}}
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")
    assert _differences(tmp_path, monkeypatch, code, OLD, files=("src/app.py",), template=None) == [".skillsrc", "src/app.py"]


def test_a_key_that_names_a_file_outside_the_project_is_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = {**OLD, "projection": {"zephyr": {"template": "../stubs.csv"}}}
    assert _differences(tmp_path, monkeypatch, out, OLD, files=("lib/util.py",), template=None) == [".skillsrc", "lib/util.py"]


@pytest.mark.parametrize("save", [lambda text: text.replace("\n", "\r\n"), lambda text: text.rstrip("\n"), lambda text: json.dumps(json.loads(text), ensure_ascii=False, indent=4) + "\n",
                                  lambda text: "\ufeff" + text.replace("\n", "\r\n")],
                         ids=["the line ends of Windows", "no closing line break", "indent 4", "Notepad with its sign"])
def test_settings_an_editor_saved_differ_by_the_template_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: Callable[[str], str]) -> None:
    before, now = (save(_bytes(item).decode("utf-8")).encode("utf-8") for item in (OLD, WITH))
    assert _differences(tmp_path, monkeypatch, now, before) == []
    assert _differences(tmp_path, monkeypatch, save(_bytes({**WITH, "language": "xx"}).decode("utf-8")).encode("utf-8"), before) == [".skillsrc"]


def test_settings_formatted_by_hand_are_not_proved_to_differ_by_the_key_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    by_hand = json.dumps(OLD, ensure_ascii=False).encode("utf-8")  # one line: nothing of the earlier file's bytes is known but its digest
    assert _differences(tmp_path, monkeypatch, WITH, by_hand) == [".skillsrc"]


def test_the_settings_of_the_project_that_are_not_the_ones_the_run_froze_name_no_template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _differences(tmp_path, monkeypatch, WITH, OLD, frozen=False) == [".skillsrc", TEMPLATE]
    assert _differences(tmp_path, monkeypatch, WITH, OLD, frozen=None) == [".skillsrc", TEMPLATE]


def test_a_source_that_named_another_template_is_not_proved_to_differ_by_the_key_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = {**OLD, "projection": {"zephyr": {"template": "zephyr/old.csv"}}}
    assert _differences(tmp_path, monkeypatch, WITH, before) == [".skillsrc"]  # the new template is set aside; what the source's settings said is only a digest


def _two_scans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any) -> list[str]:
    """Two scans of one project (the ``.skillsrc`` the package wrote at the first), *settings* applied to it and a template written between them: what keeps the second from the code of the first."""
    project = python_project(tmp_path, runtime=False)
    code, first = scan_nested(project, monkeypatch)
    assert code == 0, first
    document = json.loads((project / ".skillsrc").read_bytes())
    settings(document)
    (project / ".skillsrc").write_bytes(_bytes(document))
    write(project, TEMPLATE, "Name,АС\nзаглушка,АС-1\n")
    code, second = scan_nested(project, monkeypatch, new_run=True)
    assert code == 0, second
    source_root, run_root = Path(first["run_root"]), Path(second["run_root"])
    source_state, state = derive_state(source_root), derive_state(run_root)
    source = {"run_id": source_root.name, "root": source_root, "state": source_state, "attempt": source_state["attempts"][-1]}
    return carry.code_differences(project, run_root, state, state["attempts"][-1], source)


def test_two_scans_of_a_project_whose_template_was_set_between_them_differ_by_no_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _two_scans(tmp_path, monkeypatch, lambda document: document.update(projection={"zephyr": {"template": TEMPLATE}})) == []


def test_two_scans_of_a_project_whose_settings_changed_beside_the_template_differ_by_the_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def both(document: dict[str, Any]) -> None:
        document.update(projection={"zephyr": {"template": TEMPLATE}})
        document["project"]["name"] = "other"

    assert _two_scans(tmp_path, monkeypatch, both) == [".skillsrc"]
