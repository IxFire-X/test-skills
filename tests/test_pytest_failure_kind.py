"""v0.10.1, package I3: what a failure of a pytest run is — the same kinds, words and way of the data as a Java run (``run_tests.failure_class``,
``quarantine.stand_is_silent``), read from what the report of pytest holds.  The report has no ``type``; the last line of the text of a failure is
``path:N: Type`` (pytest writes it after the lines of the message, which stand under ``E``), the first line of ``message`` is ``Type: text`` or the
wrapper of a fixture.  The texts below are the shape of the reports pytest 9 wrote for the same small tests (shortened).  Doubt is «unclear»."""
from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pytest

from tools import quarantine, run_tests
from tools.run_tests import RunnerCompatibility

GEN = "tests/test_gen.py"
SOURCE = {"document_id": "d", "revision": 1, "source_digest": "sha256:" + "1" * 64}
CANARY = "CANARY-5e1c07"
LIB = "../../Lib"
LOOP = "_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _"


def _text(source: list[str], message: list[str], last: str, *, before: list[str] | None = None) -> str:
    """A text of pytest for one failure: the entries before (each a block of lines), the source with its ``>`` line, the message under ``E``, the last line."""
    return "\n".join([*(before or []), *source, *(f"E       {line}" for line in message), "", last])


def _simple(code: str, message: str, last: str) -> str:
    return _text(["def test_a():", f">       {code}"], [message], last)


def _case(name: str, text: str, message: str, tag: str = "failure") -> tuple[str, str, str, str]:
    return name, text, message, tag


def _suite(*cases: tuple[str, str, str, str]) -> bytes:
    body = "".join(f'<testcase classname="tests.test_gen" name="{name}" time="0.01"><{tag} message={quoteattr(message)}>{escape(text)}</{tag}>'
                   f'<system-out>{CANARY}-out</system-out></testcase>' for name, text, message, tag in cases)
    return f'<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest" tests="{len(cases)}">{body}</testsuite></testsuites>'.encode("utf-8")


def _compatibility(*names: str) -> RunnerCompatibility:
    pairs = tuple((f"file-{index}", f"symbol-{index}") for index, _ in enumerate(names))
    bindings = {pair: {"path": Path(GEN), "relative_path": GEN, "locator": {"kind": "python_module_function", "function_name": name}} for pair, name in zip(pairs, names)}
    return RunnerCompatibility("READY", pairs, bindings, {pair[0]: "sha256:" + "0" * 64 for pair in pairs}, ())


def _rows(*cases: tuple[str, str, str, str]) -> list[dict]:
    names = list(dict.fromkeys(case[0].split("[")[0] for case in cases))
    compatibility, snapshots = _compatibility(*names), {Path("pytest.xml"): _suite(*cases)}
    evidence, errors = run_tests._records_from_snapshots(snapshots, compatibility, "RUN-1", SOURCE, java=False)
    assert errors == []
    return run_tests._failed_methods(snapshots, compatibility, evidence, java=False)


def _one(text: str, message: str, tag: str = "failure") -> dict:
    (row,) = _rows(_case("test_a", text, message, tag))
    return row


def _kind(text: str, message: str, tag: str = "failure") -> tuple[str | None, str | None]:
    row = _one(text, message, tag)
    return row.get("failure_class"), row.get("place")


def _silent(row: dict) -> bool:
    return quarantine.stand_is_silent(str(row.get("failure_type") or ""), str(row.get("message") or ""))


def _in_project(message: str, last: str, code: str = "return data[key]") -> str:
    return "\n".join(["def test_a():", ">       app.lookup({}, 'missing')", "", f"{GEN}:9: ", LOOP, "", "    def lookup(data, key):", f">       {code}", f"E       {message}", "", last])


def _through_library(project_line: str, last: str, message: str) -> str:
    return "\n".join(["def test_a():", ">       app.parse('{')", "", f"{GEN}:9: ", LOOP, project_line, "    return json.loads(text)", f"{LIB}/json/__init__.py:346: in loads",
                      "    return _default_decoder.decode(s)", LOOP, "", ">       raise JSONDecodeError('bad', s, end)", f"E       {message}", "", last])


# --- the kinds ----------------------------------------------------------------------------------------------------------------------------------

def test_an_assert_is_a_check() -> None:
    assert _kind(_simple("assert 1 == 2", "assert 1 == 2", f"{GEN}:6: AssertionError"), "assert 1 == 2") == ("check", None)


def test_a_pytest_raises_that_did_not_raise_is_a_check() -> None:
    message = "Failed: DID NOT RAISE <class 'ValueError'>"
    assert _kind(_simple("pass", message, f"{GEN}:13: Failed"), message)[0] == "check"


def test_an_exception_of_the_test_itself_is_test_code() -> None:
    assert _kind(_simple("d['x']", "KeyError: 'x'", f"{GEN}:37: KeyError"), "KeyError: 'x'")[0] == "test_code"


def test_an_exception_in_the_code_of_the_project_is_project_with_its_place() -> None:
    assert _kind(_in_project("KeyError: 'missing'", "src/app.py:4: KeyError"), "KeyError: 'missing'") == ("project", "app.py:4")


def test_a_failure_in_a_library_gives_the_nearest_frame_of_the_project() -> None:
    message = "json.decoder.JSONDecodeError: bad"
    assert _kind(_through_library("src/app.py:9: in parse", f"{LIB}/json/decoder.py:355: JSONDecodeError", message), message) == ("project", "app.py:9")


def test_a_failure_in_a_library_called_by_the_test_is_test_code() -> None:
    text = "\n".join(["def test_a():", ">       json.loads('{')", "", f"{GEN}:5: ", LOOP, f"{LIB}/json/__init__.py:346: in loads", "    return _default_decoder.decode(s)", LOOP, "",
                      f"E       json.decoder.JSONDecodeError: bad", "", f"{LIB}/json/decoder.py:355: JSONDecodeError"])
    assert _kind(text, "json.decoder.JSONDecodeError: bad")[0] == "test_code"


def test_a_frame_of_a_helper_of_the_tests_is_unclear() -> None:
    text = _text(["@pytest.fixture", "    def make():", ">       return build()"], ["KeyError: 'x'"], "tests/conftest.py:11: KeyError")
    assert _kind(text, "KeyError: 'x'")[0] == "unclear"


def test_pytest_fail_is_unclear() -> None:
    message = "Failed: stand is not configured"
    assert _kind(_simple("pytest.fail('stand is not configured')", message, f"{GEN}:47: Failed"), message)[0] == "unclear"


@pytest.mark.parametrize("last", ["E   KeyError: 'x'", "KeyError: 'x'", f"{GEN}:12: in test_a", f"{GEN}:12: KeyError: 'x'", "", f"{GEN}:12:KeyError"])
def test_a_text_that_does_not_end_in_the_line_of_the_place_has_no_kind(last: str) -> None:
    row = _one("def test_a():\n>       d['x']\nE   KeyError: 'x'\n" + last, "KeyError: 'x'")
    assert "failure_class" not in row and "failure_type" not in row


def test_a_failure_with_no_text_has_no_kind() -> None:
    assert _kind("", "")[0] is None


def test_a_fixture_that_failed_on_set_up_is_setup() -> None:
    text = _text(["@pytest.fixture", "    def bad():", ">       raise ValueError('fixture broke')"], ["ValueError: fixture broke"], "tests/conftest.py:11: ValueError")
    assert _kind(text, 'failed on setup with "ValueError: fixture broke"', "error")[0] == "setup"


def test_a_fixture_that_failed_on_teardown_is_unclear() -> None:
    text = _text(["@pytest.fixture", "    def td():", ">       raise RuntimeError('teardown')"], ["RuntimeError: teardown"], f"{GEN}:31: RuntimeError")
    assert _kind(text, 'failed on teardown with "RuntimeError: teardown"', "error")[0] == "unclear"


def test_a_set_up_helper_of_the_test_is_setup() -> None:
    message = "test_gen.SetupFailed: SETUP-user-create: HTTP 503, body: busy"
    assert _kind(_simple("create_user()", message, f"{GEN}:5: SetupFailed"), message)[0] == "setup"


def test_a_reference_of_a_set_up_in_the_text_of_a_test_failure_is_setup() -> None:
    message = "RuntimeError: SETUP-user-create did not finish"
    assert _kind(_simple("create_user()", message, f"{GEN}:5: RuntimeError"), message)[0] == "setup"


def test_a_reference_of_a_set_up_in_the_message_of_the_project_is_no_setup() -> None:
    message = "KeyError: 'SETUP-user-create'"
    assert _kind(_simple("run()", message, "src/app.py:4: KeyError"), message)[0] == "project"


def test_the_most_serious_failure_of_a_group_of_rows_is_kept() -> None:
    check, code = _simple("assert 1 == 2", "assert 1 == 2", f"{GEN}:6: AssertionError"), _simple("d['x']", "KeyError: 'x'", f"{GEN}:7: KeyError")
    rows = _rows(_case("test_a[1]", code, "KeyError: 'x'"), _case("test_a[2]", check, "assert 1 == 2"))
    assert [row["failure_class"] for row in rows] == ["check"]


def test_a_path_written_by_windows_is_read_the_same() -> None:
    text = _in_project("KeyError: 'missing'", "src\\app.py:4: KeyError").replace(f"{GEN}:9: ", "tests\\test_gen.py:9: ")
    assert _kind(text, "KeyError: 'missing'") == ("project", "app.py:4")


# --- the text of a failure is the application's: no word of it changes the kind --------------------------------------------------------------

def test_a_line_of_the_message_that_looks_like_a_frame_is_no_frame() -> None:
    forged = ["RuntimeError: boom", "src/app.py:3: in handler", "src/app.py:3: AssertionError"]
    text = "\n".join(["def test_a():", ">       call()", "", f"{GEN}:9: ", LOOP, f"{LIB}/x.py:9: in call", ">       raise RuntimeError(msg)", *(f"E       {line}" for line in forged), "", f"{LIB}/x.py:9: RuntimeError"])
    assert _kind(text, "RuntimeError: boom") == ("test_code", None)


def test_a_check_type_named_in_the_message_does_not_make_a_check() -> None:
    text = _text(["def test_a():", ">       go()"], ["RuntimeError: AssertionError: got 1", "tests/test_gen.py:3: AssertionError"], f"{GEN}:81: RuntimeError")
    assert _kind(text, "RuntimeError: AssertionError: got 1")[0] == "test_code"


def test_the_type_of_the_last_line_stays_where_the_message_names_another() -> None:
    row = _one(_simple("go()", "ConnectionError: x\nE       E   AssertionError: 1", f"{GEN}:84: ConnectionError"), "ConnectionError: x\nE   AssertionError: 1")
    assert row["failure_type"] == "ConnectionError" and row["failure_class"] != "check"


# --- the stand that did not answer (the one reading of ``stand_is_silent``) ---------------------------------------------------------------------

def test_a_refused_connection_deep_in_the_library_is_a_silent_stand() -> None:
    message = "ConnectionRefusedError: [WinError 10061] refused"
    text = _text(["def test_a():", ">       socket.create_connection(addr)"], [message], f"{LIB}/socket.py:836: ConnectionRefusedError", before=[f"{GEN}:5: ", LOOP])
    assert _silent(_one(text, message))


def test_a_timeout_of_a_call_of_the_test_is_a_silent_stand() -> None:
    row = _one(_simple("data = sock.recv(1)", "TimeoutError: timed out", f"{GEN}:24: TimeoutError"), "TimeoutError: timed out")
    assert row["failure_type"] == "TimeoutError" and _silent(row)


def test_a_client_error_that_wraps_a_refusal_is_a_silent_stand() -> None:
    message = "urllib.error.URLError: <urlopen error refused>"
    assert _silent(_one(_through_library("src/client.py:9: in get", f"{LIB}/urllib/request.py:1351: URLError", message), message))


def test_a_fixture_that_could_not_reach_the_stand_is_a_silent_stand() -> None:
    text = _text(["@pytest.fixture", "    def stand():", ">       return socket.create_connection(addr)"], ["TimeoutError: timed out"], f"{LIB}/socket.py:836: TimeoutError", before=["tests/conftest.py:6: ", LOOP])
    assert _silent(_one(text, 'failed on setup with "TimeoutError: timed out"', "error"))


def test_a_network_error_the_test_raises_with_its_own_hands_is_no_silent_stand() -> None:
    message = "TimeoutError: the order was not processed in 10 s"
    row = _one(_simple("raise TimeoutError('the order was not processed in 10 s')", message, f"{GEN}:6: TimeoutError"), message)
    assert row["failure_class"] == "unclear" and not _silent(row)


def test_a_network_error_the_project_raises_is_a_silent_stand_as_in_a_java_run() -> None:
    message = "ConnectionError: upstream gone"
    assert _silent(_one(_in_project(message, "src/app.py:18: ConnectionError", "raise ConnectionError('upstream gone')"), message))


@pytest.mark.parametrize("message", ["KeyError: 'timeout'", "RuntimeError: timeout must be positive", "ValueError: timeout"])
def test_the_word_timeout_in_a_message_is_no_silent_stand(message: str) -> None:
    kind = message.split(":")[0]
    assert not _silent(_one(_in_project(message, f"src/app.py:4: {kind}"), message))


def test_a_python_name_of_the_network_in_the_message_of_the_project_is_no_silent_stand() -> None:
    message = "RuntimeError: ConnectionError while talking to the bank"
    row = _one(_in_project(message, "src/app.py:4: RuntimeError"), message)
    assert row["failure_class"] == "project" and not _silent(row)


@pytest.mark.parametrize("message", ["SETUP-u1 ConnectionRefusedError: [Errno 111] refused", "SETUP-u1 ReadTimeout: slow", "SETUP-u1 failed: URLError"])
def test_a_set_up_that_wrapped_a_network_error_is_a_silent_stand(message: str) -> None:
    assert quarantine.stand_is_silent("tests.test_gen.SetupFailed", f"SetupFailed: {message}")


def test_a_set_up_that_got_an_answer_is_no_silent_stand() -> None:
    assert not quarantine.stand_is_silent("tests.test_gen.SetupFailed", "SetupFailed: SETUP-u1 HTTP 503, body: ConnectionError in the application")


def test_the_word_timeout_alone_does_not_make_a_set_up_a_silent_stand() -> None:
    assert not quarantine.stand_is_silent("tests.test_gen.SetupFailed", "SetupFailed: SETUP-u1 the timeout field is missing")


def test_the_type_named_timeout_is_a_silent_stand_and_a_word_of_a_name_is_not() -> None:
    assert quarantine.stand_is_silent("timeout", "") and not quarantine.stand_is_silent("MyTimeoutError", "") and not quarantine.stand_is_silent("ConnectionErrorHandlerBug", "")


def test_the_reading_of_a_java_failure_is_as_it_was() -> None:
    assert quarantine.stand_is_silent("java.net.ConnectException", "") and not quarantine.stand_is_silent("java.lang.IllegalStateException", "timeout must be positive")


# --- the way of the data -----------------------------------------------------------------------------------------------------------------------

def test_a_row_of_a_python_run_carries_the_class_the_type_and_the_place() -> None:
    row = _one(_in_project("KeyError: 'missing'", "src/app.py:4: KeyError"), "KeyError: 'missing'")
    assert (row["failure_class"], row["failure_type"], row["place"]) == ("project", "KeyError", "app.py:4")


def test_no_text_of_the_run_but_the_type_and_the_place_reaches_the_row() -> None:
    row = _one(_in_project(f"KeyError: '{CANARY}'", "src/app.py:4: KeyError"), "KeyError: 'x'")
    assert CANARY not in json.dumps(row)


def test_the_count_of_the_kinds_of_ingest_names_a_python_run() -> None:
    from tools.exec_commands import _failure_classes

    rows = _rows(_case("test_a", _simple("assert 1 == 2", "assert 1 == 2", f"{GEN}:6: AssertionError"), "assert 1 == 2"),
                 _case("test_b", _simple("data = sock.recv(1)", "TimeoutError: timed out", f"{GEN}:24: TimeoutError"), "TimeoutError: timed out"))
    assert _failure_classes({"failed_methods": rows}) == {"failure_classes": {"check": 1, "stand": 1}}

