"""FaT-DOC: a project of requirement documents only (no build manifest, no source file) is one module `documents` at the root —
cases-only-v1 reaches the context-marker request; local-pilot-v1 is refused, not lowered; projects with a build are untouched.

The stand: live/verify-20261029/doc-only — docs/*.md only; ready cases-only-v1 stopped at "build manifests were not found"."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

DOC = "docs/portable-owner-lifecycle-requirements.md"
EXAMPLE = Path(__file__).resolve().parents[1] / "docs" / "examples" / "petclinic-owner-lifecycle"


def _documents_project(tmp_path: Path) -> Path:
    project = tmp_path / "doc-only"
    (project / "docs").mkdir(parents=True)
    (project / DOC).write_text("# Требования\n\nВладелец питомца: имя, фамилия, адрес, город, телефон из 10 цифр.\n", encoding="utf-8")
    (project / "docs" / "notes.txt").write_text("Заметки аналитика.\n", encoding="utf-8")
    return project


def test_a_project_of_documents_is_one_documents_module(tmp_path: Path) -> None:
    from tools.discover_project import discover_project

    report = discover_project(_documents_project(tmp_path))
    assert report["status"] == "ready" and report["errors"] == [] and report["questions"] == []
    [module] = report["modules"]
    assert module == {"id": "root", "root": ".", "stack": {"language": "documents"}, "readiness": "source_ready",
                      "detected_from": ["docs/notes.txt", DOC]}


@pytest.mark.parametrize("extra", ["scripts/build.py", "src/App.java", None])
def test_a_source_file_or_no_document_keeps_the_old_refusal(tmp_path: Path, extra: str | None) -> None:
    from tools.discover_project import discover_project

    project = _documents_project(tmp_path)
    if extra is None:
        shutil.rmtree(project / "docs")
        (project / "data.csv").write_text("a,b\n", encoding="utf-8")
    else:
        (project / extra).parent.mkdir(parents=True, exist_ok=True)
        (project / extra).write_text("x = 1\n", encoding="utf-8")
    assert discover_project(project)["errors"] == ["build manifests were not found"]


def _run(module, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = module.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{"):out.rindex("}") + 1])


def test_cases_only_reaches_the_context_marker_request(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready, run_pipeline

    project = _documents_project(tmp_path)
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and report["status"] == "READY", [row for row in report["checks"] if row["level"] != "OK"]
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and scanned["status"] == "ok" and scanned["policy_profile"] == "cases-only-v1", scanned
    assert scanned["state"] == "marker" and scanned["attempt_state"] == "ACTIVE"
    from tools.skillsrc_manifest import load_skillsrc, normalize_skillsrc

    [module] = normalize_skillsrc(load_skillsrc(project / ".skillsrc"))["modules"]
    assert module["stack"] == {"language": "documents"} and "test" not in module


def test_local_pilot_without_a_build_is_refused_not_lowered(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready, run_pipeline

    project = _documents_project(tmp_path)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert code == 2 and scanned["reason"] == "NO_BUILD_MODULE" and "--profile cases-only —" in scanned["fix"], scanned
    assert not (project / ".skillsrc").exists() and not (project / ".pilot-runs").exists()
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert report["status"] == "BLOCKED"
    assert [row["id"] for row in report["checks"] if row["level"] == "STOP"] == ["execution:build"]


@pytest.mark.parametrize("fixture", ["python", "maven"])
def test_a_project_with_a_build_gets_the_same_skillsrc_and_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixture: str) -> None:
    """Build projects never reach the documents path: the same discovery, the same .skillsrc bytes, the same module."""
    from tools import discover_project as discovery
    from tools.init_skillsrc import ensure_skillsrc

    if fixture == "python":
        project = tmp_path / "python-pytest"
        shutil.copytree(Path(__file__).parent / "fixtures" / "projects" / "python-pytest", project)
    else:
        project = tmp_path / "maven"
        (project / "src/main/java/x").mkdir(parents=True)
        (project / "src/test/java/x").mkdir(parents=True)
        (project / "pom.xml").write_text("<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>m</artifactId>"
                                         "<version>1</version><dependencies><dependency><groupId>org.junit.jupiter</groupId>"
                                         "<artifactId>junit-jupiter</artifactId><version>5.10.2</version><scope>test</scope>"
                                         "</dependency></dependencies></project>", encoding="utf-8")
        (project / "src/main/java/x/App.java").write_text("package x;\nclass App {}\n", encoding="utf-8")
    (project / "docs").mkdir(exist_ok=True)
    (project / DOC).write_text("# Требования\n", encoding="utf-8")
    (project / ".skillsrc").unlink(missing_ok=True)  # discovery writes it from the project
    before = ensure_skillsrc(project, {}, write=True)
    written = (project / ".skillsrc").read_bytes()
    (project / ".skillsrc").unlink()

    def never(_root):
        raise AssertionError("a project with a build manifest took the documents path")

    monkeypatch.setattr(discovery, "_documents_module", never)
    after = ensure_skillsrc(project, {}, write=True)
    assert (project / ".skillsrc").read_bytes() == written
    assert [module["id"] for module in after.get("modules", [])] == [module["id"] for module in before.get("modules", [])]
    assert all(module["stack"].get("language") != "documents" for module in after.get("modules", []))


def test_the_orchestrate_skill_describes_the_documents_mode_as_the_code_does() -> None:
    """FaT-DS: the SKILL names the module, the profile, the refusal and the expected outcome — each one the code's own."""
    root = Path(__file__).resolve().parents[1]
    skill = (root / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    start = skill.index("A project with documents only:")
    paragraph = skill[start:skill.index("\n\n", start)]
    for fact in ("`root`", "the root `.`", "`stack.language: documents`", "`cases-only`", "`manual_only`",
                 "`coverage: MANUAL_ONLY`", "`accepted: false`"):
        assert fact in paragraph, fact
    # PT: the refusal of local-pilot-v1 is mode B — its text is in the development build's reference, not in the delivered SKILL
    assert "`NO_BUILD_MODULE`" in (root / "skills" / "orchestrate" / "references" / "mode-b.md").read_text(encoding="utf-8")
    discover = (root / "tools" / "discover_project.py").read_text(encoding="utf-8")
    scan = (root / "tools" / "scan_plan.py").read_text(encoding="utf-8")  # the refusal of local-pilot-v1 for a project of documents is a verdict of the plan of scan
    assert '"id": "root", "root": ".", "stack": {"language": "documents"}' in discover
    assert 'return "NO_BUILD_MODULE", NO_BUILD_MODULE_TEXT' in scan


def _built_later(tmp_path: Path, capsys: pytest.CaptureFixture[str], written_by_hand: bool = False) -> Path:
    """A project of documents whose ``.skillsrc`` says so — written by the package on the first run, or by the person — that got code, a build and a test after."""
    from tools import run_pipeline

    project = _documents_project(tmp_path)
    assert _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "cases-only-v1", "--docs", DOC)[0] == 0
    if written_by_hand:  # a person who switched the record of a module to documents: it keeps the build file it was found by
        settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
        settings["modules"] = [{"id": "root", "root": ".", "stack": {"language": "documents"}, "detected_from": ["pyproject.toml"]}]
        (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")
    (project / "tests").mkdir()
    (project / "app.py").write_text("def pay(x):\n    return x\n", encoding="utf-8")
    (project / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (project / "pyproject.toml").write_text('[project]\nname = "x"\ndependencies = ["pytest"]\n', encoding="utf-8")
    return project


@pytest.mark.parametrize(("by_hand", "said"), [(False, "пакет записал это, когда сборки в проекте не было"), (True, "записано не пакетом")], ids=["the package", "the person"])
def test_a_build_that_came_later_is_not_a_dead_end(tmp_path: Path, capsys: pytest.CaptureFixture[str], by_hand: bool, said: str) -> None:
    from tools import ready, run_pipeline

    project = _built_later(tmp_path, capsys, by_hand)
    written = (project / ".skillsrc").read_bytes()
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC, "--new-run")
    assert code == 2 and scanned["reason"] == "NO_BUILD_MODULE" and said in scanned["detail"] and "tools.init_skillsrc --project" in scanned["fix"], scanned
    assert "Скажите агенту сделать только кейсы" not in scanned["human"] and (project / ".skillsrc").read_bytes() == written, scanned
    report = _run(ready, capsys, "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)[1]
    [row] = [row for row in report["checks"] if row["id"] == "execution:build"]
    assert said in row["message"] and "tools.init_skillsrc --project" in row["fix"], row


def test_the_command_of_the_refusal_offers_the_new_skillsrc(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.init_skillsrc import ensure_skillsrc

    project = _built_later(tmp_path, capsys)
    receipt = ensure_skillsrc(project, {"module:root:service_url_env": "no-stand"}, write=False)
    assert receipt["status"] == "needs_input" and [row["id"] for row in receipt["questions"]] == ["skillsrc:replace"], receipt
    assert any(row["path"] == "/modules/0/stack/language" for row in receipt["proposal"]["structural_diff"]), receipt


def test_the_way_the_question_of_the_replacement_names_ends_with_the_new_skillsrc(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Live (№ 258, story 8): the fix asked for an answers file, the command took no such answer, and the person who wanted autotests after the cases had no way on."""
    import re
    import sys

    from tools import init_skillsrc

    def init(*argv: str) -> tuple[int, dict]:
        monkeypatch.setattr(sys, "argv", ["init_skillsrc", *argv])
        capsys.readouterr()
        return init_skillsrc.main(), json.loads(capsys.readouterr().out)

    project = _built_later(tmp_path, capsys)
    before, answers = (project / ".skillsrc").read_bytes(), project / ".pilot-runs" / "init" / "answers.json"
    answers.parent.mkdir(parents=True, exist_ok=True)
    answers.write_text(json.dumps({"module:root:service_url_env": "no-stand"}), encoding="utf-8")
    asked = ("--project", str(project), "--answers", str(answers))
    code, receipt = init(*asked, "--write")
    fix = receipt["fix"]
    assert code == 3 and [row["id"] for row in receipt["questions"]] == ["skillsrc:replace"] and "файл ответов" not in fix and "--answers" in fix and "спроси" in fix, fix
    place, approval = re.search(r"запиши в (\S+) ровно (\{.*?\})", fix).groups()  # done as it is told, nothing added
    (project / place).write_text(approval, encoding="utf-8")
    folder = re.search(r"--immutable-evidence-dir (\S+)", fix)[1].strip('"')
    code, done = init(*asked, "--write", "--replacement-approval", str(project / place), "--immutable-evidence-dir", folder)
    assert (code, done["status"]) == (0, "updated"), done
    assert '"documents"' not in (project / ".skillsrc").read_text(encoding="utf-8") and before in [path.read_bytes() for path in Path(folder).iterdir()], "the former file is kept"


def test_no_module_of_a_supported_stack_says_cases_only_goes(tmp_path: Path) -> None:
    from tools.stack_catalog import no_module_text

    project = _documents_project(tmp_path)
    (project / "app.py").write_text("def pay(x):\n    return x\n", encoding="utf-8")
    _message, fix = no_module_text(project)
    assert "--profile cases-only" in fix and "без исходных файлов" not in fix, fix


def test_the_refusal_of_an_older_record_does_not_print_an_id_that_is_a_secret(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.scan_plan import mode_stop

    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    said = mode_stop({"id": token, "root": ".", "stack": {"language": "documents"}}, _built_later(tmp_path, capsys))
    assert said is not None and said[3] == "written" and token not in said[1] + said[2], said
