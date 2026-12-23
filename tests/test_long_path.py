"""A project too deep for a Windows without long paths (v0.11, V24): refused before a run is made, and the package's own temporary names stay short."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import helpers_run
from tests.helpers_review import open_review, pipeline_main, select_verdict, verdict_file
from tools import confined_output

pytestmark = pytest.mark.skipif(os.name != "nt", reason="the limit of the length of a path is Windows'")


def _off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Long paths switched off, as a Windows left as it was installed."""
    monkeypatch.setattr(confined_output, "long_paths_enabled", lambda: False, raising=False)


def _deep(tmp_path: Path) -> Path:
    """A project whose path is 90 characters or more, the room being 86."""
    project = tmp_path / ("d" * max(1, 90 - len(str(tmp_path)))) / "project"
    (project / "docs").mkdir(parents=True)
    (project / "docs" / "req.md").write_text("# Требования\n\n1. Сервис складывает два числа.\n", encoding="utf-8")
    return project


def test_long_root_stops_before_the_first_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _off(monkeypatch)
    project = _deep(tmp_path)
    before = sorted(path.name for path in project.rglob("*"))
    code, out = pipeline_main(capsys, ["scan", "--project", str(project), "--docs", "docs/req.md", "--profile", "cases-only-v1"])
    assert code == 2 and out["code"] == "PROJECT_PATH_TOO_LONG", out
    assert f"{len(str(project.resolve()))} знаков" in out["human"] and "до 86" in out["human"] and str(project) not in json.dumps(out, ensure_ascii=False), out
    assert sorted(path.name for path in project.rglob("*")) == before


def test_ready_names_the_long_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.ready import check

    _off(monkeypatch)
    project = _deep(tmp_path)
    report = check(project, ["docs/req.md"], "cases-only-v1", None, None, None, None)
    assert report["status"] != "READY" and "PROJECT_PATH_TOO_LONG" in json.dumps(report, ensure_ascii=False, default=str), report


def test_a_short_root_goes_on_where_long_paths_are_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _off(monkeypatch)
    assert confined_output.path_room_exceeded(Path("C:/work/project")) is None
    assert confined_output.path_room_exceeded(Path("C:/" + "p" * 90)) == (93, 86)


def test_long_paths_switched_on_lift_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(confined_output, "long_paths_enabled", lambda: True)
    assert confined_output.path_room_exceeded(Path("C:/" + "p" * 300)) is None


class _Ask:
    """``RtlAreLongPathsEnabled`` as Windows answers it: a BOOLEAN in the low byte, the three above it left as they were."""

    restype = ctypes.c_int
    argtypes = None

    def __call__(self) -> int:
        return 0 if self.restype is ctypes.c_ubyte else 0x100


def test_the_answer_of_windows_is_read_as_one_byte(monkeypatch: pytest.MonkeyPatch) -> None:
    ask = _Ask()
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(ntdll=SimpleNamespace(RtlAreLongPathsEnabled=ask)))
    assert confined_output.long_paths_enabled() is False and ask.restype is ctypes.c_ubyte and ask.argtypes == []
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(ntdll=SimpleNamespace()))  # a Windows without the function
    assert confined_output.long_paths_enabled() is False


def test_the_temporary_name_is_short() -> None:
    assert len(confined_output.temporary_name("x" * 200)) == len(".12345678.12345678.tmp")


@pytest.mark.parametrize("write", ["atomic", "exclusive"])
def test_a_taken_temporary_name_is_not_overwritten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write: str) -> None:
    monkeypatch.setattr(confined_output, "temporary_name", lambda name: ".00000000.00000000.tmp")
    (tmp_path / "run").mkdir()
    taken = tmp_path / "run" / ".00000000.00000000.tmp"
    taken.write_bytes(b"kept")
    writer = confined_output.atomic_write_confined_bytes_at_root if write == "atomic" else confined_output.create_confined_bytes_exclusive
    with pytest.raises(OSError):
        writer(tmp_path, tmp_path / "run", tmp_path / "run" / "target.json", b"new")
    assert taken.read_bytes() == b"kept" and not (tmp_path / "run" / "target.json").exists()


def test_the_longest_path_of_a_run_fits(tmp_path: Path) -> None:
    run = helpers_run.generated_run(tmp_path)
    assert open_review(run)[0] == 0
    assert select_verdict(run, verdict_file(run))[0] == 0
    project = run["run_root"].parent.parent
    lengths = []
    for folder, _folders, files in os.walk(project / ".pilot-runs"):
        below = len(folder) - len(str(project))
        lengths += [below + 1 + len(name) for name in files] + [below + 1 + len(confined_output.temporary_name(name)) for name in files]
    assert max(lengths) <= confined_output.LONGEST_BELOW_ROOT, max(lengths)


def test_the_files_of_a_choice_fit_under_the_longest_document_name() -> None:
    from tools.case_selection import choice_files
    from tools.model_inputs import header_document_id

    project = Path("C:/p")
    full = project / ".pilot-runs" / ("f" * 32) / "published" / f"{header_document_id(['docs/' + 'a' * 100 + '.md'], 'module')}.r1.zephyr-scale.csv"
    below = max(len(str(path)) - len(str(project)) for path in choice_files(SimpleNamespace(full=full)).values())
    assert below <= confined_output.LONGEST_BELOW_ROOT, below


def test_the_second_file_of_a_repeat_fits_under_the_longest_document_name() -> None:
    from tools.carry import new_only_name
    from tools.model_inputs import header_document_id
    from tools.zephyr_template_export import import_name

    document = {"document_id": header_document_id(["docs/" + "a" * 100 + ".md"], "module"), "revision": 1}
    path = Path(".pilot-runs") / ("f" * 32) / "published" / import_name(new_only_name(document, 999))
    assert len(str(path)) + 1 <= confined_output.LONGEST_BELOW_ROOT, len(str(path)) + 1
