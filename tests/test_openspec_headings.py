"""A specification of OpenSpec is read as OpenSpec itself reads it; a run recorded by the parser of 0.10.1 goes on."""
from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest

from tests.test_carry import _document
from tests.test_openspec_change_only import _entry
from tests.test_openspec_marker import _answer_of, _part, _prepare
from tests.test_openspec_selection import ADD, BASE, SPEC, _project, _scan
from tests.test_task_docs_context import _write
from tools import api, build_context, openspec_headings, pilot_state, requirements_file
from tools.carry import carry_choice, requirement_blocks
from tools.cases_scope import scope

DOCS = [BASE, "openspec/changes/add-search"]
SCENARIO = "#### Scenario: Ok\n- WHEN x\n- THEN y\n"
SEARCH = "## ADDED Requirements\n### Requirement: Search\nFind an owner.\n" + SCENARIO
BOM = "\ufeff"
# every form 0.10.1 read otherwise: an example in a fence, a scenario left empty, small letters, a scenario in Russian, a removal written as a list
HARD_SPEC = (SPEC + "### Requirement: Empty\nKeeps nothing.\n#### Scenario:\n### Requirement: Swallowed\nIs swallowed.\n" + SCENARIO + "### requirement: lower\nLower.\n"
             "### Requirement: Config\nWrites a config.\n\n```markdown\n### Requirement: Inside\n## Usage\n```\n\n" + SCENARIO)
HARD_DELTA = SEARCH.replace("#### Scenario: Ok", "#### Сценарий: Найден") + "## REMOVED Requirements\n- `### Requirement: Fax`\n"


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], spec: str = SPEC, delta: str = SEARCH, docs: list[str] = DOCS) -> tuple[dict, dict]:
    """``(the payload of scan, the requirements the code answers)`` — by the commands themselves."""
    project = _project(tmp_path)
    _write(project, BASE, spec)
    _write(project, ADD, delta)
    scan = _scan(project, monkeypatch, docs)
    root = Path(scan["run_root"])
    _prepare(root, "context-marker:requirements", capsys)
    return scan, _answer_of(root, scan["attempt_id"])


def _marks(artifact: dict) -> list[str]:
    rows = artifact["artifacts"]["analytics_documentation"]["requirements"]
    return [mark.split("; ", 1)[1] for row in rows for mark in row["provenance"] if " — capability=" in mark]


def _merged(root: Path, attempt_id: str, capsys: pytest.CaptureFixture[str]) -> dict:
    """The part answered and submitted, the merged marker read back."""
    slot = Path(_prepare(root, "context-marker:batch-001", capsys)["answer_slot"])
    slot.write_text(json.dumps(_part(["src/a.py — reads owners"])), encoding="utf-8")
    assert api.main(["submit", "--run-root", str(root), "--stage", "context-marker:batch-001"]) == 0, capsys.readouterr().out
    merged = json.loads(capsys.readouterr().out)["result"]["merged"]
    return pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", merged["content_digest"])["artifact"]


def test_a_line_of_a_fenced_block_is_no_heading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC + "### Requirement: Config\nWrites a config.\n\n```markdown\n### Requirement: Inside\n## Usage\n```\n\n" + SCENARIO
    marks = _marks(_run(tmp_path, monkeypatch, capsys, spec=spec)[1])
    assert "### Requirement: Config; #### Scenario: Ok" in marks and not any("Inside" in mark for mark in marks)


OPEN_FENCE = "### Requirement: First\nFirst.\n```json\n{}\n" + SCENARIO + "### Requirement: Second\nSecond.\n" + SCENARIO  # line 4 of the block is a fence nothing closes


@pytest.mark.parametrize(("spec", "delta"), [(SPEC + OPEN_FENCE, SEARCH), (SPEC, SEARCH + OPEN_FENCE), (SPEC + OPEN_FENCE.replace("{}\n", "{}\n~~~\n"), SEARCH)],
                         ids=["a specification", "a delta", "closed by another sign"])
def test_a_fence_nothing_closes_hides_nothing_and_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], spec: str, delta: str) -> None:
    scan, answer = _run(tmp_path, monkeypatch, capsys, spec=spec, delta=delta)
    marks = _marks(answer)
    assert "### Requirement: First; #### Scenario: Ok" in marks and "### Requirement: Second; #### Scenario: Ok" in marks
    for warnings in (scan["warnings"], answer["warnings"]):
        [line] = [item for item in warnings if "не закрыт" in item]
        assert "блок кода не закрыт, строки после него прочитаны как текст" in line and "spec.md:" in line


def test_the_case_of_the_letters_of_a_heading_does_not_matter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC.replace("## Requirements", "## requirements").replace("### Requirement: Fax", "### requirement: Fax")
    delta = "## added requirements\n### REQUIREMENT: Search\nFind.\n#### scenario: Ok\n- WHEN x\n- THEN y\n"
    marks = _marks(_run(tmp_path, monkeypatch, capsys, spec=spec, delta=delta)[1])
    assert {"### Requirement: Fax; #### Scenario: Ok", "### Requirement: Search; #### Scenario: Ok"} <= set(marks)


def test_a_scenario_named_in_russian_is_a_scenario(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    artifact = _run(tmp_path, monkeypatch, capsys, delta=SEARCH.replace("#### Scenario: Ok", "#### Сценарий: Успех"))[1]
    assert "### Requirement: Search; #### Scenario: Успех" in _marks(artifact) and not [line for line in artifact["warnings"] if "missing:" in line]


def test_an_empty_scenario_swallows_nothing_and_is_said_at_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC + "### Requirement: Empty\nKeeps nothing.\n#### Scenario:\n### Requirement: Next\nNext.\n" + SCENARIO
    scan, artifact = _run(tmp_path, monkeypatch, capsys, spec=spec)
    marks = _marks(artifact)
    assert "### Requirement: Next; #### Scenario: Ok" in marks and not any("Empty; #### Scenario" in mark for mark in marks)
    [line] = [warning for warning in scan["warnings"] if "«#### Scenario:»" in warning]
    assert BASE in line and f"строка {spec.splitlines().index('#### Scenario:') + 1} " in line


def test_a_removal_written_as_a_list_removes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    marks = _marks(_run(tmp_path, monkeypatch, capsys, delta=SEARCH + "## REMOVED Requirements\n- `### Requirement: Fax`\n")[1])
    assert not any(mark.startswith("### Requirement: Fax") for mark in marks)


def test_a_heading_that_names_no_requirement_is_said_once_with_what_to_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    scan = _run(tmp_path, monkeypatch, capsys, delta=SEARCH + "### Требование: Фильтр\nОтбирает.\n### Rule: extra\n")[0]
    [line] = [warning for warning in scan["warnings"] if ADD in warning]
    assert "«### Требование: Фильтр»" in line and "«### Rule: extra»" in line and "«### Requirement: " in line


@pytest.mark.parametrize("docs", [DOCS, DOCS[1:]], ids=["base-named", "change-only"])
def test_a_delta_of_unread_headings_alone_is_refused_in_the_same_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, docs: list[str]) -> None:
    project = _project(tmp_path)
    _write(project, ADD, "## ADDED Requirements\n### Требование: Поиск\nИщет.\n")
    scan = _scan(project, monkeypatch, docs, expect=2)
    assert scan["reason"] == "OPENSPEC_SOURCE_CONFLICT" and "«### Требование: Поиск»" in scan["message"] and "only removes" not in scan["message"]


def test_a_byte_order_mark_is_no_part_of_the_first_heading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    marks = _marks(_run(tmp_path, monkeypatch, capsys, spec=BOM + SPEC, delta=BOM + SEARCH)[1])
    assert {"### Requirement: Create", "### Requirement: Search"} <= set(marks)


def test_the_scope_of_an_update_reads_the_headings_the_same_way() -> None:
    delta = BOM + "## added requirements\n### requirement: Search\n```\n### Requirement: Inside\n```\n## REMOVED Requirements\n- `### Requirement: Fax`\n"
    found = scope([_entry(ADD, delta)], [])
    assert found.affected == {("owners", "Search")} and found.gone == {("owners", "Fax")}


def test_an_empty_scenario_at_the_end_of_a_modified_requirement_breaks_no_view() -> None:
    delta = "## MODIFIED Requirements\n### Requirement: Create\nCreate one owner.\n#### Scenario:"
    [row] = build_context.openspec_change_diff([_entry(BASE, SPEC, base=True), _entry(ADD, delta)])
    assert row["name"] == "Create"


@pytest.mark.parametrize("change", [[], DOCS[1:]], ids=["alone", "with-a-change"])
def test_a_run_of_one_section_of_a_specification_has_its_requirements_alone(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], change: list[str]) -> None:
    project = _project(tmp_path)
    _write(project, ADD, SEARCH)
    scan = _scan(project, monkeypatch, [f"{BASE}#Requirement: Create", *change])
    root = Path(scan["run_root"])
    _prepare(root, "context-marker:requirements", capsys)
    marks = _marks(_merged(root, scan["attempt_id"], capsys))
    assert {mark.split(";")[0] for mark in marks} == {"### Requirement: Create", *(["### Requirement: Search"] if change else [])}


def test_a_section_of_a_delta_is_refused_at_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    scan = _scan(project, monkeypatch, [BASE, f"{ADD}#ADDED Requirements"], expect=2)
    assert scan["reason"] == "OPENSPEC_SOURCE_CONFLICT" and ADD in scan["message"] and "#Раздел" in scan["message"]


def _as_0_10_1(then: pytest.MonkeyPatch) -> None:
    """The headings as the package read them up to 0.10.1, in the composition and in the check of its sources."""
    then.setattr(build_context, "read_headings", lambda text, legacy=False: openspec_headings.headings(text, True))
    then.setattr(build_context, "_misread", lambda entries: None)  # it had no stop on what is not read
    then.setattr(build_context, "renames", lambda text, found, index, legacy=False: openspec_headings.renames(text, found, index, True))


@pytest.mark.parametrize("takeover", ["merge", "read"])
def test_a_run_written_by_the_parser_of_0_10_1_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], takeover: str) -> None:
    project = _project(tmp_path)
    _write(project, BASE, HARD_SPEC)
    _write(project, ADD, HARD_DELTA)
    with monkeypatch.context() as then:
        _as_0_10_1(then)
        scan = _scan(project, monkeypatch, DOCS)
        root = Path(scan["run_root"])
        _prepare(root, "context-marker:requirements", capsys)
        merged = _merged(root, scan["attempt_id"], capsys) if takeover == "read" else None
    if merged is None:  # the requirements answered then, the merge today
        merged = _merged(root, scan["attempt_id"], capsys)
    state = pilot_state.derive_state(root)
    [digest] = [event["artifact_digest"] for event in state["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"]
    assert pilot_state.read_model_stage_artifact(root, scan["attempt_id"], "context-marker:baseline", digest)["artifact"] == merged


def test_requirements_keep_the_order_of_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = "## ADDED Requirements\n" + "".join(f"### Requirement: {name}\nThe owner: {name}.\n{SCENARIO}" for name in ("Вход", "Аудит"))
    marks = _marks(_run(tmp_path, monkeypatch, capsys, delta=delta)[1])
    assert [mark for mark in marks if mark in ("### Requirement: Вход", "### Requirement: Аудит")] == ["### Requirement: Вход", "### Requirement: Аудит"]


def test_cases_carry_to_requirements_numbered_in_the_order_of_the_document(tmp_path: Path) -> None:
    spec = "## Requirements\n" + "".join(f"### Requirement: {name}\nThe owner: {name}.\n{SCENARIO}" for name in ("Вход", "Аудит", "Блокировка"))
    rows = build_context.build_context(tmp_path, docs_snapshot=[_entry(BASE, spec)])["artifacts"]["analytics_documentation"]["requirements"]
    old = [{**row, "source_requirement_id": f"SREQ-{number:04}"} for number, row in enumerate(sorted(rows, key=lambda row: row["text"]), start=1)]  # as 0.10.1 numbered them
    assert [row["text"] for row in old] != [row["text"] for row in rows]
    documents = {BASE: spec.encode("utf-8")}
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": old}
    chosen = carry_choice(source, requirement_blocks(old, documents), rows, requirement_blocks(rows, documents))
    assert chosen["affected"] == [] and len(chosen["carried"]) == 3


def test_a_requirement_rewritten_since_a_run_of_0_10_1_keeps_the_count_of_its_cases(tmp_path: Path) -> None:
    before = "## Requirements\n" + "".join(f"### Requirement: {name}\nThe owner: {name}.\n{SCENARIO}" for name in ("Вход", "Аудит", "Блокировка"))
    after = before.replace("The owner: Блокировка.", "The owner: lock.")
    read = functools.partial(build_context.build_context, tmp_path)
    then = read(docs_snapshot=[_entry(BASE, before)])["artifacts"]["analytics_documentation"]["requirements"]
    old = [{**row, "source_requirement_id": f"SREQ-{number:04}"} for number, row in enumerate(sorted(then, key=lambda row: row["text"]), start=1)]
    new = read(docs_snapshot=[_entry(BASE, after)])["artifacts"]["analytics_documentation"]["requirements"]
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": old}
    chosen = carry_choice(source, requirement_blocks(old, {BASE: before.encode("utf-8")}), new, requirement_blocks(new, {BASE: after.encode("utf-8")}))
    [rewritten] = [row["source_requirement_id"] for row in new if "lock." in row["text"]]
    assert chosen["affected"] == [rewritten] and chosen["fewer"] == {rewritten: 1}


def test_a_heading_that_reads_as_a_secret_is_not_quoted() -> None:
    line = openspec_headings.unread_line("openspec/specs/a/spec.md", [(2, "other", "### Требование: password: gapsecret99")])
    assert "gapsecret99" not in line and "строка 2 «(строка скрыта)»" in line


def test_a_renamed_name_that_reads_as_a_secret_is_not_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(requirements_file, "quoted_line_rule", lambda _suffix, line: "rule" if line == "Fax" else None)
    delta = "## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Mail`\n" + SEARCH
    scan = _run(tmp_path, monkeypatch, capsys, delta=delta)[0]
    root = Path(scan["run_root"])
    _merged(root, scan["attempt_id"], capsys)
    assert "было (имя не показано), стало «Mail»" in (root / "requirements.md").read_text(encoding="utf-8")


def test_a_renamed_requirement_is_said_as_renamed_not_as_a_retelling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = "## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Mail`\n" + SEARCH
    scan = _run(tmp_path, monkeypatch, capsys, delta=delta)[0]
    root = Path(scan["run_root"])
    _merged(root, scan["attempt_id"], capsys)
    page = (root / "requirements.md").read_text(encoding="utf-8")
    assert "было «Fax», стало «Mail»" in page and "Как записала разметка" not in page
