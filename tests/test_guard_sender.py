"""Whose value it is: of the request or of the check.  An object sends a request only where that is proven — its class is one of an HTTP library, or the call asks by an address;
anything else the guard does not know, and then what the object holds is data of the check, which a repair does not change."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.autotest_guard import guard

CHECK = "        assertEquals(200, response.status());\n"
NAMED = '        Resp r = send("/x");\n        assertEquals(name, r.body());\n'


def _file(body: str, members: str = "", params: str = "") -> str:
    return f"class T extends Base {{\n{members}    @Test\n    void a({params}) {{\n{body}    }}\n}}\n"


def _rules(before: str, was: str, now: str) -> set[str]:
    assert was in before, was
    return {row.rule for row in guard("java", before.encode(), before.replace(was, now).encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None)}


HEADERS = '        HttpHeaders headers = new HttpHeaders();\n        headers.set("Accept", "text/xml");\n'
TOKEN = '        client.setToken("a");\n'

# the settings of a request are mended as they were before: (the body before the check, the members of the class, the parameters of the test, what was, what is)
SENT = {
    "a header of the request of given()": ('        RequestSpecification request = given();\n        request.header("Accept", "text/xml");\n        Response response = request.get(url);\n',
                                           "", "", '"text/xml"', '"application/json"'),
    "a request held by var": ('        var request = given();\n        request.header("Accept", "text/xml");\n        var response = request.get(url);\n', "", "", '"text/xml"', '"application/json"'),
    "a request of RestAssured by name": ('        var request = RestAssured.given();\n        request.header("Accept", "text/xml");\n        var response = request.post(url);\n', "", "",
                                         '"text/xml"', '"application/json"'),
    "a template in a field": (HEADERS + "        var response = rest.exchange(url, headers);\n", "    @Autowired\n    private RestTemplate rest;\n", "", '"text/xml"', '"application/json"'),
    "a template of the test": (HEADERS + "        var response = rest.postForEntity(url, headers, String.class);\n", "", "TestRestTemplate rest", '"text/xml"', '"application/json"'),
    "a client of the platform": ('        var http = HttpClient.newHttpClient();\n        builder.header("Accept", "text/xml");\n        HttpRequest request = builder.build();\n        var response = http.send(request, ofString());\n',
                                 "", "", '"text/xml"', '"application/json"'),
    "a web test client in a field": (HEADERS + "        var response = web.post(headers);\n", "    private WebTestClient web;\n", "", '"text/xml"', '"application/json"'),
    "a client of the project asked by a path": ("        ApiClient client = new ApiClient();\n" + TOKEN + '        Response response = client.post("/x");\n', "", "",
                                                'setToken("a")', 'setToken("b")'),
    "a client of the parent asked by a path": (TOKEN + '        Response response = client.post("/x");\n', "", "", 'setToken("a")', 'setToken("b")'),
    "a path added to a base": (TOKEN + '        Response response = client.post(base() + "/x");\n', "", "", 'setToken("a")', 'setToken("b")'),
    "a path held by a constant": (TOKEN + "        Response response = client.get(PATH);\n", '    private static final String PATH = "/x";\n', "", 'setToken("a")', 'setToken("b")'),
    "a whole address": (TOKEN + '        Response response = client.get("https://localhost/x");\n', "", "", 'setToken("a")', 'setToken("b")'),
    "the headers of a call by a path": (HEADERS + '        var response = rest.exchange("/x", headers);\n', "", "", '"text/xml"', '"application/json"'),
    "the body sent": ('        Map<String, Object> body = new HashMap<>();\n        body.put("name", "a");\n        Response response = client.post("/x", body);\n', "", "", '"a"', '"b"'),
    "a chain from given()": ('        Response response = given().header("Accept", "text/xml").get("/x");\n', "", "", '"text/xml"', '"application/json"'),
    "an address held by a name, a base and a path": (TOKEN + '        String url = BASE + "/x";\n        Response response = client.post(url);\n', "", "", 'setToken("a")', 'setToken("b")'),
    "an address held by a name, a method and a path": (TOKEN + '        String url = baseUrl() + "/x/" + id;\n        Response response = client.get(url);\n', "", "", 'setToken("a")', 'setToken("b")'),
    "an address of a format": (TOKEN + '        Response response = client.get(String.format("%s/x/%d", base, id));\n', "", "", 'setToken("a")', 'setToken("b")'),
    "an address of URI.create": (TOKEN + '        URI uri = URI.create(base + "/x");\n        Response response = client.get(uri);\n', "", "", 'setToken("a")', 'setToken("b")'),
    "an address held by a constant of a base and a path": (TOKEN + "        Response response = client.get(PATH);\n", '    private static final String PATH = BASE + "/x";\n', "", 'setToken("a")', 'setToken("b")'),
    "a client that puts by a path": (TOKEN + '        Response response = client.put("/x/1", body);\n', "", "", 'setToken("a")', 'setToken("b")'),
}

# the value a check is made of stays: (the body before the check that names it, the members of the class); the repair turns «Ann» into «Bob»
PUT = '        expected.put("name", "Ann");\n'
GOT = '        String name = expected.get("name");\n'
TEXT = '        String name = expected.get("name").asText();\n'
DATA = {
    "a map": ("        Map<String, String> expected = new HashMap<>();\n" + PUT + GOT, ""),
    "a map held by var": ("        var expected = new LinkedHashMap<>();\n" + PUT + GOT, ""),
    "a node of JSON": ("        ObjectNode expected = mapper.createObjectNode();\n" + PUT + TEXT, ""),
    "a node of JSON held by var": ("        var expected = mapper.createObjectNode();\n" + PUT + TEXT, ""),
    "an object of JSON": ("        JSONObject expected = new JSONObject();\n" + PUT + GOT, ""),
    "an object of the project": ("        Expected expected = new Expected();\n" + PUT + GOT, ""),
    "a node in a field": (PUT + TEXT, "    private final ObjectNode expected = mapper.createObjectNode();\n"),
    "a field of the parent": (PUT + TEXT, ""),
    "a field named by this": ('        this.expected.put("name", "Ann");\n        String name = this.expected.get("name");\n', "    private Expected expected = new Expected();\n"),
    "a value behind a cast": ("        Expected expected = new Expected();\n" + PUT + '        String name = (String) expected.get("name");\n', ""),
    "a value made a string": ("        Expected expected = new Expected();\n" + PUT + '        String name = String.valueOf(expected.get("name"));\n', ""),
    "a key held by a name": ("        Expected expected = new Expected();\n" + PUT + "        String name = expected.get(key);\n", '    private static final String key = "name";\n'),
    "a map whose keys are paths": ('        Map<String, String> expected = new HashMap<>();\n        expected.put("/name", "Ann");\n        String name = expected.get("/name");\n', ""),
    "a request of an unknown class with no address": ('        Store expected = new Store();\n        expected.fill("Ann");\n        String name = expected.request();\n', ""),
}

# a value a check is made of is traced through the variables of the test to where it is set, and there it stays; the tracing ends only at a request that is proven to be sent
RECORD = '        Owner expected = new Owner("Ann");\n'
READ = "        String name = expected.name();\n"
TRACED = {
    "a record read by a method": (RECORD + READ, ""),
    "a record held by var": ('        var expected = new Owner("Ann");\n        var name = expected.name();\n', ""),
    "a chain of two variables": (RECORD + "        Person person = expected.person();\n        String name = person.name();\n", ""),
    "a value made by a method that sends nothing": ('        Owner expected = make("Ann");\n' + READ, "    Owner make(String name) {\n        return new Owner(name);\n    }\n"),
    "a value made by a method the file does not have": ('        Owner expected = fixtures("Ann");\n' + READ, ""),
    "a fixture set anew": ('        JsonNode expected = fixtures.get("owner");\n        expected = withName(expected, "Ann");\n        String name = expected.get("name").asText();\n', ""),
    "a key that begins like an address": ('        Expected expected = new Expected();\n        expected.put("httpStatus", "Ann");\n        String name = expected.get("httpStatus");\n', ""),
    "a key of a node that is a path": ('        ObjectNode expected = mapper.createObjectNode();\n        expected.put("/name", "Ann");\n        String name = expected.get("/name").asText();\n', ""),
    "a key that is a whole address": ('        Expected expected = new Expected();\n        expected.put("https://localhost/a", "Ann");\n        String name = expected.get("https://localhost/a");\n', ""),
    "a key that is a path, of a field of the parent": ('        expected.put("/name", "Ann");\n        String name = expected.get("/name");\n', ""),
    "a key that is a path, of a record of values": ('        Expected expected = new Expected("Ann");\n        String name = expected.get("/name");\n', ""),
}
# what a request answered may be asked for otherwise: the arguments of the call that issued the value are mended
ISSUED = {
    "a request by a path": '        Reply made = send("/x", "Ann");\n        String name = made.id();\n',
    "a method of the file that sends": '        Reply made = createOwner("Ann");\n        String name = made.id();\n',
}
CREATE = '    Reply createOwner(String name) {\n        return client.post("/x", name);\n    }\n'


@pytest.mark.parametrize(("body", "members", "params", "was", "now"), SENT.values(), ids=SENT)
def test_a_setting_of_a_request_is_mended(body: str, members: str, params: str, was: str, now: str) -> None:
    assert _rules(_file(body + CHECK, members, params), was, now) == set()


@pytest.mark.parametrize(("body", "members"), DATA.values(), ids=DATA)
def test_the_value_a_check_is_made_of_stays(body: str, members: str) -> None:
    assert "П12" in _rules(_file(body + NAMED, members), '"Ann"', '"Bob"')


@pytest.mark.parametrize(("body", "members"), TRACED.values(), ids=TRACED)
def test_a_value_is_traced_to_where_it_is_set(body: str, members: str) -> None:
    assert _rules(_file(body + NAMED, members), '"Ann"', '"Bob"')


@pytest.mark.parametrize("body", ISSUED.values(), ids=ISSUED)
def test_what_a_request_issued_may_be_asked_for_otherwise(body: str) -> None:
    assert _rules(_file(body + NAMED, CREATE), '"Ann"', '"Bob"') == set()


# «first» reads the field in a check, «second» takes a body from it: the body is read by a check too, whichever of the two is walked first
ORDER = '''
from tools.autotest_guard import guard
FILE = """class T {
    private Object shared;
    @Test
    void first() {
        assertEquals(1, shared);
    }
    @Test
    void second() {
        Map body = from(shared);
        body.put("name", "a");
        client.send(body);
        assertEquals(201, status);
    }
}
"""
rows = guard("java", FILE.encode(), FILE.replace('"a"', '"b"').encode(), selected=frozenset({"first", "second"}), main_types=frozenset(), stand_env=None)
print(sorted({row.rule.encode("unicode_escape").decode() for row in rows}))
'''


def test_the_verdict_is_the_same_under_any_seed_of_the_hash() -> None:
    root = Path(__file__).resolve().parents[1]
    found = {subprocess.run([sys.executable, "-B", "-c", ORDER], cwd=root, env={**os.environ, "PYTHONHASHSEED": str(seed)}, capture_output=True, text=True, check=True).stdout.strip()
             for seed in range(1, 9)}
    assert found == {str(["П12".encode("unicode_escape").decode()])}
