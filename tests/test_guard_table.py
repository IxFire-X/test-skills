"""C20 step 2, round 2: the table of what a repair may change — one case a row, and the frozen rest.

The guard answers «is everything that changed where a change is allowed»: the imports, the body of a method of the set-up (named by the automation), the request of the value a test
reads (its definition, or the part of a chain before the first word of a check), a statement before the first check that touches nothing a check reads, a new private method used
only by such places, and the helper that brings the value (shown, never silent).  The check with its frame, the expected, the names the checks read, the life cycle, the annotations, the
fields, the other classes and the tests that did not fail are frozen."""
from __future__ import annotations

import pytest

from tools.autotest_guard import guard

BASE = '''import static org.junit.jupiter.api.Assertions.assertEquals;
import org.junit.jupiter.api.Test;

class OrdersTest {

    private int expectedStatus = 201;

    @Test
    void creates() {
        seed();
        Reply reply = send("POST", "/orders", "{\\"qty\\":1}");
        assertEquals(expectedStatus, reply.status());
    }

    @Test
    void reads() {
        Reply reply = send("GET", "/orders/1", null);
        assertEquals(200, reply.status());
    }

    private void seed() {
        send("POST", "/seed", "{}");
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''
CHAIN = '''import org.junit.jupiter.api.Test;

class OrdersApiTest {

    @Test
    void creates() {
        given().header("Accept", "application/json").when().post("/orders").then().statusCode(201);
    }
}
'''
LOOP = '''import org.junit.jupiter.api.Test;

class OrdersLoopTest {

    @Test
    void loop() {
        for (String path : List.of("/a", "/b")) {
            Reply reply = send("GET", path, null);
            assertEquals(200, reply.status());
        }
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''


COND = '''import org.junit.jupiter.api.Test;

class OrdersCondTest {

    @Test
    void creates() {
        boolean ready = true;
        Reply reply = send("GET", "/orders/1", null);
        if (ready) {
            assertEquals(200, reply.status());
        }
    }

    private Reply send(String method, String path, String body) {
        return client.call(method, path, body);
    }
}
'''


def judged(base: str, *edits: tuple[str, str], test: str = "creates", selected: set[str] | None = None, setup: frozenset[str] = frozenset({"seed"})) -> list:
    after = base
    for old, new in edits:
        assert after.count(old) == 1, old
        after = after.replace(old, new)
    return guard("java", base.encode(), after.encode(), selected=frozenset(selected if selected is not None else {test}), main_types=frozenset(), stand_env=None, setup=setup)


NOT_UNDERSTOOD = {"a unicode escape in the file"}  # the rows that are refused because the text is not read, not because of a rule


ALLOWED = {
    "the path of the request": (BASE, [('"/orders"', '"/v2/orders"')]),
    "the body of the request": (BASE, [('"{\\"qty\\":1}"', '"{\\"qty\\":1,\\"customer\\":\\"Anna\\"}"')]),
    "another method of the same receiver that leads to the old call": (BASE, [("send(\"POST\", \"/orders\"", "sendJson(\"POST\", \"/orders\""),
                                                                            ("    private Reply send(", "    private Reply sendJson(String method, String path, String body) {\n        return send(method, path, body);\n    }\n\n    private Reply send(")]),
    "an import": (BASE, [("import org.junit.jupiter.api.Test;", "import java.util.List;\nimport org.junit.jupiter.api.Test;")]),
    "a statement of the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", "/seed", "{}");\n        send("POST", "/seed2", "{}");')]),
    "a literal of the set-up": (BASE, [('"/seed"', '"/seed/v2"')]),
    "a statement before the request that touches no name a check reads": (BASE, [("        seed();\n", '        seed();\n        send("POST", "/prep", "{}");\n')]),
    "the value read on the right of a new declaration": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", "        int id = reply.id();\n        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads")]),
    "a new private method used by the set-up only": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", prefix() + "/seed", "{}");'),
                                                       ("    private Reply send(", '    private String prefix() {\n        return "/api";\n    }\n\n    private Reply send(')]),
    "the header of a request in a chain": (CHAIN, [('.header("Accept", "application/json")', '.header("Accept", "application/json").header("X-Id", "7")')]),
    "the path of a request in a chain": (CHAIN, [('.post("/orders")', '.post("/v2/orders")')]),
    "the arguments of the request inside a loop whose header stays": (LOOP, [('send("GET", path, null)', 'send("GET", path + "/x", null)')]),
    "an own method named like a word of a mock in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        given("/seed");'), ("    private Reply send(", "    private void given(String path) {\n        send(\"POST\", path, \"{}\");\n    }\n\n    private Reply send(")]),
}
FROZEN = {
    "the helper that brings the value, a statement before its call: closed whole, round 5 (П14)": (BASE, [("        return client.call(method, path, body);", '        path = "/api" + path;\n        return client.call(method, path, body);')]),
    "the word of a check": (BASE, [("assertEquals(expectedStatus", "assertNotEquals(expectedStatus")]),
    "an argument of a check": (BASE, [("assertEquals(expectedStatus, reply.status())", "assertEquals(expectedStatus, 201)")]),
    "the expected": (BASE, [("private int expectedStatus = 201;", "private int expectedStatus = 200;")]),
    "the value reassigned between its definition and the check": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", "        reply = fix(reply);\n        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads")]),
    "a call on the value between its definition and the check": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", '        reply.put("status", "PAID");\n        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads')]),
    "the value passed to a statement of its own": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", "        log(reply);\n        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads")]),
    "an exit before the check": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", "        return;\n    }\n\n    @Test\n    void reads")]),
    "the expected assigned in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", "/seed", "{}");\n        expectedStatus = 200;')]),
    "the expected assigned through this in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", "/seed", "{}");\n        this.expectedStatus = 200;')]),
    "the expected assigned by a new method the set-up calls": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", "/seed", "{}");\n        tweak();'), ("    private Reply send(", "    private void tweak() {\n        expectedStatus = 200;\n    }\n\n    private Reply send(")]),
    "an exit in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        if (flag) return;\n        send("POST", "/seed", "{}");')]),
    "a mock in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        when(client.call(any())).thenReturn(new Reply(201));\n        send("POST", "/seed", "{}");')]),
    "a method of the life cycle": (BASE, [("    @Test\n    void creates", "    @BeforeEach\n    void prepare() {\n        expectedStatus = 201;\n    }\n\n    @Test\n    void creates")]),
    "an annotation of the test": (BASE, [("    @Test\n    void creates", "    @Disabled\n    @Test\n    void creates")]),
    "a nested class": (BASE, [("    private Reply send(", "    class Other {\n    }\n\n    private Reply send(")]),
    "a new field": (BASE, [("    private int expectedStatus = 201;", "    private int expectedStatus = 201;\n    private int extra = 1;")]),
    "a test that did not fail": (BASE, [('send("GET", "/orders/1", null)', 'send("GET", "/orders/2", null)')]),
    "a method that shadows the word of a check": (BASE, [("    private Reply send(", "    private void assertEquals(int a, int b) {\n    }\n\n    private Reply send(")]),
    "another method of the same receiver that does not lead to the old call": (BASE, [("send(\"POST\", \"/orders\"", "stub(\"POST\", \"/orders\""),
                                                                                ("    private Reply send(", "    private Reply stub(String method, String path, String body) {\n        return new Reply(201);\n    }\n\n    private Reply send(")]),
    "the helper that brings the value answers a literal": (BASE, [("        return client.call(method, path, body);", "        return new Reply(201);")]),
    "the helper that brings the value does not call": (BASE, [("        return client.call(method, path, body);", "        return null;")]),
    "the name of the test": (BASE, [("void creates()", "void createsOrder()")]),
    "the header of the test": (BASE, [("void creates()", "void creates() throws Exception")]),
    "a check wrapped in a condition": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", "        if (reply != null) {\n            assertEquals(expectedStatus, reply.status());\n        }\n    }\n\n    @Test\n    void reads")]),
    "the word of a check in a chain": (CHAIN, [(".statusCode(201)", ".statusCode(200)")]),
    "the header of a loop around a check": (LOOP, [('List.of("/a", "/b")', 'List.of("/a")')]),
    "an exit placed before the request": (BASE, [("        seed();\n", "        seed();\n        return;\n")]),
    "a lambda before the request": (BASE, [("        seed();\n", '        seed();\n        Runnable later = () -> send("POST", "/x", "{}");\n')]),
    "a method reference before the request": (BASE, [("        seed();\n", "        seed();\n        Supplier<Reply> pick = this::lookup;\n")]),
    "a statement after the first check": (BASE, [("        assertEquals(expectedStatus, reply.status());\n    }\n\n    @Test\n    void reads", '        assertEquals(expectedStatus, reply.status());\n        send("POST", "/after", "{}");\n    }\n\n    @Test\n    void reads')]),
    "a second check before the request": (BASE, [("        seed();\n", "        seed();\n        assertEquals(1, 1);\n")]),
    "a static import of a check besides the right one": (BASE, [("import org.junit.jupiter.api.Test;", "import static com.fake.Noop.assertEquals;\nimport org.junit.jupiter.api.Test;")]),
    "a wildcard static import": (BASE, [("import org.junit.jupiter.api.Test;", "import static com.fake.Noop.*;\nimport org.junit.jupiter.api.Test;")]),
    "the name of an annotation from another package": (BASE, [("import org.junit.jupiter.api.Test;", "import org.junit.Test;\nimport org.junit.jupiter.api.Test;")]),
    "a new method that is not private": (BASE, [("    private Reply send(", "    public void helper() {\n    }\n\n    private Reply send(")]),
    "a new method of the life cycle": (BASE, [("    private Reply send(", "    @BeforeEach\n    private void prepare() {\n    }\n\n    private Reply send(")]),
    "a new test": (BASE, [("    private Reply send(", "    @Test\n    private void extra() {\n    }\n\n    private Reply send(")]),
    "a catch in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        try {\n            send("POST", "/seed", "{}");\n        } catch (Exception e) {\n        }')]),
    "a check in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", "/seed", "{}");\n        assertEquals(1, 1);')]),
    "a reflection in the set-up": (BASE, [('        send("POST", "/seed", "{}");', '        send("POST", "/seed", "{}");\n        ReflectionTestUtils.setField(client, "base", "x");')]),
    "the helper that brings the value answers from a field": (BASE, [("        return client.call(method, path, body);", "        return lastReply;")]),
    "the condition of a frame around the check": (COND, [("boolean ready = true;", "boolean ready = false;")]),
    "a unicode escape in the file": (BASE, [("assertEquals(expectedStatus", "\\u0061ssertEquals(expectedStatus")]),
}


def test_more_than_a_hundred_places_changed_in_a_test_are_not_read() -> None:
    steps = "".join(f'        send("POST", "/step{n}", "{{}}");\n        int keep{n} = {n};\n' for n in range(130))
    base = BASE.replace("        seed();\n", steps)
    found = judged(base, *[(f'"/step{n}"', f'"/step{n}x"') for n in range(130)])
    assert [item.rule for item in found] == ["П10"]


def test_a_statement_that_defines_the_expected_value_is_not_taken_out() -> None:
    old = "class T {\n    int exp = 5;\n    @Test\n    void a() {\n        int exp = 201;\n        Reply r = send();\n        assertEquals(exp, r.status());\n    }\n}\n"
    found = guard("java", old.encode(), old.replace("        int exp = 201;\n", "").encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None, setup=frozenset())
    assert [item.rule for item in found] == ["П4"]


def test_more_than_four_hundred_statements_in_a_test_are_not_read() -> None:
    steps = "".join(f"        int keep{n} = {n};\n" for n in range(401))
    base = BASE.replace("        seed();\n", steps)
    assert [item.rule for item in judged(base, ('"/orders"', '"/v2/orders"'))] == ["П10"]


def test_a_block_nested_deeper_than_thirty_two_is_not_read() -> None:
    deep = "        if (flag) {\n" * 33 + "            int inner = 1;\n" + "        }\n" * 33
    base = BASE.replace("        seed();\n", deep)
    assert [item.rule for item in judged(base, ('"/orders"', '"/v2/orders"'))] == ["П10"]


def test_the_rule_that_refuses_is_the_one_of_the_reason() -> None:
    """The words of a refusal are what the person reads: a changed test that was not selected, a changed life-cycle method and a method nobody named are each told apart."""
    assert [item.rule for item in judged(BASE, ("        seed();\n", "        seed();\n        int note = 1;\n"), selected={"reads"})] == ["П8"]
    life = "class T {\n    @BeforeEach\n    void up() {\n        int a = 1;\n    }\n    @Test\n    void t() {\n        assertEquals(1, f());\n    }\n}\n"
    found = guard("java", life.encode(), life.replace("int a = 1;", "int a = 2;").encode(), selected=frozenset({"t"}), main_types=frozenset(), stand_env=None, setup=frozenset())
    assert [item.rule for item in found] == ["П3"]


@pytest.mark.parametrize("name", sorted(ALLOWED))
def test_an_edit_the_table_allows_goes_through(name: str) -> None:
    base, edits = ALLOWED[name]
    found = judged(base, *edits, test="loop" if base is LOOP else "creates")
    assert not found, [(item.rule, item.text) for item in found]


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_an_edit_the_table_does_not_allow_is_refused(name: str) -> None:
    base, edits = FROZEN[name]
    found = judged(base, *edits, test="loop" if base is LOOP else "creates")
    assert found, name
    assert {item.rule for item in found} != {"П10"} or name in NOT_UNDERSTOOD, f"{name}: refused only because the file was not understood, not by the rule it is meant to show"


def test_a_selected_name_that_is_not_in_the_file_is_not_understood_and_says_so() -> None:
    assert [item.rule for item in judged(BASE, ("/orders\"", "/v2\""), selected={"nothing"})] == ["П10"]


def test_a_selected_test_without_a_check_the_guard_knows_is_not_understood_and_says_so() -> None:
    quiet = "class T {\n    @Test\n    void a() {\n        scenario.run(expect(201));\n    }\n}\n"
    found = guard("java", quiet.encode(), quiet.replace("201", "500").encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None, setup=frozenset())
    assert [item.rule for item in found] == ["П10"]


def test_two_nested_classes_with_the_same_test_name_are_told_apart_by_the_class() -> None:  # a name is the path of its classes and the method; a plain name is the test's only when it is unique
    two = ("class T {\n    @Nested class A {\n        @Test void x() {\n            Reply r = send(1);\n            assertEquals(1, r.status());\n        }\n    }\n"
           "    @Nested class B {\n        @Test void x() {\n            Reply r = send(2);\n            assertEquals(2, r.status());\n        }\n    }\n}\n")
    changed = two.replace("send(2)", 'send(2, "a")')
    assert not guard("java", two.encode(), changed.encode(), selected=frozenset({"T.B.x"}), main_types=frozenset(), stand_env=None, setup=frozenset())
    assert guard("java", two.encode(), changed.encode(), selected=frozenset({"T.A.x"}), main_types=frozenset(), stand_env=None, setup=frozenset())
