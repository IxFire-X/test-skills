"""C9: the prefix of the name of a case (system and requirement code of the team's document) in the Zephyr CSV of profile v7 — and the receipt that carries the setting."""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest

from tests.test_requirement_traceability import canonical_fixture

V6, V7 = "zephyr-scale-step-row-24-v6", "zephyr-scale-step-row-24-v7"
TEMPLATE = "{система} {требование} — {название}"
NAMING = (TEMPLATE, "Заказы")


def _document(code: str | None = "REQ-7", *, title: str | None = None, key: str | None = None) -> dict[str, Any]:
    document = copy.deepcopy(canonical_fixture())
    if code:
        document["source_requirements"][0]["text"] = f"{code} " + document["source_requirements"][0]["text"]
    case = document["test_cases"][0]
    case["title"] = title or case["title"]
    if key:
        case["management"]["external_keys"] = {"zephyr_scale": key}
    return document


def _record(document: dict[str, Any], naming: tuple[str, str] | None) -> dict[str, str]:
    from tools.case_projections import render_zephyr_csv

    rows = list(csv.reader(io.StringIO(render_zephyr_csv(document, V7, naming=naming).payload.decode("utf-8-sig"), newline="")))
    return dict(zip(rows[0], rows[1]))


def _name(document: dict[str, Any], naming: tuple[str, str] | None = NAMING) -> str:
    return _record(document, naming)["Name"]


def test_the_name_has_the_system_and_the_code_before_its_essence() -> None:
    document = _document()
    assert _name(document) == "Заказы REQ-7 — " + document["test_cases"][0]["title"]


def test_without_a_setting_the_name_is_the_title() -> None:
    document = _document()
    assert _name(document, None) == document["test_cases"][0]["title"]


def test_only_the_name_column_changes_with_a_setting() -> None:
    document = _document()
    old, new = _record(document, None), _record(document, NAMING)
    assert {column for column in old if old[column] != new[column]} == {"Name"}


def test_coverage_of_issues_is_not_filled_by_the_code_of_the_requirement() -> None:  # D16: the links of a case are the person's, the package does not make them
    record = _record(_document(), NAMING)
    assert record["Coverage (Issues)"] == record["Coverage (Pages)"] == ""


def test_the_internal_number_of_the_package_is_never_the_code() -> None:
    document = _document(None)
    name = _name(document)
    assert name == "Заказы — " + document["test_cases"][0]["title"] and "CREQ" not in name and "SREQ" not in name


def test_the_code_is_the_first_one_among_the_requirements_of_the_case_in_their_order() -> None:
    document = _document(None)
    document["source_requirements"][1]["text"] = "3.1 " + document["source_requirements"][1]["text"]
    assert _name(document).startswith("Заказы 3.1 — ")


def test_a_template_word_without_its_value_drops_and_so_does_a_prefix_left_with_nothing() -> None:
    document = _document(None)
    title = document["test_cases"][0]["title"]
    assert _name(document, ("{требование} — {название}", "Заказы")) == title
    assert _name(document, ("[{требование}] {название}", "Заказы")) == title
    assert _name(_document(), ("[{требование}] {название}", "Заказы")) == "[REQ-7] " + title


def test_a_case_with_a_key_keeps_its_name() -> None:
    document = _document(key="PC-T1")
    assert _name(document) == document["test_cases"][0]["title"]


def test_the_code_of_the_first_requirement_of_the_case_wins_over_a_later_one() -> None:
    document = _document()  # REQ-7 on the first source requirement, 3.1 on the second; each canonical requirement has its own source (the ids of a case follow their display order)
    document["source_requirements"][1]["text"] = "3.1 " + document["source_requirements"][1]["text"]
    for row, canonical in zip(document["source_to_canonical_mappings"], ("CREQ-batch-a-001", "CREQ-batch-a-002")):
        row["canonical_requirement_ids"] = [canonical]
    assert _name(document).startswith("Заказы REQ-7 — ")


def test_the_name_is_set_by_v7_only() -> None:
    from tools.case_projections import render_zephyr_csv

    with pytest.raises(ValueError, match="NAME_TEMPLATE_PROFILE"):
        render_zephyr_csv(_document(), V6, naming=NAMING)


def test_without_a_setting_no_code_of_a_requirement_is_looked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import case_projections as projections

    def not_called(_document: dict[str, Any]) -> None:
        raise AssertionError("the codes are read for a project without the setting")

    monkeypatch.setattr(projections, "_requirement_codes", not_called)
    assert _name(_document(), None) == _document()["test_cases"][0]["title"]


def test_a_title_that_already_starts_with_the_prefix_is_not_prefixed_again() -> None:
    document = _document(title="Заказы REQ-7 — Проверка суммы")
    assert _name(document) == "Заказы REQ-7 — Проверка суммы"


def test_a_csv_read_back_through_cases_keeps_its_name_and_its_labels_when_it_is_written_again() -> None:
    from tools.case_projections import render_zephyr_csv
    from tools.cases_import import parse_zephyr_csv

    document = _document()
    document["test_cases"][0]["technique"] = "BVA"
    document["test_cases"][0]["management"]["labels"] = ["smoke"]
    first = render_zephyr_csv(document, V7, NAMING).payload
    [read] = parse_zephyr_csv(first)
    assert read["management"]["labels"] == ["smoke", "граничные-значения"] and read["title"].startswith("Заказы REQ-7 — ")  # read as before: one label, the name as it stands
    document["test_cases"][0]["title"], document["test_cases"][0]["management"]["labels"] = read["title"], read["management"]["labels"]  # what the person's CSV hands back
    assert render_zephyr_csv(document, V7, NAMING).payload == first


def test_a_name_over_the_limit_of_zephyr_loses_the_prefix_and_says_so() -> None:
    from tools.case_projections import render_zephyr_csv

    document = _document(title="я" * 250)
    projection = render_zephyr_csv(document, V7, naming=NAMING)
    assert _name(document) == "я" * 250 and any(line.startswith("ZEPHYR_NAME_TOO_LONG: case_id=") for line in projection.warnings)


def test_a_name_of_exactly_255_signs_keeps_its_prefix_and_one_more_loses_it() -> None:
    head = "Заказы REQ-7 — "
    assert _name(_document(title="я" * (255 - len(head)))) == head + "я" * (255 - len(head))
    assert _name(_document(title="я" * (256 - len(head)))) == "я" * (256 - len(head))


def test_a_code_on_a_later_line_of_a_requirement_is_not_its_code() -> None:
    document = _document(None)
    document["source_requirements"][0]["text"] = "Каталог товаров\nREQ-9 строка внутри требования"
    assert _name(document) == "Заказы — " + document["test_cases"][0]["title"]


@pytest.mark.parametrize("system", ["=SUM(1)", "@SUM(1)", "+1", "-1"])
def test_a_system_that_starts_like_a_formula_is_quoted_as_every_cell_is(system: str) -> None:
    assert _name(_document(), ("{система} {требование} — {название}", system)).startswith("'" + system)


def test_a_password_in_the_system_is_hidden_before_it_reaches_the_name() -> None:
    document = _document()
    name = _name(document, (TEMPLATE, "Заказы password = Zq9xK2mWp1"))
    assert "Zq9xK2mWp1" not in name and name.endswith(document["test_cases"][0]["title"])


def test_a_password_in_the_code_of_a_requirement_is_hidden_too(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import build_context

    document = _document()
    monkeypatch.setattr(build_context, "document_labels", lambda _text: ["password=Zq9xK2mWp1"])
    assert "Zq9xK2mWp1" not in _name(document)


# --- the receipt carries the setting ------------------------------------------------------------------------------------

def test_the_receipt_and_the_bundle_know_the_setting(tmp_path: Path) -> None:
    from tools.publish_test_case_bundle import BundleMismatchError, planned_receipt, publish_bundle, verify_bundle

    document = _document()
    receipt = publish_bundle(document, tmp_path, naming=NAMING)
    assert receipt.naming == NAMING and receipt.csv_profile == V7
    assert verify_bundle(document, tmp_path, naming=NAMING) == receipt == planned_receipt(document, tmp_path, naming=NAMING)
    assert b"REQ-7" in Path(receipt.csv_path).read_bytes()
    with pytest.raises(BundleMismatchError):
        verify_bundle(document, tmp_path)


def test_a_receipt_without_a_setting_has_the_json_it_always_had(tmp_path: Path) -> None:
    from tools.orchestrate_test_case_revision import _receipt_json
    from tools.publish_test_case_bundle import publish_bundle

    plain, named = (_receipt_json(publish_bundle(_document(), tmp_path / name, naming=naming)) for name, naming in (("a", None), ("b", NAMING)))
    assert plain is not None and named is not None
    assert "naming" not in plain and named["naming"] == {"template": TEMPLATE, "system": "Заказы"}


def test_the_effective_receipt_keeps_the_setting_and_reads_back_as_it_was(tmp_path: Path) -> None:
    from tests.helpers_review import effective_bundle, published_reviewer_ledger
    from tests.helpers_run import new_run
    from tools import pilot_state

    run_root, attempt_id = new_run(tmp_path)
    document = _document()
    bundle = {**effective_bundle(document), "csv_profile": V7, "naming": {"template": TEMPLATE, "system": "Заказы"}}
    pilot_state.publish_effective_canonical(run_root, attempt_id, document, bundle, published_reviewer_ledger(run_root, attempt_id, document))
    assert pilot_state.read_effective_canonical(run_root, attempt_id)["effective_bundle_receipt"] == bundle


@pytest.mark.parametrize("naming", [{"template": TEMPLATE}, {"template": 5, "system": "Заказы"}, {"template": TEMPLATE, "system": "Заказы", "more": "x"}, "Заказы"], ids=["no system", "a number", "a third key", "a string"])
def test_the_effective_receipt_with_a_setting_of_another_shape_is_not_one(tmp_path: Path, naming: Any) -> None:
    from tests.helpers_review import effective_bundle, published_reviewer_ledger
    from tests.helpers_run import new_run
    from tools import pilot_state

    run_root, attempt_id = new_run(tmp_path)
    document = _document()
    bundle = {**effective_bundle(document), "csv_profile": V7, "naming": naming}
    with pytest.raises(ValueError):
        pilot_state.publish_effective_canonical(run_root, attempt_id, document, bundle, published_reviewer_ledger(run_root, attempt_id, document))
        pilot_state.read_effective_canonical(run_root, attempt_id)


# --- round 2: the pieces next to the title, the prefix known again, the kinds of labels, the length of the cell --------------

def test_a_field_next_to_the_title_is_filled_or_drops_with_its_piece() -> None:
    title = _document()["test_cases"][0]["title"]
    assert _name(_document(), ("[{требование}]{название}", "")) == "[REQ-7]" + title
    assert _name(_document(None), ("[{требование}]{название}", "")) == title
    assert _name(_document(None), ("{система} [{требование}]{название}", "Заказы")) == "Заказы " + title
    assert _name(_document(), ("{название}[{требование}]", "")) == title + "[REQ-7]"
    assert _name(_document(None), ("{название}[{требование}]", "")) == title
    assert _name(_document(None), ("{название}[{требование}] ({система})", "Заказы")) == title + " (Заказы)"  # the piece that dropped leaves the blank before the next word


@pytest.mark.parametrize(("title", "code", "name"), [
    ("Заказы — Проверка", "REQ-7", "Заказы REQ-7 — Проверка"),  # made where no code was found, the code is found now
    ("Заказы 3.1 — Проверка", "REQ-7", "Заказы REQ-7 — Проверка"),  # the code of the requirement changed
    ("Заказы 3.1 — Проверка", None, "Заказы 3.1 — Проверка"),  # no code now: the name stays as it is
    ("Заказы REQ-7 — Проверка", "REQ-7", "Заказы REQ-7 — Проверка"),
    ("Заказы онлайн — Проверка", "REQ-7", "Заказы REQ-7 — Заказы онлайн — Проверка"),  # a word that is no label is no prefix
    ("Склад REQ-7 — Проверка", "REQ-7", "Заказы REQ-7 — Склад REQ-7 — Проверка"),  # the system itself was changed: the old prefix stays
])
def test_a_prefix_of_this_template_is_known_by_any_label_in_the_place_of_the_code_or_none(title: str, code: str | None, name: str) -> None:
    assert _name(_document(code, title=title)) == name


@pytest.mark.parametrize(("template", "code", "title", "name"), [
    ("{требование} {название}", "REQ-7", "UTF-8 имя файла сохраняется", "REQ-7 UTF-8 имя файла сохраняется"),
    ("{требование} {название}", "3.1", "2.5 МБ файл загружается", "3.1 2.5 МБ файл загружается"),
    ("{название} {требование}", "REQ-7", "Загрузка файла в UTF-8", "Загрузка файла в UTF-8 REQ-7"),
    ("{название} {требование}", "3.1", "Оплата до 2.5", "Оплата до 2.5 3.1"),
], ids=["head: a standard in the title", "head: a size in the title", "tail: a standard at its end", "tail: a number at its end"])
def test_where_only_the_code_stands_beside_the_title_a_label_of_the_title_is_part_of_it(template: str, code: str, title: str, name: str) -> None:
    from tools.case_projections import _prefixed_title

    assert _prefixed_title({"case_id": "TC-1", "title": title}, (template, ""), code, []) == name


def test_where_only_the_code_stands_beside_the_title_only_the_code_found_now_is_known() -> None:
    from tools.case_projections import _prefixed_title

    once = lambda template, code, title: _prefixed_title({"case_id": "TC-1", "title": title}, (template, ""), code, [])  # noqa: E731 - one call, two templates
    assert once("{требование} {название}", "REQ-7", "Имя") == "REQ-7 Имя" and once("{требование} {название}", "REQ-7", "REQ-7 Имя") == "REQ-7 Имя"
    assert once("{требование} {название}", "REQ-5", "REQ-7 Имя") == "REQ-5 REQ-7 Имя"  # the old code is seen beside the new one, nothing is lost quietly
    assert once("{название} {требование}", "REQ-5", "Имя REQ-7") == "Имя REQ-7 REQ-5"
    assert once("{требование} {название}", "", "REQ-7 Имя") == "REQ-7 Имя"


def _sources(*texts: str) -> dict[str, Any]:
    """The part of a document the readers of the codes look at: each source requirement is of its own canonical one."""
    return {"source_requirements": [{"source_requirement_id": f"S{n}", "text": text} for n, text in enumerate(texts)],
            "source_to_canonical_mappings": [{"source_requirement_id": f"S{n}", "canonical_requirement_ids": [f"C{n}"]} for n in range(len(texts))]}


def test_a_single_label_of_another_kind_than_the_numbering_of_the_document_is_no_code() -> None:
    from tools.case_projections import _requirement_codes

    code = _requirement_codes(_sources("REQ-1 a", "REQ-2 b", "UTF-8 c", "1.5 d"))
    assert [code({"requirement_ids": [f"C{n}"]}) for n in range(4)] == ["REQ-1", "REQ-2", "", ""]
    sections = _requirement_codes(_sources("1.1 a", "1.2 b", "REQ-7 c"))
    assert [sections({"requirement_ids": [f"C{n}"]}) for n in range(3)] == ["1.1", "1.2", ""]
    numbers = _requirement_codes(_sources("REQ-1 a", "REQ-2 b", "1.5 c", "2.5 d"))  # two of the numbers of sections are a numbering of their own kind
    assert [numbers({"requirement_ids": [f"C{n}"]}) for n in range(4)] == ["REQ-1", "REQ-2", "1.5", "2.5"]
    again = _requirement_codes(_sources("REQ-7 a", "REQ-7 b", "UTF-8 c"))  # one label twice is one label: no numbering
    assert [again({"requirement_ids": [f"C{n}"]}) for n in range(3)] == ["REQ-7", "REQ-7", "UTF-8"]


def test_a_document_without_a_numbering_keeps_the_labels_it_has() -> None:
    from tools.case_projections import _requirement_codes

    assert _requirement_codes(_sources("REQ-7 a"))({"requirement_ids": ["C0"]}) == "REQ-7"
    two = _requirement_codes(_sources("REQ-7 a", "3.1 b"))
    assert [two({"requirement_ids": [f"C{n}"]}) for n in range(2)] == ["REQ-7", "3.1"]


def test_a_title_that_is_the_whole_prefix_twice_is_a_title_not_a_prefix() -> None:
    from tools.case_projections import _prefixed_title

    made = _prefixed_title({"case_id": "TC-1", "title": "REQ-7 REQ-7"}, ("{требование} {название} {требование}", ""), "REQ-7", [])
    assert made == "REQ-7 REQ-7 REQ-7 REQ-7"  # the head and the tail would overlap in it: nothing of it is cut away


def test_the_length_of_a_name_is_the_length_of_its_cell() -> None:
    title = "я" * (255 - len("=ERP REQ-7 — "))  # with an apostrophe in front, the cell of the system «=ERP» is one sign longer than its text
    assert _name(_document(title=title), (TEMPLATE, "ERP")) == "ERP REQ-7 — " + title
    assert _name(_document(title=title), (TEMPLATE, "=ERP")) == title


# --- the file is rebuilt from the receipt, not from the setting of today -------------------------------------------------

def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _receipt_of(document: dict[str, Any], profile: str, naming: tuple[str, str] | None) -> dict[str, Any]:
    """The receipt a publication of *document* in *profile* gives: its profile, its digests and, when there is a setting, the setting."""
    from tests.test_sections import _real_bundle
    from tools.publish_test_case_bundle import build_bundle

    bundle = build_bundle(document, profile, naming=naming)
    receipt = {**_real_bundle(document), "csv_profile": profile, "preview_sha256": _digest(bundle.preview_bytes), "csv_sha256": _digest(bundle.csv_bytes)}
    return {**receipt, "naming": {"template": naming[0], "system": naming[1]}} if naming else receipt


def _published_run(project: Path, capsys: pytest.CaptureFixture[str], profile: str, naming: tuple[str, str] | None) -> Path:
    from unittest import mock

    from tests.test_finish import _cases_only_effective, _finish
    from tools import pilot_state
    from tools.publish_test_case_bundle import publish_bundle

    with mock.patch("tests.helpers_review.effective_bundle", lambda document: _receipt_of(document, profile, naming)):
        run_root, attempt_id = _cases_only_effective(project)
    publish_bundle(pilot_state.read_effective_canonical(run_root, attempt_id)["document"], run_root / "published", profile, naming=naming)
    _finish(project, run_root, capsys)
    return run_root


def _skillsrc_projection(project: Path, **zephyr: Any) -> None:
    path = project / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["projection"] = {"zephyr": zephyr}
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize(("profile", "naming", "zephyr", "prefixed"), [
    (V7, NAMING, {}, True),
    (V7, NAMING, {"name_template": "[{система}] {название}", "system": "Другая"}, True),
    (V6, None, {"name_template": "[{система}] {название}", "system": "Другая"}, False),
])
def test_a_set_is_assembled_and_exported_from_its_receipt_whatever_the_setting_is_now(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], profile: str, naming: tuple[str, str] | None, zephyr: dict[str, str], prefixed: bool) -> None:
    from tests.test_zephyr_template import _template_in
    from tools.assemble_sections import assemble
    from tools.zephyr_template_export import export_import_csv

    run_root = _published_run(tmp_path, capsys, profile, naming)
    bundle = next((run_root / "published").glob("*.zephyr-scale.csv"))
    _template_in(tmp_path)
    _skillsrc_projection(tmp_path, template="zephyr/stubs.csv", **zephyr)
    assert ("Заказы — " in bundle.read_text(encoding="utf-8-sig")) is prefixed
    result = export_import_csv(tmp_path, run_root.name, bundle)
    assert Path(assemble(tmp_path, [run_root.name])["output"]).read_bytes() == Path(result["output"]).read_bytes()  # one file of one run, with the fields of the template
    assert result["status"] == "ok" and ("Заказы — " in Path(result["output"]).read_text(encoding="utf-8-sig")) is prefixed


# --- a whole run: the setting is read where the set is published, and kept ------------------------------------------------

SETTING = {"name_template": "{система} — {название}", "system": "Заказы"}


@pytest.mark.parametrize("rounds", [0, 1])
def test_a_run_of_a_project_with_the_setting_publishes_the_prefix_and_the_receipt_keeps_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], rounds: int) -> None:
    from tests.test_restored_cases import CSV, _cases, _published, _rejected
    from tools.accepted_set import read_effective_canonical

    run = _rejected(tmp_path, monkeypatch, capsys, 2, rounds=rounds, zephyr=SETTING)  # the case with no Key is rejected and comes back as the person had it; PC-T1 is unchanged and stays in Zephyr
    titles = [case["title"] for case in _cases(_published(run).read_bytes())]
    assert len(titles) == 2 and titles[-1] == [case["title"] for case in _cases(CSV.encode("utf-8"))][1] and all(title.startswith("Заказы — ") for title in titles[:-1])
    receipt = read_effective_canonical(run["root"], run["attempt_id"])["effective_bundle_receipt"]
    assert receipt["csv_profile"] == V7 and receipt["naming"] == {"template": SETTING["name_template"], "system": "Заказы"}


def test_the_set_of_such_a_run_is_exported_by_its_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_restored_cases import _export, _rejected

    run = _rejected(tmp_path, monkeypatch, capsys, 1, profile="cases-only-v1", zephyr=SETTING)
    bundle, export = _export(run, capsys)
    result = export(run["project"], run["root"].name, bundle)
    assert result["status"] == "ok" and "Заказы — " in Path(result["output"]).read_text(encoding="utf-8-sig")
