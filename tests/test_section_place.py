"""A document taken by sections (``--docs file#Section``): the model reads the view ``<run>/doc-sections/<name>.md`` and cites its lines, the numbers of the file.  The place a
requirement stands on is the file's: the stop, the file of the requirements, the page and the carry read a cite of the view as the same cite of the file."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_run import api_with_capsys, openspec_scan
from tools import carry, pause_text, pilot_state, pult, requirement_lines, scope_pause
from tools.carry import carry_choice, requirement_blocks, requirement_print

DOC = "docs/requirements.md"
SECTION = "Вход"
TEXT = ("# Требования\n\n"
        "## Список\n\n"
        "LIST-1. Список отдаёт страницы по 20 записей.\n\n"
        "## Вход\n\n"
        "1. Пользователь входит по логину и паролю.\n"
        "2. Пользователь выходит из системы. TBD\n"
        "3. Сессия живёт 30 минут.\n")
LINES = {1: 9, 2: 10, 3: 11}  # requirement -> its line of the file


def _run(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, view: bool, text: str = TEXT, new_run: bool = False, worded: bool = False) -> Path:
    """A scan of the section ``Вход`` and a marker that cites each requirement by the view of the section (``view``) or by the file; ``worded``: the marker words the mark ``TBD`` of the line away."""
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / DOC).write_bytes(text.encode("utf-8"))
    root = Path(openspec_scan(project, monkeypatch, [f"{DOC}#{SECTION}"], new_run=new_run)["run_root"])
    capsys.readouterr()
    name = next((root / "doc-sections").glob("*.md")).name
    where = f"{root.relative_to(project).as_posix()}/doc-sections/{name}" if view else DOC
    lines = text.splitlines()
    rows = [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": lines[at - 1].removesuffix(" TBD") if worded else lines[at - 1], "provenance": [f"{where}:{at}"],
             "digest": "sha256:" + hashlib.sha256(lines[at - 1].encode("utf-8")).hexdigest()} for n, at in LINES.items()]
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [],
        "artifacts": {"analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    return root


def _table(root: Path) -> dict[str, tuple[str, ...]]:
    lines = (root / "requirements.md").read_text(encoding="utf-8").splitlines()
    return {cells[0]: tuple(cells[1:]) for cells in (line[2:-2].split(" | ") for line in lines if line.startswith("| SREQ-"))}


def _pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path]:
    """The same section of the same document, cited by the file in one run and by the view in the other."""
    return (_run(tmp_path / "file", monkeypatch, capsys, view=False), _run(tmp_path / "view", monkeypatch, capsys, view=True))


def test_the_file_of_the_requirements_gives_a_view_cite_the_row_of_a_file_cite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_file, by_view = _pair(tmp_path, monkeypatch, capsys)
    assert _table(by_file)["SREQ-0001"][1] == f"{DOC}:9"
    assert _table(by_view) == _table(by_file)


def test_the_stop_names_the_place_of_a_view_cite_as_of_a_file_cite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_file, by_view = _pair(tmp_path, monkeypatch, capsys)
    stops = []
    for root in (by_file, by_view):
        code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
        assert code == 0, out
        stops.append(json.loads(json.dumps(out["result"], ensure_ascii=False).replace(root.name, "RUN")))  # the file of the requirements stands in the run's folder
    assert DOC in stops[0]["pause_text"] and "не названо" not in stops[1]["pause_text"]
    assert stops[1]["pause_text"] == stops[0]["pause_text"] and stops[1]["pause_items"] == stops[0]["pause_items"]


def _blocks(root: Path) -> dict[str, Any]:
    state = pilot_state.derive_state(root)
    return carry.run_blocks(root, str(state["attempts"][-1]["attempt_id"]), state)


def test_the_blocks_of_a_run_tell_a_view_cite_word_for_word(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_file, by_view = _pair(tmp_path, monkeypatch, capsys)
    assert [row["verbatim"] for row in _blocks(by_view)["requirements"]] == [True, True, True]
    assert _blocks(by_view) == _blocks(by_file)  # the prints name the document by the file


def test_the_blocks_of_a_run_keep_the_reading_of_the_headings_its_receipt_was_written_by(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = TEXT.replace("LIST-1. Список отдаёт страницы по 20 записей.\n", "```GET /list```\n")  # up to 0.12 it hid the heading «Вход», and every one below it
    monkeypatch.setitem(globals(), "SECTION", "Требования")
    root = _run(tmp_path, monkeypatch, capsys, view=False, text=text)
    state = pilot_state.derive_state(root)
    attempt_id, read, now = str(state["attempts"][-1]["attempt_id"]), carry.requirement_blocks, _blocks(root)
    with monkeypatch.context() as patched:
        patched.setattr(carry, "requirement_blocks", lambda *subject, former=False: read(*subject, former=True))
        then = _blocks(root)
    assert then != now
    pilot_state.publish_bound(root, attempt_id, carry.BLOCKS_KIND, {"blocks": {"marker_digest": carry._marker_answers(state, attempt_id)[-1], **then}})
    assert _blocks(root) == then


def test_the_report_of_a_run_does_not_call_a_view_cite_paraphrased(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, view=True)
    state = pilot_state.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    pilot_state.publish_bound(root, attempt_id, carry.BLOCKS_KIND, {"blocks": {"marker_digest": carry._marker_answers(state, attempt_id)[-1], **_blocks(root)}})
    assert carry.paraphrase_counts(root, attempt_id, pilot_state.derive_state(root)) == {"verbatim": 3, "total": 3}


def test_a_cite_of_a_view_this_run_did_not_build_names_no_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, view=True)
    foreign = {"source_requirement_id": "SREQ-0001", "text": "1. Пользователь входит по логину и паролю.", "provenance": [".pilot-runs/other/doc-sections/0123456789abcdef.md:9"]}
    state = pilot_state.derive_state(root)
    documents = requirement_lines.receipt_documents(root, str(state["attempts"][-1]["attempt_id"]), state)
    [row] = requirement_lines.placed([foreign], requirement_lines.run_views(root))
    assert row["provenance"] == foreign["provenance"] and requirement_lines.requirement_source(row, documents)["missing"] == "no_line"


# ---- the one translation ----------------------------------------------------------------------------------------------------------------

VIEW = ".pilot-runs/run/doc-sections/0123456789abcdef.md"
VIEWS = {"0123456789abcdef.md": DOC}
LATER = ".pilot-runs/later/doc-sections/0123456789abcdef.md"  # the view of the same section in another run


def test_a_mark_of_a_view_is_the_place_of_its_file() -> None:
    assert requirement_lines.mark_place(f"{VIEW}:10 — строка", VIEWS) == (DOC, 10)
    assert requirement_lines.mark_place(f"{VIEW}:10", {}) == (VIEW, 10) and requirement_lines.mark_place(f"{VIEW}:10") == (VIEW, 10)  # no view of the run is no file


def test_a_mark_of_another_file_stays() -> None:
    assert requirement_lines.mark_place("docs/other.md:10", VIEWS) == ("docs/other.md", 10) and requirement_lines.mark_place("docs/other.md:10 — x", VIEWS) == ("docs/other.md", 10)


def test_the_marks_of_a_requirement_are_placed_with_their_words() -> None:
    row = {"source_requirement_id": "SREQ-0001", "provenance": [f"{VIEW}:10 — строка", "docs/other.md:3"]}
    assert requirement_lines.placed([row], VIEWS) == [{**row, "provenance": [f"{DOC}:10 — строка", "docs/other.md:3"]}]
    assert requirement_lines.placed([row], {}) == [row]


def test_the_lines_of_the_marks_count_for_the_file_by_the_same_translation() -> None:
    rows = [{"provenance": [f"{VIEW}:10"]}, {"provenance": [f"{VIEW.replace('0123', '4567')}:11"]}]
    assert requirement_lines.mark_lines(rows, [DOC], VIEWS) == ({DOC: [10]}, True)  # the second cites a view no named section explains


# ---- the readers of the places ----------------------------------------------------------------------------------------------------------

PAGE = DOC
PAGE_TEXT = ("# Документ\n\n## Вход\n\nFR-1. Телефон — 10 цифр. Для юрлиц — 12.\n\nFR-2. Поиск по фамилии.\n\nFR-3. Список по 5.\n")


def _read(mark: str, views: dict[str, str] | None = None, text: str = PAGE_TEXT) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    found = [(number, line) for number, line in enumerate(text.splitlines(), start=1) if line.startswith("FR-")]
    rows = [{"source_requirement_id": f"SREQ-{n:04}", "text": ". ".join(line.split(". ")[:2]).rstrip(".") + ".", "provenance": [f"{mark}:{number} — x"]}
            for n, (number, line) in enumerate(found, start=1)]
    return rows, requirement_blocks(rows, {PAGE: text.encode("utf-8")}, views)


def test_the_blocks_of_a_cite_of_a_view_are_the_blocks_of_a_cite_of_the_file() -> None:
    by_file, by_view = _read(PAGE)[1], _read(VIEW, {"0123456789abcdef.md": PAGE})[1]
    assert by_view == by_file


def test_a_requirement_of_a_view_has_the_print_of_a_requirement_of_the_file() -> None:
    assert requirement_print(_read(VIEW)[0][0], {"0123456789abcdef.md": PAGE}) == requirement_print(_read(PAGE)[0][0])


def _choice(old: str, new: str, text: str, views: tuple[dict[str, str], dict[str, str]] | None) -> dict[str, Any]:
    rows, blocks = _read(old, views[0] if views else None)
    source = {"source_requirements": rows, "source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{n:04}", "canonical_requirement_ids": [f"CREQ-{n:04}"]} for n in (1, 2, 3)],
              "test_cases": [{"case_id": f"TC-{k}", "requirement_ids": [f"CREQ-{k:04}"]} for k in (1, 2, 3)],
              "requirements": [{"requirement_id": f"CREQ-{n:04}", "text": "", "provenance": []} for n in (1, 2, 3)]}
    return carry_choice(source, blocks, *_read(new, views[1] if views else None, text), views=views)


def test_the_cases_of_a_view_cite_are_carried_as_those_of_a_file_cite() -> None:
    same = {"0123456789abcdef.md": PAGE}
    edited = PAGE_TEXT.replace("юрлиц — 12", "юрлиц — 11")
    by_file = _choice(PAGE, PAGE, edited, None)
    by_view = _choice(VIEW, LATER, edited, (same, same))
    assert by_file["affected"] == ["SREQ-0001"] and by_view["affected"] == by_file["affected"] and by_view["carried"] == by_file["carried"] != []


def test_the_cases_of_a_file_cite_are_carried_into_a_view_cite_and_back() -> None:
    same = {"0123456789abcdef.md": PAGE}
    assert _choice(PAGE, VIEW, PAGE_TEXT, ({}, same))["affected"] == [] == _choice(VIEW, PAGE, PAGE_TEXT, (same, {}))["affected"]


def test_the_requirements_are_named_by_the_file_of_their_document(tmp_path: Path) -> None:
    rows = [{"source_requirement_id": "SREQ-0001", "text": "Телефон — 10 цифр.", "provenance": [f"{VIEW}:4"]}, {"source_requirement_id": "SREQ-0002", "text": "Поиск.", "provenance": ["docs/other.md:2"]}]
    assert carry.requirement_labels(rows, {"0123456789abcdef.md": PAGE}) == {"SREQ-0001": f"строка 4 ({PAGE.rsplit('/', 1)[1]})", "SREQ-0002": "строка 2 (other.md)"}


def test_a_requirement_of_the_page_is_placed_on_the_line_of_the_file() -> None:
    document = {"source_requirements": [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": "FR-1. Телефон — 10 цифр.", "provenance": [f"{VIEW}:5"]}]}
    rows = pult._requirements(document, {PAGE: PAGE_TEXT.encode("utf-8")}, views={"0123456789abcdef.md": PAGE})
    assert (rows[0]["doc"], rows[0]["line"], rows[0]["code"]) == (PAGE, 5, "FR-1")


def test_the_run_names_its_views_by_its_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, view=True)
    assert requirement_lines.run_views(root) == {next((root / "doc-sections").glob("*.md")).name: DOC} and requirement_lines.run_views(root / "nowhere") == {}


def test_the_marker_of_a_run_holds_a_view_cite_as_the_cite_of_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, view=True)
    state = pilot_state.derive_state(root)
    marker = scope_pause.marker_of(root, state, str(state["attempts"][-1]["attempt_id"]))
    assert [row["provenance"] for row in pause_text.requirements_of(marker)] == [[f"{DOC}:9"], [f"{DOC}:10"], [f"{DOC}:11"]]


# ---- the joints: who hands the views of the run to the reader ---------------------------------------------------------------------------------

def test_the_report_hands_the_views_of_the_run_to_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision as revision
    from tools import run_report

    seen: dict[str, Any] = {}
    document = {"source_requirements": [{"source_requirement_id": "SREQ-1"}], "document_id": "TCDOC-x", "revision": 3}
    monkeypatch.setattr(revision, "shown_numbers", lambda *_args: {})
    monkeypatch.setattr(run_report, "receipt_documents", lambda *_args: {})
    monkeypatch.setattr(run_report, "run_views", lambda _root: VIEWS)
    monkeypatch.setattr(pult, "build", lambda *args, **_given: seen.update(args=args) or {"data": None, "reason": "NO_NUMBER"})
    run_report._page(Path("."), {}, [], "a", {"events": []}, [], [], {"document": document, "unreadable": False})
    assert seen["args"][11] == VIEWS


def test_a_carry_chooses_by_the_views_of_both_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    seen: dict[str, Any] = {}
    found = {"source": {"root": Path("theirs")}, "effective": {"document": {}}, "blocks": {}, "answers": [], "source_views": {"theirs.md": DOC}}
    monkeypatch.setattr(carry, "read_source", lambda *_args, **_how: found)
    monkeypatch.setattr(carry, "_earlier", lambda *_args: None)
    monkeypatch.setattr(carry, "run_views", lambda root: {f"{Path(root).name}.md": DOC})
    monkeypatch.setattr(carry, "carry_choice", lambda *args, **_how: seen.update(args=args) or {"carried": [1]})
    got = carry.carry_from(Path("p"), Path("mine"), {}, {}, "earlier", [], own=SimpleNamespace(blocks=lambda: {}, pages=lambda: None))
    assert seen["args"][-1] == ({"theirs.md": DOC}, {"mine.md": DOC}) and got["views"] == seen["args"][-1]


def test_a_fresh_requirement_goes_to_the_batch_of_the_carried_one_before_it_in_its_document_whatever_the_cite() -> None:
    order = [{"source_requirement_id": f"SREQ-{n}", "provenance": [f"{mark}:{n}"]} for n, mark in ((1, VIEW), (2, LATER), (3, DOC))]
    home = {"SREQ-1": "B1"}
    assert carry.assign_fresh(order, home, lambda *_args: True, VIEWS) == ({"B1": ["SREQ-2", "SREQ-3"]}, [])
    assert carry.assign_fresh(order, home, lambda *_args: True) == ({}, ["SREQ-2", "SREQ-3"])  # no view known: three places


def _raw_rows(root: Path) -> list[dict[str, Any]]:
    from tools.model_records import read_model_stage_artifact

    state = pilot_state.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    answer = read_model_stage_artifact(root, attempt_id, "context-marker:baseline", carry._marker_answers(state, attempt_id)[-1], state)
    return answer["artifact"]["artifacts"]["analytics_documentation"]["requirements"]


def _repeat(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, view: bool) -> dict[str, Any]:
    """The section of a document taken twice, one requirement edited between the runs: what the carry chooses, by the rows of each run's marker and the blocks of each run."""
    first = _run(project, monkeypatch, capsys, view=view)
    old = (_raw_rows(first), _blocks(first), requirement_lines.run_views(first))  # before the edit: a run is read by the bytes of its documents
    second = _run(project, monkeypatch, capsys, view=view, text=TEXT.replace("логину и паролю", "почте и паролю"), new_run=True)
    source = {"source_requirements": old[0], "source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{n:04d}", "canonical_requirement_ids": [f"CREQ-{n:04d}"]} for n in (1, 2, 3)],
              "test_cases": [{"case_id": f"TC-{n}", "requirement_ids": [f"CREQ-{n:04d}"]} for n in (1, 2, 3)],
              "requirements": [{"requirement_id": f"CREQ-{n:04d}", "text": "", "provenance": []} for n in (1, 2, 3)]}
    return carry_choice(source, old[1], _raw_rows(second), _blocks(second), views=(old[2], requirement_lines.run_views(second)))


def test_the_requirement_edited_in_a_section_of_a_document_is_written_again_and_the_others_are_carried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_view = _repeat(tmp_path / "view", monkeypatch, capsys, view=True)
    by_file = _repeat(tmp_path / "file", monkeypatch, capsys, view=False)
    assert by_file["affected"] == ["SREQ-0001"] and by_file["carried"]
    assert by_view["affected"] == by_file["affected"] and by_view["carried"] == by_file["carried"]


def test_a_requirement_the_new_run_still_names_is_not_gone_whatever_its_cite() -> None:
    def row(number: int, text: str, mark: str) -> dict[str, Any]:
        return {"source_requirement_id": f"SREQ-{number:04}", "text": text, "provenance": [f"{mark}:{number + 4}"]}

    source = {"source_requirements": [row(1, "Телефон — 10 цифр.", VIEW), row(2, "Поиск по фамилии.", VIEW)],
              "source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{n:04}", "canonical_requirement_ids": [f"CREQ-{n:04}"]} for n in (1, 2)],
              "test_cases": [{"case_id": "TC-1", "requirement_ids": ["CREQ-0001", "CREQ-0002"]}],
              "requirements": [{"requirement_id": f"CREQ-{n:04}", "text": "", "provenance": []} for n in (1, 2)]}
    new = [row(1, "Телефон — 10 цифр.", LATER), row(2, "Поиск по имени.", LATER)]
    [left] = carry.carry_plan(source, new, views=(VIEWS, VIEWS))["left"]
    assert left["gone"] == ["SREQ-0002"]  # the first stands in the new run, in the view of its own run
