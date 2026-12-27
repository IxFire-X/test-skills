"""The reviewer says the document does set the outcome of a requirement the generator only asked about: a ``BLOCKING`` finding that names that requirement alone.  By the real
commands: the set is accepted whole, and ``finish``, the report and the page tell the person of the dispute beside the requirement."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import helpers_review, test_profile_flows as flows
from tests.helpers_review import candidate_file
from tests.helpers_run import document_digest_of, put_json
from tests.test_asked_without_case import _batch
from tests.test_asked_without_case_run import _json
from tools import assemble_sections, run_report

WORDS = "Строка документа задаёт,\nчто пользователь видит список."


def _disputing(run: dict) -> str:
    """The answer of the reviewer: one dispute of the requirement listed without a case, and a trifle about a case."""
    candidate_file(run)
    candidate = json.loads((run["tmp"] / "candidate.json").read_bytes())
    named = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": document_digest_of(run["tmp"] / "candidate.json")}
    findings = [{"severity": "BLOCKING", "code": "OUTCOME_IS_SET", "message": WORDS, "evidence": ["requirements"], "related_ids": candidate["requirements_without_case"]},
                {"severity": "WARNING", "code": "WORDING", "message": "Мелочь в цели кейса.", "evidence": ["case"], "related_ids": [candidate["test_cases"][-1]["case_id"]]}]
    report = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ", "candidate": named, "effective": None, "reviewed_case_ids": [case["case_id"] for case in candidate["test_cases"]],
              "corrections": [], "findings": findings}
    return put_json(run["tmp"] / "review.json", {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []})


@pytest.fixture(scope="module")
def walked(cases_only_pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    run = flows._front(cases_only_pack, tmp_path_factory.mktemp("disputed"), "cases-only-v1", requirements=5)
    plan, context = (json.loads(Path(run[key]).read_bytes()) for key in ("plan", "context"))
    Path(run["fragments"][0]).write_bytes(json.dumps(_batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)]), ensure_ascii=False).encode("utf-8"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(helpers_review, "verdict_file", _disputing)
        flows._cases_to_effective(cases_only_pack, run)
    project, root = run["project"], run["run_root"]
    said = _json("finish", "--project", str(project), "--run", root.name)
    run_report.write_report(project, root.name)
    assembled = assemble_sections.assemble(project, [root.name])
    [page] = sorted((root / "published").glob("*.priemka.html"))
    data = json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])
    return {"project": project, "root": root, "assembled": assembled["without_case"], "summary": said["human_summary"], "report": (root / "report.md").read_text(encoding="utf-8"), "raw": (root / "report.json").read_text(encoding="utf-8"), "page": data,
            "questions": (root / "questions-for-analyst.md").read_text(encoding="utf-8")}


def test_the_set_is_accepted_whole(walked: dict) -> None:
    acceptance = json.loads(walked["raw"])["acceptance"]
    assert (acceptance["outcome"], acceptance["removed"], acceptance["accepted"]) == ("ACCEPTED_WHOLE", 0, acceptance["generated"])


def test_finish_names_the_dispute(walked: dict) -> None:
    assert "Ревьюер спорит" in walked["summary"] and "otvety.md" in walked["summary"], walked["summary"]


PRICE = "Из-за файла ответов все кейсы напишутся заново."


@pytest.mark.parametrize("answers_file", [False, True], ids=["the run had none", "the run has the file of answers"])
def test_the_dispute_says_that_every_case_is_written_anew_only_where_that_is_so(walked: dict, monkeypatch: pytest.MonkeyPatch, answers_file: bool) -> None:
    """A run that already has the file of answers rewrites only the cases of the requirements with a new answer (live review 27.12)."""
    monkeypatch.setattr("tools.doc_sections.is_answers_file", lambda _path: answers_file)
    said = _json("finish", "--project", str(walked["project"]), "--run", walked["root"].name)["human_summary"]
    assert "требование снова получит генератор." in said and (PRICE in said) is not answers_file, said


def test_the_assembly_of_sections_says_the_reviewer_disputes_it(walked: dict) -> None:
    assert "ждёт ответа аналитика, ревьюер спорит" in walked["assembled"], walked["assembled"]


def test_the_report_has_the_words_beside_the_requirement_and_what_to_do(walked: dict) -> None:
    head = walked["report"].split("## ", 2)[1]
    assert "Строка документа задаёт, что пользователь видит список." in head and "otvety.md" in head, head


def test_the_numbers_of_the_report_count_the_disputes_and_hold_no_words(walked: dict) -> None:
    acceptance = json.loads(walked["raw"])["acceptance"]
    assert acceptance["disputes"] == 1 and [row["disputed"] for row in acceptance["awaiting"]] == [True]
    assert "пользователь видит список." not in walked["raw"].replace("\\n", " ")


def test_the_page_says_the_dispute_beside_the_requirement(walked: dict) -> None:
    said = " ".join(row.get("cut", "") + row.get("cut_part", "") for row in walked["page"]["requirements"])
    assert "ревьюер считает, что исход задан" in said and "пользователь видит список." in said


def test_a_dispute_does_not_silence_the_trifles_of_the_review(walked: dict) -> None:
    assert json.loads(walked["raw"])["review_notes"]["count"] == 1
    assert "Мелочь в цели кейса." in walked["questions"] and "вернуло на доработку" not in walked["questions"]  # no case went back: the notes are of a whole accepted set
