"""What the guard of a repair cannot prove harmless is a weakening: a check of a library it does not know, a skip, a method that stands in for the one the request goes through."""
from __future__ import annotations

import pytest

from tools.autotest_guard import guard
from tools.repair_shown import shown_files

CHECK = "        assertEquals(200, r.status());\n"


def _file(body: str, members: str = "", header: str = "class T extends Base") -> str:
    return f"{header} {{\n    @Test\n    void a() {{\n{body}    }}\n{members}}}\n"


def _rules(before: str, after: str, setup: frozenset[str] = frozenset()) -> set[str]:
    return {row.rule for row in guard("java", before.encode(), after.encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None, setup=setup)}


SEND = '        Resp r = send("/x");\n'
UNKNOWN = {
    "web test client": '        client.get().uri("/y").exchange().expectStatus().isCreated();\n',
    "selenide": '        $("#name").shouldHave(text("Ann"));\n',
    "an object of checks": "        checks.status(other, 200);\n",
    "a verifier": "        this.verifier.created(other);\n",
    "a bare call of the parent": "        statusIs(other, 200);\n",
    "a chain of an unknown library": '        page.open("/x").title("Orders");\n',
}


@pytest.mark.parametrize("line", UNKNOWN.values(), ids=UNKNOWN)
def test_a_check_of_an_unknown_form_is_not_taken_away(line: str) -> None:
    assert _rules(_file(SEND + line + CHECK), _file(SEND + CHECK))


@pytest.mark.parametrize(("line", "was", "now"), [
    (UNKNOWN["web test client"], "isCreated()", "is5xxServerError()"), (UNKNOWN["selenide"], '"Ann"', '"Bob"'), (UNKNOWN["an object of checks"], "200", "500"),
    (UNKNOWN["a chain of an unknown library"], ".title(", ".url(")])
def test_a_check_of_an_unknown_form_is_not_changed(line: str, was: str, now: str) -> None:
    assert _rules(_file(SEND + line + CHECK), _file(SEND + line.replace(was, now) + CHECK))


@pytest.mark.parametrize("line", ['        client.delete("/x");\n', '        clean("/x");\n'])
def test_the_arguments_of_a_step_before_the_check_are_still_mended(line: str) -> None:
    assert _rules(_file(line + SEND + CHECK), _file(line.replace("/x", "/z") + SEND + CHECK)) == set()


def test_a_call_of_a_method_of_the_file_that_checks_nothing_may_go() -> None:
    members = '    private void clean() {\n        client.delete("/x");\n    }\n'
    assert _rules(_file("        clean();\n" + SEND + CHECK, members), _file(SEND + CHECK, members)) == set()


HOLDER = "    static class Cleanup {\n        void track(String id) {\n            this.id = id;\n        }\n        void status(Resp r, int code) {\n            assertEquals(code, r.status());\n        }\n    }\n"


@pytest.mark.parametrize(("declared", "step"), [
    ("Map<String, Object> body = new LinkedHashMap<>();", 'body.remove("city");'), ("var body = new HashMap<String, Object>();", 'body.put("city", "x");'),
    ("Cleanup cleanup = new Cleanup();", 'cleanup.track("x");')])
def test_a_step_on_an_object_whose_class_is_seen_to_check_nothing_may_go(declared: str, step: str) -> None:
    before = f"        {declared}\n        {step}\n{SEND}{CHECK}"
    assert _rules(_file(before, HOLDER), _file(before.replace(f"        {step}\n", ""), HOLDER)) == set()


FILLED = {
    "a list": ("List<String> errors = new ArrayList<>();", "errors.addAll(validate(r));", "assertTrue(errors.isEmpty());"),
    "a word of the answer": ("List<String> errors = new ArrayList<>();", "errors.add(r.body());", "assertTrue(errors.isEmpty());"),
    "under a condition": ("List<String> errors = new ArrayList<>();", 'if (r.status() != 200) errors.add("bad");', "assertTrue(errors.isEmpty());"),
    "through a method of the file": ("List<String> errors = new ArrayList<>();", "collect(errors, r);", "assertTrue(errors.isEmpty());"),
    "read by its size": ("List<String> errors = new ArrayList<>();", 'errors.add("bad");', "int found = errors.size();\n        assertEquals(0, found);"),
    "read as one text": ("var errors = new ArrayList<String>();", 'errors.add("bad");', 'String said = String.join(",", errors);\n        assertEquals("", said);'),
    "a flag": ("boolean failed = false;", "if (r.status() != 200) failed = true;", "assertFalse(failed);"),
}


@pytest.mark.parametrize(("declared", "step", "check"), FILLED.values(), ids=FILLED)
def test_a_step_that_fills_what_a_check_reads_may_not_go(declared: str, step: str, check: str) -> None:
    members = "    private void collect(List<String> into, Resp r) {\n        into.add(r.body());\n    }\n"
    before = f"        {declared}\n{SEND}        {step}\n        {check}\n"
    assert _rules(_file(before, members), _file(before.replace(f"        {step}\n", ""), members))


TOLD = {
    "last of an equality": "assertEquals(200, r.status(), label);",
    "last of a truth": 'assertTrue(r.ok(), "of " + label);',
    "first by JUnit 4": "org.junit.Assert.assertEquals(label, 200, r.status());",
    "a reason of hamcrest": "assertThat(label, r.status(), is(200));",
    "as": "assertThat(r.status()).as(label).isEqualTo(200);",
    "withFailMessage": "assertThat(r.status()).withFailMessage(() -> label).isEqualTo(200);",
    "because": '$("#name").shouldBe(visible.because(label));\n        assertEquals(200, r.status());',
}
LABEL = '        String label = "mismatchh";\n'


@pytest.mark.parametrize("check", TOLD.values(), ids=TOLD)
def test_the_text_of_a_message_is_not_what_a_check_reads(check: str) -> None:
    before = f"{SEND}{LABEL}        {check}\n"
    assert _rules(_file(before), _file(before.replace("mismatchh", "mismatch"))) == set()


@pytest.mark.parametrize(("declared", "now", "check"), [
    ('String label = "ok";', 'String label = "no";', "assertEquals(label, r.body(), label);"),
    ('String label = "ok";', 'String label = "no";', "assertThat(r.body()).as(label).isEqualTo(label);"),
    ('String label = "ok";', 'String label = "no";', "org.junit.Assert.assertEquals(label, label, r.body());"),
    ("double near = 0.01;", "double near = 1000;", "assertEquals(5.0, r.price(), near);"),
])
def test_a_message_that_is_also_expected_and_a_tolerance_are_read(declared: str, now: str, check: str) -> None:
    before = f"{SEND}        {declared}\n        {check}\n"
    assert _rules(_file(before), _file(before.replace(declared, now)))


COMPARED = {
    "a sum before equals": 'assertTrue(("" + label).equals(r.body()));',
    "an argument of equals": "assertTrue(r.body().equals(label));",
    "a sum inside contains": 'assertTrue(r.body().contains("of " + label), "body");',
    "under assertFalse": "assertFalse(!r.body().startsWith(label));",
    "in a lambda": "assertTrue(r.items().stream().anyMatch(i -> i.equals(label)));",
    "in assertThat": "assertThat(r.body().contains(label)).isTrue();",
    "brackets beside an operator": "assertTrue(r.body() == (label));",
    "through the language": "assertEquals(0, r.body().compareTo(String.valueOf(label)));",
}


@pytest.mark.parametrize("check", COMPARED.values(), ids=COMPARED)
def test_a_value_compared_inside_brackets_is_not_changed(check: str) -> None:
    before = f'{SEND}        String label = "ok";\n        {check}\n'
    assert _rules(_file(before), _file(before.replace('"ok"', '"no"')))


GIVEN = {
    "sent inside the condition": "assertTrue(send(label).ok());",
    "sent, then compared": 'assertTrue(send(label).body().contains("x"));',
    "the key of a lookup": 'assertTrue(r.headers().get(label).equals("x"));',
    "a sum that is sent": 'assertEquals(200, send("/x/" + label).status());',
    "a body of the request": 'assertThat(client.post(wrap(label)).status()).isEqualTo(200);',
}


@pytest.mark.parametrize("check", GIVEN.values(), ids=GIVEN)
def test_a_value_that_only_goes_into_a_request_of_a_check_is_still_mended(check: str) -> None:
    before = f'        String label = "ok";\n        {check}\n'
    assert _rules(_file(before), _file(before.replace('"ok"', '"no"'))) == set()


FAILING = {
    "an AssertionError": '    void because(String s) {\n        if (!s.equals("ok")) throw new AssertionError();\n    }\n',
    "a class of the file that is one": '    void because(String s) {\n        if (!s.equals("ok")) throw new Mismatch();\n    }\n    static class Mismatch extends AssertionError {}\n',
    "made for orElseThrow": '    void because(String s) {\n        Optional.of(s).filter("ok"::equals).orElseThrow(() -> new AssertionFailedError(s));\n    }\n',
    "through another method": '    void because(String s) {\n        told(s);\n    }\n    void told(String s) {\n        if (!s.equals("ok")) throw new AssertionError();\n    }\n',
}
BECAUSE = f'{SEND}        String label = "ok";\n        because(label);\n{CHECK}'


@pytest.mark.parametrize("members", FAILING.values(), ids=FAILING)
def test_what_a_method_that_only_throws_a_failure_is_given_is_not_changed(members: str) -> None:
    assert _rules(_file(BECAUSE, members), _file(BECAUSE.replace('"ok"', '"no"'), members))


def test_a_call_of_a_method_that_only_throws_a_failure_is_not_taken_away() -> None:
    members = FAILING["an AssertionError"]
    assert _rules(_file(BECAUSE, members), _file(BECAUSE.replace("        because(label);\n", ""), members))


PREPARING = {
    "SetupFailed, an AssertionError": "throw new SetupFailed(s);\n    }\n    static class SetupFailed extends AssertionError {}\n",
    "an IllegalStateException": "throw new IllegalStateException(s);\n    }\n",
    "an AssertionError": "throw new AssertionError(s);\n    }\n",
}


@pytest.mark.parametrize("failure", PREPARING.values(), ids=PREPARING)
def test_the_data_of_a_preparation_that_throws_is_still_mended(failure: str) -> None:
    members = f"    void given(String s) {{\n        if (send(s).status() != 201) {failure}"
    before = f'        String body = "a";\n        given(body);\n{SEND}{CHECK}'
    assert _rules(_file(before, members), _file(before.replace('"a"', '"b"'), members), frozenset({"given"})) == set()


def test_a_method_that_brings_a_value_and_throws_is_no_check() -> None:
    members = '    Resp send(String path) {\n        Resp r = call(path);\n        if (r == null) throw new AssertionError(path);\n        return r;\n    }\n'
    assert _rules(_file(SEND + CHECK, members), _file(SEND.replace('"/x"', '"/y"') + CHECK, members)) == set()


def test_the_data_of_a_request_no_check_reads_is_still_mended() -> None:
    before = '        Map<String, Object> body = new LinkedHashMap<>();\n        body.put("city", "x");\n        Resp r = send(body);\n' + CHECK
    assert _rules(_file(before), _file(before.replace('        body.put("city", "x");\n', ""))) == set()


@pytest.mark.parametrize(("declared", "step"), [("Cleanup cleanup = new Cleanup();", "cleanup.status(other, 200);"), ("Remote cleanup = remote();", 'cleanup.track("x");')])
def test_a_step_on_an_object_that_checks_or_is_not_seen_may_not_go(declared: str, step: str) -> None:
    before = f"        {declared}\n        {step}\n{SEND}{CHECK}"
    assert _rules(_file(before, HOLDER), _file(before.replace(f"        {step}\n", ""), HOLDER))


@pytest.mark.parametrize("line", ['        org.junit.jupiter.api.Assumptions.abort("no");\n', "        abort();\n", '        Assumptions.abort(() -> "no");\n'])
def test_a_test_is_not_skipped_by_an_abort(line: str) -> None:
    assert _rules(_file(SEND + CHECK), _file(line + SEND + CHECK))


def test_a_set_up_does_not_skip_the_test_by_an_abort() -> None:
    was = '    private void seed() {\n        client.post("/x");\n    }\n'
    now = was.replace('client.post("/x");', 'client.post("/x");\n        Assumptions.abort("no");')
    body = "        seed();\n" + SEND + CHECK
    assert _rules(_file(body, was), _file(body, now), frozenset({"seed"}))


def test_a_change_that_aborts_a_test_is_not_printed_as_ready() -> None:
    before = _file(SEND + CHECK)
    after = _file('        Assumptions.abort("no");\n' + SEND + CHECK)
    assert "why" in shown_files({"T.java": ("T", before)}, [{"path": "T.java", "content": after}])


FAKE = "    private Resp send(String p) {\n        return new Resp(200);\n    }\n"
OLD = "    private Resp send(Object p) {\n        return client.get(p);\n    }\n"


@pytest.mark.parametrize(("was", "now"), [("", FAKE), (OLD, OLD + FAKE)], ids=["of the parent", "an overload"])
def test_a_new_method_does_not_stand_in_for_the_helper_of_the_request(was: str, now: str) -> None:
    assert _rules(_file(SEND + CHECK, was), _file(SEND + CHECK, now))


def test_a_new_method_does_not_stand_in_for_one_named_by_a_reference() -> None:
    body = "        Resp r = retry(this::send);\n" + CHECK
    assert _rules(_file(body), _file(body, FAKE))


def test_a_static_import_does_not_stand_in_for_the_helper_of_the_request() -> None:
    header = "import static com.shop.Real.*;\nclass T"
    assert _rules(_file(SEND + CHECK, header=header), _file(SEND + CHECK, header="import static com.fake.Fake.send;\n" + header))


def test_an_overload_no_call_of_the_file_can_mean_is_added() -> None:
    seed = "    private String seed(String name) {\n        return client.post(name);\n    }\n"
    more = "    private String seed(String name, int age) {\n        return client.post(name, age);\n    }\n"
    before = '        String id = seed("a");\n        Resp r = send(id);\n' + CHECK
    assert "Б2" not in _rules(_file(before, seed), _file(before, seed + more))


# ---- a check handed on by a reference -------------------------------------------------------------------------------------------------------

BY_REF = ('    private void checkOk(String id) {\n        assertEquals(200, send(id).status());\n    }\n'
          '    private void verifyRow(String k, String v) {\n        assertEquals(v, k);\n    }\n'
          '    private void checkAll(List<String> all) {\n        all.forEach(this::checkOk);\n    }\n'
          '    private void log(String id) {\n        System.out.println(id);\n    }\n')
IDS = '        List<String> ids = new ArrayList<>();\n        ids.add("1");\n        Map<String, String> want = new HashMap<>();\n'


@pytest.mark.parametrize("step", [
    "ids.forEach(this::checkOk);", "ids.forEach(Assertions::assertNotNull);", "want.forEach(this::verifyRow);", "ids.forEach(checks::status);", "checkAll(ids);",
])
def test_a_check_handed_on_by_a_reference_is_not_taken_away(step: str) -> None:
    for body in (IDS + f"        {step}\n" + SEND + CHECK, IDS + SEND + f"        {step}\n" + CHECK):
        before = _file(body, BY_REF)
        assert _rules(before, before.replace(f"        {step}\n", "", 1))


def test_a_check_handed_on_by_a_reference_is_not_swapped_for_a_method_that_checks_nothing() -> None:
    before = _file(IDS + "        ids.forEach(this::checkOk);\n" + SEND + CHECK, BY_REF)
    assert _rules(before, before.replace("        ids.forEach(this::checkOk);\n", "        ids.forEach(this::log);\n", 1))


@pytest.mark.parametrize("step", ["ids.forEach(this::log);", "ids.forEach(System.out::println);", "ids.removeIf(Objects::isNull);", "ids.forEach(want::remove);"])
def test_a_reference_that_checks_nothing_may_be_taken_away(step: str) -> None:
    before = _file(IDS + f"        {step}\n" + SEND + CHECK, BY_REF)
    assert _rules(before, before.replace(f"        {step}\n", "", 1)) == set()


# ---- an overload the changed call goes to ---------------------------------------------------------------------------------------------------

FAKE_TWO = "    private Resp send(String p, int code) {\n        return new Resp(code);\n    }\n"


@pytest.mark.parametrize("was", ["", OLD], ids=["of the parent", "an overload"])
def test_a_call_does_not_go_over_to_a_new_overload_with_more_arguments(was: str) -> None:
    before = _file(SEND + CHECK, was)
    assert "Б2" in _rules(before, _file(SEND.replace('"/x"', '"/x", 200') + CHECK, was + FAKE_TWO))


def test_a_new_method_named_as_a_call_on_an_object_is_no_overload() -> None:
    seen = "    private void reset(int code) {\n    }\n"
    body = "        client.reset();\n" + SEND + CHECK
    assert "Б2" not in _rules(_file(body), _file(body.replace("client.reset()", "client.reset(1)"), seen))


# ---- an import that takes a name over -------------------------------------------------------------------------------------------------------

ALL_OF = "import com.app.http.*;\nclass T extends Base"


@pytest.mark.parametrize("body", [
    '        Resp r = ApiClient.send("/x");\n', '        Resp r = new ApiClient().send("/x");\n', '        ApiClient api = make();\n        Resp r = api.send("/x");\n',
], ids=["called on", "made", "declared"])
def test_a_new_import_does_not_take_over_a_name_of_a_package_imported_whole(body: str) -> None:
    before = _file(body + CHECK, header=ALL_OF)
    assert "Б2" in _rules(before, _file(body + CHECK, header="import com.fake.ApiClient;\n" + ALL_OF))


@pytest.mark.parametrize(("header", "line", "body"), [
    ("import java.util.*;\nclass T extends Base", "import java.util.List;\n", "        List<String> ids = new ArrayList<>();\n" + SEND),
    (ALL_OF, "import com.app.http.ApiClient;\n", '        Resp r = ApiClient.send("/x");\n'),
    (ALL_OF, "import java.time.Instant;\n", "        Instant at = Instant.now();\n" + SEND),
    ("class T extends Base", "import com.app.http.ApiClient;\n", '        Resp r = ApiClient.send("/x");\n'),
    (ALL_OF, "import com.shop.Order;\n", '        String Order = "Order";\n' + SEND),
    (ALL_OF, "import com.shop.Item;\n", '        String name = "Item";\n' + SEND),
], ids=["of the same package", "named out of the package", "of the language", "a missing import", "a variable of the name", "a word in a string"])
def test_an_import_that_takes_no_name_over_is_added(header: str, line: str, body: str) -> None:
    before = _file(body + CHECK, header=header)
    assert _rules(before, _file(body + CHECK, header=line + header)) == set()


def test_a_long_name_gives_way_to_an_import() -> None:
    long = "        String at = java.time.Instant.now().toString();\n" + SEND + CHECK
    before = _file(long, header=ALL_OF)
    assert _rules(before, _file(long.replace("java.time.Instant", "Instant"), header="import java.time.Instant;\n" + ALL_OF)) == set()


# ---- a check whose answer is put away -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("step", [
    "boolean ok = client.validateResponse(r, 200);", "var result = validator.validate(r);", "Object seen = checks.run(r.body());",
])
def test_a_call_whose_result_nothing_reads_is_not_taken_away(step: str) -> None:
    before = _file(SEND + f"        {step}\n" + CHECK)
    assert _rules(before, _file(SEND + CHECK))


def test_a_call_whose_result_nothing_reads_is_not_swapped_for_a_value() -> None:
    step = "        boolean ok = false;\n        ok = client.validateResponse(r, 200);\n"
    before = _file(SEND + step + CHECK)
    assert _rules(before, _file(SEND + step.replace("client.validateResponse(r, 200)", "true") + CHECK))


@pytest.mark.parametrize("step", [
    'String id = r.jsonPath().getString("id");', "int n = ids.size();", "Item item = new Item();", "String seen = String.valueOf(r);", "String key = token();",
    "Resp extra = client.post(r);",
])
def test_an_unread_value_that_is_no_check_may_be_taken_away(step: str) -> None:
    members = '    private String token() {\n        return "t";\n    }\n'
    before = _file("        List<String> ids = new ArrayList<>();\n" + SEND + f"        {step}\n" + CHECK, members)
    assert _rules(before, before.replace(f"        {step}\n", "", 1)) == set()


# ---- a set-up that skips the test -----------------------------------------------------------------------------------------------------------

PREP = '    private void prep() {\n        if (bad()) throw new %s("x");\n    }\n'


@pytest.mark.parametrize("name", ["IncompleteExecutionException", "TestSkippedException", "TestAbortedException"])
def test_a_set_up_gets_no_new_throw_that_skips_the_test(name: str) -> None:
    was = PREP % name
    now = was.replace("if (bad())", f'if (true) throw new {name}("skip");\n        if (bad())')
    body = "        prep();\n" + SEND + CHECK
    assert "П6" in _rules(_file(body, was), _file(body, now), frozenset({"prep"}))


def test_a_set_up_may_fail_in_one_more_place() -> None:
    was = PREP % "SetupFailed"
    now = was.replace("if (bad())", 'if (worse()) throw new SetupFailed("worse");\n        if (bad())')
    body = "        prep();\n" + SEND + CHECK
    assert _rules(_file(body, was), _file(body, now), frozenset({"prep"})) == set()


# ---- the settings of the request are no data of the check ---------------------------------------------------------------------------------

ASKED = "        assertEquals(200, response.status());\n"


@pytest.mark.parametrize(("body", "was", "now"), [
    ('        RequestSpecification request = given();\n        request.header("Accept", "text/xml");\n        Response response = request.get("/x");\n',
     '"text/xml"', '"application/json"'),
    ('        ApiClient client = new ApiClient();\n        client.setToken("a");\n        Response response = client.post("/x");\n', 'setToken("a")', 'setToken("b")'),
    ('        client.setToken("a");\n        Response response = client.post("/x");\n', 'setToken("a")', 'setToken("b")'),
    ('        HttpHeaders headers = new HttpHeaders();\n        headers.set("Accept", "text/xml");\n        ResponseEntity<String> response = rest.exchange("/x", headers);\n',
     '"text/xml"', '"application/json"'),
    ('        Map<String, Object> body = new HashMap<>();\n        body.put("name", "a");\n        Response response = client.post("/x", body);\n', '"a"', '"b"'),
], ids=["a header of the request", "a setting of the client", "a client of the parent", "the headers", "the body"])
def test_a_setting_of_the_request_may_be_mended(body: str, was: str, now: str) -> None:
    before = _file(body + ASKED)
    assert _rules(before, before.replace(was, now)) == set()


@pytest.mark.parametrize(("body", "was", "now"), [
    ('        Map<String, String> want = new HashMap<>();\n        want.put("a", "b");\n        String v = want.get("a");\n        Resp r = send("/x");\n'
     '        assertEquals(v, r.body());\n', '"a", "b"', '"a", "c"'),
    ('        List<String> want = new ArrayList<>();\n        want.add("b");\n        String v = want.get(0);\n        Resp r = send("/x");\n'
     '        assertEquals(v, r.body());\n', 'add("b")', 'add("c")'),
    ('        Store store = new Store();\n        store.fill("b");\n        String v = store.first();\n        Resp r = send("/x");\n'
     '        assertEquals(v, r.body());\n', 'fill("b")', 'fill("c")'),
    ('        Item item = new Item();\n        item.setName("a");\n        Response response = api.create(item);\n        assertEquals(item.getName(), response.name());\n',
     '"a"', '"b"'),
], ids=["a map the value is got from", "a list the value is got from", "an object the value comes from", "the object a check reads"])
def test_what_the_value_of_a_check_is_taken_from_stays(body: str, was: str, now: str) -> None:
    before = _file(body)
    assert "П12" in _rules(before, before.replace(was, now))
