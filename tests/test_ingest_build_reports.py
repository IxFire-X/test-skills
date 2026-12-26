"""Reports of a build that are true are taken by ``ingest``; what can not be a pass never becomes one.

The shapes are those of real runs of Surefire 2.22.2-3.6.0, Gradle 9 and pytest 9, with the names made neutral."""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

import pytest

from tests import helpers_mode_b
from tests.helpers_accept import JAVA_TEST, cli, flow, java_answer, java_run
from tests.helpers_mode_b import prepared_project
from tests.test_p4_ingest import _human_run, _materialize
from tests.test_p4_ingest import _ingest as _pytest_ingest
from tools import run_tests
from tools.run_tests import RunnerCompatibility

CLASS = "demo.StandTest"
SKIPPED = '<skipped message="no stand"/>'
ERROR = '<error message="stand is down" type="java.lang.IllegalStateException">java.lang.IllegalStateException: stand is down</error>'
FAILURE = '<failure message="real" type="org.opentest4j.AssertionFailedError">org.opentest4j.AssertionFailedError: real</failure>'
FLAKY = '<flakyFailure message="x" type="java.lang.AssertionError"/>'
CLASS_ROW_NAMES = ("", CLASS, "initializationError", "executionError")  # Surefire 3.5, 2.22.2; Surefire 3.6 and Gradle


def _case(name: str, body: str = "", classname: str = CLASS) -> str:
    return f'<testcase name="{name}" classname="{classname}" time="0">{body}</testcase>'


def _suite(*cases: str) -> bytes:
    return f'<testsuite name="s" tests="{len(cases)}">{"".join(cases)}</testsuite>'.encode("utf-8")


def _java(methods: tuple[str, ...] = ("one", "two"), groups: dict[str, list[str]] | None = None) -> RunnerCompatibility:
    pairs = tuple((CLASS, method) for method in methods)
    bindings = {pair: {"path": Path("x"), "relative_path": "x", "node": pair[1], "locator": {"kind": "java_class_method", "class_fqn": CLASS, "method_name": pair[1]},
                       **({"param_rows": groups[pair[1]]} if groups and pair[1] in groups else {})} for pair in pairs}
    return RunnerCompatibility("READY", pairs, bindings, {CLASS: "sha256:0"}, ())


def _match(compat: RunnerCompatibility, data: bytes, java: bool = True) -> tuple[dict[str, str], list[str]]:
    rows, errors = run_tests.records_from_snapshots({Path("a.xml"): data}, compat, "RUN-1", {"source_digest": "s"}, java=java)
    return {row["symbol_id"]: row["status"] for row in rows}, errors


# --- a row a build writes for a whole class ---

@pytest.mark.parametrize("name", CLASS_ROW_NAMES)
def test_a_class_row_marks_every_test_of_the_class(name: str) -> None:
    statuses, errors = _match(_java(), _suite(_case(name, ERROR)))
    assert errors == [] and statuses == {"one": "ERROR", "two": "ERROR"}


@pytest.mark.parametrize("name", CLASS_ROW_NAMES)
def test_a_skipped_class_row_is_unknown_never_pass(name: str) -> None:
    statuses, errors = _match(_java(), _suite(_case(name, SKIPPED)))
    assert errors == [] and statuses == {"one": "SKIPPED", "two": "SKIPPED"}


@pytest.mark.parametrize("name", CLASS_ROW_NAMES)
@pytest.mark.parametrize("body", ["", SKIPPED, FAILURE, ERROR, FLAKY], ids=["passed", "skipped", "failure", "error", "flaky"])
def test_a_class_row_never_passes_a_test(name: str, body: str) -> None:
    statuses, errors = _match(_java(), _suite(_case(name, body)))
    assert "PASSED" not in statuses.values() and (errors or statuses), (statuses, errors)
    if body in ("", FLAKY):  # a row that says nothing bad is not the class row of the build: refused
        assert errors, statuses


def test_a_failed_check_of_a_test_stays_failed_beside_a_class_error() -> None:
    statuses, errors = _match(_java(), _suite(_case("one"), _case("two", FAILURE), _case("executionError", ERROR)))
    assert errors == [] and statuses == {"one": "ERROR", "two": "FAILED"}


@pytest.mark.parametrize("data", [
    _suite(_case("initializationError", ERROR, "demo.Other")),
    _suite(_case("", ERROR, "demo.Other"), _case("one"), _case("two")),
    _suite(_case("setUp", ERROR), _case("one"), _case("two")),
    _suite(_case("demo.Other", ERROR), _case("one"), _case("two")),
], ids=["another class", "empty name of another class", "a fifth name", "the name of another class"])
def test_a_foreign_row_is_no_class_row(data: bytes) -> None:
    assert _match(_java(), data)[1]


def test_an_empty_name_of_another_class_is_still_malformed() -> None:
    assert "malformed JUnit testcase" in _match(_java(), _suite(_case("", ERROR, "demo.Other"), _case("one"), _case("two")))[1]


def test_a_group_gets_the_class_status_on_every_case_id() -> None:
    compat = _java(("one",), {"one": ["TC-1", "TC-2"]})
    rows, errors = run_tests.records_from_snapshots({Path("a.xml"): _suite(_case("initializationError", ERROR))}, compat, "RUN-1", {"source_digest": "s"}, java=True)
    assert errors == [] and rows[0]["status"] == "ERROR"
    assert [(row["case_id"], row["status"]) for row in rows[0]["rows"]] == [("TC-1", "ERROR"), ("TC-2", "ERROR")]


def test_a_class_row_marks_every_row_of_a_group_that_ran() -> None:
    compat = _java(("one",), {"one": ["TC-1", "TC-2"]})
    data = _suite(_case("one()[1]"), _case("one()[2]", FAILURE), _case("executionError", ERROR))
    rows, errors = run_tests.records_from_snapshots({Path("a.xml"): data}, compat, "RUN-1", {"source_digest": "s"}, java=True)
    assert errors == [] and rows[0]["status"] == "FAILED" and [row["status"] for row in rows[0]["rows"]] == ["ERROR", "FAILED"], rows


def test_a_part_of_a_group_with_a_class_row_is_refused() -> None:
    compat = _java(("one",), {"one": ["TC-1", "TC-2"]})
    _statuses, errors = _match(compat, _suite(_case("one()[1]"), _case("executionError", ERROR)))
    assert any("parameterized rows do not match" in error for error in errors), errors


def test_a_test_named_execution_error_is_its_own_test() -> None:
    statuses, errors = _match(_java(("executionError", "two")), _suite(_case("executionError"), _case("two")))
    assert errors == [] and statuses == {"executionError": "PASSED", "two": "PASSED"}


def test_a_class_row_gives_every_failed_method_its_words() -> None:
    compat = _java()
    data = {Path("a.xml"): _suite(_case("", ERROR))}
    evidence, _errors = run_tests.records_from_snapshots(data, compat, "RUN-1", {"source_digest": "s"}, java=True)
    failed = run_tests._failed_methods(data, compat, evidence, java=True)
    assert [row["kind"] for row in failed] == ["error", "error"] and all(row["message"] == "stand is down" for row in failed), failed


# --- the whole way: materialize, the reports of a build, ingest ---

def _maven(tmp_path: Path) -> tuple[dict, str]:
    """A Maven module with the accepted test ``sample.ProductsTest#products`` in it; the word of the printed command."""
    run = java_run(tmp_path / "project", "maven")
    log = flow(run, java_answer(run))
    assert log[-1][0] == "materialize" and log[-1][1] == 0, log[-1]
    word = next(token for token in log[-1][2]["command"] if token.startswith("-Dpilot.run=")).partition("=")[2]
    return run, word


def _surefire(run: dict, word: str, *cases: str) -> None:
    body = f'<properties><property name="pilot.run" value="{word}"/></properties>{"".join(cases)}'
    path = run["project"] / "target" / "surefire-reports" / "TEST-sample.ProductsTest.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'<testsuite name="sample.ProductsTest" tests="{len(cases)}">{body}</testsuite>', encoding="utf-8")


def _ingest(run: dict, *extra: str) -> tuple[int, dict]:
    return cli("ingest", "--project", str(run["project"]), "--run", run["root"].name, *extra)


@pytest.mark.parametrize("name", ["", "sample.ProductsTest", "initializationError"])
def test_ingest_takes_a_class_that_failed_in_its_set_up(tmp_path: Path, name: str) -> None:
    run, word = _maven(tmp_path)
    _surefire(run, word, _case(name, ERROR, "sample.ProductsTest"))
    code, out = _ingest(run)
    assert out.get("reason") != "INGEST_REPORT_MISMATCH" and out["verdict"] == "FAIL", (code, out)


def test_ingest_takes_a_class_skipped_whole_as_unknown(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    _surefire(run, word, _case("sample.ProductsTest", SKIPPED, "sample.ProductsTest"))
    _code, out = _ingest(run)
    assert out["verdict"] == "UNKNOWN", out


def test_a_report_of_all_the_tests_the_person_ran_before_is_not_judged_beside_ours(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    own = run["project"] / "target" / "surefire-reports" / "TEST-sample.OwnTest.xml"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_bytes(_suite(_case("own", classname="sample.OwnTest")))
    assert _ingest(run)[1]["reason"] == "INGEST_CHALLENGE_MISSING"  # alone it is no report of the printed command
    _surefire(run, word, _case("products", "", "sample.ProductsTest"))
    _code, out = _ingest(run)
    assert out.get("verdict") == "PASS", out


@pytest.mark.parametrize("edited", ["pom.xml", "src/main/java/x/App.java"])
def test_a_build_that_broke_on_an_edit_after_the_tests_is_closed_so_by_a_new_command(tmp_path: Path, edited: str) -> None:
    run, word = _maven(tmp_path)
    _surefire(run, word, _case("products", "", "sample.ProductsTest"))
    assert _ingest(run, "--no-reports", "--reason", "BUILD_FAILED")[1]["reason"] == "INGEST_REASON_WITH_REPORTS"
    reports, now = run["project"] / "target" / "surefire-reports", time.time_ns()
    (reports / "TEST-sample.OwnTest.xml").write_bytes(_suite(_case("own", classname="sample.OwnTest")))  # the person's own run, after the edit
    source = run["project"] / edited
    source.write_bytes(source.read_bytes() + b"\n")
    for path, later in ((reports / "TEST-sample.ProductsTest.xml", 0), (source, 1), (reports / "TEST-sample.OwnTest.xml", 2)):
        os.utime(path, ns=(now + later * 1_000_000,) * 2)
    refused = _ingest(run, "--no-reports", "--reason", "BUILD_FAILED")[1]
    assert refused["reason"] == "INGEST_REASON_WITH_REPORTS" and "--again" in refused["fix"], refused  # the report of the last command lies there
    assert cli("materialize", "--project", str(run["project"]), "--run", run["root"].name, "--again")[0] == 0
    _code, out = _ingest(run, "--no-reports", "--reason", "BUILD_FAILED")
    assert out.get("verdict") == "NOT_RUNNABLE", out


def test_a_build_file_edited_for_the_run_and_put_back_is_seen_by_its_time(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    _surefire(run, word, _case("products", "", "sample.ProductsTest"))
    pom, now = run["project"] / "pom.xml", time.time_ns()
    os.utime(run["project"] / "target" / "surefire-reports" / "TEST-sample.ProductsTest.xml", ns=(now, now))
    pom.write_bytes(pom.read_bytes())  # the bytes of the scan again
    os.utime(pom, ns=(now + 1_000_000,) * 2)
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_STALE" and "pom.xml" in out["message"], out


def test_a_build_file_the_build_rewrites_is_left_so_and_a_new_run_is_taken(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    pom = run["project"] / "pom.xml"
    original, rewritten = pom.read_bytes(), pom.read_bytes() + b"<!-- built -->"
    pom.write_bytes(rewritten)
    _surefire(run, word, _case("products", "", "sample.ProductsTest"))
    assert _ingest(run)[1]["reason"] == "INGEST_REQUEST_CHANGED"
    pom.write_bytes(original)  # put back: the time tells
    later = time.time_ns()
    os.utime(run["project"] / "target" / "surefire-reports" / "TEST-sample.ProductsTest.xml", ns=(later - 1_000_000,) * 2)
    os.utime(pom, ns=(later,) * 2)
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_STALE" and "оставьте их переписанными и начните новый прогон" in out["fix"], out
    pom.write_bytes(rewritten)  # the advice, done literally: left as the build writes it, a new run
    again = java_run(run["project"], held={"pom.xml": rewritten.decode("utf-8")})
    text = JAVA_TEST.replace("ProductsTest", "AgainTest")  # the tests of the first run lie in the project: the package asks for another name
    log = flow(again, java_answer(again, [("src/test/java/sample/AgainTest.java", text, "sample.AgainTest")]))
    assert log[-1][0] == "materialize" and log[-1][1] == 0, log[-1]
    word = next(token for token in log[-1][2]["command"] if token.startswith("-Dpilot.run=")).partition("=")[2]
    pom.write_bytes(rewritten)  # the same build, the same bytes, before the tests
    _surefire(again, word, _case("products", "", "sample.AgainTest"))
    _code, out = _ingest(again)
    assert out.get("verdict") == "PASS", out


def test_a_report_named_by_text_gets_the_class_and_the_name_in_the_words(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    _surefire(run, word, _case("lists the products", "", "sample.ProductsTest"))
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "@DisplayName" not in out["fix"], out
    assert "sample.ProductsTest" in out["fix"] and "lists the products" in out["fix"] and "Повторный запуск даст то же" in out["fix"], out["fix"]


def test_a_mismatch_names_the_way_to_close_without_a_result_and_it_works(tmp_path: Path) -> None:
    run, word = _maven(tmp_path)
    _surefire(run, word, _case("another", "", "sample.Another"))
    _code, out = _ingest(run)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "--no-reports --reason RESULT_UNAVAILABLE" in out["fix"], out
    code, closed = _ingest(run, "--no-reports", "--reason", "RESULT_UNAVAILABLE")  # the advice, done literally
    assert closed["verdict"] == "UNKNOWN", (code, closed)
    assert (run["project"] / "src/test/java/sample/ProductsTest.java").is_file()  # the tests stay


def test_words_from_a_report_are_one_visible_line() -> None:
    _statuses, errors = _match(_java(), _suite(_case("a&#10;b&#8238;c" + "x" * 300)))
    said = next(error for error in errors if error.startswith(run_tests.RENAMED))
    assert "‮" not in said and "\n" not in said and "a b" in said and "x" * 201 not in said, ascii(said)
    assert "\x1b" not in run_tests.report_word("a\x1b[31mb")  # no XML carries an ESC; a line of a build log may
    assert run_tests.report_word("Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345") == "«значение скрыто»"


def test_a_secret_in_a_report_name_is_not_shown() -> None:
    _statuses, errors = _match(_java(), _suite(_case("password=Qx7!vRt9pLm2")))
    assert not any("Qx7" in error for error in errors) and any("значение скрыто" in error for error in errors), errors


# --- pytest writes two rows for a test whose check failed and whose tear-down failed too ---

PY_CLASS = "tests.test_g"
CHECK = '<failure message="AssertionError: assert 1 == 2">E   assert 1 == 2&#10;&#10;tests/test_g.py:5: AssertionError</failure>'
DOWN = '<error message="failed on teardown with &quot;RuntimeError: still busy&quot;">E   RuntimeError: still busy&#10;&#10;tests/test_g.py:9: RuntimeError</error>'


def _python(path: str = "tests/test_g.py") -> RunnerCompatibility:
    pair = ("FILE-1", "SYMBOL-1")
    bindings = {pair: {"path": Path(path), "relative_path": path, "node": path, "locator": {"kind": "python_module_function", "function_name": "test_one"}}}
    return RunnerCompatibility("READY", (pair,), bindings, {"FILE-1": "sha256:0"}, ())


def _row(body: str = "", classname: str = PY_CLASS, name: str = "test_one") -> str:
    return _case(name, body, classname)


def test_failure_and_teardown_are_one_failed() -> None:
    statuses, errors = _match(_python(), _suite(_row(CHECK), _row(DOWN)), java=False)
    assert errors == [] and statuses == {"SYMBOL-1": "FAILED"}


def test_the_tear_down_is_said_beside_the_failed_check() -> None:
    data = {Path("a.xml"): _suite(_row(CHECK), _row(DOWN))}
    evidence, _errors = run_tests.records_from_snapshots(data, _python(), "RUN-1", {"source_digest": "s"}, java=False)
    failed = run_tests._failed_methods(data, _python(), evidence, java=False)
    assert [(row["kind"], row["failure_class"]) for row in failed] == [("assertion_failed", "check")], failed
    assert "assert 1 == 2" in failed[0]["message"] and "RuntimeError: still busy" in failed[0]["message"], failed


def test_a_long_check_said_beside_a_tear_down_keeps_what_was_expected() -> None:
    check = f'<failure message="AssertionError: {"x" * 400} assert 1 == 2">E   assert 1 == 2</failure>'
    data = {Path("a.xml"): _suite(_row(check), _row(DOWN))}
    evidence, _errors = run_tests.records_from_snapshots(data, _python(), "RUN-1", {"source_digest": "s"}, java=False)
    message = run_tests._failed_methods(data, _python(), evidence, java=False)[0]["message"]
    assert message.startswith("AssertionError: xxx") and "…" in message and "assert 1 == 2; " in message and "still busy" in message, message


def test_a_tear_down_whose_words_are_hidden_is_still_the_tear_down() -> None:
    down = '<error message="failed on teardown with &quot;HTTPError: 500 for url: http' + '://127.0.0.1:8080/api?token=Qx7vRt9pLm2&quot;">E   HTTPError</error>'
    data = {Path("a.xml"): _suite(_row(CHECK), _row(down))}
    evidence, errors = run_tests.records_from_snapshots(data, _python(), "RUN-1", {"source_digest": "s"}, java=False)
    failed = run_tests._failed_methods(data, _python(), evidence, java=False)
    assert errors == [] and [row["kind"] for row in failed] == ["assertion_failed"], (errors, failed)
    assert "Qx7vRt9pLm2" not in repr((evidence, failed))


@pytest.mark.parametrize("bodies", [("", DOWN), (SKIPPED, DOWN), (CHECK, DOWN, DOWN), (CHECK, CHECK), (CHECK, ERROR), (DOWN, DOWN), (CHECK, '<failure message="failed on teardown"/>')],
                         ids=["passed", "skipped", "three rows", "two failures", "another error", "two errors", "a failure with the words of a tear-down"])
def test_no_other_pair_of_one_name_is_taken(bodies: tuple[str, ...]) -> None:
    errors = _match(_python(), _suite(*(_row(body) for body in bodies)), java=False)[1]
    assert "duplicate JUnit testcase identity" in errors, errors


def test_a_java_pair_of_one_name_is_not_taken() -> None:
    errors = _match(_java(("one",)), _suite(_case("one", CHECK), _case("one", DOWN)))[1]
    assert "duplicate JUnit testcase identity" in errors, errors


TWICE = '''import pytest

from sample import combine


@pytest.fixture
def stand():
    yield "x"
    raise RuntimeError("stand is still busy")


@pytest.mark.native
def test_selected(stand, plugin_value: str, conftest_value: str) -> None:
    assert combine(plugin_value, conftest_value) == "wrong"
'''


def test_ingest_takes_a_real_run_whose_check_and_tear_down_failed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = prepared_project(tmp_path, generated_content=TWICE)
    _human_run(project, _materialize(project, run_root, capsys))
    _code, out = _pytest_ingest(project, run_root, capsys)
    assert out.get("verdict") == "FAIL" and out["failure_classes"] == {"check": 1}, out  # a check that did not match: the application may be wrong
    assert cli("report", "--project", str(project), "--run", run_root.name)[0] == 0
    said = (run_root / "report.md").read_text(encoding="utf-8")
    assert "test_selected (FAIL, проверка)" in said and "failed on teardown" in said, said[-4000:]


# --- a generated file that can not be imported: pytest writes one row of the collection, no tests ---

BROKEN = '''import pytest

import nosuchlib_zz

from sample import combine


@pytest.mark.native
def test_selected(plugin_value: str, conftest_value: str) -> None:
    assert combine(plugin_value, conftest_value)
'''


def test_collection_failure_names_the_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = prepared_project(tmp_path, generated_content=BROKEN)
    _human_run(project, _materialize(project, run_root, capsys))
    _code, out = _pytest_ingest(project, run_root, capsys)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "не импортируется" in out["fix"] and "tests/test_generated.py" in out["fix"], out
    assert "ModuleNotFoundError: No module named 'nosuchlib_zz'" in out["fix"] and "--no-reports --reason TESTS_NOT_STARTED" in out["fix"], out["fix"]
    closed = cli("ingest", "--project", str(project), "--run", run_root.name, "--no-reports", "--reason", "TESTS_NOT_STARTED")  # the advice, done literally
    assert closed[1]["status"] == "ok" and closed[1].get("verdict") == "NOT_RUNNABLE", closed
    assert not (project / "tests" / "test_generated.py").exists()  # the tests are taken out


def test_collection_failure_of_a_foreign_file_keeps_the_usual_words(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = prepared_project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    suite = next(token.split("=", 1)[1] for token in printed["command"] if token.startswith("junit_suite_name="))
    error = '<error message="collection failure">tests/test_other.py:1: in &lt;module&gt;&#10;E   ImportError: no thing</error>'
    path = project / "test-results" / "pytest.xml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'<testsuites><testsuite name="{suite}" tests="1"><testcase classname="" name="tests.test_other">{error}</testcase></testsuite></testsuites>', encoding="utf-8")
    _code, out = _pytest_ingest(project, run_root, capsys)
    assert out["reason"] == "INGEST_REPORT_MISMATCH" and "не импортируется" not in out["fix"] and "напечатайте новую команду" in out["fix"], out["fix"]


def _collection(text: str, classname: str = "", name: str = "tests.test_g", message: str = "collection failure", tag: str = "error") -> list[str]:
    body = f'<{tag} message="{message}">{text}</{tag}>'
    return _match(_python(), _suite(_case(name, body, classname)), java=False)[1]


def test_the_line_of_a_syntax_error_is_the_error_not_the_place() -> None:
    text = "E     File &quot;/p/tests/test_g.py&quot;, line 3&#10;E       def (&#10;E   SyntaxError: invalid syntax"
    assert any(error == f"{run_tests.COLLECTION}tests/test_g.py → «SyntaxError: invalid syntax»" for error in _collection(text)), _collection(text)


def test_the_line_of_an_import_error_goes_through_the_secret_rules() -> None:
    errors = _collection("E   ImportError: password=Qx7!vRt9pLm2")
    assert any("значение скрыто" in error for error in errors) and not any("Qx7" in error for error in errors), errors


_SESSION = "Zk3q9Lm2" + "Xv7Rt1Ab"  # invented
_BASIC = base64.b64encode(("ci:" + "Qw3rty" + "Zx9").encode()).decode()


@pytest.mark.parametrize("line, value", [
    ("Cookie: session=" + _SESSION, _SESSION),
    ("Set-Cookie: SESSION=" + _SESSION + "; Path=/", _SESSION),
    ("Authorization: Basic " + _BASIC, _BASIC),
], ids=["cookie", "set-cookie", "basic"])
def test_a_header_in_the_line_of_an_import_error_is_not_shown(line: str, value: str) -> None:
    errors = _collection("E   ValueError: " + line)
    assert any("значение скрыто" in error for error in errors) and not any(value in error for error in errors), errors


@pytest.mark.parametrize("row", [{"classname": "tests.test_g"}, {"name": "tests.test_other"}, {"name": "test_g"}, {"message": "boom"}, {"tag": "failure"}],
                         ids=["a class name", "another file", "a part of the name", "another message", "a failure"])
def test_no_other_row_is_called_a_file_that_does_not_import(row: dict[str, str]) -> None:
    assert not any(error.startswith(run_tests.COLLECTION) for error in _collection("E   ImportError: x", **row))


# --- settings of pytest above the module put a tail of the path of the module before the names ---

def _in_svc(*files: str) -> RunnerCompatibility:
    """The module ``/x/proj/svc`` with one reviewed test ``test_one`` in each of *files*."""
    pairs = tuple((f"FILE-{number}", "SYMBOL-1") for number in range(1, len(files) + 1))
    bindings = {pair: {"path": Path("/x/proj/svc") / path, "relative_path": path, "node": path, "locator": {"kind": "python_module_function", "function_name": "test_one"}}
                for pair, path in zip(pairs, files)}
    return RunnerCompatibility("READY", pairs, bindings, {pair[0]: "sha256:0" for pair in pairs}, ())


def _refused(compat: RunnerCompatibility, *rows: str) -> list[str]:
    return _match(compat, _suite(*rows), java=False)[1]


@pytest.mark.parametrize("classname", ["tests.test_g", "svc.tests.test_g", "proj.svc.tests.test_g", "x.proj.svc.tests.test_g"])
def test_a_tail_of_the_path_of_the_module_is_accepted(classname: str) -> None:
    assert _refused(_in_svc("tests/test_g.py"), _row(classname=classname)) == []


@pytest.mark.parametrize("classname", ["other.tests.test_g", "vc.tests.test_g", "Svc.tests.test_g", "proj.tests.test_g", "svc.proj.tests.test_g", "svc.svc.tests.test_g", "svc/tests.test_g"])
def test_a_foreign_or_partial_prefix_is_refused(classname: str) -> None:
    assert _refused(_in_svc("tests/test_g.py"), _row(classname=classname))


def test_one_prefix_for_the_whole_report() -> None:
    compat = _in_svc("tests/test_g.py", "svc/tests/test_g.py")
    bare, under, twice = (_row(classname=name) for name in ("tests.test_g", "svc.tests.test_g", "svc.svc.tests.test_g"))
    assert _refused(compat, bare, under) == []  # no prefix: each file under its own name
    assert _refused(compat, under, twice) == []  # the settings above: both under one prefix
    for alone in (bare, under, twice):
        assert "missing required pair" in _refused(compat, alone), alone
    assert _refused(compat, bare, twice)  # two prefixes in one report
    rows, _errors = run_tests.records_from_snapshots({Path("a.xml"): _suite(under)}, compat, "RUN-1", {"source_digest": "s"}, java=False)
    assert [row["file_id"] for row in rows] == ["FILE-2"], rows  # no prefix, where it fits, is the only one


@pytest.mark.parametrize("file, taken", [("svc/tests/test_g.py", True), ("tests/test_g.py", False), ("proj/svc/tests/test_g.py", False)])
def test_a_file_of_a_row_stands_under_the_same_prefix(file: str, taken: bool) -> None:
    row = f'<testcase name="test_one" classname="svc.tests.test_g" file="{file}" time="0"/>'
    assert (_refused(_in_svc("tests/test_g.py"), row) == []) is taken


def test_the_prefix_reads_no_file(monkeypatch: pytest.MonkeyPatch) -> None:
    compat, data = _in_svc("tests/test_g.py"), _suite(_row(classname="proj.svc.tests.test_g"))
    parsed = run_tests.parse_junit_bytes(data)

    def touched(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"the disk was asked: {args[:1]}")

    with monkeypatch.context() as patch:
        for target in ("os.stat", "os.lstat", "builtins.open", "io.open", "os.path.realpath", "os.scandir", "os.listdir"):
            patch.setattr(target, touched)
        _rows, errors = run_tests.match_junit_cases(parsed, compat, "RUN-1", {"source_digest": "s"}, False, strict=True)
    assert errors == []


def test_the_words_of_a_failure_are_found_under_the_prefix() -> None:
    data = {Path("a.xml"): _suite(_row(CHECK, "proj.svc.tests.test_g"))}
    compat = _in_svc("tests/test_g.py")
    evidence, _errors = run_tests.records_from_snapshots(data, compat, "RUN-1", {"source_digest": "s"}, java=False)
    failed = run_tests._failed_methods(data, compat, evidence, java=False)
    assert [row["failure_class"] for row in failed] == ["check"] and "assert 1 == 2" in failed[0]["message"], failed


def test_a_file_that_does_not_import_is_named_under_the_prefix() -> None:
    errors = _collection("E   ImportError: x", name="svc.tests.test_g")
    assert not any(error.startswith(run_tests.COLLECTION) for error in errors), errors  # the module of _python() is no "svc"
    body = '<error message="collection failure">E   ImportError: x</error>'
    errors = _refused(_in_svc("tests/test_g.py"), _case("svc.tests.test_g", body, ""))
    assert any(error.startswith(run_tests.COLLECTION) for error in errors), errors


def test_settings_above_the_project_are_accepted(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    real = helpers_mode_b.module_python

    def above(project: Path) -> object:
        made = real(project)
        (project / "pyproject.toml").write_text('[project]\nname = "fixture"\nversion = "0"\n', encoding="utf-8")
        (project.parent / "pytest.ini").write_text("[pytest]\naddopts = -p project_plugin --strict-markers\npythonpath = project/src\nmarkers =\n    native: a marker\n", encoding="utf-8")
        return made

    monkeypatch.setattr(helpers_mode_b, "module_python", above)
    project, run_root, _attempt_id = prepared_project(tmp_path)
    done = _human_run(project, _materialize(project, run_root, capsys))
    assert 'classname="project.tests.test_generated"' in (project / "test-results" / "pytest.xml").read_text(encoding="utf-8"), done.stdout[-1500:]
    _code, out = _pytest_ingest(project, run_root, capsys)
    assert out.get("status") == "ok" and out.get("verdict") == "PASS", out


# --- names a Gradle report can not carry are refused at submit, before a test is written ---

def _submitted(tmp_path: Path, tool: str, line: str) -> tuple[int, str]:
    """The submit of an automation whose one test method is declared by *line*: the exit and all the words of the answer."""
    run = java_run(tmp_path / "project", tool)
    text = JAVA_TEST.replace("@Test void products() { }", line)
    _step, code, out = flow(run, java_answer(run, [("src/test/java/sample/ProductsTest.java", text, "sample.ProductsTest")]))[0]
    return code, json.dumps(out, ensure_ascii=False)


@pytest.mark.parametrize("line", ["@RepeatedTest(2) void products() { }", "@org.junit.jupiter.api.TestFactory java.util.List<String> products() { return java.util.List.of(); }"],
                         ids=["repeated", "factory"])
def test_gradle_refuses_dynamic_names_at_submit(tmp_path: Path, line: str) -> None:
    code, said = _submitted(tmp_path, "gradle", line)
    assert code == 2 and "RUNNER_GRADLE_TEST_NAME" in said and "замени @RepeatedTest / @TestFactory на @Test" in said, said[-800:]


@pytest.mark.parametrize("tool, line", [("maven", "@RepeatedTest(2) void products() { }"), ("gradle", "@Test void products() { } // not @RepeatedTest, not \"@TestFactory\""),
                                        ("gradle", "@TestTemplate void products() { }")], ids=["maven", "a comment", "a template"])
def test_no_other_test_is_refused_for_its_name_in_a_report(tmp_path: Path, tool: str, line: str) -> None:
    assert "RUNNER_GRADLE_TEST_NAME" not in _submitted(tmp_path, tool, line)[1]
