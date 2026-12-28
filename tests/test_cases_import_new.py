"""upd-a: ``scan --cases`` with ``--docs`` — a document requirement no case of the CSV links stays a requirement; the generator
writes new cases for it beside the imported ones (Key empty), the imported cases are checked as before."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.test_cases_import_docs import LINKS, _changed, _fragment
from tests.test_requirement_traceability import canonical_fixture
from tests.helpers_run import shared_docs_to_plan
from tools.batch_assembly import _size_split
from tools.pilot_state import derive_state
from tools.review_view import _import_gaps, render
from tools.run_report import write_report

NEW = 2  # the index of the new case in the fragment: after the two imported ones


def _receipt(run: dict) -> dict:
    from tools.pilot_state import read_attempt_receipt

    [batch] = run["plan"]["batches"]
    return read_attempt_receipt(run["root"], run["attempt_id"], "imported-cases-" + batch["batch_id"], "ARTIFACT_PUBLISHED")["record"]["imported"]


def _submit(run: dict, value: dict) -> tuple[int, dict]:
    [batch] = run["plan"]["batches"]
    stage = f"tc-generator:{batch['batch_id']}"
    code, prepared = prepare_stage(run["root"], stage)
    assert code == 0, prepared
    return submit_stage(run["root"], stage, value)


def test_the_skeleton_of_the_batch_names_the_requirements_to_write_cases_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    assert _receipt(run)["write"] == ["SREQ-0002"] and len(_receipt(run)["cases"]) == 2


def test_new_cases_beside_the_imported_ones_are_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    code, answered = _submit(run, _fragment(run))
    assert code == 0, answered.get("message")


def test_a_requirement_without_a_case_left_without_a_new_case_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)

    def drop(value: dict) -> None:
        del value["test_cases"][NEW]

    code, refused = _submit(run, _changed(_fragment(run), drop))
    assert code == 2 and refused["code"] == "BATCH_UNCOVERED_REQUIREMENT", refused


def test_a_new_case_with_a_zephyr_key_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)

    def key(value: dict) -> None:
        value["test_cases"][NEW]["management"]["external_keys"] = {"zephyr_scale": "TC-1"}

    code, refused = _submit(run, _changed(_fragment(run), key))
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and f"/test_cases/{NEW}/management" in refused["message"], refused


def test_a_case_traced_to_a_new_and_to_an_imported_requirement_counts_as_imported_and_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)

    def mixed(value: dict) -> None:
        first = value["test_cases"][0]["requirement_ids"][0]
        value["test_cases"][NEW]["requirement_ids"].insert(0, first)  # in the order of the requirements, as the canon wants

    code, refused = _submit(run, _changed(_fragment(run), mixed))
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and "/test_cases:" in refused["message"], refused


def test_a_new_case_traced_only_to_an_imported_requirement_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)

    def stolen(value: dict) -> None:
        value["test_cases"][NEW]["requirement_ids"] = [value["test_cases"][0]["requirement_ids"][0]]

    code, refused = _submit(run, _changed(_fragment(run), stolen))
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and "/test_cases: кейсов 3" in refused["message"], refused
    assert "новые кейсы пишутся только требованиям из `write`; проверку для требования с кейсом не добавляй" in refused["message"], refused


def test_a_refusal_points_at_the_array_of_the_fragment_when_a_new_case_stands_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)

    def first(value: dict) -> None:
        cases = value["test_cases"]
        cases.insert(0, cases.pop(NEW))  # the array: new, imported, imported
        for number, case in enumerate(cases, start=1):
            case["display_order"] = number
        cases[2]["title"] += "!"

    code, refused = _submit(run, _changed(_fragment(run), first))
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and "/test_cases/2/title" in refused["message"], refused


def test_a_requirement_the_human_left_out_on_the_pause_gets_no_new_cases_in_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch, exclude=("SREQ-0002",))
    write_report(run["project"], run["root"].name)
    report = json.loads((run["root"] / "report.json").read_text(encoding="utf-8"))
    assert report["import"]["gaps"] == [{"source_requirement_id": "SREQ-0002"}] and report["import"]["new"] == []
    assert "новые кейсы под них пишет генератор): 0" in (run["root"] / "report.md").read_text(encoding="utf-8")
    assert "генератор пишет под него" not in (run["root"] / "questions-for-analyst.md").read_text(encoding="utf-8")


def test_a_case_whose_requirements_are_all_left_out_is_named_and_not_called_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch, exclude=("SREQ-0001", "SREQ-0003"))  # both requirements of the case of row 2
    write_report(run["project"], run["root"].name)
    imported = json.loads((run["root"] / "report.json").read_text(encoding="utf-8"))["import"]
    text = (run["root"] / "report.md").read_text(encoding="utf-8")
    assert imported["left_out"] == [2] and "- не вошли в набор: 1 кейс из вашего CSV (строки 2) — " in text, (imported, text)
    assert not any(row["row"] == 2 for rows in imported["verdicts"].values() for row in rows), imported


def test_the_review_view_names_no_new_cases_for_a_requirement_left_out_on_the_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch, exclude=("SREQ-0002",))
    assert _import_gaps(run["root"], derive_state(run["root"]))[0] == []


def test_the_cases_the_human_wrote_are_the_imported_ones_not_the_new_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_review_canaries import _candidate
    from tools.review_view import _human_cases

    run = shared_docs_to_plan(tmp_path, monkeypatch)
    run["run_root"] = run["root"]
    assert _submit(run, _fragment(run))[0] == 0
    document = _candidate(run)
    ids = [case["case_id"] for case in document["test_cases"]]
    assert _human_cases(run["root"], derive_state(run["root"]), document) == set(ids[:NEW])  # the case after them is the generator's
    assert len(ids) == NEW + 1


def test_a_receipt_of_the_import_that_cannot_be_read_makes_every_case_a_human_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_review_canaries import _candidate
    from tools import pilot_state
    from tools.review_view import _human_cases

    run = shared_docs_to_plan(tmp_path, monkeypatch)
    run["run_root"] = run["root"]
    assert _submit(run, _fragment(run))[0] == 0
    document, state = _candidate(run), derive_state(run["root"])
    monkeypatch.setattr(pilot_state, "read_attempt_receipt", lambda *_args: (_ for _ in ()).throw(OSError("lost")))
    assert _human_cases(run["root"], state, document) == {case["case_id"] for case in document["test_cases"]}  # the view says "do not judge the text": no text error in any case


def _rework(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], number: int, links=LINKS, edit=None) -> tuple[int, dict]:
    """The review sends case ``number`` (1-based) back; the generator answers the rework with a new title (or ``edit(case)``): ``submit`` of ``tc-generator:rework-1``."""
    import copy

    from tests.test_review_canaries import _answer, _boundary_and_removed, _candidate, _finding, _open, _select
    from tests.test_rework_stage import STAGE
    from tests.test_stage_steps import _call, _put
    from tools import orchestrate_test_case_revision as orchestrate, review_steps

    run = shared_docs_to_plan(tmp_path, monkeypatch, links=links)
    run["run_root"] = run["root"]
    monkeypatch.setattr(orchestrate, "reject_share", lambda *_args: 50)
    monkeypatch.setattr(review_steps, "reject_share", lambda *_args: 50)
    monkeypatch.setattr(orchestrate, "rework_rounds", lambda *_args: 1)
    monkeypatch.setattr(review_steps, "rework_rounds", lambda *_args: 1)
    assert _submit(run, _fragment(run))[0] == 0
    _open(run, monkeypatch)
    target = _candidate(run)["test_cases"][number - 1]
    findings = [*_boundary_and_removed(run), _finding("BLOCKING", [target["case_id"]], "Нет проверки состояния.")]
    assert _select(run, _answer(run, "ТРЕБУЕТ ДОРАБОТКИ", findings=findings))["status"] == "REWORK_PENDING"
    assert _call(capsys, "prepare", run["root"], STAGE)[0] == 0
    answer = copy.deepcopy(target)
    (edit or (lambda case: case.update(title="Доработанный кейс")))(answer)
    _put(run["root"], STAGE, {"schema_version": "1.0.0", "status": "COMPLETE", "batch_id": "rework-1", "test_cases": [answer]})
    return _call(capsys, "submit", run["root"], STAGE)


def test_a_rework_may_not_rewrite_the_human_title_of_an_imported_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, refused = _rework(tmp_path, monkeypatch, capsys, 1)
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and "/test_cases/0/title" in refused["message"], refused


def test_a_rework_may_rewrite_the_text_of_a_new_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, answered = _rework(tmp_path, monkeypatch, capsys, NEW + 1)
    assert code == 0, answered


def test_the_review_view_names_the_cases_the_generator_wrote_by_their_ids() -> None:
    document = canonical_fixture()
    human = {case["case_id"] for case in document["test_cases"]} - {"TC-batch-a-001"}
    text = render(document, imported=True, human=human, import_gaps=(["SREQ-batch-a-001"], [])).decode("utf-8")
    assert ("- Импорт: текст кейсов TC-batch-a-001 написал генератор (новые кейсы для пробелов и переписанные по вердикту rewrite) — его оценивай"
            " и правь как обычно; приоритет и поля Zephyr у переписанных — человека") in text
    assert "написал генератор" not in text.split("- Импорт с документами:")[1].splitlines()[0]  # the gaps line says nothing of whose text it is
    every = render(document, imported=True, human={case["case_id"] for case in document["test_cases"]}).decode("utf-8")
    assert "- Импорт: кейсов, текст которых написал генератор, нет — текст всех кейсов взят из CSV человека" in every


def test_the_size_estimate_counts_a_requirement_without_a_case_by_its_text() -> None:
    text = "т" * 100  # 200 bytes
    source = [{"source_requirement_id": "SREQ-1", "display_order": 1, "text": text}]
    imported = {"cases": [], "gaps": [{"source_requirement_id": "SREQ-1", "text": text}]}
    _groups, notes = _size_split(source, 1_000_000, 0, None, {}, imported)
    assert "оценка ответа 8400 Б" in notes[0], notes


@pytest.fixture
def every_requirement_has_a_case():
    saved = list(LINKS)
    LINKS[:] = [saved[0], {"row": 3, "source_requirement_ids": ["SREQ-0002"], "verdict": "fits"}]  # the default links of the helpers of test_cases_import_docs
    yield
    LINKS[:] = saved


def test_a_run_without_a_requirement_lacking_a_case_keeps_its_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, every_requirement_has_a_case) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    assert run["marker"] == BASE_MARKER and run["imported"]["digest"] == BASE_IMPORTED
    assert "write" not in _receipt(run) and run["imported"]["gaps"] == []


# the digests of the merged marker and of the skeleton of this run (before upd-a: 17a9c0fb…, 2aefa82e…; upd-b2: every row of a plain document carries its verdict)
BASE_MARKER = "sha256:d02d57a1c43c786005c64ee4fbd043ef988ececba9759395a4f65c212ea9eb99"
BASE_IMPORTED = "sha256:e8c13a359655b28d931c4a459bcf3c67769981072c68528b7472999f8c60ff00"


REVIEW = "tc-reviewer:canonical"


def _autofix(run: dict, number: int, before_submit=None) -> tuple[int, dict]:
    """The generator answers the batch, the reviewer fixes the title of case ``number`` (1-based, as the generator numbers): ``submit`` of the review."""
    from tools.canonical_document import document_sha256
    from tools.orchestrate_test_case_revision import journal_assembly
    from tools.review_edits import reviewer_successor

    assert _submit(run, _fragment(run))[0] == 0
    code, prepared = prepare_stage(run["root"], REVIEW, "--invocation-id", "reviewer-1", "--fresh-context", "yes")
    assert code == 0, prepared
    if before_submit is not None:
        before_submit()
    candidate = journal_assembly(run["root"], run["attempt_id"])[0]
    case = candidate["test_cases"][number - 1]
    selected = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": document_sha256(candidate)}
    edits = [{"correction_id": "FIX-1", "case_id": case["case_id"], "field": "title", "old": case["title"], "new": case["title"] + "."}]
    report = {"verdict": "AUTO_FIX_APPLIED", "candidate": selected, "reviewed_case_ids": [item["case_id"] for item in candidate["test_cases"]],
              "corrections": [{"id": "FIX-1", "correction_kind": "MECHANICAL", "related_ids": [case["case_id"]], "description": "опечатка в названии", "evidence": ["REQ"]}],
              "findings": []}
    successor = reviewer_successor(candidate, {"validation_report": report, "successor_edits": edits})
    report["effective"] = {"document_id": successor["document_id"], "revision": successor["revision"], "document_sha256": document_sha256(successor)}
    return submit_stage(run["root"], REVIEW, {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report, "successor_edits": edits}, "warnings": []})


def test_a_review_fix_of_the_text_of_a_new_case_is_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, answered = _autofix(shared_docs_to_plan(tmp_path, monkeypatch), NEW + 1)
    assert code == 0, answered


def test_a_review_fix_of_an_import_is_refused_when_the_receipt_of_the_import_is_lost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    code, refused = _autofix(run, 1, lambda: (run["root"] / "receipts" / f"{run['attempt_id']}.imported-cases.json").unlink())
    assert code == 2 and "MODEL_INPUTS_MISMATCH" in str(refused), refused  # was: the check of the human fields went off and the fix of an imported case was accepted


def test_a_review_fix_of_the_text_of_an_imported_case_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, refused = _autofix(shared_docs_to_plan(tmp_path, monkeypatch), 1)
    assert code == 2 and "IMPORT_HUMAN_FIELD_CHANGED" in refused["message"], refused


def test_requirements_one_imported_case_joins_stay_one_batch_over_the_budget() -> None:  # review 9b2e8a65 G1
    case = {"source_requirement_ids": ["SREQ-1", "SREQ-2"], "title": "т" * 300, "objective": "o", "preconditions": [], "steps": []}
    source = [{"source_requirement_id": f"SREQ-{number}", "display_order": number, "text": "x"} for number in (1, 2)]
    batches, notes = _size_split(source, 2000, 0, None, {}, {"cases": [case]})  # the case is over the batch budget
    assert batches == [["SREQ-1", "SREQ-2"]]
    assert notes[-1] == ("BATCH_GROUP_OVER_BUDGET: группа SREQ-1, SREQ-2 — оценка ответа 3993 Б больше порога пачки 1571 Б; "
                         "кейсы импорта связывают её требования, кейс не делится между пачками — одна пачка")  # approved 27.11, texts p. 9


def _review_of(kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], set[str], list[dict], str, dict]:
    """The review of an import opened with the real seed: ``(case IDs, the human set given to seed, the control errors, the cases the view
    names as the generator's (one a line), the run)``."""
    import re

    from tests.helpers import answer_stage
    from tests.helpers_review import assembled_candidate, open_with_canaries
    from tests.helpers_run import batch_stage, csv_to_generator, manual_fragment
    from tests.test_cases_rewrite import _plan
    from tools import pilot_state, review_canaries
    from tools.canonical_document import document_sha256

    if kind == "no-docs":
        run = csv_to_generator(tmp_path, monkeypatch)
        assert answer_stage(run["root"], batch_stage(run), manual_fragment(run["plan"], run["context"], run["imported"], 0))[0] == 0
    else:
        run = _plan(tmp_path, monkeypatch) if kind == "rewrite" else shared_docs_to_plan(tmp_path, monkeypatch)

        def say_literal(value: dict) -> None:  # the generator's text carries a literal of the requirement: a text control error may fit it
            value["test_cases"][0]["steps"][0]["expectations"][0]["text"] = "Возвращена строка «a:b»; не «x:y»"

        assert _submit(run, _changed(_fragment(run), say_literal) if kind == "rewrite" else _fragment(run))[0] == 0
    run["run_root"] = run["root"]
    if kind == "lost":  # the receipt of the import cannot be read when the view is made
        real = pilot_state.read_attempt_receipt

        def read(root, attempt_id, name, *rest):
            if name == "imported-cases":
                raise OSError("lost")
            return real(root, attempt_id, name, *rest)

        monkeypatch.setattr(pilot_state, "read_attempt_receipt", read)
    seen: list[tuple[set[str], list[dict]]] = []
    real_seed = review_canaries.seed

    def spy(document, human=()):
        work, rows = real_seed(document, human)
        seen.append((set(human), [dict(row) for row in rows]))
        return work, rows

    monkeypatch.setattr(review_canaries, "seed", spy)
    open_with_canaries(run, monkeypatch, seed=False)
    document = assembled_candidate(run)
    view = review_canaries.view_target(run["root"], document_sha256(document)).read_text(encoding="utf-8")
    generator = {item for line in view.splitlines() if "написал генератор" in line for item in re.findall(r"TC-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", line)}
    ids = [case["case_id"] for case in document["test_cases"]]
    assert generator <= set(ids) and seen
    run["view"] = view
    return ids, seen[-1][0], seen[-1][1], "\n".join(sorted(generator)), run


@pytest.mark.parametrize("kind", ["docs", "rewrite", "no-docs", "lost"])
def test_the_view_tells_to_judge_the_text_of_a_case_exactly_when_a_text_control_error_may_lie_in_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    ids, human, rows, named, _run = _review_of(kind, tmp_path, monkeypatch)
    judged = set(named.splitlines())  # the cases the view names as the generator's: their text is judged as always
    assert judged == set(ids) - human, (kind, sorted(judged), sorted(human))  # one set for the view and for the seeding
    assert not [row for row in rows if row["field"] in ("expectation", "test_data") and row["case_id"] not in judged], kind


def test_an_import_with_no_machine_part_says_why_no_control_error_is_put(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import review_canaries

    _ids, _human, rows, _named, run = _review_of("no-docs", tmp_path, monkeypatch)
    assert not rows
    assert review_canaries.summary(run["root"], run["attempt_id"])["note"] == (
        "контроль ревьюера не измерен: контрольной ошибке негде лечь — текст кейсов человека при импорте не меняется, а в остальном места для неё не нашлось")


def test_the_summary_reads_the_manifest_only_for_an_import_with_no_control_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import cases_import, review_canaries

    asked: list[int] = []
    real = cases_import.cases_path
    monkeypatch.setattr(cases_import, "cases_path", lambda root: (asked.append(1), real(root))[1])
    _ids, _human, rows, _named, run = _review_of("no-docs", tmp_path, monkeypatch)
    assert not rows
    asked.clear()
    review_canaries.summary(run["root"], run["attempt_id"])
    assert len(asked) == 1  # no control error put: the sign of an import is asked once
    row = {"canary_id": "CAN-1", "class": "boundary", "case_id": "TC-1", "step_id": "S", "expectation_id": "E", "assertion_id": None,
           "field": "expectation", "original": "a", "mutated": "b", "markers": ["b"]}
    review_canaries.outcome([row], None, lambda: asked.append(2) or True)
    assert asked == [1]  # a control error is put: nobody asks


def test_a_lost_receipt_says_so_in_the_view_and_does_not_say_there_is_no_generator_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    *_rest, run = _review_of("lost", tmp_path, monkeypatch)
    assert "- Импорт: квитанция импорта не читается: какие кейсы написал генератор, определить нельзя" in run["view"]
    assert "написал генератор, нет" not in run["view"]
