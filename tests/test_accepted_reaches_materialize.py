"""С19: what ``submit`` of the generator and of the reviewer took, ``materialize`` writes.  The table of acceptance promises it; this sets the paths and the names that shook it (the case of a folder, a bracket,
a space, a Cyrillic folder, a long name, a path under a file of the project) on a Python module and on a Java module with a Maven and with a Gradle wrapper, and asks the one question: an answer
that both ``submit`` took is written (exit 0); one that is refused is refused at ``submit``, with its way out, and nothing is written.

A variant a ``submit`` refuses proves the other half only: the first test of each stack takes the plain answer, so that a package that refuses everything does not pass."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.helpers_accept import JAVA_TEST, flow, java_answer, java_run, python_answer, python_run
from tools import execution_adapters

PY_HELD = {"tests/api/test_old.py": "def test_old():\n    pass\n", "tests/test_held.py": "def test_held():\n    pass\n"}
JAVA_HELD = {"src/test/java/x/AppTest.java": "package x;\nclass AppTest {}\n"}


def _java_file(folder: str, name: str = "ProductsTest", package: str = "sample") -> tuple[str, str, str]:
    return f"src/test/java/{folder}/{name}.java", JAVA_TEST.replace("package sample;", f"package {package};").replace("ProductsTest", name), f"{package}.{name}"


PYTHON = {  # name: the paths of the answer (a second file for each path more)
    "plain": ("tests/test_products.py",),
    "case of a folder the project holds": ("tests/Api/test_products.py",),
    "case of a folder between two files": ("tests/Api/test_a.py", "tests/api/test_b.py"),
    "a bracket in the name": ("tests/test_products(1).py",),
    "a space in a folder": ("tests/my tests/test_products.py",),
    "a Cyrillic folder": ("tests/тесты/test_products.py",),
    "a name of 150 signs": ("tests/test_" + "a" * 150 + ".py",),
    "a name of 250 signs": ("tests/test_" + "a" * 250 + ".py",),
    "under a file of the project": ("tests/test_held.py/test_products.py",),
    "under a file of the project, other case": ("tests/Test_Held.py/test_products.py",),
    "a file where a folder of the answer is": ("tests/test_products.py", "tests/test_products.py/test_second.py"),
}
JAVA = {
    "plain": [_java_file("sample")],
    "case of a folder the project holds": [_java_file("X", package="X")],
    "case of a folder between two files": [_java_file("Sample", "ProductsTest", "Sample"), _java_file("sample", "OtherTest", "sample")],
    "a space in a folder": [_java_file("sample/my dir")],
    "a Cyrillic folder": [_java_file("sample/папка")],
    "a name of 150 signs": [_java_file("sample", "P" * 150)],
    "a name of 250 signs": [_java_file("sample", "P" * 250)],
    "under a file of the project": [("src/test/java/x/AppTest.java/ProductsTest.java", JAVA_TEST, "sample.ProductsTest")],
    "under a file of the project, other case": [("src/test/java/x/apptest.java/ProductsTest.java", JAVA_TEST, "sample.ProductsTest")],
}
MUST_BE_TAKEN = {"plain", "a space in a folder", "a Cyrillic folder", "a name of 150 signs"}  # the package takes them today and writes them


def _verdict(log: list) -> tuple[bool, int | None]:
    """(both submits took the answer, the exit of materialize)."""
    taken = len(log) == 3 and log[0][1] == 0 and log[1][1] == 0
    return taken, (log[2][1] if taken else None)


def _check(name: str, log: list, must: set[str]) -> None:
    taken, written = _verdict(log)
    if taken:
        assert written == 0, f"{name}: submit and review took it, materialize said {log[2][2]}"
    else:
        assert log[-1][0] != "materialize" and log[-1][1] == 2 and "fix" in str(log[-1][2]), f"{name}: refused with no way out: {log[-1]}"
    if name in must:
        assert taken, f"{name}: refused at {log[-1][0]}: {str(log[-1][2])[:300]}"


@pytest.mark.parametrize("name", PYTHON)
def test_python_what_submit_took_materialize_writes(tmp_path: Path, name: str) -> None:
    run = python_run(tmp_path, PY_HELD)
    _check(name, flow(run, python_answer(run, PYTHON[name])), MUST_BE_TAKEN)


@pytest.mark.parametrize("name", JAVA)
def test_maven_what_submit_took_materialize_writes(tmp_path: Path, name: str) -> None:
    run = java_run(tmp_path / "project", "maven", JAVA_HELD)
    _check(name, flow(run, java_answer(run, JAVA[name])), MUST_BE_TAKEN)


@pytest.mark.parametrize("name", ["plain", "case of a folder the project holds", "under a file of the project", "a name of 250 signs"])
def test_gradle_what_submit_took_materialize_writes(tmp_path: Path, name: str) -> None:
    run = java_run(tmp_path / "project", "gradle", JAVA_HELD)
    _check(name, flow(run, java_answer(run, JAVA[name])), {"plain"})


class _Linux:
    """``os`` as ``execution_adapters`` sees it on Linux when the wrapper has no right to run: the name is ``posix``, ``os.access(X_OK)`` says no (Windows has no such check)."""

    name = "posix"

    @staticmethod
    def access(_path: object, _mode: int) -> bool:
        return False

    def __getattr__(self, attribute: str) -> object:
        return getattr(os, attribute)


@pytest.mark.parametrize("tool, wrapper", [("maven", "mvnw"), ("gradle", "gradlew")])
def test_a_wrapper_without_the_right_to_run_gives_the_tester_the_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str, wrapper: str) -> None:
    run = java_run(tmp_path / "project", tool, JAVA_HELD)
    monkeypatch.setattr(execution_adapters, "os", _Linux())  # after the scan: the wrapper lost the right to run
    step, code, out = flow(run, java_answer(run))[-1]
    assert (step, code, out["code"]) == ("materialize", 2, "RUNNER_REQUEST"), out
    assert wrapper in out["human"] and "chmod" in out["human"] and "новый прогон" in out["human"], out["human"]


@pytest.mark.parametrize("tool, wrapper", [("maven", "mvnw.cmd"), ("gradle", "gradlew.bat")])
def test_the_fixture_gives_its_wrapper_the_right_to_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str, wrapper: str) -> None:
    given, real = [], Path.chmod  # a wrapper written by ``write_text`` has no right to run on Linux, and ``materialize`` refuses it there; Windows has no such right to give
    monkeypatch.setattr(Path, "chmod", lambda self, mode, **kwargs: given.append((self.name, mode)) or real(self, mode, **kwargs))
    java_run(tmp_path / "project", tool)
    assert (wrapper, 0o755) in given, given
