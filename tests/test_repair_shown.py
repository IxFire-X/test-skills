"""The change of the repair in the report: printed only where the second model accepted the very answer that is shown and the text is safe to print (security V3-U5, V3-U6, V3-U7)."""
from __future__ import annotations

import pytest

from tools import model_records, repair_circle as rc, run_journal
from tools.run_report import _repair_lines

PATH = "src/test/java/p/OwnerTest.java"
BEFORE = "class OwnerTest {\n    void find() {\n        old();\n    }\n}\n"
AFTER = BEFORE.replace("old();", "fresh();")
ASKED = "sha256:" + "a" * 64
LATER = "sha256:" + "b" * 64
ACCEPTED = "Готовая правка — вторая модель приняла. В проект пакет её не записал: примените сами и запустите тесты."


class _Circle:
    """A journal and the two answers of a repair, faked where ``report_facts`` reads them."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, before: str = BEFORE, after: str = AFTER, path: str = PATH, verdict: str = "ПРИНЯТЬ", reason: str = "it is right",
                 asked: bool = True, later: str | None = None, broken: bool = False, self_review: bool = False, quote: str = "a requirement", verdict_reason: str = "the address was wrong",
                 said: str = "read", warnings: tuple[str, ...] = (), module: str = ".") -> None:
        def event(kind: str, stage: str, digest: str) -> dict:
            return {"attempt_id": "A", "stage_instance_id": stage, "event_type": kind, "artifact_digest": digest}

        events = [event("MODEL_REQUESTED", rc.GENERATOR_STAGE, ASKED), event("MODEL_RESPONSE_RECEIVED", rc.GENERATOR_STAGE, ASKED), event("CANDIDATE_PUBLISHED", rc.GENERATOR_STAGE, ASKED)]
        if asked:
            events += [event("REVIEW_REQUESTED", rc.REVIEWER_STAGE, ASKED), event("MODEL_REQUESTED", rc.REVIEWER_STAGE, ASKED), event("MODEL_RESPONSE_RECEIVED", rc.REVIEWER_STAGE, LATER)]
        if later:
            events.append(event("MODEL_RESPONSE_RECEIVED", rc.GENERATOR_STAGE, later))
        answer = {"verdicts": [{"group": "G1", "side": "test", "case_id": "TC-1", "quote": quote, "reason": verdict_reason}], "files": [{"file_id": "f1", "path": path, "content": after}]}
        review = {"repair_review": {"verdict": verdict, "reason": reason, "group_reviews": [{"group": "G1", "agree": verdict == "ПРИНЯТЬ", "reason": said}]}}

        def read(root, attempt, stage, digest):
            if broken and stage == rc.GENERATOR_STAGE:
                raise ValueError("model stage artifact readback mismatch")
            return {"artifact": {"artifacts": answer if stage == rc.GENERATOR_STAGE else review, "warnings": list(warnings) if stage == rc.GENERATOR_STAGE else []}}

        group = {"group": "G1", "count": 1, "class": "setup", "cases": ["TC-1"]}
        context = {"document": {"groups": [group], "groups_omitted": 0, "selected_count": 1}, "rows": [], "groups": [], "requirements": {"TC-1": [quote]}, "case_texts": {},
                   "before": {path: ("f1", before)}, "tables": {"names": {}}, "language": "java", "module": module}
        monkeypatch.setattr(run_journal, "derive_state", lambda root: {"events": events})
        monkeypatch.setattr(model_records, "read_model_stage_artifact", read)
        monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: context)
        monkeypatch.setattr(rc, "without_closed", lambda context, value: value)
        monkeypatch.setattr(rc, "_group_untouched", lambda context, index, given: False)
        monkeypatch.setattr(rc, "_shared_helpers", lambda context, value, given: [])
        monkeypatch.setattr(rc, "_self_review", lambda root, attempt: self_review)

    def text(self) -> str:
        return "\n".join(_repair_lines({"repair": rc.report_facts("project", "root", "A")}))


def test_the_accepted_change_is_shown_as_a_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch).text()

    assert ACCEPTED in text
    for line in ("> ```diff", f"> --- a/{PATH}", f"> +++ b/{PATH}", "> -        old();", "> +        fresh();", "> ```"):
        assert line in text.split("\n"), line


def test_the_names_of_the_diff_are_from_the_root_of_the_project_where_the_tests_are_of_a_module(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = _Circle(monkeypatch, module="owners-service").text().split("\n")

    assert f"> --- a/owners-service/{PATH}" in lines and f"> +++ b/owners-service/{PATH}" in lines


def test_a_refused_change_is_not_shown_and_the_report_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, verdict="ОТКЛОНИТЬ", reason="the request now goes to another resource.").text()

    assert "Вторая модель правку не приняла: the request now goes to another resource. Правку не показываю — разберите эти тесты сами." in text
    assert "fresh" not in text and "```" not in text


def test_no_review_no_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, asked=False).text()

    assert "ревью не запрашивали" in text and "fresh" not in text and "```" not in text


def test_a_diff_of_an_answer_after_the_review_is_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, later=LATER).text()

    assert "Правку не показываю: ответ правщика не тот, что смотрела вторая модель." in text and "fresh" not in text and "```" not in text


def test_an_answer_replaced_in_its_file_is_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, broken=True).text()

    assert "Правку не показываю: ответ правщика не читается." in text and "fresh" not in text and "```" not in text


def test_a_self_review_is_not_called_a_second_model(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, self_review=True).text()

    assert "Готовая правка — ревью в той же сессии (SELF) её приняло." in text and "вторая модель приняла" not in text and "+        fresh();" in text


def test_a_fence_in_the_diff_stays_inside(monkeypatch: pytest.MonkeyPatch) -> None:
    hostile = ["```", "````", "~~~", "> quoted", "# heading", "<img src=x onerror=alert(1)>"]
    after = BEFORE.replace("        old();", "\n".join(hostile))
    lines = _Circle(monkeypatch, after=after).text().split("\n")

    start = lines.index("> `````diff")
    end = lines.index("> `````", start + 1)
    block = lines[start + 1:end]
    assert all(line.startswith("> ") or line == ">" for line in block)
    for text in hostile:
        assert "> +" + text in block, text


@pytest.mark.parametrize("sign", ["\u202e", "\u200b", "\x1b", "\u2028"])
def test_invisible_signs_hide_the_diff(monkeypatch: pytest.MonkeyPatch, sign: str) -> None:
    text = _Circle(monkeypatch, after=BEFORE.replace("old();", f"fresh(\"{sign}\");")).text()

    assert "Правку не показываю: в правке есть невидимые знаки." in text and "fresh" not in text and "```" not in text


TOKEN = "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiJxIn0.c2lnbmF0dXJl"  # split: the repository keeps no token
PASSWORD = "Adm1n" + "Secret99"
WHERE = f": .pilot-runs/root/model-stage-artifacts/A/{ASKED.removeprefix('sha256:')}.json (новый текст — в поле content)."  # the file of the answer the change stands in


@pytest.mark.parametrize("line, secret", [(f'header("Authorization", "Bearer {TOKEN}");', TOKEN), (f'String password = "{PASSWORD}";', PASSWORD),
                                          (f'header("Authorization", "Basic " + "x"); apiKey = "{PASSWORD}";', PASSWORD),
                                          (f'// password: {PASSWORD}', PASSWORD)])  # a comment of a source: the rules of a file do not read it, the rules of a shown text do
def test_a_token_in_the_change_hides_it(monkeypatch: pytest.MonkeyPatch, line: str, secret: str) -> None:
    added = _Circle(monkeypatch, after=BEFORE.replace("old();", line)).text()
    removed = _Circle(monkeypatch, before=BEFORE.replace("old();", line)).text()

    for text in (added, removed):
        assert "Правку не показываю: в правке похожее на пароль или токен — смотрите файл прогона" + WHERE in text and secret not in text and "```" not in text


def test_a_token_in_the_name_of_the_module_hides_the_change(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, module=TOKEN).text()

    assert "Правку не показываю: в правке похожее на пароль или токен — смотрите файл прогона" + WHERE in text and TOKEN not in text and "```" not in text


def test_a_token_elsewhere_in_the_file_hides_it(monkeypatch: pytest.MonkeyPatch) -> None:
    before = BEFORE.replace("class OwnerTest {\n", f'class OwnerTest {{\n    String password = "{PASSWORD}";\n\n\n\n\n')

    text = _Circle(monkeypatch, before=before, after=before.replace("old();", "fresh();")).text()

    assert "Правку не показываю: в правке похожее на пароль или токен — смотрите файл прогона" + WHERE in text and "```" not in text and PASSWORD not in text


@pytest.mark.parametrize("line", ["assertThat(x).isEqualTo(1);", "with pytest.raises(ValueError):", "self.assertRaises(ValueError, f)", "pytest.skip('later')",
                                  "@pytest.mark.skipif(True, reason='x')", "self.skipTest('x')", "pytest.importorskip('requests')", "@pytest.mark.xfail"])
def test_a_change_of_a_check_is_not_shown(monkeypatch: pytest.MonkeyPatch, line: str) -> None:
    added = _Circle(monkeypatch, after=BEFORE.replace("old();", line)).text()
    removed = _Circle(monkeypatch, before=BEFORE.replace("old();", line)).text()

    for text in (added, removed):
        assert "Правку не показываю: она меняет строку с проверкой (assert, raises, skip, xfail, assume, abort) — сверьте её по файлу прогона" + WHERE in text and "```" not in text


def test_an_unchanged_check_near_the_change_does_not_hide_it(monkeypatch: pytest.MonkeyPatch) -> None:
    before = BEFORE.replace("old();", "old();\n        assertThat(x).isEqualTo(1);")

    assert "+        fresh();" in _Circle(monkeypatch, before=before, after=before.replace("old();", "fresh();")).text()


def test_the_ends_of_lines_are_not_part_of_the_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    crlf = BEFORE.replace("\n", "\r\n")

    assert "+        fresh();" in _Circle(monkeypatch, before=crlf, after=AFTER.replace("\n", "\r\n")).text()
    assert "Правку не показываю: в ней изменены только концы строк." in _Circle(monkeypatch, before=BEFORE, after=crlf).text()


def test_a_path_that_does_not_print_hides_the_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _Circle(monkeypatch, path="src/test/java/p/Owner\x07Test.java").text()

    assert "Правку не показываю: имя файла в ней не печатается." in text and "```" not in text
