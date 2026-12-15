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
SAID = "автотесты на Kotlin пакет не пишет"


def _kotlin(tmp_path: Path, *, java: bool = False, tests: str | None = None, sources: bool = True, answered: bool = False) -> Path:
    """A Gradle module with Kotlin sources, ``java`` Java sources beside them, and a test folder ``src/test/<tests>`` (a ``.kt`` test in ``kotlin``)."""
    project = tmp_path / "kt-project"
    (project / "docs").mkdir(parents=True)
    (project / DOC).write_text("# Требования\n\nadd складывает два целых числа.\n", encoding="utf-8")
    (project / "build.gradle.kts").write_text(GRADLE, encoding="utf-8")
    if sources:
        (project / "src" / "main" / "kotlin").mkdir(parents=True)
        (project / "src" / "main" / "kotlin" / "M.kt").write_text(KOTLIN, encoding="utf-8")
    if tests:
        (project / "src" / "test" / tests).mkdir(parents=True)
        (project / "src" / "test" / tests / ("T.kt" if tests == "kotlin" else "T.java")).write_text(KOTLIN if tests == "kotlin" else JAVA, encoding="utf-8")
    if java:
        (project / "src" / "main" / "java").mkdir(parents=True)
        (project / "src" / "main" / "java" / "A.java").write_text(JAVA, encoding="utf-8")
    if answered:  # a module with tests only asks where its stand is; the answer is written to .skillsrc as init does
        from tools.init_skillsrc import ensure_skillsrc

        ensure_skillsrc(project, {"module:root:service_url_env": "no-stand"}, True)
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


REFUSED = [({"tests": "kotlin"}, "kotlin-sources-kotlin-tests"), ({"tests": "kotlin", "java": True}, "mixed-sources-kotlin-tests"),
           ({"tests": "kotlin", "sources": False, "answered": True}, "only-kotlin-tests")]
KEPT = [({"tests": "java"}, "kotlin-sources-java-tests"), ({"tests": "java", "java": True}, "mixed-sources-java-tests"), ({}, "no-tests-folder")]


@pytest.mark.parametrize("layout", [row[0] for row in REFUSED], ids=[row[1] for row in REFUSED])
def test_scan_refuses_autotests_where_the_tests_folder_is_kotlin_in_words_before_a_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], layout: dict) -> None:
    from tools import run_pipeline

    project = _kotlin(tmp_path, **layout)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert code == 2 and scanned["reason"] == "NO_AUTOTEST_LANGUAGE", scanned
    assert SAID in scanned["message"] and "--profile cases-only-v1" in scanned["fix"], scanned
    assert not (project / ".pilot-runs").exists() and (project / ".skillsrc").exists() is layout.get("answered", False)


@pytest.mark.parametrize("layout", [row[0] for row in REFUSED], ids=[row[1] for row in REFUSED])
def test_ready_says_the_same_refusal_as_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str], layout: dict) -> None:
    from tools import ready

    code, report = _run(ready, capsys, "--project", str(_kotlin(tmp_path, **layout)), "--profile", "local-pilot-v1", "--docs", DOC)
    stops = [row for row in report["checks"] if row["level"] == "STOP"]
    assert report["status"] == "BLOCKED" and [row["id"] for row in stops] == ["execution:build"], report
    assert SAID in stops[0]["message"] and "--profile cases-only-v1" in stops[0]["fix"], stops


@pytest.mark.parametrize("layout", [row[0] for row in KEPT], ids=[row[1] for row in KEPT])
def test_a_module_whose_tests_are_not_in_a_kotlin_folder_keeps_the_way_to_autotests(tmp_path: Path, capsys: pytest.CaptureFixture[str], layout: dict) -> None:
    from tools import ready, run_pipeline

    project = _kotlin(tmp_path, **layout)
    code, scanned = _run(run_pipeline, capsys, "scan", "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert scanned.get("reason") != "NO_AUTOTEST_LANGUAGE", scanned
    code, report = _run(ready, capsys, "--project", str(project), "--profile", "local-pilot-v1", "--docs", DOC)
    assert SAID not in json.dumps(report, ensure_ascii=False), report


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["README.md", "HOW-TO-USE.md", "skills/orchestrate/references/mode-b.md"])
def test_the_documents_say_that_kotlin_with_its_tests_in_a_kotlin_folder_gets_cases_only(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "Kotlin" in text and "src/test/kotlin" in text, name


def test_the_readme_names_the_declaration_with_a_type_among_what_the_rule_of_the_source_code_catches() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    assert 'val password: String = "…"' in section[:section.index("### Чего пакет не ловит")]  # v0.10: the opening of the section says the rule reads it
    assert 'val password: String = "…"' not in section[section.index("В исходном коде:"):section.index("В CSV с кейсами:")]
