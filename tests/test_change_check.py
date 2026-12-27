"""v0.11 В18, step 2: «проверь изменение» — a check of a document whose ``--docs`` name one change of OpenSpec asks the model one step more (``check:change``): where the
change contradicts the requirements that stand and what it does not say. The code checks the quotes against the specification, and counts the cases of the last accepted
run the change makes stale."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import canonical_fixture
from tests.helpers_project import write_source
from tests.helpers_run import durable_status, marker_answer, openspec_scan, stage_call, step_events, write_slot
from tests.test_carry_flow import DOCUMENT, _lines, pack  # noqa: F401 — the fixtures of a real accepted and closed run of a plain document
from tests.test_check_page import _data
from tests.test_check_run import _command, _project, _scan
from tests.test_complement import _reviewed, _source, source  # noqa: F401 — the fixture of an accepted and closed run of a change
from tests.test_sections import _closed_run
from tools import pilot_state, ready, run_pipeline, stage_steps
from tools.step_size import plan
from tools.run_store import read_run

BASE = "openspec/specs/owners/spec.md"
CHANGE = "openspec/changes/add-search"
DELTA_PATH = f"{CHANGE}/specs/owners/spec.md"
DOCS = ("--check", "doc", "--docs", CHANGE)
STEP = "check:change"
BATCH = "context-marker:batch-001"
NO_CASES = "Принятых кейсов по этим требованиям в проекте нет — какие устареют, не считаю."
NEW_ONLY = "Действующие требования изменение не меняет и не удаляет — кейсы по связям не устаревают."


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


def _started(project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A check of the change as its scan leaves it: the step of the change is next."""
    return _scan(project, monkeypatch, *DOCS)


def _marked_before(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    """A check of the change as the build before left it at its step: the marking recorded, the requirements by code, the source by the model."""
    root = _started(project, monkeypatch)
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
    return _finished(_started(_change_project(tmp_path, delta), monkeypatch), capsys, answer or _answer((_against(),), ("что при пустом имени",)))


def _groups(page: dict) -> dict[str, dict]:
    return {group["title"]: group for group in page["groups"]}


def _labels(group: dict) -> list[str]:
    return [row["label"] for row in group["items"]]


def _accepted(project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, cases: tuple[str, ...] = ("Create", "Fax", "List", "Other"),
              *, close: bool = True, group: str = "") -> Path:
    """A real cases-only run of the project: a case per name of ``cases``, each linked to the requirement of ``owners`` of that name; accepted and published when closed.
    The cases of the name *group* are the variants of one parameter."""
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
        if name == group:
            row.update(param_group="PG-batch-a-owner", design_refs=[{"parameter": "P-name", "class": f"C-{at}", "value": f"Ann{at}"}])
        document["test_cases"].append(row)
    if group:
        document["schema_version"] = "1.1.0"  # the first that has ``param_group``
        document["requirements"][names.index(group)]["design"] = {"parameters": [{"id": "P-name", "name": "имя", "valid": [{"id": f"C-{at}"} for at in range(1, len(cases) + 1)], "invalid": []}]}
    with monkeypatch.context() as patch:
        patch.setattr("tests.helpers_canon.automated_document", lambda: document)
        return _closed_run(project, capsys, close=close)


# --- the step ------------------------------------------------------------------------------------------------------------------------

def test_change_check_has_its_own_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
    status = durable_status(root)
    assert (status["state"], status["next"]) == ("check", {"verb": "prepare", "stage": STEP}), status
    code, refused = _command(capsys, "finish", root)
    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    assert _submitted(root, capsys, _answer())[0] == 0 and durable_status(root)["state"] == "closure"


def test_a_change_check_asks_no_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
    assert durable_status(root)["next"] == {"verb": "prepare", "stage": STEP}
    code, refused = stage_call(capsys, "prepare", root, BATCH)
    assert (code, refused["code"]) == (2, "CHECK_RUN_STEP"), refused


def test_a_change_check_records_no_marking_of_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
    _finished(root, capsys, _answer())
    asked = [row["stage_instance_id"] for row in pilot_state.derive_state(root)["events"] if row["event_type"] == "MODEL_REQUESTED"]
    assert asked == ["context-marker:requirements"], asked  # by code: the lines of what the change does not apply


def test_the_report_of_a_change_check_compares_nothing_with_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = ADDED + MODIFIED.replace("### Requirement: Create", "### Requirement: Creat")
    root = _started(_change_project(tmp_path, delta), monkeypatch)
    _finished(root, capsys, _answer())
    code, told = _command(capsys, "report", root)
    assert code == 0, told
    written = (root / "report.md").read_text(encoding="utf-8") + (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "Расхождения кода" not in written and "## Требования изменения, которые не применились" in written, written


def test_cases_after_a_change_check_mark_the_code_themselves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    check = _started(project, monkeypatch)
    _finished(check, capsys, _answer())
    with monkeypatch.context() as patch:
        printed = openspec_scan(project, patch, [CHANGE])
    root = Path(printed["run_root"])
    assert printed["next"]["stage"].startswith("context-marker") and check.name not in json.dumps(printed.get("reuse"), ensure_ascii=False), printed
    assert stage_call(capsys, "prepare", root, "context-marker:requirements")[0] == 0
    code, refused = stage_call(capsys, "prepare", root, BATCH, "--reuse-from", check.name)
    assert code == 2 and refused["code"] == "MODEL_REUSE_REFUSED", refused


def test_a_change_check_closed_with_a_marking_is_still_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import check_run

    with monkeypatch.context() as patch:  # the build before asked the marking of the code first
        patch.setitem(check_run.FAMILIES, "change", ("context-marker", "check"))
        root = _marked_before(_change_project(tmp_path), monkeypatch, capsys)
        _finished(root, capsys, _answer())
    assert durable_status(root)["state"] == "done"
    code, told = _command(capsys, "report", root)
    assert code == 0, told


def test_the_step_reads_numbered_requirements_and_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
    base, change = _read(root, capsys)
    assert all(mark in base for mark in ("R01. Create", "R02. Fax", "R03. List", "list at most 10 owners")) and "Search" not in base
    assert "Пункт 1. Requirement: Search" in change and "Пункт 2. Requirement: Create (заменяет R01)" in change and "Пункт 3" not in change
    assert "R02. Fax" in change and "find every owner of a name" in change


def test_the_step_reads_no_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC.replace("create an owner.", "create an owner. The password is Zorro2024")  # a delta with one is refused by the scan itself
    spec = spec.replace("### Requirement: Fax", "### Requirement: The password is Zorro2025")
    base, _change = _read(_started(_change_project(tmp_path, spec=spec), monkeypatch), capsys)
    assert "create an owner" in base and "Zorro202" not in base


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
    assert printed[-1]["human_summary"].startswith("Проверяю изменение add-search против действующих требований: что противоречит и чего не сказано. "
                                                   "С кодом не сравниваю, кейсы не пишу, файлы не меняю.") and "reuse" not in printed[-1], printed[-1]


# --- the answer of the model ---------------------------------------------------------------------------------------------------------

def test_item_left_out_of_the_answer_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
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
    root = _started(_change_project(tmp_path), monkeypatch)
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
    (item,) = page["groups"][0]["items"]
    (row,) = item["rows"]
    assert item["label"] == "Пункт 1 (Search)" and row["label"] == "против R03 «List»", item
    assert row["quotes"] == ["list at most 10 owners on a page"] and "поиск отдаёт всех" in row["text"], row


def test_an_item_stands_once_above_all_it_contradicts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _checked(tmp_path, monkeypatch, capsys, _answer((_against(), _against("R01", "create an owner", "без имени не создать"))))
    (item,) = _groups(page)["Противоречит действующему"]["items"]
    assert [row["label"] for row in item["rows"]] == ["против R03 «List»", "против R01 «Create»"] and "противоречий действующим требованиям 2" in said, item


def test_an_answer_recorded_before_the_grouping_is_shown_flat(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import change_check

    row = {"label": "Пункт 1 (Search) против R03 «List»", "quotes": ["ten"], "text": "why", "said": ""}
    record = {"change": "add-search", "areas": ["owners"], "requirements": 3, "lines": [], "cases": {"words": NEW_ONLY, "stale": "", "doubt": ""},
              "found": {"against": [row], "folded": [], "not_said": [], "clean": [], "cut": 0}}
    monkeypatch.setattr(change_check, "recorded", lambda *_args: record)
    assert change_check.view(Path("."), {}, "a")["groups"][0]["items"] == [row]


# --- a change written for other requirements --------------------------------------------------------------------------------------------

def test_edits_of_missing_requirements_are_said_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = ADDED + "## MODIFIED Requirements\n" + _requirement("Gone", "The system SHALL go.") + _requirement("Lost", "The system SHALL be lost.")
    said, page = _finished(_started(_change_project(tmp_path, delta), monkeypatch), capsys, {"items": [_item(1), _item(2), _item(3)]})
    first = ("Похоже, изменение написано к другой версии требований: 2 из 3 пунктов правят требования, которых в действующих нет. "
             "Сначала сверьте его с текущими требованиями.")
    assert said.startswith(first + " Изменение add-search:") and page["lead"] == first, said


def test_one_missing_requirement_is_said_without_a_guess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = ADDED + REMOVED.replace("Fax", "Telex")
    said, page = _finished(_started(_change_project(tmp_path, delta), monkeypatch), capsys, {"items": [_item(1)]})
    first = "1 из 2 пунктов правит требование, которого в действующих нет."
    assert said.startswith(first + " Изменение add-search:") and page["lead"] == first, said


def test_a_change_of_requirements_that_stand_says_no_such_thing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _checked(tmp_path, monkeypatch, capsys)
    assert said.startswith("Изменение add-search:") and not page["lead"] and "которых в действующих нет" not in said, said


@pytest.mark.parametrize(("delta", "points", "missing"), [
    ("## RENAMED Requirements\n- FROM: `### Requirement: Telex`\n- TO: `### Requirement: Mail`\n", 1, 1),
    ("## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Telefax`\n", 1, 0),
    (ADDED + MODIFIED + REMOVED, 3, 0),
    (REMOVED.replace("Fax", "Telex") + MODIFIED, 2, 1),
], ids=["renamed from a name that is not there", "renamed from a name that stands", "all there", "removes what is not there"])
def test_the_points_that_edit_a_missing_requirement_are_counted(delta: str, points: int, missing: int) -> None:
    from tools import change_check

    composed = change_check.compose({BASE: SPEC, DELTA_PATH: delta}, [DELTA_PATH])
    assert (composed["points"], composed["missing"]) == (points, missing), composed


@pytest.mark.parametrize(("points", "missing", "phrase"), [
    (21, 1, "1 из 21 пункта правит требование, которого в действующих нет."),
    (30, 21, "Похоже, изменение написано к другой версии требований: 21 из 30 пунктов правит требование, которого в действующих нет. Сначала сверьте его с текущими требованиями."),
    (30, 5, "Похоже, изменение написано к другой версии требований: 5 из 30 пунктов правят требования, которых в действующих нет. Сначала сверьте его с текущими требованиями."),
    (3, 0, ""),
], ids=["one of twenty one", "twenty one of thirty", "five of thirty", "none"])
def test_the_phrase_agrees_with_its_numbers(points: int, missing: int, phrase: str) -> None:
    from tools import change_check

    assert change_check._lead(points, missing) == phrase


# --- the words of the chat -------------------------------------------------------------------------------------------------------------

AREAS = [f"a-very-long-name-of-a-capability-{at:02}" for at in range(20)]


def _long_change(tmp_path: Path) -> Path:
    """200 points over 20 areas: half of them edit requirements that are not there."""
    project = _project(tmp_path)
    for area in AREAS:
        delta = "## ADDED Requirements\n" + "".join(_requirement(f"New {area} {n}", "The system SHALL do.") for n in range(4))
        delta += "## MODIFIED Requirements\n" + "".join(_requirement(f"Gone {area} {n}", "The system SHALL go.") for n in range(5))
        delta += _requirement("Create", "The system SHALL create an owner without a name.")
        for path, text in ((f"openspec/specs/{area}/spec.md", SPEC), (f"{CHANGE}/specs/{area}/spec.md", delta)):
            write_source(project, path, text)
    write_source(project, f"{CHANGE}/proposal.md", "# Proposal\n\nMany changes.\n")
    return project


def test_the_words_of_a_long_check_stay_short(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import carry

    rows = [(f"ТК-{n}", [(AREAS[n % 20], "Create")]) for n in range(1, 400, 2)]
    monkeypatch.setattr(carry, "accepted_links", lambda *_args: [{"run_id": "a" * 32, "day": None, "total": 400, "rows": rows}])
    root = _started(_long_change(tmp_path), monkeypatch)
    answer = {"items": [_item(at, (_against(),), ("что при пустом имени", "сколько на странице")) for at in range(1, 201)]}
    said, page = _finished(root, capsys, answer)
    assert len(said) <= 1200, (len(said), said)
    assert said.startswith("Похоже, изменение написано к другой версии требований: 100 из 200 пунктов") and "check.html" in said, said
    assert "Не применено требований изменения: 100 — список на странице." in said and "Устареют кейсы: 200 из 400, номера на странице." in said, said
    assert "ТК-399" in _groups(page)["Устареют кейсы"]["text"] and len(_groups(page)["Не применено"]["items"]) == 100


def test_finish_says_the_numbers_and_makes_no_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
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
    root = _started(_change_project(tmp_path), monkeypatch)
    said, page = _finished(root, capsys, {"items": [_item(1), _item(2, (against,))]})
    assert "противоречий действующим требованиям 0" in said and "Противоречит действующему" not in _groups(page), said
    folded = _groups(page)["Не подтвердились по тексту требований"]
    assert folded["fold"] and len(folded["items"]) == 1, folded


def test_a_quote_over_the_marks_of_the_text_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = SPEC.replace("at most 10 owners", "**at most** `10` owners")
    root = _started(_change_project(tmp_path, spec=spec), monkeypatch)
    _said, page = _finished(root, capsys, _answer((_against(quote="«list at most 10\nowners on a page»"),)))
    assert "Противоречит действующему" in _groups(page), page["groups"]


def test_not_said_is_cut_to_three_an_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _checked(tmp_path, monkeypatch, capsys, _answer(not_said=("раз", "два", "три", "четыре", "пять")))
    group = _groups(page)["Не сказано"]
    assert group["fold"] and [row["text"] for row in group["items"]] == ["раз", "два", "три"], group
    assert "не сказано 3" in said and any("сверх трёх на пункт не показано: 2" in note for note in page["notes"]), page["notes"]
    assert "Пункты без замечаний" in _groups(page) and "2 (Create)" in _groups(page)["Пункты без замечаний"]["text"]


def test_words_of_the_model_are_cleaned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
    said, page = _finished(root, capsys, _answer((_against(why="пароль: Qwerty123"),), ("поле‮эщ",)))
    assert "Qwerty123" not in said + json.dumps(page, ensure_ascii=False) and "‮" not in json.dumps(page, ensure_ascii=False)


def test_a_line_of_the_change_not_applied_is_folded_on_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    delta = ADDED + MODIFIED.replace("### Requirement: Create", "### Requirement: Creat")
    said, page = _checked(tmp_path, monkeypatch, capsys, _answer(), delta)
    group = _groups(page)["Не применено"]
    assert group["fold"] and group["items"][0]["text"].startswith("MODIFIED «Creat»") and not any("Не применено" in note or "Объём" in note for note in page["notes"]), page
    assert "Не применено требований изменения: 1 — список на странице." in said and "Creat»" not in said, said


def test_a_specification_changed_after_the_start_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    root = _started(project, monkeypatch)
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
    said, page = _finished(_started(project, monkeypatch), capsys, _answer((_against(),)))
    assert "Устареют кейсы: ТК-1 «Проверка Create 1», ТК-2 «Проверка Fax 2» (2 из 4)." in said and "Под вопросом, пока противоречие не решено: ТК-3 «Проверка List 3»." in said and "ТК-4" not in said, said
    groups = _groups(page)
    assert "ТК-1" in groups["Устареют кейсы"]["text"] and accepted.name[:8] in groups["Устареют кейсы"]["text"], groups


def test_cases_under_question_are_said_where_no_case_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch, cases=("List", "Other"))  # nothing of it stands on a requirement the change edits
    said, _page = _finished(_started(project, monkeypatch), capsys, _answer((_against(),)))
    assert "Устареют кейсы: нет (0 из 2)." in said and "Под вопросом, пока противоречие не решено: ТК-1 «Проверка List 1»." in said and NO_CASES not in said, said


def test_the_cases_of_two_sets_are_named_each_with_its_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    older = _accepted(project, capsys, monkeypatch, cases=("Other", "List"))
    newer = _accepted(project, capsys, monkeypatch, cases=("Create",))
    said, page = _finished(_started(project, monkeypatch), capsys, _answer((_against(),)))
    stale, doubt = said.split("Устареют кейсы: ")[1].split("Под вопросом, пока противоречие не решено: ")
    assert newer.name[:8] in stale and "ТК-1 «Проверка Create 1» (1 из 1)" in stale and older.name[:8] in doubt and "ТК-2" in doubt, said
    groups = _groups(page)
    assert newer.name[:8] in groups["Устареют кейсы"]["text"] and older.name[:8] in groups["Под вопросом, пока противоречие не решено"]["text"], groups


def test_stale_cases_of_two_sets_are_both_named(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import carry, change_check

    sets = [{"run_id": "a" * 32, "day": None, "total": 1, "rows": [("ТК-1", [("owners", "A")])]},
            {"run_id": "b" * 32, "day": None, "total": 3, "rows": [("ТК-1", [("owners", "A")]), ("ТК-3", [("pets", "B")])]}]
    monkeypatch.setattr(carry, "accepted_links", lambda *_args: sets)
    words = change_check._stale(Path("."), Path("."), {("owners", "A"), ("pets", "B")}, set())["words"]
    assert "aaaaaaaa" in words and "ТК-1 (1 из 1)" in words and "bbbbbbbb" in words and "ТК-3 (1 из 3)" in words, words  # the older case of A is not in force any more


def test_an_unfinished_run_gives_no_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch, close=False)
    said, _page = _finished(_started(project, monkeypatch), capsys, _answer())
    assert NO_CASES in said, said


def test_the_accepted_run_is_found_behind_a_newer_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch)
    _finished(_started(project, monkeypatch), capsys, _answer())
    said, _page = _finished(_started(project, monkeypatch), capsys, _answer())
    assert "Устареют кейсы: ТК-1 «Проверка Create 1», ТК-2 «Проверка Fax 2» (2 из 4)." in said, said


def test_the_cases_of_a_small_set_are_named(tmp_path: Path) -> None:
    from tools.change_check import _linked

    links = {"total": 3, "rows": [("ТК-1", [("pay", "Create")]), ("ТК-2", [("pay", "Create")]), ("ТК-3", [("pay", "Delete")])]}
    assert _linked(links, {("pay", "Create")}) == (["ТК-1", "ТК-2"], [], 2)


def test_wide_requirement_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    _accepted(project, capsys, monkeypatch, cases=(*("Create",) * 11, "Fax", "List"))
    said, _page = _finished(_started(project, monkeypatch), capsys, _answer())
    assert "Устареют кейсы: ТК-12 «Проверка Fax 12» (1 из 13); требование «Create» сквозное — его проверяют 11 из 13 кейсов" in said, said


def test_many_cases_are_said_as_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import carry, change_check

    rows = [(f"ТК-{number}", [("visits", "A" if number < 5 else "B")]) for number in (1, 2, 3, 4, 5, 6, 7, 9)]
    monkeypatch.setattr(carry, "accepted_links", lambda *_args: [{"run_id": "a" * 32, "day": None, "total": 40, "rows": rows}])
    words = change_check._stale(Path("."), Path("."), {("visits", "A")}, {("visits", "B")})["words"]
    assert "Устареют кейсы: ТК-1…4 (4 из 40)." in words and "не решено: ТК-5…7, ТК-9 (кейсов 4)." in words, words


def test_a_renamed_requirement_stales_the_cases_of_its_old_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path, ADDED + "## RENAMED Requirements\n- FROM: `### Requirement: Fax`\n- TO: `### Requirement: Telefax`\n")
    _accepted(project, capsys, monkeypatch)
    said, _page = _finished(_started(project, monkeypatch), capsys, {"items": [_item(1)]})
    assert "Устареют кейсы: ТК-2 «Проверка Fax 2» (1 из 4)." in said, said


def test_a_change_of_new_requirements_only_stales_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path, ADDED)
    _accepted(project, capsys, monkeypatch)
    said, _page = _finished(_started(project, monkeypatch), capsys, {"items": [_item(1)]})
    assert "Действующие требования изменение не меняет и не удаляет — кейсы по связям не устаревают." in said, said


# --- one line of the cases ---------------------------------------------------------------------------------------------------------------

MISSED = ADDED + "## MODIFIED Requirements\n" + _requirement("Gone", "The system SHALL go.")  # an edit of what is not there


def test_new_requirements_that_contradict_say_one_line_of_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, _page = _checked(tmp_path, monkeypatch, capsys, {"items": [_item(1, (_against(),))]}, ADDED)
    assert NEW_ONLY in said and NO_CASES not in said, said


@pytest.mark.parametrize("contradicts", [(), (_against(),)])
def test_edits_that_miss_do_not_say_the_change_edits_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                             contradicts: tuple[dict, ...]) -> None:
    said, _page = _checked(tmp_path, monkeypatch, capsys, {"items": [_item(1, contradicts), _item(2)]}, MISSED)
    assert NO_CASES in said and NEW_ONLY not in said, said


def test_edits_that_miss_keep_the_cases_under_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path, MISSED)
    _accepted(project, capsys, monkeypatch)
    said, _page = _finished(_started(project, monkeypatch), capsys, {"items": [_item(1, (_against(),)), _item(2)]})
    assert "Под вопросом, пока противоречие не решено: ТК-3 «Проверка List 3»." in said and NEW_ONLY not in said and NO_CASES not in said, said


# --- the module of a change check --------------------------------------------------------------------------------------------------------

def _modules(project: Path, *ids: str) -> Path:
    """.skillsrc of the project with a module per id, in this order: «root» at the project root, every other in its own folder."""
    written = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    one, written["modules"] = written["modules"][0], []
    for module_id in ids:
        folder = "." if module_id == "root" else module_id
        for name in ("src", "tests"):
            (project / folder / name).mkdir(parents=True, exist_ok=True)
        written["modules"].append({**one, "id": module_id, "root": folder})
    (project / ".skillsrc").write_text(json.dumps(written), encoding="utf-8")
    return project


def _scanned(project: Path, monkeypatch: pytest.MonkeyPatch, *flags: str) -> tuple[int, dict]:
    """``scan`` with no ``--module`` but the one among ``flags``."""
    printed: list[dict] = []
    with monkeypatch.context() as patch:
        patch.setattr(run_pipeline, "_print", printed.append)
        code = run_pipeline.cmd_scan(run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--new-run", *flags]))
    return code, printed[-1]


def _ready_module(project: Path, capsys: pytest.CaptureFixture[str], *flags: str) -> dict:
    ready.main(["--project", str(project), "--docs", CHANGE, *flags])
    return next(row for row in json.loads(capsys.readouterr().out)["checks"] if row["id"] == "module")


@pytest.mark.parametrize(("ids", "taken"), [(("website", "root"), "root"), (("website", "docs-site"), "website")])
def test_a_change_check_takes_a_module_without_asking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ids: tuple[str, ...], taken: str) -> None:
    code, told = _scanned(_modules(_change_project(tmp_path), *ids), monkeypatch, *DOCS)
    assert code == 0, told
    assert read_run(Path(told["run_root"]))["manifest"]["scan_request"]["module"] == taken


def test_a_change_check_keeps_the_module_a_person_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, told = _scanned(_modules(_change_project(tmp_path), "website", "root"), monkeypatch, *DOCS, "--module", "website")
    assert code == 0, told
    assert read_run(Path(told["run_root"]))["manifest"]["scan_request"]["module"] == "website"


def test_a_document_check_still_asks_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, told = _scanned(_modules(_change_project(tmp_path), "website", "root"), monkeypatch, "--check", "doc", "--docs", "docs/spec.md")
    assert code == 2 and "MODULE_REQUIRED" in json.dumps(told), told


def test_ready_of_a_change_check_takes_the_same_module(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    row = _ready_module(_modules(_change_project(tmp_path), "website", "root"), capsys, "--check", "doc")
    assert row["level"] == "OK" and "root" in row["message"], row


def test_ready_of_a_run_of_a_change_still_asks_the_module(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    row = _ready_module(_modules(_change_project(tmp_path), "website", "root"), capsys)
    assert row["level"] == "STOP" and "MODULE_REQUIRED" in json.dumps(row), row


# --- the module of the runs after a change check ------------------------------------------------------------------------------------------

CASES_ONLY = ("--profile", "cases-only-v1")

def _unwritten(tmp_path: Path) -> Path:
    """A project of two modules with no .skillsrc: the folder of the code of «website» is not told, so init writes «root» alone."""
    project = tmp_path / "project"
    for path, text in ((BASE, SPEC), (DELTA_PATH, DELTA), (f"{CHANGE}/proposal.md", "# Proposal\n\nSearch of owners.\n"), ("package.json", '{"name": "tool"}'),
                       ("src/index.ts", "export const one = 1\n"), ("website/package.json", '{"name": "site", "dependencies": {"next": "14"}}')):
        write_source(project, path, text)
    return project


def _checked_unwritten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = _unwritten(tmp_path)
    code, told = _scanned(project, monkeypatch, *DOCS)
    assert code == 0, told
    assert [row["id"] for row in json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"]] == ["root"]
    return project


def test_ready_after_a_change_check_asks_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    row = _ready_module(_checked_unwritten(tmp_path, monkeypatch), capsys, *CASES_ONLY)
    assert row["level"] == "STOP" and "MODULE_REQUIRED" in json.dumps(row) and "website" in row["message"], row


def test_a_scan_after_a_change_check_asks_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, told = _scanned(_checked_unwritten(tmp_path, monkeypatch), monkeypatch, "--docs", CHANGE, *CASES_ONLY)
    assert code == 2 and "MODULE_REQUIRED" in json.dumps(told), told


def test_a_second_change_check_asks_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, told = _scanned(_checked_unwritten(tmp_path, monkeypatch), monkeypatch, *DOCS)
    assert code == 0, told


def test_the_module_a_person_names_after_a_change_check_is_theirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _checked_unwritten(tmp_path, monkeypatch)
    code, told = _scanned(project, monkeypatch, "--docs", CHANGE, "--module", "root", *CASES_ONLY)
    assert code == 0, told
    assert _ready_module(project, capsys, *CASES_ONLY)["level"] == "OK"


def test_the_command_of_a_change_check_names_no_module_the_package_took(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_scan import scan_command

    project = _checked_unwritten(tmp_path, monkeypatch)
    [root] = [path for path in (project / ".pilot-runs").iterdir() if len(path.name) == 32]
    request = read_run(root)["manifest"]["scan_request"]
    assert request["module"] == "root" and "--module" not in scan_command(project, request)
    assert "--module" in scan_command(project, {**request, "check": None})


def test_a_change_check_leaves_the_choice_of_a_written_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    before = (project / ".skillsrc").read_bytes()
    code, told = _scanned(project, monkeypatch, *DOCS)
    assert code == 0, told
    assert (project / ".skillsrc").read_bytes() == before and _ready_module(project, capsys)["level"] == "OK"


# --- an edited plain document ------------------------------------------------------------------------------------------------------------

def _document_checked(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lines: list[str], marked: int | None = None) -> tuple[str, dict]:  # noqa: F811 — the fixture
    """«проверь документ» on the project of ``source`` after its document says ``lines``; one requirement a line, of the first ``marked`` lines."""
    project = source["project"]
    (project / DOCUMENT).write_text("# Требования\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    root = _scan(project, monkeypatch, "--check", "doc", "--docs", DOCUMENT)
    assert stage_call(capsys, "prepare", root, "context-marker:baseline")[0] == 0
    rows = [{"source_requirement_id": f"SREQ-{at:04}", "display_order": at, "text": line, "provenance": [f"{DOCUMENT}:{at + 2}"],
             "digest": "sha256:" + hashlib.sha256(line.encode("utf-8")).hexdigest()} for at, line in enumerate(lines[:marked], 1)]
    write_slot(root, "context-marker:baseline", marker_answer(["src — наблюдение"], [], requirements=rows))
    code, told = stage_call(capsys, "submit", root, "context-marker:baseline")
    assert code == 0, told
    code, done = _command(capsys, "finish", root)
    assert code == 0, done
    return done["human_summary"], _data((root / "check.html").read_bytes())


def test_an_edited_document_names_the_cases_it_leaves_stale(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    said, page = _document_checked(source, monkeypatch, capsys, _lines(2))
    assert "Устареют кейсы после правки: ТК-2 «Проверка» (1 из 3)." in said, said
    assert source["run_root"].name[:8] in _groups(page)["Устареют кейсы"]["text"], page["groups"]
    assert "Код делает не так" not in said  # the text of the group is of the cases: the code was found to differ in nothing


def test_the_check_reads_the_carried_cases_of_the_last_run_as_a_repeat_does(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    """The last accepted run took a part of its cases from an earlier one: their marks are of the document of that one, and the receipt of the carry says so."""
    from tests.test_carry_flow import _accepted_by_review, _answered
    from tools import carry

    first = _source(pack, tmp_path)
    root, attempt_id = _answered(pack, first)
    _accepted_by_review(pack, root, attempt_id)
    assert _command(capsys, "finish", root)[1]["completion"] == "COMPLETE"
    asked, real = [], carry.carry_choice
    monkeypatch.setattr(carry, "carry_choice", lambda *args, **more: asked.append((args[5] if len(args) > 5 else more.get("earlier"))) or real(*args, **more))
    said, _page = _document_checked({**first, "run_root": root}, monkeypatch, capsys, _lines(2, 3))
    [earlier] = asked
    assert earlier is not None and earlier["source"]["run_id"] == first["run_root"].name
    assert "Устареют кейсы после правки: ТК-3 «Проверка» (1 из 3)." in said, said


def test_a_run_whose_review_did_not_accept_the_cases_gives_none(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    """The run of the test above up to its review: the reviewer sent every case back, the run closed with no accepted set."""
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_written(pack, run)
    ids = [case["case_id"] for path in run["fragments"] for case in json.loads(Path(path).read_bytes())["test_cases"]]
    status = _reviewed(pack, run["run_root"], run["attempt_id"], [ids])
    code, closed = _command(capsys, "finish", run["run_root"])
    assert (status, code, closed["accepted"]) == ("REWORK", 1, False), closed
    said, page = _document_checked(run, monkeypatch, capsys, _lines(2))
    assert "Устареют" not in said and "Устареют кейсы" not in _groups(page), said


def test_an_edited_document_names_no_case_the_person_took_out(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    code, told = _command(capsys, "select", source["run_root"], "--drop", "2", "--yes")
    assert code == 0, told
    said, _page = _document_checked(source, monkeypatch, capsys, _lines(2))
    assert "Устареют кейсы после правки: нет (0 из 2). Снятый вами ТК-2 «Проверка» не считаю; если он остался в Zephyr, правка касается и его." in said, said


def test_a_document_not_edited_names_no_stale_cases(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    said, page = _document_checked(source, monkeypatch, capsys, _lines())
    assert "Устареют" not in said and "Устареют кейсы" not in _groups(page), said


def test_the_same_document_marked_otherwise_is_no_edit(source: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture
    said, _page = _document_checked(source, monkeypatch, capsys, _lines(), marked=2)
    assert "Устареют" not in said, said


def test_a_check_of_a_change_stopped_before_its_answer_is_left_by_abandon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _started(_change_project(tmp_path), monkeypatch)
    code, done = _command(capsys, "finish", root, "--abandon", "LEFT_BEFORE_REVIEW")
    assert code == 0 and done["human_summary"].startswith("Проверки не было: "), done


def test_a_case_the_person_took_out_of_the_set_does_not_go_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    accepted = _accepted(project, capsys, monkeypatch)
    code, told = _command(capsys, "select", accepted, "--drop", "2", "--yes")
    assert code == 0, told
    said, _page = _finished(_started(project, monkeypatch), capsys, _answer((_against(),), ("что при пустом имени",)))
    assert "Устареют кейсы: ТК-1 «Проверка Create 1» (1 из 3). Снятый вами ТК-2 «Проверка Fax 2» не считаю; если он остался в Zephyr, правка касается и его." in said, said


def test_a_variant_taken_out_does_not_take_its_group_from_the_stale_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path)
    accepted = _accepted(project, capsys, monkeypatch, ("Create", "Create", "Fax"), group="Create")
    code, told = _command(capsys, "select", accepted, "--drop", "1.1", "--yes")
    assert code == 0, told
    said, _page = _finished(_started(project, monkeypatch), capsys, _answer((_against(),)))
    assert "Устареют кейсы: ТК-1 «Проверка Create 2», ТК-2 «Проверка Fax 3» (2 из 2). Снятый вами ТК-1 (вариант 1) «Проверка Create 1» не считаю;" in said, said


def test_after_the_project_folder_moved_the_check_does_not_say_there_are_no_accepted_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path / "a")
    _accepted(project, capsys, monkeypatch)
    moved = tmp_path / "b"
    shutil.copytree(project, moved)
    shutil.rmtree(project)
    said, _page = _finished(_started(moved, monkeypatch), capsys, _answer((_against(),)))
    assert "Папку проекта переносили" in said and NO_CASES not in said, said


def test_sets_accepted_after_the_move_do_not_hide_that_earlier_runs_are_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _change_project(tmp_path / "a")
    _accepted(project, capsys, monkeypatch)
    moved = tmp_path / "b"
    shutil.copytree(project, moved)
    shutil.rmtree(project)
    _accepted(moved, capsys, monkeypatch, cases=("Create", "Other"))
    said, _page = _finished(_started(moved, monkeypatch), capsys, _answer((_against(),)))
    assert "Устареют кейсы: ТК-1 «Проверка Create 1» (1 из 2)." in said and "Папку проекта переносили" in said, said
