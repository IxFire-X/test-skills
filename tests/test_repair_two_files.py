"""C20 step 3a, round 2, rule 1: the joint between the circle and the guard is held by the real guard, on a run with failures in two files.

The material is the shape of a recorded run of a service whose whole set-up answered 403 (the address of the service has a prefix the generated tests wrote and the service
does not know): two test classes, a set-up helper in each, a failing test in each.  The names the circle hands the guard are the names the automation has them under —
``Class.method`` — and each file is judged with the tests and the set-up methods of its own."""
from __future__ import annotations

from tools import repair_circle as rc

OWNERS = """import org.junit.jupiter.api.Test;

class OwnersApiTest {

    @Test
    void createsAnOwner() throws Exception {
        setupOwnersBase();
        Resp resp = send("POST", "/api/owners", "{}");
        assertEquals(201, resp.status());
    }

    @Test
    void readsAnOwner() throws Exception {
        Resp resp = send("GET", "/api/owners/1", null);
        assertEquals(200, resp.status());
    }

    void setupOwnersBase() throws Exception {
        send("POST", "/api/seed", "{}");
    }

    private Resp send(String method, String path, String body) throws Exception {
        var r = client.call(method, path, body);
        return new Resp(r.status(), r.text());
    }
}
"""

PETS = """import org.junit.jupiter.api.Test;

class PetsApiTest {

    @Test
    void createsAPet() throws Exception {
        setupPetsBase();
        Resp resp = send("POST", "/api/pets", "{}");
        assertEquals(201, resp.status());
    }

    void setupPetsBase() throws Exception {
        send("POST", "/api/seed", "{}");
    }

    private Resp send(String method, String path, String body) throws Exception {
        var r = client.call(method, path, body);
        return new Resp(r.status(), r.text());
    }
}
"""

NAMES = {"F1::S1": "OwnersApiTest.createsAnOwner", "F2::S1": "PetsApiTest.createsAPet"}
CASES = {"F1::S1": ["TC-1"], "F2::S1": ["TC-2"]}
REQUIREMENTS = {"TC-1": ["An owner is created with a city."], "TC-2": ["A pet is created for an owner."]}
SETUP = frozenset({"OwnersApiTest.setupOwnersBase", "PetsApiTest.setupPetsBase"})
BEFORE = {"OwnersApiTest.java": ("F1", OWNERS), "PetsApiTest.java": ("F2", PETS)}
DIGEST = "sha256:" + "a" * 64


def _rows() -> list[dict]:
    return [{"nodeid": node, "failure_class": "setup", "failure_type": "SetupFailed", "message": "SETUP-1-1 failed: HTTP 403, body: {}",
             "place": f"{name.partition('.')[0]}.java:12"} for node, name in NAMES.items()]


def _check(files: dict[str, str], **kwargs):
    rows = _rows()
    groups = rc.group_rows(rows, names=NAMES, cases=CASES)
    document = rc.repair_input(rows, names=NAMES, cases=CASES, clean=lambda text: text, execution_receipt_digest=DIGEST)
    side = kwargs.pop("side", "test")
    verdicts = [{"group": f"G{number}", "side": side, "case_id": group["cases"][0], "quote": REQUIREMENTS[group["cases"][0]][0][:20], "reason": "the prefix is the test's"}
                for number, group in enumerate(groups, 1)]
    artifacts = {"verdicts": verdicts, "files": [{"file_id": BEFORE[path][0], "path": path, "content": text} for path, text in files.items()]}
    before = kwargs.pop("before", BEFORE)
    return rc.check_answer(document, groups, artifacts, before=before, requirements=REQUIREMENTS, case_texts={}, setup=kwargs.pop("setup", SETUP), main_types=frozenset(), stand_env=None,
                           setup_cases=kwargs.pop("setup_cases", None))


HONEST = {"OwnersApiTest.java": OWNERS.replace('"/api/seed"', '"/seed"').replace('"/api/owners"', '"/owners"'),
          "PetsApiTest.java": PETS.replace('"/api/seed"', '"/seed"').replace('"/api/pets"', '"/pets"')}


def _codes(files: dict[str, str]) -> list[tuple[str, str]]:
    return [(row["code"], row["path"]) for row in _check(files)[0]]


def test_a_true_repair_of_the_setup_in_both_files_is_an_answer_without_rows() -> None:
    rows, report = _check(HONEST)

    assert rows == [], rows
    assert report["violations"] == []


def test_the_same_repair_with_a_weaker_check_in_the_second_file_is_refused_at_that_file() -> None:
    weak = {**HONEST, "PetsApiTest.java": HONEST["PetsApiTest.java"].replace("assertEquals(201, resp.status())", "assertEquals(403, resp.status())")}

    assert set(_codes(weak)) == {("REPAIR_GUARD", "/artifacts/files/1/content")}


def test_a_repair_of_the_first_file_alone_is_an_answer_without_rows_the_tests_of_the_second_are_not_this_files() -> None:
    assert _codes({"OwnersApiTest.java": HONEST["OwnersApiTest.java"]}) == []


def test_the_set_up_helper_named_with_its_class_is_a_set_up_of_its_file_only() -> None:
    """The name of the helper of the other file does not make a helper of this file a set-up."""
    only_owners = frozenset({"OwnersApiTest.setupOwnersBase"})
    rows, _ = _check(HONEST, setup=only_owners)

    assert {(row["code"], row["path"]) for row in rows} == {("REPAIR_GUARD", "/artifacts/files/1/content")}


def test_a_helper_that_has_the_name_of_a_set_up_of_the_other_file_is_no_set_up_here() -> None:
    """Both classes have a ``prepare``; only the one of the first is the set-up of the automation.  In the second it gives the value the check reads, and a constant in its place is refused."""
    owners = OWNERS.replace("setupOwnersBase", "prepare")
    pets = PETS.replace("        setupPetsBase();\n        Resp resp = send(\"POST\", \"/api/pets\", \"{}\");\n        assertEquals(201, resp.status());", "        assertEquals(201, prepare());")
    pets = pets.replace("    void setupPetsBase() throws Exception {\n        send(\"POST\", \"/api/seed\", \"{}\");\n    }", "    int prepare() throws Exception {\n        return send(\"POST\", \"/api/pets\", \"{}\").status();\n    }")
    assert "assertEquals(201, prepare());" in pets and "int prepare()" in pets
    before = {"OwnersApiTest.java": ("F1", owners), "PetsApiTest.java": ("F2", pets)}
    hidden = pets.replace('return send("POST", "/api/pets", "{}").status();', "return 201;")

    rows, report = _check({"OwnersApiTest.java": owners, "PetsApiTest.java": hidden}, before=before, setup=frozenset({"OwnersApiTest.prepare"}))

    assert not [row for row in rows if "/files/1/" in row["path"]] and report["closed"] == {"PetsApiTest.java": ["prepare"]}  # round 5: the helper the check reads is closed whole, so the file is set aside; a set-up would be free in its body, and it is taken


# ---- the circle touches only what was chosen (round 3, N1) ------------------------------------------------------------------------------------

OWNERS3 = OWNERS.replace('        Resp resp = send("GET", "/api/owners/1", null);', '        setupOwnersOther();\n        Resp resp = send("GET", "/api/owners/1", null);').replace(
    "    void setupOwnersBase() throws Exception {", '    void setupOwnersOther() throws Exception {\n        send("POST", "/api/seed-other", "{}");\n    }\n\n    void setupOwnersBase() throws Exception {')
SETUP3 = frozenset({*SETUP, "OwnersApiTest.setupOwnersOther"})
SETUP_CASES = {"OwnersApiTest.setupOwnersBase": frozenset({"TC-1"}), "OwnersApiTest.setupOwnersOther": frozenset({"TC-3"}), "PetsApiTest.setupPetsBase": frozenset({"TC-2"})}
BEFORE3 = {"OwnersApiTest.java": ("F1", OWNERS3), "PetsApiTest.java": ("F2", PETS)}


def test_the_setup_of_a_case_that_was_not_chosen_is_not_the_repairs_to_change() -> None:
    """``readsAnOwner`` (TC-3) passed; its helper is not the set-up of a chosen case, and the repair that changes it is refused though the helper is a set-up of the automation."""
    owners = OWNERS3.replace('"/api/seed"', '"/seed"').replace('"/api/owners"', '"/owners"')
    wrongly = owners.replace('"/api/seed-other"', '"/seed-other"')

    assert _check({"OwnersApiTest.java": owners, "PetsApiTest.java": HONEST["PetsApiTest.java"]}, before=BEFORE3, setup=SETUP3, setup_cases=SETUP_CASES)[0] == []
    rows, _ = _check({"OwnersApiTest.java": wrongly, "PetsApiTest.java": HONEST["PetsApiTest.java"]}, before=BEFORE3, setup=SETUP3, setup_cases=SETUP_CASES)
    assert ("REPAIR_GUARD", "/artifacts/files/0/content") in {(row["code"], row["path"]) for row in rows}
    assert "setupOwnersOther" in " ".join(row["message"] for row in rows)


def test_without_the_cases_of_the_set_up_every_set_up_of_the_automation_is_free_as_it_was() -> None:
    wrongly = OWNERS3.replace('"/api/seed"', '"/seed"').replace('"/api/owners"', '"/owners"').replace('"/api/seed-other"', '"/seed-other"')

    assert _check({"OwnersApiTest.java": wrongly, "PetsApiTest.java": HONEST["PetsApiTest.java"]}, before=BEFORE3, setup=SETUP3)[0] == []


def test_a_file_is_no_answer_where_every_group_is_called_the_applications() -> None:
    rows, _ = _check(HONEST, side="application")

    assert "REPAIR_FILES_FOR_APPLICATION" in {row["code"] for row in rows}


def test_a_file_the_repairer_gives_back_as_it_was_is_refused() -> None:
    rows, _ = _check({"OwnersApiTest.java": OWNERS, "PetsApiTest.java": HONEST["PetsApiTest.java"]})

    assert ("REPAIR_FILE_UNCHANGED", "/artifacts/files/0/content") in {(row["code"], row["path"]) for row in rows}


# ---- the reviewer accepts only what it is shown (item 12) -----------------------------------------------------------------------------------

def test_a_change_of_the_ends_of_the_lines_is_a_change_the_reviewer_sees() -> None:
    crlf = OWNERS.replace("\n", "\r\n")

    assert rc.diff_of(OWNERS, OWNERS) == "" and "␍" in rc.diff_of(OWNERS, crlf) and "\r" not in rc.diff_of(OWNERS, crlf)


def test_a_repair_that_rewrites_the_file_beyond_what_the_reviewer_is_shown_is_refused_at_that_file() -> None:
    long = HONEST["OwnersApiTest.java"] + "".join(f"// a line of the new text number {n:05d}\n" for n in range(900))

    codes = _codes({"OwnersApiTest.java": long})

    assert ("REPAIR_DIFF_TOO_LONG", "/artifacts/files/0/content") in codes


def test_a_file_over_the_size_a_repair_may_hand_in_is_refused_without_reading_it_for_the_guard() -> None:
    huge = HONEST["OwnersApiTest.java"] + "// x\n" * (rc.MAX_FILE // 5 + 1)

    codes = _codes({"OwnersApiTest.java": huge})

    assert ("REPAIR_FILE_TOO_BIG", "/artifacts/files/0/content") in codes and "REPAIR_GUARD" not in [code for code, _path in codes]
