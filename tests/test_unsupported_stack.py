"""A project with no module of a supported stack is said once, with what was found and what the package supports; the
hint never leads to the command that gives the same refusal."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

DOC = "docs/requirements.md"


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    project = tmp_path / "proj"
    for name, text in {DOC: "# Требования\n\nПоле имя обязательно.\n", **files}.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    return project


def _dotnet(tmp_path: Path) -> Path:
    return _project(tmp_path, {"App.sln": "", "src/App.csproj": "<Project/>", "src/Program.cs": "class P {}\n"})


def _stops(report: dict) -> list[dict]:
    return [row for row in report["checks"] if row["level"] == "STOP"]


def _run_ready(capsys: pytest.CaptureFixture[str], project: Path, doc: str = DOC, profile: str = "local-pilot-v1") -> dict:
    """*profile*: with autotests the project stops here; a run of cases only goes on by the documents (``test_cases_without_code.py``)."""
    from tools import ready

    capsys.readouterr()
    ready.main(["--project", str(project), "--profile", profile, "--docs", doc])
    out = capsys.readouterr().out
    return json.loads(out[out.index("{"):out.rindex("}") + 1])


def test_ready_stops_once_and_names_the_found_stack(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    [stop] = _stops(_run_ready(capsys, _dotnet(tmp_path)))
    assert ".NET: *.csproj" in stop["message"] and "модулей поддерживаемых стеков не найдено" in stop["message"]
    assert "Python" in stop["message"] and "Go" in stop["message"]


def test_ready_hint_is_not_the_init_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    [stop] = _stops(_run_ready(capsys, _dotnet(tmp_path)))
    assert "init_skillsrc" not in stop["fix"] and "--profile cases-only" in stop["fix"]


def test_init_skillsrc_says_the_same_not_a_bare_error(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import init_skillsrc

    capsys.readouterr()
    monkeypatch.setattr("sys.argv", ["init_skillsrc", "--project", str(_dotnet(tmp_path))])
    code = init_skillsrc.main()
    report = json.loads(capsys.readouterr().out)
    assert code != 0 and ".NET: *.csproj" in report["message"] and "Python" in report["message"] and "init_skillsrc" not in report["fix"]


def test_a_project_with_no_sign_of_any_stack_lists_the_stacks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    [stop] = _stops(_run_ready(capsys, _project(tmp_path, {"src/main.c": "int main(void){return 0;}\n"})))
    assert "модулей поддерживаемых стеков не найдено" in stop["message"] and "найдено:" not in stop["message"]
    assert "Python" in stop["message"] and "TypeScript" in stop["message"]


def test_the_supported_list_follows_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import stack_catalog

    monkeypatch.setitem(stack_catalog.MANIFEST_LANGUAGES, "build.zig", "zig")
    assert "build.zig" in stack_catalog.no_module_text(Path("."))[0]


def test_a_folder_of_word_documents_is_told_which_documents_count(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = tmp_path / "docs"
    project.mkdir()
    (project / "requirements.docx").write_bytes(b"PK not a text document")
    ready = _run_ready(capsys, project, "requirements.docx")
    [stop] = _stops(ready)
    assert ".md" in stop["fix"] and ".txt" in stop["fix"]


def test_a_manifest_without_a_runnable_module_is_one_stop_and_names_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path, {"settings.gradle": "include 'app'\n"})
    [stop] = _stops(_run_ready(capsys, project))
    assert "init_skillsrc" not in stop["fix"] and "settings.gradle" in stop["message"]


def test_scan_says_the_same_words(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    capsys.readouterr()
    run_pipeline.main(["scan", "--project", str(_dotnet(tmp_path)), "--profile", "local-pilot-v1", "--docs", DOC])
    out = capsys.readouterr().out
    answer = json.loads(out[out.index("{"):out.rindex("}") + 1])
    assert ".NET: *.csproj" in answer["message"] and "--profile cases-only" in answer["fix"]


def test_slnx_is_a_dotnet_sign(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    [stop] = _stops(_run_ready(capsys, _project(tmp_path, {"App.slnx": "", "Program.cs": "class P {}\n"})))
    assert ".NET: *.slnx" in stop["message"]


def test_a_skillsrc_that_is_no_schema_is_said_first_by_the_words_of_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    [stop] = _stops(_run_ready(capsys, _project(tmp_path, {".skillsrc": "{}", "src/App.csproj": "<Project/>", "Program.cs": "class P {}\n"})))
    assert stop["message"].startswith("schema_invalid") and ".skillsrc" in stop["fix"]  # the first stop of scan: the stack is looked at after the file reads
