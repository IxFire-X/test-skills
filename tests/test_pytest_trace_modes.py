"""v0.10.1, review fix I3 (№ 3): the kind of a pytest failure in every ``--tb`` mode.  The last line ``path:N: Type`` is written by the default trace (``auto``, ``long``) only; ``short``, ``line``,
``native`` and ``no`` do not, and a trace that is not read said «unclear» — which takes the requirement off the page of the divergences, where 0.10.0 had it.  A failed ``assert`` is a check in every mode
(the message of the report starts with ``assert `` or ``AssertionError``); the rest of what is not read has no kind (as in 0.10.0), except a stand that did not answer, which the type at the head of the
message tells.  Real pytest, real reports."""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.test_pult_data import _facts, _ran
from tests.test_pult_rules import FOUR_TESTS, TIED, _fail, _proof
from tests.test_pytest_failure_kind import GEN, SOURCE, _compatibility, _silent
from tools import defect_source, run_tests

MODES = ("auto", "long", "short", "line", "native", "no")
READ = ("auto", "long")  # the trace pytest writes by default: its last line is the place and the type
NAMES = ("test_assert", "test_assert_message", "test_own_error", "test_stand", "test_project", "test_name_error", "test_setup", "test_url")
FILES = {
    "src/__init__.py": "",
    "src/client.py": "def lookup(table, key):\n    return table[key]\n",
    GEN: textwrap.dedent("""\
        import socket
        import urllib.request

        from src.client import lookup


        def test_assert():
            assert 1 + 1 == 3


        def test_assert_message():
            assert [1, 2] == [1, 3], "lists differ"


        def test_own_error():
            data = {}
            data["x"]


        def test_stand():
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            socket.create_connection(("127.0.0.1", port), timeout=2)


        def test_project():
            lookup({}, "k")


        def test_name_error():
            client.get("/orders")


        class SetupFailed(AssertionError):
            pass


        def test_setup():
            raise SetupFailed("SETUP-1: POST /orders -> HTTP 403")


        def test_url():
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            urllib.request.urlopen("http:" f"//127.0.0.1:{port}/orders", timeout=2)
        """),
}


def _rows_of(data: bytes) -> dict[str, dict]:
    compatibility, snapshots = _compatibility(*NAMES), {Path("pytest.xml"): data}
    evidence, errors = run_tests._records_from_snapshots(snapshots, compatibility, "RUN-1", SOURCE, java=False)
    assert errors == []
    rows = run_tests._failed_methods(snapshots, compatibility, evidence, java=False)
    return {NAMES[int(row["nodeid"].split("::")[0].removeprefix("file-"))]: row for row in rows}


@pytest.fixture(scope="module")
def reports(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, dict]]:
    """The rows of the five tests of one small project, as pytest writes them in each of the six modes."""
    project = tmp_path_factory.mktemp("trace_modes")
    for name, text in FILES.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    found = {}
    for mode in MODES:
        done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", f"--tb={mode}", f"--junitxml=out-{mode}.xml", "tests"], cwd=project, capture_output=True,
                              timeout=180, env={**os.environ, "PY_COLORS": "0", "NO_COLOR": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 1, done.stdout[-400:]
        found[mode] = _rows_of((project / f"out-{mode}.xml").read_bytes())
        assert set(found[mode]) == set(NAMES)
    return found


@pytest.mark.parametrize("mode", MODES)
def test_a_failed_assert_is_a_check_in_every_trace_mode(reports: dict, mode: str) -> None:
    for name in ("test_assert", "test_assert_message"):
        row = reports[mode][name]
        assert row.get("failure_class") == "check" and "place" not in row, (name, row)


@pytest.mark.parametrize("mode", MODES)
def test_the_error_of_a_test_and_of_the_project_are_read_where_the_trace_is_and_have_no_kind_where_it_is_not(reports: dict, mode: str) -> None:
    expected = {"test_own_error": "test_code", "test_project": "project"} if mode in READ else {}
    for name in ("test_own_error", "test_project"):
        assert reports[mode][name].get("failure_class") == expected.get(name), (name, reports[mode][name])


@pytest.mark.parametrize("mode", MODES)
def test_a_stand_that_did_not_answer_is_a_stand_in_every_trace_mode(reports: dict, mode: str) -> None:
    row = reports[mode]["test_stand"]
    assert row.get("failure_class") and _silent(row), row


@pytest.mark.parametrize("mode", MODES)
def test_the_requirement_of_a_failed_assert_stays_among_those_the_code_does_differently(reports: dict, mode: str) -> None:
    row = reports[mode]["test_assert"]
    kind = {"failure_class": "stand" if _silent(row) else row["failure_class"]} if row.get("failure_class") else {}  # the merge of ``run_report._failure_kinds``
    facts = _facts(report=_ran([_fail("test_tc_2", **kind)]), tied=TIED, **_proof(["S1", "S3", "S4"], ["S2"], FOUR_TESTS))
    assert "U02" in facts["summary"]["code"]["fell"]


@pytest.mark.parametrize("mode", MODES)
def test_the_requirement_of_an_error_nobody_could_read_stays_among_those_the_code_does_differently_as_in_0_10_0(reports: dict, mode: str) -> None:
    if mode in READ:
        pytest.skip("this trace is read: the error of the test is the code of the test")
    assert "failure_class" not in reports[mode]["test_own_error"]
    facts = _facts(report=_ran([_fail("test_tc_2")]), tied=TIED, **_proof(["S1", "S3", "S4"], ["S2"], FOUR_TESTS))
    assert "U02" in facts["summary"]["code"]["fell"]


# ---- what a run of a defect says of each fall: only a failed check reproduces it -----------------------------------------------------------------------

def _verdict(row: dict) -> str:
    return defect_source.verdict_lines({"failed_methods": [row], "stats": {"failed": 1}}, [])[0]


@pytest.mark.parametrize("mode", MODES)
def test_a_failed_assert_reproduces_the_defect_in_every_trace_mode(reports: dict, mode: str) -> None:
    for name in ("test_assert", "test_assert_message"):
        assert _verdict(reports[mode][name]).startswith("Воспроизведён"), (name, reports[mode][name])


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", ["test_name_error", "test_own_error", "test_project", "test_setup", "test_stand", "test_url"])
def test_a_fall_that_is_no_check_reproduces_nothing_in_every_trace_mode(reports: dict, mode: str, name: str) -> None:
    row = reports[mode][name]
    assert _verdict(row).startswith("Не проверено"), (row, _verdict(row))


@pytest.mark.parametrize("mode", MODES)
def test_the_report_does_not_call_a_fall_nobody_could_read_a_failed_check(reports: dict, mode: str) -> None:
    for name in ("test_name_error", "test_own_error", "test_setup"):
        row = reports[mode][name]
        assert row.get("failure_class") or row["kind"] == "error", (name, row)


# ---- the reading of a trace that has no last line, by the pieces ----------------------------------------------------------------------------------------

def _py(message: str, text: str = "", status: str = "FAILED") -> tuple[str, str, str | None]:
    return run_tests.python_failure_class(status, message, text, frozenset({GEN}))


SHORT = f"{GEN}:7: in test_a\n    data['x']\nE   KeyError: 'x'"


@pytest.mark.parametrize("message", ["assert 1 == 2", "assert (1 + 1) == 3", "AssertionError: lists differ\nassert [1, 2] == [1, 3]", "AssertionError", "Failed: DID NOT RAISE <class 'ValueError'>"])
def test_a_message_that_starts_as_a_check_is_a_check_without_a_place(message: str) -> None:
    assert _py(message, SHORT)[0::2] == ("check", None)


def test_the_line_of_the_message_is_read_where_the_report_has_no_message() -> None:
    assert _py("", f"{GEN}:7: in test_a\n    assert x\nE   AssertionError: boom\nE   assert False")[0::2] == ("check", None)


@pytest.mark.parametrize("message", ["KeyError: 'x'", "RuntimeError: assertion failed", "ValueError: assert 1 == 2", "Failed: stand is not configured", 'failed on setup with "AssertionError: x"', ""])
def test_what_is_not_read_has_no_kind_and_no_type(message: str) -> None:
    assert _py(message, SHORT) == ("", "", None)


@pytest.mark.parametrize("message", ["ConnectionRefusedError: [Errno 111] refused", "TimeoutError: timed out", "URLError: <urlopen error [Errno 111]>", "ConnectionError"])
def test_a_type_of_the_network_at_the_head_of_the_message_is_a_stand_that_the_type_tells(message: str) -> None:
    found = _py(message, SHORT)
    assert found[0] and found[1] == message.split(":")[0] and found[2] is None
    assert _silent({"failure_type": found[1], "message": message})


@pytest.mark.parametrize("message", ["KeyError: 'ConnectionError'", "RuntimeError: ConnectionError upstream", "requests.exceptions.ConnectionError: refused", "playwright._impl._errors.TimeoutError: page", "xConnectionError: x"])
def test_a_name_of_the_network_that_is_not_the_head_of_the_message_as_a_whole_word_is_no_stand(message: str) -> None:
    assert _py(message, SHORT) == ("", "", None)


def test_a_group_of_rows_where_one_has_no_kind_keeps_none_unless_the_rest_is_a_check() -> None:
    from tests.test_pytest_failure_kind import _case, _rows

    stand = _case("test_a[1]", SHORT, "TimeoutError: timed out")
    check = _case("test_a[2]", f"{GEN}:7: in test_a\n    assert x\nE   assert False", "assert False")
    none = _case("test_a[3]", SHORT, "KeyError: 'x'")
    (row,) = _rows(stand, none)
    assert "failure_class" not in row
    (row,) = _rows(check, none)
    assert row["failure_class"] == "check"
