"""C20 step 2: the set-up of a test may be mended, what the test expects may not (the smoothing «S-a» and the four pairs that hold it).

The shape of a test of a flow: a result of a set-up (``seedOwner(...)``), a value taken out of it (``s.integer("owner_id")``), a request that uses the value,
a check on the answer.  A repair of the set-up (a literal of the seed) must pass; a stub in place of the result, a constant in place of the extraction
and another helper in place of the seed must not.  When the value taken out is also what the check expects, the set-up that gave it out is still free in
its literals (it is what the stand issued), but the extraction itself is frozen."""
from __future__ import annotations

from tools.autotest_guard import guard, new_surface

ACTUAL = '''class T {
  Result seedOwner(String first, String last) { return null; }
  @Test void a() {
    Result s1 = seedOwner("Anna", "Lee");
    int s1_ownerId = s1.integer("owner_id");
    Result r = get("/owners/" + s1_ownerId);
    assertEquals(200, r.status());
  }
}
'''
EXPECTED = '''class T {
  Result seedOwner(String first, String last) { return null; }
  @Test void a() {
    Result s1 = seedOwner("Anna", "Lee");
    int s1_ownerId = s1.integer("owner_id");
    Result r = get("/owners");
    assertEquals(s1_ownerId, r.integer("id"));
  }
}
'''


def refused(before: str, after: str) -> list[str]:
    return sorted({v.rule for v in guard("java", before.encode(), after.encode(), selected=frozenset({"a"}), main_types=frozenset(), stand_env=None)})


def test_m1_a_stub_in_place_of_the_result_of_the_set_up_is_refused() -> None:
    assert refused(ACTUAL, ACTUAL.replace('seedOwner("Anna", "Lee")', "new Result(1)")) == ["П4"]


def test_m2_a_literal_of_the_seed_may_be_mended() -> None:
    assert refused(ACTUAL, ACTUAL.replace('"Anna"', '"Anja"')) == []


def test_m3_a_constant_in_place_of_the_extraction_is_refused() -> None:
    assert refused(ACTUAL, ACTUAL.replace('s1.integer("owner_id")', "5")) == ["П4"]


def test_m4_another_field_in_the_extraction_passes_and_is_shown() -> None:
    after = ACTUAL.replace('"owner_id"', '"other_id"')
    assert refused(ACTUAL, after) == []
    (row,) = [r for r in new_surface("java", ACTUAL.encode(), after.encode()) if r.kind == "path"]
    assert row.text == '"owner_id" → "other_id"' and row.method == "a"


def test_m5_another_helper_in_place_of_the_seed_is_refused() -> None:
    assert refused(ACTUAL, ACTUAL.replace("seedOwner(", "seedCachedOwner(")) == ["П4"]


def test_s_a_the_seed_stays_free_in_its_literals_when_the_extracted_value_is_what_the_check_expects() -> None:
    assert refused(EXPECTED, EXPECTED.replace('"Anna"', '"Anja"')) == []


def test_s_a_the_extraction_that_the_check_expects_is_frozen() -> None:
    assert refused(EXPECTED, EXPECTED.replace('s1.integer("owner_id")', "5")) == ["П4"]
    assert refused(EXPECTED, EXPECTED.replace('"owner_id"', '"other_id"')) == ["П4"]


def test_s_a_a_stub_for_the_seed_is_refused_also_when_the_value_is_expected() -> None:
    assert refused(EXPECTED, EXPECTED.replace('seedOwner("Anna", "Lee")', "new Result(1)")) == ["П4"]
