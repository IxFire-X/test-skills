# Использование portable pilot

Для первого запуска откройте **[HOW-TO-USE.md](HOW-TO-USE.md)**: подготовка окружения, готовые запросы и список результатов. Ниже — справочник разработчика: подробные правила настройки и выполнения.

**Две поставки.** Поставка «только кейсы» (`cases-only`: `README.md`, `HOW-TO-USE.md`, `skills/orchestrate/SKILL.md`) режим автотестов
(«Кейсы и автотесты») не описывает и его файлов не несёт. Поставка `cases-and-autotests` добавляет `HOW-TO-USE-AUTOTESTS.md`,
`skills/orchestrate/references/mode-b.md` и роли `tc-to-autotest` и `autotest-reviewer`: агент, который идёт в режиме «Кейсы и автотесты», читает `mode-b.md`
вместе с `SKILL.md`. Состав каждой — `python -m tools.release_manifest --list cases-only|cases-and-autotests`. Остальной этот файл описывает оба режима.

## 1. Подключите пакет

Поместите папку пакета в обычный рабочий проект, сохранив `contracts/`, `schemas/`,
`skills/`, `tools/` и `release/`. Проект уже должен иметь рабочие JDK/Maven,
Gradle или Python/pytest environment. Пайплайн ничего не устанавливает.

Место — любое внутри проекта; удобное — `<project>/.tools/test-skills/`. Все пути пакета разрешаются от этой
папки (другая копия пакета в проекте — не модуль проекта: `ready` называет её одной строкой; ищет среди папок проекта и среди папок рядом с работающим пакетом, так что копия в `.tools` рядом найдётся, а копия глубже в `.tools` или за пределами проекта — нет). Команды `python -m tools...` выполняйте с cwd пакета и передавайте абсолютный
`--project`; так модуль `tools` целевого проекта не подменит инструменты пакета.
Сами автотесты запускаются из выбранного module root.

Нормативная точка входа — явный запрос model-enabled CLI выполнить
`skills/orchestrate/SKILL.md`. Python controller не выбирает модель, не хранит model
credentials и не предоставляет standalone `pipeline run`.

Пример запроса CLI:

```text
Выполни skills/orchestrate/SKILL.md для требований docs/feature.md в этом проекте.
Режим: «Кейсы и автотесты». Разрешаю project-native выполнение exact reviewed targets
только в рамках этого run.
```

Для тест-кейсов без запуска кода выберите режим «Только кейсы» (`--profile cases-only`) и не давайте execution
authorization.

## 2. Что указать

Обязательно:

- один документ требований новой или изменяемой фичи;
- exact project root;
- режим: «Только кейсы» (`--profile cases-only`) или «Кейсы и автотесты» (`--profile cases-and-autotests`).

Если проект многомодульный, укажите module ID или дайте pipeline выбрать его по
доказанному exact path. При неоднозначности агент задаёт один вопрос о модуле и
ждёт ответа; scan без точного `--module` не создаёт attempt, событие не пишется. Текстовый guess запрещён.

`--target` или allowlist могут сузить read-only inventory. `.git`, dependencies,
build outputs, binaries, generated artifacts и потенциальные secrets не передаются
модели. Файл с потенциальным secret исключается целиком; если он необходим, дайте
sanitized source, safe fixture или opaque runtime handle.

Шаблон вне `--target`, который код под `--target` называет строкой («owners/detail», «detailsScreen.ftlh»), входит в контекст вместе с кодом и стоит первым в первом батче:
не больше четверти пачки и 40 файлов (`context_summary.resource_files`, строка `ready`); `paths.include` файл вне `--target` не возвращает. Голое имя без папки и суффикса («welcome») находит шаблон, только если такой в проекте один. Имя, собранное в коде из частей
(`name + ".ftlh"`), так не находится: `ready` предупреждает, нужен `--target` на общего родителя (например `src/main`).

Что исключается по каталогу (`tools/scan_rules.py`):

- везде — VCS (`.git`), кэши (`__pycache__`, `.pytest_cache`…), зависимости
  (`node_modules`, `.venv`, `venv`, `site-packages`, `.tox`), инструменты и каталоги агентов
  CLI (`.idea`, `.vscode`, `.tools`, `.worktrees`, `.gigacode`, `.claude`, `.codex`, `.qwen`,
  `.gemini`);
- только вне дерева `src/` — имена сборки и зависимостей, которые бывают и именами пакетов
  (`build`, `target`, `dist`, `out`, `coverage`, `htmlcov`, `generated`, `generated-sources`,
  `test-results`, `vendor`), и каталоги `secrets`/`credentials`; внутри `src/…` из
  `secrets`/`credentials` исключается любой не-исходник, а исходник проверяется по содержимому.

Секретное имя файла (`token`, `secret`, `password`, `api-key`…) исключает только
не-исходники (конфиги, ключи, текст); исходник (`.java`, `.kt`, `.py`, `.ts`, `.js`, `.go`,
`.cs`…) проверяется по содержимому, и файл с ключом или паролем выпадает целиком.
Пароль ищется по значению на строке ключа (`password`, `passwd`, `pwd`, `secret`): в
YAML/properties, в любом `.json`, в элементах XML (`<password>` в `settings.xml`); `${X:умолчание}`
с непустым умолчанием — тоже пароль. Не пароль: пустое значение, `${X}`, `${{ secrets.X }}`,
флаг `true/false/yes/no/on/off`. Пакеты сообщений (`messages*.properties`,
`ValidationMessages*.properties`) правило паролей не проверяет, ключи и токены — проверяет.

Вывод `scan` и `status` несёт `exclusion_summary`: число исключений по причинам и правилам,
до 10 путей на причину и `suspicious` — то, что стоит проверить. Лишнее исключение по имени
каталога возвращает `.skillsrc` модуля:

```json
{"modules": [{"id": "api", "paths": {"include": ["build/generated-api/**"]}}]}
```

`include` — glob от корня проекта, без `..` и абсолютных путей.

`include` не возвращает VCS, инструменты и каталоги агентов и не обходит правила по
файлу: бинарные файлы и файлы с секретным именем или содержимым остаются исключёнными.
Каталог, в который glob только ведёт (`build/` для `build/generated-api/**`), — проход:
соседние каталоги и файлы в нём (`build/reports`, `build/tmp`) остаются исключёнными.
Путь до исключённого каталога пишется в glob буквально от корня проекта: glob, начинающийся
с `*` или `**`, внутрь исключённого каталога не ведёт.

## 3. `.skillsrc`

Linux и Windows используют один пайплайн и project-native адаптеры:

| Runtime | Linux | Windows |
|---|---|---|
| Python / pytest | `.venv/bin/python` | `.venv/Scripts/python.exe` |
| Maven Wrapper / JUnit 5 | `mvnw` | `mvnw.cmd` |
| Системный Maven / JUnit 5 | `mvn` в PATH | `mvn.cmd` в PATH |
| Gradle / JUnit 5 | `gradlew` | `gradlew.bat` |

Автоматическое обнаружение выбирает runtime текущей ОС. Linux venv может содержать
стандартный interpreter symlink: baseline связывает `pyvenv.cfg`, целевой interpreter
и его bytes. Произвольные symlink wrappers и выходы пути за module запрещены. На Linux
interpreter/wrapper должен уже иметь executable permission; пайплайн её не изменяет.
После переноса проекта на другую ОС создайте её venv и подтвердите изменение runtime
в существующем `.skillsrc`; старый attempt с прежним baseline не переиспользуется.

При создании `.skillsrc` для Maven сначала выбирается пригодный wrapper, затем
системный `mvn` из PATH. Для системного варианта используется
`maven:selected-symbols-v1` и поле `executable`; разрешённый абсолютный путь и bytes
launcher связываются с baseline. Существующая явная конфигурация не переключается
молча. Оба Maven-адаптера запускают фазу `test` и читают Surefire; маршрут
Failsafe/`verify` ими не реализован.

Пакет переносится в проект целиком, но автоматическое выполнение ограничено этими
адаптерами и имеющимся project setup. Для другого языка/framework сохраняйте явный
manual/blocker gap; наличие Python tools в пакете само по себе не делает такой проект
исполняемым. `coverage=FULL` означает покрытие автоматизацией выбранного canonical
документа, а не доказательство исчерпывающего покрытия произвольной функциональности.
Для полноты reviewer сравнивает исходные требования, сценарии и наблюдаемые проверки;
нерешённые пробелы и manual-проверки должны оставаться видны в результате.

Если `.skillsrc` отсутствует, scanner предлагает и атомарно создаёт его. Существующий
valid файл — authoritative user configuration и молча не перезаписывается. Значимый
drift требует `WAITING_FOR_INPUT`; подтверждённая замена сохраняет прежние bytes как
evidence.

Каждый attempt выбирает ровно один exact module, включая nested module. Module cwd,
test root, wrapper/interpreter/executable, adapter ID, build profile и typed adapter parameters
принадлежат этому attempt. Cross-module orchestration в pilot отсутствует.

**Шаблон ID требований** (`.skillsrc` `requirements.id_pattern`). Строка, начинающаяся с ID
проекта, открывает отдельное требование, как встроенные `REQ-`/`AC-`: для нумерованных
спецификаций — `requirements: {id_pattern: '\d{1,2}\.\d{1,2}(?:\.\d{1,2})?\s'}`. Без шаблона
разбиение прежнее. Именованная группа `(?P<group>\d{1,2})\.` задаёт группу требований для пачек генератора.

**Пачки генератора кейсов** (`.skillsrc` `limits.step_window_bytes`, по умолчанию 1 000 000 Б — окно 239k токенов
при 0,239 ток/Б; 0 выключает остановку и деление пачек). План пачек (`submit --stage plan`) оценивает ответ генератора как байты текста
исходных требований × 42 (максимум кампании 28.10) и делит требования на пачки, когда вход шага плюс оценка больше
0,85 окна. Каждая пачка видит весь документ и одни и те же батчи контекста; различается только список требований,
которые она покрывает. Если scan разрезал контекст на несколько батчей, план берёт их по порядку, пока остаётся место
ответу без новых пачек (вызовов модели больше не становится); первый батч входит всегда. Батчи, которые не вошли, названы в `notes` и в виде ревьюера: по ним у генератора
только сводка разметки. Если разметка назвала файлы, которых нет в этих батчах, генератор читает тот же объём в другом порядке: сначала файл контракта API
(OpenAPI/Swagger), документы требований и файлы, названные разметкой, потом остальные по пути; список — `context_files` плана, строка «контекст:» в `notes` называет не вошедшие названные файлы. Группа требований не рвётся: группа — `(?P<group>…)` в `requirements.id_pattern`, иначе буквенный префикс
ID (`O01`, `X02`), иначе раздел `#`/`##` документа. Группа больше порога — отдельная пачка и `BATCH_GROUP_OVER_BUDGET`;
требование вне групп названо в `notes`. Сборка (последний `submit`) и ревью — по всему набору, как при одной пачке.

**Бюджет шага модели** (`.skillsrc` `limits.step_input_bytes`, по умолчанию 500 000 Б).
`python -m tools.step_size --project <abs> --files <файлы> [--role <роль>]` или
`--run <run_id> --stage context-marker` (части: `context-marker:requirements` — только документы, `--batch N`),
`--run <run_id> --stage tc-generator:<batch>|tc-to-autotest:rN|autotest-reviewer:rN` (файлы — из `input_digests`
опубликованного запроса; не найденный или неоднозначный вход — `STEP_INPUT_UNRESOLVED`) оценивает вход шага (байты и токены при 0,24 ток/Б) до
вызова модели. Не влезает — предупреждение `STEP_OVER_BUDGET` с советом (у ревью и у шагов автотестов — меньше требований за прогон и число, у
разметки и генератора кейсов — сузить контекст), не стоп (код 0). Одна остановка по размеру — `STEP_OVER_WINDOW`: вход ревью вместе с текстом роли
и ожидаемым ответом (40 КБ у ревью кейсов, 70 КБ у ревью автотестов) больше 85 % окна `limits.step_window_bytes` — `prepare` ревью отказывает, команда
выхода в `fix`; 0 выключает остановку и деление пачек. Оценка по числу требований в плане (`ВНИМАНИЕ` «документ большой»): «прогон идёт дальше» — предупреждение; «Решите сейчас» — оценка, что ревью не влезет в окно: код на плане не останавливает, решает человек. С `--run` шаг (`--step`) и байты пишутся в `step-sizes.jsonl` прогона; `run_pipeline report`
показывает их и предупреждение. Ответ каждого вызова модели тоже меряется: `output_bytes` в результате
публикации и в отчёте; больше `limits.step_output_warn_bytes` (по умолчанию 128 000 Б) — предупреждение
`STEP_OUTPUT_LARGE`, только замер. Меряются сырые байты ответа в слоте у
`submit` (как ответила модель, с отступами), в отчёте `output_basis: raw`; при прямой
публикации без файла — байты сохранённого компактного JSON (`compact`). Ответ, оборванный на середине (JSON не
закрыт), — отказ `MODEL_OUTPUT_TRUNCATED` с байтами и подсказкой; повтор стадии — один, как при ошибке схемы.

**Вид для ревью.** Ревьюер читает не полный канон, а компактный вид:
`python -m tools.review_view --project <abs> --run <run_id> --candidate <r1.json>` пишет
`review-views/<sha>.md` — требования, capabilities (action, аргументы, граница теста), кейсы, шаги,
данные, строка операции/входов/выходов шага, ожидания и проверки одной строкой (ночной канон 52 кейса:
733 КБ → 302 КБ, FaT-CV2). Код проверяет структуру и ссылки, смысл машинной части — ревьюер; литерал длиннее
200 символов урезан с пометкой «…(+N симв.)». `CV_DATA_MISMATCH` — подсказка: значения входов шага не
названы в его действии и данных (число — целым токеном любой длины). Исправление ревьюер отдаёт
списком точных правок `successor_edits`; `python -m tools.review_edits --candidate <r1.json>
--edits <файл>` проверяет их и печатает ссылку `effective` для отчёта.

**Контрольные ошибки в виде (P7).** В вид ревьюера код вставляет контрольные ошибки — не меньше трёх, растут с набором (≈ √числа кейсов, не больше 15; по две из трёх — пропуски: снята строка или пункт проверок; остальные — сдвинута граница или статус) — в копию кейсов для вида; кандидат, бандлы и журнал не меняются. Карта лежит рядом:
`review-views/<sha>.canaries.json`, её digest, digest вида и кандидата связаны квитанцией `review-canaries` в журнале; карта, вид или
квитанция, не совпавшие с журналом, — отказ `REVIEW_CANARY_MISMATCH` (не «0 попаданий»); прогон без квитанции (открыт до P7) —
`NOT_SEEDED` и предупреждение `REVIEW_UNMEASURED`. `submit` ревью и `report.json` (`review_canaries`) называют, сколько поймано, и по видам ошибок: меньше трети (при трёх — 0) —
`REVIEW_UNRELIABLE` (вердикт стоит, набор принят; перед импортом просмотрите кейсы сами), пропущено больше трети — «ревью слабое: пропущено N из M, классы …», меньше — `MOSTLY_CAUGHT`; `report.json` называет и модель ревьюера (`review_model`). Правка с `old` = мутированному
тексту в канон не идёт; ответ ревью, чьи правки держались только на контрольных ошибках, принимается как есть (набор не меняется, повтора нет); блокирующая находка на контрольной
ошибке кейс не отклоняет. Канарейки — сигнал качества ревью, не защита: агент может прочитать карту в `<run>`. Кодовое слово:
`prepare` пачки генератора печатает `nonce` один раз, файлы прогона хранят только его sha256; `codeword_seen` в ответе ревьюера —
названное слово значит SELF (`REVIEW_CODEWORD_NAMED`, если прогон не принимает SELF), не названное — признак свежего контекста,
не доказательство.

**Разметка частями.** Если выбранный контекст разбит на несколько батчей (`.skillsrc`
`limits.context_batch_bytes`, по умолчанию 256 КиБ), разметка идёт частями:
`context-marker:requirements` по документам, затем части и слияние кодом в
`context-marker:baseline` (`status` называет шаг, `tools.api prepare` и `tools.api submit`; слияние делает последний `submit`). Журнал
пересчитывает слияние при записи и чтении; генератор и ревью читают тот же baseline.
Часть — батчи подряд, пока худший случай (вид требований, роль, карты и все файлы батчей целиком) не больше 0,85 окна модели
(`limits.step_window_bytes`, как у пачек генератора); части появляются после ответа шага требований.

**Части и пачки разом** (`.skillsrc` `limits.parts_at_once`, число от 1 до 10). Без ключа части разметки идут по пять разом, пачки генератора кейсов — по одной: двум пачкам
приходится называть одну операцию одинаково, частям разметки договариваться не о чем. Число больше 1 пускает разом и те, и другие, 1 — всё по очереди: `status` называет их в `ready`, агент отдаёт каждую своему субагенту (из пачек первая идёт одна, остальные — после неё);
прогон по-прежнему ведёт основной агент. Агент без субагентов идёт по очереди — набор кейсов тот же, номера и текст. **Что даёт.** Пачки, живой прогон PQ1 (26 требований, 3 пачки;
два прогона на каждый режим, одна модель, одна машина): генератор 36,5 → 26,6 мин (быстрее на 27 %), прогон до принятого ревью 52,3 → 43,2 мин (на 18 %); токены те же в пределах шума, дефектов те же —
11 из 11 (на этой линейке потерю дефектов не видно). Выигрыш — на больших документах, где пачек три и больше; на документе в одну-две пачки ничего не меняется.
**Чем платить.** Две пачки, идущие разом, могут описать одну операцию разными словами: позже принятая получает отказ со всеми расхождениями и один повтор (в живом прогоне —
в 1 прогоне из 2, около 1–2 мин). **Как включить.** В `.skillsrc`: `"limits": {"parts_at_once": 3}`. Значение берёт прогон, чей `scan` его прочёл. Правка `.skillsrc` посреди прогона (любого ключа) его останавливает:
`status` назовёт её в `drift`, подготовка следующего шага — отказ `CONTEXT_DRIFTED`; новое значение возьмёт новый прогон — `scan --new-run`.

**Повтор разметки (FaT-CR).** Если прошлый прогон того же модуля с принятым ревью кейсов (ПРИНЯТО или
AUTO_FIX_APPLIED, или ТРЕБУЕТ ДОРАБОТКИ, если исход — набор принят целиком, а замечания только к контрольным ошибкам; без дрейфа) размечал ровно те же входы (requirements, inventory, квитанции контекста) тем же пакетом (`skill_pack_digest`
из release/manifest.json: любая правка пакета отменяет повтор), scan печатает `reuse: {run_id, stages: [{stage, response_digest, command}]}`.
Команда — `tools.api prepare --run-root <run> --stage <стадия> --reuse-from <run_id>` (источник пишется в квитанцию запроса):
она сама записывает ответ источника; `submit` не нужен; вызова модели нет, в отчёте это `повтор`, счётчики `reused_calls`
и `reused_input_bytes`. Иначе `reuse: null` и причина; при иных входах — `differences` с именем входа и двумя digest, а при иной описи проекта — ещё `files`: какие файлы появились, пропали, изменились (до 10 путей каждого вида и число).

**Повтор кейсов.** Если ревью прошлого прогона приняло кейсы целиком (ПРИНЯТО или AUTO_FIX_APPLIED, а также ТРЕБУЕТ ДОРАБОТКИ с исходом «принят целиком» — замечания только к контрольным ошибкам, — без доработки), а проект, требования, `.skillsrc`,
профиль, модуль и пакет те же, строки `reuse.stages` продолжают разметку: `plan`, пачки `tc-generator:BATCH-…` и `tc-reviewer:canonical` — та же команда
`prepare --stage <стадия> --reuse-from <run_id>`, по одной стадии на вызов, без вызова модели. `plan` берёт тему и дату заголовка прошлого прогона, поэтому
идентификаторы пачек и digest набора те же; отчёт пишет «ревью из прогона <8 знаков>» и, если дата заголовка не день прогона, «дата заголовка … — из прошлого прогона».
Независимость ревью — как в прошлом прогоне: с `--reuse-from` не передают `--fresh-context` и `--invocation-id`; источник, проверенный в той же сессии (SELF),
берётся только с согласием человека в новом прогоне. Набор, принятый частично, берётся с доработкой и вторым кругом (`tc-generator:rework-1`, `tc-reviewer:rework-1`): тот же итог и те же принятые и отклонённые кейсы; независимость
второго круга — как в прошлом прогоне (тот же сеанс — SELF, нужно согласие человека). Не берутся: доработка не закончена («доработка не завершена»: не спрашивали, не ответил второй круг, `--abort`), ревью с запросом файлов (`evidence`),
ревью, где при заявленном свежем контексте названо слово генератора. Причина названа в сообщении отказа (`MODEL_REUSE_REFUSED`; повреждённый или изменённый
файл прошлого прогона — `REUSE_SOURCE_INVALID`, в новый прогон ничего не записано), иначе — `prepare` без `--reuse-from`; в `scan` это поле `cases`.
После кейсов `reuse.stages` предлагает `tc-to-autotest:r1`: ответ генератора автотестов прошлого прогона берётся, если то же исполнение (baseline: проект, `.skillsrc`, адаптер, профиль)
и ревью автотестов r1 того прогона приняло их с первой ревизии (принятые только на r2 не берутся, это поле `automation` в `scan`). Ревью автотестов нового прогона — обычный вызов
модели; поле ответа, называющее путь прогона (`effective_bundle_receipt_digest`), код ставит значением нового прогона, остальное — байт в байт.


**Документ задачи.** Файл из `--docs`, лежащий в inventory модуля, всегда входит в выбор
контекста — и с `--target`; файлы других задач в каталогах `to_do` при заданном `--docs` в
контекст не идут; так же — живые изменения OpenSpec, файлы которых не названы в `--docs` (изменение выбирают именованные файлы или папка `openspec/changes/<имя>`, два
изменения — `OPENSPEC_SOURCE_CONFLICT`, в том числе при `--cases` без `--docs`), и неназванный архив `openspec/changes/archive/` (названный вместе с `--cases` — данные, не применяется; названный без `--cases` — `OPENSPEC_SOURCE_CONFLICT`). Документ вне inventory модуля (модуль-подкаталог, правило исключения) —
стоп `TASK_DOC_OUTSIDE_CONTEXT`; `scan` без `--docs` и без `--cases` — отказ `DOCS_REQUIRED`, а с `--cases` без `--docs` уходят все документы `to_do`, и scan об этом
предупреждает. `context_summary` вывода scan: файлы кода, документы задачи, пропущенные файлы
других задач. CSV-выгрузка тест-кейсов Zephyr в `--docs` — отказ `DOCS_ZEPHYR_CSV`: эталонные кейсы для сравнения
подаются `scan --reference <csv>` (подсказка ревьюеру `CV_REFERENCE`, во вход генератора не идут), готовые кейсы для
автотестов — `scan --cases <csv>` без `--docs`. Проект только с документами — модуль `root`, режим «Только кейсы»
(«Кейсы и автотесты» отвечает `NO_BUILD_MODULE`), все шаги ручные. Продолжение после `/clear` — «Выполни <путь пакета>/skills/orchestrate/SKILL.md. Продолжай <run_id>», дальше
`run_pipeline status` и его поля `state` и `next`.

**Закрытие.** `python -m tools.run_pipeline materialize --project <abs> --module <ID> --run <id>` кладёт тесты в проект и печатает
команду; человек запускает её, затем `python -m tools.run_pipeline ingest --project <abs> --module <ID> --run <id>` (отчёты — там, куда их пишет напечатанная команда)
принимает отчёты и закрывает попытку; квитанции берёт из журнала сам.
`python -m tools.run_pipeline finish --project <abs> --run <id>` закрывает попытку без исполнения
(cases-only, ранний отрицательный исход ревью, окончательный отказ автоматизации — отвергнута последняя допустимая ревизия или BLOCKED при блокерах в каноне) и уже закрытую — идемпотентно.

**Повторный заход и дрейф.**
- Последняя строка вывода scan — `run_id: <id>`.
- Повторный scan того же запроса (модуль, `--docs`, профиль) при живом незакрытом прогоне отвечает
  `SCAN_RUN_IN_PROGRESS` с его `run_id` и новый прогон не создаёт. `fix` называет `status`, `--new-run`
  и `finish` — последний только когда он закроет попытку.
- Прогон, застрявший до ревью кейсов, оставляет `finish --abandon LEFT_BEFORE_REVIEW`: шаги модели в нём отказывают
  `RUN_LEFT`, `status` и отчёт говорят «оставлен до ревью кейсов», простой scan того же запроса начинает новый.
- Незакрытый прогон, файлы которого изменились после scan (или baseline которого не сверяется),
  брошен: он не мешает, scan называет его в `abandoned_runs` и не трогает.
- `status` незакрытой попытки показывает `drift`: изменённые пути (и пропавший runtime модуля),
  `fix` и `command` нового scan с `--new-run`. В «только кейсы» это справка: прогон идёт по снимку на момент scan, `state` не меняется
  (файл контекста останавливает шаг). В режиме «Кейсы и автотесты» `state: drift` останавливает прогон: `materialize` при изменённом проекте закрывает его.
- После ТРЕБУЕТ ДОРАБОТКИ или отказа автоматизации `finish` и `status` печатают `next_run` —
  команду следующего захода; код её не запускает.
- `--new-run` — явный второй прогон рядом с живым, по просьбе человека.
- `--complement <RUN>` — «дополни набор»: принятый и закрытый прогон «Только кейсы» берётся целиком, дописывается только недостающее. Документы, модуль и профиль берутся из него;
  документ, код или пакет изменились — отказ `COMPLEMENT_SOURCE_CHANGED`, прогон не принят или не «Только кейсы» — `COMPLEMENT_SOURCE_NOT_ACCEPTED`.

## 4. Durable run

До scan или model call controller создаёт:

```text
<project>/.pilot-runs/<run_id>/
  run-authorization-receipt.json
  run-manifest.json
  events.jsonl
  journal-head.json
  attempts/
```

Все JSON artifacts публикуются атомарно, читаются обратно и связываются digest.
Один run получает одну project/module identity и последовательную append-only lineage
child attempts. Одновременно разрешён максимум один nonterminal attempt.

Interruption между model stages можно
продолжить из новой CLI session после snapshot/config validation. Изменение файлов
проекта после scan — дрейф (раздел 3): «только кейсы» идёт по снимку, «кейсы и автотесты» останавливаются; новый прогон учтёт изменения. Terminal attempt не меняется.

Если сборку запустил человек, но authoritative framework result отсутствует, результат —
`UNKNOWN` (`ingest --no-reports --reason RESULT_UNAVAILABLE`); автоматический повтор запрещён,
продолжение — новый scan.

Для чувствительных параметров pytest задавайте безопасные явные `ids`: значения
параметров могут попасть в имена тестов в JUnit. Отчёт с обнаруженной сигнатурой
токена в имени, классе или пути не сохраняется; runner завершает такой execution
как `UNKNOWN` с причиной `JUNIT_INVALID` и очищает чувствительный вывод.

## 5. Canonical и reviewer

Requirements детерминированно разбиваются на batches из разрешённых source roots.
Каждый source requirement получает provenance и digest, затем many-to-many mapping к
canonical requirements, cases, steps, assertions, symbols и execution evidence.

Candidate revision 1 записывается в журнал с расчётной квитанцией; в `published/` до вердикта файлов нет — набор (с CSV для импорта) появляется после принятия, после отказа остаётся `*.REJECTED.html/.md`.
После этого открывается одна fresh role-isolated reviewer session для полного canonical
branch. Внутри неё допустимы bounded C-lite evidence requests, но:

- ревью без свежего контекста принимается только по явному согласию человека (`prepare --fresh-context no --accept-self-review`
  на шаге ревью или `scan --accept-self-review`); итог помечается
  `review_independence: "SELF"`, и `PASS` режима «Кейсы и автотесты» с ним может быть `accepted=true`.
  Отсутствие поля значит «не принято через SELF», а не доказательство изоляции: факт изоляции —
  `evidence.reviewer_isolation_state`. Без флага такое ревью закрывается `INDEPENDENCE_UNVERIFIED`;
- per-batch/hierarchical/multiple-authoritative reviewers запрещены;
- successful session содержит ровно один authoritative verdict;
- terminal pre-verdict abort, включая `REVIEW_CONTEXT_LIMIT`, содержит ноль;
- generator dialogue/reasoning reviewer не получает;
- без host isolation evidence записывается `independence_unverified`, acceptance
  запрещён.

Canonical human fields пишутся по-русски. JSON остаётся единственным semantic source;
HTML, Markdown и CSV — derived exports. Профиль CSV по умолчанию —
`zephyr-scale-step-row-24-v7` (v6 и слово техники в `Labels`; приставка названия — по настройке `projection.zephyr.name_template`); `zephyr-scale-step-row-24-v6` — человеческие поля
шага и запрос curl HTTP-шага (наборы 0.9 проверяются по нему); `zephyr-scale-step-row-24-v5` — только человеческие поля.

## 6. «Только кейсы»

Режим даёт draft/artifact-only canonical cases: verification=NOT_APPLICABLE, accepted=false, полный pipeline exit не 0. Live PASS и accepted=true только у режима «Кейсы и автотесты». Для него:

```text
materialization = NOT_APPLICABLE
execution       = NOT_APPLICABLE
dispositions    = NOT_APPLICABLE
verification    = NOT_APPLICABLE
```

Запрос этого профиля не запускает project code, plugins или lifecycle hooks.

## 7. «Кейсы и автотесты»

После accepted canonical pipeline:

1. создаёт automation revision 1;
2. выполняет отдельный static review;
3. при correction допускает ровно одну полную revision 2 и второй review;
4. формирует complete generated file set;
5. материализует каждый pipeline-owned file и пишет receipt;
6. запускает exact reviewed targets закрытым adapter;
7. строит execution trace и disposition всего generated delta;
8. выполняет finalization и terminal transition.

Execution работает в доверенном обычном проекте: pytest plugins, conftest, Maven/Gradle
plugins и lifecycle hooks могут выполнять код. Run-scoped authorization относится
только к текущему явному запросу. Никакого постоянного trust store, clone или sandbox
нет.

Pipeline не принимает shell strings или `argv_template`. Команду строит только один из
closed adapters:

- `pytest:selected-symbols-v1`;
- `maven-wrapper:selected-symbols-v1`;
- `maven:selected-symbols-v1`;
- `gradle-wrapper:selected-symbols-v1`.

## 8. Disposition и finalization

Физический порядок неизменяем:

```text
materialization -> execution -> retain/cleanup decision
-> disposition receipts -> pre-finalization trace -> finalization verification
-> terminal file (finalization, terminal result, derived terminal trace; one write)
-> terminal event
```

Для всего generated file set:

- `PASS` + valid trace/path/digests: `RETAINED` до finalization;
- `FAIL` (находки, по умолчанию): упавшие методы — те, что отчёт запуска отметил FAILED/ERROR
  в своём отчёте, — остаются активными и получают одну строку-метку
  `@org.junit.jupiter.api.Tag("test-skills-finding") // test-skills finding: <ASSERT-… или FAIL> <первая строка сообщения>`
  или `@pytest.mark.test_skills_finding  # test-skills finding: …`; файл с ними — `QUARANTINED` (новый digest
  в receipt), файл без упавших — `RETAINED`. Если упали все методы, файл остаётся, помечен
  каждый метод. Правятся только byte-identical pipeline-owned файлы, иначе — `PRESERVED_*`.
  Если отказ нельзя однозначно сопоставить с методом, файлы очищаются (`CLEANED`,
  `QUARANTINE_UNRESOLVED`). `finish`/`status` выводят `quarantine` (файл, метод, ref, kind,
  сообщение); `kind` — вид падения из отчёта запуска (`assertion_failed`/`error`), в записи старого прогона его может не быть. Приёмка не меняется: `FAIL` даёт `accepted=false`. Прежняя очистка —
  `scan --disposition-policy cleanup` или `"disposition_policy": "cleanup"` в `.skillsrc`;
  выбор фиксируется в authorization receipt на scan, флаг сильнее `.skillsrc`;
- `NOT_RUNNABLE` (и `FAIL` при `cleanup`): byte-identical pipeline-owned files получают `CLEANED`;
- `UNKNOWN`: unchanged file получает `PRESERVED_EXECUTION_UNKNOWN`, изменённый —
  `PRESERVED_CONTENT_CONFLICT`; cleanup запрещён;
- partial materialization: execution не начинается, неизменённые созданные файлы
  очищаются, остальные получают `NOT_MATERIALIZED`.

Для `FAIL` cleanup следует только после readback execution receipt, где остаются
exact generated bytes, native report, bounded scrubbed output, exit и structured result.
Valid process-bound report с `tests=0` даёт `NO_TESTS_COLLECTED`, `FAIL`, exit `1`;
missing/corrupt/unbound report дают `UNKNOWN`, exit `2`.

Если безопасный cleanup невозможен, файл сохраняется с точной причиной и
`accepted=false`. Terminal transition требует опубликованный
`closure/<attempt_id>/terminal.json` с разделом `finalization` (запись и чтение обратно —
одна публикация), но этот раздел может иметь `valid=false`; тогда terminal reason —
`FINALIZATION_INVALID`.

## 9. Как читать результат

Не сводите результат к одному слову. Проверяйте вместе:

```text
attempt_state  completion  verification  coverage  reason_code  accepted
```

Поля completion/verification/coverage могут отсутствовать, пока факт не установлен.
`COMPLETE + FAIL` допустим. `EXECUTION_UNKNOWN` означает
`TERMINAL + PARTIAL + UNKNOWN + accepted=false`.
`AUTOMATION_PARTIAL` — `TERMINAL + PARTIAL + PASS + accepted=false`: часть кейсов ручные (блокеры канона), разбивка —
`automation_split.summary` в выводе ingest; передайте её человеку как есть.

Exit projection:

- `0` — accepted terminal;
- `1` — trustworthy terminal, но unaccepted;
- `2` — controller error, unreliable closure, UNKNOWN, NOT_RUNNABLE или FATAL;
- `3` — waiting for input/model.

## 10. Проверка и release identity

```powershell
python -m tools.contract_check --root . --full
python -m tools.render_contract_docs --root . --check
python -m pytest -q
python -m tools.doctor --root .
python -m tools.ci_gate --root .
python -m tools.ci_gate --root <папка поставки или git archive> --pack-only
```

Это maintainer/release-команды, а не шаги обычного production run. Runtime не запускает
полный repository test suite и `ci_gate` автоматически.

`release/manifest.json` — persisted machine authority для package version, exact runtime
registry/digest, pipeline contract, profiles и adapters. Он исключён
из собственного runtime digest, чтобы не создавать self-cycle.

Текущий package state — `implemented_unverified`: зелёный локальный gate не доказывает связку CLI/хост/модель/проект.
В обычном run каждая model stage записывает `MODEL_RESPONSE_RECEIVED.transport_attempts=1|2`;
`2` означает единственный повтор после ошибки схемы или валидации ответа (по `retry_prompt`
из `validate_artifact`). C-lite cardinality читается из evidence pairs reviewer ledger.

Отчёт прогона без кода проекта и текстов кейсов (что выносить — по правилам компании): `python -m tools.run_pipeline report --project <abs>
--run <id>` пишет в каталог прогона `report.md`, `report.json` и `questions-for-analyst.md`. В отчёте
шаги со временем (часы машины, не проверяются), длительность и размер входа каждого шага модели
против бюджета шага, самый крупный шаг против окна, `transport_attempts`, коды остановок, числа, карантин (файл, метод, ref) и
окружение — без кода проекта, документа и ответов модели целиком (бывают короткие слова моделей, в них — слова документа, и правка автотеста); из кейсов — только строка предусловия, если её подготовка не удалась;
у прогона по дефекту — начало текста падения теста, в нём бывает ответ приложения.
Ревью может принять кейсы с замечаниями `WARNING`/`INFO` (FaT-RN): в `report.md` — раздел «Замечания ревью»
(severity, код-идентификатор, ID кейсов из итогового документа), текст — в `questions-for-analyst.md`,
в выводе `finish`/`status` — `review_notes` (число и путь к ответу ревью). Кейсы код не меняет.
Если первое ревью вернуло часть кейсов на доработку или убрало, его замечания `WARNING`/`INFO` остаются для кейсов, которые вошли в набор без изменений
(строки `review_notes` с `kept: true`; замечания ревью доработки — с `rework: true`, у обоих ревью в `status`/`finish` — `paths`); замечание, называющее доработанный или убранный кейс, не показывается.
Так же ревью автотестов: раздел «Замечания ревью автотестов» и `autotest_review_notes`; ID — из итогового
документа и проверенной автоматизации. О каждом месте говорит последнее ревью, которое его читало: второе ревью не читает файлы, не менявшиеся с первого,
и замечания первого к ним остаются (`kept: true`, у второго — `rework: true`, `paths` — оба ответа); замечание без места, с незнакомым ID или задевающее прочитанное второй раз место не показывается.

Zephyr без ручных правок (FaT-7): до первого прогона (или после его конца: новый файл в проекте посреди прогона останавливает автотесты) положите в проект CSV-экспорт Zephyr Scale с заглушками, где заполнены
«АС», «Вид тестирования», «Команда», «Приоритет теста», «Статус», и укажите путь в `.skillsrc`:
`"projection": {"zephyr": {"template": "zephyr/stubs.csv"}}`. После закрытия попытки
`python -m tools.zephyr_template_export --project <abs> --run <id> --cases <…zephyr-scale.csv>` пишет рядом
`<doc>.r<N>.zephyr-import.csv`: значения из первой заполненной заглушки, лишние колонки шаблона в конце,
разделитель как в шаблоне («,» или «;»), UTF-8 с BOM. «Автоматизирован» (если в шаблоне да/нет) — «да»
только для кейса с кодом в принятой автоматизации. У повтора, написавшего кейсы заново, тот же вызов строит и второй файл — `<doc>.r<N>.zephyr-import.новые-<K>.csv`: строки этих кейсов те же, что в полном файле; файл, который не тот, что записал пакет, не строится (в ответе — слова об этом). Шаблон не в UTF-8 — ошибка с подсказкой до экспорта.
Сам набор кейсов и его квитанция не меняются; в прогоне остаются только путь и digest шаблона. Шаблон выгрузили заново, а рядом лежит файл по прежнему: если его записал пакет (digest файла — в `zephyr-import.json`, `output_sha256`), тот же вызов заменяет его; файл, записанный не пакетом или изменённый после записи (и файл из записи без digest — прежний выпуск), не трогается: `ZEPHYR_EXPORT_CONFLICT`. Пока файл не заменён, состояние `set` с ключом `stale` и словами «не грузите его».

Техника и приставка названия (v0.10): `Labels` файла `…zephyr-scale.csv` несёт слово техники кейса (`классы-эквивалентности`, `граничные-значения`, `таблица-решений`,
`попарное-тестирование`; OTHER и кейс без техники — без слова; метки кейса остаются, слово после них, повторов нет; у кейса без Key это слово пакета: при новой технике оно заменяется, не названа или OTHER — остаётся). Приставка названия — настройка проекта, по умолчанию выключена:
`"projection": {"zephyr": {"name_template": "{система} {требование} — {название}", "system": "Заказы"}}`; поля шаблона — `{система}`, `{требование}` (код из документа команды, не номер
пакета), `{название}` (ровно одно); неизвестное поле — отказ `ready` и `scan` с причиной. Настройка записывается в квитанцию набора при публикации: сборка по разделам и выгрузка по шаблону
пересобирают файл по квитанции, а не по `.skillsrc` сегодняшнего дня. Код требования — метка в начале требования (`REQ-7`, `FR-3.1`, `G01.`, `4.3.1`; у кейса с несколькими требованиями первая); где в документе есть нумерация, одиночная метка другого вида
(`UTF-8`, `1.5`) кодом не считается. Название, которое с приставкой длиннее 255 знаков (по ячейке CSV), остаётся без неё (`ZEPHYR_NAME_TOO_LONG`). Кейс с Key не меняется ничем: ни приставки, ни слова техники в `Labels`.
Приставка этого шаблона при повторной подаче CSV узнаётся с любой меткой на месте кода или без неё и заменяется текущей, где код найден (где в шаблоне рядом с кодом нет ничего, кроме пробелов, узнаётся только код, найденный сейчас: другая метка у названия — его часть, прежний код остаётся рядом с новым); где не найден, название остаётся как есть; после смены `system` старая
приставка остаётся частью названия. Пустое значение или `null` в `name_template`/`system` — настройка выключена; отказ называет поле (`projection.zephyr.name_template` или `.system`). Любая правка `.skillsrc`
посреди прогона его останавливает: настройку меняют между прогонами.

Company runner, production rollback и реальный Zephyr tenant round-trip для core pilot
остаются `N/A`.
