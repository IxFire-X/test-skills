"""v0.11 В2, step 2: the page of a run that already has a choice written opens with it.  The cases of the record come unchecked with their reasons, the top says what the
file holds now, the marks of the browser of before are not laid over it, and a record that is not applied is said and left out."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_pack_profile import copy_profile
from tests.test_pult_pick import END, START, TEMPLATE
from tests.test_selection import _accepted, _command, _files, _page, _select

HARNESS = """
const ask = JSON.parse(require("fs").readFileSync(0, "utf8"));
const calls = {
  key: a => a.marks.map(mark => storeKey(a.run, a.set, mark)),
  start: a => startMarks(a.cases, a.named),
};
process.stdout.write(JSON.stringify(calls[ask.call](ask)));
"""


def _core(folder: Path, call: str, **given):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH: the block of the page is run only where it is")
    text = TEMPLATE.read_text(encoding="utf-8")
    script = folder / "core.js"
    script.write_text(text[text.index(START):text.index(END)] + HARNESS, encoding="utf-8")
    done = subprocess.run([node, str(script)], input=json.dumps({"call": call, **given}).encode("utf-8"), capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", errors="replace")
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("record-pack") / "pack", "cases-only")


@pytest.fixture(scope="module")
def closed(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    return _accepted(pack, tmp_path_factory.mktemp("record-closed"), close=True)


@pytest.fixture
def run(closed: dict):
    """The closed run of the module, left as it was found."""
    root = closed["run_root"]
    before = _files(root)
    yield closed
    for name in set(_files(root)) - set(before):
        (root / name).unlink()
    for name, data in before.items():
        (root / name).write_bytes(data)


def _written(run: dict, drop: str) -> dict:
    code, said = _select(run, "--drop", drop, "--yes")
    assert code == 0 and said["written"] is True, said
    return _page(run)


def test_a_run_with_no_choice_opens_whole(run: dict) -> None:
    assert _page(run)["chosen"] is None


def test_the_page_carries_the_written_choice(run: dict) -> None:
    data = _written(run, "1:дубль")
    first = data["cases"][0]["key"]
    chosen = data["chosen"]
    assert (chosen["named"], chosen["removed"], chosen["kept"], chosen["total"]) == ({first: "дубль"}, ["ТК-1"], 2, 3) and len(chosen["mark"]) == 8
    assert data["pick"] is True and [case["key"] for case in data["cases"]][0] == first  # the set of the page stays the whole accepted one
    assert any(".выбор.csv" in line and "В файле 2 из 3 кейсов" in line for line in data["zephyr"]), data["zephyr"]  # «Приёмка» names the file of the choice and its count


def test_the_cases_of_the_record_come_unchecked_with_their_reasons(tmp_path: Path) -> None:
    cases = [{"key": "TC-1", "extra": False}, {"key": "TC-2", "extra": False}, {"key": "TC-3", "extra": True}]
    assert _core(tmp_path, "start", cases=cases, named={"TC-2": "дубль"}) == {"on": [["TC-1", True], ["TC-2", False], ["TC-3", False]], "why": [["TC-2", "дубль"]]}
    assert _core(tmp_path, "start", cases=cases, named={"TC-1": None}) == {"on": [["TC-1", False], ["TC-2", True], ["TC-3", False]], "why": []}


def test_a_new_record_ends_the_old_draft(run: dict, tmp_path: Path) -> None:
    first = _written(run, "1")["chosen"]["mark"]
    second = _written(run, "2")["chosen"]["mark"]
    keys = _core(tmp_path, "key", run="R", set="S", marks=[None, first, second, first])
    assert first != second and keys[0] == "vybor-R-S" and keys[1] == keys[3] == "vybor-R-S-" + first and len(set(keys[:3])) == 3


def test_a_draft_of_before_every_case_came_back_is_not_opened(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import case_selection

    marks = [None]  # the page of the run before any choice
    for second, asked in enumerate((("--drop", "1"), ("--keep-all",), ("--drop", "1"), ("--keep-all",))):
        monkeypatch.setattr(case_selection, "utc_now_z", lambda second=second: f"2026-12-26T10:00:0{second}Z")
        code, said = _select(run, *asked, "--yes")
        assert code == 0 and said["written"] is True, said
        marks.append(_page(run)["chosen"]["mark"])
    assert len(set(marks)) == 5


def test_a_record_that_is_not_applied_is_said_and_left_out(run: dict) -> None:
    (run["run_root"] / "selection.json").write_text("{не запись", encoding="utf-8")
    chosen = _page(run)["chosen"]
    assert set(chosen) == {"note"} and chosen["note"].startswith("Запись выбора не читается")


def test_the_screen_starts_from_the_record_and_keeps_its_draft_apart() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    wiring = ["storeKey(D.run, D.set, D.chosen && D.chosen.mark)", "on: new Map(started.on), why: new Map(started.why)", 'el("p", {cls: "gloss"}, D.chosen.note)']
    assert [words for words in wiring if words not in text] == []


@pytest.fixture
def moved(run: dict, tmp_path: Path) -> dict:
    """The closed run with a choice written, its project copied to another folder."""
    _written(run, "1")
    shutil.copytree(run["project"], tmp_path / "moved")
    return {"project": tmp_path / "moved", "run_root": tmp_path / "moved" / ".pilot-runs" / run["run_root"].name}


def _reported(run: dict) -> dict:
    """The data of the page the command ``report`` writes: the one that reads a moved project."""
    _code, said = _command("report", "--project", str(run["project"]), "--run", run["run_root"].name)
    assert said["status"] == "ok", said
    [page] = (run["run_root"] / "published").glob("*.priemka.html")
    return json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def test_the_page_of_a_moved_project_offers_no_choice(moved: dict) -> None:
    assert _reported(moved)["pick"] is False  # ``select`` refuses there: the line of the page would do nothing

@pytest.mark.parametrize("damage", ["the file", "the record"])
def test_the_note_of_the_page_of_a_moved_project_is_the_word_of_the_report(moved: dict, damage: str) -> None:
    if damage == "the file":
        [chosen] = (moved["run_root"] / "published").glob("*.zephyr-scale.выбор.csv")
        chosen.write_bytes(b"mine")
    else:
        (moved["run_root"] / "selection.json").write_bytes(b"not a record")
    note = _reported(moved)["chosen"]["note"]
    assert "в новом прогоне" in note and "ыберите кейсы заново" not in note, note

def test_the_page_says_what_the_file_holds_now() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert [words for words in ["Сейчас в файле ", "Вернуть — напишите «верни все кейсы» или отметьте кейс и соберите новую строку."] if words not in text] == []
