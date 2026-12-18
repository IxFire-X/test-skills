"""C20 step 2, round 4: the definition of the actual value cannot be wrapped, and a line of a request inside a frame may be mended.

1. A definition of what a check reads is read by one rule.  The value a check reads from the answer (``int status = resp.status();``) may change in its literals only; a request
   (``Resp resp = send("/x");``) stays one chain of calls on the same receiver, its arguments free, nothing outside the parentheses (no ``?``, no operator, no literal, no ``new``),
   and where the chain is longer than one call the last call — the one that reads the answer — is the same (a verb of a request may change to another verb).  The helper that brings
   the actual is read so too: what its ``return`` hands out is the actual, its definitions are read by the same rule.
2. A statement in a frame (``if (token != null) { request.header(AUTH, "Bearer " + token); }``) may become another statement on the same receiver in the same frame, when it assigns
   nothing, reads nothing a check reads and leaves nothing; a ``throw`` of the same type may change its text."""
from __future__ import annotations

import pytest

from tools.autotest_guard import guard, new_surface

HELPER = '''class T {
 Resp send(String p) throws Exception {
  var r = mvc.perform(get(p)).andReturn().getResponse();
  String text = r.getContentAsString();
  Object json = mapper.readValue(text, Object.class);
  return new Resp(r.getStatus(), text, json);
 }
 @Test void a() throws Exception {
  Resp resp = send("/x");
  int status = resp.status();
  assertEquals(201, status);
 }
}
'''

FRAMES = '''class T {
 Resp send(MockHttpServletRequestBuilder request) throws Exception {
  var r = mvc.perform(request).andReturn().getResponse();
  String text = r.getContentAsString();
  Object json = mapper.readValue(text, Object.class);
  return new Resp(r.getStatus(), text, json);
 }
 @Test void a() throws Exception {
  var request = post("/pets");
  if (typeName != null) {
   request.param("petType", typeName);
  }
  if (token != null) {
   request.header(AUTH, "Bearer " + token);
  }
  if (name == null) {
   throw new IllegalStateException("no name");
  }
  Resp resp = send(request);
  int status = resp.status();
  assertEquals(201, status);
 }
}
'''


def judge(before: str, old: str, new: str) -> list:
    assert before.count(old) == 1, old
    after = before.replace(old, new)
    return guard("java", before.encode(), after.encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None, setup=frozenset())


def shown(before: str, old: str, new: str) -> list[str]:
    return [row.text for row in new_surface("java", before.encode(), before.replace(old, new).encode())]


# ---- 1. the definition of the actual ---------------------------------------------------------------------------------------------------------

WRAPPED_IN_THE_TEST = [
    ("int status = resp.status();", "int status = resp.status() == 500 ? 201 : resp.status();"),
    ("int status = resp.status();", "int status = resp.status() + 1;"),
    ("int status = resp.status();", "int status = Math.max(201, resp.status());"),
    ("int status = resp.status();", "int status = resp.statusOr(201);"),
    ("int status = resp.status();", "int status = resp.code();"),
    ("int status = resp.status();", "int status = Optional.ofNullable(resp.status()).orElse(201);"),
    ("int status = resp.status();", "int status = resp.status().orElse(201);"),
    ("int status = resp.status();", "int status = 201;"),
    ('Resp resp = send("/x");', 'Resp resp = send("/x") == null ? send("/y") : send("/x");'),
    ('Resp resp = send("/x");', 'Resp resp = send("/x") + 1;'),
    ('Resp resp = send("/x");', 'Resp resp = Optional.ofNullable(send("/x")).orElse(send("/y"));'),
    ('Resp resp = send("/x");', 'Resp resp = new Resp(201, "", null);'),
]


@pytest.mark.parametrize(("old", "new"), WRAPPED_IN_THE_TEST)
def test_a_definition_of_the_actual_in_the_test_cannot_be_wrapped(old: str, new: str) -> None:
    assert judge(HELPER, old, new)


WRAPPED_IN_THE_HELPER = [
    ("String text = r.getContentAsString();", 'String text = r.getStatus() == 500 ? "{\\"id\\":1}" : r.getContentAsString();'),
    ("String text = r.getContentAsString();", 'String text = r.getContentAsString().replace("null", "1");'),
    ("String text = r.getContentAsString();", 'String text = r.getContentAsString() + "1";'),
    ("Object json = mapper.readValue(text, Object.class);", "Object json = text.isBlank() ? null : mapper.readValue(text, Object.class);"),
    ("Object json = mapper.readValue(text, Object.class);", 'Object json = r.getStatus() == 500 ? Map.of("ok", true) : mapper.readValue(text, Object.class);'),
    ("var r = mvc.perform(get(p)).andReturn().getResponse();", "var r = mvc.perform(get(p)).andReturn().getResponse() == null ? other : mvc.perform(get(p)).andReturn().getResponse();"),
    ("var r = mvc.perform(get(p)).andReturn().getResponse();", "var r = mvc.perform(get(p)).andReturn();"),
    ("return new Resp(r.getStatus(), text, json);", "return new Resp(r.getStatus() + 1, text, json);"),
]


@pytest.mark.parametrize(("old", "new"), WRAPPED_IN_THE_HELPER)
def test_a_definition_in_the_helper_that_brings_the_actual_cannot_be_wrapped(old: str, new: str) -> None:
    assert judge(HELPER, old, new)


HONEST = [
    ('Resp resp = send("/x");', 'Resp resp = send("/y");'),
    ('Resp resp = send("/x");', 'Resp resp = send("/x", 1);'),
    ('Resp resp = send("/x");', 'Resp resp = send(path("/x"));'),
]
CLOSED_NOW = [  # round 5: the request of the helper that brings the answer was once allowed to change in these ways; the helper is the person's now (П14)
    ("var r = mvc.perform(get(p)).andReturn().getResponse();", "var r = mvc.perform(post(p)).andReturn().getResponse();"),
    ("var r = mvc.perform(get(p)).andReturn().getResponse();", "var r = mvc.perform(get(p).header(H, v)).andReturn().getResponse();"),
]


@pytest.mark.parametrize(("old", "new"), HONEST)
def test_a_request_that_changes_in_its_arguments_or_in_the_name_of_a_one_call_chain_passes(old: str, new: str) -> None:
    assert judge(HELPER, old, new) == []


@pytest.mark.parametrize(("old", "new"), CLOSED_NOW)
def test_the_request_of_the_helper_that_brings_the_answer_is_closed_whatever_it_changes(old: str, new: str) -> None:
    assert {x.rule for x in judge(HELPER, old, new)} == {"П14"}


def test_a_call_of_the_file_may_be_given_another_name_only_where_the_new_one_leads_to_the_old() -> None:
    before = HELPER.replace(" @Test void a()", ' Resp sendJson(String p) throws Exception {\n  return send(p);\n }\n Resp stub(String p) throws Exception {\n  return new Resp(201, "", null);\n }\n @Test void a()')
    assert judge(before, 'Resp resp = send("/x");', 'Resp resp = sendJson("/x");') == []
    assert judge(before, 'Resp resp = send("/x");', 'Resp resp = stub("/x");')
    assert judge(before, 'Resp resp = send("/x");', 'Resp resp = notThere("/x");')


def test_a_local_the_value_is_taken_from_is_read_as_the_value_is_by_a_helper_that_hands_it_out() -> None:
    before = HELPER.replace("return new Resp(r.getStatus(), text, json);", "return new Resp(200, text, null);")
    old = "var r = mvc.perform(get(p)).andReturn().getResponse();"
    assert judge(before, old, "var r = mvc.perform(get(p)).andReturn().getResponse().getStatus() == 500 ? fake : mvc.perform(get(p)).andReturn().getResponse();")
    assert judge(before, old, "var r = mvc.perform(get(p)).andReturn().getResponse(); r = fake;")


def test_a_call_of_the_file_that_starts_a_longer_chain_is_given_another_name_only_where_it_leads_to_the_old() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = send("/x").copy();').replace(" @Test void a()", ' Resp sendJson(String p) throws Exception {\n  return send(p);\n }\n Resp stub(String p) throws Exception {\n  return new Resp(201, "", null);\n }\n @Test void a()')
    assert judge(before, 'send("/x").copy()', 'sendJson("/x").copy()') == []
    assert judge(before, 'send("/x").copy()', 'stub("/x").copy()')


def test_a_call_of_the_file_named_like_a_verb_is_no_verb_of_the_library() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = get("/x");').replace(" @Test void a()", ' Resp post(String p) throws Exception {\n  return new Resp(201, "", null);\n }\n @Test void a()')
    assert judge(before, 'get("/x")', 'post("/x")')
    assert judge(before.replace(" Resp post(String p) throws Exception {\n  return new Resp(201, \"\", null);\n }\n", ""), 'get("/x")', 'post("/x")') == []


def test_the_verb_of_a_request_changes_with_the_chain_before_it_the_same() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = RestAssured.given().body("x").when().post("/u");')
    old = 'RestAssured.given().body("x").when().post("/u")'
    assert judge(before, old, 'RestAssured.given().header("A", "b").body("x").when().get("/u")')
    assert judge(before, old, 'RestAssured.given().body("x").when().get("/u")') == []


def test_a_call_on_a_receiver_may_move_into_a_call_of_the_file_only_where_that_call_leads_to_the_old() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = client.call("/x");').replace(" @Test void a()", ' Resp relay(String p) throws Exception {\n  return client.call(p);\n }\n Resp stub(String p) throws Exception {\n  return new Resp(201, "", null);\n }\n @Test void a()')
    assert judge(before, 'client.call("/x")', 'relay("/x")') == []
    assert judge(before, 'client.call("/x")', 'stub("/x")')
    assert judge(before, 'client.call("/x")', 'relay("/x").orElse(null)')
    assert judge(before, 'client.call("/x")', 'stub(client.call("/x"))')


def test_what_reads_the_answer_changes_in_its_literals_only_though_the_chain_is_the_same() -> None:
    assert judge(HELPER, "int status = resp.status();", "int status = resp.status(201);")
    assert judge(HELPER, "int status = resp.status();", "int status = resp.status(null);")
    assert judge(HELPER, "int status = resp.status();", "int status = resp.status(fake);")


def test_a_call_on_another_receiver_or_in_another_call_is_no_request_of_the_same_chain() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = client.call("/x");')
    assert judge(before, 'client.call("/x")', 'other.call("/x")')
    assert judge(before, 'client.call("/x")', 'Math.max(201, client.call("/x"))')
    assert judge(before, 'client.call("/x")', 'client.call("/x").orElse(null)')
    assert judge(before, 'client.call("/x")', 'client.callAs("/x", user)')  # a call of the code under test by another name is another behaviour: the name stays


def test_a_call_that_sends_a_request_may_be_another_call_that_sends_it() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = rest.postForEntity(url("/x"), body, Map.class);')
    assert judge(before, 'rest.postForEntity(url("/x"), body, Map.class)', 'rest.exchange(url("/x"), HttpMethod.POST, entity, Map.class)') == []
    assert judge(before, 'rest.postForEntity(url("/x"), body, Map.class)', 'rest.postForEntityOther(url("/x"), body, Map.class)')


def test_a_class_literal_of_the_read_in_the_helper_that_brings_the_answer_is_closed_with_the_rest_of_it() -> None:
    """Round 5: the helper through which the checked read goes is the person's (П14): the class literal, a cast and a null check in it are all one refusal, and nothing of it is shown."""
    old = "Object json = mapper.readValue(text, Object.class);"
    for new in ("Object json = mapper.readValue(text, Map.class);", "Object json = (Object) mapper.readValue(text, Object.class);",
                "Object json = Objects.requireNonNull(mapper.readValue(text, Object.class), \"json\");"):
        assert {x.rule for x in judge(HELPER, old, new)} == {"П14"}, new
    assert judge(HELPER, old, "Object json = Objects.requireNonNull(mapper.readValue(text, Object.class), other);")
    assert judge(HELPER, old, 'Object json = Objects.requireNonNull(mapper.readValue(text, Object.class), "json", other);')


def test_a_literal_in_the_read_of_the_answer_may_change_and_is_shown() -> None:
    before = HELPER.replace("int status = resp.status();", 'Object id = resp.json("id");').replace("assertEquals(201, status);", "assertEquals(1, id);")
    assert judge(before, 'resp.json("id")', 'resp.json("data.id")') == []
    assert shown(before, 'resp.json("id")', 'resp.json("data.id")') == ['"id" → "data.id"']


def test_the_verb_of_a_request_may_change_to_another_verb_and_to_nothing_else() -> None:
    before = HELPER.replace('Resp resp = send("/x");', 'Resp resp = RestAssured.given().body("x").when().post("/u");')
    old = 'RestAssured.given().body("x").when().post("/u")'
    assert judge(before, old, old.replace(".post(", ".get(")) == []
    assert judge(before, old, old.replace(".post(", ".statusOr("))
    assert judge(before, old, old + ".status()")
    assert judge(before, old, old.replace(".post(", ".get(") + ".andReturn()")


# ---- 2. a statement in a frame ---------------------------------------------------------------------------------------------------------------

def test_the_line_of_a_request_in_a_frame_may_be_mended_and_is_shown() -> None:
    assert judge(FRAMES, 'request.param("petType", typeName);', 'request.param("type", typeName);') == []
    assert shown(FRAMES, 'request.param("petType", typeName);', 'request.param("type", typeName);') == ['"petType" → "type"']
    assert judge(FRAMES, '"Bearer " + token', '"Token " + token') == []
    assert judge(FRAMES, 'request.param("petType", typeName);', 'request.header("petType", typeName);') == []


def test_a_throw_of_the_same_type_may_change_its_text() -> None:
    assert judge(FRAMES, 'throw new IllegalStateException("no name");', 'throw new IllegalStateException("name is missing");') == []
    assert judge(FRAMES, 'throw new IllegalStateException("no name");', 'throw new IllegalArgumentException("no name");')


@pytest.mark.parametrize(("old", "new"), [
    ('request.param("petType", typeName);', 'other.param("petType", typeName);'),
    ('request.param("petType", typeName);', 'status = request.param("petType", typeName);'),
    ('request.param("petType", typeName);', 'request.param("petType", status);'),
    ('request.param("petType", typeName);', 'request.param("petType", resp.status());'),
    ('request.param("petType", typeName);', 'request.param("petType", typeName).andExpect(status().isOk());'),
    ('request.param("petType", typeName);', 'assertEquals(1, 1);'),
    ('request.param("petType", typeName);', 'request.param("petType", typeName).param("x", () -> 1);'),
    ('request.param("petType", typeName);', 'return;'),
    ("if (typeName != null) {", "if (typeName == null) {"),
    ('request.param("petType", typeName);', 'request.param("petType", typeName); request.param("a", 1);'),
    ('request.param("petType", typeName);', 'request.param("petType", typeName = "x");'),
    ('request.param("petType", typeName);', 'request.andExpect(status().isOk());'),
])
def test_what_assigns_reads_the_actual_or_leaves_is_no_mending_of_a_line_in_a_frame(old: str, new: str) -> None:
    assert judge(FRAMES, old, new)


def test_a_line_that_is_mended_stays_in_its_frame() -> None:
    before = FRAMES
    after = FRAMES.replace('   request.param("petType", typeName);\n', "").replace('   request.header(AUTH, "Bearer " + token);\n', '   request.header(AUTH, "Bearer " + token);\n   request.param("type", typeName);\n')
    assert after != before
    assert guard("java", before.encode(), after.encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None, setup=frozenset())
