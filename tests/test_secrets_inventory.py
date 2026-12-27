"""Package A, the secrets of the inventory (review 9b2e8a65, S1-S7): what a secret rule leaves out and what it keeps, the walk of the
tree stamp past a junction, «**/x» at the root, the runs of the package out of discovery, and overlapping context roots refused."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_stage_steps import _junction
from tests.test_two_repos import _declare, _stand
from tools.project_inventory import InventoryError, _secret_rule, skillsrc_context, tree_stamp as _tree_stamp
from tools.scan_rules import include_mode
from tools.stack_catalog import confined_files


@pytest.mark.parametrize(("rel", "data", "rule"), [
    ("config/app.json", b'{"api_key": "abcd1234efgh5678"}', "token-assignment-v1"),  # S1: a quoted key in settings
    ("config/app.yaml", b'"access_token": "zz9988xxyyqq"\n', "token-assignment-v1"),
    ("config/settings.json", b'{"token": "abcdef123456"}', "token-assignment-v1"),
    ("docs/req.md", b'"password": "Secret-123"', None),  # an example in a document: the task document stays
    ("api/login.bru", b'"password": "password123"', None),
    ("conf/app.ini", b"password = hunter2\n", "password-assignment-v1"),  # S2: any length, more settings formats
    ("conf/app.toml", b'password = "x!y"\n', "password-assignment-v1"),
    ("conf/db.cfg", b"secret=abc\n", "password-assignment-v1"),
    ("deploy.sh", b"PASSWORD=hunter2\n", "password-assignment-v1"),
    ("deploy2.sh", b'PASSWORD="$1"\n', None),  # a reference of the script, no secret
    ("env.sh", b"export DB_PASSWORD=hunter2\n", "password-assignment-v1"),  # review 7d38d7ce: the usual form of a script
    ("env2.sh", b'export PASSWORD="$1"\n', None),
    ("env3.sh", b"DB_PASSWORD=${DB_PASSWORD:=s3cr3t!}\n", "password-assignment-v1"),  # review 6778d0da: a default is a value
    ("env4.sh", b'export PASSWORD="${PASSWORD:-secret}"\n', "password-assignment-v1"),
    ("env5.sh", b"PASSWORD=${PASSWORD}\n", None),
    ("env6.sh", b"PASSWORD=${PASSWORD:-}\n", None),
    ("app/application.yml", b'openapi:\n  title: x\n"api_key": "abcd1234efgh"\n', "token-assignment-v1"),  # a block «openapi:» is no spec
    ("api/openapi.yaml", b'openapi: 3.0.1\n"api_key": "abcd1234efgh"\n', None),
    ("api/openapi.json", b'{\n  "openapi": "3.0.0",\n  "example": {"api_key": "abcd1234efgh"}}', None),  # a spec is a document
    ("notes.txt", b"password: hunter2\n", None),  # .txt is a document format
    ("secrets.json", b"{}", "secret-filename-v1"),  # S3: the plural
    ("passwords.txt", b"x", "secret-filename-v1"),
    ("api_keys.yaml", b"x: 1", "secret-filename-v1"),
    ("tokens.json", b"{}", None),  # design tokens
    ("prod.env", b"A=1", "filename-dotenv-v1"),
    ("secrets.env", b"A=1", "filename-dotenv-v1"),
    ("putty.ppk", b"x", "private-extension-v1"),
    ("key.asc", b"-----BEGIN PGP PRIVATE KEY BLOCK-----\nx", "private-key-pem-v1"),
])
def test_a_secret_rule_leaves_out_its_file_and_keeps_the_others(rel: str, data: bytes, rule: str | None) -> None:
    found = _secret_rule(Path(rel), data, rel)
    assert (found and found[0]) == rule


def test_the_tree_stamp_does_not_walk_into_a_junction(tmp_path: Path) -> None:
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "far.txt").write_text("x", encoding="utf-8")
    (tmp_path / "project").mkdir()
    _junction(tmp_path / "project" / "link", tmp_path / "outside")
    assert {row[0] for row in _tree_stamp(tmp_path / "project", ())} <= {"link"}  # a symbolic link has a record of its own (Linux), a junction has none; nothing behind either


def test_a_glob_from_any_depth_matches_at_the_root_too() -> None:
    assert include_mode("secrets-notes.md", ["**/secrets-notes.md"]) == include_mode("docs/secrets-notes.md", ["**/secrets-notes.md"]) == "full"


def test_discovery_does_not_read_the_runs_of_the_package(tmp_path: Path) -> None:
    (tmp_path / ".pilot-runs" / "run").mkdir(parents=True)
    (tmp_path / ".pilot-runs" / "run" / "report.md").write_text("# report", encoding="utf-8")
    (tmp_path / "req.md").write_text("# req", encoding="utf-8")
    assert [path.name for path in confined_files(tmp_path)] == ["req.md"]


def test_overlapping_context_roots_are_refused_with_the_key_to_fix(tmp_path: Path) -> None:
    root = _stand(tmp_path)
    (root / "app" / "src").mkdir(exist_ok=True)
    _declare(root, ["app", "app/src"])
    with pytest.raises(InventoryError) as refused:
        skillsrc_context(root, root / "autotests")
    assert str(refused.value) == "CONTEXT_ROOT_INVALID: app/src: пересекается с другим корнем paths.context — оставьте в .skillsrc у модуля один из них"


def test_an_init_answer_with_overlapping_context_roots_names_both(tmp_path: Path) -> None:
    from tools.discover_project import discover_project
    from tools.init_skillsrc import InitError, _tests_only_context

    root = _stand(tmp_path)
    answers = {"module:autotests:service_url_env": "APP_URL", "module:autotests:paths.context": "app,app/src"}
    with pytest.raises(InitError) as refused:
        _tests_only_context(root, discover_project(root), answers, set())
    assert str(refused.value) == "app/src: пересекается с app — назовите один из них"  # approved 27.11


def test_the_init_cli_prints_the_overlap_and_its_fix(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    from tests.test_two_repos import _past_the_stand

    root = _stand(tmp_path)
    answers, questions = _past_the_stand(root)
    answers.update({key: question["options"][0]["id"] for key, question in questions.items()})
    answers[next(key for key in questions if key.endswith(":paths.context"))] = "app,app/src"
    (root / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    ran = subprocess.run([sys.executable, "-m", "tools.init_skillsrc", "--project", str(root), "--answers", str(root / "answers.json"), "--write"],
                         cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8")
    output = json.loads(ran.stdout)
    assert (output["message"], output["fix"]) == ("app/src: пересекается с app — назовите один из них", "ответ на вопрос о коде приложения — путь папки от корня проекта вне модуля (несколько — через запятую), без пересечений между ними")  # approved 27.11, п. 10 and п. 12


@pytest.mark.parametrize("name, rule", [
    *((name, "secret-filename-v1") for name in ("passwords (1).txt", "passwords - копия.txt", "passwords - Copy (2).txt", "credentials (1).json", "my passwords.txt", "secrets(1).json", "Password-reset (1).md")),
    *((name, "filename-dotenv-v1") for name in (".env - копия", ".env (1)", ".envrc", ".env-local", ".env_old", "prod.env - Copy", "prod.env (2)")),
    *((name, "private-extension-v1") for name in ("id_rsa (1)", "server.key (1)", "server (1).key", "vault.kdbx (1)", "client.p12 - копия")),
    *((name, None) for name in ("Password reset.md", "Token refresh rules (1).md", "Правила (secret santa).md", "notes (1).txt", "passwordless login.txt", ".environment.md", "environment.txt", "my.envelope")),
    *((name, None) for name in ("Reset password.txt", "Get token.bru", "Get token (1).bru", "Forgot password.bru", "Password reset.docx", "Change password.json", "Client credentials.bru",
                                "API keys.postman_collection.json", "Password policy.html", "password reset.csv", "Сброс password.txt")),  # one word of a name of requirements, as v0.11 read them
])
def test_a_copy_of_a_file_of_secrets_is_left_out_as_the_file_is(name: str, rule: str | None) -> None:
    found = _secret_rule(Path(name), b"x", name)
    assert (found[0] if found else None) == rule


# ---- «password» in the name of a page, a request or a migration ------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["09-login-empty-password.bru", "11-login-wrong-password.bru", "21-update-password-shorter-than-8-chars-should-reject.bru", "reset_password.html", "reset_password.mjml",
                                  "0230_add_forgot_password.xml", "0212_add_force_password_reset_config.xml", "0152_update_password_validation_policy.xml", "change-password.http"])
def test_a_page_a_request_or_a_migration_about_a_password_is_read(name: str) -> None:
    """Live: 14 such files of three projects were kept from the model for the word in the name, the requests of a wrong login among them."""
    assert _secret_rule(Path(name), b"x", name) is None
    assert _secret_rule(Path(name), b"x", name, former=True) == ("secret-filename-v1", "credential-material"), "a run of an earlier version keeps its list"


@pytest.mark.parametrize("name", ["db_password.txt", "db-password.xml", "password.xml", "password.html", "prod-password.http", "login-password.xml", "passwords.xlsx", "reset-passwords.html", "reset-password-token.xml",
                                  "update-secret.http", "change-credentials.xml", "reset_password.json", "reset_password.yaml", "reset_password.txt", "reset_password.properties", "encrypt_existing_passwords.xml"])
def test_a_name_that_may_be_of_a_file_with_a_password_stays_closed(name: str) -> None:
    found = _secret_rule(Path(name), b"x", name)
    assert found is not None and found[0] == "secret-filename-v1"


def test_the_content_of_an_opened_name_is_judged_as_of_any_file() -> None:
    assert _secret_rule(Path("reset_password.xml"), b"<user><password>Zq8!kd02Lm</password></user>", "reset_password.xml") is not None
    assert _secret_rule(Path("login-wrong-password.bru"), b"auth:basic {\n  password: Zq8kd02LmQ\n}\n", "login-wrong-password.bru") is not None
