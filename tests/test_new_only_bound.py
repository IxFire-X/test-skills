"""v0.10.1, package I3 (N4 of the security review of 1a36e718): the second CSV of a repeat that carries cases — «только новое», the one the report tells the person to load — is bound as the first
one is: the effective set names its digest (``new_only_sha256``, an optional key of the bundle receipt, as ``naming``), and a file that is not the one the package wrote is not offered.  A set of
0.10.0 names none and reads as before."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.test_carry_flow import pack, repeated, source  # noqa: F401  (fixtures of the module of the flow)
from tools import carry, run_facts, run_report
from tools.pilot_state import derive_state, read_effective_canonical

DIGEST = "sha256:" + "a" * 64


def _second(run: dict) -> Path:
    return next((run["run_root"] / "published").glob("*.zephyr-scale.новые-*.csv"))


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def test_a_second_file_that_is_the_one_named_is_not_changed() -> None:
    assert not carry.new_only_changed({"new_only_sha256": _sha(b"x")}, b"x")


def test_a_second_file_that_is_another_one_is_changed() -> None:
    assert carry.new_only_changed({"new_only_sha256": _sha(b"x")}, b"x ")


@pytest.mark.parametrize("bundle", [{}, {"naming": {"template": "a", "system": "b"}}])
def test_a_set_that_names_no_digest_of_the_second_file_reads_as_it_did(bundle: dict) -> None:
    assert not carry.new_only_changed(bundle, b"anything")


def test_the_effective_set_of_a_repeat_names_the_digest_of_its_second_file(repeated: dict) -> None:  # noqa: F811  # the fixture of the module of the flow, taken by its name
    bundle = read_effective_canonical(repeated["run_root"], repeated["attempt_id"])["effective_bundle_receipt"]
    assert bundle["new_only_sha256"] == _sha(_second(repeated).read_bytes())


def test_the_set_a_rework_closes_names_the_digest_of_its_second_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_rework_stage import _closed, _reviewed
    from tools import review_steps

    run, _done = _reviewed(tmp_path, monkeypatch)
    monkeypatch.setattr(review_steps, "_write_new_only", lambda *args: {"new_only_sha256": DIGEST})
    _closed(run, capsys)
    assert read_effective_canonical(run["run_root"], run["attempt_id"])["effective_bundle_receipt"]["new_only_sha256"] == DIGEST


def test_the_set_of_a_run_that_wrote_nothing_anew_names_no_second_file(repeated: dict, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811  # the fixture of the module of the flow, taken by its name
    from tools import review_steps

    monkeypatch.setattr(carry, "write_new_only_bound", lambda *args: None)
    assert review_steps._write_new_only(repeated["run_root"], repeated["attempt_id"], {}, "p", None) == {}


def test_a_second_file_that_was_replaced_is_not_offered_and_the_report_says_why(repeated: dict) -> None:  # noqa: F811  # the fixture of the module of the flow, taken by its name
    path = _second(repeated)
    original = path.read_bytes()
    try:
        path.write_bytes(original + b"\r\nplanted,row\r\n")
        handed: dict = {}
        report = run_report.build_report(repeated["project"], repeated["run_root"].name, None, handed)[0]
        lines = run_report.render_markdown({**report, "zephyr_said": handed.get("zephyr_said")}).splitlines()  # as the command ``report`` renders it: the section of Zephyr comes beside
    finally:
        path.write_bytes(original)
    carried = report["carried_cases"]
    assert "new_file" not in carried and carried["new_changed"] == path.name
    assert any(row.endswith(f"Файл {path.name} изменён после записи пакета — не загружайте его.") for row in lines) and not any(f"только новое: {path.name}" in row for row in lines)


def test_finish_does_not_name_a_second_file_that_was_replaced(repeated: dict) -> None:  # noqa: F811  # the fixture of the module of the flow, taken by its name
    path = _second(repeated)
    original = path.read_bytes()
    state = derive_state(repeated["run_root"])
    document = read_effective_canonical(repeated["run_root"], repeated["attempt_id"])["document"]
    try:
        assert run_facts._new_only(repeated["project"], repeated["run_root"], repeated["attempt_id"], document, state)[1] == 1
        path.write_bytes(original + b"x")
        assert run_facts._new_only(repeated["project"], repeated["run_root"], repeated["attempt_id"], document, state) == (None, 0)
    finally:
        path.write_bytes(original)
