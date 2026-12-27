"""v0.10, С15: one decision about what a repeat takes from an earlier run.

``scan`` (the suggestion), ``next`` (the plan of a repeat) and ``prepare --reuse-from`` read the same conditions and say a reason in the same words: a reason is a code
of ``carry_records.REASONS`` and a text of that table, the fingerprints and the names of the inputs stand apart in ``details``.  What the code decides piece by piece stays
in ``test_carry.py``, ``test_marker_reuse.py`` and ``test_reuse_cases.py``.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import letter_digest
from tests.helpers_project import CSV, python_project, write
from tests.helpers_run import DOCS, scan_nested
from tests.test_carry import _accepted, _samples
from tests.helpers_review import verdict_file
from tests.test_carry_flow import _all_carried, _lines, _prepare, _repeat, _submit
from tests.test_pack_profile import copy_profile
from tests.test_reuse_cases import _all, _follow, _source
from tools import carry, carry_records, model_inputs, run_report
from tools.pilot_state import derive_state
from tools.carry import marker_reuse_suggestion

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("verdict1") / "pack", "cases-only")


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Three requirements, a batch each, their cases accepted by the review: the one accepted run of the project, every repeat below is a run beside it."""
    run = flows._front(pack, tmp_path_factory.mktemp("verdict-source"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


def _says(offered: dict) -> tuple[str, str]:
    """The reason the scan gives for the cases of a repeat: that of its ``cases`` where it has one, else the one of the whole suggestion."""
    row = offered.get("cases") or offered
    return row["code"], row["reason"]


# ---- the table of reasons -------------------------------------------------------------------------------------------------------------

def test_every_reason_has_one_text() -> None:
    assert {"NO_CARRY_CSV", "NO_SOURCE", "OTHER_MODULE", "REVIEW_NOT_ACCEPTED", "DRIFT", "PACK_UPDATED", "PACK_OLD", "INPUTS_DIFFER", "SAMPLES_DIFFER",
            "CODE_DIFFERS", "SECTION_DOC_EDITED", "SOURCE_CSV", "NO_BLOCKS", "DOC_EDITED_LATER", "CASES_OF_OTHER_RUN"} <= carry.REASONS.keys()
    bodies = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / "tools").glob("*.py")}
    for code, text in carry.REASONS.items():
        fixed = max(re.split(r"\{[^}]*\}", text), key=len).strip()
        if len(fixed) >= 24:  # a short piece is a word of many reasons; a long one stands in the table alone
            assert [name for name, body in bodies.items() if fixed in body] == ["carry_records.py"] and bodies["carry_records.py"].count(fixed) == 1, code


def test_a_refusal_keeps_its_code_and_says_one_text() -> None:
    refused = carry.reason_for("PACK_UPDATED", source_pack="sha256:aaaaaaaa11", this_pack="sha256:bbbbbbbb22")
    assert not isinstance(refused, str) and refused.code == "PACK_UPDATED"
    assert carry.say(refused) == carry.REASONS["PACK_UPDATED"] and "aaaaaaaa" not in carry.say(refused)
    assert refused.details == {"source_pack": "sha256:aaaaaaaa11", "this_pack": "sha256:bbbbbbbb22"}
    assert carry.reason_line("1f67a1d2", refused) == f"прогон 1f67a1d2: {carry.say(refused)}"
    assert carry.reason_line("1f67a1d2", carry.reason_for("NO_CARRY_CSV")) == carry.say(carry.reason_for("NO_CARRY_CSV"))  # a reason of the whole run names no source


@pytest.mark.parametrize("ids, said", [
    ([f"TC-B4-{n:04d}" for n in range(1, 12)], "TC-B4-0001…0011"),
    (["TC-B1-0001", "TC-B3-0003"], "TC-B1-0001, TC-B3-0003"),
    (["TC-B1-0001", "TC-B1-0002"], "TC-B1-0001, TC-B1-0002"),
    (["SREQ-0004", "SREQ-0005", "SREQ-0006", "SREQ-0009"], "SREQ-0004…0006, SREQ-0009"),
    (["TC-B2-0007", "TC-B1-0001", "TC-B1-0002", "TC-B1-0003"], "TC-B2-0007, TC-B1-0001…0003"),
    (["TC-1", "TC-2", "TC-3"], "TC-1…3"),
    (["ТК-9", "ТК-10", "ТК-11", "ТК-12"], "ТК-9…12"),
    (["TC-0009", "TC-10", "TC-0011"], "TC-0009, TC-10, TC-0011"),
    ([], ""),
], ids=["a-run", "a-gap", "two-are-no-range", "requirements", "order-kept", "short-numbers", "numbers-of-the-document", "padded-and-not", "none"])
def test_ids_print_as_ranges(ids: list[str], said: str) -> None:
    assert carry.id_ranges(ids) == said


def test_no_dead_names() -> None:
    dead = ("reuse_flag", "source_for_plan", "_valid_explicit_target", "_public_question", "_safe_summary", "_explained_question", "_set_document_path",
            "_v2_matches_detected", "_v2_unsupported_fields", "_merge_additive", "NEVER_CARRIED", "_CASES_NEVER_CARRIED", "_pack_updated", "_has_earlier_runs", "explicit_target",
            "aggregate", "say_items", "WHOLE_SET_REVIEW", "source_target_invalid")  # what no caller reaches: it comes back with the one that calls it
    found = {name: path.name for path in (ROOT / "tools").glob("*.py") for name in dead if re.search(rf"\b{name}\b", path.read_text(encoding="utf-8"))}
    assert found == {}


# ---- scan and next, on the runs of a project ------------------------------------------------------------------------------------------

def test_an_edited_document_says_later_at_scan(pack: Path, source: dict) -> None:
    sid = source["run_root"].name
    root, attempt_id = _repeat(pack, source, _lines(3))  # the document is a file of the project: its inventory and its requirements both differ
    offered = marker_reuse_suggestion(root, attempt_id, only=sid)
    cases = offered["cases"]
    assert offered["run_id"] is None and offered["source_run_id"] == sid
    assert (cases["taken"], cases["code"], cases["reused"]) == ("later", "DOC_EDITED_LATER", False) and {"inventory", "requirements"} <= set(cases["details"]["inputs"])
    assert "какие кейсы перенесутся, скажет `next` после разметки" in cases["reason"]
    assert carry.plan_source(root, only=sid) == (sid, None)  # and it does: the groups are asked once the marking is there


def test_an_edited_document_and_another_file_say_code_differs_at_scan(pack: Path, source: dict) -> None:
    sid, extra = source["run_root"].name, source["project"] / "notes" / "extra.md"
    write(source["project"], "notes/extra.md", "Заметка.\n")
    try:  # the file stays while the run is read: its context receipt holds it, and a receipt is read against the files of the project
        root, attempt_id = _repeat(pack, source, _lines(3))
        cases, asked = marker_reuse_suggestion(root, attempt_id, only=sid)["cases"], carry.plan_source(root, only=sid)
    finally:
        extra.unlink()
    assert (cases["taken"], cases["code"]) == ("none", "CODE_DIFFERS") and "notes/extra.md" in cases["reason"]
    assert asked == (None, cases["reason"])


@pytest.mark.parametrize("case", ["PACK_OLD", "NO_CARRY_CSV", "DRIFT", "REVIEW_NOT_ACCEPTED"])
def test_scan_and_next_refuse_in_the_same_words(pack: Path, source: dict, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    sid = source["run_root"].name
    root, attempt_id = _repeat(pack, source, _lines(3))
    assert carry.plan_source(root, only=sid) == (sid, None)  # nothing patched: the cases are taken, so each refusal below is the patched condition's alone
    patch = {"PACK_OLD": lambda: monkeypatch.setattr(carry, "BEFORE_0_11", {model_inputs.skill_pack_digest()}),  # the copy of the package writes this manifest's fingerprint
             "NO_CARRY_CSV": lambda: monkeypatch.setattr(carry, "_csv_given", lambda _root: True),
             "DRIFT": lambda: monkeypatch.setattr(model_inputs, "_has_drifted", lambda _state, _attempt: True),
             "REVIEW_NOT_ACCEPTED": lambda: monkeypatch.setattr(model_inputs, "_review_verdict", lambda *_args: None)}[case]
    patch()
    code, said = _says(marker_reuse_suggestion(root, attempt_id, only=sid))
    assert code == case and carry.plan_source(root, only=sid) == (None, said)


def test_an_older_run_that_fits_is_taken_when_the_newer_is_refused(pack: Path, source: dict) -> None:
    sid = source["run_root"].name
    newer, _attempt = _repeat(pack, source, _lines(2))  # a run beside the accepted one: its marker answered, its cases never reviewed
    root, attempt_id = _repeat(pack, source, _lines(3))
    assert newer != root
    offered = marker_reuse_suggestion(root, attempt_id)
    assert offered["source_run_id"] == sid and offered["cases"]["taken"] == "later", offered  # the newest earlier run says «ревью нет»: the one that fits is the answer
    assert carry.plan_source(root) == (sid, None)


def test_the_first_run_that_fits_wins_whatever_the_older_ones_say(pack: Path, source: dict) -> None:
    sid = source["run_root"].name
    _repeat(pack, source, _lines(2))  # a run beside the accepted one, never reviewed: it is refused
    root, attempt_id = _repeat(pack, source, _lines())  # the document as the accepted run read it: its marker is offered
    stamp = (source["run_root"] / "events.jsonl").stat().st_mtime - 3600
    for other in source["project"].joinpath(".pilot-runs").iterdir():  # the search goes newest first by the journal: the accepted run is the newest earlier one, all the others are older
        if other != source["run_root"] and other != root and (other / "events.jsonl").is_file():
            os.utime(other / "events.jsonl", (stamp, stamp))
    offered = marker_reuse_suggestion(root, attempt_id)
    assert offered["run_id"] == sid, offered


def test_a_command_searches_the_earlier_runs_once(pack: Path, source: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _attempt_id = _repeat(pack, source, _lines(3))
    real, seen = carry.earlier_runs, []
    for module in (carry_records, carry):  # the pause and the choice ask the first, the carry the second
        monkeypatch.setattr(module, "earlier_runs", lambda *args, **how: seen.append(args) or real(*args, **how))
    carry.reuse_advice(root, "prepare", "plan")
    assert len(seen) == 1


# ---- the second round: the reason of the inputs, a receipt that does not read, the size of an answer, the cases of an older run -------------

def _whole_inventory_differs(monkeypatch: pytest.MonkeyPatch) -> None:
    """The marker is offered (the same documents) and the whole inventory of the project is not the source's: what the tests of an earlier run or a build directory do."""
    monkeypatch.setattr(model_inputs, "_input_differences", lambda *_args, **_how: [{"input": "inventory (состав проекта тот же)", "given": "sha256:a", "source": "sha256:b"}])


@pytest.mark.parametrize("never", ["NO_CARRY_CSV"])
def test_the_same_documents_keep_the_reason_of_the_inputs_where_no_cases_are_ever_carried(pack: Path, source: dict, monkeypatch: pytest.MonkeyPatch, never: str) -> None:
    sid = source["run_root"].name
    root, attempt_id = _repeat(pack, source, _lines())  # the document as the accepted run read it
    _whole_inventory_differs(monkeypatch)
    monkeypatch.setattr(carry, "cases_never_carried", lambda _root: carry.reason_for(never))
    offered = marker_reuse_suggestion(root, attempt_id, only=sid)
    cases = offered["cases"]
    assert offered["run_id"] == sid  # the marker is taken
    assert (cases["taken"], cases["code"]) == ("none", "INPUTS_DIFFER") and cases["reason"].startswith(f"прогон {sid}: входы иные: inventory")
    assert "inventory" in cases["details"]["names"] and "после правки документа" not in cases["reason"]  # the documents are the same: nothing was edited


@pytest.mark.parametrize("broken", [KeyError("context-selections"), OSError("receipt is gone")], ids=["key", "os"])
def test_a_receipt_of_the_offered_run_that_does_not_read_leaves_the_marker_offered(pack: Path, source: dict, monkeypatch: pytest.MonkeyPatch, broken: Exception) -> None:
    sid = source["run_root"].name
    root, attempt_id = _repeat(pack, source, _lines())
    _whole_inventory_differs(monkeypatch)

    def unreadable(*_args: object, **_how: object) -> None:
        raise broken

    monkeypatch.setattr(carry, "_frozen_files", unreadable)
    offered = marker_reuse_suggestion(root, attempt_id, only=sid)
    assert offered["run_id"] == sid and offered["stages"], offered  # the marker stays: the groups of a carry are what could not be read
    assert (offered["cases"]["taken"], offered["cases"]["code"]) == ("none", "INPUTS_DIFFER")


def test_an_answer_names_ten_changed_files_and_counts_the_rest(pack: Path, source: dict) -> None:
    sid, folder = source["run_root"].name, source["project"] / "notes_of_the_branch"
    folder.mkdir()
    for number in range(40):
        (folder / f"module_{number:03d}.md").write_text(f"Заметка {number}.\n", encoding="utf-8")
    try:  # the files stay while the run is read: its context receipt holds them
        root, attempt_id = _repeat(pack, source, _lines(3))
        offered = marker_reuse_suggestion(root, attempt_id, only=sid)
    finally:
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
    cases = offered["cases"]
    assert cases["code"] == "CODE_DIFFERS" and cases["details"]["files"]["count"] >= 40 and len(cases["details"]["files"]["paths"]) == 10, cases
    assert len(json.dumps(offered, ensure_ascii=False)) < 6000


def test_the_paths_and_the_differences_of_a_reason_are_ten_and_a_count(monkeypatch: pytest.MonkeyPatch) -> None:
    names = [f"docs/section_{number:03d}.md" for number in range(60)]
    monkeypatch.setattr(carry, "code_differences", lambda *_args, **_how: names)
    monkeypatch.setattr(carry, "section_documents", lambda *_args: set(names))
    refused = carry.code_refusal(Path("."), Path("."), {}, {}, {"root": Path(".")})
    assert refused.code == "SECTION_DOC_EDITED" and refused.details["paths"] == names[:10] and refused.details["count"] == 60
    monkeypatch.setattr(carry, "section_documents", lambda *_args: set())
    refused = carry.code_refusal(Path("."), Path("."), {}, {}, {"root": Path(".")})
    assert refused.code == "CODE_DIFFERS" and refused.details["files"] == {"count": 60, "paths": names[:10]} and carry.say(refused).endswith("и ещё 52")


def test_the_differences_of_a_marker_are_ten_rows_and_a_count(pack: Path, source: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    sid = source["run_root"].name
    root, attempt_id = _repeat(pack, source, _lines())
    rows = [{"input": f"квитанция контекста {number}", "given": "sha256:a", "source": "sha256:b"} for number in range(1, 61)]
    monkeypatch.setattr(model_inputs, "_marker_differences", lambda *_args, **_how: rows)
    offered = marker_reuse_suggestion(root, attempt_id, only=sid)
    assert offered["code"] == "INPUTS_DIFFER" and offered["differences"] == rows[:10] and offered["details"]["differences_count"] == 60
    assert len(offered["details"]["inputs"]) <= 10 and offered["reason"].endswith("и ещё 52") and "квитанция контекста 9" not in offered["reason"]


@pytest.fixture(scope="module")
def lone(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """One accepted run in a project of its own: the runs a test makes beside it are the only others."""
    run = flows._front(pack, tmp_path_factory.mktemp("verdict-lone"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


def test_the_cases_of_an_older_run_are_told_where_a_newer_run_gives_the_marker(pack: Path, lone: dict) -> None:
    sid = lone["run_root"].name
    newer, newer_attempt = _all_carried(pack, lone)  # the same requirements, the cases of the accepted run; its review sent them back
    code, opened = _prepare(pack, newer, "tc-reviewer:canonical", "--invocation-id", "reviewer-subagent-1", "--fresh-context", "yes")
    assert code == 0, opened
    sent_back = Path(verdict_file({"run_root": newer, "attempt_id": newer_attempt, "tmp": newer / "tmp"}, "ТРЕБУЕТ ДОРАБОТКИ")).read_bytes()
    _submit(pack, newer, "tc-reviewer:canonical", opened["result"]["answer_slot"], sent_back)
    root, attempt_id = _repeat(pack, lone, _lines(), tail="\n")
    offered = marker_reuse_suggestion(root, attempt_id)
    cases = offered["cases"]
    assert offered["run_id"] == newer.name  # the marker of the newest run that fits is taken
    assert (cases["taken"], cases["code"]) == ("later", "CASES_OF_OTHER_RUN") and cases["reason"] == f"кейсы — из прогона {sid}; fix: какие перенесутся, скажет `next` после разметки"
    assert carry.plan_source(root) == (sid, None)  # and `next` gives that run once the marking is there: scan and next say one thing


# ---- the runs of the synthetic harness ------------------------------------------------------------------------------------------------

def test_samples_differ_scan_offers_no_batches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run = _follow(source, reuse_marker=False)
    _samples(run, CSV)
    root = run["run_root"].resolve()
    offered = marker_reuse_suggestion(root, run["attempt_id"])
    assert not [row for row in offered["stages"] if row["stage"] == "plan" or row["stage"].startswith("tc-generator:")], offered
    assert _says(offered)[0] == "SAMPLES_DIFFER" and carry.plan_source(root) == (None, _says(offered)[1])


def test_pack_updated_is_one_text_with_fingerprints_apart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    root = _follow(source, reuse_marker=False)["run_root"].resolve()
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: letter_digest("f"))
    offered = marker_reuse_suggestion(root, derive_state(root)["attempts"][-1]["attempt_id"])
    assert offered["code"] == "PACK_UPDATED" and offered["reason"] == f"прогон {source['run_root'].name}: {carry.REASONS['PACK_UPDATED']}"
    assert {"source_pack", "this_pack"} <= offered["details"].keys() and "ffffffff" not in offered["reason"]
    assert carry.plan_source(root) == (source["run_root"].name, None)  # the answers are written anew, the accepted cases are carried


def test_a_section_document_edit_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file named by a section (``--docs file#Section``) is no document of the task: an edit of it outside the section keeps a carry out."""
    project = python_project(tmp_path, runtime=False)
    seen = []
    for other in ("Отчёт строится раз в день.", "Отчёт строится раз в неделю."):
        text = f"# Раздел\n\nПользователь видит список.\n\n# Прочее\n\n{other}\n"
        write(project, DOCS, text)
        code, scanned = scan_nested(project, monkeypatch, docs=[f"{DOCS}#Раздел"], new_run=bool(seen))
        assert code == 0, scanned
        seen.append(Path(scanned["run_root"]))
    states = [derive_state(root) for root in seen]
    old = {"run_id": seen[0].name, "root": seen[0], "state": states[0], "attempt": states[0]["attempts"][-1]}
    refused = carry.code_refusal(project, seen[1], states[1], states[1]["attempts"][-1], old)
    assert refused.code == "SECTION_DOC_EDITED" and refused.details["path"] == DOCS, refused
    assert DOCS in carry.say(refused) and "взят только раздел документа" in carry.say(refused) and "код не тот" not in carry.say(refused)


# ---- the report of a repeat: the records of the run alone ---------------------------------------------------------------------------------

def test_the_report_of_a_reused_run_says_whence_without_reading_the_earlier_run(tmp_path: Path) -> None:
    src = _source(tmp_path)
    run = _follow(src)
    _all(run)
    (src["run_root"] / "events.jsonl").rename(src["run_root"] / "events.gone")  # whoever reads the earlier run for the line breaks
    lines = run_report.render_markdown(run_report.build_report(run["project"], run["run_root"].name)[0]).splitlines()
    assert f"- Повтор: из прогона {src['run_root'].name[:8]} взято без вызова модели — разметка, пачки кейсов, ревью кейсов." in lines
    assert not [row for row in lines if row.startswith("- Переписаны кейсы") or row.startswith("- CSV — весь набор")]  # nothing is carried by groups: no list of what is written anew


def test_a_run_that_takes_nothing_from_an_earlier_one_has_no_line_of_it(tmp_path: Path) -> None:
    run = _follow(_source(tmp_path), reuse_marker=False)
    lines = run_report.render_markdown(run_report.build_report(run["project"], run["run_root"].name)[0]).splitlines()
    assert not [row for row in lines if row.startswith("- Повтор:")]


def test_a_skillsrc_that_exists_is_no_reconciliation_and_says_so() -> None:
    from tools.init_skillsrc import InitError, reconcile_skillsrc

    assert reconcile_skillsrc(None, {"modules": []}, {})["status"] == "created"
    with pytest.raises(InitError):
        reconcile_skillsrc({"modules": []}, {"modules": []}, {})  # not a path of the scan: the proposal of an existing file is another one
