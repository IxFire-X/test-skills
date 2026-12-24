"""The example body under a ``contains`` check of the root: a new answer of the model has to hold the literal there; a set accepted before is read as it was."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tests.helpers_run import shared_generator_run, stage_call as _call, step_events as _events, write_slot as _put
from tests.test_http_mechanics import _example, _laid, _one, _step
from tests.test_rework_stage import STAGE, _prepared_rework, _reworked
from tools.canonical_document import validate_canonical_document

_TWO = (_one("contains", "Pet", "string"), _one("contains", "deleted", "string"))  # two checks of the root: the block is the model's


def _http(shown: str) -> dict:
    return _step("/pets", *copy.deepcopy(_TWO), text=_example(shown))


def _refused(out: dict) -> bool:
    return any(row["code"] == "SEMANTIC_HUMAN_EXPECTATION_LITERAL_MISMATCH" and row["path"].endswith("/expectations/0/text") for row in out["diagnostics"])


def test_a_set_accepted_before_is_read_as_it_was() -> None:
    document, _summary = _laid(_http('"Pet"'))
    assert validate_canonical_document(document) == []


@pytest.mark.parametrize(("shown", "refused"), [('"Pet"', True), ('"Pet deleted"', False)])
def test_a_new_answer_of_a_batch_holds_every_literal(tmp_path: Path, capsys: pytest.CaptureFixture[str], shown: str, refused: bool) -> None:
    run = shared_generator_run(tmp_path)
    answer = {key: value for key, value in copy.deepcopy(run["values"][0]).items() if key != "digest"}
    answer["test_cases"][0]["steps"] = [_http(shown)]
    _call(capsys, "prepare", run["root"], run["stages"][0])
    _put(run["root"], run["stages"][0], answer)
    before = _events(run["root"])
    code, out = _call(capsys, "submit", run["root"], run["stages"][0])
    assert (code, _events(run["root"]) == before) == ((2, True) if refused else (0, False))
    assert not refused or _refused(out)


def test_a_new_answer_of_the_rework_holds_every_literal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    _put(root, STAGE, _reworked(run, steps=[_http('"Pet"')]))
    before = _events(root)
    code, out = _call(capsys, "submit", root, STAGE)
    assert code == 2 and _events(root) == before and _refused(out)
