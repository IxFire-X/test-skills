"""0.10.1, N3 of the release security review: the setting of the name of a case is read from ``.skillsrc`` at the publication of a set the way every other reader reads the file —
a link or a directory in its place is refused (``skillsrc_file_problem``), and the file counts only while its bytes are those the run froze at ``scan`` (``frozen_skillsrc_matches``).  A tightening."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import parts_run
from tools import orchestrate_test_case_revision as orchestrate
from tools.skillsrc_manifest import SkillsrcError

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "tests" / "fixtures" / "projects" / "python-pytest" / ".skillsrc").read_text(encoding="utf-8"))
TEMPLATE, SYSTEM = "{система} {требование} — {название}", "Заказы"


def _run(tmp_path: Path) -> Path:
    """A run whose scan froze a ``.skillsrc`` with the setting of the name."""
    document = {**BASE, "projection": {"zephyr": {"name_template": TEMPLATE, "system": SYSTEM}}}
    (tmp_path / ".skillsrc").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return parts_run(tmp_path, files=1)[0]


def test_the_setting_is_read_while_the_file_is_the_one_the_run_froze(tmp_path: Path) -> None:
    assert orchestrate._naming(_run(tmp_path)) == (TEMPLATE, SYSTEM)


def test_a_file_edited_after_scan_is_refused_not_read(tmp_path: Path) -> None:
    root = _run(tmp_path)
    (tmp_path / ".skillsrc").write_text(json.dumps({**BASE, "projection": {"zephyr": {"name_template": "{название} !", "system": SYSTEM}}}), encoding="utf-8")
    with pytest.raises(SkillsrcError) as caught:
        orchestrate._naming(root)
    assert caught.value.code == "skillsrc_drift" and ".skillsrc изменён после scan" in str(caught.value) and "scan --new-run" in (caught.value.fix or "")


def test_a_link_in_the_place_of_the_file_is_refused_even_with_the_bytes_the_run_froze(tmp_path: Path) -> None:
    root = _run(tmp_path)
    moved = tmp_path.parent / (tmp_path.name + "-outside")
    moved.mkdir()
    (moved / "skillsrc.json").write_bytes((tmp_path / ".skillsrc").read_bytes())  # the same bytes: the digest cannot tell
    (tmp_path / ".skillsrc").unlink()
    try:
        (tmp_path / ".skillsrc").symlink_to(moved / "skillsrc.json")
    except OSError:
        pytest.skip("a link to a file needs a right this machine does not give")
    with pytest.raises(SkillsrcError) as caught:
        orchestrate._naming(root)
    assert caught.value.code == "skillsrc_unreadable" and "не обычный файл" in str(caught.value)
