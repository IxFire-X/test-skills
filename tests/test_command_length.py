"""V0b/C19: the printed build command is measured before it is printed; too long, its tests are listed by class, and still too long is refused.

realworld-b: 74 ``--tests`` flags made 9011 characters; ``gradlew.bat`` goes through cmd.exe (8191) and the tests never started, while
materialize said ok.  Only the printed form is shortened: the closed request, its digest and the reports it is held against stay per method."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.p4_flow import flow_args
from tests.test_exec_prepares import _project
from tools import exec_commands
from tools.execution_adapters import GRADLE, MAVEN, PYTEST, ExecutionRequest, command_for
from tools.pilot_state import read_attempt_receipt
from tools.run_pipeline import HostStop
from tools.run_tests import _java_class, _java_node


PROJECT = Path("/p")
CLASS = "io.github.demo.requirements.RealApiRequirementsTest"
LONG = "tcB1_{:03d}_registrationReturnsUserWithTokenAndTheRestOfAVeryLongName"


def _java_artifacts(classes: dict[str, int], *, nested: str = "", helpers: int = 0, tagged: bool = False, name: str = "given{}") -> dict:
    """``classes``: the tests of each class; ``helpers``: setup helpers (``given*``, no @Test unless ``tagged``) added to every class, each with a ``setup`` relation only."""
    files, symbols, relations = [], [], []
    for index, (fqn, count) in enumerate(classes.items(), 1):
        body = "".join(f"@Test void {LONG.format(n)}() {{}}\n" for n in range(count))
        inner = {"": "", "helper": "private static final class Step { int n; }\n", "tests": "@Nested class Inner { @Test void x() {} }\n", "undeclared": "@Test void extra() {}\n"}[nested]
        prepare = "".join(("@Test " if tagged else "") + f"void {name.format(n)}() {{}}\n" for n in range(helpers))
        files.append({"file_id": f"FILE-{index}", "path": fqn.replace(".", "/") + ".java",
                      "content": f"package x;\npublic class {fqn.rsplit('.', 1)[1]} {{\n{prepare}{body}{inner}}}\n"})
        symbols += [{"file_id": f"FILE-{index}", "symbol_id": f"S-{index}-{n}",
                     "locator": {"kind": "java_class_method", "class_fqn": fqn, "method_name": LONG.format(n)}} for n in range(count)]
        symbols += [{"file_id": f"FILE-{index}", "symbol_id": f"H-{index}-{n}",
                     "locator": {"kind": "java_class_method", "class_fqn": fqn, "method_name": name.format(n)}} for n in range(helpers)]
        relations += [{"kind": "operation", "file_id": f"FILE-{index}", "symbol_id": f"S-{index}-{n}"} for n in range(count)]
        relations += [{"kind": "setup", "file_id": f"FILE-{index}", "symbol_id": f"H-{index}-{n}"} for n in range(helpers)]
    return {"generated_files": files, "generated_symbols": symbols, "implementation_relations": relations}


def _request(adapter: str, selectors: tuple[str, ...], executable: str) -> ExecutionRequest:
    reports, argv = command_for(adapter, executable, "default", selectors)
    return ExecutionRequest(adapter, executable, argv, "/p", selectors, 600, reports, ("PROJECT_NATIVE_ENV",), "default", ())


def _selectors(artifacts: dict) -> tuple[str, ...]:
    """The selected tests: what ``required_symbol_pairs`` gives - a symbol with a relation other than ``setup``."""
    tests = {(row["file_id"], row["symbol_id"]) for row in artifacts["implementation_relations"] if row["kind"] != "setup"}
    rows = [row["locator"] for row in artifacts["generated_symbols"] if (row["file_id"], row["symbol_id"]) in tests]
    return tuple(f"{loc['class_fqn']}#{loc['method_name']}" for loc in rows)


def _fit(request: ExecutionRequest, artifacts: dict) -> list[str]:
    challenge = exec_commands._challenge(request, "0123456789abcdef")
    working, command = exec_commands._fit_command(PROJECT, Path("/p"), ".", request, challenge, artifacts)
    assert all(len(form) <= exec_commands._LINE_LIMIT for form in exec_commands.printed_forms(PROJECT, working, command))
    return command


def test_74_methods_of_one_class_are_printed_as_the_class() -> None:
    artifacts = _java_artifacts({CLASS: 74})
    request = _request(GRADLE, _selectors(artifacts), "/p/gradlew")
    assert len(exec_commands.printed_forms(PROJECT, ".", exec_commands._human_command(PROJECT, Path("/p"), ".", request, {})[1])[0]) > exec_commands._LINE_LIMIT
    command = _fit(request, artifacts)
    assert [command[i + 1] for i, token in enumerate(command) if token == "--tests"] == [CLASS]


def test_two_classes_are_two_class_selectors_in_a_maven_command() -> None:
    other = "io.github.demo.requirements.OtherRequirementsTest"
    artifacts = _java_artifacts({CLASS: 45, other: 45})
    command = _fit(_request(MAVEN, _selectors(artifacts), "/p/mvnw"), artifacts)
    assert f"-Dtest={CLASS},{other}" in command


def test_a_short_command_keeps_its_methods() -> None:
    artifacts = _java_artifacts({CLASS: 3})
    request = _request(GRADLE, _selectors(artifacts), "/p/gradlew")
    assert _fit(request, artifacts) == exec_commands._human_command(PROJECT, Path("/p"), ".", request, {})[1]


def test_a_class_with_some_of_its_tests_unselected_is_not_shortened_and_is_refused() -> None:
    artifacts = _java_artifacts({CLASS: 74})
    request = _request(GRADLE, _selectors(artifacts)[:-1], "/p/gradlew")  # one generated test is not selected: the class would run it too
    with pytest.raises(HostStop) as refused:
        _fit(request, artifacts)
    assert refused.value.code == "COMMAND_NOT_PRINTABLE" and str(exec_commands._LINE_LIMIT) in str(refused.value) and "знак" in str(refused.value)
    assert refused.value.fix and "materialize" in refused.value.fix


def test_a_class_with_setup_helpers_is_listed_by_class() -> None:
    artifacts = _java_artifacts({CLASS: 64}, helpers=8)  # the shape of the PQ1 run ed05cf1a: 64 tests and 8 given* helpers
    request = _request(MAVEN, _selectors(artifacts), "/p/mvnw")
    assert len(_selectors(artifacts)) == 64
    assert len(exec_commands.printed_forms(PROJECT, ".", exec_commands._human_command(PROJECT, Path("/p"), ".", request, {"value": "x"})[1])[0]) > exec_commands._LINE_LIMIT
    assert f"-Dtest={CLASS}" in _fit(request, artifacts)


def test_a_class_with_setup_helpers_and_an_unselected_test_is_not_listed_by_class() -> None:
    artifacts = _java_artifacts({CLASS: 64}, helpers=8)
    with pytest.raises(HostStop) as refused:
        _fit(_request(MAVEN, _selectors(artifacts)[:-1], "/p/mvnw"), artifacts)  # one real test is not selected: the class would run it
    assert refused.value.code == "COMMAND_NOT_PRINTABLE"


def test_a_class_with_a_helper_class_inside_is_still_listed_by_class() -> None:
    artifacts = _java_artifacts({CLASS: 74}, nested="helper")  # the shape of the realworld-b file: private static helper classes, no tests in them
    command = _fit(_request(GRADLE, _selectors(artifacts), "/p/gradlew"), artifacts)
    assert [command[i + 1] for i, token in enumerate(command) if token == "--tests"] == [CLASS]


def test_a_class_with_a_nested_class_that_holds_a_test_is_not_shortened() -> None:
    artifacts = _java_artifacts({CLASS: 74}, nested="tests")
    with pytest.raises(HostStop) as refused:
        _fit(_request(GRADLE, _selectors(artifacts), "/p/gradlew"), artifacts)
    assert refused.value.code == "COMMAND_NOT_PRINTABLE"


def test_the_methods_of_a_nested_class_are_never_generated_symbols(tmp_path: Path) -> None:
    text = _java_artifacts({CLASS: 1}, nested="tests")["generated_files"][0]["content"]
    parsed = _java_class(Path("RealApiRequirementsTest.java"), text)
    assert parsed is not None
    assert _java_node(parsed, {"kind": "java_class_method", "class_fqn": CLASS + "$Inner", "method_name": "x"}) is None
    assert _java_node(parsed, {"kind": "java_class_method", "class_fqn": CLASS, "method_name": "x"}) is None


def test_pytest_tests_of_one_file_are_printed_as_the_file() -> None:
    names = [f"test_a_long_scenario_name_number_{n:03d}_for_the_listing_of_pytest_node_ids" for n in range(110)]
    path = "tests/test_generated_requirements_of_the_service.py"
    artifacts = {"generated_files": [{"file_id": "F", "path": path, "content": "".join(f"def {name}():\n    pass\n" for name in names)}],
                 "generated_symbols": []}
    request = _request(PYTEST, tuple(f"{path}::{name}" for name in names), "/p/.venv/bin/python")
    assert len(exec_commands._human_command(PROJECT, Path("/p"), ".", request, {"value": "x"})[1]) > 100
    command = _fit(request, artifacts)
    assert command[-1] == path and command.count(path) == 1


def test_materialize_refuses_a_command_that_cannot_be_listed_shorter(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:

    project, run_root, attempt_id = _project(tmp_path)
    monkeypatch.setattr(exec_commands, "_LINE_LIMIT", 10)
    code = exec_commands.cmd_materialize(flow_args(project, run_root))
    refused = json.loads(capsys.readouterr().out)
    assert code == 2 and refused["status"] == "error" and refused["reason"] == "COMMAND_NOT_PRINTABLE", refused
    with pytest.raises((KeyError, ValueError, OSError)):  # nothing was printed: no command receipt
        read_attempt_receipt(run_root, attempt_id, "materialization-command", "ARTIFACT_PUBLISHED")


# --- the check at submit: the command the artifact would print, measured before anything is written into the project ---

def _row(artifacts: dict, selectors: tuple[str, ...]) -> dict | None:
    request = _request(MAVEN, selectors, "/p/mvnw")
    return exec_commands.command_too_long_row(PROJECT, Path("/p"), ".", request, artifacts)


def test_submit_passes_the_class_with_setup_helpers_of_the_pq1_run() -> None:
    artifacts = _java_artifacts({CLASS: 64}, helpers=8)  # ed05cf1a: 64 tests and 8 given* helpers; by methods 7 000+ characters, by the class a few hundred
    assert _row(artifacts, _selectors(artifacts)) is None


def test_submit_refuses_a_class_with_an_unselected_test_over_the_limit_with_the_numbers() -> None:
    artifacts = _java_artifacts({CLASS: 64}, helpers=8)
    row = _row(artifacts, _selectors(artifacts)[:-1])
    assert row["code"] == "RUNNER_COMMAND_TOO_LONG" and str(exec_commands._LINE_LIMIT) in row["message"] and "знак" in row["message"]
    length = int(row["message"].split("— ")[1].split(" знак")[0])
    assert length > exec_commands._LINE_LIMIT and "fix:" not in row["fix"] and "меньше классов" in row["fix"] and "вложенных классов" in row["fix"]


def test_submit_passes_a_short_command() -> None:
    artifacts = _java_artifacts({CLASS: 3})
    assert _row(artifacts, _selectors(artifacts)) is None


def test_a_setup_helper_with_a_test_annotation_is_run_by_the_class_so_the_class_is_not_listed() -> None:
    artifacts = _java_artifacts({CLASS: 64}, helpers=8, tagged=True)  # givenN carries @Test: a run of the class would run it as a test
    request = _request(MAVEN, _selectors(artifacts), "/p/mvnw")
    with pytest.raises(HostStop) as refused:
        _fit(request, artifacts)
    assert refused.value.code == "COMMAND_NOT_PRINTABLE"
    assert _row(artifacts, _selectors(artifacts))["code"] == "RUNNER_COMMAND_TOO_LONG"


def test_a_test_method_that_is_no_symbol_is_run_by_the_class_so_the_class_is_not_listed() -> None:
    artifacts = _java_artifacts({CLASS: 64}, nested="undeclared")
    assert _row(artifacts, _selectors(artifacts))["code"] == "RUNNER_COMMAND_TOO_LONG"


def test_each_file_is_parsed_once_for_all_its_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_tests

    artifacts = _java_artifacts({CLASS: 64}, helpers=8)
    real, parsed = run_tests._java_class, []
    monkeypatch.setattr(run_tests, "_java_class", lambda path, text: (parsed.append(path), real(path, text))[1])
    exec_commands._by_class(_request(MAVEN, _selectors(artifacts), "/p/mvnw"), artifacts)
    assert len(parsed) == 1


def test_a_test_method_with_a_dollar_in_its_name_is_refused_at_submit_with_the_advice_to_rename() -> None:
    artifacts = _java_artifacts({CLASS: 3}, helpers=1, name="owner$IsListed{}")
    request = _request(MAVEN, (CLASS + "#owner$IsListed0",), "/p/mvnw")
    row = exec_commands.command_too_long_row(PROJECT, Path("/p"), ".", request, artifacts)
    assert row["code"] == "RUNNER_COMMAND_NOT_PRINTABLE" and "$" in row["fix"] and "переимен" in row["fix"] and "не записан" in row["fix"]


def test_an_unprintable_path_of_the_launcher_is_refused_at_submit_with_the_advice_about_the_path() -> None:
    artifacts = _java_artifacts({CLASS: 3})
    row = exec_commands.command_too_long_row(PROJECT, Path("/p"), ".", _request(MAVEN, _selectors(artifacts), "/tools/m$v/mvn"), artifacts)
    assert row["code"] == "RUNNER_COMMAND_NOT_PRINTABLE" and "$" in row["fix"] and "путь" in row["fix"] and "не записан" in row["fix"]


def test_the_advice_of_a_too_long_command_names_the_unit_of_the_adapter() -> None:
    java = _row(_java_artifacts({CLASS: 64}, nested="undeclared"), _selectors(_java_artifacts({CLASS: 64})))
    path = "tests/test_generated_requirements_of_the_service.py"
    names = [f"test_a_long_scenario_name_number_{n:03d}_for_the_listing_of_pytest_node_ids" for n in range(110)]
    artifacts = {"generated_files": [{"file_id": "F", "path": path, "content": "".join(f"def {name}():\n    pass\n" for name in names) + "def test_extra():\n    pass\n"}],
                 "generated_symbols": [], "implementation_relations": []}
    request = _request(PYTEST, tuple(f"{path}::{name}" for name in names), "/p/.venv/bin/python")
    python = exec_commands.command_too_long_row(PROJECT, Path("/p"), ".", request, artifacts)
    assert "@Test" in java["fix"] and "вложенных классов" in java["fix"]
    assert "test_" in python["fix"] and "@Test" not in python["fix"] and "вложенных" not in python["fix"]
