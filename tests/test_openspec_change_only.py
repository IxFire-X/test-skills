"""«Только изменение» (v0.8, R&D-14): ``--docs`` names a change of OpenSpec and not the spec.md of its area — the spec.md is the
base of the composition, its other requirements are context; what does not apply leaves the run as a line, not a stop.
The lines for the tester are the texts the user approved on 25.11 (handoff/v08/change-only-design.md §3)."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tests.test_openspec_marker import _answer_of, _prepare
from tests.test_openspec_selection import BASE, _project, _scan
from tests.test_task_docs_context import _write
from tools import api, pilot_state, ready, stage_steps
from tools.build_context import RequirementConflict, build_context, openspec_applied, openspec_change_diff, openspec_diagnostics
from tools.model_records import openspec_snapshots
from tools.fixes import human_for
from tools.openspec_scope import GONE, SAME_AREA, THRESHOLD, Weights, impact_areas, lines, neighbours, question, summary_tail
from tools.run_report import _acceptance_lines, _scope_lines, analyst_questions, build_report
from tools.trust_facts import openspec_scope_lines
from tools.step_size import CHANGE_DIFF_VIEW, _change_diff

pytestmark = pytest.mark.contract

CHANGE = ["openspec/changes/add-search"]
DELTA = "openspec/changes/add-search/specs/owners/spec.md"
SCOPE = ("Объём OpenSpec: только изменение add-search; базовые спецификации областей — контекст; "
         "для полной регрессии области добавьте --docs openspec/specs/owners")
SPEC = "## Requirements\n### Requirement: Create\nCreate an owner.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n"
SEARCH = "### Requirement: Search\nFind an owner.\n#### Scenario: Ok\n- WHEN typed\n- THEN listed\n"


def _entry(path: str, text: str, **mark: bool) -> dict:
    return {"path": path, "sha256": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(), "content": text, **mark}


def _composed(delta: str, spec: str = SPEC) -> tuple[list[str], list[str]]:
    """(the names of the requirements, the lines) of a change only composed with the base."""
    entries = [_entry(BASE, spec, base=True), _entry(DELTA, delta)]
    rows = build_context(Path("."), docs_snapshot=entries)["artifacts"]["analytics_documentation"]["requirements"]
    return [row["text"].splitlines()[0] for row in rows], openspec_applied(entries)[1]


def test_the_change_folder_alone_scans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _scan(_project(tmp_path), monkeypatch, CHANGE)["status"] == "ok"


def test_code_writes_only_the_requirements_of_the_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, CHANGE)
    _prepare(Path(scan["run_root"]), "context-marker:requirements", capsys)
    rows = _answer_of(Path(scan["run_root"]), scan["attempt_id"])["artifacts"]["analytics_documentation"]["requirements"]
    assert [row["text"].splitlines()[0] for row in rows] == ["### Requirement: Search"]


def test_scan_says_the_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert SCOPE in _scan(_project(tmp_path), monkeypatch, CHANGE)["warnings"]


def test_ready_says_the_scope(tmp_path: Path) -> None:
    rows = ready.check(_project(tmp_path), CHANGE, "cases-only-v1", None)["checks"]
    assert [(row["level"], row["message"]) for row in rows if row["id"] == "openspec:scope"] == [("OK", SCOPE)]


def test_a_modified_the_base_lacks_leaves_the_run() -> None:
    names, said = _composed("## ADDED Requirements\n" + SEARCH + "## MODIFIED Requirements\n### Requirement: Creat\nCreate fast.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n")
    assert names == ["### Requirement: Search"]
    assert (f"Не применено: MODIFIED «Creat» ({DELTA}:8) — в spec.md области owners нет требования с таким именем; ближайшие: «Create» ({BASE}:2)") in [
        line.split("; смежные с ним: ")[0] for line in said]


def test_an_added_with_another_text_leaves_the_run() -> None:
    _names, said = _composed("## ADDED Requirements\n" + SEARCH + "### Requirement: Create\nCreate two owners.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n")
    assert f"Не применено: ADDED «Create» ({DELTA}:7) — в spec.md то же требование с другим текстом: {BASE}:2" in said


def test_an_incomplete_scope_is_counted() -> None:
    _names, said = _composed("## ADDED Requirements\n" + SEARCH + "### Requirement: Create\nCreate two owners.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n")
    assert ("Объём неполный: применено 1 из 2 требований изменения add-search; не взято 1 — причины в строках «Не применено» (scan, status, report.md); "
            "вопросы аналитику — в questions-for-analyst.md после report") in said


def test_nothing_applied_stops() -> None:
    with pytest.raises(RequirementConflict, match="no requirement of the change applies"):
        _composed("## MODIFIED Requirements\n### Requirement: Gone\nx.\n#### Scenario: Ok\n- WHEN a\n- THEN b\n")


def test_a_change_that_only_removes_stops() -> None:
    with pytest.raises(RequirementConflict, match="only removes") as stop:
        _composed("## REMOVED Requirements\n### Requirement: Create\n")
    assert stop.value.cause == "only-removes" and "«Create»" in str(stop.value)


def test_a_removed_requirement_is_named_to_the_person() -> None:
    """Its cases are of no use from now on, and no file of the run said a word of it."""
    names, said = _composed("## ADDED Requirements\n" + SEARCH + "## REMOVED Requirements\n### Requirement: Create\n")
    [line] = [line for line in said if line.startswith(GONE)]
    assert names == ["### Requirement: Search"] and line.startswith(f"{GONE} «Create» ({DELTA}:8)") and "пора убрать или пометить устаревшими" in line
    acceptance = {"outcome": "ACCEPTED_WHOLE", "generated": 2, "accepted": 2, "removed": 0}
    near = "Проверьте регресс: смежные требования базы"
    assert {line.replace("«", "«"), near} <= set(_acceptance_lines({"acceptance": acceptance, "openspec_scope": [SCOPE, near, line]}))


def test_the_lines_of_the_scope_are_no_questions_of_the_report() -> None:
    from tools.run_report import scope_only

    disputed = f"Не применено: MODIFIED «Creat» ({DELTA}:8) — в spec.md области owners нет требования с таким именем"
    assert [line for line in (SCOPE, "Проверьте регресс: x", PARTIAL, f"{GONE} «Create» (a:1) — x", disputed, "SREQ-0001 вопрос") if not scope_only(line)] == [disputed, "SREQ-0001 вопрос"]


def test_a_change_with_no_requirement_stops_before_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    shutil.rmtree(project / "openspec" / "changes" / "add-search" / "specs")
    _write(project, "openspec/changes/add-search/proposal.md", "## Why\nПоиск и выгрузка.\n")
    said = _scan(project, monkeypatch, CHANGE, expect=2)
    assert said["code"] == "OPENSPEC_SOURCE_CONFLICT" and "proposal.md" in said["message"], said
    assert human_for("OPENSPEC_SOURCE_CONFLICT", "no-delta").startswith("В этом изменении ещё нет требований")


@pytest.mark.parametrize("delta", ["## ADDED Requirements\n", "Черновик: добавить поиск по фамилии.\n"])
@pytest.mark.parametrize("base", [True, False])
def test_a_delta_with_no_requirement_stops_before_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delta: str, base: bool) -> None:
    """Without the area in the specification the run began, and its first step had an error of the package for an answer; with it the change was said to only remove."""
    project = _project(tmp_path)
    _write(project, DELTA, delta)
    if not base:
        (project / BASE).unlink()
    said = _scan(project, monkeypatch, CHANGE, expect=2)
    assert said["code"] == "OPENSPEC_SOURCE_CONFLICT" and "нет ни одного раздела" in said["message"] and "#### Scenario" in said["fix"], said


def test_a_removed_name_the_specification_lacks_is_named() -> None:
    with pytest.raises(RequirementConflict, match="REMOVED: требования Creat ") as stop:
        _composed("## REMOVED Requirements\n### Requirement: Creat\n")
    assert stop.value.cause == "modified-missing"


def test_a_change_that_only_removes_from_an_area_without_a_specification_stops_before_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The run began, its first step had no requirement to answer with, and ``status`` sent to that step again and again."""
    project = _project(tmp_path)
    _write(project, DELTA, "## REMOVED Requirements\n### Requirement: Search\n")
    (project / BASE).unlink()
    said = _scan(project, monkeypatch, CHANGE, expect=2)
    assert said["code"] == "OPENSPEC_SOURCE_CONFLICT" and "REMOVED: требования Search" in said["message"], said


def test_the_removed_names_of_a_refusal_are_visible_short_and_few() -> None:
    names = "".join(f"### Requirement: Нет {number}\u202e{'я' * 500}\n" for number in range(50))
    with pytest.raises(RequirementConflict) as stop:
        _composed("## REMOVED Requirements\n" + names)
    assert str(stop.value).isprintable() and len(str(stop.value)) < 3000 and "и ещё 42" in str(stop.value)


def test_a_change_that_only_removes_beside_a_plain_document_is_a_line_and_no_stop() -> None:
    plain, gone = _entry("docs/req.md", "- FR-1. Телефон хранится.\n"), _entry(DELTA, "## REMOVED Requirements\n### Requirement: Search\n")
    made = build_context(Path("."), docs_snapshot=[plain, gone])
    assert made["artifacts"]["analytics_documentation"]["requirements"] and any("REMOVED: требования Search" in line for line in made["warnings"])
    assert any("REMOVED: требования Search" in line for line in openspec_applied([{**plain, "section": "Раздел"}, gone])[1])
    assert openspec_diagnostics(made, [gone]) == []  # the answer of the model is held to the documents of OpenSpec alone: what the scan let through is not refused there
    with pytest.raises(RequirementConflict):
        build_context(Path("."), docs_snapshot=[gone, _entry("docs/otvety.md", "FR-1: 30 дней\n")])


@pytest.mark.parametrize("operation", ["MODIFIED", "RENAMED", "OTHER"])
def test_the_names_of_any_refusal_are_visible_and_short(operation: str) -> None:
    names = [f"Нет {number}\u202e{'я' * 500}" for number in range(50)]
    delta = f"## {operation} Requirements\n" + "".join(f"- FROM: `### Requirement: {name}`\n- TO: `### Requirement: {name}!`\n" if operation == "RENAMED" else f"### Requirement: {name}\nThe system SHALL.\n" for name in names)
    with pytest.raises(RequirementConflict) as stop:
        _composed(delta)
    assert str(stop.value).isprintable() and len(str(stop.value)) < 3000, str(stop.value)[:300]


def test_an_archive_behind_a_link_is_not_looked_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import junction

    project, outside = _project(tmp_path), tmp_path / "outside"
    (outside / "2026-12-01-gone").mkdir(parents=True)
    shutil.rmtree(project / "openspec" / "changes" / "archive")
    junction(project / "openspec" / "changes" / "archive", outside)
    said = _scan(project, monkeypatch, ["openspec/changes/gone"], expect=2)
    assert "2026-12-01-gone" not in json.dumps(said, ensure_ascii=False) and said["code"] == "SNAPSHOT_DOCS", said


def test_the_name_of_a_removed_requirement_is_shown_as_a_heading_is() -> None:
    from tools.openspec_scope import gone_line

    said = gone_line([("Отмена\u202e\u200b\x07 " + "я" * 30_000, "a.md", 3)])
    assert all(char.isprintable() for char in said) and len(said) < 400


def test_a_change_that_went_to_the_archive_is_said_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    (project / "openspec" / "changes" / "archive").mkdir(exist_ok=True)
    (project / "openspec" / "changes" / "add-search").rename(project / "openspec" / "changes" / "archive" / "2026-12-01-add-search")
    said = _scan(project, monkeypatch, CHANGE, expect=2)
    assert "archive/2026-12-01-add-search" in said["message"] and "--docs openspec/specs/" in said["fix"], said
    assert human_for("OPENSPEC_SOURCE_CONFLICT", "archived").startswith("Это изменение уже в архиве")


def test_a_repeated_name_still_stops() -> None:
    with pytest.raises(RequirementConflict, match="repeats a requirement"):
        _composed("## ADDED Requirements\n" + SEARCH + "## MODIFIED Requirements\n" + SEARCH)


def test_a_shared_rare_word_makes_a_neighbour() -> None:
    pool = [("visits", "Phone", "Book a visit by phone «телефон»."), ("visits", "Cancel", "Cancel a visit.")]
    weights = Weights([text for _area, _name, text in pool] + ["Find an owner by phone «телефон»."])
    assert [name for _score, _area, name in neighbours(weights, "Find an owner by phone «телефон».", pool, set())] == ["Phone"]


def test_a_shared_class_of_input_without_the_subject_makes_no_neighbour() -> None:  # S1 of 27.11: the empty search is not the empty description
    text = "Поиск владельцев: пустая строка и три пробела означают поиск всех владельцев."
    pool = [("visits", "Описание визита", "Описание визита: пустая строка и три пробела дают ошибку описания."), ("pets", "Порода", "Порода питомца выбирается из списка.")]
    weights = Weights([body for _area, _name, body in pool] + [text])
    assert weights.score(text, pool[0][2]) >= THRESHOLD and neighbours(weights, text, pool, set(), "owners") == []


def test_the_area_of_the_change_has_the_lower_threshold() -> None:  # S1 of 27.11: the pages of the found owners
    text, body = "Поиск владельцев находит запись по части фамилии.", "Страницы найденных владельцев: пять записей на странице и номер."
    pool = [("owners", "Страницы найденных владельцев", body), ("visits", "Страницы найденных владельцев", body), ("pets", "Порода", "Порода питомца выбирается из длинного списка пород.")]
    weights = Weights([row[2] for row in pool] + [text])
    assert SAME_AREA <= weights.score(text, body) < THRESHOLD
    assert [area for _score, area, _name in neighbours(weights, text, pool, set(), "owners")] == ["owners"]


def test_an_area_of_impact_gives_a_neighbour_below_the_threshold() -> None:
    pool = [("vets", "List", "List the vets and their owner rating score."), ("vets", "Rate", "Rate a vet.")]
    text = "Find an owner quickly by name today."
    weights = Weights([body for _area, _name, body in pool] + [text])
    assert neighbours(weights, text, pool, set()) == []
    assert [name for _score, _area, name in neighbours(weights, text, pool, impact_areas("## Impact\n- vets\n", {"vets"}))] == ["List"]


def test_an_impact_of_windows_line_ends_is_read() -> None:
    assert impact_areas("## Impact\r\n- vets\r\n", {"vets"}) == {"vets"}


def test_scan_shows_eight_neighbours() -> None:
    pool = [("visits", f"{'Альфа' if index < 5 else 'Бета'} {index}", f"Book «{'альфа' if index < 5 else 'бета'}» {index}0") for index in range(9)]  # five near S, four near T
    changed = [("ADDED", "owners", "S", "Find «альфа»"), ("ADDED", "owners", "T", "Find «бета»")]
    [said] = [line for line in lines("c", ["owners"], changed, [], pool, "", 8) if line.startswith("Проверьте")]
    assert said.count(" (рядом с «") == 8 and " и ещё 1 — в report.md; полная регрессия области — --docs openspec/specs/visits" in said


def test_the_view_of_a_modified_has_was_and_now() -> None:
    delta = "## MODIFIED Requirements\n### Requirement: Create\nCreate an owner.\n#### Scenario: Ok\n- WHEN saved\n- THEN listed\n"
    [view] = openspec_change_diff([_entry(BASE, SPEC, base=True), _entry(DELTA, delta)])
    assert view["changed"] == [{"scenario": "Ok", "was": ["- WHEN saved", "- THEN stored"], "now": ["- WHEN saved", "- THEN listed"]}]


def test_an_added_has_no_view() -> None:
    assert openspec_change_diff([_entry(BASE, SPEC, base=True), _entry(DELTA, "## ADDED Requirements\n" + SEARCH)]) == []


def test_a_line_not_applied_is_a_question() -> None:
    line = f"Не применено: ADDED «Create» ({DELTA}:7) — в spec.md то же требование с другим текстом: {BASE}:2; смежные с ним: owners/«Fax»"
    assert question(line) == (f"- ADDED «Create» ({DELTA}:7): в spec.md то же требование с другим текстом: {BASE}:2. "
                              "Кейсы на него не написаны. Поправьте изменение или spec.md и повторите прогон.")


def test_a_path_with_brackets_is_a_question_too() -> None:
    assert question("Не применено: MODIFIED «X» (openspec/changes/fix (v2)/specs/a/spec.md:3) — y") is not None


def test_a_generator_batch_reads_was_and_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, "openspec/changes/add-search/specs/owners/spec.md",
           "## MODIFIED Requirements\n### Requirement: Create\nCreate an owner.\n#### Scenario: Ok\n- WHEN saved\n- THEN listed\n")
    root = Path(_scan(project, monkeypatch, CHANGE)["run_root"])
    state = pilot_state.derive_state(root)
    row = _change_diff(project, root, state, state["attempts"][-1]["attempt_id"], "sha256:" + "0" * 64, True)
    assert row is not None and row["basis"] == CHANGE_DIFF_VIEW


def test_an_added_beside_a_modified_not_applied_is_asked() -> None:
    said = lines("c", ["owners"], [("ADDED", "owners", "Search", "Find an owner by «телефон»")],
                 [("MODIFIED", "owners", "Lookup", "Look an owner up by «телефон»", DELTA, 9, "x")], [], "")
    assert "- ADDED «Search» связан с неприменённым MODIFIED «Lookup»: его кейсы написаны по нынешнему тексту базы. Верно ли это?" in analyst_questions(said, code=said)


PARTIAL = ("Объём неполный: применено 1 из 2 требований изменения add-search; не взято 1 — причины в строках «Не применено» (scan, status, report.md); "
           "вопросы аналитику — в questions-for-analyst.md после report")


def test_the_report_shows_the_scope() -> None:
    assert _scope_lines({"scope": None, "openspec_scope": [SCOPE, PARTIAL]}) == ["## Охват после разметки", "", f"- {SCOPE}", f"- {PARTIAL}", ""]


def test_the_summary_says_the_scope_is_not_whole() -> None:
    acceptance = {"outcome": "ACCEPTED_WHOLE", "generated": 2, "accepted": 2, "removed": 0}
    assert PARTIAL in _acceptance_lines({"acceptance": acceptance, "openspec_scope": [SCOPE, PARTIAL]})


def test_the_report_takes_the_lines_in_their_order() -> None:
    assert openspec_scope_lines([PARTIAL, "x — y", SCOPE]) == [SCOPE, PARTIAL]


def test_the_tail_of_the_summary() -> None:
    assert summary_tail("Кейсы приняты (2 из 2).", ["Не применено: MODIFIED «X» (a:1) — y"]) == "Кейсы приняты (2 из 2); объём неполный: 1 требований изменения не взято."


def test_another_run_has_no_marks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, [BASE, *CHANGE])  # the spec.md named: the full regression of the area, as before
    root = Path(scan["run_root"])
    state = pilot_state.derive_state(root)
    rows = openspec_snapshots(root.parents[1], root, state, state["attempts"][-1])
    assert rows and not [row for row in rows if "base" in row or "context" in row]


def test_the_context_gives_no_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(project, "openspec/specs/visits/spec.md", "## Requirements\n### Requirement: Visit\nBook a visit.\n#### Scenario: Ok\n- WHEN a\n- THEN b\n")
    scan = _scan(project, monkeypatch, CHANGE)
    _prepare(Path(scan["run_root"]), "context-marker:requirements", capsys)
    rows = _answer_of(Path(scan["run_root"]), scan["attempt_id"])["artifacts"]["analytics_documentation"]["requirements"]
    assert not [mark for row in rows for mark in row["provenance"] if mark.startswith("openspec/specs/") or "proposal" in mark]


def test_the_context_is_no_size_of_the_documents() -> None:
    huge = _entry("openspec/specs/visits/spec.md", "## Requirements\n" + "x" * (1024 * 1024 + 1), context=True)
    build_context(Path("."), docs_snapshot=[_entry(BASE, SPEC, base=True), _entry(DELTA, "## ADDED Requirements\n" + SEARCH), huge])


def test_how_to_use_has_the_approved_paragraphs_of_the_change_only() -> None:  # approved by the user on 26.11 (v08/change-only-howto-draft.md)
    text = " ".join((Path(__file__).resolve().parents[1] / "HOW-TO-USE.md").read_text(encoding="utf-8").split())
    for needle in ("Одно изменение — достаточно назвать его папку.", "Называйте папку изменения целиком: дельты только части его областей — остановка до модели.",
                   "В прогоне только по изменению такое требование не берётся, а прогон идёт дальше",
                   "Повтор требования — остановка всегда.", "даже до кода; хватит `--docs openspec/changes/<имя>`"):
        assert needle in text, needle


LINKED_DELTA = ("## ADDED Requirements\n### Requirement: Search\nFind an owner by «телефон».\n#### Scenario: Ok\n- WHEN typed\n- THEN listed\n"
                "## MODIFIED Requirements\n### Requirement: Lookup\nLook an owner up by «телефон».\n#### Scenario: Ok\n- WHEN typed\n- THEN shown\n")
TEXT_7 = "ADDED «Search» связан с неприменённым MODIFIED «Lookup»: его кейсы написаны по нынешнему тексту базы. Верно ли это?"


def _requirements_by_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, Path, str]:
    """A change only whose healthy ADDED is a neighbour of a MODIFIED the base lacks (the stand S4 of 26.11): the scan, then the step the code answers."""
    project = _project(tmp_path)
    _write(project, DELTA, LINKED_DELTA)
    scan = _scan(project, monkeypatch, CHANGE)
    code = api.main(["prepare", "--run-root", scan["run_root"], "--stage", "context-marker:requirements"])
    return code, capsys.readouterr().out, Path(scan["run_root"]), scan["attempt_id"]


def test_an_added_beside_a_modified_not_applied_lets_the_code_write_the_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _root, _attempt = _requirements_by_code(tmp_path, monkeypatch, capsys)
    assert code == 0, out  # was MODEL_STAGE_ARTIFACT_INVALID: the line of trap 2 had no « — » the schema of the marker asks for


def test_a_requirements_answer_appended_after_acceptance_gives_no_pack_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                          capsys: pytest.CaptureFixture[str]) -> None:
    _code, _out, root, attempt_id = _requirements_by_code(tmp_path, monkeypatch, capsys)
    answer = next((root / "model-stage-artifacts" / attempt_id).glob("*.json"))
    value = json.loads(answer.read_text(encoding="utf-8"))
    value.get("artifact", value)["warnings"].append("Объём неполный: нет — выдумано")
    answer.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    report = build_report(root.parent.parent, root.name)[0]
    assert "выдумано" not in json.dumps(report, ensure_ascii=False)
    assert "RECEIPTS_UNREADABLE" in report["warnings"]  # the true lines of the code are gone with the false one: the report says why
    answer.unlink()
    assert "RECEIPTS_UNREADABLE" in build_report(root.parent.parent, root.name)[0]["warnings"]


def test_a_moved_project_is_told_that_the_answer_of_the_code_does_not_read(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory,
                                                                           monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _code, _out, root, attempt_id = _requirements_by_code(tmp_path, monkeypatch, capsys)
    moved = Path(shutil.copytree(root.parent.parent, tmp_path_factory.mktemp("moved") / "project"))
    with pilot_state.moved_project_allowed():
        assert "RECEIPTS_UNREADABLE" not in build_report(moved, root.name)[0]["warnings"]
    next((moved / ".pilot-runs" / root.name / "model-stage-artifacts" / attempt_id).glob("*.json")).unlink()
    with pilot_state.moved_project_allowed():
        assert "RECEIPTS_UNREADABLE" in build_report(moved, root.name)[0]["warnings"]


@pytest.mark.parametrize("dry_run", [False, True], ids=["submit", "dry-run"])
def test_a_submit_after_a_cut_prepare_of_a_code_step_takes_the_answer_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                 capsys: pytest.CaptureFixture[str], dry_run: bool) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, CHANGE)
    root, stage, composed = Path(scan["run_root"]), "context-marker:requirements", {}

    def cut(_root, _attempt_id, _stage, artifact, **_kwargs):
        composed.update(artifact)
        raise KeyboardInterrupt("cut between the request of the code and its answer")

    with monkeypatch.context() as patched:
        patched.setattr(pilot_state, "publish_model_stage_artifact", cut)
        with pytest.raises(KeyboardInterrupt):
            api.main(["prepare", "--run-root", str(root), "--stage", stage])
    slot = stage_steps.slot(root, stage)
    slot.parent.mkdir(exist_ok=True)
    slot.write_text(json.dumps(dict(composed, warnings=["REQ-1 — строка из слота"]), ensure_ascii=False), encoding="utf-8")
    journal = (root / "events.jsonl").read_bytes()
    capsys.readouterr()
    code = api.main(["submit", "--run-root", str(root), "--stage", stage, *(["--dry-run"] if dry_run else [])])
    out = json.loads(capsys.readouterr().out)
    assert (code, out["result"]["model_call"]) == (0, False), out
    if dry_run:
        assert (root / "events.jsonl").read_bytes() == journal
    else:
        assert _answer_of(root, scan["attempt_id"]) == composed


def test_the_question_of_a_linked_line_with_its_place_is_text_7() -> None:
    assert question(f"{DELTA}:7 — {TEXT_7}") == f"- {TEXT_7}"


def test_the_analyst_is_asked_texts_6_and_7_from_the_answer_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _code, _out, root, attempt_id = _requirements_by_code(tmp_path, monkeypatch, capsys)
    said = analyst_questions(_answer_of(root, attempt_id)["warnings"], code=pilot_state.openspec_code_lines(root, attempt_id))
    assert f"- {TEXT_7}" in said and "- MODIFIED «Lookup» (" in said and "Кейсы на него не написаны" in said


def test_an_answer_of_the_code_the_schema_refuses_sends_no_one_to_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                           capsys: pytest.CaptureFixture[str]) -> None:

    from tools import build_context

    real = build_context.scope_lines
    monkeypatch.setattr(build_context, "scope_lines", lambda *args, **kwargs: [*real(*args, **kwargs), "a line without the dash"])
    code, out, _root, _attempt = _requirements_by_code(tmp_path, monkeypatch, capsys)
    refused = json.loads(out)
    assert (code, refused["code"]) == (2, "MODEL_STAGE_ARTIFACT_INVALID") and "собрал код" in refused["fix"] and "retry_prompt" not in refused["fix"], refused



def _dropped(scenarios: int, base: bool) -> list[str]:
    was = "## Requirements\n### Requirement: Create\nCreate.\n" + "".join(f"#### Scenario: S{number}\n- WHEN x\n- THEN y\n" for number in range(scenarios))
    now = "## MODIFIED Requirements\n### Requirement: Create\nCreate fast.\n#### Scenario: New\n- WHEN x\n- THEN z\n"
    return [line for line in openspec_applied([_entry(BASE, was, **({"base": True} if base else {})), _entry(DELTA, now)])[1] if line.startswith("Изменение убрало сценарии:")]


@pytest.mark.parametrize("base", [True, False], ids=["change-only", "base-named"])
def test_the_scenarios_a_modified_left_out_are_said(base: bool) -> None:
    [line] = _dropped(2, base)
    assert "«S0», «S1» (требование «Create»)" in line and "ещё" not in line


def test_seven_scenarios_are_shown_and_the_rest_counted() -> None:
    [line] = _dropped(9, True)
    assert "«S6»" in line and "«S7»" not in line and "ещё 2" in line


def test_the_scenarios_left_out_are_a_line_of_the_report() -> None:
    found = openspec_scope_lines(_dropped(1, True))
    assert found and "Изменение убрало сценарии: «S0»" in "\n".join(_scope_lines({"openspec_scope": found}))
