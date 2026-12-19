"""v0.10.1, package I3 (N2 of the security review of 1a36e718): ``report`` removes a page of the acceptance only where the package wrote it — a file of the name the package gives its page
(``<document_id>.r<N>.priemka.html``, ``document_id`` of the schema) that holds the head of the page of the package.  Any other ``*.priemka.html`` in ``published/`` is the person's."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_pack_profile import copy_profile
from tools import pult_page, run_report

HEAD_OF_0_10_0 = ('<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                  '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">\n<title>Камертон</title>').encode("utf-8")
PAGE = pult_page.page({"run": "abcdef12"})
DATA = b'\n<script type="application/json" id="data">{}</script>'


@pytest.mark.parametrize("name", ["TCDOC-pilot.r1.priemka.html", "TCDOC-a.r12.priemka.html", "TCDOC-x_y-z.0.r3.priemka.html", "TCDOC-9.r1.priemka.html"])
def test_a_name_the_report_gives_its_page_is_its_own(name: str) -> None:
    assert run_report._own_page(name, PAGE)


@pytest.mark.parametrize("name", ["notes.priemka.html", "TCDOC-pilot.priemka.html", "TCDOC-pilot.rx.priemka.html", "TCDOC-.r1.priemka.html", "TCDOC-A.r1.priemka.html", "TCDOC-a b.r1.priemka.html",
                                  "TCDOC-a.r1.priemka.html.bak", "tcdoc-a.r1.priemka.html", "TCDOC-a..r1.priemka.html", "TCDOC-a.r1.priemka.htm", "my.TCDOC-a.r1.priemka.html", "TCDOC-a.r.priemka.html"])
def test_a_name_that_is_none_of_its_own_is_not(name: str) -> None:
    assert not run_report._own_page(name, PAGE)


@pytest.mark.parametrize("data", [b"", b"<html>my page</html>", "<!DOCTYPE html>\n<html><title>Камертон</title>".encode("utf-8"), b"x" * 5000 + HEAD_OF_0_10_0 + DATA, "<title>Камертон</title>".encode("utf-8") + DATA,
                                  HEAD_OF_0_10_0 + b"\n<p>no data</p>", b"<!DOCTYPE html>\n<html><title>Other</title>" + DATA,
                                  b"<!DOCTYPE html>\n" + b"x" * 2500 + "<title>Камертон</title>".encode("utf-8") + DATA])
def test_a_file_that_has_not_the_head_of_the_page_is_not_its_own(data: bytes) -> None:
    assert not run_report._own_page("TCDOC-pilot.r1.priemka.html", data)


def test_a_page_written_by_0_10_0_is_its_own() -> None:
    assert run_report._own_page("TCDOC-pilot.r1.priemka.html", HEAD_OF_0_10_0 + b"\n<style>\n</style>" + DATA)


def test_the_page_the_template_gives_has_the_head_of_0_10_0() -> None:
    assert PAGE.startswith(HEAD_OF_0_10_0)


def test_a_file_of_the_person_stays_where_the_old_page_of_the_run_goes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pult
    from tools.run_report import write_report

    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    flows._cases_to_effective(pack, run)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    assert flows._cli(pack, "tools.run_pipeline", "finish", *coordinates)[0] in (0, 1)
    assert flows._cli(pack, "tools.run_pipeline", "report", *coordinates)[0] == 0
    published = run["run_root"] / "published"
    [page] = published.glob("*.priemka.html")
    mine = {"notes.priemka.html": b"<html>my notes</html>", "TCDOC-mine.r1.priemka.html": b"<!DOCTYPE html>\n<p>mine</p>"}
    for name, data in mine.items():
        (published / name).write_bytes(data)
    monkeypatch.setattr(pult, "build", lambda *_args, **_given: (_ for _ in ()).throw(KeyError("x")))
    write_report(run["project"], run["run_root"].name)
    assert not page.exists() and {path.name: path.read_bytes() for path in published.glob("*.priemka.html")} == mine
