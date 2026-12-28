"""A case is known by its id.  The words «ТК-n «название»» and «ТК-n (вариант k)» are only said, never read back: the variants of a group share the number, so the number
read out of such words is the whole group."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest

from tools import carry, case_selection, change_check, doc_check, model_inputs, model_records, model_steps, orchestrate_test_case_revision, pult, run_journal, run_receipts

CREATE = ("owners", "Create")
NUMBERS = {"A1": 1, "A2": 1, "B": 2, "F": 3}  # A1 and A2 are the variants of a group, «ТК-1»
NEWEST, OLDER = "a" * 32, "b" * 32


def _document() -> dict[str, Any]:
    names = ("Create", "Fax")
    return {"source_requirements": [{"source_requirement_id": f"S-{name}", "provenance": [f"openspec/specs/owners/spec.md:1 — capability=owners; ### Requirement: {name}"]} for name in names],
            "source_to_canonical_mappings": [{"source_requirement_id": f"S-{name}", "canonical_requirement_ids": [f"C-{name}"]} for name in names],
            "test_cases": [{"case_id": case_id, "title": f"Проверка {case_id}", "requirement_ids": ["C-Fax" if case_id == "F" else "C-Create"]} for case_id in NUMBERS]}


def _chosen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, choices: dict[str, Any], runs: tuple[str, ...]) -> None:
    """The accepted *runs* of one set, the newest first; *choices*: run id → the ids the person took out of its set, or what ``applied`` returns (a choice that does not
    apply; one of a case of the person, which stays)."""
    document = _document()
    labels = pult.case_labels(document, NUMBERS)

    def applied(_project: Path, run: Path, _state: Any) -> dict[str, Any] | None:
        choice = choices.get(run.name)
        if choice is None:
            return None
        found = dict(choice) if isinstance(choice, dict) else {"removed": list(choice)}
        if "removed" in found:  # as ``applied`` says it: the number of each beside its id
            found["dropped"] = [[labels[item], None] for item in found["removed"]]
        return found

    monkeypatch.setattr(case_selection, "applied", applied)
    source = {"root": tmp_path / "source", "state": {}, "attempt": {}}
    monkeypatch.setattr(carry, "_accepted_runs", lambda *_args: ((tmp_path / ".pilot-runs" / run, source, "attempt", document, NUMBERS) for run in runs))


def _change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, choices: dict[str, Any], runs: tuple[str, ...] = (NEWEST,)) -> str:
    """The words of the check of a change of «Create» of OpenSpec."""
    _chosen(tmp_path, monkeypatch, choices, runs)
    return change_check.stale_cases(tmp_path, tmp_path, {CREATE}, set())["words"]


def _edited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, choices: dict[str, Any], runs: tuple[str, ...] = (NEWEST,)) -> str:
    """The words of the check of a plain document edited where «Create» stands: every case but «F» is not carried."""
    _chosen(tmp_path, monkeypatch, choices, runs)
    blocks = lambda digest: {"documents": [{"path": "a.md", "rest": ""}], "requirements": [{"blocks": [{"digest": digest}]}]}
    for module, name, fake in (
            (carry, "run_blocks", lambda *_args: blocks("new")), (carry, "_csv_given", lambda *_args: False), (carry, "_earlier", lambda *_args: None),
            (carry, "run_views", lambda *_args: {}), (carry, "carry_choice", lambda *_args, **_kwargs: {"items": [{"case_id": case_id, "taken": case_id == "F"} for case_id in NUMBERS]}),
            (run_journal, "frozen_baseline", lambda root, _attempt: {"requirements": {"digest": str(root)}}),
            (run_receipts, "publication_in", lambda *_args: True), (run_receipts, "read_attempt_receipt", lambda *_args: {"record": {"blocks": blocks("old")}}),
            (model_inputs, "strict_read", lambda _run, _what, read: read()), (orchestrate_test_case_revision, "journal_assembly", lambda *_args: (None, None, [])),
            (model_records, "as_recorded", lambda _root: contextlib.nullcontext()), (model_steps, "openspec_code_lines", lambda *_args: ()),
            (model_steps, "requirement_label_counts", lambda *_args: None), (doc_check, "marker_of", lambda *_args: {}), (doc_check, "requirements_of", lambda *_args: []),
            (doc_check, "run_documents", lambda *_args: {}), (doc_check, "run_views", lambda *_args: {}), (doc_check, "project_of", lambda _root: tmp_path),
            (doc_check, "view", lambda *_args, **_kwargs: {"groups": []})):
        monkeypatch.setattr(module, name, fake)
    return doc_check.of_run(tmp_path, {"attempts": [{"attempt_id": "attempt"}]}, "attempt")["cases"]


CHECKS = [pytest.param(_change, change_check.STALE_CASES, id="a change"), pytest.param(_edited, "Устареют кейсы после правки", id="a document")]


WHOLE = "ТК-1 «Проверка A1», ТК-2 «Проверка B» (2 из 3)"
A1, A2, B = "ТК-1 (вариант 1) «Проверка A1»", "ТК-1 (вариант 2) «Проверка A2»", "ТК-2 «Проверка B»"


def _taken(*cases: str) -> str:
    """What is said of the cases the person took out that the edit touches: they are not counted, yet may lie in Zephyr."""
    if len(cases) == 1:
        return f" Снятый вами {cases[0]} не считаю; если он остался в Zephyr, правка касается и его."
    return f" Снятые вами {', '.join(cases)} не считаю; если они остались в Zephyr, правка касается и их." if cases else ""


@pytest.mark.parametrize("taken, expected, said", [
    pytest.param((), WHOLE, (), id="nothing taken out"),
    pytest.param(("B",), "ТК-1 «Проверка A1» (1 из 2)", (B,), id="a case taken out"),
    pytest.param({"removed": ["B"], "held": []}, "ТК-1 «Проверка A1» (1 из 2)", (B,), id="a case with no Key taken out: in no file"),
    pytest.param({"removed": ["B"], "held": ["B"]}, WHOLE, (), id="a case with a Key taken out: it stays in Zephyr"),
    pytest.param(("F",), "ТК-1 «Проверка A1», ТК-2 «Проверка B» (2 из 2)", (), id="a case of another requirement"),
    pytest.param(("F", "B"), "ТК-1 «Проверка A1» (1 из 1)", (B,), id="of two cases taken out one is touched"),
    pytest.param(("A1", "A2"), "ТК-2 «Проверка B» (1 из 2)", (A1, A2), id="every variant"),
    pytest.param(("A1", "A2", "B"), "нет (0 из 1)", (A1, A2, B), id="every case of the requirement"),
    pytest.param({"broken": "файл выбора изменён"}, WHOLE, (), id="a choice that does not apply"),
    pytest.param(("A1",), "ТК-1 «Проверка A2», ТК-2 «Проверка B» (2 из 3)", (A1,), id="the first variant"),
    pytest.param(("A2",), WHOLE, (A2,), id="the second variant"),
    pytest.param(("A1", "B"), "ТК-1 «Проверка A2» (1 из 2)", (A1, B), id="a variant and a case"),
])
@pytest.mark.parametrize("check, head", CHECKS)
def test_the_case_taken_out_goes_and_no_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: Any, head: str, taken: Any, expected: str, said: tuple[str, ...]) -> None:
    assert check(tmp_path, monkeypatch, {NEWEST: taken}) == f"{head}: {expected}.{_taken(*said)}"


@pytest.mark.parametrize("check, head", CHECKS)
def test_an_older_set_does_not_stand_in_for_cases_taken_out_of_a_newer_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: Any, head: str) -> None:
    said = check(tmp_path, monkeypatch, {NEWEST: ("A1", "A2", "B")}, runs=(NEWEST, OLDER))
    assert said == f"{head}: нет (0 из 1).{_taken(A1, A2, B)}"


def test_the_page_and_the_short_words_of_a_change_say_the_cases_taken_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _chosen(tmp_path, monkeypatch, {NEWEST: ("B",)}, (NEWEST,))
    found = change_check.stale_cases(tmp_path, tmp_path, {CREATE}, set())
    assert found["short"].endswith(_taken("ТК-2")) and found["stale"].endswith("\n" + _taken(B).strip()), found


def test_a_requirement_of_the_newest_set_is_not_read_in_an_older_one_that_was_asked_for_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # the newest set has cases of «Create» alone, all taken out; the older one is read for «Fax», and its cases of «Create» are not current
    newest = _document()
    newest["test_cases"] = [case for case in newest["test_cases"] if case["case_id"] != "F"]
    _chosen(tmp_path, monkeypatch, {NEWEST: ("A1", "A2", "B")}, (NEWEST, OLDER))
    runs = list(carry._accepted_runs(tmp_path, tmp_path))
    monkeypatch.setattr(carry, "_accepted_runs", lambda *_args: iter([(runs[0][0], runs[0][1], runs[0][2], newest, NUMBERS), runs[1]]))
    said = change_check.stale_cases(tmp_path, tmp_path, {CREATE, ("owners", "Fax")}, set())["words"]
    assert "в прогоне bbbbbbbb — ТК-3 «Проверка F» (1 из 3)." in said and "Проверка A" not in said.split("Снятые вами")[0], said

