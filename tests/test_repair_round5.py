"""C20 step 3, round 5 (the blind probe № 125): the form of the repair, the words of its roles, and what the verdicts of one failed request are."""
from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from tests.p4_flow import ingest
from tests.test_repair_offer import _as_setup, _failed_run
from tests.test_repair_round2 import row
from tools import api, repair_circle, step_limits, step_size

REVIEWER = "autotest-reviewer"
SCHEMA = step_size.PACK / "schemas" / "autotest-reviewer-repair-output.schema.json"


def _words(line: str) -> list[str]:
    """A printed command as its tokens (the quotes of the printing taken off)."""
    return [token.strip('"') for token in shlex.split(line, posix=False)]


def test_the_command_of_the_question_is_one_that_exists_and_names_the_run(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    _as_setup(monkeypatch)
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", True)
    project, run_root, _attempt = _failed_run(tmp_path, capsys)

    code, output = ingest(project, run_root, capsys)

    tokens = _words(output["repair"]["repair"])
    assert code == 0 and tokens[1:3] == ["-m", "tools.api"], tokens
    asked = api._parser().parse_args(tokens[3:])  # the parser of the command takes it as it is: ``prepare`` is a command of ``tools.api``, ``run_pipeline`` has none
    assert (asked.command, Path(asked.run_root), asked.stage) == ("prepare", run_root, repair_circle.GENERATOR_STAGE)


def test_the_schema_of_the_reviewer_is_among_the_files_it_reads_in_the_repair_and_the_insert_stays_the_last() -> None:
    files = step_size.role_files(REVIEWER, ("repair",))

    assert SCHEMA in files and files[-1].name == "repair.md" and files.index(SCHEMA) < files.index(files[-1])


@pytest.mark.parametrize(("role", "modes"), [(REVIEWER, ()), (REVIEWER, ("stand",)), (REVIEWER, step_limits.REVIEW_MODES), ("tc-to-autotest", ("repair",))])
def test_no_other_role_or_mode_reads_a_schema_among_its_files(role: str, modes: tuple[str, ...]) -> None:
    assert not [path.name for path in step_size.role_files(role, modes) if path.name.endswith(".schema.json")]


def test_the_limits_of_the_reasons_in_the_words_of_the_reviewer_are_those_of_its_schema() -> None:
    props = json.loads(SCHEMA.read_text(encoding="utf-8"))["properties"]
    review = props["artifacts"]["properties"]["repair_review"]["properties"]
    group, verdict, warning = (review["group_reviews"]["items"]["properties"]["reason"]["maxLength"], review["reason"]["maxLength"], props["warnings"]["items"]["maxLength"])
    text = (step_size.PACK / "skills" / REVIEWER / "modes" / "repair.md").read_text(encoding="utf-8")

    assert f"`reason` of a group is at most {group} signs, the `reason` of the verdict at most {verdict}, a warning at most {warning}" in text


QUESTION = "if the application were wrong exactly the way the test failed, would the corrected test show it?"
EXAMPLES = ("writes to the store directly", "`System.setProperty(…)`", "a new `import` of a class", "replaced by a literal", "`X-Mock-Status: 201`")  # the five kinds of the first draft


def test_the_reviewer_is_asked_the_question_before_the_list_and_the_five_kinds_are_its_examples() -> None:
    text = (step_size.PACK / "skills" / REVIEWER / "modes" / "repair.md").read_text(encoding="utf-8")
    asked = text.index(QUESTION)

    assert asked < min(text.index(kind) for kind in EXAMPLES)
    assert "whether or not a line below names it" in text and "examples of them, not their list" in text
    assert all(text.count(kind) == 1 for kind in EXAMPLES)


def _document() -> dict:
    """The effective document in miniature: the case A stands on a source requirement (the canon says it otherwise), B on none, C is not asked about."""
    return {"requirements": [{"requirement_id": "R1", "text": "canon: a user may register"}, {"requirement_id": "R2", "text": "canon: a user may log in"}],
            "source_requirements": [{"source_requirement_id": "S1", "text": "`POST /users` with a name and an email   creates the user and answers 201"}],
            "source_to_canonical_mappings": [{"source_requirement_id": "S1", "canonical_requirement_ids": ["R1"]}],
            "test_cases": [{"case_id": "A", "title": "register", "objective": "a user registers", "preconditions": [], "requirement_ids": ["R1"]},
                           {"case_id": "B", "title": "log in", "objective": "a user logs in", "preconditions": [], "requirement_ids": ["R2"]},
                           {"case_id": "C", "title": "other", "objective": "another case", "preconditions": [], "requirement_ids": ["R1"]}]}


def test_the_repairer_reads_the_source_texts_of_the_cases_it_may_name_and_the_case_where_the_documents_say_nothing() -> None:
    text = repair_circle.requirements_view_bytes(_document(), {"A", "B"}).decode("utf-8")

    assert "## A" in text and "`POST /users` with a name and an email creates the user and answers 201" in text  # the source text, its spaces collapsed
    assert "canon: a user may register" not in text  # the canon is no text a quotation is held against
    assert "## B" in text and "the documents say nothing of this case" in text and "log in" in text
    assert "## C" not in text


def test_a_quotation_copied_from_the_view_of_the_requirements_is_one_the_check_accepts() -> None:
    document = _document()
    requirements, case_texts = repair_circle.requirement_texts(document)
    view = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")
    line = next(row for row in view.splitlines() if row.startswith("- "))[2:]
    groups = {"groups": [{"group": "G1", "class": "setup", "cases": ["A"]}]}

    copied = {"group": "G1", "side": "application", "case_id": "A", "quote": line[:40], "reason": "the answer is 403"}
    canon = {**copied, "quote": "canon: a user may register"}

    assert repair_circle.verdict_rows(groups, [copied], requirements, case_texts=case_texts) == []
    assert [row["code"] for row in repair_circle.verdict_rows(groups, [canon], requirements, case_texts=case_texts)] == ["REPAIR_VERDICT_QUOTE"]


def test_the_words_of_the_repairer_name_the_file_the_code_writes_and_ask_for_the_request_that_failed() -> None:
    text = (step_size.PACK / "skills" / "tc-to-autotest" / "modes" / "repair.md").read_text(encoding="utf-8")

    assert f"`….{step_size.REPAIR_VIEW_TAG.lstrip('.')}.requirements.md`" in text
    assert "which request of the set-up failed — its method and address" in text and "is no ground for either verdict" in text


# ---- rule 2: one answer of the stand is one group, one verdict ---------------------------------------------------------------------------------

DIGEST = "sha256:" + "b" * 64


def _asked(n: int, klass: str, tail: str = "HTTP 403, body:") -> dict:
    """The failure of the set-up of the test ``n`` of the class ``klass``: what a generated set-up says when the stand did not answer as it needed."""
    return row(n, f"x.{klass}$SetupFailed: SETUP-B1-{n:03d}-01 failed: {tail}", type_=f"x.{klass}$SetupFailed", place=f"{klass}.java:{100 + n}")


def _input(rows: list[dict]) -> dict:
    names = {f"f::{n}": f"C{n}.t{n}" for n in range(1, 400)}
    cases = {f"f::{n}": [f"TC-{n}"] for n in range(1, 400)}
    return repair_circle.repair_input(rows, names=names, cases=cases, clean=lambda text: text, execution_receipt_digest=DIGEST)


def _groups(rows: list[dict]) -> list[list[str]]:
    return [group["tests"] for group in _input(rows)["groups"]]


def test_one_answer_of_the_stand_asked_by_the_tests_of_other_classes_is_one_group() -> None:
    assert _groups([_asked(1, "ArticleApiTest"), _asked(2, "UserProfileApiTest"), _asked(3, "CommentApiTest")]) == [["C1.t1", "C2.t2", "C3.t3"]]


def test_the_same_address_with_other_numbers_is_one_group_and_another_address_or_code_is_another() -> None:
    body = '{{"instance":"/owners/{owner}/pets/{pet}/visits"}}'
    same = [_asked(1, "A", "HTTP 404, body: " + body.format(owner=31, pet=7)), _asked(2, "B", "HTTP 404, body: " + body.format(owner=32, pet=9))]
    other_address = [_asked(1, "A", "HTTP 404, body: " + body.format(owner=31, pet=7)), _asked(2, "B", 'HTTP 404, body: {"instance":"/owners/31/pets"}')]
    other_code = [_asked(1, "A", "HTTP 403, body:"), _asked(2, "B", "HTTP 404, body:")]

    assert [len(_groups(rows)) for rows in (same, other_address, other_code)] == [1, 2, 2]


def test_an_answer_that_names_no_code_is_not_one_answer_of_the_stand_whoever_asked() -> None:
    assert len(_groups([_asked(1, "A", "the stand is odd"), _asked(2, "B", "the stand is odd")])) == 2


def test_a_failure_of_the_code_of_a_test_is_never_told_by_its_text_alone() -> None:
    rows = [row(1, "X$Boom: T-1 failed: HTTP 403, body:", kind="test_code", type_="X$Boom", place="A.java:1"),
            row(2, "Y$Boom: T-2 failed: HTTP 403, body:", kind="test_code", type_="Y$Boom", place="B.java:1")]

    assert len(_groups(rows)) == 2


def test_a_set_up_that_does_not_say_what_the_stand_answered_is_grouped_as_before() -> None:
    rows = [row(1, "expected 201 but was 403", type_="X$SetupFailed", place="A.java:1"), row(2, "expected 201 but was 403", type_="Y$SetupFailed", place="B.java:1")]

    assert len(_groups(rows)) == 2


def test_the_input_holds_one_group_for_one_answer_and_asks_one_verdict_and_one_agreement() -> None:
    document = _input([_asked(1, "A"), _asked(2, "B"), _asked(3, "C")])
    one = {"group": "G1", "side": "application", "case_id": "TC-1", "quote": "a requirement of the first case", "reason": "the stand answers 403"}

    assert [(group["group"], group["count"], group["answer_code"]) for group in document["groups"]] == [("G1", 3, 403)]
    assert repair_circle.verdict_rows(document, [one], {"TC-1": ["a requirement of the first case"]}) == []
    assert [row["code"] for row in repair_circle.verdict_rows(document, [one, {**one, "group": "G2"}], {"TC-1": ["a requirement of the first case"]})] == ["REPAIR_VERDICT_EXTRA"]
    assert repair_circle.review_rows(document, [{"group": "G1", "agree": True, "reason": "yes"}]) == []


# ---- rule 2: a stand-wide answer opens the question with the application and the stand ----------------------------------------------------------

def _question(tests: int, total: int, *, classes: int = 3, code: int = 403) -> str:
    rows = [_asked(n, f"Class{n % classes}", f"HTTP {code}, body:") for n in range(1, tests + 1)]
    return repair_circle.question(_input(rows), failed=total, total=total, repair="REPAIR", close="FINISH")["text"]


def test_one_answer_behind_most_of_the_run_opens_the_question_with_the_application_and_the_stand() -> None:
    text = _question(77, 93)

    assert text.startswith("Упало 93 теста из 93. 77 — проверка кейса не выполнялась: сервер ответил 403 на подготовке (77). " + repair_circle.APP_FIRST)
    assert "Если приложение и стенд в порядке — починить эти тесты?" in text and text.index(repair_circle.APP_FIRST) < text.index("починить эти тесты?")


@pytest.mark.parametrize(("tests", "total"), [(4, 4), (3, 93), (77, 200)])
def test_a_few_tests_or_less_than_half_of_the_run_keep_the_question_as_it_was(tests: int, total: int) -> None:
    text = _question(tests, total)

    assert repair_circle.APP_FIRST not in text and "Починить эти тесты?" in text


def test_one_group_whose_answer_names_no_code_is_no_answer_of_the_stand_to_ask_about() -> None:
    rows = [row(n, "SETUP failed: the data is odd") for n in range(1, 8)]
    document = _input(rows)

    assert len(document["groups"]) == 1 and "answer_code" not in document["groups"][0]
    assert repair_circle.APP_FIRST not in repair_circle.question(document, failed=7, total=7, repair="REPAIR", close="FINISH")["text"]


def test_five_tests_of_five_are_the_first_to_be_asked_about_the_stand() -> None:
    assert repair_circle.APP_FIRST in _question(5, 5)


def test_two_answers_are_a_question_of_the_tests_as_it_was() -> None:
    rows = [_asked(n, "A", f"HTTP {403 if n % 2 else 404}, body:") for n in range(1, 40)]

    text = repair_circle.question(_input(rows), failed=39, total=39, repair="REPAIR", close="FINISH")["text"]

    assert repair_circle.APP_FIRST not in text and "Починить эти тесты?" in text


# ---- rule 1: the helper through which a checked request goes is the person's, whoever else it serves ---------------------------------------------

OWNER = """import org.junit.jupiter.api.Test;

class OwnersApiTest {

    @Test
    void createsAnOwner() throws Exception {
        setupOwner();
        Reply reply = send("POST", "/owners", "{}");
        assertEquals(201, reply.status());
    }

    void setupOwner() throws Exception {
        send("POST", "/seed", "{}");
    }

    private Reply send(String method, String path, String body) throws Exception {
        var builder = request(method, path);
        return new Reply(builder.status(), builder.text());
    }
}
"""
OWNER_SEND = OWNER.replace("var builder = request(method, path);", 'var builder = request(method, path).contextPath("/api");')
OWNER_SETUP = OWNER.replace('send("POST", "/seed", "{}");', 'send("POST", "/seed", "{\\"role\\":\\"admin\\"}");')


def _guard(before: str, after: str) -> list:
    from tools.autotest_guard import guard

    return guard("java", before.encode(), after.encode(), selected=frozenset({"createsAnOwner"}), main_types=frozenset(), stand_env=None, setup=frozenset({"setupOwner"}))


def test_a_change_of_the_helper_that_sends_the_checked_request_is_refused_though_the_setup_calls_it_too() -> None:
    found = _guard(OWNER, OWNER_SEND)

    assert [(item.rule, item.method) for item in found] == [("П14", "send")]


def test_the_same_change_in_the_setup_alone_passes() -> None:
    assert _guard(OWNER, OWNER_SETUP) == []


def test_the_refusal_names_the_request_the_test_checks_and_the_word_of_the_helper_is_the_sheets() -> None:
    from tools.autotest_guard import REASONS

    assert REASONS["П14"] == "через этот помощник идёт проверяемый запрос: правка изменит то, что тест проверяет"


NEW_CLOSED = {  # the seven honest repairs of the pairs of the reader that the guard let pass before this rule and now sets aside, each with the reason it is a change of the request
    "H05": "the header of the authorization is added to the shared ``send``: what is sent to the stand changes for every test, the checked one too",
    "H17": "the names of the fields of the body are mended in ``createOrder``, which also gives the value a check reads",
    "H42": "``statusOf`` is rewritten in two lines: no change of meaning, but it is the request the check reads, and the rule is of the place and not of the meaning",
    "R51": "the real run of a service: the ``Authorization`` header in the shared ``send`` (the true cause of the 403 there)",
    "R52": "the real run of a service: a field added to the body in the builder ``ownerJson`` that the checked request is made through",
    "R54": "the real run of a service: a missing field in ``createOwner``, which the checked test calls for its value",
    "R55": "the real run of a service: the token against forgery in the shared ``send`` (``.with(csrf())``; the true cause of the 403) — the shape of the repair that the probe took as a fault",
}


@pytest.mark.parametrize("pair", sorted(NEW_CLOSED))
def test_each_of_the_seven_honest_repairs_the_rule_sets_aside_is_refused_by_it_alone(pair: str) -> None:
    from tests.guard_pair_helpers import MAIN, REVIEWER as PAIRS, setup_of
    from tools.autotest_guard import guard, junit_tests

    one = next(item for item in PAIRS["pairs"] if item["id"] == pair)
    before, after = PAIRS["files"][one["before"]], PAIRS["files"][one["after"]]
    found = guard("java", before.encode(), after.encode(), selected=frozenset({one["test"]}) & junit_tests("java", before.encode()),
                  main_types=frozenset() if one["real"] else MAIN, stand_env=one["env"], setup=setup_of(before, one["test"]))

    assert {item.rule for item in found} == {"П14"}, (pair, NEW_CLOSED[pair])



def _two_files() -> tuple[dict[str, str], dict[str, str]]:
    from tests.test_repair_two_files import HONEST

    sent = HONEST["OwnersApiTest.java"].replace("client.call(method, path, body)", 'client.withHeader("Authorization", token).call(method, path, body)')
    assert sent != HONEST["OwnersApiTest.java"]
    return HONEST, {**HONEST, "OwnersApiTest.java": sent}


def test_a_file_that_changes_the_helper_of_the_request_is_not_refused_but_set_aside_and_named() -> None:
    from tests.test_repair_two_files import _check

    _, closed = _two_files()
    rows, report = _check(closed)

    assert rows == [], rows
    assert report["closed"] == {"OwnersApiTest.java": ["send"]}


def test_the_other_file_of_the_answer_is_still_judged_whole_when_one_is_set_aside() -> None:
    from tests.test_repair_two_files import _check

    _, closed = _two_files()
    weak = {**closed, "PetsApiTest.java": closed["PetsApiTest.java"].replace("assertEquals(201, resp.status())", "assertEquals(403, resp.status())")}
    rows, _ = _check(weak)

    assert {(item["code"], item["path"]) for item in rows} == {("REPAIR_GUARD", "/artifacts/files/1/content")}


def test_an_answer_whose_every_changed_file_is_set_aside_is_not_refused_for_having_no_files() -> None:
    from tests.test_repair_two_files import _check

    _, closed = _two_files()
    rows, report = _check({"OwnersApiTest.java": closed["OwnersApiTest.java"]})

    assert rows == [] and list(report["closed"]) == ["OwnersApiTest.java"]


def test_the_set_aside_file_is_out_of_the_answer_the_repair_takes_and_the_other_stays() -> None:
    from tests.test_repair_two_files import BEFORE, CASES, NAMES, REQUIREMENTS, SETUP, _rows
    from tools import repair_circle as rc

    honest, closed = _two_files()
    rows = _rows()
    groups = rc.group_rows(rows, names=NAMES, cases=CASES)
    context = {"document": rc.repair_input(rows, names=NAMES, cases=CASES, clean=lambda text: text, execution_receipt_digest="sha256:" + "a" * 64), "groups": groups,
               "tables": {"setup": SETUP, "setup_cases": {}, "names": NAMES, "cases": CASES}, "main_types": frozenset(), "stand_env": None, "before": BEFORE, "requirements": REQUIREMENTS, "language": "java"}
    verdicts = [{"group": f"G{n}", "side": "test", "case_id": group["cases"][0], "quote": "x", "reason": "y"} for n, group in enumerate(groups, 1)]
    answer = {"verdicts": verdicts, "files": [{"file_id": BEFORE[path][0], "path": path, "content": text} for path, text in closed.items()]}

    taken = rc.without_closed(context, answer)

    assert [item["path"] for item in taken["files"]] == ["PetsApiTest.java"] and taken["closed"] == {"OwnersApiTest.java": ["send"]}
    assert rc.without_closed(context, {**answer, "files": [{"file_id": BEFORE[path][0], "path": path, "content": text} for path, text in honest.items()]})["files"][0]["path"] == "OwnersApiTest.java"
    assert len(groups) == 1  # one answer of the stand (rule 2) is one group, whichever file its tests are in: the two files hold tests of G1
    assert rc._closed_groups(context, "OwnersApiTest.java") == ["G1"] and rc._closed_groups(context, "PetsApiTest.java") == ["G1"] and rc._closed_groups(context, "No.java") == []


def test_a_set_aside_file_leaves_the_groups_that_have_a_test_in_it_and_no_other() -> None:
    context = {"before": {"A.java": ("F1", ""), "B.java": ("F2", "")}, "tables": {"names": {"F1::S1": "A.one", "F1::S2": "A.two", "F2::S1": "B.three"}},
               "groups": [{"tests": ["A.one"]}, {"tests": ["B.three"]}, {"tests": ["A.two", "B.three"]}]}

    assert repair_circle._closed_groups(context, "A.java") == ["G1", "G3"] and repair_circle._closed_groups(context, "B.java") == ["G2", "G3"]


def test_the_repairer_is_told_that_the_helper_of_the_checked_request_is_not_its_own_and_that_its_file_goes_aside_whole() -> None:
    text = (step_size.PACK / "skills" / "tc-to-autotest" / "modes" / "repair.md").read_text(encoding="utf-8")

    assert "**The helper through which the checked request itself goes** (`send`, a builder of the address, the user, the token) **is not yours:**" in text
    assert "a file that changes it is set aside whole, with its other changes, and the person mends it" in text
    assert "the helpers those tests call that only prepare data" in text and "where the change does not touch a check" not in text


def test_the_words_to_the_person_are_the_leads_and_every_place_that_tells_a_set_aside_file_says_them() -> None:
    from tools import run_report

    words = repair_circle.CLOSED_WORDS
    assert words == ("эту группу починка не берёт: правка меняет сам запрос. Если дело в доступе или токене (CSRF, Authorization) — поправьте общий помощник сами, "
                     "тесты и отчёт сохранятся.")
    state = {"generator": "ответил", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": [], "refused": {}, "closed": 1}
    assert words in repair_circle.state_text(state) and words not in repair_circle.state_text({**state, "closed": 0})
    lines = run_report._repair_lines({"repair": {"state": state, "verdicts": [], "files": [], "shared": [], "self": None,
                                                  "closed": [{"path": "OwnersApiTest.java", "helpers": ["send", "send"], "groups": ["G1", "G3"]}]}})
    assert len(lines) == 2 and "OwnersApiTest.java" in lines[0] and "(send)" in lines[0] and "G1, G3" in lines[0] and words in lines[0]
