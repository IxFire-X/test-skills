"""v0.11: a document taken by section (``--docs file#Section``) — an edit inside the named sections carries the cases of the requirements it did not touch, an edit
anywhere else writes everything anew."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

from tests import test_profile_flows as flows
from tests.helpers_project import python_project, write
from tests.helpers_run import DOCS, scan_nested
from tests.test_carry_flow import _accepted_by_review, _by_code, _lines, _plan_from, _repeat, _stages, _written_by_model
from tests.test_pack_profile import copy_profile
from tools import carry, run_status
from tools.pilot_state import derive_state, read_attempt_receipt

TEXT = ("# Описание\n\nОбщее условие.\n\n## Функции\n\nПользователь видит список.\n\n### Поиск\n\nПоиск по имени.\n\n"
        "## Отчёты\n\nОтчёт строится раз в день.\n")


def _verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, second: str, *, sections: tuple[str, ...] = ("Функции",),
             then: tuple[str, ...] | None = None, marks: Callable[[Path], dict[str, str]] | None = None) -> str | None:
    """The code of why the code of a repeat keeps the cases of the first run out — None: it lets them go on."""
    project = python_project(tmp_path, runtime=False)
    roots: list[Path] = []
    for text, names in ((TEXT, sections), (second, then or sections)):
        write(project, DOCS, text)
        code, scanned = scan_nested(project, monkeypatch, docs=[f"{DOCS}#{name}" for name in names], new_run=bool(roots))
        assert code == 0, scanned
        roots.append(Path(scanned["run_root"]))
    if marks:  # after the scans: ``scan_nested`` takes every patch back
        monkeypatch.setattr(carry, "_outside_marks", marks)
    states = [derive_state(root) for root in roots]
    source = {"run_id": roots[0].name, "root": roots[0], "state": states[0], "attempt": states[0]["attempts"][-1]}
    refused = carry.code_refusal(project, roots[1], states[1], states[1]["attempts"][-1], source)
    return refused.code if refused else None


def _edited(old: str, new: str) -> str:
    assert TEXT.count(old) == 1, old
    return TEXT.replace(old, new)


INSIDE = ("видит список.", "видит список и пустое состояние.")
NESTED = ("Поиск по имени.", "Поиск по имени и номеру.")
OTHER_SECTION = ("раз в день.", "раз в неделю.")
INTRO = ("Общее условие.", "Общее условие изменено.")


@pytest.mark.parametrize("edit", [INSIDE, NESTED], ids=["its own text", "a subsection of it"])
def test_an_edit_inside_the_section_is_no_change_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: tuple[str, str]) -> None:
    assert _verdict(tmp_path, monkeypatch, _edited(*edit)) is None


@pytest.mark.parametrize("edit", [OTHER_SECTION, INTRO, ("Общее условие.", "Общее  условие.")], ids=["another section", "the intro", "one blank"])
def test_an_edit_outside_the_section_keeps_the_cases_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: tuple[str, str]) -> None:
    assert _verdict(tmp_path, monkeypatch, _edited(*edit)) == "SECTION_DOC_EDITED"


def test_a_second_heading_of_the_title_keeps_the_cases_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    second = _edited("Поиск по имени.", "Поиск по имени.\n\n### Функции\n\nДругое.")  # inside the section: the lines outside are the same
    assert _verdict(tmp_path, monkeypatch, second) == "SECTION_DOC_EDITED"


@pytest.mark.parametrize("edit, code", [(INSIDE, None), (OTHER_SECTION, None), (INTRO, "SECTION_DOC_EDITED")], ids=["the first", "the second", "outside both"])
def test_two_sections_of_one_file_are_both_inside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: tuple[str, str], code: str | None) -> None:
    assert _verdict(tmp_path, monkeypatch, _edited(*edit), sections=("Функции", "Отчёты")) == code


@pytest.mark.parametrize("edit, code", [(NESTED, None), (INSIDE, "SECTION_DOC_EDITED")], ids=["in the subsection", "in the chapter around it"])
def test_a_subsection_alone_leaves_its_chapter_outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: tuple[str, str], code: str | None) -> None:
    assert _verdict(tmp_path, monkeypatch, _edited(*edit), sections=("Поиск",)) == code


@pytest.mark.parametrize("edit, code", [(NESTED, None), (INSIDE, None), (OTHER_SECTION, "SECTION_DOC_EDITED")], ids=["inner", "outer", "outside both"])
def test_a_section_named_with_its_subsection_is_one_piece(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: tuple[str, str], code: str | None) -> None:
    assert _verdict(tmp_path, monkeypatch, _edited(*edit), sections=("Функции", "Поиск")) == code


def test_a_repeat_that_names_other_sections_carries_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _verdict(tmp_path, monkeypatch, _edited(*INSIDE), then=("Функции", "Поиск")) == "SECTION_DOC_EDITED"  # the lines outside are the same: the names differ


@pytest.mark.parametrize("empty", [(2,), (1, 2)], ids=["the source", "both runs"])
def test_a_run_that_recorded_nothing_of_the_outside_carries_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, empty: tuple[int, ...]) -> None:
    read, seen = carry._outside_marks, []

    def marks(root: Path) -> dict[str, str]:
        seen.append(root)  # this run is asked first, the source second
        return {} if len(seen) in empty else read(root)

    assert _verdict(tmp_path, monkeypatch, _edited(*INSIDE), marks=marks) == "SECTION_DOC_EDITED" and len(seen) == 2


@pytest.mark.parametrize("code, said", [("SECTION_DOC_EDITED", ["почему"]), ("DOC_EDITED_LATER", []), (None, [])])
def test_scan_says_of_a_run_without_sections_only_a_refusal(tmp_path: Path, code: str | None, said: list[str]) -> None:
    reuse = {"cases": {"code": code, "reason": "почему"}} if code else {}
    assert run_status._section_reuse_warnings(tmp_path, ["docs/a.md"], reuse) == said


# ---- by the commands of a delivery: scan with a section → the accepted set → one requirement of it edited → the repeat ---------------------

SPEC = "docs/requirements.md#Функции"
BEYOND = "\n# Прочее\n\nПояснение вне раздела.\n"


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("section1") / "pack", "cases-only")


def test_a_repeat_after_one_requirement_of_the_section_was_edited_writes_that_one_anew(pack: Path, tmp_path: Path) -> None:
    source = flows._front(pack, tmp_path, "cases-only-v1", requirements=3, heading="# Функции", tail=BEYOND, spec=SPEC)
    flows._cases_to_effective(pack, source)
    said: list[dict] = []
    root, attempt_id = _repeat(pack, source, _lines(2), title="Функции", tail=BEYOND, spec=SPEC, said=said)
    assert any(text.startswith("Правка внутри названных разделов переносу не мешает") for text in said[0]["warnings"]), said[0]["warnings"]
    code, planned = _plan_from(pack, root, source)
    assert code == 0 and planned["result"]["carry"]["carried"] is True, planned
    assert "Кейсов переносится: 2 из 3; требований пишется заново: 1. Не идут — изменено или удалено требование кейса: 1." in planned["result"]["notes"], planned["result"]["notes"]
    stages = _stages(root, attempt_id)
    _written_by_model(pack, root, attempt_id, stages["B1"], 2)
    _by_code(pack, root, source, stages["B3"])
    _accepted_by_review(pack, root, attempt_id)
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert carried["affected"] == ["SREQ-0002"] and [row["namespace"] for row in carried["batches"]] == ["B1", "B3"]
    _repeat(pack, source, _lines(2), title="Функции", tail=BEYOND.replace("вне", "за пределами"), spec=SPEC, said=said)  # the text outside the section says another thing
    assert any("вне названных разделов файл не менялся" in text for text in said[1]["warnings"]), said[1]["warnings"]
