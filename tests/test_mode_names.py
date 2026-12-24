"""The two modes are named for the person «Только кейсы» and «Кейсы и автотесты» (``--profile cases-only`` / ``cases-and-autotests``);
the files of a run keep ``cases-only-v1`` / ``local-pilot-v1``, and the old words are still taken."""
from __future__ import annotations

import ast
import json
import re
import shlex
from pathlib import Path

import pytest

from tools import pack_registry, ready, run_pipeline
from tools.run_scan import scan_command

pytestmark = pytest.mark.contract

ROOT = Path(__file__).resolve().parents[1]
DOC = "docs/r.md"
WORDS = {"cases-only": "cases-only-v1", "cases-only-v1": "cases-only-v1", "cases-and-autotests": "local-pilot-v1", "local-pilot-v1": "local-pilot-v1"}
OLD = re.compile(r"local-pilot-v1|cases-only-v1|\bmode-b\b|MODE-B|\b[Mm]ode B\b|[Рр]ежим[а-яё]* Б\b")


def _project(root: Path) -> Path:
    (root / "docs").mkdir(parents=True)
    (root / DOC).write_text("# Требования\n\n1. Телефон владельца — 10 цифр.\n", encoding="utf-8")
    return root


def _call(main, capsys: pytest.CaptureFixture[str], *argv: str) -> dict:
    capsys.readouterr()
    main(list(argv))
    out = capsys.readouterr().out
    return json.loads(out[out.index("{"):out.rindex("}") + 1])


def _scan(capsys, project: Path, word: str, *extra: str) -> dict:
    return _call(run_pipeline.main, capsys, "scan", "--project", str(project), "--docs", DOC, "--profile", word, *extra)


def _parsed_profile(command: str) -> str:
    words = shlex.split(command[command.index(" scan ") + 1:], posix=True)
    return run_pipeline.build_parser().parse_args([word.replace('"', "") for word in words]).profile


@pytest.mark.parametrize("word", WORDS)
def test_every_word_of_a_mode_is_taken_and_the_run_keeps_the_old_name(word: str) -> None:
    assert run_pipeline.build_parser().parse_args(["scan", "--project", "p", "--profile", word]).profile == WORDS[word]


def test_the_new_and_the_old_word_make_the_same_run(tmp_path: Path, capsys) -> None:
    manifests = []
    for name, word in (("new", "cases-only"), ("old", "cases-only-v1")):
        project = _project(tmp_path / name)
        _scan(capsys, project, word)
        [path] = (project / ".pilot-runs").glob("*/run-manifest.json")
        value = json.loads(path.read_text(encoding="utf-8"))
        manifests.append({key: value[key] for key in value if key not in {"run_id", "project", "authorization_digest", "digest"}})
    assert manifests[0] == manifests[1] and manifests[0]["policy_profile"] == "cases-only-v1"


@pytest.mark.parametrize("main", ["scan", "ready"])
def test_an_unknown_mode_is_refused_with_the_two_names(main: str, tmp_path: Path, capsys) -> None:
    argv = ["--project", str(tmp_path), "--profile", "full"]
    with pytest.raises(SystemExit):
        run_pipeline.main(["scan", *argv]) if main == "scan" else ready.main(argv)
    said = capsys.readouterr().out
    assert "cases-only" in said and "cases-and-autotests" in said and "-v1" not in said


@pytest.mark.parametrize("stored, printed", [("cases-only-v1", "cases-only"), ("local-pilot-v1", "cases-and-autotests")])
def test_the_command_of_a_run_recorded_with_the_old_name_says_the_new_one_and_parses(stored: str, printed: str, tmp_path: Path) -> None:
    command = scan_command(tmp_path, {"docs": [DOC], "profile": stored})
    assert f"--profile {printed}" in command and not OLD.search(command)
    assert _parsed_profile(command) == stored


def test_the_commands_in_the_answers_say_the_new_name(tmp_path: Path, capsys) -> None:
    project = _project(tmp_path / "p")
    run = _scan(capsys, project, "cases-only-v1")["run_id"]
    again = _scan(capsys, project, "cases-only-v1")
    ended = _call(run_pipeline.main, capsys, "finish", "--project", str(project), "--run", run, "--abandon", "LEFT_BEFORE_REVIEW")
    status = _call(run_pipeline.main, capsys, "status", "--project", str(project), "--run", run)
    reported = _call(run_pipeline.main, capsys, "report", "--project", str(project), "--run", run)
    for answer in (again, ended, status, reported):
        said = json.dumps(answer, ensure_ascii=False)
        for command in re.findall(r"--profile [\w-]+", said):
            assert command == "--profile cases-only", said
    assert "--profile cases-only" in json.dumps(again, ensure_ascii=False)
    report = (project / ".pilot-runs" / run / "report.md").read_text(encoding="utf-8")
    assert "Только кейсы" in report and not OLD.search(report)


def test_the_command_of_ready_says_the_new_name(tmp_path: Path, capsys) -> None:
    said = json.dumps(_call(ready.main, capsys, "--project", str(_project(tmp_path / "p")), "--profile", "local-pilot-v1", "--docs", DOC), ensure_ascii=False)
    assert "--profile cases-only" in said and "cases-only-v1 —" not in said


def _words_of_the_code() -> list[tuple[str, str]]:
    """Every literal of ``tools/`` that holds Russian words — what a person may be told."""
    found = []
    for path in sorted((ROOT / "tools").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr)}
        found += [(path.name, node.value) for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and re.search("[а-яё]", node.value)]
    return found


def test_the_words_of_the_code_never_say_an_old_name() -> None:
    assert [(name, text) for name, text in _words_of_the_code() if OLD.search(text)] == []


def test_the_guides_never_say_an_old_name() -> None:
    internal = {"CONTRACTS.md", "PIPELINE.md", "pipeline-file-guide-ru.md"}  # of the files of a run and of the contract, which keep the names
    guides = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *(ROOT / "skills" / "orchestrate").rglob("*.md")]
    said = [(path.name, line) for path in guides if path.name not in internal for line in path.read_text(encoding="utf-8").splitlines()
            if OLD.search(line.replace("mode-b.md", "")) and "policy_profile: " not in line]  # the values of the JSON the agent reads keep the names
    assert said == []


def test_the_delivery_with_autotests_has_the_new_name_and_takes_the_old_one() -> None:
    paths = [row["path"] for row in pack_registry.registry_rows(ROOT)]
    assert pack_registry.PROFILES == ("universal", "cases-and-autotests", "cases-only")
    assert pack_registry.profile_paths(paths, "mode-b") == pack_registry.profile_paths(paths, "cases-and-autotests")
    assert "HOW-TO-USE-AUTOTESTS.md" in pack_registry.profile_paths(paths, "cases-and-autotests")
