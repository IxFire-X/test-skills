"""v0.11 В18, step 2: «проверь изменение» — a check of a document whose ``--docs`` name one change of OpenSpec asks the model one step more (``check:change``): where the
change contradicts the requirements that stand and what it does not say. The code checks the quotes against the specification, and counts the cases of the last accepted
run the change makes stale."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_canon import canonical_fixture
from tests.helpers_project import write_source
from tests.helpers_run import durable_status, marker_answer, openspec_scan, stage_call, step_events, write_slot
from tests.test_carry_flow import DOCUMENT, _lines, pack  # noqa: F401 — the fixtures of a real accepted and closed run of a plain document
from tests.test_check_page import _data
from tests.test_check_run import _command, _project, _scan
from tests.test_complement import source  # noqa: F401 — the fixture of an accepted and closed run of a change
from tests.test_sections import _closed_run
from tools import orchestrate_test_case_revision as revision
from tools import pilot_state, review_canaries, run_pipeline, stage_steps
from tools.context_marker_parts import plan

BASE = "openspec/specs/owners/spec.md"
CHANGE = "openspec/changes/add-search"
DELTA_PATH = f"{CHANGE}/specs/owners/spec.md"
DOCS = ("--check", "doc", "--docs", CHANGE)
STEP = "check:change"
BATCH = "context-marker:batch-001"
NO_CASES = "Принятых кейсов по этим требованиям в проекте нет — какие устареют, не считаю."


def _requirement(name: str, text: str, then: str = "stored") -> str:
    return f"### Requirement: {name}\n{text}\n#### Scenario: Ok\n- WHEN saved\n- THEN {then}\n"


SPEC = "## Requirements\n" + _requirement("Create", "The system SHALL create an owner.") + _requirement("Fax", "The system SHALL keep a fax number of an owner.") \
    + _requirement("List", "The system SHALL list at most 10 owners on a page.", "listed")
ADDED = "## ADDED Requirements\n" + _requirement("Search", "The system SHALL find every owner of a name on one page.", "listed")
MODIFIED = "## MODIFIED Requirements\n" + _requirement("Create", "The system SHALL create an owner without a name.")
REMOVED = "## REMOVED Requirements\n### Requirement: Fax\n"
DELTA = ADDED + MODIFIED + REMOVED


def _change_project(tmp_path: Path, delta: str = DELTA, spec: str = SPEC) -> Path:
    project = _project(tmp_path)
    for path, text in ((BASE, spec), (DELTA_PATH, delta), (f"{CHANGE}/proposal.md", "# Proposal\n\nSearch of owners.\n")):
        write_source(project, path, text)
    return project


def _marked(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    """A check of the change with its marking recorded: the requirements by code, the source by the model."""
    root = _scan(project, monkeypatch, *DOCS)
    for stage in ("context-marker:requirements", BATCH):
        code, told = stage_call(capsys, "prepare", root, stage)
        assert code == 0, told
    write_slot(root, BATCH, {"schema_version": "5.0.0", "stage": "context-marker", "warnings": [], "artifacts": {"source_code_and_diff": {"sources": ["src — наблюдение"]}}})
    code, told = stage_call(capsys, "submit", root, BATCH)
    assert code == 0, told
    return root


def _asked(root: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    code, told = stage_call(capsys, "prepare", root, STEP)
    assert code == 0, told
    return told["result"]


def _read(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    read = _asked(root, capsys)["read"]
    return Path(read["base"]).read_text(encoding="utf-8"), Path(read["change"]).read_text(encoding="utf-8")


def _against(requirement: str = "R03", quote: str = "list at most 10 owners on a page", why: str = "поиск отдаёт всех на одной странице") -> dict:
    return {"requirement": requirement, "quote": quote, "why": why}


def _item(number: int, contradicts: tuple[dict, ...] = (), not_said: tuple[str, ...] = ()) -> dict:
    return {"item": number, "contradicts": list(contradicts), "not_said": list(not_said)}


def _answer(contradicts: tuple[dict, ...] = (), not_said: tuple[str, ...] = ()) -> dict:
    return {"items": [_item(1, contradicts, not_said), _item(2)]}


def _submitted(root: Path, capsys: pytest.CaptureFixture[str], answer: object) -> tuple[int, dict]:
    _asked(root, capsys)
    write_slot(root, STEP, answer)
    return stage_call(capsys, "submit", root, STEP)


def _finished(root: Path, capsys: pytest.CaptureFixture[str], answer: object) -> tuple[str, dict]:
    code, told = _submitted(root, capsys, answer)
    assert code == 0, told
    code, done = _command(capsys, "finish", root)
    assert code == 0, done
    return done["human_summary"], _data((root / "check.html").read_bytes())


def _checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: object = None, delta: str = DELTA) -> tuple[str, dict]:
    return _finished(_marked(_change_project(tmp_path, delta), monkeypatch, capsys), capsys, answer or _answer((_against(),), ("что при пустом имени",)))


def _groups(page: dict) -> dict[str, dict]:
    return {group["title"]: group for group in page["groups"]}


def _labels(group: dict) -> list[str]:
    return [row["label"] for row in group["items"]]


def _accepted(project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, cases: tuple[str, ...] = ("Create", "Fax", "List", "Other"),
              *, close: bool = True) -> Path:
    """A real cases-only run of the project: a case per name of ``cases``, each linked to the requirement of ``owners`` of that name; accepted and published when closed."""
    document = canonical_fixture()
    names = list(dict.fromkeys(cases))
    numbers = range(1, len(names) + 1)
    document["source_requirements"] = [{"source_requirement_id": f"SREQ-batch-a-{at:03}", "display_order": at, "text": f"### Requirement: {names[at - 1]}", "digest": "sha256:" + "a" * 64,
                                        "provenance": [f"{BASE}:{at} — capability=owners; ### Requirement: {names[at - 1]}"]} for at in numbers]
    document["requirements"] = [{"requirement_id": f"CREQ-batch-a-{at:03}", "display_order": at, "text": f"Требование {names[at - 1]}.", "provenance": [f"SREQ-batch-a-{at:03}"]} for at in numbers]
    document["source_to_canonical_mappings"] = [{"source_requirement_id": f"SREQ-batch-a-{at:03}", "canonical_requirement_ids": [f"CREQ-batch-a-{at:03}"]} for at in numbers]
    case, document["test_cases"] = document["test_cases"][0], []
    for at, name in enumerate(cases, 1):
        row = copy.deepcopy(case)
        row.update(case_id=f"TC-batch-a-{at:03}", display_order=at, requirement_ids=[f"CREQ-batch-a-{names.index(name) + 1:03}"], title=f"Проверка {name} {at}")
        row["steps"][0]["step_id"] = f"STEP-batch-a-{at:03}"
        row["steps"][0]["expectations"][0]["expectation_id"] = f"EXP-batch-a-{at:03}"
        document["test_cases"].append(row)
    with monkeypatch.context() as patch:
        patch.setattr("tests.helpers_canon.automated_document", lambda: document)
        return _closed_run(project, capsys, close=close)


# --- the step ------------------------------------------------------------------------------------------------------------------------

def test_change_check_has_its_own_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    status = durable_status(root)
    assert (status["state"], status["next"]) == ("check", {"verb": "prepare", "stage": STEP}), status
    code, refused = _command(capsys, "finish", root)
    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    assert _submitted(root, capsys, _answer())[0] == 0 and durable_status(root)["state"] == "closure"


def test_the_change_step_waits_for_the_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(_change_project(tmp_path), monkeypatch, *DOCS)
    code, refused = stage_call(capsys, "prepare", root, STEP)
    assert (code, refused["code"]) == (2, "STAGE_WAITS"), refused


def test_the_step_reads_numbered_requirements_and_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    base, change = _read(root, capsys)
    assert all(mark in base for mark in ("R01. Create", "R02. Fax", "R03. List", "list at most 10 owners")) and "Search" not in base
    assert "Пункт 1. Requirement: Search" in change and "Пункт 2. Requirement: Create (заменяет R01)" in change and "Пункт 3" not in change
    assert "R02. Fax" in change and "find every owner of a name" in change


def test_the_step_reads_no_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC.replace("create an owner.", "create an owner. The password is Zorro2024")  # a delta with one is refused by the scan itself
    base, _change = _read(_marked(_change_project(tmp_path, spec=spec), monkeypatch, capsys), capsys)
    assert "create an owner" in base and "Zorro2024" not in base


def test_ordinary_openspec_run_stays_by_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _change_project(tmp_path)
    root = Path(openspec_scan(project, monkeypatch, [CHANGE])["run_root"])
    assert [(part["stage"], part.get("by_code")) for part in plan(root)["parts"]][0] == ("context-marker:requirements", True)
    assert STEP not in json.dumps(durable_status(root), ensure_ascii=False)


@pytest.mark.parametrize("docs", [(CHANGE, "docs/spec.md"), (CHANGE, "openspec/changes/drop-fax"), ("openspec/specs/owners", CHANGE)],
                         ids=["a plain document", "two changes", "the specification named beside"])
def test_a_change_beside_another_document_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, docs: tuple[str, ...]) -> None:
    project = _change_project(tmp_path)
    if any("drop-fax" in doc for doc in docs):
        write_source(project, "openspec/changes/drop-fax/specs/owners/spec.md", ADDED)
    printed: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    args = run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--module", "python-pytest", "--check", "doc", *(word for doc in docs for word in ("--docs", doc))])
    assert run_pipeline.cmd_scan(args) == 2 and printed[-1]["code"] in ("INVALID_ARGUMENT", "OPENSPEC_SOURCE_CONFLICT"), printed[-1]  # two changes are refused before this rule
    assert not (project / ".pilot-runs").exists()


def test_the_start_names_the_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    printed: list[dict] = []
    project = _change_project(tmp_path)
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    assert run_pipeline.cmd_scan(run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--module", "python-pytest", "--new-run", *DOCS])) == 0, printed[-1]
    assert printed[-1]["human_summary"].startswith("Проверяю изменение add-search против действующих требований: что противоречит и чего не сказано. Кейсы не пишу, файлы не меняю."), printed[-1]


# --- the answer of the model ---------------------------------------------------------------------------------------------------------

def test_item_left_out_of_the_answer_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    code, refused = _submitted(root, capsys, {"items": [_item(1)]})
    assert code == 2 and refused["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "2" in refused["message"], refused


@pytest.mark.parametrize("answer", [
    '{"items": [], "verdict": "ok"}', '["x"]', '{"items": 5}',
    json.dumps({"items": [{**_item(1), "cases": []}, _item(2)]}),
    json.dumps({"items": [_item(1), _item(1)]}),
    json.dumps({"items": [_item(1), _item(2), _item(3)]}),
    json.dumps({"items": [{**_item(1), "item": True}, _item(2)]}),
    json.dumps({"items": [{"item": 1}, _item(2)]}),
    json.dumps(_answer(({**_against(), "severity": "high"},))),
    json.dumps(_answer(not_said=("x" * 3000,))),
    json.dumps(_answer(not_said=tuple(f"пробел {at}" for at in range(200)))),
    '{"items": ' + "[" * 10_000 + "]" * 10_000 + "}",
], ids=["extra field", "not an object", "not a list", "extra field of an item", "an item twice", "no such item", "item not a number", "item without its lists",
        "extra field of a contradiction", "a string too long", "too many rows", "nesting"])
def test_a_model_answer_beyond_the_schema_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: str) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    _asked(root, capsys)
    stage_steps.slot(root, STEP).parent.mkdir(exist_ok=True)
    stage_steps.slot(root, STEP).write_text(answer, encoding="utf-8")
    before = step_events(root)
    code, refused = stage_call(capsys, "submit", root, STEP)
    assert code == 2 and refused["code"] in {"MODEL_STAGE_ARTIFACT_INVALID", "ANSWER_JSON_INVALID", "MODEL_OUTPUT_TRUNCATED"}, refused
    assert step_events(root) == before


# --- the page and the words ----------------------------------------------------------------------------------------------------------

def test_contradictions_stand_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _said, page = _checked(tmp_path, monkeypatch, capsys)
    assert page["title"] == "Проверка изменения" and page["groups"][0]["title"] == "Противоречит действующему"
    (row,) = page["groups"][0]["items"]
    assert row["label"] == "Пункт 1 (Search) против R03 «List»" and row["quotes"] == ["list at most 10 owners on a page"] and "поиск отдаёт всех" in row["text"], row


def test_finish_says_the_numbers_and_makes_no_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    said, _page = _finished(root, capsys, _answer((_against(),), ("что при пустом имени", "сколько на странице")))
    assert said.startswith("Изменение add-search: противоречий действующим требованиям 1, не сказано 2."), said
    assert "Кейсы" not in said.split("не считаю.")[-1] and not (root / "published").exists(), said
    assert "Ответьте здесь — впишу в изменение с вашего согласия." in said and "check.html" in said, said
    assert durable_status(root)["state"] == "done"


@pytest.mark.parametrize("against", [
    _against(quote="list at most 20 owners on a page"), _against(requirement="R09"), _against(requirement="R01", quote="create an owner"),
    _against(requirement="R02", quote="keep a fax number"),
], ids=["a quote the requirement has not", "no such requirement", "the requirement the item replaces", "a requirement the change removes"])
def test_quote_absent_from_the_base_is_folded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], against: dict) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    said, page = _finished(root, capsys, {"items": [_item(1), _item(2, (against,))]})
    assert "противоречий действующим требованиям 0" in said and "Противоречит действующему" not in _groups(page), said
    folded = _groups(page)["Не подтвердились по тексту требований"]
    assert folded["fold"] and len(folded["items"]) == 1, folded


def test_a_quote_over_the_marks_of_the_text_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC.replace("at most 10 owners", "**at most** `10` owners")
    root = _marked(_change_project(tmp_path, spec=spec), monkeypatch, capsys)
    _said, page = _finished(root, capsys, _answer((_against(quote="«list at most 10\nowners on a page»"),)))
    assert "Противоречит действующему" in _groups(page), page["groups"]


def test_not_said_is_cut_to_three_an_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _checked(tmp_path, monkeypatch, capsys, _answer(not_said=("раз", "два", "три", "четыре", "пять")))
    group = _groups(page)["Не сказано"]
    assert group["fold"] and [row["text"] for row in group["items"]] == ["раз", "два", "три"], group
    assert "не сказано 3" in said and any("сверх трёх на пункт не показано: 2" in note for note in page["notes"]), page["notes"]
    assert "Пункты без замечаний" in _groups(page) and "2 (Create)" in _groups(page)["Пункты без замечаний"]["text"]


def test_words_of_the_model_are_cleaned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(_change_project(tmp_path), monkeypatch, capsys)
    said, page = _finished(root, capsys, _answer((_against(why="пароль: Qwerty123"),), ("поле‮эщ",)))
    assert "Qwerty123" not in said + json.dumps(page, ensure_ascii=False) and "‮" not in json.dumps(page, ensure_ascii=False)


def test_a_line_of_the_change_not_applied_stands_on_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = ADDED + MODIFIED.replace("### Requirement: Create", "### Requirement: Creat")
    said, page = _checked(tmp_path, monkeypatch, capsys, _answer(), delta)
    assert any(note.startswith("Не применено: MODIFIED «Creat»") for note in page["notes"]) and "Объём неполный" in said, page["notes"]


def test_a_specification_changed_after_the_start_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    root = _marked(project, monkeypatch, capsys)
    code, told = _submitted(root, capsys, _answer())
    assert code == 0, told
    write_source(project, BASE, SPEC.replace("at most 10", "at most 20"))
    code, done = _command(capsys, "finish", root)
    assert code == 0 and "изменили после начала проверки" in done["human_summary"], done


# --- the cases the change makes stale ----------------------------------------------------------------------------------------------------

def test_no_accepted_run_gives_no_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _checked(tmp_path, monkeypatch, capsys)
    assert NO_CASES in said and "Устареют" not in said and "Устареют кейсы" not in _groups(page), said


def test_stale_cases_only_by_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    accepted = _accepted(project, capsys, monkeypatch)
    said, page = _finished(_marked(project, monkeypatch, capsys), capsys, _answer((_against(),)))
    assert "Устареют кейсы: ТК-1, ТК-2 (2 из 4)." in said and "Под вопросом, пока противоречие не решено: ТК-3." in said and "ТК-4" not in said, said
    groups = _groups(page)
    assert "ТК-1" in groups["Устареют кейсы"]["text"] and accepted.name[:8] in groups["Устареют кейсы"]["text"], groups


def test_a_run_whose_review_did_not_accept_the_cases_gives_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch)
    root = _marked(project, monkeypatch, capsys)
    monkeypatch.setattr(pilot_state, "_review_verdict", lambda *args: "ТРЕБУЕТ ДОРАБОТКИ")  # the review sent the cases back and nothing reworked them
    monkeypatch.setattr(review_canaries, "recorded_answer", lambda *args: None)
    monkeypatch.setattr(revision, "rework_state", lambda *args: None)
    monkeypatch.setattr(revision, "acceptance_summary", lambda *args: {"outcome": "REWORK"})
    said, _page = _finished(root, capsys, _answer())
    assert NO_CASES in said and "Устареют" not in said, said


def test_cases_under_question_are_said_where_no_case_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch, cases=("List", "Other"))  # nothing of it stands on a requirement the change edits
    said, _page = _finished(_marked(project, monkeypatch, capsys), capsys, _answer((_against(),)))
    assert "Устареют кейсы: нет (0 из 2)." in said and "Под вопросом, пока противоречие не решено: ТК-1." in said and NO_CASES not in said, said


def test_an_unfinished_run_gives_no_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch, close=False)
    said, _page = _finished(_marked(project, monkeypatch, capsys), capsys, _answer())
    assert NO_CASES in said, said


def test_the_accepted_run_is_found_behind_a_newer_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch)
    _finished(_marked(project, monkeypatch, capsys), capsys, _answer())
    said, _page = _finished(_marked(project, monkeypatch, capsys), capsys, _answer())
    assert "Устареют кейсы: ТК-1, ТК-2 (2 из 4)." in said, said


def test_wide_requirement_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch, cases=("Create", "Create", "Create", "Fax", "List"))
    said, _page = _finished(_marked(project, monkeypatch, capsys), capsys, _answer())
    assert "Устареют кейсы: ТК-4" in said and "требование «Create» сквозное — его проверяют 3 из 5 кейсов" in said and "ТК-1" not in said, said


def test_many_cases_are_said_as_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import carry, change_check

    rows = [(f"ТК-{number}", [("visits", "A" if number < 5 else "B")]) for number in (1, 2, 3, 4, 5, 6, 7, 9)]
    monkeypatch.setattr(carry, "accepted_links", lambda *_args: {"run_id": "a" * 32, "day": None, "total": 40, "rows": rows})
    words = change_check._stale(Path("."), Path("."), {("visits", "A")}, {("visits", "B")})["words"]
    assert "Устареют кейсы: ТК-1…4 (4 из 40)." in words and "не решено: ТК-5…7, ТК-9 (кейсов 4)." in words, words


def test_a_renamed_requirement_stales_the_cases_of_its_old_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path, ADDED + "## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Telefax`\n")
    _accepted(project, capsys, monkeypatch)
    said, _page = _finished(_marked(project, monkeypatch, capsys), capsys, {"items": [_item(1)]})
    assert "Устареют кейсы: ТК-2 (1 из 4)." in said, said


def test_a_change_of_new_requirements_only_stales_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path, ADDED)
    _accepted(project, capsys, monkeypatch)
    said, _page = _finished(_marked(project, monkeypatch, capsys), capsys, {"items": [_item(1)]})
    assert "Действующие требования изменение не меняет и не удаляет — кейсы по связям не устаревают." in said, said


# --- an edited plain document ------------------------------------------------------------------------------------------------------------

def _document_checked(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lines: list[str]) -> tuple[str, dict]:  # noqa: F811 — the fixture
    """«проверь документ» on the project of ``source`` after its document says ``lines``; one requirement a line."""
    project = source["project"]
    (project / DOCUMENT).write_text("# Требования\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    root = _scan(project, monkeypatch, "--check", "doc", "--docs", DOCUMENT)
    assert stage_call(capsys, "prepare", root, "context-marker:baseline")[0] == 0
    rows = [{"source_requirement_id": f"SREQ-{at:04}", "display_order": at, "text": line, "provenance": [f"{DOCUMENT}:{at + 2}"],
             "digest": "sha256:" + hashlib.sha256(line.encode("utf-8")).hexdigest()} for at, line in enumerate(lines, 1)]
    write_slot(root, "context-marker:baseline", marker_answer(["src — наблюдение"], [], requirements=rows))
    code, told = stage_call(capsys, "submit", root, "context-marker:baseline")
    assert code == 0, told
    code, done = _command(capsys, "finish", root)
    assert code == 0, done
    return done["human_summary"], _data((root / "check.html").read_bytes())


def test_an_edited_document_names_the_cases_it_leaves_stale(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    said, page = _document_checked(source, monkeypatch, capsys, _lines(2))
    assert "Устареют кейсы после правки: ТК-2 (1 из 3)." in said, said
    assert source["run_root"].name[:8] in _groups(page)["Устареют кейсы"]["text"], page["groups"]


def test_a_document_not_edited_names_no_stale_cases(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    said, page = _document_checked(source, monkeypatch, capsys, _lines())
    assert "Устареют" not in said and "Устареют кейсы" not in _groups(page), said
