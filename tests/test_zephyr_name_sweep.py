"""C9, round 2 (P-2): the prefix is a pure function of the template.  Every template the check accepts gives a name with no field left in it, a second pass changes
nothing, and the name with an old code, passed again with the new one, is the name made with the new one at once (no code found now: it stays as it is)."""
from __future__ import annotations

import itertools

import pytest

from tools.skillsrc_manifest import name_template_problem
from tools.test_case_projections import _prefixed_title

TEMPLATES = [
    "{система} {требование} — {название}", "{требование} {название}", "[{требование}]{название}", "[{требование}] {название}", "{название} ({требование})",
    "{название}[{требование}]", "{система}: {название} [{требование}]", "{название} — {система}", "({система}){название}", "{система}/{требование} — {название}",
    "{система} {название}", "{название}", "{система}{требование} {название}", "{требование}{система} {название}",
    "{название} — {система} {требование}", "{название} {требование} {требование}", "{требование} {требование} {название}", "x{требование}x {название}", "{система} ({требование}, {система}) {название}", "{требование}. {название} [{требование}]",
]
CODES = ["REQ-7", "3.1", "FR-3.1", "G01.", None]
TITLES = ["Проверка суммы", "Ввод 5 значений"]
PAIRS = [(old, new) for old, new in itertools.product(CODES, CODES)]


def _made(template: str, code: str | None, title: str) -> str:
    """The name the case with this title and the code its requirement has (none: ``None``) gets by the template; the codes are as ``_requirement_codes`` gives them (no mark at the end)."""
    return _prefixed_title({"case_id": "TC-1", "title": title}, (template, "Заказы"), (code or "").rstrip("."), [])


def test_every_template_of_the_sweep_is_accepted_by_the_check() -> None:
    assert [template for template in TEMPLATES if name_template_problem(template, "Заказы")] == []


@pytest.mark.parametrize("template", TEMPLATES)
def test_no_field_is_left_in_a_name_and_a_second_pass_changes_nothing(template: str) -> None:
    for code, title in itertools.product(CODES, TITLES):
        once = _made(template, code, title)
        assert "{" not in once and "}" not in once, (template, code, once)
        assert _made(template, code, once) == once, (template, code, title, once)


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_name_with_an_old_code_passed_with_a_new_one_is_the_name_made_with_it_at_once(template: str) -> None:
    for (old, new), title in itertools.product(PAIRS, TITLES):
        made = _made(template, old, title)
        assert _made(template, new, made) == (_made(template, new, title) if new else made), (template, old, new, title, made)


@pytest.mark.parametrize("template", ["{требование}{название}", "{название}{требование}", "{система} {требование}{название}"])
def test_a_code_that_touches_the_title_cannot_be_told_from_it_and_the_check_refuses_it(template: str) -> None:
    assert name_template_problem(template, "Заказы") is not None
