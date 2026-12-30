"""Every place of a specification of OpenSpec that looks like a requirement is read or named, and the ones that are not read are counted; the words beside the requirements are none."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers_project import ADD, ADDED, BASE, SPEC, csv_project, openspec_project, write_source
from tests.helpers_run import csv_scan, openspec_scan
from tests.test_openspec_change_only import _entry
from tools import build_context, model_steps, run_journal, run_pipeline, set_trust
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
    "a heading before the first section": ("### Overview\nSee the wiki.\n" + SPEC, "", [f"{BASE}:1 — не прочитано: строка 1 «### Overview» (требование пишется {NAMED})"]),
    "a subsection of another section of a file without requirements": ("# visits\n\n## Обзор\n### Запись\nЗдесь о визитах.\n", "", []),
    "a specification of the sentence of Purpose only": ("## Purpose\nThe system SHALL keep owners.\n", "", []),
    "a small must beside the requirements": (SPEC + "## Notes\nYou must see the wiki.\n", "", []),
    "a whole specification in a block of code": (ABOUT + "```markdown\n## Requirements\n### Requirement: Inside\nX SHALL y.\n```\n", "", []),
    "a header of a table": ("## Requirements\n\n| Name | Rule |\n|---|---|\n" + SPEC.split("## Requirements\n", 1)[1], "", [_loose(3, "| Name | Rule |")]),
    "two requirements": (SPEC + "\n### Requirement: Print\nThe system SHALL fax.\n\n" + SCENARIO, "", []),
    "a requirement with two scenarios": (SPEC + "#### Scenario: Again\n- WHEN x\n- THEN y\n", "", []),
    "a list under a requirement": (SPEC + "\n### Requirement: Print\nThe system SHALL fax:\n- the name\n- the number\n\n" + SCENARIO, "", []),
    "a table under a requirement": (SPEC + "\n### Requirement: Print\nThe system SHALL answer:\n\n| Code | Words |\n|---|---|\n| 400 | must be a number |\n\n" + SCENARIO, "", []),
    "a block of code under a requirement": (SPEC + "\n### Requirement: Print\nThe system SHALL answer.\n```json\n{\"must\": 1}\n```\n" + SCENARIO, "", []),
    "bold words of a scenario": (SPEC + "\n### Requirement: Print\nThe system SHALL fax.\n#### Scenario: Sent\n- **GIVEN** a number\n- **WHEN** sent\n- **THEN** it SHALL arrive\n- **AND** nothing else\n", "", []),
    "a requirement said in Russian": (SPEC + "\n### Requirement: Факсы\nСервис SHALL отправлять факс. Номер обязателен.\n\n" + SCENARIO, "", []),
    "a Purpose of two paragraphs": ("## Purpose\nOwners and their pets.\n\nSee the wiki for the model.\n" + SPEC, "", []),
    "links beside the requirements": (SPEC + "## References\n- [the wiki](https://example.test/owners)\n- the board of the team\n", "", []),
    "a table of the history": (SPEC + "## History\n| Version | Date |\n|---|---|\n| 1 | 01.02 |\n", "", []),
    "a line between requirements": (SPEC + "\n---\n\n### Requirement: Print\nThe system SHALL fax.\n\n" + SCENARIO, "", []),
    "a comment of no requirement": (SPEC + "<!-- reviewed by the team -->\n", "", []),
    "an empty section": (SPEC + "## Notes\n", "", []),
    "a mark of the order of bytes and the line ends of Windows": (chr(0xFEFF) + SPEC.replace("\n", "\r\n"), "", []),
    "a change of two requirements": (SPEC, ADDED + "### Requirement: Telex\nThe system SHALL telex.\n\n" + SCENARIO, []),
    "a change that rewrites a requirement": (SPEC, ADDED.replace("## ADDED", "## MODIFIED").replace("Search", "Create"), []),
    "a change with a title": (SPEC, "# owners, the next step\n\n" + ADDED, []),
    "an intro with a small word of a rule": (SPEC.replace("## Requirements\n", "## Requirements\nРаздел следует читать вместе со словарём.\n"), "", [_loose(2, "Раздел следует читать вместе со словарём.")]),
    "an intro that says must in small letters": (SPEC.replace("## Requirements\n", "## Requirements\nEach requirement below must be read with the glossary.\n"), "",
                                                 [_loose(2, "Each requirement below must be read with the glossary.")]),
    "an intro of a change with a word of need": (SPEC, ADDED.replace("## ADDED Requirements\n", "## ADDED Requirements\nНеобходимо для задачи поиска.\n"),
                                                 [f"{ADD}:2 — не прочитано: строка 2 «Необходимо для задачи поиска.» (текст вне требований, кейсов по нему не будет)"]),
    "an intro that forbids beside requirements": (SPEC.replace("## Requirements\n", "## Requirements\nУдалять владельца запрещено, менять номер нельзя.\n"), "",
                                                  [_loose(2, "Удалять владельца запрещено, менять номер нельзя.")]),
    "a small must in Purpose of a file without requirements": ("## Purpose\nAbout.\n\nThe system must keep owners.\n", "", []),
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
    "a change, a heading of prose": (SPEC, ADDED + "### Lock\nLocks hold.\n", 1, "«### Lock»"),
    "the fourth level under a requirement without a scenario": ("## Requirements\n\n### Requirement: A\nThe system SHALL a.\n\n#### Requirement: B\nThe system SHALL b.\n", "", 1, "«#### Requirement: B»"),
    "the first level": (ABOUT + _block("# Requirement: Lock"), "", 1, "«# Requirement: Lock»"),
    "the sixth level": (ABOUT + _block("###### Requirement: Lock"), "", 1, "«###### Requirement: Lock»"),
    "an item of a list that calls itself": (SPEC + "## Notes\n- Requirement: Lock\n", "", 1, "«- Requirement: Lock»"),
    "a bold item that calls itself": (SPEC + "## Notes\n- **Requirement: Lock**\n", "", 1, "«- **Requirement: Lock**»"),
    "a number after the word, in Russian": (SPEC + "## Notes\nТребование 3: замок\n", "", 1, "«Требование 3: замок»"),
    "a number after the word": (SPEC + "## Notes\nRequirement 2: lock\n", "", 1, "«Requirement 2: lock»"),
    "headings of a file without requirements": ("# visits\n\n### Запись на визит\nВладелец записывает питомца.\n\n### Отмена визита\nВладелец отменяет визит.\n", "", 2, "«### Отмена визита»"),
    "headings of prose under Requirements": ("## Requirements\n\n### Запись на визит\nВладелец записывает.\n\n### Отмена визита\nВладелец отменяет.\n", "", 2, "«### Отмена визита»"),
    "a subsection of notes under Requirements": (SPEC + "### Notes\nSee the wiki.\n", "", 1, "«### Notes»"),
    "a list of small must and shall": ("## Requirements\n\n- A pet must have a name.\n- A pet shall have an owner.\n", "", 2, "«- A pet shall have an owner.»"),
    "a list of what is forbidden": ("## Requirements\n\n- Двойной вход запрещено оставлять открытым.\n- Удаление чужой записи запрещается.\n- Менять номер нельзя.\n", "", 3, "«- Менять номер нельзя.»"),
    "a row of a table that forbids": ("## Requirements\n\n| Что | Правило |\n|---|---|\n| Номер | нельзя менять |\n", "", 1, "«| Номер | нельзя менять |»"),
    "paragraphs of a section that holds no requirement": ("## Requirements\n\nИмя питомца обязательно.\n\nВес питомца необходимо хранить.\n\nУдалять питомца нельзя.\n\nA pet must have a name.\n", "", 4, "«Удалять питомца нельзя.»"),
    "paragraphs of a file without sections": ("# pets\n\nA pet must have a name.\n\nA pet shall have an owner.\n", "", 2, "«A pet shall have an owner.»"),
    "a list of Russian words": ("## Requirements\n\n- Имя обязательно.\n- Врач обязан ответить.\n- Вес необходимо хранить.\n- Пол следует указывать.\n- Код требуется.\n", "", 5, "«- Код требуется.»"),
    "a table of Russian words": ("## Requirements\n\n| Поле | Правило |\n|---|---|\n| Имя | обязано быть |\n| Вес | обязательно |\n", "", 2, "«| Вес | обязательно |»"),
    "an introductory sentence with «должна»": ("## Requirements\n\nНиже то, что должна уметь система.\n" + SPEC.split("## Requirements\n", 1)[1], "", 1, "«Ниже то, что должна уметь система.»"),
    "a scenario of any words of no requirement": ("## Requirements\n\n#### Вход без пароля\n- WHEN a\n- THEN b\n", "", 1, "«#### Вход без пароля»"),
    "items with letters": ("## Requirements\n\na) A vet SHALL have a name.\nb) A vet SHALL have a phone.\n", "", 2, "«b) A vet SHALL have a phone.»"),
    "numbered items without blank lines": ("## Requirements\n\nR-1. A SHALL x.\nR-2. B SHALL y.\n", "", 2, "«R-2. B SHALL y.»"),
    "a paragraph of two lines is one place": ("## Requirements\n\nA SHALL x.\nB SHALL y.\n", "", 1, "«A SHALL x.»"),
    "a section ends a paragraph": (ABOUT + "## Limits\nA SHALL x.\n## Rules\nB SHALL y.\n", "", 2, "«B SHALL y.»"),
    "text after a requirement in a comment": ("## Requirements\n\n<!--\n### Requirement: Draft\n-->\nThe system SHALL x.\n", "", 1, "«The system SHALL x.»"),
    "a heading with a scenario without SHALL, beside the requirements": (SPEC + "## Notes\n### Lock\n#### Scenario: s\n- WHEN a\n", "", 1, "«### Lock»"),
}


@pytest.mark.parametrize(("spec", "delta", "count", "words"), list(UNREAD.values()), ids=list(UNREAD))
def test_a_place_that_looks_like_a_requirement_is_named_and_counted(spec: str, delta: str, count: int, words: str) -> None:
    entries = _composed(spec, delta)
    assert _places(entries) == count and words in "; ".join(_unread(entries))


def test_a_requirement_of_the_fourth_level_is_no_scenario_of_the_one_above() -> None:
    rows = build_context._openspec_rows(_composed(SPEC + _block("#### Requirement: Lock")))[0]
    assert [name for row in rows for name, _line in row["scenarios"]] == ["Ok", "Ok"] and not any("Lock" in row["text"] for row in rows)


@pytest.mark.parametrize("scenario", ["#### Scenario: Saved", "#### Вход без пароля"])
def test_a_scenario_of_no_requirement_is_named_once_and_in_its_own_words(scenario: str) -> None:
    assert _unread(_composed(f"## Requirements\n\n{scenario}\n- WHEN a\n- THEN b\n")) == [f"{BASE}:3 — не прочитано: строка 3 «{scenario}» (сценарий без требования над ним)"]


@pytest.mark.parametrize("mark", ["base", "context"])
def test_the_base_and_the_neighbours_of_a_change_have_no_place_counted(mark: str) -> None:
    assert _places([_entry(BASE, "## Requirements\n\n1. A SHALL x.\n", **{mark: True})]) == 0


def test_a_place_on_the_last_line_of_a_section_is_of_it_and_one_outside_is_not() -> None:
    spec = "## Requirements\n\n1. A SHALL x.\n2. B SHALL y.\n3. C SHALL z.\n"
    assert _places([_entry(BASE, spec, ranges=[(1, 4)])]) == 2


def test_of_a_section_docs_names_only_its_places_are_said() -> None:
    spec = "## Requirements\n\n1. A SHALL x.\n\nwords\n## Later\n2. B SHALL y.\n"
    assert _unread([_entry(BASE, spec, section="Requirements", ranges=[(1, 5)])]) == [_loose(3, "1. A SHALL x.")]


FINE = {"acceptance": {"outcome": "ACCEPTED_WHOLE"}, "reviewer_isolation_state": "verified", "review_canaries": {"status": "ALL_CAUGHT", "seeded": 4, "caught": 4}}
EMPTY = {"source_requirements": [], "source_to_canonical_mappings": [], "test_cases": []}


def test_a_change_that_has_its_requirements_under_the_fourth_level_only_is_refused() -> None:
    with pytest.raises(build_context.RequirementConflict) as refused:
        build_context._openspec_rows(_composed(SPEC, "## ADDED Requirements\n#### Requirement: Lock\nThe system SHALL lock.\n"))
    assert refused.value.code == "OPENSPEC_SOURCE_CONFLICT"


def test_a_set_with_every_place_read_is_said_to_have_every_case() -> None:
    assert set_trust.covered(FINE) and set_trust.said(set_trust.reasons(FINE, EMPTY), FINE["review_canaries"])[1].endswith("у каждого требования есть кейс")


def _rows(*lines: int, **words: str) -> list[dict]:
    return [{"line": line, "kind": "loose", **({"words": words[f"w{line}"]} if f"w{line}" in words else {})} for line in lines]


def _rows(*lines: int) -> list[dict]:
    return [{"line": line, "kind": "loose"} for line in lines]


@pytest.mark.parametrize(("unread", "words"), [
    ({"a/spec.md": _rows(3), "b/spec.md": _rows(4, 9)}, "в файлах OpenSpec не прочитано мест, похожих на требование: 3, кейсов по ним нет (a/spec.md — строка 3; b/spec.md — строки 4, 9)"),
    ({"a/spec.md": _rows(*range(1, 13))}, "в файлах OpenSpec не прочитано мест, похожих на требование: 12, кейсов по ним нет (a/spec.md — строки 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 и ещё 2)"),
    ("unknown", "непрочитанные места в файлах OpenSpec в этом прогоне не считались: прогон начат прежней версией пакета, новый прогон их посчитает"),
], ids=["two files", "more lines than are listed", "not known"])
def test_a_place_that_is_not_read_keeps_the_words_of_every_requirement_out(unread, words: str) -> None:
    facts = {**FINE, "openspec_unread": unread}
    said = set_trust.said(set_trust.reasons(facts, EMPTY), facts["review_canaries"])
    assert not set_trust.covered(facts) and said == (set_trust.LOOK, words)


PETS = "openspec/specs/pets/spec.md"
TWO_PLACES = "## Requirements\n\n1. A pet SHALL have a name.\n2. A pet SHALL have an owner.\n"


def _report(project: Path, scan: dict) -> dict:
    write_report(project, Path(scan["run_root"]).name)
    return json.loads((Path(scan["run_root"]) / "report.json").read_text(encoding="utf-8"))


def _kept(report: dict) -> dict[str, list[int]]:
    return {path: [row["line"] for row in rows] for path, rows in report["openspec_unread"].items()}


def _manifest(scan: dict) -> dict:
    return json.loads((Path(scan["run_root"]) / "run-manifest.json").read_text(encoding="utf-8"))


def _scanned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pets: str) -> tuple[dict, dict]:
    """``(the answer of scan, the report of the run)`` of a project of two areas, the second written as *pets*."""
    project = openspec_project(tmp_path)
    write_source(project, PETS, pets)
    scan = openspec_scan(project, monkeypatch, ["openspec/specs"])
    return scan, _report(project, scan)


def test_the_scan_says_how_many_places_are_not_read_and_the_report_keeps_the_files_and_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan, report = _scanned(tmp_path, monkeypatch, "## Requirements\n\n1. A pet SHALL have a name.\n2. A pet SHALL have an owner.\n")
    said = scan["human_summary"]
    assert "не прочитано мест, похожих на требование: 2, кейсов по ним не будет" in said and f"{PETS}:3 — не прочитано: строка 3" in said and "2. A pet SHALL have an owner." in said
    assert report["openspec_unread"] == _manifest(scan)["openspec_unread"] == {PETS: [{"line": 3, "kind": "loose"}, {"line": 4, "kind": "loose"}]} and not set_trust.covered(report)
    said = set_trust.said(set_trust.reasons(report, EMPTY), {})[1]
    left = said + json.dumps(report, ensure_ascii=False) + (Path(scan["run_root"]) / "report.md").read_text(encoding="utf-8")  # the report leaves the machine: no words of a document
    assert f"{PETS} — строки 3, 4)" in said and "A pet SHALL" not in left


def test_a_section_docs_names_has_its_places_counted_at_scan_and_in_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = openspec_project(tmp_path)
    write_source(project, PETS, "## Requirements\n\n1. A pet SHALL have a name.\n\n## Later\n\n2. A pet SHALL have an owner.\n")
    scan = openspec_scan(project, monkeypatch, [f"{PETS}#Requirements"])
    assert "не прочитано мест, похожих на требование: 1, кейсов по ним не будет" in scan["human_summary"] and "1. A pet SHALL have a name." in scan["human_summary"]
    assert _kept(_report(project, scan)) == {PETS: [3]}


@pytest.mark.parametrize("after", [TWO_PLACES + "\n", SPEC, None], ids=["a blank line added", "rewritten whole", "removed"])
def test_the_number_is_of_the_run_whatever_becomes_of_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after: str | None) -> None:
    scan, _before = _scanned(tmp_path, monkeypatch, TWO_PLACES)
    project = tmp_path / "project"
    (project / PETS).unlink() if after is None else write_source(project, PETS, after)
    assert _kept(_report(project, scan)) == {PETS: [3, 4]}


def test_a_run_that_has_no_record_of_the_places_does_not_say_every_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made = run_journal.create_scan_run
    monkeypatch.setattr(run_journal, "create_scan_run", lambda *given: made(*given[:6]))  # as a package before this one made it
    _scan, report = _scanned(tmp_path, monkeypatch, SPEC)
    assert report["openspec_unread"] == "unknown" and not set_trust.covered(report)


def test_a_record_that_cannot_be_read_is_not_known_and_not_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan, _report_of_it = _scanned(tmp_path, monkeypatch, SPEC)

    def broken(_root: Path) -> dict:
        raise OSError("the file is taken")

    monkeypatch.setattr(model_steps, "read_run", broken)
    assert model_steps.openspec_unread_places(Path(scan["run_root"]), "0" * 32) == "unknown"


def test_a_run_of_a_defect_has_no_record_and_says_nothing_of_places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    write_source(project, PETS, TWO_PLACES)
    write_source(project, "tasks/BUG-1.md", "# BUG-1\n\nThe name of a pet is lost on save.\n")
    code, scan = csv_scan(project, monkeypatch, cases=None, defect="tasks/BUG-1.md", docs=["openspec/specs"])
    assert code == 0, scan
    assert "openspec_unread" not in _manifest(scan) and "openspec_unread" not in _report(project, scan) and "не прочитано мест" not in scan.get("human_summary", "")


def test_a_file_docs_does_not_name_has_no_place_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = openspec_project(tmp_path)
    write_source(project, PETS, TWO_PLACES)
    assert "openspec_unread" not in _report(project, openspec_scan(project, monkeypatch, [BASE]))


def test_a_run_of_no_file_of_openspec_has_no_record_and_says_what_it_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = openspec_project(tmp_path)
    write_source(project, "docs/spec.md", "# Spec\n\nREQ-1 The system SHALL answer.\n")
    scan = openspec_scan(project, monkeypatch, ["docs/spec.md"])
    assert "openspec_unread" not in _manifest(scan) and "openspec_unread" not in _report(project, scan) and "human_summary" not in scan


def test_a_run_of_a_csv_alone_counts_no_place_of_openspec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path)
    write_source(project, PETS, TWO_PLACES)
    code, scan = csv_scan(project, monkeypatch)
    assert code == 0 and "openspec_unread" not in _report(project, scan) and "не прочитано мест" not in scan.get("human_summary", "")


def test_a_check_of_a_document_says_the_places_beside_its_own_words_and_promises_no_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = openspec_project(tmp_path)
    write_source(project, PETS, TWO_PLACES)
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = SimpleNamespace(project=str(project), module=None, target=None, docs=["openspec/specs"], profile="cases-only-v1", new_run=True, cases=None, check="doc")
    assert run_pipeline.cmd_scan(args) == 0, printed[-1]
    said = printed[-1]["human_summary"]
    assert said.startswith("Проверяю документ") and "не прочитано мест, похожих на требование: 2." in said and "кейсов по н" not in said


def test_a_scan_of_a_specification_read_whole_says_nothing_of_places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan, report = _scanned(tmp_path, monkeypatch, SPEC)
    assert "human_summary" not in scan and "openspec_unread" not in report
