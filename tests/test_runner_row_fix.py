"""v0.9 fx12: a refusal of a row carries the text of its own row — its fix, else the fix of its code, else its message — and never the text of the code it read."""
from __future__ import annotations

import pytest

from tools.json_cli import error_fields
from tools.pilot_state import ModelStageArtifactInvalid
from tools.stage_steps import _refuse_rows


def test_a_refusal_of_a_row_without_a_fix_carries_its_message() -> None:
    row = {"path": "/artifacts/implementation_relations", "code": "RUNNER_PARAM_ROWS", "message": "PG-age: кейсы группы связаны с 2 методами; группа param_group — один @ParameterizedTest"}
    with pytest.raises(ModelStageArtifactInvalid) as refused:
        _refuse_rows("tc-to-autotest:r1", [row])
    assert "PG-age: кейсы группы связаны с 2 методами" in error_fields(refused.value)["fix"]


def test_a_refusal_of_the_rows_of_a_group_does_not_quote_the_literals_of_the_code() -> None:
    from tools.run_tests import _param_group_diagnostics
    from tests.test_param_group_autotests import IDS, METHOD, PAIR, _artifact, _class, _provider
    from tools import canonical_document

    secret = "pass" + "word-4412"
    group = {"group_id": "PG-age", "parameter": None, "cases": [{"case_id": case_id} for case_id in IDS]}
    original = canonical_document.param_groups
    canonical_document.param_groups = lambda _document: [group]
    try:
        rows, _ = _param_group_diagnostics({}, _artifact({case_id: PAIR for case_id in IDS}), {PAIR[0]: _class(METHOD, _provider(f'Arguments.of("{secret}", 1)'))}, True)
    finally:
        canonical_document.param_groups = original
    assert [row["code"] for row in rows] == ["RUNNER_PARAM_ROWS"] and secret not in rows[0]["message"]
