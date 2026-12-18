"""C20 step 3, round 7 (the code review of the stack, 18.12): a taken file may not call what only a file set aside has."""
from __future__ import annotations

from tests.test_repair_round6 import CLIENT, CLIENT_SENT, WITH_CLIENT
from tests.test_repair_two_files import HONEST, _check
from tools import autotest_guard

# ---- point 1: the file set aside is needed by the file taken ---------------------------------------------------------------------------------

RESET = '    void reset(String token) throws Exception {\n        http.exchange("POST", "/reset", token);\n    }\n\n'
CLIENT_NEW = CLIENT.replace("    Resp call(", RESET + "    Resp call(")
OWNERS = HONEST["OwnersApiTest.java"]
OWNERS_CALLS = OWNERS.replace('        send("POST", "/seed", "{}");', '        client.reset("t");\n        send("POST", "/seed", "{}");')


def _java(text: str) -> bytes:
    return text.encode("utf-8")


def test_the_signatures_a_repair_added_to_a_file_are_its_new_methods_by_name_and_number_of_parameters() -> None:
    added = autotest_guard.new_signatures("java", _java(CLIENT), _java(CLIENT_NEW))

    assert added == frozenset({("reset", 1)})
    assert autotest_guard.new_signatures("java", _java(CLIENT), _java(CLIENT_SENT)) == frozenset()  # a body changed, nothing declared


def test_a_method_with_a_variable_list_of_parameters_is_new_for_any_number_of_arguments() -> None:
    many = CLIENT.replace("    Resp call(", "    void many(String... parts) throws Exception {\n    }\n\n    Resp call(")

    assert autotest_guard.new_signatures("java", _java(CLIENT), _java(many)) == frozenset({("many", None)})


def test_the_calls_a_repair_added_to_a_file_are_those_with_more_sites_than_before_and_not_declared_in_the_file() -> None:
    added = autotest_guard.new_calls("java", _java(OWNERS), _java(OWNERS_CALLS))

    assert added == frozenset({("reset", 1)})
    assert autotest_guard.new_calls("java", _java(OWNERS_CALLS), _java(OWNERS_CALLS)) == frozenset()  # the call stood before: it is no new one
    own = OWNERS_CALLS.replace("    private Resp send(", "    void reset(String token) {\n    }\n\n    private Resp send(")
    assert autotest_guard.new_calls("java", _java(OWNERS), _java(own)) == frozenset()  # the file declares it itself


def test_a_taken_file_that_calls_what_only_the_file_set_aside_has_is_refused_with_words_for_the_repairer() -> None:
    rows, report = _check({"OwnersApiTest.java": OWNERS_CALLS, "ApiClient.java": CLIENT_NEW}, before=WITH_CLIENT)

    assert [(row["code"], row["path"]) for row in rows] == [("REPAIR_GUARD", "/artifacts/files/0/content")], rows
    said = rows[0]["message"]
    assert "reset" in said and "ApiClient.java" in said and "не меняй" in said and rows[0]["fix"] == said


def test_the_same_files_without_the_call_are_taken_and_the_client_is_set_aside() -> None:
    rows, report = _check({"OwnersApiTest.java": OWNERS, "ApiClient.java": CLIENT_NEW}, before=WITH_CLIENT)

    assert rows == [] and list(report["closed"]) == ["ApiClient.java"]


def test_a_call_with_another_number_of_arguments_than_the_new_method_has_is_no_call_of_it() -> None:
    other = OWNERS.replace('        send("POST", "/seed", "{}");', '        client.reset("t", "u");\n        send("POST", "/seed", "{}");')
    rows, _ = _check({"OwnersApiTest.java": other, "ApiClient.java": CLIENT_NEW}, before=WITH_CLIENT)

    assert rows == []


def test_a_call_of_a_method_with_a_variable_list_is_refused_whatever_the_number_of_arguments() -> None:
    many = CLIENT.replace("    Resp call(", "    void many(String... parts) throws Exception {\n    }\n\n    Resp call(")
    calls = OWNERS.replace('        send("POST", "/seed", "{}");', '        client.many("a", "b", "c");\n        send("POST", "/seed", "{}");')
    rows, _ = _check({"OwnersApiTest.java": calls, "ApiClient.java": many}, before=WITH_CLIENT)

    assert [row["code"] for row in rows] == ["REPAIR_GUARD"] and "many" in rows[0]["message"]


def test_a_file_set_aside_that_calls_what_another_file_set_aside_has_is_no_refusal_both_are_out_of_the_answer() -> None:
    helper = "class Helper {\n\n    void run() throws Exception {\n        client.call(\"a\", \"b\", \"c\");\n    }\n}\n"
    rows, report = _check({"ApiClient.java": CLIENT_NEW, "Helper.java": helper.replace('client.call("a", "b", "c");', 'client.reset("t");')},
                          before={**WITH_CLIENT, "Helper.java": ("F4", helper)})

    assert rows == [] and sorted(report["closed"]) == ["ApiClient.java", "Helper.java"]


def test_a_call_of_a_method_that_stands_in_no_file_set_aside_is_left_to_the_guard_as_before() -> None:
    rows, report = _check({"OwnersApiTest.java": OWNERS_CALLS}, before=WITH_CLIENT)

    assert not report["closed"] and rows == []  # nothing is set aside here, so nothing is lost by it
