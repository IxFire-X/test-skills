"""C20 step 2, round 3: six corrections after the pairs of another reader (3 of 45 weakenings missed, 16 of 25 honest repairs refused).

1. the parameters of a method are split outside ``<…>``: ``Map<String, Object> owner`` is one parameter, so a helper that checks is read and the file is not refused whole;
2. the helper that brings the value is read like a failing test whose ``return`` stands where a check stands: the request before it is free, what is returned is the same call,
   nothing is done after it, no new frame;
3. the show names every changed call (``history(…) → byDate(…)``) — before the literals, outside their limit;
4. the set-up: ``throw new X`` where ``new X`` was thrown before, and a ``return`` of a value that is no literal, are allowed;
5. a literal in the input of a request may become a call of a method the automation names as a set-up;
6. a new private method: a name is compared with the calls a check makes, not with its variables; calls that moved into it are not lost."""
from __future__ import annotations

import pytest

from tools import autotest_guard as module
from tools.autotest_guard import guard, new_surface


def judge(before: str, *edits: tuple[str, str], test: str = "creates", setup: tuple[str, ...] = ()) -> list:
    after = before
    for old, new in edits:
        assert after.count(old) == 1, old
        after = after.replace(old, new)
    return guard("java", before.encode(), after.encode(), selected=frozenset({test}), main_types=frozenset(), stand_env=None, setup=frozenset(setup))


# ---- 1. the parameters of a method ---------------------------------------------------------------------------------------------------------

OWNER = '''import org.junit.jupiter.api.Test;

class OwnersTest {

    @Test
    void creates() {
        Reply reply = send("POST", "/owners");
        checkOwner("1", reply.owner());
    }

    private Reply send(String method, String path) {
        return client.call(method, path);
    }

    private void checkOwner(String ids, %s owner) {
        assertEquals(ids, owner.get("id"));
    }
}
'''


@pytest.mark.parametrize("parameter, names", [
    ("Map<String, Object>", ("ids", "owner")),
    ("Map<String, List<Integer>>", ("ids", "owner")),
    ("Map<String, Map<String, Set<Long>>>", ("ids", "owner")),
    ("final List<Map<String, ?>>", ("ids", "owner")),
])
def test_the_parameters_of_a_method_are_counted_outside_the_angle_brackets(parameter: str, names: tuple[str, ...]) -> None:
    f = module._File(OWNER % parameter)
    assert f.ms["OwnersTest.checkOwner"].params == names


@pytest.mark.parametrize("parameter", ["Map<String, Object>", "Map<String, List<Integer>>", "Map<String, Map<String, Set<Long>>>"])
def test_a_helper_with_generic_parameters_that_checks_is_read_and_the_request_may_change(parameter: str) -> None:
    text = OWNER % parameter
    assert judge(text, ('"/owners"', '"/v2/owners"')) == []
    assert judge(text, ('checkOwner("1", reply.owner());', 'checkOwner("1", other.owner());'))


def test_the_checks_the_guard_does_not_know_are_counted_in_the_tests_of_a_real_shape() -> None:
    """The helpers of the other reader's real files take ``Map<String, Object>`` parameters: not one test of this file may be left without a check the guard knows."""
    f = module._File(OWNER % "Map<String, Object>")
    assert [k for k, m in f.ms.items() if m.test and not any(s.check and module._known(s.text.split(" "), f) for s in f.stmts(k))] == []


# ---- 2. the helper that brings the value ---------------------------------------------------------------------------------------------------

HELPER = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        Reply reply = send("POST", "/orders", "{}");
        assertEquals(201, reply.status());
    }

    private Reply send(String method, String path, String body) {
        Request request = request(method, path);
        Reply answer = client.call(request, body);
        return answer;
    }
}
'''
SEND = "        Request request = request(method, path);\n"
CALL = "        Reply answer = client.call(request, body);\n"
RETURN = "        return answer;\n"

HELPER_CLOSED = {  # round 5: every one of these was once allowed; the helper through which the checked request goes is the person's now (П14)
    "the path built before the request": [(SEND, '        String appPath = path.startsWith("/api/") ? path.substring(4) : path;\n        Request request = request(method, appPath);\n')],
    "the path assigned before the request": [(SEND, '        path = "/api" + path;\n' + SEND)],
    "the argument of the request": [(SEND, "        Request request = request(method, path + \"?v=1\");\n")],
    "a header put on the request": [(CALL, '        request.header("Accept", "application/json");\n' + CALL)],
    "the arguments of the call": [(CALL, "        Reply answer = client.call(request, body == null ? \"\" : body);\n")],
}
HELPER_REFUSED = {
    "the work of the application done after the answer": [(RETURN, "        if (answer.ok()) {\n            repository.save(entity);\n        }\n" + RETURN)],
    "the status rewritten by the content": [(RETURN, "        if (answer.status() == 200 && answer.body().isEmpty()) {\n            answer = fake(404);\n        }\n" + RETURN)],
    "the status mapped on a line": [(RETURN, "        answer.setStatus(404);\n" + RETURN)],
    "the answer replaced by a new one": [(CALL, "        Reply answer = new Reply(200, \"\");\n")],
    "a literal returned": [(RETURN, "        return new Reply(404, \"\");\n")],
    "an answer of another receiver": [(CALL, "        Reply answer = other.call(request, body);\n")],
    "a second return in a frame": [(RETURN, "        if (answer == null) {\n            return fake(500);\n        }\n" + RETURN)],
    "a return ahead of the call": [(CALL, "        if (body == null) {\n            return fake(400);\n        }\n" + CALL)],
    "a statement after the first return is a new frame": [(RETURN, "        try {\n            return answer;\n        } finally {\n            cleanup();\n        }\n")],
}


@pytest.mark.parametrize("name", sorted(HELPER_CLOSED))
def test_the_helper_through_which_the_request_goes_is_closed_whatever_it_builds_before_the_call(name: str) -> None:
    found = judge(HELPER, *HELPER_CLOSED[name])
    assert {x.rule for x in found} == {"П14"}, [(x.rule, x.text) for x in found]


@pytest.mark.parametrize("name", sorted(HELPER_REFUSED))
def test_the_helper_may_not_change_what_it_returns_nor_do_anything_after_the_answer(name: str) -> None:
    assert judge(HELPER, *HELPER_REFUSED[name]), name


def test_the_calls_of_a_helper_that_moved_into_a_new_private_method_are_not_lost() -> None:
    moved = [(CALL, "        Reply answer = call(request, body);\n"), ("    private Reply send(", "    private Reply call(Request request, String body) {\n        return client.call(request, body);\n    }\n\n    private Reply send(")]
    assert {x.rule for x in judge(HELPER, *moved)} == {"П14"}  # round 5: closed whole, moved or not
    lost = [(CALL, "        Reply answer = call(request, body);\n"), ("    private Reply send(", "    private Reply call(Request request, String body) {\n        return null;\n    }\n\n    private Reply send(")]
    assert judge(HELPER, *lost)


def test_a_helper_that_brings_the_value_is_read_as_the_test_is_not_by_the_forms_of_a_forgery() -> None:
    """The same change in a failing test and in the helper gives the same answer: the status mapped between the answer and the check is refused in both."""
    assert judge(HELPER, (RETURN, "        if (answer.status() == 200) {\n            answer = fake(404);\n        }\n" + RETURN))
    test = '        Reply reply = send("POST", "/orders", "{}");\n'
    assert judge(HELPER, (test, test + "        if (reply.status() == 200) {\n            reply = fake(404);\n        }\n"))


# ---- 3. the show names a call that was replaced -------------------------------------------------------------------------------------------

FEED = '''import org.junit.jupiter.api.Test;

class FeedTest {

    @Test
    void reads() {
        Reply reply = getFeed("t");
        assertEquals(200, reply.status());
    }

    private void seed() {
        history("x");
    }

    private Reply getFeed(String token) {
        return client.call("GET", "/feed", token);
    }

    private Reply listArticles(String query) {
        return client.call("GET", "/articles", query);
    }

    private void history(String day) {
    }

    private void byDate(String day) {
    }
}
'''


def shown(before: str, *edits: tuple[str, str]) -> list[tuple[str, str]]:
    after = before
    for old, new in edits:
        assert after.count(old) == 1, old
        after = after.replace(old, new)
    return [(row.kind, row.text) for row in new_surface("java", before.encode(), after.encode())]


def test_a_call_that_was_replaced_in_a_failing_test_is_shown_with_both_names() -> None:
    rows = shown(FEED, ('getFeed("t")', 'listArticles("author=a")'))
    assert rows[0] == ("call", "вызов: getFeed(…) → listArticles(…) (другой помощник теста)")


def test_a_call_that_was_replaced_in_a_set_up_method_is_shown() -> None:
    assert ("call", "вызов: history(…) → byDate(…) (другой помощник теста)") in shown(FEED, ('history("x");', 'byDate("x");'))


def test_a_call_that_is_no_method_of_the_file_is_shown_without_the_note() -> None:
    assert shown(FEED, ('history("x");', 'audit.log("x");'))[0] == ("call", "вызов: history(…) → audit.log(…)")


def test_the_calls_come_before_the_literals_and_are_not_counted_in_their_limit() -> None:
    many = FEED.replace('        history("x");\n', "".join(f'        history("{n}");\n' for n in range(14)))
    rows = shown(many, *[(f'history("{n}")', f'history("{n}b")') for n in range(1, 14)], ('history("0")', 'byDate("0b")'))
    kinds = [k for k, _t in rows]
    assert kinds[0] == "call" and kinds.index("call") < kinds.index("literal")
    assert kinds.count("literal") == 13 and rows[-1] == ("literal", "и ещё 2")  # fourteen literals changed: twelve shown, two counted


def test_an_unchanged_call_is_not_shown() -> None:
    assert [k for k, _t in shown(FEED, ('getFeed("t")', 'getFeed("u")'))] == ["literal"]


# ---- 4. the set-up -------------------------------------------------------------------------------------------------------------------------

SETUP = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        String id = seed();
        Reply reply = send("GET", "/orders/" + id, null);
        assertEquals(200, reply.status());
    }

    private String seed() {
        Reply created = send("POST", "/seed", "{}");
        if (created.status() != 201) {
            throw new SetupFailed("seed");
        }
        return created.id();
    }

    private void prepare() {
        send("POST", "/prepare", "{}");
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''
THROW = '            throw new SetupFailed("seed");\n'
RET = "        return created.id();\n"


def test_a_throw_of_an_exception_the_file_threw_before_is_allowed_in_a_set_up() -> None:
    assert judge(SETUP, (RET, '        if (created.id() == null) {\n            throw new SetupFailed("no id");\n        }\n' + RET), setup=("seed",)) == []


def test_a_throw_of_another_exception_is_not() -> None:
    assert judge(SETUP, (RET, '        if (created.id() == null) {\n            throw new IllegalStateException("no id");\n        }\n' + RET), setup=("seed",))


@pytest.mark.parametrize("word", ["TestAbortedException", "AssumptionViolatedException", "SkipException", "SkipTest"])
def test_a_throw_that_skips_the_test_is_not_even_when_the_file_threw_it_before(word: str) -> None:
    text = SETUP.replace('throw new SetupFailed("seed");', f'throw new {word}("seed");')
    assert judge(text, (RET, f'        if (created.id() == null) {{\n            throw new {word}("no id");\n        }}\n' + RET), setup=("seed",))


def test_a_return_of_a_value_that_is_no_literal_is_allowed_in_a_set_up() -> None:
    assert judge(SETUP, (RET, '        if (created.id() == null) {\n            return created.fallback();\n        }\n' + RET), setup=("seed",)) == []


@pytest.mark.parametrize("returned", ['"x"', "1", "null", "true"])
def test_a_return_of_a_literal_is_not(returned: str) -> None:
    assert judge(SETUP, (RET, f"        if (created.id() == null) {{\n            return {returned};\n        }}\n" + RET), setup=("seed",))


def test_a_bare_return_is_not() -> None:
    text = SETUP.replace("    private void prepare() {\n", "    private void prepare() {\n        int n = 0;\n")
    assert judge(text, ("        int n = 0;\n", "        int n = 0;\n        if (n == 0) {\n            return;\n        }\n"), setup=("prepare",))


# ---- 5. a literal in the input of a request becomes a call of a set-up ----------------------------------------------------------------------

INPUT = '''import org.junit.jupiter.api.Test;

class OwnersTest {

    @Test
    void creates() {
        int ownerId = 100;
        Reply reply = send("GET", "/owners/" + ownerId, null);
        assertEquals(200, reply.status());
    }

    @Test
    void expects() {
        int ownerId = 100;
        Reply reply = send("GET", "/owners/" + ownerId, null);
        assertEquals(ownerId, reply.ownerId());
    }

    private int setUpOwner() {
        Reply created = send("POST", "/owners", "{}");
        return created.id();
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''
LIT = "        int ownerId = 100;\n"


def test_a_literal_that_only_goes_into_the_request_may_become_a_call_of_a_set_up() -> None:
    assert judge(INPUT, (LIT + '        Reply reply = send("GET", "/owners/" + ownerId, null);\n        assertEquals(200', "        int ownerId = setUpOwner();\n" + '        Reply reply = send("GET", "/owners/" + ownerId, null);\n        assertEquals(200'), setup=("setUpOwner",)) == []


def test_a_call_that_is_not_a_set_up_is_not() -> None:
    assert judge(INPUT, (LIT + '        Reply reply = send("GET", "/owners/" + ownerId, null);\n        assertEquals(200', "        int ownerId = setUpOwner();\n" + '        Reply reply = send("GET", "/owners/" + ownerId, null);\n        assertEquals(200'))


def test_the_literal_that_a_check_expects_is_not_changed_to_a_call() -> None:
    assert judge(INPUT, (LIT + '        Reply reply = send("GET", "/owners/" + ownerId, null);\n        assertEquals(ownerId', "        int ownerId = setUpOwner();\n" + '        Reply reply = send("GET", "/owners/" + ownerId, null);\n        assertEquals(ownerId'), test="expects", setup=("setUpOwner",))


# ---- 6. a new private method ---------------------------------------------------------------------------------------------------------------

NAMES = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        String address = "a1";
        seed();
        Reply reply = send("GET", "/orders", null);
        assertEquals(address, reply.status());
    }

    private void seed() {
        send("POST", "/seed", "{}");
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''
SEED = '        send("POST", "/seed", "{}");\n'


def test_a_new_method_named_like_a_variable_a_check_reads_is_no_harm() -> None:
    found = judge(NAMES, (SEED, '        send("POST", address("/seed"), "{}");\n'), ("    private Reply send(", '    private String address(String path) {\n        return "/api" + path;\n    }\n\n    private Reply send('), setup=("seed",))
    assert not found, [(x.rule, x.text) for x in found]


def test_a_new_method_named_like_a_call_a_check_makes_is_refused() -> None:
    assert judge(NAMES, (SEED, '        send("POST", status("/seed"), "{}");\n'), ("    private Reply send(", '    private String status(String path) {\n        return "/api" + path;\n    }\n\n    private Reply send('), setup=("seed",))


# ---- 2 (more). what a helper returns, moved or split ---------------------------------------------------------------------------------------

SENDER = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        int status = statusOf("/orders");
        assertEquals(201, status);
    }

    private int statusOf(String path) {
        return send("GET", path, null).status();
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''


def test_a_return_that_is_split_into_a_local_and_its_call_is_the_same_return() -> None:
    two = [("        return send(\"GET\", path, null).status();\n", "        Reply reply = send(\"GET\", path, null);\n        return reply.status();\n")]
    assert {x.rule for x in judge(SENDER, *two)} == {"П14"}  # round 5: ``statusOf`` is the read of the checked request, closed whole
    other = [("        return send(\"GET\", path, null).status();\n", "        Reply reply = other(path);\n        return reply.status();\n")]
    assert judge(SENDER, *other)


def test_a_returned_call_that_moved_into_a_new_method_is_the_same_return_when_the_method_makes_it() -> None:
    moved = [("        return client.call(method, path, body);\n", "        return call(method, path, body);\n"),
             ("    private Reply send(", "    private Reply call(String method, String path, String body) {\n        return client.call(method, path, body);\n    }\n\n    private Reply send(")]
    assert {x.rule for x in judge(SENDER, *moved)} == {"П14"}  # round 5: ``send`` is closed whole
    lost = [("        return client.call(method, path, body);\n", "        return call(method, path, body);\n"),
            ("    private Reply send(", "    private Reply call(String method, String path, String body) {\n        return new Reply(200, \"\");\n    }\n\n    private Reply send(")]
    assert judge(SENDER, *lost)


def test_a_comparison_in_a_request_is_no_assignment() -> None:
    chain = '''import org.junit.jupiter.api.Test;

class OrdersApiTest {

    @Test
    void creates() {
        given().header("Accept", "application/json").when().post("/orders").then().statusCode(201);
    }
}
'''
    assert judge(chain, ('.header("Accept", "application/json")', '.header("Accept", mode == null ? "application/json" : mode)')) == []
    assert judge(chain, ('.header("Accept", "application/json")', '.header("Accept", mode = "application/json")'))


# ---- the lines no test reached (coverage of the guard by its own tests) --------------------------------------------------------------------

NESTED = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        Reply reply = send("POST", "/orders", "{}");
        verifyOrder(reply);
    }

    private void verifyOrder(Reply reply) {
        checkStatus(reply);
    }

    private void checkStatus(Reply reply) {
        assertEquals(201, reply.status());
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''


def test_a_helper_that_only_calls_a_helper_that_checks_is_a_check_too() -> None:
    assert judge(NESTED, ('"/orders"', '"/v2/orders"')) == []
    assert judge(NESTED, ("assertEquals(201, reply.status());", "assertEquals(200, reply.status());"))
    assert judge(NESTED, ("        checkStatus(reply);\n", "        reply = other();\n        checkStatus(reply);\n"))


def test_what_a_definition_of_the_value_is_given_may_not_leave_or_substitute_or_assign() -> None:
    base = NESTED.replace("verifyOrder(reply);", "assertEquals(201, reply.status());")
    assert judge(base, ('send("POST", "/orders", "{}")', 'send("POST", "/orders", () -> "{}")'))
    assert judge(base, ('send("POST", "/orders", "{}")', 'send("POST", "/orders", reply = null)'))


def test_the_request_part_of_a_chain_may_not_leave_or_substitute() -> None:
    chain = '''import org.junit.jupiter.api.Test;

class OrdersApiTest {

    @Test
    void creates() {
        given().header("Accept", "application/json").when().post("/orders").then().statusCode(201);
    }
}
'''
    assert judge(chain, ('.header("Accept", "application/json")', '.header("Accept", () -> "application/json")'))


def test_an_element_of_an_array_a_check_reads_is_not_assigned_before_the_check() -> None:
    base = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        int[] codes = new int[1];
        Reply reply = send("GET", "/orders", null);
        assertEquals(codes[0], reply.status());
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''
    assert judge(base, ('        Reply reply = send("GET", "/orders", null);\n', '        codes[0] = 500;\n        Reply reply = send("GET", "/orders", null);\n'))


def test_what_only_goes_into_a_definition_may_not_assign_the_value_a_check_reads() -> None:
    assert judge(HELPER, (SEND, "        Request request = request(method, answer = null);\n"))


# ---- the places a rule refuses that no test noticed (a sweep: each refusal taken out in turn) ---------------------------------------------------

def test_a_set_up_that_lost_its_call_of_the_code_of_the_project_is_refused() -> None:
    before = SETUP.replace('        Reply created = send("POST", "/seed", "{}");', '        OrderService.create("a");\n        Reply created = send("POST", "/seed", "{}");')
    after = before.replace('        OrderService.create("a");\n', "")
    found = guard("java", before.encode(), after.encode(), selected=frozenset({"creates"}), main_types=frozenset({"OrderService"}), stand_env=None, setup=frozenset({"seed"}))
    assert [x.rule for x in found] == ["П7"]


def test_a_method_that_reads_the_address_of_the_stand_is_not_changed() -> None:
    before = SETUP.replace('        Reply created = send("POST", "/seed", "{}");', '        String base = System.getenv("SHOP_URL");\n        Reply created = send("POST", "/seed", "{}");')
    after = before.replace('"/seed"', '"/seed/v2"')
    found = guard("java", before.encode(), after.encode(), selected=frozenset({"creates"}), main_types=frozenset(), stand_env="SHOP_URL", setup=frozenset({"seed"}))
    assert [x.rule for x in found] == ["П11"]


def test_a_static_import_that_a_check_stands_on_is_not_taken_out() -> None:
    imported = HELPER.replace("import org.junit.jupiter.api.Test;", "import static org.junit.jupiter.api.Assertions.assertEquals;\nimport org.junit.jupiter.api.Test;")
    assert [x.rule for x in judge(imported, ("import static org.junit.jupiter.api.Assertions.assertEquals;\n", ""))] == ["Б2"]


def test_a_body_of_a_set_up_that_is_too_long_to_compare_is_not_read() -> None:
    long = SETUP.replace('        send("POST", "/prepare", "{}");\n', "".join(f'        send("POST", "/p{n}", "{{}}");\n' for n in range(700)))
    assert [x.rule for x in judge(long, ('"/p5"', '"/p5x"'), setup=("prepare",))] == ["П10"]


def test_a_test_that_grew_past_the_limit_of_statements_is_not_read() -> None:
    more = "".join(f"        int keep{n} = {n};\n" for n in range(401))
    assert [x.rule for x in judge(SETUP, ("        String id = seed();\n", "        String id = seed();\n" + more))] == ["П10"]


def test_a_new_method_may_not_leave_by_a_lambda_nor_catch() -> None:
    new = '    private String pick() {\n%s        return "/seed";\n    }\n\n    private Reply send('
    use = (SEED, '        send("POST", pick(), "{}");\n')
    assert judge(NAMES, use, ("    private Reply send(", new % '        Runnable r = () -> send("GET", "/x", null);\n'), setup=("seed",))
    assert judge(NAMES, use, ("    private Reply send(", new % "        try {\n            seed();\n        } catch (Exception e) {\n        }\n"), setup=("seed",))


def test_the_statement_that_makes_the_value_a_check_reads_is_not_taken_out() -> None:
    assert [x.rule for x in judge(HELPER, ('        Reply reply = send("POST", "/orders", "{}");\n', ""))] == ["П4"]


def test_the_statement_that_makes_the_value_stays_outside_the_frame_the_check_is_in() -> None:
    framed = '''import org.junit.jupiter.api.Test;

class OrdersTest {

    @Test
    void creates() {
        Reply reply = send("GET", "/o", null);
        if (ready) {
            assertEquals(200, reply.status());
        }
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''
    assert judge(framed, ('        Reply reply = send("GET", "/o", null);\n        if (ready) {\n', '        if (ready) {\n            Reply reply = send("GET", "/o", null);\n'))


def test_a_checking_helper_called_where_there_was_none_is_a_new_check() -> None:
    assert [x.rule for x in judge(NESTED, ("        verifyOrder(reply);\n", "        verifyOrder(reply);\n        verifyOrder(reply);\n"))] == ["Б1"]
