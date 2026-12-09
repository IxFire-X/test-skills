"""fx39: Kotlin is the source code of a JVM module (the sources of a Gradle module in ``src/main/kotlin`` are no «tests only» module that asks for a stand),
and autotests on a module whose sources are Kotlin are refused in words before the first model call, as on Go: the package writes them in Java, and Gradle
builds no ``.java`` file in ``src/*/kotlin``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

DOC = "docs/requirements.md"
GRADLE = 'plugins { kotlin("jvm") version "1.9.0" }\ndependencies { testImplementation("org.junit.jupiter:junit-jupiter:5.10.0") }\n'
KOTLIN = "package m\n\nfun add(a: Int, b: Int): Int = a + b\n"
JAVA = "package m;\n\npublic class A { }\n"
SAID = "в модуле исходники Kotlin; автотесты пакет пишет на Java и Python"


def _kotlin(tmp_path: Path, *, java: bool = False) -> Path:
    project = tmp_path / "kt-project"
    (project / "docs").mkdir(parents=True)
    (project / DOC).write_text("# Требования\n\nadd складывает два целых числа.\n", encoding="utf-8")
    (project / "build.gradle.kts").write_text(GRADLE, encoding="utf-8")
    (project / "src" / "main" / "kotlin").mkdir(parents=True)
    (project / "src" / "main" / "kotlin" / "M.kt").write_text(KOTLIN, encoding="utf-8")
    if java:
        (project / "src" / "main" / "java").mkdir(parents=True)
        (project / "src" / "main" / "java" / "A.java").write_text(JAVA, encoding="utf-8")
    return project


def _run(module, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = module.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{"):out.rindex("}") + 1])


def test_a_gradle_module_with_kotlin_sources_is_ready_for_cases_without_a_question_about_the_stand(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready

    code, report = _run(ready, capsys, "--project", str(_kotlin(tmp_path)), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and report["status"] == "READY", report
    assert "service_url_env" not in json.dumps(report), report


def test_scan_of_cases_on_kotlin_sources_asks_nothing_about_the_stand(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(_kotlin(tmp_path)), "--profile", "cases-only-v1", "--docs", DOC)
    assert code == 0 and scanned["status"] == "ok", scanned
    assert "service_url_env" not in json.dumps(scanned)


def test_scan_refuses_autotests_on_kotlin_sources_in_words_before_a_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    project = _kotlin(tmp_path)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert code == 2 and scanned["reason"] == "NO_AUTOTEST_LANGUAGE", scanned
    assert SAID in scanned["message"] and "--profile cases-only-v1" in scanned["fix"], scanned
    assert not (project / ".pilot-runs").exists() and not (project / ".skillsrc").exists()


def test_ready_says_the_same_refusal_as_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready

    code, report = _run(ready, capsys, "--project", str(_kotlin(tmp_path)), "--profile", "local-pilot-v1", "--docs", DOC)
    stops = [row for row in report["checks"] if row["level"] == "STOP"]
    assert report["status"] == "BLOCKED" and [row["id"] for row in stops] == ["execution:build"], report
    assert SAID in stops[0]["message"] and "--profile cases-only-v1" in stops[0]["fix"], stops


def test_a_module_with_java_beside_the_kotlin_keeps_its_autotests(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import run_pipeline

    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(_kotlin(tmp_path, java=True)), "--profile", "local-pilot-v1", "--docs", DOC)
    assert scanned.get("reason") != "NO_AUTOTEST_LANGUAGE", scanned
