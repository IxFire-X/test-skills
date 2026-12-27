"""Every line of a specification and of a delta is of a requirement that is read, or is named to the person; what would give a case of a removed requirement stops the scan."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_openspec_change_only import _entry
from tests.test_openspec_headings import DOCS, SCENARIO, SEARCH, _marks, _merged, _run
from tests.test_openspec_selection import ADD, BASE, SPEC, _project, _scan
from tests.test_task_docs_context import _write
from tools import build_context, openspec_headings, openspec_scope, pilot_state
from tools.build_context import RequirementConflict, openspec_applied

LOCK = "Locks after five errors.\n#### Scenario: Five\n- WHEN x\n- THEN y\n"
NBSP = "\u00a0"
REMOVED = "## REMOVED Requirements\n"


def _applied(spec: str = SPEC, delta: str = SEARCH) -> list[str]:
    return openspec_applied([_entry(BASE, spec), _entry(ADD, delta)])[1]


def _cause(spec: str = SPEC, delta: str = SEARCH) -> tuple[str, str]:
    with pytest.raises(RequirementConflict) as stop:
        _applied(spec, delta)
    return stop.value.cause, str(stop.value)


ALMOST = ["### Требование: Lock", "### Requirement 3: Lock", "### Lock", " ### Requirement: Lock", f"###{NBSP}Requirement: Lock", "## Requirement: Lock"]


@pytest.mark.parametrize("place", ["specification", "delta"])
@pytest.mark.parametrize("heading", ALMOST)
def test_a_heading_almost_by_the_form_is_named_and_joins_no_neighbour(heading: str, place: str) -> None:
    more = f"{heading}\n{LOCK}"
    texts = {"spec": SPEC + more} if place == "specification" else {"delta": SEARCH + more}
    [line] = [line for line in _applied(**texts) if "не прочитано" in line]
    assert "Lock»" in line and line.startswith(BASE if place == "specification" else ADD)
    rows = build_context._openspec_rows([_entry(BASE, texts.get("spec", SPEC)), _entry(ADD, texts.get("delta", SEARCH))])[0]
    assert not any("Five" in row["text"] for row in rows)


NOTES = "### Requirement: Lock\nLocks.\n### Notes\nAll fields.\n#### Scenario: Five\n- WHEN x\n- THEN y\n### Rationale\nAsked.\n#### Scenario: Six\n- WHEN x\n- THEN y\n"


@pytest.mark.parametrize("place", ["specification", "delta"])
def test_a_heading_inside_a_requirement_that_has_no_scenario_yet_keeps_its_scenarios(place: str) -> None:
    entries = [_entry(BASE, SPEC + (NOTES if place == "specification" else "")), _entry(ADD, SEARCH + (NOTES if place == "delta" else ""))]
    rows, warnings = build_context._openspec_rows(entries)
    [row] = [row for row in rows if row["name"] == "Lock"]
    assert [name for name, _line in row["scenarios"]] == ["Five"] and "All fields." in row["text"] and "Rationale" not in row["text"]
    [kept] = [line for line in openspec_applied(entries)[1] if "подзаголовок оставлен в требовании «Lock»" in line]
    assert "«### Notes»" in kept and "«### Requirement: <имя>»" in kept and "Rationale" not in kept
    assert any("не прочитано" in line and "Rationale" in line and "Notes" not in line for line in warnings)


def test_a_heading_kept_in_a_requirement_that_reads_as_a_secret_is_not_shown() -> None:
    notes = NOTES.replace("Requirement: Lock", "Requirement: password: gapsecret99").replace("### Notes", "### password: gapsecret98")
    [kept] = [line for line in _applied(SPEC + notes) if "подзаголовок оставлен" in line]
    assert "gapsecret" not in kept and "в требовании «(строка скрыта)» (строка" in kept and kept.count("(строка скрыта)") == 2


def test_a_requirement_almost_by_the_form_is_kept_in_no_other() -> None:
    rows = build_context._openspec_rows([_entry(BASE, SPEC + "### Requirement: Lock\nLocks.\n### Требование: Fax\n#### Scenario: Five\n- WHEN x\n")])[0]
    assert next(row for row in rows if row["name"] == "Lock")["scenarios"] == []


def test_a_space_before_a_heading_is_said_as_a_space() -> None:
    [line] = [line for line in _applied(SPEC + " ### Requirement: Lock\n" + LOCK) if "не прочитано" in line]
    assert "пробел в начале строки" in line


def test_a_requirement_below_a_heading_of_the_second_level_is_read() -> None:
    spec = SPEC + "## Requirement: Lock\n" + LOCK + "### Requirement: Next\nNext.\n" + SCENARIO
    assert "Next" in [row["name"] for row in build_context._openspec_rows([_entry(BASE, spec)])[0]]


def test_a_scenario_of_another_level_is_named_and_stays_in_its_requirement() -> None:
    entries = [_entry(BASE, SPEC + "### Requirement: Lock\nLocks.\n### Scenario: Five\n- WHEN x\n")]
    rows, warnings = build_context._openspec_rows(entries)
    assert "- WHEN x" in rows[-1]["text"] and any("сценарий пишется «#### Scenario: <имя>»" in line for line in warnings)


@pytest.mark.parametrize("spec", [SPEC + "## Limits\n- A password SHALL be short.\n", SPEC.replace("## Requirements\n", "## Requirements\nEvery answer has a code.\n"),
                                  SPEC + "## Ограничения\nПароль должен быть коротким.\n"], ids=["a rule in another section", "before the first requirement", "in Russian"])
def test_a_rule_of_no_requirement_is_named(spec: str) -> None:
    [line] = [line for line in _applied(spec) if "не прочитано" in line]
    assert "текст вне требований" in line


@pytest.mark.parametrize("spec", ["## Purpose\nThe area SHALL keep owners.\n" + SPEC, "## Назначение\nСервис должен хранить владельцев.\n" + SPEC, "# owners\n\nAbout owners.\n" + SPEC, SPEC + "## Notes\nSee the wiki.\n"])
def test_a_text_that_sets_no_rule_is_not_named(spec: str) -> None:
    assert not [line for line in _applied(spec) if "не прочитано" in line]


def test_a_requirement_in_a_comment_is_named_and_not_taken() -> None:
    spec = SPEC + "<!--\n### Requirement: Draft\nNot agreed.\n" + SCENARIO + "-->\n"
    rows, warnings = build_context._openspec_rows([_entry(BASE, spec)])
    assert not any("Not agreed" in row["text"] for row in rows) and any("Draft» (требование в комментарии)" in line for line in warnings)


@pytest.mark.parametrize(("before", "kind"), [("Пример: <!--\n", "comment"), ("### Requirement: Fax <!--\n", "comment"), ("Знак `<!--` открывает комментарий.\n", "requirement"),
                                               ("Пример <!-- закрыт --> здесь.\n", "requirement"), ("```\nПример: <!--\n```\n", "requirement")])
def test_a_comment_begun_after_words_holds_no_requirement(before: str, kind: str) -> None:
    text = "## REMOVED Requirements\n" + before + "### Requirement: A\n-->\n### Requirement: Z\n"
    found = [(item.kind, item.name) for item in openspec_headings.headings(text) if item.name in ("A", "Z")]
    assert found == [(kind, "A"), ("requirement", "Z")]
    assert [item.kind for item in openspec_headings.headings(text) if item.name.startswith("Fax")] == ["requirement"] * ("Fax" in before)


@pytest.mark.parametrize("body", ["- Fax\n", "- No Fax\n", "- Нет Fax\n", "- Requirement: Fax\n", "### Fax\n", "### Requirement: Create\n### Fax\n"])
def test_a_removal_that_is_not_read_stops(body: str) -> None:
    cause, said = _cause(delta=SEARCH + REMOVED + body)
    assert cause == "removed-unread" and "Fax" in said and ADD in said


@pytest.mark.parametrize("body", ["", "None\n", "- Нет.\n", "---\n", "<!-- nothing -->\n", "### Requirement: Fax\n**Reason**: old\n### Migration\nMail.\n",
                                  "Нет удалённых требований.\n", "Ничего не удаляется.\n", "- No requirements removed.\n", "Удалений нет.\n", "Не применимо\n", "No changes\n"])
def test_a_removal_that_names_nothing_or_all_goes_on(body: str) -> None:
    assert not [line for line in _applied(delta=SEARCH + REMOVED + body) if "не прочитано" in line]


@pytest.mark.parametrize("heading", ["##REMOVED Requirements", "# REMOVED Requirements", "### Removed Requirements", "## REMOVED Requirements:", f"##{NBSP}REMOVED Requirements", "## REMOVED"])
def test_a_section_of_a_delta_almost_by_the_form_stops(heading: str) -> None:
    cause, said = _cause(delta=SEARCH + heading + "\n### Requirement: Fax\n**Reason**: old\n")
    assert cause == "odd-section" and "REMOVED" in said.upper()


def test_a_second_rename_that_is_not_read_stops() -> None:
    delta = "## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Mail`\n- FROM: Create\n- TO: Make\n"
    assert _cause(delta=delta)[0] == "unpaired-rename"


OPEN = "```json\n{}\n### Requirement: Lost\nLost.\n" + SCENARIO


@pytest.mark.parametrize("below", ["```json\n{}\n```\n", "```\n{}\n```\n"], ids=["the next block has a word", "a fence is left over"])
def test_a_requirement_swallowed_by_a_block_of_code_stops(below: str) -> None:
    cause, said = _cause(SPEC + OPEN + below)
    assert cause == "swallowed" and "Lost" in said


def test_an_example_of_a_specification_in_a_block_is_no_loss() -> None:
    assert not [line for line in _applied(SPEC + "```markdown\n### Requirement: Inside\n```\n\n```json\n{}\n```\n") if "не прочитано" in line]


def test_the_stop_comes_before_any_run_with_a_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, ADD, SEARCH + REMOVED + "- Fax\n")
    stop = _scan(project, monkeypatch, DOCS, expect=2)
    assert stop["reason"] == "OPENSPEC_SOURCE_CONFLICT" and "### Requirement: <имя из spec.md>" in stop["fix"] and not (project / ".pilot-runs").exists()


def test_a_file_of_a_change_under_another_name_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, "openspec/changes/add-search/specs/pay.md", SEARCH)
    assert any("add-search/specs/pay.md" in line and "spec.md" in line for line in _scan(project, monkeypatch, DOCS)["warnings"])


def test_a_run_written_by_the_headings_of_0_11_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    old, compose = openspec_headings.LEGACY_0_11, build_context._openspec_rows
    with monkeypatch.context() as then:
        then.setattr(build_context, "_openspec_rows", lambda *args, **more: compose(*args, **{**more, "legacy": old}))
        scan, _answer = _run(tmp_path, monkeypatch, capsys, spec=SPEC + "### Требование: Lock\n" + LOCK)
        root = Path(scan["run_root"])
        merged = _merged(root, scan["attempt_id"], capsys)
    assert any("Five" in mark for mark in _marks(merged))
    state = pilot_state.derive_state(root)
    [digest] = [event["artifact_digest"] for event in state["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"]
    assert pilot_state.read_model_stage_artifact(root, scan["attempt_id"], "context-marker:baseline", digest)["artifact"] == merged


@pytest.mark.parametrize(("title", "then", "said"), [("Found by a part", "итог", False), ("открыт!", "другой итог", False), ("Found by a part", "другой итог", True)],
                         ids=["the same steps under a new name", "the same name but for a letter and a sign", "gone"])
def test_a_scenario_that_only_changed_its_name_is_not_dropped(title: str, then: str, said: bool) -> None:
    def requirement(name: str, end: str) -> str:
        return f"### Requirement: Create\nA card.\n\n#### Scenario: {name}\n- **WHEN** открыт\n- **THEN** {end}\n\n"

    lines = build_context._openspec_rows([_entry(BASE, "## Requirements\n" + requirement("Открыт", "итог")), _entry(ADD, "## MODIFIED Requirements\n" + requirement(title, then))])[1]
    assert any("убрало сценарии" in line for line in lines) is said


def test_a_dropped_scenario_that_reads_as_a_secret_is_not_shown() -> None:
    line = openspec_scope.dropped_line([("password: gapsecret99", ["password: gapsecret98", "Five"])])
    assert "gapsecret" not in line and "«(строка скрыта)», «Five» (требование «(строка скрыта)»)" in line


@pytest.mark.parametrize(("before", "between", "kind"), [
    ("Убрать знак <!-- из имён.\n", "```mermaid\nA --> B\n```\n", "requirement"),  # a word of the text: an arrow below closes nothing
    ("Убрать знак <!-- из имён.\n", "Ввод --> вывод.\n", "requirement"),
    ("Убрать знак <!-- из имён.\n", "<!-- заметка -->\n", "requirement"),
    # as before: the comment of a line it begins, and the one that a line ends with
    ("<!-- черновик\n", "-->\n", "comment"),
    ("<!--\n", "-->\n", "comment"),
    ("Пример: <!--\n", "-->\n", "comment"),
    ("Пример: <!--   \n", "-->\n", "comment"),
    ("Знак `<!--`\n", "-->\n", "requirement"),
], ids=["an arrow of mermaid", "an arrow of the text", "a comment below", "a comment with words", "a comment alone", "begun at the end of a line", "blanks after it", "between backticks"])
def test_a_sign_of_a_comment_with_words_after_it_takes_no_requirement(before: str, between: str, kind: str) -> None:
    text = "## ADDED Requirements\n" + before + "### Requirement: A\nThe system SHALL a.\n" + between + "### Requirement: Z\n"
    found = [(item.kind, item.name) for item in openspec_headings.headings(text) if item.name in ("A", "Z")]
    assert found == [(kind, "A"), ("requirement", "Z")]


PAIR = "- FROM: `### Requirement: A`\n- TO: `### Requirement: B`\n"


@pytest.mark.parametrize(("body", "pairs"), [
    ("<!--\n" + PAIR + "-->\n", []),  # an example in a comment renames nothing
    ("<!-- пример\n" + PAIR + "-->\n", []),
    (PAIR, [("FROM", "A"), ("TO", "B")]),  # as before
    ("<!-- пример -->\n" + PAIR, [("FROM", "A"), ("TO", "B")]),
    ("<!--\n" + PAIR, [("FROM", "A"), ("TO", "B")]),  # a comment no line closes is none
], ids=["in a comment", "in a comment with words", "plain", "below a comment", "never closed"])
def test_a_renaming_in_a_comment_renames_nothing(body: str, pairs: list[tuple[str, str]]) -> None:
    text = "## RENAMED Requirements\n" + body
    assert openspec_headings.renames(text, openspec_headings.headings(text), 0) == pairs


@pytest.mark.parametrize(("body", "kind"), [
    ("<!-- черновик\n### Requirement: A\n```mermaid\nA --> B\n```\n", "requirement"),  # the arrow of a diagram closes no comment: the comment has no end
    ("<!--\n```\n### Requirement: A\n```\n-->\n", None),  # as before: a comment around a block of code
    ("<!--\n```mermaid\nA\n```\n### Requirement: A\n-->\n", "comment"),
], ids=["an arrow of mermaid alone", "a block in a comment", "a requirement after a block in a comment"])
def test_a_comment_is_closed_by_a_line_outside_the_blocks_of_code(body: str, kind: str | None) -> None:
    text = "## ADDED Requirements\n" + body + "### Requirement: Z\n"
    found = [(item.kind, item.name) for item in openspec_headings.headings(text) if item.name in ("A", "Z")]
    assert found == ([(kind, "A")] if kind else []) + [("requirement", "Z")]
