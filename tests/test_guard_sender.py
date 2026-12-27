"""Whose value it is: of the request or of the check.  An object sends a request only where that is proven — its class is one of an HTTP library, or the call asks by an address;
anything else the guard does not know, and then what the object holds is data of the check, which a repair does not change."""
from __future__ import annotations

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


@pytest.mark.parametrize(("body", "members", "params", "was", "now"), SENT.values(), ids=SENT)
def test_a_setting_of_a_request_is_mended(body: str, members: str, params: str, was: str, now: str) -> None:
    assert _rules(_file(body + CHECK, members, params), was, now) == set()


@pytest.mark.parametrize(("body", "members"), DATA.values(), ids=DATA)
def test_the_value_a_check_is_made_of_stays(body: str, members: str) -> None:
    assert "П12" in _rules(_file(body + NAMED, members), '"Ann"', '"Bob"')
