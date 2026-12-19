"""C9: the setting of the name of a case in ``.skillsrc`` (``projection.zephyr.name_template`` and ``system``): off by default, a clear refusal in ``ready`` and ``scan``."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools.ready import check_skillsrc
from tools.skillsrc_manifest import SkillsrcError, parse_skillsrc_bytes

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "projects" / "python-pytest" / ".skillsrc"
TEMPLATE = "{система} {требование} — {название}"
KNOWN = "можно {система}, {требование}, {название}"
BAD = [
    ("{система} {модуль} — {название}", "поле «{модуль}» в шаблоне названия неизвестно; " + KNOWN + ", и {название} нужно ровно одно"),
    ("{система} {требование}", "в шаблоне названия должно быть ровно одно {название}"),
    ("{название} {название}", "в шаблоне названия должно быть ровно одно {название}"),
    ("{система {название}", "в шаблоне названия «{» и «}» стоят только в полях: " + KNOWN),
    ("{требование}{название}", "в шаблоне названия {требование} и {название} не должны стоять вплотную: между ними нужен пробел или знак"),
    ("{название}{требование}", "в шаблоне названия {требование} и {название} не должны стоять вплотную: между ними нужен пробел или знак"),
    ("{система} — {название}", "в шаблоне есть {система}, а projection.zephyr.system не задан: впишите название системы так, как его пишет ваша команда"),
]


def _project(tmp_path: Path, **zephyr: str) -> Path:
    """A project of the fixtures with its documents and a ``.skillsrc`` that holds *zephyr* under ``projection``."""
    project = tmp_path / "project"
    shutil.copytree(FIXTURE.parent, project, ignore=shutil.ignore_patterns(".skillsrc"))
    (project / "docs").mkdir(exist_ok=True)
    (project / "docs" / "req.md").write_text("# Требования\n\nR1. Сложение двух чисел.\n", encoding="utf-8")
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if zephyr:
        document["projection"] = {"zephyr": zephyr}
    (project / ".skillsrc").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return project


def test_a_project_without_the_setting_has_none(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    assert name_setting(_project(tmp_path)) is None
    assert name_setting(_project(tmp_path / "other", template="zephyr/stubs.csv")) is None


def test_the_template_and_the_system_are_read(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    assert name_setting(_project(tmp_path, name_template=TEMPLATE, system="Заказы")) == (TEMPLATE, "Заказы")


def test_a_template_without_the_system_field_needs_no_system(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    assert name_setting(_project(tmp_path, name_template="{требование}: {название}", system="Заказы")) == ("{требование}: {название}", "")  # the system the template does not use is not kept


@pytest.mark.parametrize(("template", "cause"), BAD)
def test_a_template_with_a_fault_is_refused_by_the_reader_with_the_cause_and_a_fix(tmp_path: Path, template: str, cause: str) -> None:
    project = _project(tmp_path, name_template=template)
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes((project / ".skillsrc").read_bytes(), project=project)
    assert caught.value.code == "schema_invalid" and "projection.zephyr.name_template: " + cause in str(caught.value) and cause in caught.value.fix


@pytest.mark.parametrize(("template", "cause"), BAD[:2])
def test_ready_stops_on_it_and_says_the_cause(tmp_path: Path, template: str, cause: str) -> None:
    row = check_skillsrc(_project(tmp_path, name_template=template))[0]
    assert row["level"] == "STOP" and cause in row["message"] and cause in row["fix"]


def test_scan_refuses_it_with_the_cause_and_makes_no_run(tmp_path: Path) -> None:
    project = _project(tmp_path, name_template=BAD[0][0])
    done = subprocess.run([sys.executable, "-m", "tools.run_pipeline", "scan", "--project", str(project), "--docs", "docs/req.md", "--profile", "cases-only-v1"], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"})
    out = json.loads(done.stdout)
    assert done.returncode == 2 and out["code"] == "schema_invalid" and BAD[0][1] in out["message"] and BAD[0][1] in out["fix"]
    assert not (project / ".pilot-runs").exists()


def test_a_value_in_the_braces_is_never_printed(tmp_path: Path) -> None:
    project = _project(tmp_path, name_template="{password = Zq9xK2mWp1} {название}")
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes((project / ".skillsrc").read_bytes(), project=project)
    assert "Zq9xK2mWp1" not in str(caught.value) + caught.value.fix


def test_the_schema_refuses_a_key_it_does_not_know(tmp_path: Path) -> None:
    project = _project(tmp_path, naming="x")
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes((project / ".skillsrc").read_bytes(), project=project)
    assert caught.value.code == "schema_invalid"


@pytest.mark.parametrize(("zephyr", "expected"), [
    ({"name_template": None}, None), ({"name_template": ""}, None), ({"name_template": " \t\n "}, None),
    ({"name_template": "{название}", "system": None}, ("{название}", "")), ({"name_template": "{название}", "system": ""}, ("{название}", "")),
], ids=["null", "empty", "blanks", "null system", "empty system"])
def test_an_empty_or_null_setting_is_off_not_a_refusal(tmp_path: Path, zephyr: dict[str, str | None], expected: tuple[str, str] | None) -> None:
    from tools.skillsrc_manifest import name_setting

    assert name_setting(_project(tmp_path, **zephyr)) == expected


def test_the_length_of_the_setting_is_counted_after_the_blanks_collapse(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    assert name_setting(_project(tmp_path, name_template="{название}" + " " * 10 + "x" * 109)) == ("{название} " + "x" * 109, "")  # 129 signs in the file, 120 in the setting


def test_blanks_at_the_edges_and_inside_are_one_space(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    assert name_setting(_project(tmp_path, name_template=" {система}\t—\n{название} ", system="  Заказы \n онлайн ")) == ("{система} — {название}", "Заказы онлайн")


@pytest.mark.parametrize(("zephyr", "field"), [
    ({"name_template": 5}, "name_template"), ({"name_template": "{название}" + "x" * 111}, "name_template"),
    ({"name_template": "{система} {название}", "system": 5}, "system"), ({"name_template": "{система} {название}", "system": "x" * 41}, "system"),
    ({"name_template": "{система} {название}", "system": "Заказы {x}"}, "system"), ({"name_template": "{название}", "system": ["a"]}, "system"),
], ids=["a number", "too long", "system a number", "system too long", "system with braces", "system a list"])
def test_a_refusal_of_the_setting_names_its_field_and_never_says_to_rename_the_file(tmp_path: Path, zephyr: dict[str, object], field: str) -> None:
    project, field = _project(tmp_path, **zephyr), "projection.zephyr." + field
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes((project / ".skillsrc").read_bytes(), project=project)
    assert caught.value.code == "schema_invalid" and field in str(caught.value) and field in caught.value.fix
    assert ".bak" not in caught.value.fix and "init_skillsrc" not in caught.value.fix
    row = check_skillsrc(project)[0]
    assert row["level"] == "STOP" and field in row["message"] and ".bak" not in row["fix"]


def test_the_limits_of_the_template_and_of_the_system_are_inclusive(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    template = "{система}" + "x" * 101 + "{название}"
    assert name_setting(_project(tmp_path, name_template=template, system="я" * 40)) == (template, "я" * 40)


def test_the_example_of_the_how_to_is_a_setting_the_reader_takes(tmp_path: Path) -> None:
    from tools.skillsrc_manifest import name_setting

    text = (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    start = text.index('"projection": {"zephyr": {"name_template"')
    example = json.loads("{" + text[start:text.index("}}", start) + 2] + "}")["projection"]["zephyr"]
    assert name_setting(_project(tmp_path, **example)) == (example["name_template"], example["system"])


def _read_by_a_run(project: Path):
    from tests.helpers_run import AUTHORIZATION, create_run
    from tools.orchestrate_test_case_revision import _naming

    return _naming(Path(create_run(project, "cases-only-v1", AUTHORIZATION)["run_root"]))  # the place where a publication reads the setting for the receipt of its set: of a run, before its scan froze the file


def test_a_password_in_the_setting_is_hidden_where_it_is_read_and_so_is_not_in_the_receipt(tmp_path: Path) -> None:
    from tools.orchestrate_test_case_revision import _naming_json

    naming = _read_by_a_run(_project(tmp_path, name_template="{система} {название} password = Zq9xK2mWp1", system="Заказы password = Zq9xK2mWp1"))
    assert naming is not None and "Zq9xK2mWp1" not in json.dumps(_naming_json(naming), ensure_ascii=False)
    assert naming[0].startswith("{система} {название} password = ") and naming[1].startswith("Заказы password = ")


def test_a_template_the_mask_ate_the_title_from_is_refused_without_the_value(tmp_path: Path) -> None:
    with pytest.raises(SkillsrcError) as caught:
        _read_by_a_run(_project(tmp_path, name_template="password = Zq9xK2mWp1{название}"))
    assert "projection.zephyr.name_template" in str(caught.value) and "Zq9xK2mWp1" not in str(caught.value) + caught.value.fix


def test_the_how_to_says_which_codes_are_seen_how_long_a_name_may_be_and_when_to_change_the_setting() -> None:
    text = (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")
    for phrase in ("REQ-7", "FR-3.1", "G01.", "4.3.1", "берётся первое", "узнаётся только код, найденный сейчас", "Настройку меняйте между прогонами", "принятые кейсы повторить нельзя", "решите до первого прогона", "длиннее 255 знаков, остаётся без неё"):
        assert phrase in text, phrase
    assert "старая приставка остаётся, новая встаёт перед ней" not in text


def test_the_how_to_and_the_usage_show_the_new_code_first_beside_the_old_one() -> None:
    for name in ("HOW-TO-USE.md", "USAGE.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "REQ-5 REQ-7 Имя" not in text, name
    assert "`REQ-7 REQ-5 Имя`" in (ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8")


def test_the_readme_names_the_profiles_the_import_reads() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "профилей v5–v7" in text and "профилей v5 и v6" not in text


def test_the_word_of_the_technique_is_the_word_of_the_package_in_a_case_without_a_key() -> None:
    for name in ("HOW-TO-USE.md", "USAGE.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "при новой технике оно заменяется" in text, name
