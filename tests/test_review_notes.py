"""FaT-RN: an accepted review may carry WARNING/INFO findings; the person sees them, the code never acts on them."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_automation_revision_budget import automated_document
from tests.test_review_view import _edit
from tools import model_records
from tools.revision_selection import select_effective_document
from tools.run_pipeline import cmd_finish, cmd_status
from tools.run_report import _asks_the_document, review_notes, write_report
from tools.schema_validation import schema_diagnostics

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas" / "tc-reviewer-output.schema.json"
MESSAGE = "Формулировка ожидаемого результата неточна: уточнить у аналитика единицы веса."


def _finding(severity: str, case_id: str, **overrides) -> dict:
    finding = {"severity": severity, "code": "WORDING_IMPRECISE", "message": MESSAGE,
               "evidence": ["CREQ-1"], "related_ids": [case_id]}
    finding.update(overrides)
    return finding


def _review(document: dict, verdict: str, findings: list) -> dict:
    from tools.canonical_document import document_sha256

    selected = {"document_id": document["document_id"], "revision": document["revision"], "document_sha256": document_sha256(document)}
    report = {"verdict": verdict, "candidate": selected, "effective": selected,
              "reviewed_case_ids": [case["case_id"] for case in document["test_cases"]], "findings": findings, "corrections": []}
    return {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []}


def _schema_errors(review: dict) -> list:
    from tools.schema_validation import schema_diagnostics

    return schema_diagnostics(review, SCHEMA, ROOT)


# --- the contract: three cases ---------------------------------------------------------------------

def test_accepted_with_warning_and_info_is_valid_and_selects_the_candidate_byte_for_byte() -> None:
    document = automated_document()
    case_id = document["test_cases"][0]["case_id"]
    review = _review(document, "ПРИНЯТО", [_finding("WARNING", case_id), _finding("INFO", case_id, code="ANALYST_QUESTION")])
    assert _schema_errors(review) == []
    before = json.dumps(document, ensure_ascii=False, sort_keys=True)
    selected = select_effective_document(document, review["artifacts"]["validation_report"])
    assert selected is document and json.dumps(selected, ensure_ascii=False, sort_keys=True) == before


def test_accepted_with_a_blocking_finding_is_invalid() -> None:
    document = automated_document()
    review = _review(document, "ПРИНЯТО", [_finding("WARNING", "TC-x"), _finding("BLOCKING", "TC-x")])
    assert _schema_errors(review)


def test_accepted_with_corrections_or_a_successor_stays_invalid() -> None:
    document = automated_document()
    review = _review(document, "ПРИНЯТО", [_finding("WARNING", "TC-x")])
    corrected = copy.deepcopy(review)
    corrected["artifacts"]["validation_report"]["corrections"] = [
        {"id": "FIX-a", "correction_kind": "MECHANICAL", "related_ids": ["TC-x"], "description": "Уточнить.", "evidence": ["CREQ"]}]
    assert _schema_errors(corrected)
    successor = copy.deepcopy(review)
    successor["artifacts"]["successor_edits"] = [{"correction_id": "FIX-a", "case_id": "TC-x", "field": "title", "old": "a", "new": "b"}]
    assert _schema_errors(successor)


def test_accepted_without_findings_is_as_before() -> None:
    document = automated_document()
    review = _review(document, "ПРИНЯТО", [])
    assert _schema_errors(review) == []
    assert select_effective_document(document, review["artifacts"]["validation_report"]) is document


# --- the person sees them ---------------------------------------------------------------------------

def _selected_run(tmp_path: Path, findings_for, *, edits_for=None):
    from tests.test_automation_revision_budget import automated_document
    from tests.test_generated_delta import _reviewer_protocol_inputs
    from tests.test_self_review import _run
    from tools.review_steps import orchestrate_revision

    run_root, attempt_id = _run(tmp_path, "cases-only-v1", flag=False)
    document = automated_document()
    bundle_root = run_root / "bundle"
    session, package, review, receipt = _reviewer_protocol_inputs(
        document, run_root, attempt_id, bundle_root=bundle_root, findings=findings_for(document),
        edits=edits_for(document) if edits_for else None)
    result = orchestrate_revision(document, receipt, package, session, review, bundle_root, run_root=run_root, attempt_id=attempt_id)
    assert result.status == "EFFECTIVE_SELECTED"
    return run_root, attempt_id, document


def _two_notes(document: dict) -> list:
    case_id = document["test_cases"][0]["case_id"]
    return [_finding("WARNING", case_id, related_ids=[case_id, "TC-not-in-the-document"]),
            _finding("INFO", case_id, code="вопрос аналитику: формулировка")]


def test_the_notes_are_read_from_the_selecting_review_with_safe_codes_and_known_ids(tmp_path: Path) -> None:
    run_root, attempt_id, document = _selected_run(tmp_path, _two_notes)
    case_id = document["test_cases"][0]["case_id"]
    notes = review_notes(run_root, attempt_id)
    assert notes["count"] == 2 and Path(notes["path"]).is_file()
    assert notes["items"][0] == {"severity": "WARNING", "code": "WORDING_IMPRECISE", "related_ids": [case_id], "dropped_ids": 1}
    assert notes["items"][1] == {"severity": "INFO", "code": None, "related_ids": [case_id], "dropped_ids": 0}
    assert [row["message"] for row in notes["texts"]] == [MESSAGE, MESSAGE]


def test_the_report_lists_the_notes_without_the_model_text(tmp_path: Path) -> None:
    run_root, _attempt_id, document = _selected_run(tmp_path, _two_notes)
    write_report(tmp_path, run_root.name)
    report_json = (run_root / "report.json").read_text(encoding="utf-8")
    markdown = (run_root / "report.md").read_text(encoding="utf-8")
    report = json.loads(report_json)
    assert report["review_notes"]["count"] == 2 and "texts" not in report["review_notes"]
    assert "## Замечания ревью" in markdown and "- замечание: " in markdown and "WORDING_IMPRECISE" not in markdown and "отброшено ID: 1" in markdown
    for text in (report_json, markdown):
        assert MESSAGE not in text and "вопрос аналитику: формулировка" not in text and "TC-not-in-the-document" not in text
    questions = (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "## Замечания ревью" in questions and MESSAGE in questions and "WORDING_IMPRECISE" not in questions


def test_auto_fix_notes_are_shown_too(tmp_path: Path) -> None:
    run_root, attempt_id, document = _selected_run(
        tmp_path, lambda doc: [_finding("WARNING", doc["test_cases"][0]["case_id"])], edits_for=lambda doc: [_edit(doc)])
    notes = review_notes(run_root, attempt_id)
    assert notes["count"] == 1 and notes["items"][0]["related_ids"] == [document["test_cases"][0]["case_id"]]


def test_finish_and_status_give_the_count_and_the_journal_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_root, attempt_id, _document = _selected_run(tmp_path, _two_notes)
    cmd_status(SimpleNamespace(project=str(tmp_path), run=run_root.name))
    status = json.loads(capsys.readouterr().out)
    cmd_finish(SimpleNamespace(project=str(tmp_path), run=run_root.name))
    finish = json.loads(capsys.readouterr().out)
    for output in (status, finish):
        assert set(output["review_notes"]) == {"count", "path"} and output["review_notes"]["count"] == 2, output
        assert Path(output["review_notes"]["path"]).is_file()
        assert "model-stage-artifacts" in output["review_notes"]["path"] and attempt_id in output["review_notes"]["path"]


def test_no_notes_no_section_and_no_field(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_root, attempt_id, _document = _selected_run(tmp_path, lambda doc: [])
    assert review_notes(run_root, attempt_id)["count"] == 0
    cmd_status(SimpleNamespace(project=str(tmp_path), run=run_root.name))
    assert "review_notes" not in json.loads(capsys.readouterr().out)
    cmd_finish(SimpleNamespace(project=str(tmp_path), run=run_root.name))
    assert "review_notes" not in json.loads(capsys.readouterr().out)
    write_report(tmp_path, run_root.name)
    assert "Замечания ревью" not in (run_root / "report.md").read_text(encoding="utf-8")
    assert "Замечания ревью" not in (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")


# --- the autotest review: the same rule ------------------------------------------------------------

AUTOTEST_SCHEMA = ROOT / "schemas" / "autotest-reviewer-output.schema.json"


def _autotest_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, findings: list):
    from tests import helpers_mode_b
    from tests.test_finish import _automation_chain

    original, captured = helpers_mode_b.review, []

    def with_findings(*args, **kwargs):
        reviewed = original(*args, **kwargs)
        reviewed["artifacts"]["autotest_review"]["findings"] = copy.deepcopy(findings)
        captured.append(reviewed)
        return reviewed

    monkeypatch.setattr(helpers_mode_b, "review", with_findings)
    run_root, attempt_id = _automation_chain(tmp_path, ["ПРИНЯТО"])
    return run_root, attempt_id, captured[0]


def _autotest_note(severity: str = "WARNING") -> dict:
    return {"severity": severity, "code": "ASSERT_WORDING", "message": MESSAGE, "evidence": ["tests/test_products.py"],
            "related_ids": ["FILE-products", "FILE-not-generated"]}


def test_an_accepted_autotest_review_may_carry_a_warning_but_never_a_blocking_finding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run_root, _attempt_id, reviewed = _autotest_run(tmp_path, monkeypatch, [_autotest_note("WARNING"), _autotest_note("INFO")])
    assert schema_diagnostics(reviewed, AUTOTEST_SCHEMA, ROOT) == []
    blocking = copy.deepcopy(reviewed)
    blocking["artifacts"]["autotest_review"]["findings"].append(_autotest_note("BLOCKING"))
    assert schema_diagnostics(blocking, AUTOTEST_SCHEMA, ROOT)
    clean = copy.deepcopy(reviewed)
    clean["artifacts"]["autotest_review"]["findings"] = []
    assert schema_diagnostics(clean, AUTOTEST_SCHEMA, ROOT) == []


def test_autotest_notes_reach_the_report_the_questions_and_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    run_root, attempt_id, _reviewed = _autotest_run(tmp_path, monkeypatch, [_autotest_note()])
    notes = review_notes(run_root, attempt_id, "autotests")
    assert notes["count"] == 1 and notes["items"] == [
        {"severity": "WARNING", "code": "ASSERT_WORDING", "related_ids": ["FILE-products"], "dropped_ids": 1}]
    assert "autotest-reviewer" not in str(review_notes(run_root, attempt_id)["path"])
    project = run_root.parents[1]
    cmd_status(SimpleNamespace(project=str(project), run=run_root.name))
    status = json.loads(capsys.readouterr().out)
    assert status["autotest_review_notes"]["count"] == 1 and Path(status["autotest_review_notes"]["path"]).is_file()
    write_report(project, run_root.name)
    report_json = (run_root / "report.json").read_text(encoding="utf-8")
    markdown = (run_root / "report.md").read_text(encoding="utf-8")
    assert json.loads(report_json)["autotest_review_notes"]["count"] == 1 and "## Замечания ревью автотестов" in markdown
    for text in (report_json, markdown):
        assert MESSAGE not in text and "FILE-not-generated" not in text
    questions = (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "## Замечания ревью автотестов" in questions and MESSAGE in questions


# --- a review that caught the control errors says ТРЕБУЕТ ДОРАБОТКИ and is accepted whole: its notes still reach the person ---------

REAL, CONTROL = "Единицы веса в кейсе названы неточно.", "Контрольная ошибка названа в ожидании: граница 6."


def _reviewed(tmp_path: Path, blocking_real: bool, extra=lambda place, other, finding: (), only_first: bool = False) -> dict:
    from tests.helpers_review import canary_answer, fake_seed, finding, submit_review
    from tests.helpers_run import generated_run
    from tools import review_canaries, stage_steps

    run = generated_run(tmp_path)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(review_canaries, "seed", (lambda document, human=(): (lambda work, rows: (work, rows[:1]))(*fake_seed(document))) if only_first else fake_seed)
        stage_steps.prepare(run["run_root"], "tc-reviewer:canonical", invocation_id="reviewer-subagent-1", fresh_context=True)
    place, other = (review_canaries.verify(run["run_root"], run["attempt_id"]) * 2)[:2]
    if only_first:  # the second case is an ordinary one: no control error in it
        other = {**other, "case_id": canary_cases(run)[1], "step_id": None, "expectation_id": None}
    where = [place["case_id"], place["step_id"], place["expectation_id"]]
    findings = [finding("BLOCKING", where, CONTROL), finding("WARNING", [other["case_id"]], REAL), finding("INFO", [other["case_id"]], REAL),
                finding("WARNING", where, CONTROL)] + ([finding("BLOCKING", [other["case_id"]], REAL)] if blocking_real else []) + list(extra(place, other, finding))
    submit_review(run, canary_answer(run, "ТРЕБУЕТ ДОРАБОТКИ", findings=findings))
    return run


def canary_cases(run: dict) -> list[str]:
    from tests.helpers_review import first_two_cases

    return [case["case_id"] for case in first_two_cases(run)]


@pytest.fixture(scope="module")
def caught_with_notes(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return _reviewed(tmp_path_factory.mktemp("caught-notes"), False)


def test_notes_are_silent_when_a_real_case_is_blocked(tmp_path: Path) -> None:
    run = _reviewed(tmp_path, True)
    assert review_notes(run["run_root"], run["attempt_id"])["count"] == 0


def test_notes_of_a_set_accepted_over_control_errors_are_counted(caught_with_notes: dict) -> None:
    run = caught_with_notes
    assert review_notes(run["run_root"], run["attempt_id"])["count"] == 2


def test_notes_of_a_set_accepted_over_control_errors_reach_the_report(caught_with_notes: dict) -> None:
    run_root = caught_with_notes["run_root"]
    write_report(run_root.parents[1], run_root.name)
    assert json.loads((run_root / "report.json").read_text(encoding="utf-8"))["review_notes"]["count"] == 2
    assert REAL in (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "## Замечания ревью" in (run_root / "report.md").read_text(encoding="utf-8")


def test_a_note_on_a_control_error_reaches_nobody(caught_with_notes: dict) -> None:
    run_root = caught_with_notes["run_root"]
    write_report(run_root.parents[1], run_root.name)
    for name in ("report.json", "report.md", "questions-for-analyst.md"):
        assert CONTROL not in (run_root / name).read_text(encoding="utf-8")


LEAK = "ПРОБА-УТЕЧКА"
ON_PLACE = {"expectation and another case": lambda place, other, f: [f("WARNING", [place["expectation_id"], other["case_id"]], f"{LEAK} граница 6 и кейс рядом.")],
            "step of a removed check": lambda place, other, f: [f("WARNING", [other["step_id"]], f"{LEAK} нет проверки delta = 1.")],
            "step of a removed check named in the evidence with a colon": lambda place, other, f: [
                {**f("WARNING", [other["case_id"]], f"{LEAK} нет проверки."), "evidence": [f"{other['case_id']} / {other['step_id']}: delta = 1"]}]}


@pytest.mark.parametrize("name", list(ON_PLACE))
def test_a_note_naming_the_place_of_a_control_error_reaches_nobody(tmp_path: Path, name: str) -> None:
    run = _reviewed(tmp_path, False, ON_PLACE[name])
    run_root = run["run_root"]
    write_report(run_root.parents[1], run_root.name)
    assert review_notes(run_root, run["attempt_id"])["count"] == 2
    for file in ("report.json", "report.md", "questions-for-analyst.md"):
        assert LEAK not in (run_root / file).read_text(encoding="utf-8")


def test_the_review_of_a_rework_blocking_on_the_place_of_a_first_round_control_error_gives_no_notes(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_rework_review import REVIEW, _answer, _open, _ready
    from tests.test_rework_stage import _finding as rework_finding, _ids, _put
    from tests.test_stage_steps import _call

    run = _ready(tmp_path, monkeypatch, capsys)
    one, two = _ids(run)
    _open(run, capsys)
    _put(run["run_root"], REVIEW, _answer(run, "ТРЕБУЕТ ДОРАБОТКИ", rework_finding("BLOCKING", [one["steps"][0]["expectations"][0]["expectation_id"]], "Ожидание называет 6, а требование 5.", code="STILL"),
                                          rework_finding("WARNING", [one["case_id"]], "Формулировка."), rework_finding("WARNING", [two["case_id"]], "Формулировка.")))
    _call(capsys, "submit", run["run_root"], REVIEW)
    assert review_notes(run["run_root"], run["attempt_id"])["count"] == 0


def test_a_note_naming_a_real_case_stays_with_the_place_of_a_control_error_left_out(tmp_path: Path) -> None:
    def both(place, other, f):
        text = f"{LEAK} {place['case_id']} и {other['case_id']} считают дату по-разному."
        return [{**f("WARNING", [other["case_id"], place["case_id"]], text), "evidence": [f"{place['expectation_id']}: дата без смещения"]}]

    run = _reviewed(tmp_path, False, both, only_first=True)
    run_root, place = run["run_root"], review_canaries_place(run)
    write_report(run_root.parents[1], run_root.name)
    questions = (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    ordinary = canary_cases(run)[1]
    assert LEAK in questions and f"{ordinary} считают" in questions
    for file in ("report.json", "report.md", "questions-for-analyst.md"):
        text = (run_root / file).read_text(encoding="utf-8")
        assert place["case_id"] not in text and place["expectation_id"] not in text, file


def review_canaries_place(run: dict) -> dict:
    from tools import review_canaries

    return review_canaries.verify(run["run_root"], run["attempt_id"])[0]


def test_a_note_naming_only_control_cases_still_reaches_nobody(tmp_path: Path) -> None:
    run = _reviewed(tmp_path, False, lambda place, other, f: [{**f("WARNING", [place["case_id"]], f"{LEAK} граница 6."), "evidence": [f"{place['expectation_id']}: граница"]}], only_first=True)
    run_root = run["run_root"]
    write_report(run_root.parents[1], run_root.name)
    assert LEAK not in (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")


def test_a_note_that_describes_the_control_error_beside_a_real_case_reaches_nobody(tmp_path: Path) -> None:
    def both(place, other, f):
        return [{**f("WARNING", [place["case_id"], other["case_id"]], f"{LEAK} {place['case_id']}: в ожидании граница 6, а {other['case_id']} — 5."),
                 "evidence": [f"{place['expectation_id']}: граница 6"]}]

    run = _reviewed(tmp_path, False, both, only_first=True)
    run_root = run["run_root"]
    write_report(run_root.parents[1], run_root.name)
    assert LEAK not in (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")


# --- fx38 (N1): a note to the person hides on a doubt ---

_N1_CANARY = {"canary_id": "CAN-1", "class": "boundary", "case_id": "TC-B1-005", "step_id": "STEP-B1-005-01", "expectation_id": "EXP-B1-005-01-1",
              "markers": ["6"], "field": "expectation", "mutated": "x"}
_N1_OWNERS = {"TC-B1-005": "TC-B1-005", "STEP-B1-005-01": "TC-B1-005", "EXP-B1-005-01-1": "TC-B1-005", "TC-B2-001": "TC-B2-001"}


def _n1(message: str, related: list[str]):
    from tools.run_report import _without_controls

    return _without_controls({"severity": "WARNING", "code": "X", "message": message, "related_ids": related}, [_N1_CANARY], _N1_OWNERS)


def test_a_note_that_quotes_the_value_of_the_control_error_it_names_is_hidden() -> None:
    assert _n1("EXP-B1-005-01-1: граница 6, а в TC-B2-001 — 5.", ["TC-B2-001"]) is None


def test_a_note_with_the_id_of_the_place_left_in_the_text_is_hidden() -> None:
    assert _n1("Сравните EXP-B1-005-01-1:STEP-B1-005-01 и TC-B2-001.", ["TC-B2-001"]) is None


def test_a_real_question_without_the_value_of_the_control_error_stays_visible() -> None:
    row = _n1("EXP-B1-005-01-1: время без часового пояса, а в TC-B2-001 — с поясом?", ["TC-B2-001"])  # the A1 of fx17
    assert row is not None and "EXP-B1-005-01-1" not in row["message"] and "TC-B2-001" in row["message"], row


# --- C7: a note of the first round lives while its case stands as the review read it -------------------------------------------------------

FIRST_KEPT, FIRST_CHANGED, SECOND = "Первый круг: формулировка кейса неточна.", "Первый круг: заголовок доработанного кейса неточен.", "Второй круг: порядок шагов неудачен."
QUESTIONS_HEAD = "Замечания ревью к кейсам, которые вошли в набор без изменений (часть кейсов ревью вернуло на доработку или убрало). Это мелочи; кейсы код не менял."
REWORK_HEAD = "Замечания ревью после доработки. Это мелочи; кейсы код не менял."
KEPT_REPORT = "Замечания ревью к кейсам, которые вошли в набор без изменений; текст — в questions-for-analyst.md."
REWORK_REPORT = "Замечания ревью после доработки; текст — в questions-for-analyst.md."


def _after_rework(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], verdict: str = "ПРИНЯТО") -> dict:
    """The first review sends case one back and notes both cases; the rework of case one is reviewed with a note of its own (and a blocking finding unless accepted)."""
    from tests.helpers_review import boundary_and_removed
    from tests.test_rework_review import REVIEW, _answer, _open
    from tests.test_rework_stage import _finding as rework_finding, _put, _reviewed
    from tests.test_stage_steps import _call

    def findings(run: dict) -> list:
        from tests.helpers_review import finding

        one, two = canary_cases(run)
        return [*boundary_and_removed(run), finding("BLOCKING", [one], "Нет проверки состояния."), finding("WARNING", [two], FIRST_KEPT), finding("INFO", [one], FIRST_CHANGED)]

    run = _reviewed(tmp_path, monkeypatch, findings=findings, answered=capsys)[0]
    _open(run, capsys)
    one = canary_cases(run)[0]
    blocking = [rework_finding("BLOCKING", [one], "Всё ещё нет проверки состояния.")] if verdict != "ПРИНЯТО" else []
    _put(run["run_root"], REVIEW, _answer(run, verdict, *blocking, rework_finding("WARNING", [one], SECOND)))
    assert _call(capsys, "submit", run["run_root"], REVIEW)[0] == 0
    return run


def _texts(run: dict) -> list[str]:
    return [row["message"] for row in review_notes(run["run_root"], run["attempt_id"])["texts"]]


def test_the_notes_of_the_first_round_live_after_a_rework_for_the_case_it_did_not_touch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _texts(_after_rework(tmp_path, monkeypatch, capsys)) == [FIRST_KEPT, SECOND]  # the note of the reworked case is its old text's: hidden


def test_a_second_round_that_blocks_silences_its_own_notes_and_not_the_first_rounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _texts(_after_rework(tmp_path, monkeypatch, capsys, "ТРЕБУЕТ ДОРАБОТКИ")) == [FIRST_KEPT]


def test_the_questions_give_each_review_its_own_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _after_rework(tmp_path, monkeypatch, capsys)
    run_root = run["run_root"]
    write_report(run_root.parents[1], run_root.name)
    questions = (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert FIRST_CHANGED not in questions and "Ревью приняло кейсы; это мелочи" not in questions
    assert questions.index(QUESTIONS_HEAD) < questions.index(FIRST_KEPT) < questions.index(REWORK_HEAD) < questions.index(SECOND)  # the first review, then the rework's, one section
    assert questions.count("## Замечания ревью") == 1


def test_the_report_gives_each_review_its_own_words_and_each_row_its_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _after_rework(tmp_path, monkeypatch, capsys)
    run_root = run["run_root"]
    write_report(run_root.parents[1], run_root.name)
    notes = json.loads((run_root / "report.json").read_text(encoding="utf-8"))["review_notes"]
    assert notes["count"] == 2 and "kept" not in notes  # the mark is the row's, not the list's
    assert [(row.get("kept"), row.get("rework")) for row in notes["items"]] == [(True, None), (None, True)]
    markdown = (run_root / "report.md").read_text(encoding="utf-8")
    assert markdown.index(KEPT_REPORT) < markdown.index(REWORK_REPORT) and markdown.count("## Замечания ревью\n") == 1


def test_the_rows_of_the_two_reviews_carry_their_group_and_the_two_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _after_rework(tmp_path, monkeypatch, capsys)
    notes = review_notes(run["run_root"], run["attempt_id"])
    assert [(row["message"], row.get("kept"), row.get("rework")) for row in notes["texts"]] == [(FIRST_KEPT, True, None), (SECOND, None, True)]
    assert len(notes["paths"]) == 2 and notes["path"] in notes["paths"] and "kept" not in notes
    assert all(Path(path).is_file() for path in notes["paths"])


@pytest.mark.parametrize("gone", ["the map of the control errors", "the answer of the first review"])
def test_the_notes_of_the_rework_review_stay_when_what_the_first_review_needs_is_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], gone: str) -> None:
    from tools import review_canaries

    run = _after_rework(tmp_path, monkeypatch, capsys)
    real = model_records.read_model_stage_artifact

    def missing(*_args: object, **_kwargs: object) -> list:
        raise OSError("gone")

    def first_gone(root: Path, attempt: str, stage: str, digest: str, state: object = None) -> object:
        if stage == "tc-reviewer:canonical":
            raise OSError("gone")
        return real(root, attempt, stage, digest, state)

    monkeypatch.setattr(*((review_canaries, "verify", missing) if gone.startswith("the map") else (model_records, "read_model_stage_artifact", first_gone)))
    notes = review_notes(run["run_root"], run["attempt_id"])
    assert [(row["message"], row.get("rework")) for row in notes["texts"]] == [(SECOND, True)] and "paths" not in notes  # they depend on neither


def test_the_first_review_is_read_with_the_journal_the_command_has(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _after_rework(tmp_path, monkeypatch, capsys)
    real, seen = model_records.read_model_stage_artifact, []

    def watching(root: Path, attempt: str, stage: str, digest: str, *rest: object, **named: object) -> object:
        seen.append((stage, named.get("state") is not None))
        return real(root, attempt, stage, digest, *rest, **named)

    monkeypatch.setattr(model_records, "read_model_stage_artifact", watching)
    review_notes(run["run_root"], run["attempt_id"])
    assert ("tc-reviewer:canonical", True) in seen and ("tc-generator:rework-1", True) in seen  # the two new reads are handed the journal the command derived


def test_the_notes_of_the_first_review_are_given_the_cases_the_review_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_report

    run = _after_rework(tmp_path, monkeypatch, capsys)
    real, given = run_report._live_notes, []

    def spy(rows: object, controls: object, owners: object, changed: object, read: object = ()) -> list:
        given.append(set(read))
        return real(rows, controls, owners, changed, read)

    monkeypatch.setattr(run_report, "_live_notes", spy)
    review_notes(run["run_root"], run["attempt_id"])
    assert given == [set(canary_cases(run))]  # the removed case among them: a bare number of it is that case, not a figure


def test_a_rework_given_up_leaves_the_notes_of_the_cases_kept_and_hides_those_of_the_case_taken_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_review import boundary_and_removed, finding
    from tests.test_rework_stage import STAGE, _reviewed
    from tests.test_stage_steps import _call
    from tools import pilot_state

    def findings(run: dict) -> list:
        one, two = canary_cases(run)
        return [*boundary_and_removed(run), finding("BLOCKING", [one], "Нет проверки состояния."), finding("WARNING", [two], FIRST_KEPT), finding("INFO", [one], FIRST_CHANGED)]

    run = _reviewed(tmp_path, monkeypatch, findings=findings)[0]  # the rework is not answered: it can be given up
    assert _call(capsys, "submit", run["run_root"], STAGE, "--abort", "REWORK_UNUSABLE")[0] == 0
    assert pilot_state.read_effective_canonical_if_present(run["run_root"], run["attempt_id"]) is not None  # the set is out, without the case sent back
    assert _texts(run) == [FIRST_KEPT]
    notes = review_notes(run["run_root"], run["attempt_id"])
    assert [(row.get("kept"), row.get("rework")) for row in notes["texts"]] == [(True, None)] and "paths" not in notes and "kept" not in notes
    write_report(run["run_root"].parents[1], run["run_root"].name)
    questions = (run["run_root"] / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert QUESTIONS_HEAD in questions and REWORK_HEAD not in questions


def test_the_questions_of_a_set_accepted_whole_keep_their_words(caught_with_notes: dict) -> None:
    run_root = caught_with_notes["run_root"]
    write_report(run_root.parents[1], run_root.name)
    questions = (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "Ревью приняло кейсы; это мелочи, кейсы код не менял." in questions and QUESTIONS_HEAD not in questions and REWORK_HEAD not in questions
    notes = review_notes(run_root, caught_with_notes["attempt_id"])
    assert notes["count"] and not {"kept", "paths"} & set(notes) and not any({"kept", "rework"} & set(row) for row in [*notes["items"], *notes["texts"]])


def test_a_note_on_the_place_of_a_twin_reaches_nobody(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_review import canary_answer, fake_seed, finding, submit_review
    from tests.helpers_run import generated_run
    from tools import review_canaries, stage_steps

    def with_twin(document, human=()):
        work, rows = fake_seed(document)
        second = work["test_cases"][1]
        step, exp = second["steps"][0], second["steps"][0]["expectations"][0]
        twin = {"canary_id": "TWIN-1", "class": "twin", "case_id": second["case_id"], "step_id": step["step_id"], "expectation_id": exp["expectation_id"],
                "assertion_id": None, "field": "expectation", "original": exp["text"], "mutated": exp["text"], "markers": []}
        return work, review_canaries.Seeded([rows[0], twin])

    run = generated_run(tmp_path)
    monkeypatch.setattr(review_canaries, "seed", with_twin)
    stage_steps.prepare(run["run_root"], "tc-reviewer:canonical", invocation_id="reviewer-subagent-1", fresh_context=True)
    first, twin = review_canaries.verify(run["run_root"], run["attempt_id"])[:2]
    findings = [finding("BLOCKING", [first["case_id"], first["step_id"], first["expectation_id"]], CONTROL),
                finding("WARNING", [twin["expectation_id"]], f"{LEAK} порядок частей неудачен."), finding("INFO", [twin["case_id"]], REAL)]
    submit_review(run, canary_answer(run, "ТРЕБУЕТ ДОРАБОТКИ", findings=findings))
    assert _texts(run) == [REAL] and LEAK not in "".join(_texts(run))


# --- C7b: the second review of the automation does not read the files that did not change: the notes of the first review about them stay -----------------------

FIRST_AUTO, SECOND_AUTO = "Первый круг: имя теста TC-batch-a-003 ничего не говорит о пустой части.", "Второй круг: проверка TC-batch-a-001 неточна."
FIRST_AUTO_SAID, SECOND_AUTO_SAID = FIRST_AUTO.replace("TC-batch-a-003", "ТК-3"), SECOND_AUTO.replace("TC-batch-a-001", "ТК-1")  # the questions of the analyst say a case as «ТК-n» (C22 step 3)
KEPT_AUTO = "Замечания первого ревью автотестов к местам, которых второе ревью не читало (с тех пор они не менялись). Это мелочи; автотесты код не менял."
REWORK_AUTO = "Замечания ревью автотестов после доработки. Это мелочи; автотесты код не менял."


def _a_note(message: str, *related: str, severity: str = "WARNING", code: str = "WEAK_NAME") -> dict:
    return {"severity": severity, "code": code, "message": message, "evidence": ["relation"], "related_ids": list(related)}


FIRST_FINDINGS = [_a_note("Проверка слабая.", "TC-batch-a-001", severity="BLOCKING", code="WEAK_ASSERT"), _a_note(FIRST_AUTO, "TC-batch-a-003"),
                  _a_note("Это место второе ревью прочло.", "TC-batch-a-001", code="READ_BY_SECOND"), _a_note("Чужое место.", "FILE-9", code="UNKNOWN_ID")]  # the schema wants an ID in each finding: «no place» is the unit test's


def _autotest_rounds(tmp_path: Path, first: list, second: list, changed: tuple[str, ...] = ("FILE-1",), verdict: str = "ПРИНЯТО") -> tuple[Path, str]:
    """Four cases, four files; the first review sent the case 1 back, the second revision changed *changed* and was reviewed with *second*."""
    from tests import helpers_mode_b
    from tests.helpers_short import full_rows, generated, shaped_document

    document = shaped_document(*({"steps": [1]} for _ in range(4)))
    files = {f"FILE-{number}": f"def test_{number}():\n    assert {number} == {number}\n" for number in range(1, 5)}
    methods = {f"TC-batch-a-00{number}": (f"FILE-{number}", f"SYMBOL-00{number}") for number in range(1, 5)}
    original = helpers_mode_b.automation

    def automation(doc: dict, revision: int = 1, **kwargs: object) -> dict:
        built = original(doc, revision, **kwargs)["artifacts"]  # the source and the digests of the first revision and its review
        answer = generated(doc, dict(files), methods, revision=revision)
        answer["artifacts"].update({key: built[key] for key in ("source", "predecessor_automation_sha256", "correction_review_sha256")})
        answer["artifacts"]["implementation_relations"] = full_rows(doc, methods)
        for row in answer["artifacts"]["generated_files"] if revision == 2 else ():
            if row["file_id"] in changed:
                row["content"] += "# corrected\n"
                row["content_digest"] = "sha256:" + hashlib.sha256(row["content"].encode("utf-8")).hexdigest()
        return answer

    def review(reviewed: dict) -> None:
        report = reviewed["artifacts"]["autotest_review"]
        report["findings"] = copy.deepcopy(first if report["automation_revision"] == 1 else second)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(helpers_mode_b, "automation", automation)
        return helpers_mode_b.automation_chain(tmp_path, ["ТРЕБУЕТ ДОРАБОТКИ", verdict], document=document, edit_review=review)


@pytest.fixture(scope="module")
def first_only(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    return _autotest_rounds(tmp_path_factory.mktemp("auto-first-only"), FIRST_FINDINGS, [])  # the second review read FILE-1 and accepted without a word


def _answer_path(root: Path, attempt: str, stage: str) -> str:
    from tools.pilot_state import derive_state, read_model_stage_artifact

    row = next(row for row in derive_state(root)["events"] if row.get("attempt_id") == attempt and row["event_type"] == "MODEL_RESPONSE_RECEIVED" and row["stage_instance_id"] == stage)
    return str(root / read_model_stage_artifact(root, attempt, stage, str(row["artifact_digest"]))["path"])


def test_the_note_of_the_first_review_on_a_file_the_second_did_not_read_stays_after_a_short_second_review(first_only: tuple[Path, str]) -> None:
    root, attempt = first_only
    notes = review_notes(root, attempt, "autotests")
    assert [(row["message"], row["related_ids"], row.get("kept"), row.get("rework")) for row in notes["texts"]] == [(FIRST_AUTO, ["TC-batch-a-003"], True, None)]
    assert notes["count"] == 1 and notes["items"][0]["dropped_ids"] == 0
    assert notes["path"] == _answer_path(root, attempt, "autotest-reviewer:r1") and "paths" not in notes  # the answer that gave the note


def test_the_note_reaches_status_the_report_and_the_questions(first_only: tuple[Path, str], capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt = first_only
    project = root.parents[1]
    cmd_status(SimpleNamespace(project=str(project), run=root.name))
    status = json.loads(capsys.readouterr().out)
    assert status["autotest_review_notes"] == {"count": 1, "path": _answer_path(root, attempt, "autotest-reviewer:r1")}
    write_report(project, root.name)
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    markdown = (root / "report.md").read_text(encoding="utf-8")
    assert report["autotest_review_notes"]["count"] == 1 and report["autotest_review_notes"]["items"][0]["kept"] is True
    assert "## Замечания ревью автотестов" in markdown and "Замечания первого ревью автотестов к местам, которых второе ревью не читало; текст — в questions-for-analyst.md." in markdown
    questions = (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert KEPT_AUTO in questions and FIRST_AUTO_SAID in questions and "Это место второе ревью прочло." not in questions
    assert FIRST_AUTO not in markdown and "## Замечания ревью\n" not in markdown  # no text of a model in the report, no section of the cases


def test_both_reviews_speak_each_of_the_places_it_read_in_two_groups_with_both_answers(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt = _autotest_rounds(tmp_path, FIRST_FINDINGS, [_a_note(SECOND_AUTO, "TC-batch-a-001", code="SECOND")])
    notes = review_notes(root, attempt, "autotests")
    assert [(row["message"], row.get("kept"), row.get("rework")) for row in notes["texts"]] == [(FIRST_AUTO, True, None), (SECOND_AUTO, None, True)]
    assert notes["paths"] == [_answer_path(root, attempt, "autotest-reviewer:r1"), _answer_path(root, attempt, "autotest-reviewer:r2")] and notes["path"] == notes["paths"][1]
    write_report(root.parents[1], root.name)
    questions = (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert questions.index(KEPT_AUTO) < questions.index(FIRST_AUTO_SAID) < questions.index(REWORK_AUTO) < questions.index(SECOND_AUTO_SAID)
    cmd_status(SimpleNamespace(project=str(root.parents[1]), run=root.name))
    assert json.loads(capsys.readouterr().out)["autotest_review_notes"] == {"count": 2, "path": notes["path"], "paths": notes["paths"]}  # status names the answers of both reviews


def test_a_second_review_that_read_everything_speaks_alone(tmp_path: Path) -> None:
    root, attempt = _autotest_rounds(tmp_path, FIRST_FINDINGS, [_a_note(SECOND_AUTO, "TC-batch-a-001", code="SECOND")], changed=("FILE-1", "FILE-2", "FILE-3", "FILE-4"))
    notes = review_notes(root, attempt, "autotests")
    assert [row["message"] for row in notes["texts"]] == [SECOND_AUTO] and not any(row.get("kept") for row in notes["texts"])  # the whole view: it read the place the first note is about
    assert review_notes(*_autotest_rounds(tmp_path / "again", FIRST_FINDINGS, [], changed=("FILE-1", "FILE-2", "FILE-3", "FILE-4")), "autotests")["count"] == 0


def test_the_blocking_finding_of_the_second_review_silences_its_own_notes_and_not_the_first(tmp_path: Path) -> None:
    second = [_a_note("Проверка слабая.", "TC-batch-a-001", severity="BLOCKING", code="WEAK_ASSERT"), _a_note(SECOND_AUTO, "TC-batch-a-001", code="SECOND")]
    root, attempt = _autotest_rounds(tmp_path, FIRST_FINDINGS, second, verdict="ТРЕБУЕТ ДОРАБОТКИ")
    assert [row["message"] for row in review_notes(root, attempt, "autotests")["texts"]] == [FIRST_AUTO]


def test_a_first_review_with_no_note_reads_no_answer_of_the_automation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt = _autotest_rounds(tmp_path, [FIRST_FINDINGS[0]], [])
    seen: list[str] = []
    real = model_records.read_model_stage_artifact

    def watching(run: Path, attempt_id: str, stage: str, digest: str, *rest: object, **named: object) -> object:
        seen.append(stage)
        return real(run, attempt_id, stage, digest, *rest, **named)

    monkeypatch.setattr(model_records, "read_model_stage_artifact", watching)
    assert review_notes(root, attempt, "autotests")["count"] == 0
    assert not [stage for stage in seen if stage.startswith("tc-to-autotest:")]  # nothing to tell: the plan is not made


def test_each_answer_is_read_once_with_the_journal_the_command_has(first_only: tuple[Path, str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt = first_only
    seen: list[tuple[str, bool]] = []
    real = model_records.read_model_stage_artifact

    def watching(run: Path, attempt_id: str, stage: str, digest: str, *rest: object, **named: object) -> object:
        seen.append((stage, named.get("state") is not None or bool(rest)))
        return real(run, attempt_id, stage, digest, *rest, **named)

    monkeypatch.setattr(model_records, "read_model_stage_artifact", watching)
    assert review_notes(root, attempt, "autotests")["count"] == 1
    mine = sorted(row for row in seen if row[0].startswith(("autotest-reviewer:", "tc-to-autotest:")))  # what the notes of the automation read; the effective document is read by its owner
    assert mine == [("autotest-reviewer:r1", True), ("autotest-reviewer:r2", True), ("tc-to-autotest:r1", True), ("tc-to-autotest:r2", True)]  # the two reviews and the two automations: once each


def test_the_first_automation_is_not_read_when_only_the_second_review_has_notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt = _autotest_rounds(tmp_path, [FIRST_FINDINGS[0]], [_a_note(SECOND_AUTO, "TC-batch-a-001", code="SECOND")])
    seen: list[str] = []
    real = model_records.read_model_stage_artifact

    def watching(run: Path, attempt_id: str, stage: str, digest: str, *rest: object, **named: object) -> object:
        seen.append(stage)
        return real(run, attempt_id, stage, digest, *rest, **named)

    monkeypatch.setattr(model_records, "read_model_stage_artifact", watching)
    notes = review_notes(root, attempt, "autotests")
    assert [row["message"] for row in notes["texts"]] == [SECOND_AUTO] and "paths" not in notes
    assert "tc-to-autotest:r1" not in seen and seen.count("tc-to-autotest:r2") == 1  # no note of the first review: no plan; the automation of the second only for the IDs


def test_the_review_of_the_automation_asks_for_no_control_errors(first_only: tuple[Path, str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import review_canaries

    def refused(*_args: object, **_kwargs: object) -> list:
        raise AssertionError("the control errors are those of the review of the cases")

    monkeypatch.setattr(review_canaries, "verify", refused)
    assert review_notes(*first_only, "autotests")["count"] == 1


def test_a_file_of_notes_of_the_review_alone_offers_no_answer_in_the_document(caught_with_notes: dict) -> None:
    run_root = caught_with_notes["run_root"]
    write_report(run_root.parents[1], run_root.name)
    questions = (run_root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "## Замечания ревью" in questions and "Отвечайте" not in questions, questions


@pytest.mark.parametrize("section", ["## Расхождения кода и требований", "## Главные вопросы — по требованиям № 2", "## 4.1", "## Неясности в требованиях", "## Вопросы генератора", "## Прочее"])
def test_a_section_with_questions_keeps_the_offer_to_answer_in_the_document(section: str) -> None:
    assert _asks_the_document(f"# Вопросы аналитику\n\n{section}\n\n- вопрос\n\n## Замечания ревью\n\n- мелочь\n")
