"""Every place of a specification of OpenSpec that looks like a requirement is read or named, and the ones that are not read are counted; the words beside the requirements are none."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import ADD, ADDED, BASE, SPEC, openspec_project, write_source
from tests.helpers_run import openspec_scan
from tests.test_openspec_change_only import _entry
from tools import build_context, set_trust
from tools.run_report import write_report

SCENARIO = "#### Scenario: Ok\n- WHEN x\n- THEN y\n"
ABOUT = "## Purpose\nAbout.\n\n"
NAMED = "«### Requirement: <имя>»"


def _composed(spec: str, delta: str = "") -> list[dict]:
    return [_entry(BASE, spec), *([_entry(ADD, delta)] if delta else [])]


def _unread(entries: list[dict]) -> list[str]:
    return [line for line in build_context._openspec_rows(entries)[1] if "не прочитано" in line]


def _places(entries: list[dict]) -> int:
    found = getattr(build_context, "openspec_places", lambda _entries: {})(entries)  # a package before this had no count
    return sum(map(len, found.values()))


def _loose(line: int, *words: str) -> str:
    rows = ", ".join(f"строка {line + index} «{text}»" for index, text in enumerate(words))
    return f"{BASE}:{line} — не прочитано: {rows} (текст вне требований, кейсов по нему не будет)"


# what stays as it was: the lines said (to the byte) and no place counted
ORDINARY = {
    "a valid specification": (SPEC, "", []),
    "a valid change": (SPEC, ADDED, []),
    "a removal with its reason": (SPEC, ADDED + "## REMOVED Requirements\n### Requirement: Fax\n**Reason**: old\n", []),
    "the sentence of Purpose": ("## Purpose\nThe area SHALL keep owners.\n" + SPEC, "", []),
    "the sentence of Purpose in Russian": ("## Назначение\nСервис должен хранить владельцев.\n" + SPEC, "", []),
    "words about the area": ("# owners\n\nAbout owners.\n" + SPEC, "", []),
    "a note": (SPEC + "## Notes\nSee the wiki.\n", "", []),
    "a heading of the plural": ("# Requirements: fastapi\n\n## Purpose\nAbout.\n" + SPEC, "", []),
    "a line of the plural": (SPEC + "## Notes\nRequirements:\n- see the wiki\n", "", []),
    "a scenario under any words": (SPEC + "#### Вход\n- WHEN x\n", "", []),
    "an example in a block of code": (SPEC + "```\n### Requirement: Inside\nX SHALL y.\n```\n", "", []),
    "the rules of the tests beside the requirements": ("## Назначение и границы\nРасхождение должно остаться дефектом.\n## Условия\nТесты должны быть изолированы.\n" + SPEC, "",
                                                        [f"{BASE}:2 — не прочитано: строка 2 «Расхождение должно остаться дефектом.», строка 4 «Тесты должны быть изолированы.» (текст вне требований, кейсов по нему не будет)"]),
    "an open question": (SPEC + "## Открытые вопросы\n- Вопрос 1. Ответ 500. Что должны вернуть?\n", "", [_loose(13, "- Вопрос 1. Ответ 500. Что должны вернуть?")]),
    "words before the first requirement": (SPEC.replace("## Requirements\n", "## Requirements\nEvery answer has a code.\n"), "", [_loose(2, "Every answer has a code.")]),
    "a requirement in a comment": (SPEC + "<!--\n### Requirement: Draft\nNot agreed.\n" + SCENARIO + "-->\n", "",
                                   [f"{BASE}:13 — не прочитано: строка 13 «### Requirement: Draft» (требование в комментарии)"]),
    "a subsection of notes": (SPEC + "### Notes\nSee the wiki.\n", "", [f"{BASE}:12 — не прочитано: строка 12 «### Notes» (требование пишется {NAMED})"]),
    "a scenario of another level": (SPEC + "##### Scenario: Deep\n- WHEN x\n", "", [f"{BASE}:12 — не прочитано: строка 12 «##### Scenario: Deep» (сценарий пишется «#### Scenario: <имя>»)"]),
    "an empty scenario": (SPEC + "#### Scenario: Nothing\n", "", [f"{BASE}:12 — не прочитано: строка 12 «#### Scenario: Nothing» (пустой сценарий, под ним ни строки)"]),
}


@pytest.mark.parametrize(("spec", "delta", "said"), list(ORDINARY.values()), ids=list(ORDINARY))
def test_an_ordinary_input_is_said_as_before_and_counts_no_place(spec: str, delta: str, said: list[str]) -> None:
    entries = _composed(spec, delta)
    assert _unread(entries) == said and _places(entries) == 0


def _block(heading: str, scenario: str = "#### Scenario: s") -> str:
    return f"{heading}\nThe system SHALL answer.\n\n{scenario}\n- WHEN a\n- THEN b\n\n"


# the places that look like a requirement and are not read: their number, and the words of one of them
UNREAD = {
    "a requirement of the fourth level under another": (SPEC + _block("#### Requirement: Lock"), "", 1, "«#### Requirement: Lock»"),
    "no section of requirements, the fourth level": (ABOUT + "".join(_block(f"#### Requirement: N{n}", "##### Scenario: s") for n in range(3)), "", 3, "«#### Requirement: N2»"),
    "no section of requirements, the second level": (ABOUT + "".join(_block(f"## Requirement: N{n}", "### Scenario: s") for n in range(2)), "", 2, "«## Requirement: N1»"),
    "no section of requirements, the fifth level": (ABOUT + _block("##### Requirement: Lock"), "", 1, "«##### Requirement: Lock»"),
    "bold words": (ABOUT + _block("**Requirement: Lock**"), "", 1, "«**Requirement: Lock**»"),
    "plain words": (ABOUT + _block("Requirement: Lock"), "", 1, "«Requirement: Lock»"),
    "a requirement in Russian": (SPEC + _block("### Требование: Lock"), "", 1, "«### Требование: Lock»"),
    "a heading with a scenario": (SPEC + _block("### R-1. Lock"), "", 1, "«### R-1. Lock»"),
    "a heading with a rule": (SPEC + "### Lock\nLocks SHALL hold.\n", "", 1, "«### Lock»"),
    "a scenario of no requirement": (ABOUT + "#### Lock\n\n##### Scenario: s\n- WHEN a\n- THEN b\n", "", 1, "«##### Scenario: s»"),
    "numbered lines": ("## Requirements\n\nR-1. A SHALL x.\n\nR-2. B SHALL y.\n\nR-3. C SHALL z.\n", "", 3, "«R-3. C SHALL z.»"),
    "rows of a table": ("## Requirements\n\n| Name | Rule |\n|---|---|\n| A | A SHALL x. |\n| B | B SHALL y. |\n", "", 2, "«| B | B SHALL y. |»"),
    "items of a list": ("## Requirements\n\n1. A SHALL x.\n2. B SHALL y.\n3. C SHALL z.\n", "", 3, "«3. C SHALL z.»"),
    "a list under Purpose, no section of requirements": (ABOUT + "- A SHALL x.\n- B SHALL y.\n", "", 2, "«- B SHALL y.»"),
    "a rule in another section": (SPEC + "## Limits\n- A password SHALL be short.\n", "", 1, "«- A password SHALL be short.»"),
    "a change, the fourth level": (SPEC, ADDED + _block("#### Requirement: Lock"), 1, "«#### Requirement: Lock»"),
}


@pytest.mark.parametrize(("spec", "delta", "count", "words"), list(UNREAD.values()), ids=list(UNREAD))
def test_a_place_that_looks_like_a_requirement_is_named_and_counted(spec: str, delta: str, count: int, words: str) -> None:
    entries = _composed(spec, delta)
    assert _places(entries) == count and words in "; ".join(_unread(entries))


def test_a_requirement_of_the_fourth_level_is_no_scenario_of_the_one_above() -> None:
    rows = build_context._openspec_rows(_composed(SPEC + _block("#### Requirement: Lock")))[0]
    assert [name for row in rows for name, _line in row["scenarios"]] == ["Ok", "Ok"] and not any("Lock" in row["text"] for row in rows)


FINE = {"acceptance": {"outcome": "ACCEPTED_WHOLE"}, "reviewer_isolation_state": "verified", "review_canaries": {"status": "ALL_CAUGHT", "seeded": 4, "caught": 4}}
EMPTY = {"source_requirements": [], "source_to_canonical_mappings": [], "test_cases": []}


def test_a_set_with_every_place_read_is_said_to_have_every_case() -> None:
    assert set_trust.covered(FINE) and set_trust.said(set_trust.reasons(FINE, EMPTY), FINE["review_canaries"])[1].endswith("у каждого требования есть кейс")


def test_a_place_that_is_not_read_keeps_the_words_of_every_requirement_out() -> None:
    facts = {**FINE, "openspec_unread": 16}
    said = set_trust.said(set_trust.reasons(facts, EMPTY), facts["review_canaries"])
    assert not set_trust.covered(facts) and said == (set_trust.LOOK, "в файлах OpenSpec не прочитано мест, похожих на требование: 16, кейсов по ним нет")


PETS = "openspec/specs/pets/spec.md"


def _scanned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pets: str) -> tuple[dict, dict]:
    """``(the answer of scan, the report of the run)`` of a project of two areas, the second written as *pets*."""
    project = openspec_project(tmp_path)
    write_source(project, PETS, pets)
    scan = openspec_scan(project, monkeypatch, ["openspec/specs"])
    write_report(project, Path(scan["run_root"]).name)
    return scan, json.loads((Path(scan["run_root"]) / "report.json").read_text(encoding="utf-8"))


def test_the_scan_says_how_many_places_are_not_read_and_the_report_keeps_the_number(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan, report = _scanned(tmp_path, monkeypatch, "## Requirements\n\n1. A pet SHALL have a name.\n2. A pet SHALL have an owner.\n")
    said = scan["human_summary"]
    assert "не прочитано мест, похожих на требование: 2, кейсов по ним не будет" in said and f"{PETS}:3 — не прочитано: строка 3" in said and "2. A pet SHALL have an owner." in said
    assert report["openspec_unread"] == 2 and not set_trust.covered(report)


def test_the_scan_counts_the_places_of_the_section_docs_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = openspec_project(tmp_path)
    write_source(project, PETS, "## Requirements\n\n1. A pet SHALL have a name.\n\n## Later\n\n2. A pet SHALL have an owner.\n")
    said = openspec_scan(project, monkeypatch, [f"{PETS}#Requirements"])["human_summary"]
    assert "не прочитано мест, похожих на требование: 1, кейсов по ним не будет" in said and "1. A pet SHALL have a name." in said


def test_a_scan_of_a_specification_read_whole_says_nothing_of_places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan, report = _scanned(tmp_path, monkeypatch, SPEC)
    assert "human_summary" not in scan and "openspec_unread" not in report
