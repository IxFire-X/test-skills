"""v0.11 В11: a quote of an expectation that no document of the run has and a code file of its context has word for word — an entry of ``quality``."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import generator_run, new_run, stage_call, write_slot
from tools import pilot_state, project_inventory, stage_steps

DOCUMENTS = "Система сообщает «Item saved»."
CODE = 'NOT_FOUND = "has not been found"\nSAVED = "Item saved"\nFILE = "owners/find.html"\nKEY = "users.pkey"\nLABEL = "Two words"\nTEMPLATE = "record {name}"\n'


def _fragment(expected: str, *, data: str = "", title: str = "Проверка") -> dict:
    step = {"step_id": "STEP-x", "action": "Открыть", "test_data": data, "inputs": [], "expectations": [{"expectation_id": "EXP-x", "text": expected, "assertions": []}]}
    return {"test_cases": [{"case_id": "TC-x", "title": title, "objective": "", "preconditions": [], "steps": [step]}]}


def _quoted(fragment: dict, sources) -> dict | None:
    from tools.design_hints import quoted_from_code

    return quoted_from_code(fragment, sources)


def _found(fragment: dict, documents: str | None = DOCUMENTS) -> list[str]:
    entry = _quoted(fragment, lambda: None if documents is None else (documents, CODE))
    return [row["text"] for row in entry["cases"]] if entry else []


def test_a_quote_found_only_in_the_code_is_named() -> None:
    entry = _quoted(_fragment("Показано «has not been found»."), lambda: (DOCUMENTS, CODE))
    assert (entry["rule"], entry["code"]) == ("Q", "TEXT_FROM_CODE")
    assert entry["cases"] == [{"case_id": "TC-x", "step_id": "STEP-x", "text": "has not been found"}]
    assert "цитат" in entry["fix"] and "1 из 1" in entry["human"]


CODES = CODE + "INSERT INTO product VALUES ('FI-FW-02', 'Goldfish');\nstatus = 'USER_NOT_FOUND'; charset = 'UTF-8'; key = 'AB12'\n"


def _codes(expected: str, documents: str = DOCUMENTS, **case: str) -> list[str]:
    entry = _quoted(_fragment(expected, **case), lambda: (documents, CODES))
    return [row["text"] for row in entry["cases"]] if entry else []


@pytest.mark.parametrize(("expected", "code"), [("Указан код продукта FI-FW-02.", "FI-FW-02"), ("Ошибка USER_NOT_FOUND.", "USER_NOT_FOUND"),
                                                ("Код «FI-FW-02» показан.", "FI-FW-02"), ("Присвоен ключ AB12.", "AB12")])
def test_a_code_found_only_in_the_code_is_named(expected: str, code: str) -> None:
    assert _codes(expected) == [code]


@pytest.mark.parametrize("expected", ["Кодировка UTF-8.", "Кейс TC-12 выполнен.", "Указан код FI-FW-99.", "Слово USER и код ответа 404.",
                                      "Ответ по адресу /api/FI-FW-02.", "Шаблон {FI-FW-02}."])
def test_what_is_no_code_of_the_project_is_silent(expected: str) -> None:
    assert not _codes(expected)


def test_a_code_of_the_document_or_of_the_case_is_silent() -> None:
    assert not _codes("Указан код FI-FW-02.", documents="Товар fi-fw-02 есть в каталоге.")
    assert not _codes("Указан код FI-FW-02.", data="код — FI-FW-02")


def test_a_quote_the_code_has_not_is_silent() -> None:
    assert not _found(_fragment("Показано «nothing of the kind»."))


def test_a_quote_in_the_title_is_no_ground() -> None:
    assert _found(_fragment("Показано «has not been found».", title="Текст «has not been found»")) == ["has not been found"]


def test_a_quote_of_the_document_is_silent() -> None:
    assert not _found(_fragment('Показано "Item saved".'))


def test_a_value_of_the_case_is_silent() -> None:
    assert not _found(_fragment("В списке «Two words».", data="имя — Two words"))


@pytest.mark.parametrize("expected", ["Сейчас сообщение: «has not been found».", "Текущий текст ошибки «has not been found».",
                                      "Сервис в текущей версии отвечает «has not been found».", "В этом компоненте это «has not been found»."])
def test_a_case_marked_as_taken_from_the_code_is_silent(expected: str) -> None:
    assert not _found(_fragment(expected))


def test_file_names_and_codes_in_quotes_are_silent() -> None:
    assert not _found(_fragment("Открыт «owners/find.html», ключ «users.pkey», «record {name}», в коде ответа 404."))


def test_a_run_without_a_document_is_silent() -> None:
    assert not _found(_fragment("Показано «has not been found»."), documents=None)


def test_no_quote_reads_nothing() -> None:
    def sources() -> None:
        raise AssertionError("read")

    assert _quoted(_fragment("Запись видна в списке."), sources) is None


def _context(tmp_path: Path, files: dict[str, str], left_out: str = "") -> tuple:
    """A run whose context holds every file of *files* but *left_out*: the arguments of ``quote_sources``, the plan as one of a single context is."""
    project = tmp_path / "project"
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    root, attempt_id = new_run(project)
    baseline = pilot_state.derive_state(root)["attempts"][-1]["baseline_digest"].removeprefix("sha256:")
    inventory_digest = project_inventory.read_execution_baseline(project, root, root / "baselines" / f"{baseline}.json")["inventory_digest"]
    inventory = project_inventory.read_inventory_receipt(project, root, root / "inventories" / f"{inventory_digest.removeprefix('sha256:')}.json")
    chosen = [row["opaque_id"] for row in inventory["files"] if row["project_path"] in files and row["project_path"] != left_out]
    receipt = project_inventory.select_context_batches(inventory, project, chosen, byte_budget=4096)[0]["receipt"]
    context = pilot_state.publish_context_selection(root, attempt_id, receipt)
    return project, root, attempt_id, {"context_receipt_digest": context["digest"], "source_requirements": [{"text": "Текст требования"}]}


def test_the_stage_reads_no_file_outside_the_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import model_inputs

    monkeypatch.setattr(model_inputs, "_named_docs", lambda _project, _root: ["docs/named.dat"])
    files = {"docs/feature.md": "Требование о списке.\n", "docs/api.yml": "openapi: 3.0.0\ninfo: {title: contract}\n", "docs/named.dat": "a named document\n",
             "src/messages.py": "A = 'in the context'\n", "src/outside.py": "B = 'outside the context'\n", "data/ready.csv": "a ready case\n"}
    documents, code = model_inputs.quote_sources(*_context(tmp_path, files, "src/outside.py"))
    assert "Требование о списке." in documents and "Текст требования" in documents
    assert "contract" in documents and "a named document" in documents  # an API contract and a file of --docs are documents
    assert "in the context" in code and "outside the context" not in documents + code and "a ready case" not in documents + code


def test_a_context_without_a_document_gives_nothing_to_compare_with(tmp_path: Path) -> None:
    from tools.model_inputs import quote_sources

    assert quote_sources(*_context(tmp_path, {"src/messages.py": "A = 'code only'\n"})) is None


def test_a_dry_run_of_a_batch_names_the_quote(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stage_steps, "quote_sources", lambda *_args: ("", "has not been found"))
    run = generator_run(tmp_path)
    value = run["values"][0]
    value.pop("digest", None)
    value["test_cases"][0]["steps"][0]["expectations"][0]["text"] = "Показано «has not been found»."
    assert stage_call(capsys, "prepare", run["root"], run["stages"][0])[0] == 0
    write_slot(run["root"], run["stages"][0], value)
    code, out = stage_call(capsys, "submit", run["root"], run["stages"][0], "--dry-run")
    assert code == 0 and [entry["rule"] for entry in out["result"]["quality"]] == ["Q"]


def test_a_dry_run_looks_a_quote_up_in_a_run_of_one_context(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = generator_run(tmp_path)
    value = run["values"][0]
    value.pop("digest", None)
    value["test_cases"][0]["steps"][0]["expectations"][0]["text"] = "Показано «has not been found»."
    assert stage_call(capsys, "prepare", run["root"], run["stages"][0])[0] == 0
    write_slot(run["root"], run["stages"][0], value)
    code, out = stage_call(capsys, "submit", run["root"], run["stages"][0], "--dry-run")
    assert code == 0, out
