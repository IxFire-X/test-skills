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


@pytest.mark.parametrize("zephyr", [{"name_template": ""}, {"system": "a\nb"}, {"name_template": "{название}" + "x" * 111}, {"system": "x" * 41}, {"naming": "x"}])
def test_the_schema_refuses_an_empty_a_long_or_an_unknown_key(tmp_path: Path, zephyr: dict[str, str]) -> None:
    project = _project(tmp_path, **zephyr)
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes((project / ".skillsrc").read_bytes(), project=project)
    assert caught.value.code == "schema_invalid"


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
