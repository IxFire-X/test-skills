"""v0.9: «Покрытие существующими тестами» — the classes and endpoints the accepted cases check, named by the project's own tests or not
(v09/coverage-map-plan.md), in a run of mode B only (the user, 26.11).  The texts of the section are approved by the user on 26.11 and pinned here."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_existing_tests import _write
from tools import existing_tests
from tools.existing_tests import _calls, build_map, contract_table, coverage, linked_code, run_coverage
from tools.run_report import _contract_lines, _coverage_lines


def _case(requirement: str, *steps: dict, setup: list[dict] | None = None) -> dict:
    return {"requirement_ids": [requirement], "steps": list(steps), **({"setup": setup} if setup else {})}


def _action(capability: str) -> dict:
    return {"operation": {"kind": "project_action", "capability_id": capability}}


DOCUMENT = {"requirements": [{"requirement_id": "CREQ-1"}, {"requirement_id": "CREQ-2"}],
            "operation_capabilities": [{"capability_id": "CAP-OWNER", "provenance": ["src/Owner.java:12-20 — the owner", "docs/req.md — R1"]},
                                       {"capability_id": "CAP-REPO", "provenance": ["src/Repo.java — saves"]}],
            "test_cases": [_case("CREQ-1", _action("CAP-OWNER"), setup=[_action("CAP-REPO")])]}


def test_a_class_the_operation_of_a_step_names_is_linked_to_the_requirement() -> None:
    assert linked_code(DOCUMENT, ["src/Owner.java", "src/Repo.java"]) == {"src/Owner.java": {"CREQ-1"}}  # the setup links nothing


def test_an_http_step_links_its_endpoint() -> None:
    step = {"operation": {"kind": "http", "method": "POST", "path": "/owners"}}
    assert linked_code({"test_cases": [_case("CREQ-1", step)]}, []) == {"POST /owners": {"CREQ-1"}}


def test_a_requirement_whose_classes_no_test_names_is_counted() -> None:
    value = {"Owner": {"OwnerTests": {"createsOwner": ["201"]}}}
    linked = {"src/Owner.java": {"CREQ-1"}, "src/Pet.java": {"CREQ-2"}, "src/Visit.java": {"CREQ-1"}}
    found = coverage(DOCUMENT, value, linked, {})
    assert (found["linked"], found["unnamed"], [row["key"] for row in found["rows"]]) == (2, ["CREQ-2"], ["Pet", "Visit", "Owner"])


def test_the_provenance_names_the_file_and_the_endpoint_anywhere_in_its_text() -> None:
    document = {"operation_capabilities": [{"capability_id": "CAP-OPEN", "provenance": ["GET /owners/{ownerId}: OwnerController (src/Owner.java:45-60)"]}],
                "test_cases": [_case("CREQ-1", _action("CAP-OPEN"))]}
    assert linked_code(document, ["src/Owner.java"]) == {"src/Owner.java": {"CREQ-1"}, "GET /owners/{}": {"CREQ-1"}}


def test_the_data_of_a_literal_path_is_a_template() -> None:
    inputs = [{"target": {"name": name}, "source": {"kind": "literal", "value": value}} for name, value in (("method", "DELETE"), ("path", "/api/profiles/anna-b1-001/follow"))]
    assert linked_code({"test_cases": [_case("CREQ-1", {"inputs": inputs})]}, []) == {"DELETE /api/profiles/{}/follow": {"CREQ-1"}}


@pytest.mark.parametrize("path", ["/api/v1/users", "/api/v2.0/users", "/V3/users"])
def test_the_version_of_an_api_is_no_data(path: str) -> None:
    step = {"operation": {"kind": "http", "method": "GET", "path": path}}
    linked = linked_code({"test_cases": [_case("CREQ-1", step)]}, [])
    found = coverage(DOCUMENT, {}, linked, {f"GET {path}": _called("lists", "200")})
    assert ([row["tests"] for row in found["rows"]], found["unnamed"]) == ([1], []), found


def _called(test: str, *codes: str) -> dict:
    return {"tests": {("Tests", test)}, "outcomes": set(codes), "codes": set(codes)}


def test_a_literal_route_beside_the_endpoint_does_not_name_it() -> None:
    calls = {"GET /articles/feed": _called("readsFeed", "200"), "GET /vets": _called("listsVets", "200")}
    linked = {"GET /api/articles/{}": {"CREQ-1"}, "GET /owners/{}": {"CREQ-2"}}
    assert coverage(DOCUMENT, {}, linked, calls)["unnamed"] == ["CREQ-1", "CREQ-2"]


def test_a_check_belongs_to_the_call_it_follows() -> None:
    body = ('mockMvc.perform(put("/api/pets/3")).andExpect(status().isNoContent());\n'
            'mockMvc.perform(get("/api/pets/3")).andExpect(status().isOk());')
    assert [(endpoint, set(codes)) for endpoint, _outcomes, codes in _calls(body)] == [("PUT /api/pets/{}", {"204"}), ("GET /api/pets/{}", {"200"})]


def test_a_python_status_after_its_call_belongs_to_it() -> None:
    body = 'def test_missing(client):\n    response = client.get("/items/17")\n    assert response.status_code == 404\n'
    assert [(endpoint, set(codes)) for endpoint, _outcomes, codes in _calls(body)] == [("GET /items/{}", {"404"})]


def test_a_path_built_with_plus_is_a_template() -> None:
    body = 'mockMvc.perform(put("/api/owners/" + ownerId + "/pets/" + pet.getId()).content(json));'
    assert [endpoint for endpoint, _outcomes, _codes in _calls(body)] == ["PUT /api/owners/{}/pets/{}"]


def test_the_contract_table_counts_and_orders_its_rows() -> None:
    endpoints = {("GET", "/items/{itemId}"): ["200", "404"], ("DELETE", "/items/{itemId}"): ["200"], ("GET", "/oops"): ["200"]}
    calls = {"GET /api/items/{}": {"tests": {("T", "a"), ("T", "b")}, "outcomes": {"200"}, "codes": {"200"}}, "DELETE /api/items/{}": _called("c", "204")}
    table = contract_table("openapi.yml", endpoints, [], calls)
    assert ([row["endpoint"] for row in table["rows"]], table["untested"], table["checked_pairs"], table["pairs"], table["extra"]) == (
        ["GET /oops", "DELETE /items/{itemId}", "GET /items/{itemId}"], 1, 1, 4, 1)


def test_for_the_report_a_class_the_test_file_names_at_its_head_is_named_by_its_tests(tmp_path: Path) -> None:
    tests = ("@WebMvcTest(OwnerController.class)\nclass OwnerControllerTests {\n    @Test\n    void findsOwners() throws Exception {\n"
             "        mockMvc.perform(get(\"/owners\")).andExpect(status().isOk());\n    }\n}\n")
    rows = [_write(tmp_path, "src/main/java/OwnerController.java", "class OwnerController {}\n"), _write(tmp_path, "src/test/java/OwnerControllerTests.java", tests)]
    context = ["src/main/java/OwnerController.java"]
    assert "OwnerController" in build_map(tmp_path, {"files": rows}, context, file_level=True)
    assert "OwnerController" not in build_map(tmp_path, {"files": rows}, context)  # the generator's map stays as it was


def _run(tmp_path: Path, with_tests: bool) -> tuple[Path, str]:
    from tests.test_existing_tests import _generator_run_with_tests
    from tools import pilot_state

    root, _context = _generator_run_with_tests(tmp_path, with_tests=with_tests)  # a run of cases only
    return root, str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])


DOCUMENT_OF_PART0 = {"operation_capabilities": [{"capability_id": "CAP-X", "provenance": ["src/part0.py — X"]}], "test_cases": [_case("CREQ-1", _action("CAP-X"))]}


def test_a_run_of_cases_only_without_a_contract_has_no_section(tmp_path: Path) -> None:
    assert run_coverage(*_run(tmp_path, with_tests=True), DOCUMENT_OF_PART0) is None


def test_without_tests_of_its_own_the_project_has_no_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(existing_tests, "_profile", lambda _root: "local-pilot-v1")  # a run of mode B
    assert existing_tests.run_coverage(*_run(tmp_path, with_tests=False), DOCUMENT_OF_PART0) is None


def test_a_run_of_mode_b_whose_tests_name_the_linked_module_has_its_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(existing_tests, "_profile", lambda _root: "local-pilot-v1")
    assert existing_tests.run_coverage(*_run(tmp_path, with_tests=True), DOCUMENT_OF_PART0) == {
        "rows": [{"key": "part0", "tests": 1, "outcomes": [], "requirements": ["CREQ-1"]}], "linked": 1, "unnamed": []}


CONTRACT = "openapi: 3.0.1\npaths:\n  /items/{itemId}:\n    get:\n      responses:\n        '200':\n          description: ok\n"


def test_a_contract_in_the_test_data_is_not_the_project_contract(tmp_path: Path) -> None:
    (tmp_path / "src" / "test" / "resources").mkdir(parents=True)
    (tmp_path / "src" / "test" / "resources" / "openapi.yml").write_text(CONTRACT, encoding="utf-8")
    assert run_coverage(*_run(tmp_path, with_tests=True), DOCUMENT_OF_PART0) is None  # a run of cases only: nothing else to show


def test_an_unreadable_contract_is_said_under_its_heading() -> None:
    lines = _coverage_lines({"existing_coverage": {"unreadable_contracts": [{"path": "api/openapi.yml", "reason": "табы в отступах"}]}})
    assert lines[-4:] == ["### По контракту `api/openapi.yml`", "", "контракт не прочитан: табы в отступах — таблицы по нему нет", ""]  # approved on 26.11


@pytest.mark.parametrize("profile", ["cases-only-v1", "local-pilot-v1"])
def test_the_contract_table_is_in_both_profiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str) -> None:
    (tmp_path / "openapi.yml").write_text(CONTRACT, encoding="utf-8")  # in the project before its scan
    monkeypatch.setattr(existing_tests, "_profile", lambda _root: profile)
    found = existing_tests.run_coverage(*_run(tmp_path, with_tests=True), DOCUMENT_OF_PART0)
    assert ([table["path"] for table in found["contracts"]], "rows" in found) == (["openapi.yml"], profile == "local-pilot-v1")


def test_the_contract_part_says_the_approved_texts() -> None:
    table = {"path": "src/main/resources/openapi.yml", "endpoints": 2, "untested": 1, "pairs": 5, "checked_pairs": 1, "extra": 1, "unread": 1,
             "rows": [{"endpoint": "GET /oops", "codes": ["200", "304"], "checked": [], "extra": [], "tests": 0},
                      {"endpoint": "DELETE /owners/{ownerId}", "codes": ["200", "404", "500"], "checked": ["404"], "extra": ["204"], "tests": 2}]}
    assert _contract_lines(table) == [
        "### По контракту `src/main/resources/openapi.yml`", "",
        "адресов без единого теста: 1 из 2", "",
        "проверенных пар «адрес + код ответа»: 1 из 5", "",
        "тесты ждут код ответа, которого нет в контракте: 1 адрес", "",
        "в контракте не прочитано: 1 место ($ref на весь путь, ответы в одну строку) — эти адреса в таблице без кодов", "",
        "| Адрес | Коды ответа в контракте | Проверены тестами проекта | Тестов |", "|---|---|---|---|",
        "| `GET /oops` | 200, 304 | — | 0 |",
        "| `DELETE /owners/{ownerId}` | 200, 404, 500 | 404 (тесты ждут 204 — не из контракта) | 2 |", ""]


def test_a_big_contract_shows_a_hundred_rows_and_names_the_rest() -> None:
    rows = [{"endpoint": f"GET /items{index}", "codes": ["200"], "checked": ["200"], "extra": [], "tests": 1} for index in range(102)]
    table = {"path": "openapi.yml", "endpoints": 102, "untested": 0, "pairs": 102, "checked_pairs": 102, "extra": 0, "unread": 0, "rows": rows}
    lines = _contract_lines(table)
    assert (sum(line.startswith("| `GET") for line in lines), lines[-2]) == (100, "ещё 2 адреса")


def test_the_section_says_the_approved_texts() -> None:
    found = {"rows": [{"key": "Pet", "tests": 0, "outcomes": [], "requirements": ["CREQ-2"]},
                      {"key": "Owner", "tests": 2, "outcomes": ["201", "404"], "requirements": ["CREQ-1"]}], "linked": 2, "unnamed": ["CREQ-2"]}
    assert _coverage_lines({"existing_coverage": found}) == [
        "## Покрытие существующими тестами (по тексту тестов)", "",
        "Оценка по тексту тестов проекта, тесты не запускались. «Назван тестами» — класс или адрес прямо упомянут в тесте; "
        "класс может проверяться и косвенно, через другой класс.", "",
        "требований, у которых ни один связанный класс не назван тестами: 1 из 2 (CREQ-2)", "",
        "| Класс или адрес | Тестов, прямо называющих | Проверяемые исходы | Связанные требования |", "|---|---|---|---|",
        "| Pet | — | — | CREQ-2 |", "| Owner | 2 | 201, 404 | CREQ-1 |", ""]


def test_a_contract_path_with_a_backtick_stays_one_code_span() -> None:
    lines = _coverage_lines({"existing_coverage": {"unreadable_contracts": [{"path": "api/we`ird.yml", "reason": "табы в отступах"}]}})
    assert "### По контракту `` api/we`ird.yml ``" in lines


# № 284: the tests the map could not read are said beside «without a test»: «there is none» is not said of what was not read

_RESTASSURED = "import io.restassured.RestAssured;\nclass T {\n    @Test\n    void a() {\n        given().when().get(OWNERS_URL).then().statusCode(200);\n    }\n}\n"


def _table(blind: int = 0, untested: int = 1) -> dict:
    rows = [{"endpoint": "GET /oops", "codes": ["200"], "checked": [], "extra": [], "tests": 1 - untested}]
    return {"path": "openapi.yml", "endpoints": 1, "untested": untested, "pairs": 1, "checked_pairs": 0, "extra": 0, "unread": 0, "rows": rows, **({"blind": blind} if blind else {})}


@pytest.mark.parametrize(("blind", "said"), [(1, "в 1 файле тестов"), (2, "в 2 файлах тестов"), (21, "в 21 файле тестов")])
def test_addresses_without_a_test_are_said_to_be_perhaps_fewer_where_tests_were_not_read(blind: int, said: str) -> None:
    line = f"адресов без единого теста: 1 из 1; {said} вызовы не распознаны, поэтому адресов без теста может быть меньше"
    assert line in _contract_lines(_table(blind))


@pytest.mark.parametrize("table", [_table(), _table(3, untested=0)], ids=["every file read", "no address without a test"])
def test_the_line_stays_where_there_is_nothing_to_lower(table: dict) -> None:
    assert f"адресов без единого теста: {table['untested']} из 1" in _contract_lines(table)


@pytest.mark.parametrize(("name", "body", "unread"), [
    ("src/test/java/RestAssuredTest.java", _RESTASSURED, True),
    ("src/test/java/ConstantTest.java", "class T {\n    @Test\n    void a() throws Exception {\n        mockMvc.perform(get(URL)).andExpect(status().isOk());\n    }\n}\n", True),
    ("src/test/java/UriTest.java", "class T {\n    @Test\n    void a() {\n        webTestClient.get().uri(\"/owners\").exchange().expectStatus().isOk();\n    }\n}\n", True),
    ("tests/test_base.py", "import requests\n\ndef test_a():\n    assert requests.get(BASE + \"/owners\").status_code == 200\n", True),
    ("tests/test_fixture.py", "def test_a(client, url):\n    assert client.get(url).status_code == 200\n", True),
    ("src/test/java/ReadTest.java", "class T {\n    @Test\n    void a() throws Exception {\n        mockMvc.perform(get(\"/owners\")).andExpect(status().isOk());\n    }\n}\n", False),
    ("tests/test_read.py", "def test_a(client):\n    assert client.get(\"/owners\").status_code == 200\n", False),
    ("src/test/java/UnitTest.java", "class T {\n    @Test\n    void a() {\n        given(repo.find(1)).willReturn(owner);  // no MockMvc here\n    }\n}\n", False),
    ("tests/test_unit.py", "def test_list_requests():\n    assert service.requests == []\n", False),
    ("src/test/java/BaseApiTest.java", "abstract class BaseApiTest {\n    @BeforeEach\n    void stand() {\n        RestAssured.baseURI = System.getenv(\"APP_URL\");\n    }\n}\n", False),
    ("tests/test_support.py", "import requests\n\ndef session():\n    return requests.Session()\n", False),
], ids=["RestAssured", "a constant address", "uri and exchange", "a base and a path", "an address in a variable", "a call read", "a call read, python", "BDD given", "«requests» as a word", "a base class of tests", "a helper with no test"])
def test_a_test_file_with_calls_none_of_which_is_read_is_counted(tmp_path: Path, name: str, body: str, unread: bool) -> None:
    inventory = {"files": [_write(tmp_path, name, body)]}
    assert existing_tests.unread_call_files(tmp_path, inventory) == int(unread)


@pytest.mark.parametrize("name, body, unread", [
    pytest.param('src/test/java/ConstantTest.java', 'class T {\n    @Test\n    void a() throws Exception {\n        mockMvc.perform(get(URL)).andExpect(status().isOk());\n    }\n}\n', True, id='a JUnit test'),
    pytest.param('src/test/java/ParamTest.java', 'class T {\n    @ParameterizedTest\n    @ValueSource(strings = {"a", "b"})\n    void a(String name) throws Exception {\n        mockMvc.perform(get(URL + name)).andExpect(status().isOk());\n    }\n}\n', True, id='a parameterized test'),
    pytest.param('src/test/java/RepeatTest.java', 'class T {\n    @RepeatedTest(3)\n    void a() throws Exception {\n        mockMvc.perform(get(URL)).andExpect(status().isOk());\n    }\n}\n', True, id='a repeated test'),
    pytest.param('src/test/java/FactoryTest.java', 'class T {\n    @TestFactory\n    Stream<DynamicTest> all() {\n        return Stream.of(dynamicTest("a", () -> given().get(URL).then().statusCode(200)));\n    }\n}\n', True, id='a test factory'),
    pytest.param('src/test/java/OldTest.java', 'public class OldTest {\n    @org.junit.Test\n    public void a() throws Exception {\n        mockMvc.perform(get(URL)).andExpect(status().isOk());\n    }\n}\n', True, id='JUnit 4, the annotation in full'),
    pytest.param('src/test/java/NgTest.java', 'import org.testng.annotations.Test;\npublic class NgTest {\n    @Test(groups = "api")\n    public void a() {\n        given().get(URL).then().statusCode(200);\n    }\n}\n', True, id='TestNG'),
    pytest.param('src/test/kotlin/ApiTest.kt', 'class ApiTest {\n    @Test\n    fun `returns owners`() {\n        mockMvc.perform(get(URL)).andExpect(status().isOk)\n    }\n}\n', True, id='Kotlin'),
    pytest.param('src/test/groovy/ApiSpec.groovy', 'class ApiSpec extends Specification {\n    def "returns owners"() {\n        expect:\n        given().get(URL).statusCode() == 200\n    }\n}\n', False, id='Spock: no file of it is read'),
    pytest.param('tests/test_cls.py', 'import requests\n\nclass TestOwners:\n    def test_a(self):\n        assert requests.get(BASE + "/owners").status_code == 200\n', True, id='a pytest class'),
    pytest.param('tests/test_async.py', 'import httpx\n\nasync def test_a(client):\n    response = await client.get(URL)\n    assert response.status_code == 200\n', True, id='an async test'),
    pytest.param('tests/test_unit_http.py', 'import unittest, requests\n\nclass OwnersCase(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(requests.get(BASE + "/owners").status_code, 200)\n', True, id='unittest'),
    pytest.param('src/test/java/Old2Test.java', 'import org.junit.Test;\npublic class Old2Test {\n    @Test\n    public void a() throws Exception {\n        mockMvc.perform(get(URL)).andExpect(status().isOk());\n    }\n}\n', True, id='JUnit 4'),
    pytest.param('src/test/java/NamedTest.java', 'class T {\n    @Test\n    @DisplayName("владельцы")\n    @Transactional\n    void a() throws Exception {\n        mockMvc.perform(get(URL)).andExpect(status().isOk());\n    }\n}\n', True, id='a named test'),
    pytest.param('src/test/java/NestedTest.java', 'class T {\n    @Nested\n    class Owners {\n        @Test\n        void a() throws Exception {\n            mockMvc.perform(get(URL)).andExpect(status().isOk());\n        }\n    }\n}\n', True, id='a nested class'),
    pytest.param('src/test/java/OwnerSteps.java', 'public class OwnerSteps {\n    @When("владелец создан")\n    public void created() {\n        response = given().body(owner).post(URL);\n    }\n}\n', True, id='steps of Cucumber'),
    pytest.param('src/test/java/AbstractOwnersTest.java', 'abstract class AbstractOwnersTest {\n    protected Response create(Owner owner) {\n        return given().body(owner).post(URL);\n    }\n}\n', True, id='a base class that sends'),
    pytest.param('tests/conftest.py', 'import requests, pytest\n\n@pytest.fixture\ndef client():\n    return requests.Session()\n', False, id='a conftest that makes a client'),
    pytest.param('tests/test_steps.py', 'import requests\nfrom pytest_bdd import when\n\n@when("владелец создан")\ndef created():\n    return requests.post(BASE + "/owners")\n', True, id='steps of pytest-bdd'),
    pytest.param('src/test/java/BaseApiTest.java', 'abstract class BaseApiTest {\n    @BeforeEach\n    void stand() {\n        RestAssured.baseURI = System.getenv("APP_URL");\n    }\n}\n', False, id='a base class that sends nothing'),
    pytest.param('tests/test_support.py', 'import requests\n\ndef session():\n    return requests.Session()\n', False, id='a helper that sends nothing'),
])
def test_a_request_the_map_does_not_read_is_said_with_a_test_method_or_without(tmp_path: Path, name: str, body: str, unread: bool) -> None:
    inventory = {"files": [_write(tmp_path, name, body)]}
    assert existing_tests.unread_call_files(tmp_path, inventory) == int(unread)
