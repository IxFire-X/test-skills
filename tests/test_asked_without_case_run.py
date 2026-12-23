"""В11 Ш2 by the real commands: a run of five requirements whose first batch asks the analyst about one of its two and writes no case for it — ``finish``, the report, the page and
the reviewer's view say so, and nothing says that every requirement is covered."""
from __future__ import annotations

import contextlib
import io
import json
import re
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_asked_without_case import WHY, _batch
from tools import run_pipeline, run_report


def _json(*argv: str) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        run_pipeline.main(list(argv))
    return json.loads(out.getvalue())


@pytest.fixture(scope="module")
def walked(cases_only_pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    run = flows._front(cases_only_pack, tmp_path_factory.mktemp("asked"), "cases-only-v1", requirements=5)
    plan, context = (json.loads(Path(run[key]).read_bytes()) for key in ("plan", "context"))
    asking = _batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)])
    Path(run["fragments"][0]).write_bytes(json.dumps(asking, ensure_ascii=False).encode("utf-8"))
    flows._cases_to_effective(cases_only_pack, run)
    project, root = run["project"], run["run_root"]
    said = _json("finish", "--project", str(project), "--run", root.name)
    run_report.write_report(project, root.name)
    [view] = [path for path in (root / "review-views").glob("*.md") if "Требования" in path.read_text(encoding="utf-8")]
    [page] = sorted((root / "published").glob("*.priemka.html"))
    data = json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])
    return {"id": asking["requirements"][1]["requirement_id"], "line": "1", "summary": said["human_summary"], "report": (root / "report.md").read_text(encoding="utf-8"),
            "json": json.loads((root / "report.json").read_bytes()), "view": view.read_text(encoding="utf-8"), "page": data,
            "questions": "\n".join(path.read_text(encoding="utf-8") for path in root.rglob("questions-for-analyst.md"))}


def test_finish_says_the_requirement_waits_for_the_analyst(walked: dict) -> None:
    assert "Без кейса, ждут ответа аналитика: " in walked["summary"], walked["summary"]


def test_the_report_says_it_at_the_top_and_in_its_facts(walked: dict) -> None:
    head = walked["report"].split("## ", 2)[1]
    assert "Кейсы есть у 4 из 5 требований документа." not in head  # five of five: one of the two canonical requirements of line 1 is covered
    assert "ждёт ответа аналитика" in walked["report"], walked["report"][:1500]
    assert "Без кейса: ." not in walked["report"]
    assert [row["requirement"] for row in walked["json"]["acceptance"]["awaiting"]] == [walked["id"]]


def test_the_reviewer_sees_the_requirement_its_question_and_its_line(walked: dict) -> None:
    part = walked["view"].split("## Требования без кейса", 1)[1].split("## ", 1)[0]
    assert walked["id"] in part and WHY in part and "Пользователь видит список значений." in part
    assert "набор не возвращает" in part  # how a dispute is written, so the reviewer does not hang it on a case


def test_the_page_says_the_requirement_waits(walked: dict) -> None:
    said = [row for row in walked["page"]["requirements"] if "аналитик" in (row.get("cut", "") + row.get("cut_part", ""))]
    assert said and re.search("ждёт ответа аналитика", said[0].get("cut", "") + said[0].get("cut_part", ""))


def test_the_question_stands_in_the_file_the_analyst_answers(walked: dict) -> None:
    assert WHY in walked["questions"]
