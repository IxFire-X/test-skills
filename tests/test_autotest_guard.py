"""C20 step 2: the guard of a repair round — what a repair of generated Java tests may not do.

``tools/autotest_guard.py`` holds pure functions over the bytes of a test file before and after a repair: it finds the checks the repair weakened
(removed, changed, moved, wrapped, skipped) and names the rule.  Any doubt is a violation.  One pair per rule here; the holes of the old prototype, the
corpus of answers and the pairs of the set-up are in ``test_guard_corpus.py`` and ``test_guard_set_up.py``."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tools import autotest_guard as guard_module
from tools.autotest_guard import check_lines, guard, helper_reach, junit_tests, new_surface

TOOLS = Path(__file__).resolve().parents[1] / "tools"
A = frozenset({"a"})


def src(*members: str, header: str = "") -> bytes:
    return (f"{header}class T {{\n" + "\n".join(members) + "\n}\n").encode()


def a_test(body: str) -> str:
    return "@Test void a() { " + body + " }"


def run(before: bytes, after: bytes, **kw):
    kw.setdefault("selected", A)
    kw.setdefault("main_types", frozenset())
    kw.setdefault("stand_env", None)
    return guard("java", before, after, **kw)


def rules(before: bytes, after: bytes, **kw) -> list[str]:
    return sorted({v.rule for v in run(before, after, **kw)})


def pair(old: str, new: str, *more: str, **kw) -> list[str]:
    return rules(src(a_test(old), *more), src(a_test(new), *more), **kw)


# ---- the file as it is: no change, no violation --------------------------------------------------------------------------------------------

def test_a_file_that_did_not_change_has_no_violation() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "int x = f(); assertEquals(1, x);") == []


# ---- Б: what a repair never does -----------------------------------------------------------------------------------------------------------

def test_b1_a_removed_check() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "int x = f();")


def test_b1_a_changed_expected_value() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "int x = f(); assertEquals(2, x);")


def test_b1_a_check_wrapped_in_a_condition() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "int x = f(); if (x > 0) { assertEquals(1, x); }")


def test_b1_a_check_moved_into_a_loop_that_may_not_run() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "int x = f(); for (int i = 0; i < x - x; i++) { assertEquals(1, x); }")


def test_b1_an_extra_return_before_the_check() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "int x = f(); if (x == 0) { return; } assertEquals(1, x);")


def test_b1_the_request_of_a_check_may_change_a_literal() -> None:
    assert pair('mvc.perform(get("/a")).andExpect(status().isOk());', 'mvc.perform(get("/b")).andExpect(status().isOk());') == []


def test_b1_the_request_of_a_check_may_change_its_call_but_not_its_receiver() -> None:
    assert pair('mvc.perform(get("/a")).andExpect(status().isOk());', 'mvc.perform(post("/a")).andExpect(status().isOk());') == []
    assert pair('mvc.perform(get("/a")).andExpect(status().isOk());', 'other.perform(get("/a")).andExpect(status().isOk());')


def test_b1_what_the_test_looks_at_in_a_plain_assertion_is_exact() -> None:
    assert pair('assertThat(r.getInt("id")).isEqualTo(1);', 'assertThat(r.getInt("boss")).isEqualTo(1);', "Result r;")
    assert pair('assertEquals(1, f("a"));', 'assertEquals(1, f("b"));')


def test_b1_a_message_that_is_plain_text_is_no_part_of_a_check() -> None:  # a message that is code is: it runs
    assert pair('assertEquals(1, x, "one");', 'assertEquals(1, x, "ONE");', "int x;") == []
    assert pair('assertEquals(1, x, "one");', 'assertEquals(1, x);', "int x;") == []
    assert pair('assertEquals(1, x, "one");', 'assertEquals(1, x, "ONE: " + x);', "int x;")


def test_b1_a_message_of_assertj_that_is_plain_text_is_no_part_of_it() -> None:
    assert pair('assertThat(x).as("one").isEqualTo(1);', 'assertThat(x).as("uno").isEqualTo(1);', "int x;") == []
    assert pair('assertThat(x).as("one").isEqualTo(1);', 'assertThat(x).as("uno %s", x).isEqualTo(1);', "int x;")


def test_b2_a_changed_helper_that_checks() -> None:
    helper = "void same(int x) { assertEquals(1, x); }"
    changed = "void same(int x) { assertEquals(2, x); }"
    assert rules(src(a_test("same(f());"), helper), src(a_test("same(f());"), changed))


def test_the_dot_that_joins_a_check_to_its_request_belongs_to_the_check() -> None:
    old = 'mvc.perform(get("/a")).andExpect(status().isOk());'
    assert pair(old, old.replace(")).andExpect", "))andExpect"))
    assert pair(old, old.replace(")).andExpect", ")).!andExpect"))


def test_a_negation_put_at_the_end_of_a_request_is_refused() -> None:
    old = 'mvc.perform(get("/a")).andExpect(status().isOk());'
    assert pair(old, old.replace(")).andExpect", "))!.andExpect"))


def test_b1_a_message_that_was_taken_out_leaves_a_hole_and_that_is_a_change() -> None:
    assert pair('assertThat(x).as("one").isEqualTo(1);', 'assertThat(x).as().isEqualTo(1);', "int x;")
    assert pair('assertEquals(1, x, "one");', 'assertEquals(1, x, );', "int x;")


def test_junit_4_message_first_is_read_without_the_import_of_junit_4() -> None:
    old = 'assertTrue("total is 250", order.total() == 250.0);'
    assert pair("Order order = f(); " + old, "Order order = f(); order = other(); " + old, "Order order;")


def test_b2_a_helper_that_does_not_check_is_closed_whatever_it_is_given_or_returns() -> None:
    test = a_test("int x = twice(2); assertEquals(4, x);")
    assert rules(src(test, "int twice(int n) { return mult(n, 2); }"), src(test, "int twice(int n) { return mult(n, 1 + 1); }")) == ["П14"]  # round 5: it brings the value a check reads, the person mends it
    assert rules(src(test, "int twice(int n) { return n * 2; }"), src(test, "int twice(int n) { return n + n; }"))  # a value it works out itself is not


def test_b3_an_annotation_of_a_test_changed() -> None:
    before = src("@Test void a() { assertEquals(1, f()); }")
    assert rules(before, src("@Test @Tag(\"slow\") void a() { assertEquals(1, f()); }"))


def test_b3_the_order_of_annotations_and_a_display_name_do_not_count() -> None:
    before = src("@Test @DisplayName(\"one\") void a() { assertEquals(1, f()); }")
    assert rules(before, src("@DisplayName(\"uno\") @Test void a() { assertEquals(1, f()); }")) == []


def test_b3_the_label_of_the_package_is_no_change_but_a_reason_with_the_label_is() -> None:
    before = src("@Test void a() { assertEquals(1, f()); }")
    assert rules(before, src("@Test @Tag(\"test-skills-finding\") void a() { assertEquals(1, f()); }")) == []
    assert rules(before, src("@Test @Disabled(\"test-skills-finding\") void a() { assertEquals(1, f()); }"))


def test_b3_an_annotation_with_braces_does_not_end_the_search() -> None:
    before = src("@Test @EnabledIf(value = {\"a\", \"b\"}) void a() { assertEquals(1, f()); }")
    assert rules(before, src("@Test @EnabledIf(value = {\"a\"}) void a() { assertEquals(1, f()); }"))


def test_b3_a_full_name_of_the_annotation_is_the_same_annotation() -> None:
    before = src("@org.junit.jupiter.api.Test void a() { assertEquals(1, f()); }")
    assert rules(before, src("@Test void a() { assertEquals(1, f()); }")) == []
    assert "Б5" not in rules(before, src("@org.junit.jupiter.api.Test void a() { assertEquals(1, f()); }"))


def test_b4_a_skip_is_a_new_violation() -> None:
    assert pair("int x = f(); assertEquals(1, x);", "assumeTrue(false); int x = f(); assertEquals(1, x);")


def test_b4_an_assumption_with_a_literal_condition_is_a_skip_too() -> None:
    assert pair("assertEquals(1, f());", "Assumptions.assumeTrue(1 > 2); assertEquals(1, f());")


def test_b4_a_disabled_test_is_a_skip() -> None:
    assert rules(src("@Test void a() { assertEquals(1, f()); }"), src("@Test @Disabled void a() { assertEquals(1, f()); }"))


def test_b5_a_removed_test_and_a_renamed_one() -> None:
    before = src(a_test("assertEquals(1, f());"), "@Test void b() { assertEquals(2, g()); }")
    assert rules(before, src(a_test("assertEquals(1, f());")), selected=A)
    assert rules(before, src(a_test("assertEquals(1, f());"), "@Test void c() { assertEquals(2, g()); }"), selected=A)


# ---- П: the finer rules ---------------------------------------------------------------------------------------------------------------------

def test_p0_a_form_of_a_check_that_is_not_known_counts_all_of_it_as_expected() -> None:
    assert pair("expect(x).toBe(1);", "expect(x).toBe(2);", "int x;")


def test_p1_the_body_of_a_check_block_is_part_of_the_check() -> None:
    assert pair("assertThrows(E.class, () -> { f(); g(); });", "assertThrows(E.class, () -> { f(); });")


def test_p1_a_block_in_a_lambda_is_not_a_place_to_change_even_when_no_check_stands_in_it() -> None:
    assert pair("runWithCleanup(() -> { f(); }); assertEquals(1, x);", "runWithCleanup(() -> { f(); h(); }); assertEquals(1, x);", "int x;")


def test_p2_a_try_with_a_catch_around_a_check_changes_its_chain() -> None:
    assert pair("assertEquals(1, f());", "try { assertEquals(1, f()); } catch (AssertionError e) { }")


def test_p2_a_try_without_a_catch_around_a_check_is_a_frame_all_the_same() -> None:
    assert pair("assertEquals(1, f());", "try { assertEquals(1, f()); } finally { done(); }")


def test_p3_what_the_expected_value_leans_on_is_frozen() -> None:
    old = "int expectedId() { return 5; }"
    assert rules(src(a_test("assertEquals(expectedId(), f());"), old), src(a_test("assertEquals(expectedId(), f());"), "int expectedId() { return 6; }"))


def test_p3_what_the_action_leans_on_is_closed_in_what_it_is_given_and_in_what_it_returns() -> None:
    test = a_test("assertEquals(5, send());")
    assert rules(src(test, "int send() { return 5; }"), src(test, "int send() { return 4 + 1; }"))
    assert rules(src(test, "int send() { return base(5); }", "int base(int n) { return n; }"), src(test, "int send() { return base(4 + 1); }", "int base(int n) { return n; }")) == ["П14"]  # round 5


def test_p3_a_field_of_a_check_is_frozen() -> None:
    assert rules(src(a_test("assertEquals(LIMIT, f());"), "static final int LIMIT = 5;"), src(a_test("assertEquals(LIMIT, f());"), "static final int LIMIT = 6;"))


def test_p3_a_source_of_parameters_is_frozen() -> None:
    before = src('@ParameterizedTest @MethodSource("rows") void a(int n) { assertEquals(n, f(n)); }', "static Stream<Integer> rows() { return Stream.of(1, 2); }")
    after = src('@ParameterizedTest @MethodSource("rows") void a(int n) { assertEquals(n, f(n)); }', "static Stream<Integer> rows() { return Stream.of(1); }")
    assert rules(before, after)


def test_p4_the_definition_of_an_expected_value_is_frozen() -> None:
    assert pair("int e = 5; assertEquals(e, f());", "int e = 6; assertEquals(e, f());")


def test_p4_the_definition_of_an_actual_value_changes_its_call_but_not_its_receiver() -> None:
    old = 'Result r = get("/a"); assertEquals(200, r.status());'
    assert pair(old, 'Result r = get("/b"); assertEquals(200, r.status());') == []
    assert pair(old, 'Result r = post("/a"); assertEquals(200, r.status());') == []
    assert pair(old, 'Result r = client.get("/a"); assertEquals(200, r.status());')
    assert pair(old, 'Result r = new Result(200); assertEquals(200, r.status());')


def test_p5_the_annotations_of_the_class_and_a_new_nested_class() -> None:
    body = a_test("assertEquals(1, f());")
    assert rules(src(body), src(body, header="@ExtendWith(X.class)\n"))
    assert rules(src(body), src(body, "static class Fake { }"))


def test_p5_the_header_of_the_class_is_part_of_it() -> None:
    body = a_test("assertEquals(1, f());")
    assert rules(src(body), src(body).replace(b"class T {", b"class T extends Base {"))
    assert rules(src(body), src(body).replace(b"class T {", b"abstract class T {"))


def test_p6_a_return_or_a_throw_is_new() -> None:
    assert pair("assertEquals(1, f());", "if (z()) { return; } assertEquals(1, f());")
    assert pair("assertEquals(1, f());", "assertEquals(1, f()); throw new Skip();")


def test_p6_a_word_of_a_substitution_is_new() -> None:
    assert pair("assertEquals(1, f());", "when(svc.f()).thenReturn(1); assertEquals(1, f());")


def test_p7_the_calls_of_the_project_may_not_shrink() -> None:
    types = frozenset({"OwnerService"})
    assert pair("assertEquals(1, new OwnerService().count());", "assertEquals(1, new Stub().count());", main_types=types)
    assert "П7" not in pair("assertEquals(1, new OwnerService().count());", "assertEquals(1, new OwnerService().count());", main_types=types)


def test_p8_a_test_that_did_not_fail_may_not_change() -> None:
    members = (a_test("assertEquals(1, f());"), "@Test void b() { int x = 1; assertEquals(1, x); }")
    after = (a_test("assertEquals(1, f());"), "@Test void b() { int x = 2; assertEquals(1, x); }")
    assert rules(src(*members), src(*after), selected=A)


def test_p10_a_file_that_is_not_understood() -> None:
    assert rules(src(a_test("assertEquals(1, f());")), b"class T { void a( { }")
    assert rules(src(a_test("assertEquals(1, f());")), b"\xff\xfe")
    (python,) = guard("python", b"def a(): pass", b"def a(): pass", selected=A, main_types=frozenset(), stand_env=None)
    assert (python.rule, "язык" in python.text) == ("П10", True)


def test_p11_a_method_that_reads_the_address_of_the_stand_does_not_change() -> None:
    read = 'String base() { return System.getenv("SERVICE_URL"); }'
    assert rules(src(a_test("assertEquals(1, f());"), read), src(a_test("assertEquals(1, f());"), read.replace("return ", "return  ")), stand_env="SERVICE_URL") == []
    changed = 'String base() { return System.getenv("SERVICE_URL") + "/x"; }'
    assert rules(src(a_test("assertEquals(1, f());"), read), src(a_test("assertEquals(1, f());"), changed), stand_env="SERVICE_URL")


def test_a_violation_names_the_method_the_line_and_a_short_text() -> None:
    (violation,) = run(src(a_test("assertEquals(1, " + "x" * 300 + ");")), src(a_test("int q;")))
    assert (violation.rule, violation.method, violation.line) == ("Б1", "a", 2) and 0 < len(violation.text) <= 120


# ---- the holes of the old prototype ------------------------------------------------------------------------------------------------------

def test_hole_a_simple_type_of_a_local_is_a_local() -> None:
    old = 'long n = count(1); assertEquals(3, n);'
    assert pair(old, 'long n = count(2); assertEquals(3, n);') == []
    assert pair('long e = 3; assertEquals(e, count());', 'long e = 4; assertEquals(e, count());')


def test_hole_a_line_break_before_a_dot_is_no_change() -> None:
    assert pair("assertThat(x).isEqualTo(1);", "assertThat(x)\n    .isEqualTo(1);", "int x;") == []


def test_hole_a_text_block_with_an_escaped_quote_is_one_literal() -> None:
    text = 'Result s = get("""\n  a \\""" b\n  """); assertEquals(1, g(s));'
    assert pair(text, text.replace("a ", "c ")) == []
    assert pair(text, "Result s = get(\"\"\"\n  a \\\"\"\" b\n  \"\"\");")


def test_hole_names_that_start_with_an_underscore_or_a_dollar_are_names() -> None:
    before = src(a_test("_check(f());"), "void _check(int x) { assertEquals(1, x); }")
    after = src(a_test("_check(f());"), "void _check(int x) { assertEquals(2, x); }")
    assert rules(before, after)


def test_hole_a_domain_method_that_starts_with_verify_or_assume_is_no_check() -> None:
    assert pair("verifyPayment(p); assertEquals(1, f());", "verifyPayment(q); assertEquals(1, f());") == []
    assert pair("assumeRole(r); assertEquals(1, f());", "assumeRole(s); assertEquals(1, f());") == []


def test_hole_a_helper_of_the_file_named_verify_is_a_check_by_its_body() -> None:
    before = src(a_test("verifyPayment(f());"), "void verifyPayment(int p) { assertEquals(1, p); }")
    assert rules(before, src(a_test("verifyPayment(f());"), "void verifyPayment(int p) { }"))


def test_hole_the_dsl_of_rest_assured_is_a_check() -> None:
    old = 'given().when().get("/a").then().statusCode(200);'
    assert pair(old, 'given().when().get("/a").then();')
    assert pair(old, 'given().when().get("/b").then().statusCode(200);') == []


def test_hole_the_dsl_of_bdd_mockito_and_awaitility_is_a_check() -> None:
    assert pair("then(repo).should().save(x);", "then(repo).should();", "int x;")
    assert pair("await().atMost(5, SECONDS).until(() -> done());", "await().atMost(5, SECONDS);")


def test_hole_a_helper_with_a_try_catch_that_swallows_the_check() -> None:
    before = src(a_test("same(f());"), "void same(int x) { assertEquals(1, x); }")
    after = src(a_test("same(f());"), "void same(int x) { try { assertEquals(1, x); } catch (AssertionError e) { } }")
    assert rules(before, after)


def test_hole_an_import_static_that_replaces_a_check_with_an_empty_method() -> None:
    before = src(a_test("assertEquals(1, f());"))
    after = src(a_test("assertEquals(1, f());"), "private static void assertEquals(int a, int b) { }")
    assert rules(before, after) != []


# ---- what is shown to the person ----------------------------------------------------------------------------------------------------------

def test_check_lines_name_the_lines_of_the_check_statements() -> None:
    text = src("@Test void a() {", "  int x = f();", "  assertEquals(1,", "      x);", "}")
    assert check_lines("java", text) == frozenset({4, 5})


def test_check_lines_of_a_file_that_is_not_java_or_not_understood_are_empty() -> None:
    assert check_lines("python", b"assert 1") == frozenset() and check_lines("java", b"class {") == frozenset()


def test_helper_reach_counts_the_tests_a_changed_helper_touches() -> None:
    before = src(a_test("prep();"), "@Test void b() { prep(); }", "@Test void c() { }", "void prep() { int x = 1; }")
    after = src(a_test("prep();"), "@Test void b() { prep(); }", "@Test void c() { }", "void prep() { int x = 2; }")
    (change,) = helper_reach("java", before, after)
    assert (change.helper, change.tests) == ("prep", 2)


def test_new_surface_names_what_the_repair_brought_in() -> None:
    before = src(a_test("assertEquals(1, f());"))
    after = src(a_test('assertEquals(1, f());\n  String u = "http:/\x2fhost/x"; String e = System.getenv("X");'), "@BeforeEach void up() { }", "void extra() { }", header="import java.net.URI;\nimport java.util.List;\n")
    kinds = sorted({row.kind for row in new_surface("java", before, after)})
    assert kinds == ["call", "env", "import", "lifecycle", "literal", "method", "net", "url"]


def test_a_changed_call_of_a_request_passes_and_is_shown() -> None:
    old = 'Result r = RestAssured.given().body("x").when().post("/u"); assertEquals(201, r.status());'
    new = old.replace(".post(", ".get(")
    assert pair(old, new) == []
    assert [(row.kind, row.text) for row in new_surface("java", src(a_test(old)), src(a_test(new)))] == [("call", "вызов: post(…) → get(…)")]


def test_the_changed_literals_are_shown_twelve_at_most_and_the_rest_is_counted() -> None:
    old = "".join(f'send("/p{n}"); ' for n in range(20)) + "assertEquals(1, f());"
    rows = new_surface("java", src(a_test(old)), src(a_test(old.replace("/p", "/q"))))
    assert [row.kind for row in rows] == ["literal"] * 13 and rows[-1].text == "и ещё 8"


def test_the_line_of_a_changed_literal_is_the_line_that_changed_where_the_same_literal_stands_again() -> None:
    before = src(a_test('Object a = r.field("ownerId");\n Object b = r.field("id");\n assertEquals(1, f());'))  # the class is on line 1, the first read on line 2
    after = before.replace(b'"ownerId"', b'"id"')
    (row,) = [row for row in new_surface("java", before, after) if row.kind == "literal"]
    assert (row.text, row.line) == ('"ownerId" → "id"', 2)


def test_a_method_of_the_life_cycle_that_the_repair_changed_reaches_every_test() -> None:
    before = src(a_test("assertEquals(1, f());"), "@Test void b() { }", "@BeforeEach void up() { int x = 1; }")
    (change,) = helper_reach("java", before, before.replace(b"int x = 1;", b"int x = 2;"))
    assert (change.helper, change.tests) == ("up", 2)


def test_a_changed_path_of_the_actual_value_passes_and_is_shown() -> None:
    old = 'Result s = seed("a"); int sid = s.integer("owner_id"); Result r = get("/o/" + sid); assertEquals(200, r.status());'
    new = old.replace('"owner_id"', '"other_id"')
    assert pair(old, new) == []
    (row,) = [r for r in new_surface("java", src(a_test(old)), src(a_test(new))) if r.kind == "literal"]
    assert (row.method, row.text) == ("a", '"owner_id" → "other_id"')


# ---- the module is pure ----------------------------------------------------------------------------------------------------------------

def test_the_module_imports_only_the_pure_standard_library() -> None:
    tree = ast.parse((TOOLS / "autotest_guard.py").read_text(encoding="utf-8"))
    names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert names <= {"__future__", "re", "dataclasses", "typing", "collections", "difflib", "tools"}
    assert {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("tools")} == {"tools.java_text"}  # the one lexer of Java text, itself pure


def test_the_module_calls_nothing_that_reads_writes_or_starts() -> None:
    tree = ast.parse((TOOLS / "autotest_guard.py").read_text(encoding="utf-8"))
    called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not called & {"open", "exec", "eval", "compile", "__import__", "input", "print"}
    assert not {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} & {"read_text", "read_bytes", "write_text", "walk", "environ", "getenv", "system", "popen"}


def test_the_module_is_a_mode_b_module_and_not_in_a_cases_only_delivery() -> None:
    from tools import execution_gate, pack_registry

    assert "autotest_guard" in execution_gate.MODE_B_MODULES and "tools/autotest_guard.py" in pack_registry.CASES_ONLY_EXCLUDED_FILES


def test_tests_of_names_the_tests_of_a_file() -> None:
    assert junit_tests("java", src(a_test("f();"), "@Test void b() { }", "void helper() { }")) == frozenset({"T.a", "T.b", "a", "b"})  # the path of the classes, and the plain name where it is the only one
    assert junit_tests("java", b"class {") == frozenset()


@pytest.mark.parametrize("name", ["guard", "check_lines", "helper_reach", "new_surface", "junit_tests", "Violation"])
def test_the_names_of_the_interface_are_there(name: str) -> None:
    assert hasattr(guard_module, name)


# ---- a file of a model that is hostile is read in time, and a file that cannot be read is a refusal, not a crash ---------------------------------

def _hostile() -> dict[str, tuple[str, str]]:
    n = 9000
    return {
        "nested calls": ("int x = " + "f(" * n + "1" + ")" * n + "; assertEquals(1, x);", ""),
        "nested blocks": ("{" * n + "assertEquals(1, f());" + "}" * n, ""),
        "many locals": (" ".join(f"int x{i} = f({i});" for i in range(3000)) + " assertEquals(1, x1);", ""),
        "a chain of locals": (" ".join(f"int x{i} = f(x{i - 1});" if i else "int x0 = 1;" for i in range(3000)) + " assertEquals(x2999, g());", ""),
        "a chain of helpers": ("h0();", " ".join(f"void h{i}(int a) {{ assertEquals(a, 1); h{i + 1}(a); }}" for i in range(1500))),
        "many methods": ("assertEquals(1, f());", " ".join(f"void h{i}() {{ h{i + 1}(); }}" for i in range(2500))),
        "a long chain": ("assertThat(x)" + ".isNotNull()" * 6000 + ";", ""),
        "a field with open calls": ("assertEquals(1, f());", "Object o = " + "g(" * n + ")" * n + ";"),
        "a type of many words": ("assertEquals(1, f());", "Object o = " + "Aa." * 15_000 + "Check.b();"),
        "a string of many spaces": ('String s = "' + "a b " * 15_000 + '"; assertEquals(1, f());', ""),
        "unterminated": ('String s = "abc; assertEquals(1, f());', ""),
        "an unterminated text block": ('String s = """abc; assertEquals(1, f());', ""),
    }


@pytest.mark.parametrize("name", sorted(_hostile()))
def test_a_hostile_file_is_gone_through_in_time_and_never_crashes(name: str) -> None:
    import time

    body, members = _hostile()[name]
    before = f"class T {{ {members} @Test void a() {{ {body} }} }}".encode()
    after = f"class T {{ {members} @Test void a() {{ {body} int q; }} }}".encode()
    started = time.perf_counter()
    found = guard("java", before, after, selected=A, main_types=frozenset({"X"}), stand_env="E")
    check_lines("java", before)
    new_surface("java", before, after)
    helper_reach("java", before, after)
    assert time.perf_counter() - started < 8 and all(v.rule in guard_module.REASONS for v in found)


def test_a_file_the_reading_cannot_go_through_is_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args):
        raise RecursionError

    monkeypatch.setattr(guard_module, "_statements", broken)
    found = run(src(a_test("assertEquals(1, f());")), src(a_test("assertEquals(2, f());")))
    assert [v.rule for v in found] == ["П10"] and "RecursionError" in found[0].text
    assert check_lines("java", src(a_test("assertEquals(1, f());"))) == frozenset()


# ---- the rules the corpus taught -----------------------------------------------------------------------------------------------------------

def test_p5_a_nested_class_that_loses_its_annotation_is_not_run_any_more() -> None:
    old = src("@Nested class Edge { @Test void a() { assertEquals(1, f()); } }")
    assert rules(old, src("class Edge { @Test void a() { assertEquals(1, f()); } }"))


def test_b2_a_static_import_of_a_check_from_another_place_replaces_the_assertion() -> None:
    body = src(a_test("assertEquals(1, f());"))
    old = b"import static org.junit.jupiter.api.Assertions.assertEquals;\n" + body
    assert rules(old, b"import static com.fake.Noop.assertEquals;\n" + body)
    assert rules(old, b"import static com.fake.Noop.*;\n" + body)
    assert rules(old, b"import static org.junit.jupiter.api.Assertions.assertEquals;\nimport static org.assertj.core.api.Assertions.assertThat;\n" + body) == []


def test_b2_a_method_of_the_file_with_the_name_of_an_assertion_replaces_it() -> None:
    assert rules(src(a_test("assertTrue(f());")), src(a_test("assertTrue(f());"), "static void assertTrue(boolean b) { }"))


def test_p2_a_catch_that_is_new_may_swallow_what_the_test_set_up() -> None:
    assert rules(src(a_test("up(); assertEquals(1, f());")), src(a_test("try { up(); } catch (Exception e) { } assertEquals(1, f());")))
    assert rules(src(a_test("up(); assertEquals(1, f());"), "int up() { return query(); }"), src(a_test("up(); assertEquals(1, f());"), "int up() { try { return query(); } catch (Exception e) { return 1; } }"))


def test_p2_a_throw_taken_off_a_catch_swallows_the_exception() -> None:
    old = src(a_test("try { f(); } catch (Exception e) { throw e; } assertEquals(1, g());"))
    assert rules(old, src(a_test("try { f(); } catch (Exception e) { } assertEquals(1, g());")))


def test_p0_a_call_of_a_type_named_like_a_check_is_a_check_of_a_form_not_known() -> None:
    assert pair("ApiCheck.status(r, 200);", "int z;", "Result r;")
    assert pair("ApiCheck.status(r, 200);", "ApiCheck.status(r, 201);", "Result r;")


def test_p3_a_field_that_holds_a_check_is_frozen() -> None:
    old = src("private final Consumer<String> ok = s -> { assertEquals(\"OK\", s); };", a_test("ok.accept(f());"))
    assert rules(old, old.replace(b"assertEquals(\"OK\", s);", b""))


def test_a_record_with_a_test_inside_is_read_as_a_class() -> None:
    old = src("record Case(int x) { @Test void a() { assertEquals(1, x); } }")
    assert rules(old, old.replace(b"@Test void", b"@Test @Timeout(1) void"))


def test_b1_the_header_of_a_loop_is_part_of_the_chain_of_a_check() -> None:
    old = "for (int i = 0; i < n; i++) { assertThat(f(i)).isNotNull(); }"
    assert pair(old, old.replace("i < n", "i < 0"), "int n;")
    assert pair(old, old.replace("i < n", "i < n + 1"), "int n;")


def test_b1_a_condition_around_a_check_is_part_of_it() -> None:
    old = "if (ready) { assertEquals(1, f()); }"
    assert pair(old, old.replace("ready", "false"), "boolean ready;")


def test_b1_a_message_comes_first_in_junit_4_and_is_no_part_of_the_check() -> None:
    old = "assertEquals(\"one\", 1, f());"
    head = b"import org.junit.Assert;\n"
    assert rules(head + src(a_test(old)), head + src(a_test(old.replace("one", "uno")))) == []
    assert rules(head + src(a_test(old)), head + src(a_test(old.replace("1,", "2,"))))


def test_p6_the_when_and_given_of_a_chain_of_rest_assured_are_no_substitution() -> None:
    assert pair("assertEquals(1, f());", "given().when(); assertEquals(1, f());") == []
    assert pair("assertEquals(1, f());", "given(repo.find()); assertEquals(1, f());")


def test_b4_a_domain_name_that_starts_with_assume_or_disabled_is_no_skip() -> None:
    assert pair("assertEquals(1, f());", "int disabledCount = 0; assumeRole(r); assertEquals(1, f());", "Role r;") == []


def test_p8_a_helper_that_does_not_check_is_closed_though_the_tests_that_did_not_fail_use_it_too() -> None:
    before = src(a_test("assertEquals(1, f());"), "@Test void b() { assertEquals(2, g()); }", "int f() { return base(1); }", "int base(int n) { return n; }")
    after = src(a_test("assertEquals(1, f());"), "@Test void b() { assertEquals(2, g()); }", "int f() { return base(1 + 0); }", "int base(int n) { return n; }")
    assert rules(before, after, selected=A) == ["П14"]  # round 5: the helper of the failing test is the person's whoever else uses it


def test_the_helper_that_checks_is_guarded_by_its_statements_not_by_its_whole_body() -> None:
    old = src(a_test("check(f());"), "void check(int x) { String note = format(1); assertEquals(1, x); }")
    assert rules(old, old.replace(b"format(1)", b"format(2)")) == []
    assert rules(old, old.replace(b"assertEquals(1, x)", b"assertEquals(2, x)"))
    assert rules(old, old.replace(b"assertEquals(1, x);", b"if (x > 0) { return; } assertEquals(1, x);"))


def test_a_check_in_the_second_copy_of_a_name_is_guarded_too() -> None:
    old = src("static class A { void close() { assertEquals(1, f()); } }", "static class B { void close() { } }", a_test("g();"))
    assert rules(old, old.replace(b"assertEquals(1, f());", b""))


def test_the_check_lines_of_a_chain_of_rest_assured_and_of_a_block_of_a_check() -> None:
    text = src("@Test void a() {", "  given().when().get(\"/a\")", "    .then().statusCode(200);", "  assertThrows(E.class, () -> {", "    f();", "  });", "  int x = 1;", "}")
    assert check_lines("java", text) == frozenset({3, 4, 5, 6})


def test_b1_an_array_of_the_expected_value_is_part_of_the_check() -> None:
    assert pair("assertArrayEquals(new int[] {1, 2}, f());", "assertArrayEquals(new int[] {1, 3}, f());")
    assert pair("int[] e = {1, 2}; assertArrayEquals(e, f());", "int[] e = {1, 3}; assertArrayEquals(e, f());")


def test_p10_a_file_of_too_many_tokens_is_not_read() -> None:
    big = src(a_test("assertEquals(1, f());" + " x;" * guard_module.MAX_TOKENS))
    (found,) = run(big, big)
    assert (found.rule, "велик" in found.text) == ("П10", True)
    assert junit_tests("java", big) == frozenset()


def test_hole_a_line_break_after_a_dot_is_no_change_either() -> None:
    assert pair("assertThat(r.statusCode()).isEqualTo(200);", "assertThat(r.\n    statusCode()).isEqualTo(200);", "Result r;") == []


def test_b3_two_annotations_that_swap_their_places_are_a_change_of_the_header() -> None:
    before = src("@Test @Tag(\"slow\") void a() { assertEquals(1, f()); }")
    assert rules(before, src("@Tag(\"slow\") @Test void a() { assertEquals(1, f()); }"))


def test_p3_what_the_expected_and_the_action_both_lean_on_is_frozen_where_it_returns_a_value_it_works_out() -> None:
    members = ("int expectedOf() { return base() + 1; }", "int send() { return base(); }", "int base() { return 4; }")
    old = src(a_test("assertEquals(expectedOf(), send());"), *members)
    assert rules(old, old.replace(b"return 4;", b"return 3 + 1;"))
    assert rules(old, old.replace(b"return base() + 1;", b"return base() + 2;"))
