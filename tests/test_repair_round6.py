"""C20 step 3, round 6 (the review of the night of 18.12): a file with no test in it is set aside and not refused, and what a quotation is held against is what the repairer is shown."""
from __future__ import annotations

from tests.test_repair_round5 import _document
from tests.test_repair_two_files import BEFORE, HONEST, _check
from tools import repair_circle, run_report

# ---- point 5: the check holds a quotation against the text the repairer was shown ------------------------------------------------------------

HEAD = "A user may register with a name and an email address."
TAIL = "The service answers 409 where the email is taken already."


def _long(text: str = HEAD, tail: str = TAIL) -> str:
    return text + " " + "filler words " * 300 + tail  # past the limit of what the repairer reads, the tail after it


def _verdict(quote: str) -> list[dict]:
    return [{"group": "G1", "side": "application", "case_id": "A", "quote": quote, "reason": "the answer is 403"}]


GROUPS = {"groups": [{"group": "G1", "class": "setup", "cases": ["A"]}]}


def _rows(document: dict, quote: str) -> list[str]:
    requirements, case_texts = repair_circle.requirement_texts(document)
    return [row["code"] for row in repair_circle.verdict_rows(GROUPS, _verdict(quote), requirements, case_texts=case_texts)]


def test_a_quotation_from_the_tail_of_a_long_requirement_the_repairer_was_not_shown_is_refused() -> None:
    document = _document()
    document["source_requirements"][0]["text"] = _long()
    shown = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")

    assert HEAD in shown and TAIL not in shown  # the premise: the view stops before the tail
    assert _rows(document, HEAD) == []
    assert _rows(document, TAIL) == ["REPAIR_VERDICT_QUOTE"]


def test_a_quotation_from_the_tail_of_the_text_of_a_case_the_repairer_was_not_shown_is_refused() -> None:
    document = _document()
    document["source_requirements"] = []  # the documents say nothing of the case: its own text is shown, and held against
    document["requirements"][0]["text"] = _long()
    shown = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")

    assert "the documents say nothing of this case" in shown and TAIL not in shown
    assert _rows(document, HEAD) == []
    assert _rows(document, TAIL) == ["REPAIR_VERDICT_QUOTE"]


def test_what_the_view_shows_of_each_requirement_is_the_very_text_the_check_holds_a_quotation_against() -> None:
    document = _document()
    document["source_requirements"].append({"source_requirement_id": "S2", "text": _long("Second.")})
    document["source_to_canonical_mappings"].append({"source_requirement_id": "S2", "canonical_requirement_ids": ["R1"]})
    requirements, _ = repair_circle.requirement_texts(document)
    view = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")
    shown = [line[2:] for line in view.splitlines() if line.startswith("- ")]

    assert shown == requirements["A"] and len(shown) == 2


def test_a_requirement_that_fits_is_shown_and_held_whole() -> None:
    document = _document()
    requirements, _ = repair_circle.requirement_texts(document)

    assert requirements["A"] == ["`POST /users` with a name and an email creates the user and answers 201"]  # the spaces collapsed, nothing cut


# ---- point 4: the helper of the request in a file with no test in it -------------------------------------------------------------------------

CLIENT = """class ApiClient {

    Resp call(String method, String path, String body) throws Exception {
        var r = http.exchange(method, path, body);
        return new Resp(r.status(), r.text());
    }
}
"""
CLIENT_SENT = CLIENT.replace("http.exchange(method, path, body)", 'http.exchange(method, path, body).header("Authorization", token)')
WITH_CLIENT = {**BEFORE, "ApiClient.java": ("F3", CLIENT)}


def test_a_file_with_no_test_in_it_that_the_repair_changed_is_set_aside_and_the_other_file_goes_on() -> None:
    rows, report = _check({**HONEST, "ApiClient.java": CLIENT_SENT}, before=WITH_CLIENT)

    assert rows == [], rows  # not a refusal of the whole answer: the one repeat of the repairer is not spent
    assert report["closed"] == {"ApiClient.java": ["call"]}


def test_a_file_with_no_test_in_it_is_set_aside_alone_where_the_other_file_is_judged_as_before() -> None:
    weak = HONEST["PetsApiTest.java"].replace("assertEquals(201, resp.status())", "assertEquals(403, resp.status())")
    rows, report = _check({**HONEST, "PetsApiTest.java": weak, "ApiClient.java": CLIENT_SENT}, before=WITH_CLIENT)

    assert {(row["code"], row["path"]) for row in rows} == {("REPAIR_GUARD", "/artifacts/files/1/content")}
    assert list(report["closed"]) == ["ApiClient.java"]


def test_an_answer_whose_only_file_has_no_test_is_not_refused_for_having_no_files() -> None:
    rows, report = _check({"ApiClient.java": CLIENT_SENT}, before=WITH_CLIENT)

    assert rows == [] and list(report["closed"]) == ["ApiClient.java"]


TESTED = """import org.junit.jupiter.api.Test;

class ApiClient {

    @Test
    void pings() throws Exception {
        Resp reply = call("GET", "/ping", null);
        assertEquals(200, reply.status());
    }

    Resp call(String method, String path, String body) throws Exception {
        var r = http.exchange(method, path, body);
        return new Resp(r.status(), r.text());
    }
}
"""


def test_the_same_change_in_a_file_that_has_a_test_of_its_own_is_refused_as_before() -> None:
    sent = TESTED.replace("http.exchange(method, path, body)", 'http.exchange(method, path, body).header("Authorization", token)')
    rows, report = _check({"ApiClient.java": sent}, before={**BEFORE, "ApiClient.java": ("F3", TESTED)})

    assert [row["code"] for row in rows] == ["REPAIR_GUARD"] and not report["closed"]


def test_a_file_with_no_test_in_it_that_the_guard_cannot_read_is_still_refused() -> None:
    rows, report = _check({"ApiClient.java": CLIENT_SENT + "}\n}\n"}, before=WITH_CLIENT)

    assert [row["code"] for row in rows] == ["REPAIR_GUARD"] and not report["closed"]


def _context(rows: list[dict]) -> dict:
    from tests.test_repair_two_files import CASES, NAMES, REQUIREMENTS, SETUP

    groups = repair_circle.group_rows(rows, names=NAMES, cases=CASES)
    return {"document": repair_circle.repair_input(rows, names=NAMES, cases=CASES, clean=lambda text: text, execution_receipt_digest="sha256:" + "a" * 64), "groups": groups,
            "tables": {"setup": SETUP, "setup_cases": {}, "names": NAMES, "cases": CASES}, "main_types": frozenset(), "stand_env": None, "language": "java", "before": WITH_CLIENT,
            "requirements": REQUIREMENTS}


def test_the_answer_the_repair_takes_has_no_file_with_no_test_and_names_it_as_one() -> None:
    from tests.test_repair_two_files import _rows

    context = _context(_rows())
    verdicts = [{"group": "G1", "side": "test", "case_id": "TC-1", "quote": "x", "reason": "y"}]
    answer = {"verdicts": verdicts, "files": [{"file_id": WITH_CLIENT[path][0], "path": path, "content": text}
                                              for path, text in {"OwnersApiTest.java": HONEST["OwnersApiTest.java"], "ApiClient.java": CLIENT_SENT}.items()]}

    taken = repair_circle.without_closed(context, answer)

    assert [item["path"] for item in taken["files"]] == ["OwnersApiTest.java"]
    assert taken["closed"] == {"ApiClient.java": ["call"]} and taken["outside"] == ["ApiClient.java"]
    assert repair_circle._closed_groups(context, "ApiClient.java") == []  # no test of it failed: no group is left to the person by it


def test_the_words_for_a_file_with_no_test_are_its_own_and_every_place_that_tells_a_set_aside_file_says_them() -> None:
    words, helper_words = repair_circle.OUTSIDE_WORDS, repair_circle.CLOSED_WORDS
    state = {"generator": "ответил", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": [], "refused": {}, "closed": 1, "outside": 1}

    assert words != helper_words and "нет тестов" in words and "эту группу" not in words
    text = repair_circle.state_text(state)
    assert words in text and helper_words not in text
    mixed = repair_circle.state_text({**state, "closed": 2})
    assert words in mixed and helper_words in mixed
    lines = run_report._repair_lines({"repair": {"state": state, "verdicts": [], "files": [], "shared": [], "self": None,
                                                  "closed": [{"path": "ApiClient.java", "helpers": ["call"], "groups": [], "outside": True}]}})
    assert len(lines) == 2 and "ApiClient.java" in lines[0] and "(call)" in lines[0] and words in lines[0]
    assert "группы" not in lines[0] and helper_words not in lines[0]
