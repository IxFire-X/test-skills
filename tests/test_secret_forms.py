"""The forms a password is written in, one table: where it stands, what is written, and which rule catches it — or that it passes.
In a cell of a CSV of cases the value is replaced and the file taken («replaced»).
The second test reads the section of README about passwords and asks the package about every example in backticks."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from tools import cases_import, project_inventory

ROOT = Path(__file__).resolve().parents[1]
TOKEN, PASSWORD, URL = "token-assignment-v1", "password-assignment-v1", "url-credentials-v1"
GITHUB, AWS = "github-token-v1", "aws-key-v1"
REPLACED = "replaced"  # a CSV of cases taken with the value hidden (<пароль>), by the rules of the cells or the rules of documents read in a cell
PASSES = None
P, V, Q = "P@ssw0rd!2024", "S3cretPass99", "Qwerty123!"  # invented
BS = chr(92)  # a backslash by its code: no editor turns the escape after it into the character

STEPS = {name: f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result")}
COLUMNS = ("Name", "Objective", "Precondition", *STEPS)
HEADER = ["Name", "Objective", "Precondition", "Labels", *STEPS.values()]


def _csv(column: str, said: str) -> bytes:
    row = {"Name": "Вход", STEPS["Step"]: "Открыть форму", STEPS["Expected Result"]: "Форма открыта", STEPS.get(column, column): said}
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, [row.get(name, "") for name in HEADER]])
    return stream.getvalue().encode("utf-8")


def verdict(where: str, said: str | bytes) -> str | None:
    """``where``: the path of a file, or «cell <column>» of a CSV of cases.  What refuses it: the name of the rule; ``REPLACED`` for a cell taken with its value hidden; or nothing."""
    if where.startswith("cell "):
        data = _csv(where[5:], said)
        try:
            _cases, note = cases_import.refuse_secrets(Path("C:/p"), "cases.csv", data, cases_import.read_cases(data, hide=False))
        except cases_import.CasesImportError as refused:
            assert refused.code == "IMPORT_CSV_SECRET", refused
            return re.search(r"правило секретов (\S+)", str(refused)).group(1)  # only a rule of the file refuses a cell now
        return REPLACED if note else PASSES
    rule = project_inventory._secret_rule(Path("C:/p") / where, said if isinstance(said, bytes) else said.encode("utf-8"), where)
    return rule and rule[0]


def _rows(rule: str | None, where: str, *texts: str | bytes) -> list[tuple[str, str | bytes, str | None]]:
    return [(where, text, rule) for text in texts]


TABLE = [
    # a document: a key and a value, as written
    *_rows(TOKEN, "docs/a.md", f"password: {P}", f"secret: {P}", "token: abc!defgh123", "api_key: k3y!value99", f"access_token: {P}",
           f"auth_token: {P}", f"userPassword: {P}", f"DB_PASSWORD={P}", "password: S3cretPa", "password: Welcomes!", "password: Welcome."),
    *_rows(TOKEN, "docs/a.md", f'пароль = "{V}"', f"пароль: {P}", f"ПАРОЛЬ: {P}", f"pwd={V}", "пароль: Секретик1",
           f'password = "{P}"', "secret: 'P@ssw0rd!2024'", f"password = «{P}»", f"password: “{V}”", 'password: "$Adm1nPass"'),
    *_rows(TOKEN, "docs/a.txt", f"Password = {P}", f"password = „{V}“"),
    *_rows(TOKEN, "docs/a.html", f"<p>password: {P}</p>", f"<p>password = &quot;{V}&quot;</p>",
           f'<p>{{&quot;password&quot;: &quot;{V}&quot;}}</p>'),
    *_rows(TOKEN, "docs/a.adoc", f"password: {P}"),
    *_rows(TOKEN, "docs/a.rst", f"password: {P}"),
    *_rows(TOKEN, "docs/a.csv", f"name,note\nвход,password: {P}\n", f'name,note\nвход,"password = ""{V}"""\n'),
    *_rows(TOKEN, "docs/a.json", '{"note": "password: %s"}' % P, '{"note": "password = %s"%s%s""}' % (BS, V, BS),
           '{"note": "password = %su0022%s%su0022"}' % (BS, V, BS), '{"ex": "{%s"password%s": %s"%s%s"}"}' % (BS, BS, BS, V, BS)),
    *_rows(TOKEN, "docs/a.yaml", f'note: "password: {P}"\n', f"note: 'password = ''{V}'''\n"),
    *_rows(TOKEN, "docs/a.xml", f"<n>password = &QUOT;{V}&QUOT;</n>"),
    *_rows(TOKEN, "docs/a.md", f"password = &quot;{V}&quot;", f"password: `{V}`", f"**password**: {V}", f"**password:** {V}",
           f"| password | {V} |", f"| **Пароль** | `{Q}` |", f"password => {V}", f"password -> {V}", f"password - {V}", f"Пароль — {P}",
           "password: **S3cretPass99**", "password: P@ss*word!2024", "token: `abc!defgh123`", f"password: <{P}>", "PASSWORD = #P@ssw0rd!2024",
           f"${{X:+password={P}}}", f"password={P}&grant_type=password", "api-key: ${OPENAI:SuperSecret123}"),
    # a document: refused before the readings of the fourth package, each of a form one of their exceptions speaks of
    *_rows(TOKEN, "docs/a.md", "пароль: #{param2}", "pwd=alice&grant_type=password", "pwd: ${DB:demo}", 'pwd: "`${getToken()}`"'),
    *_rows(URL, "docs/a.md", f"https://admin:{P}@stand.example.ru/"),
    # a document: what stays — an example of a requirement, a word of a text, a placeholder, the residue README and the reviews name
    *_rows(PASSES, "docs/a.md", '{"password": "jakejake"}', 'password = "Ab1!x"', "password: Ab1!x7", "password: Ab12cd3",
           'password: "my S3cret pass"', "пароль: Секретик", "пароль: обязательное поле", "token: (required)", "password: Welcome!",
           "api_key: Welcome!", "password: (Welcome)"),
    *_rows(PASSES, "docs/a.md", "password: $adminpass", 'password: "$Adm1n.Pass$"', 'password: "$dbPassword"', "password: <your password 123>",
           'password = "<your-password>"', "пароль: <ваш-пароль>", 'token: "${ACCESS_TOKEN}"', 'pwd = "${DATABASE_PWD}"',
           'token="$next-version$"', "password: #{S3cretPass99}", "PASSWORD = #{password}", "password: {{db_password}}", "password: ***",
           "password: ${DB:Ab1!x}", "api-key: ${OPENAI_API_KEY:demo}", "token: `${getToken()}`", "${MVNW_PASSWORD:+has-password}",
           "password=alice&grant_type=password", "`JsonToken`: `fromJson(` reads it"),
    *_rows(PASSES, "docs/a.md", "password: P@ss&w=rd!2024", "password: Qw3rty;12!", "password: Qw3,rty12!", "password: Qw3'rty12!",
           f"password: ${{PASS:+{P}}}", f"Пароль пользователя: {P}", f"password is {P}", f"| логин | пароль |\n|---|---|\n| admin | {P} |",
           f"passwd: {V}", f"passphrase: {V}", f"Passwort: {V}", f"password{chr(0xFF1A)}{V}", f"pass{chr(0x200B)}word: {V}",
           f"p{chr(0x0430)}ssword: {V}", f"Пароль (тестовый): {Q}", f"curl -u admin:{P} https://h/api"),
    # a document: a password in a sentence, a pair — the rules of documents do not read them
    *_rows(PASSES, "docs/a.md", f"Войти под admin с паролем {Q}", f"Ввести пароль {Q}", f"Enter password {P}", f"Учётная запись admin / {Q}",
           f"логин/пароль admin/{Q}"),
    *_rows(PASSES, "docs/a.txt", f"password: &quot;{V}&quot;"),
    *_rows(TOKEN, "docs/a.md", f"password: «{V}»".encode("cp1251"), b"\xef\xbb\xbf" + f"password: {V}".encode("utf-8")),
    *_rows(PASSES, "docs/a.md", f"password: {V}".encode("utf-16"), f"Пароль: {Q}".encode("cp1251")),
    *_rows(PASSES, "api/a.bru", f'body:json {{\n  "password": "{P}"\n}}'),
    *_rows(PASSES, "api/a.http", f'{{"password": "{P}"}}'),
    # source code: only a literal assigned to such a name
    *_rows(TOKEN, "src/A.java", f'String password = "{P}";'),
    *_rows(PASSES, "src/A.java", f"// password: {P}", "this.password = password;"),
    # a settings file: stricter under «password»
    *_rows(PASSWORD, "conf/application.yml", "password: Ab1!x7", "password: <your-password>", "password: ${DB_PASSWORD:demo}"),
    *_rows(PASSWORD, "conf/application.properties", "password=Ab1!x7"),
    *_rows(PASSWORD, "api/openapi.yaml", f'openapi: 3.0.0\nexample:\n  password: "{P}"\n'),
    *_rows(PASSWORD, "api/openapi.json", f'{{"openapi": "3.0.0", "x": {{"password": "{P}"}}}}'),
    *_rows(TOKEN, "conf/a.json", '{"password": "jakejake"}'),
    *_rows(TOKEN, "conf/a.yaml", '"token": "jakejake"'),
    *_rows(PASSES, "conf/application.yml", "password: ${DB_PASSWORD}", "password: ${ИМЯ}"),
    *_rows(PASSES, "conf/application.properties", "password=${DB_PASSWORD}", f"pass{BS}u0077ord={V}"),
    # a cell of a CSV of cases: a key and a value of any length
    *_rows(REPLACED, "cell Objective", f"password: {P}", f"userPassword: {P}", f'пароль = "{V}"', f'password = "{P}"', f"password = “{P}”",
           f"password = «{P}»", f"пароль: {V}", f"pwd={V}", "password: Ab1!x", "password = «Тайна»", "password: Тайна77",
           "password: Тайна!Дом", "db_password: Ab1!x7", '{"password": "Ab1!x"}', f"password: <{P}>", f"passwd: {P}",
           f"password:\n{P}", f"логин/пароль: admin/{P}", "password: admin"),
    *_rows(REPLACED, "cell Name", f'password = "{P}"', f"password: {P}"),
    *_rows(REPLACED, "cell Step", '{"password": "Ab1!x"}', "Пароль: Секретик"),
    *_rows(REPLACED, "cell Precondition", "Пароль: Секретик"),
    *_rows(REPLACED, "cell Test Data", '{"userPassword": "Ab1!x7"}', f"userPassword: {P}", "password: p4ss"),
    # a cell: what stands for «:» in prose, and the keys of cells alone
    *_rows(REPLACED, "cell Objective", f"Пароль — {P}", f"password - {P}", f"password is {P}", f"pass: {P}", f"passphrase: {P}",
           f"пароль | {P}", f"Пароль пользователя: {P}", f"password: `{P}`"),
    *_rows(REPLACED, "cell Objective", "Пароль — 12345678", "password -> 12345678", f"**password**: {V}", '{"userPassword": "qwertyuiop"}',
           "userPassword: qwertyui"),
    *_rows(URL, "cell Expected Result", f"https://admin:{P}@stand.example.ru/"),
    # a cell: a signature of a token in a «{…}» is no parameter of Zephyr
    *_rows(GITHUB, "cell Objective", "{ghp_A1b2C3d4E5f6G7h8I9j0}", "заголовок {ghp_A1b2C3d4E5f6G7h8I9j0}", "password: {ghp_A1b2C3d4E5f6G7h8I9j0}"),
    *_rows(AWS, "cell Step", "ключ {AKIAABCDEFGHIJKLMNOP}"),
    # a cell: what stays
    *_rows(PASSES, "cell Name", "Вход без password: отказ", "Пароль: Секретик"),
    *_rows(PASSES, "cell Objective", "Пароль: Секретик", "tokenType: bearer", "maxTokens: 4096", "Пароль — обязательное поле",
           "password - 8 знаков", "pass: 100%", "Пароль пользователя: любой", "password is qwertyui", "Пароль — 123456", "pass: 12345678",
           "userPassword: qwerty", "userPassword: Секретик", "password2: 123456", "password2: 12345678", "password is (123456)",
           f"Пароль для входа в систему: {Q}", f"token для доступа: {P}", "Пароль пользователя: Ab://cd!12", f"Пароль (тестовый): {Q}",
           "password: <your-password>", "password: ${DB_PASS}", "password: ***"),
    *_rows(PASSES, "cell Objective", "password: {user_password}", 'password = "{DB_PASSWORD}"', "password: <пароль>"),  # a parameter of Zephyr, a substitution
    *_rows(PASSES, "cell Objective", f"password{chr(0xFF1A)}{P}", f"pass{chr(0x200B)}word: {P}", f"p{chr(0x0430)}ssword: {P}"),
    # a cell: phrases that only speak of a password
    *_rows(PASSES, "cell Step", "Ввести пароль пользователя", "Ввести пароль и нажать Войти", "Пароль длиной не менее 8 символов",
           "Ввести пароль повторно", "Ввести пароль из письма", "Ввести пароль <пароль>", "Ввести пароль ${DB_PASSWORD}", "Ввести пароль ***"),
    # a cell: a password in a sentence, a value apart from its word, a pair
    *_rows(PASSES, "cell Step", f"Ввести пароль {Q}", f"Войти под пользователем admin с паролем {Q}", f"Enter password {P}",
           f"В поле «Пароль» ввести {Q}", f'password "{P}"', f"пароль «{Q}»", f"логин/пароль admin/{Q}", f"admin / {P}",
           "Ввести пароль в поле «Пароль»"),
    *_rows(PASSES, "cell Test Data", Q, f"admin; {Q}"),
]


def test_every_form_of_the_table_meets_its_rule() -> None:
    differ = [(where, said, expected, got) for where, said, expected in TABLE if (got := verdict(where, said)) != expected]
    assert differ == [], "where, text, in the table, got"


# every token in backticks of the section is an example, but for these words; some examples stand for a line of their own
README_WORDS = {"scan", "SECRET_SUSPECTED", ".yml", ".properties", ".md", ".txt", ".bru", ".http", "password", "secret", "token", "pass",
                "passphrase", "!", "?", "->", "→", "api_key", "access_token", "auth_token", ";", ",", "'", ":", ":+", "://", "--cases",
                "scan --reference", "--reference", "style.samples", "ready", "curl", "-u", "projection.zephyr.template", "Qwerty123!",
                "getConnection", "Dockerfile", "X-Api-Key", "Cookie", "Map<String, String>", ":="}
README_LINES = {"userPassword: …": f"userPassword: {P}", 'password = "…"': f'password = "{P}"',
                'val password: String = "…"': f'val password: String = "{P}"', 'const password: string = "…"': f'const password: string = "{P}"',
                'password := "…"': f'password := "{P}"', 'var password string = "…"': f'var password string = "{P}"',
                'setPassword("…")': f'setPassword("{P}")', 'map.put("password", "…")': f'map.put("password", "{P}")', "Authorization: Bearer …": "Authorization: Bearer A1b2C3d4E5f6G7h8J9k0L1m2",
                **{key: f"{key} {V}" for key in ("passwd:", "passphrase:", "Passwort:")},
                **{value: f"password: {value}" for value in ("$adminpass", '"$Adm1n.Pass$"', "<your password 123>", "#{S3cretPass99}", "{{…}}",
                                                             "***", "${DB:Ab1!x}", "${DB_PASS}", "<your-password>", "{user_password}")}}
TYPED = {'val password: String = "…"': "src/A.kt", 'const password: string = "…"': "src/a.ts", 'password := "…"': "src/a.go",
         'var password string = "…"': "src/a.go", 'setPassword("…")': "src/A.java", 'map.put("password", "…")': "src/A.java", "Authorization: Bearer …": "conf/application.yml"}  # the examples of the opening that are caught in a source file with a type between the name and the value (v0.10)
SUBSTITUTIONS = {"<пароль>", "${DB_PASSWORD}", "${ИМЯ}"}  # what the opening of the section advises: a document takes each
DOCUMENT_PARTS = ("docs/a.md", "docs/a.txt", "docs/a.bru", "docs/a.http")
HEADINGS = {"### Чего пакет не ловит": None, "В документах и файлах запросов": "documents", "В исходном коде": "source",
            "В CSV с кейсами": "cells", "И там, и там": "both"}


def _readme_examples() -> list[tuple[str, str, str]]:
    """(part of the section, token in backticks, the line it stands for) for every example."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    part, found = "caught", []
    for line in section.splitlines():
        heading = next((name for name in HEADINGS if line.startswith(name)), None)
        if heading:
            part = HEADINGS[heading] or part
        found += [(part, token, README_LINES.get(token, token)) for token in re.findall(r"`([^`]+)`", line) if token not in README_WORDS]
    return found


def _readme_wants(part: str, token: str, line: str) -> list[tuple[str, bool]]:
    """(where, refused there) as the section says it of one example."""
    columns = [f"cell {name}" for name in COLUMNS]
    if part == "caught":
        if token in TYPED:
            return [(TYPED[token], True)]
        if token in SUBSTITUTIONS:
            return [("conf/application.yml", False)] if token == "${ИМЯ}" else [(where, False) for where in ("docs/a.md", *columns)]
        return [(where, True) for where in ("docs/a.md", *columns)]
    if part == "source":
        return [("src/A.java", token == 'password = "…"')]  # the one line of a source the section says is caught
    documents = ["docs/a.txt"] if "&quot;" in token else list(DOCUMENT_PARTS)
    if token in ("password: VARCHAR(255)", "password: /auth/reset"):  # «кроме файлов .http»
        assert verdict("docs/a.http", line) is not None, token
        documents.remove("docs/a.http")
    if token in ("token = s.dumps(data)", "password = request.form['password']"):  # a line of code in a document of words alone
        documents = ["docs/a.md", "docs/a.txt"]
    if token == "Пароль: Секретик":  # «вне предусловия и шагов»
        columns = ["cell Name", "cell Objective"]
    return [(where, False) for where in {"documents": documents, "cells": columns, "both": [*documents, *columns]}[part]]


def test_the_section_of_readme_says_what_the_package_does() -> None:
    examples = _readme_examples()
    assert {part for part, _, _ in examples} == {"caught", "documents", "source", "cells", "both"}
    differ = []
    for part, token, line in examples:
        said = f"password: {line}" if token in SUBSTITUTIONS else line
        differ += [(part, token, where) for where, refused in _readme_wants(part, token, line) if (verdict(where, said) is not None) is not refused]
    assert differ == [], "part of the section, example, where it differs"


def test_the_section_of_readme_names_what_a_cell_of_a_csv_is_left_with() -> None:
    """The edges the review of security named (finding 4) and the code a replacement may hide (the corpus): each is a line of «В CSV с кейсами»."""
    text = (ROOT / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    cells = text.split("В CSV с кейсами:\n", 1)[1].split("\nИ там, и там:", 1)[0]
    for words in ("короче 6 знаков", "только до пробела", "в одинарных фигурных скобках", "не значение, а код"):
        assert words in " ".join(cells.split()), words


def test_the_section_of_readme_says_the_zephyr_template_is_read_like_the_cells() -> None:
    """The promise «the package removes such a value from what it writes» has no exception: a password in the values and the column names of the template of the Zephyr export is replaced too."""
    text = (ROOT / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(text.split())
    for words in ("Шаблон выгрузки Zephyr (`projection.zephyr.template`): запись «ключ — значение» в его значениях и названиях колонок заменяется на `<пароль>`, отказа нет. "
                  "Всё же не держите в шаблоне паролей и токенов: значение под названием колонки («Пароль сервера» — `Qwerty123!`) и тот же пароль, повторённый в другой колонке, пакет не узнает.",):
        assert words in flat, words
    for words in ("Исключение — шаблон выгрузки Zephyr", "переносит в CSV для импорта как есть", "на пароли не проверяет"):
        assert words not in flat, words
