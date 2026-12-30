"""The one table ``code -> fix`` of the refusals an agent meets.

A refusal that carries its own fix (``error.fix``, a ``; fix: …`` tail, a row of ``diagnostics``) keeps it; the table is
what ``tools.json_cli.error_fields`` and ``HostStop`` fall back to, so every code has a way out in the envelope.  The
names of the codes are the refusals' own and do not change here; the texts say what to do, not what the rule is.
"""

from __future__ import annotations

from typing import Mapping, Sequence

from tools.names import new_session

# one rule for the three blocker codes (audit of the work: 6 refusals, 3 iterations over one question)
_BLOCKER_RULE = (
    "блокер ставится только на отсутствующий или неподтверждённый технический элемент шага; пара code → field_path: "
    "UNRESOLVED_OPERATION и UNSUPPORTED_AUTOMATION_CAPABILITY → /operation, UNRESOLVED_INPUT_BINDING → /inputs, "
    "UNRESOLVED_OUTPUT_BINDING → /outputs, UNRESOLVED_ASSERTION, UNSUPPORTED_ASSERTION_DIALECT и UNCONFIRMED_TYPE → "
    "/expectations/<n>/assertions. Шаг с блокерами: у каждого expectation с пустым assertions свой блокер на "
    "/expectations/<n>/assertions; операция есть, входы и утверждения связаны — блокер лишний, убери его. "
    'Пример: {"blocker_id": "BLOCK-<namespace>-1", "code": "UNRESOLVED_INPUT_BINDING", "field_path": "/inputs", '
    '"reason": "адрес не подтверждён", "provenance": ["<источник>"]}'
)

_STAGES = "context-marker, tc-generator, tc-reviewer, tc-to-autotest, autotest-reviewer"
_DELETE_FIELD = "удали поле {name} из ответа — код поставит его сам"

# the whole review in one sentence — the fix of the refusals of its stage and the way out of `status` (item 5)
REVIEW_CHAIN = ("ревью — `tools.api prepare --run-root <run> --stage tc-reviewer:canonical --fresh-context yes|no [--invocation-id <метка сессии ревьюера>]` → вызов ревьюера по пакету, его ответ — в `incoming/tc-reviewer-canonical.json` прогона → `tools.api submit --run-root <run> --stage tc-reviewer:canonical`")

FIXES: dict[str, str] = {
    # --- the review layer ---
    "REVIEW_CONTEXT_LIMIT": "прочитанные файлы больше запаса этой сессии — так бывает только у ревью, открытого прежней версией пакета (новое вмещает все файлы inventory): "
                            "сессия ещё ждёт вердикта — закрой её `tools.api submit --run-root <run> --stage tc-reviewer:canonical "
                            "--abort REVIEW_CONTEXT_LIMIT`; вердикт уже записан — начни новый прогон (scan --new-run) и открой ревью заново командой `tools.api prepare --stage tc-reviewer:canonical`",
    "PROJECT_PATH_TOO_LONG": "проект лежит слишком глубоко для этой настройки Windows, прогон не создан: покажите человеку поле human; после переноса проекта "
                             "(или включения длинных путей) повторите ту же команду scan с теми же документами",
    "REVIEWER_PROTOCOL": "входы не совпадают с журналом: повтори `tools.api prepare` / `submit` со стадией `tc-reviewer:canonical` — код берёт входы из журнала",
    "ORCHESTRATION_INPUT": "входы ревью не прошли проверку: их перечень называет diagnostics; файлов у агента нет — повтори `tools.api submit --stage tc-reviewer:canonical`",
    "ORCHESTRATION_PUBLICATION": "публикация не прочиталась обратно: ничего не правь руками, повтори команду; повторный отказ — "
                                 "сообщи код и run_id владельцу пакета",
    "ORCHESTRATION_RECEIPT": "квитанция не та: ничего не правь руками, квитанции берутся из журнала; повтори `tools.api submit --stage tc-reviewer:canonical`",
    "ORCHESTRATION_SELECTION": "выбор редакции отказан: смотри diagnostics, исправь названное в ответе ревьюера и повтори `tools.api submit --stage tc-reviewer:canonical`",
    "ORCHESTRATION_VERIFICATION": "проверка выбранной редакции не прошла: ничего не правь руками, повтори `tools.api submit --stage tc-reviewer:canonical`; "
                                  "повторный отказ — сообщи код и run_id владельцу пакета",
    "INDEPENDENCE_UNVERIFIED": "ревью требует свежего контекста: передай --fresh-context yes, если ревьюер запущен новым "
                               "сеансом; нового сеанса нет — человек согласен на ревью в той же сессии: повтори prepare с --fresh-context no --accept-self-review",
    "ATTEMPT_TERMINAL": "попытка закрыта, итог — report.md прогона; новая работа — новый прогон (scan --new-run)",
    # --- the review in two commands ---
    "FRESH_CONTEXT_REQUIRED": "--fresh-context yes — ревьюер отдельный субагент или вызов без истории генерации; ревью в той же сессии — "
                              "человек согласен на ревью в той же сессии: --fresh-context no --accept-self-review (или review.self: true в .skillsrc)",
    "REVIEW_ALREADY_OPEN": "ревью уже открыто: повтори `prepare --stage tc-reviewer:canonical` с теми же --invocation-id и --fresh-context или иди "
                           "дальше — ответ ревьюера в слот и `submit --stage tc-reviewer:canonical`",
    "REVIEW_LEDGER_UNBOUND": "файл леджера ревьюера лежит без событий и это не та ревизия, что публикуется: повтори ту же команду с теми же входами "
                             "(она допишет события), иные входы — новое ревью, новый прогон (scan --new-run)",
    "RECEIPT_FILE_UNBOUND": "файл квитанции лежит без событий журнала, а его байты не те, что публикуются: повтори команду с теми же входами, что дали "
                            "файл (она допишет события), иные входы — новый прогон (scan --new-run)",
    "BASELINE_UNBOUND": "baseline прогона не сходится с записью попытки (файл подменён или прогон повреждён): начни новый прогон тем же scan с --new-run",
    "BASELINE_DRIFT": "файлы проекта изменились после scan: верните их к состоянию на момент scan или начните новый прогон тем же scan с --new-run",
    "REVIEW_CLOSED": "ревью закрыто (сессия прервана или завершена), вердикт в него не добавить; новое ревью — новый прогон (scan --new-run)",
    "REVIEW_CANARY_MISMATCH": "карта канареек или вид ревьюера не совпадают с квитанцией review-canaries журнала: ничего не правь руками; "
                              "вид и карту строит `tools.api prepare --stage tc-reviewer:canonical` (или `python -m tools.review_view --candidate`) — если файлы "
                              "испорчены или удалены, начни прогон заново (scan --new-run) и сообщи код и run_id владельцу пакета",
    "REVIEW_SUCCESSOR_DOCUMENT": "в этом ревью целый документ (successor_document) не принимается — только правки: дай исправления правками "
                                 "artifacts.successor_edits (SKILL tc-reviewer, AUTO_FIX), целый документ убери; отдай ответ единственным "
                                 "повтором стадии (--transport-attempts 2)",
    "REVIEW_BLOCKING_NO_CASE": "BLOCKING-замечание не называет кейсов, и пакет отклонил бы весь набор: о части кейсов — назови их в related_ids; общее пожелание — "
                               "severity WARNING; негоден весь набор — подай тот же ответ ещё раз единственным повтором стадии (--transport-attempts 2)",
    "REVIEW_CODEWORD_NAMED": "ревьюер назвал контрольное слово генератора — он видел задачу генератора: проведи ревью в новой сессии "
                             "(/clear или новое окно: " + new_session("Проведи ревью прогона <run_id>") + ") и подай её ответ; ревью в той же сессии — "
                             "только если человек согласен: prepare с --fresh-context no --accept-self-review",
    "MODEL_OUTPUT_TRUNCATED": "повтори стадию один раз (--transport-attempts 2) и попроси модель ответить тем же JSON целиком, компактно, без "
                              "отступов и переносов; дальше — finish, если повтор тоже оборван",
    "ANSWER_FILE_UNREADABLE": "файл ответа не читается: ответ модели лежит в слоте стадии (`answer_slot` из `prepare` или `status`, `incoming/<стадия>.json`); запиши ответ туда и повтори `submit`",
    "ANSWER_JSON_INVALID": 'ответ целый, но не разбирается как JSON (место ошибки — в сообщении): запиши его заново целиком одним JSON-объектом в UTF-8 — без текста до и после, без комментариев и дублей ключей, кавычки внутри строк экранированы; подай новый файл единственным повтором стадии (--transport-attempts 2)',
    "REVIEW_NOT_OPEN": "сначала " + REVIEW_CHAIN,
    "REVIEWER_RESPONSE_MISSING": "ответ ревьюера не записан: положи его в `incoming/tc-reviewer-canonical.json` и повтори `tools.api submit --stage tc-reviewer:canonical`; "
                                 "ревьюера ещё не вызывали — " + REVIEW_CHAIN,
    # --- the model stages of the journal ---
    "MODEL_REQUEST_INVALID": "prepare --stage <стадия>:<экземпляр>; стадии: " + _STAGES + "; стадию с номером ревизии называет run_pipeline status (next.stage)",
    "MODEL_REQUEST_DUPLICATE": "у стадии один запрос: повтори prepare (он отдаёт тот же запрос), ответ отдай в submit",
    "MODEL_REQUEST_OUT_OF_ORDER": "стадии цепочки идут по порядку: сделай prepare следующей стадии, названной в сообщении (run_pipeline status: next.stage)",
    "MODEL_INPUTS_MISMATCH": "входы стадии не совпадают с журналом: возьми digest и источник из сообщения отказа (он называет верный "
                             "digest каждой позиции) и повтори prepare этой стадии (входы он берёт из журнала сам); у ревьюера кейсов запроса вручную нет — " + REVIEW_CHAIN,
    "MODEL_STAGE_ARTIFACT_INVALID": "ответ не прошёл схему стадии: исправь поля из diagnostics и отдай ответ единственным повтором "
                                    "стадии (--transport-attempts 2)",
    "MODEL_RESPONSE_DIGEST_MISMATCH": "удали из ответа поля digest, названные в сообщении, — код поставит их сам; отдай ответ "
                                      "единственным повтором стадии (--transport-attempts 2)",
    "MODEL_REUSE_REFUSED": "переиспользовать можно разметку, plan, пачки и ревью кейсов принятого целиком прогона того же проекта с теми же входами; "
                           "причина названа в сообщении; иначе prepare без --reuse-from",
    "MODEL_REUSE_MISMATCH": "ответ переиспользуемой стадии не меняется и в слот не кладётся: prepare --stage <стадия> --reuse-from <run_id> берёт его из источника сам",
    "REUSE_SOURCE_INVALID": "файл прошлого прогона, названный в сообщении, повреждён или изменён — из него ничего не берётся и в новый прогон ничего не записано; "
                            "покажи это человеку; иначе prepare без --reuse-from",
    "MODEL_STAGE_ANSWERED": "у стадии уже есть ответ, другой его не заменит; дальше — следующая стадия",
    "MODEL_STAGE_NOT_REQUESTED": "сначала запрос стадии (prepare --stage <стадия>), потом ответ в слот и submit",
    # --- batches (BatchAssemblyError) ---
    "BATCH_ID_CONFLICT": "batch_id, namespace и идентификаторы фрагмента должны быть из плана пачки: возьми их из batch-plan.json "
                         "и не меняй; идентификаторы внутри фрагмента начинаются с namespace пачки",
    "BATCH_PARTITION_CONFLICT": "фрагмент закрывает ровно требования своей пачки: owned_source_requirement_ids — как в плане, "
                                "mappings — по одному на каждое из них, кейс ссылается только на требования своей пачки",
    "BATCH_SEMANTIC_CONFLICT": "смотри diagnostics: у каждой строки свой путь и fix; исправь все за один заход и подай фрагмент единственным повтором стадии (submit --transport-attempts 2)",
    "BATCH_UNCOVERED_REQUIREMENT": "у каждого требования пачки должен быть кейс: добавь кейс с этим requirement_ids (или кейс с явным блокером). Без кейса остаётся только "
                                   "требование, о котором одном задан вопрос в analyst_questions (чего не говорит документ), и таких немного — пределы в message; это ошибка ответа, "
                                   "стадия имеет единственный повтор",
    "BATCH_CAPABILITY_CONFLICT": "одна операция (adapter + action) — одно описание во всех пачках: возьми описание из сообщения отказа слово в слово, вместе с его capability_id; другой id для той же операции даст тот же отказ",
    "IMPORT_HUMAN_FIELD_CHANGED": "кейс из CSV импорта не переписывается: верни человеческие поля (title, шаги, ожидания) как в CSV; кейсов в пачке — по одному на кейс CSV плюс новые под requirements из `write` скелета, у новых Key пуст",
    "IMPORT_TRACE_CHANGED": "requirement_ids кейса импорта должны вести только к требованиям его строки CSV (новый кейс — только к требованиям из `write`): верни трассировку",
    # --- cases import (moved from cases_import._FIXES) ---
    "IMPORT_CASE_LINKS": "в ответе context-marker:requirements у каждой строки-кейса CSV ровно одна связь case_links: row — номер "
                         "записи кейса в CSV (шапка — 1, первый кейс — 2), source_requirement_ids — SREQ этого ответа, пустой список только с reason; требование, добавленное ещё не внесённым изменением (ADDED живой дельты), ни с одной строкой не связывай — под него пишутся новые кейсы; verdict (fits / rewrite / obsolete) "
                         "обязателен на судимых строках — их назвала строка отказа, rewrite — со связями и reason, obsolete — без связей, с reason и removed "
                         "{capability, name} из REMOVED дельты; отдай исправленный "
                         "ответ единственным повтором стадии (--transport-attempts 2), ничего не записано",
    "IMPORT_LINKS_NOT_ANSWERED": "при --docs требования и связи кейсов размечает модель: сначала prepare и submit --stage "
                                 "context-marker:requirements, потом submit --stage plan",
    "IMPORT_CSV_V4": "выгрузите кейсы в профиле v5 (по умолчанию) или экспортом из Zephyr — в Test Data должен быть текст человека",
    "ZEPHYR_CSV_COLUMNS": "нужен экспорт тест-кейсов Zephyr Scale в CSV с колонками шаблона; лишние колонки уберите из выгрузки",
    "ZEPHYR_CSV_ROWS": "заполните названные ячейки CSV: у кейса Name и хотя бы один шаг, у каждого шага Step и Expected Result — "
                       "наблюдаемый результат системы, не «успешно», «ok» или «—»; потом повторите scan --cases",
    "IMPORT_CSV_SECRET": "уберите секрет из CSV (токен по подписи, закрытый ключ, учётные данные в адресе, Key, похожий на пароль): замените значение плейсхолдером <…> "
                         "(например <пароль>) и повторите scan --cases; файл с секретом модель не увидит",
    "PROJECT_NOT_FOUND": "проверь --project: абсолютный путь к корню проекта, и такая папка должна существовать (опечатка, переменная оболочки, "
                         "подставленная в путь); повтори команду с исправленным путём",
    "ZEPHYR_CSV_ENCODING": "сохраните CSV в UTF-8 (Excel: Файл → Сохранить как → CSV UTF-8)",
    "ZEPHYR_CSV_NOT_CSV": "нужен экспорт тест-кейсов Zephyr Scale в CSV",
    "ZEPHYR_CSV_DELIMITER": "нужен CSV с разделителем «,» или «;» и колонками Zephyr (Name, …)",
    "IMPORT_NOT_CASES_RUN": "импорт — для прогона scan --cases; у этого прогона требования размечает модель",
    "IMPORT_CSV_CHANGED": "CSV изменился после scan: верните его — прогон продолжится; или начните новый прогон: scan --cases --new-run",
    "IMPORT_REQUIREMENTS_INVALID": "требования собрал код пакета из CSV, а не модель — повтор их не исправит: это дефект пакета; "
                                   "покажи человеку это сообщение и сохрани папку прогона для разработчиков пакета",  # read_cases refuses every CSV that could fail it
    "ZEPHYR_CSV_PROFILE": "профиль CSV — zephyr-scale-step-row-24-v7 (по умолчанию: v6 и слово техники в Labels), zephyr-scale-step-row-24-v6 (текст человека и запрос HTTP-шага), "
                          "zephyr-scale-step-row-24-v5 (только текст человека) или zephyr-scale-step-row-24-v4 "
                          "(плюс машинные колонки шагов); профили v1–v3 только читаются; других значений нет",
    "NAME_TEMPLATE_PROFILE": "приставку названия ставит только профиль CSV zephyr-scale-step-row-24-v7 (по умолчанию): возьми его или убери name_template из .skillsrc",
    # --- the host (HostStop without a fix at its raise site) ---
    "FINISH_FACT_UNDETERMINED": "у прогона нет попытки: finish закрывает попытку, а её нет — сначала дойди до prepare "
                                "(run_pipeline status называет следующий шаг); для прогона, где работа не начата, "
                                "достаточно scan --new-run",
    "INVENTORY_INVALID": "опись проекта не читается или не сходится с диском: повтори scan (--new-run), файлы проекта не меняй во время scan; "
                         "если detail называет module или attempt.schema.json — проверь в .skillsrc root модуля: путь существующей папки проекта",
    "PACK_INCOMPLETE": "в папке пакета нет файла, который читает код: пакет скопирован не целиком или файл удалён — возьмите поставку заново "
                       "и проверьте её `python -m tools.doctor --root <папка пакета>`; прогон не правьте",
    "SKILLSRC_UNREADABLE": ".skillsrc должен быть обычным файлом внутри проекта: уберите каталог, junction или ссылку с этим именем "
                           "(или права на чтение) и повторите scan; нужен новый — `python -m tools.init_skillsrc --project <проект> --write`",
    "RUN_ROOT_UNSAFE": ".pilot-runs в проекте (или папка прогона в нём) — ссылка: junction или симлинк, прогоны по ссылкам не пишутся. Удалите ссылку "
                       "(rmdir для junction, rm для симлинка — содержимое целевой папки останется) и повторите команду: прогоны создаются в самом проекте",
    "SOURCE_TARGET_INVALID": "укажите --target папкой или файлом этого модуля: путь от корня модуля или от корня проекта, без диска и «..», например src",
    "CONTEXT_ROOT_INVALID": "paths.context в .skillsrc — папки проекта вне модуля: они должны быть (без «..» и ссылок) и не пересекаться ни с модулем, ни друг с другом; "
                            "поправьте путь или уберите ключ у модуля и повторите команду",
    "DOCS_REQUIRED": "добавьте --docs <путь внутри проекта>",
    "MODULE_REQUIRED": "повторите команду с --module <id> из этого списка",
    "CASES_CSV_NOT_IN_INVENTORY": "положите CSV в папку проекта, которую пакет не исключает (не .git, build, node_modules и т. п.), или уберите названную причину и повторите команду",
    "SKILLSRC_NOT_IN_INVENTORY": "уберите из .skillsrc значение, похожее на пароль, или впишите имя переменной окружения (если файл исключён другим правилом — уберите его причину, правило названо в сообщении) и повторите команду",
    "NO_SUPPORTED_MODULE": "положите в папку модуля манифест сборки поддерживаемого стека (pom.xml, build.gradle, pyproject.toml, package.json, go.mod…) или назовите модуль в .skillsrc и повторите команду",
    "MODULE_ROOT_INVALID": "в .skillsrc у модуля root — путь его папки от корня проекта (папка есть, без «..» и ссылок); поправьте и повторите команду",
    "SNAPSHOT_DOCS": "--docs и --reference — пути внутри проекта к существующим файлам или папкам, не ссылкам и не junction",
    "EXECUTION_COORDINATES": "--run — один точный run_id этого проекта из run_pipeline status; --project — корень проекта прогона",
    "EXECUTION_RECEIPT": "выполнение закончилось, а квитанция не записана или не читается: повтори команду (она идемпотентна), "
                         "руками журнал не правь",
    "BASELINE_INCOMPLETE": "замер состояния проекта до запуска не читается: повтори prepare-execution (замер делает код), файлы проекта не меняй",
    # --- bare ValueErrors that became codes ---
    "INVALID_ARGUMENT": "проверь флаги команды: tools.api <команда> --help",
    # --- the audit of the canon: the order is the code's work, the rest is the agent's ---
    "CANONICAL_REQUIREMENT_ID_ORDER": "requirement_ids кейса — в порядке requirements документа (display_order); submit ставит "
                                      "порядок сам",
    "CANONICAL_CATEGORY_ORDER": "categories кейса — в порядке positive, negative, boundary, authorization, security, concurrency, "
                                "idempotency, observability, functional; submit ставит порядок сам",
    "CANONICAL_ARGUMENT_ORDER": "arguments capability — по name в порядке кодовых точек Unicode",
    "CANONICAL_RESULT_ORDER": "results capability — по name в порядке кодовых точек Unicode",
    "CANONICAL_CAPABILITY_ORDER": "operation_capabilities — по capability_id в порядке кодовых точек Unicode",
    "CANONICAL_BLOCKER_ORDER": "automation_blockers шага — по blocker_id в порядке кодовых точек Unicode",
    "CANONICAL_SOURCE_REQUIREMENT_ORDER": "source_requirements — документы подряд, внутри документа по номеру строки как числу",
    "CANONICAL_DISPLAY_ORDER": "display_order элементов списка — 1, 2, 3 … подряд без пропусков и повторов; удали поле display_order — код поставит его сам по позиции",
    "SCOPE_PLAN_UNREADABLE": "опубликованный план пачек есть в журнале, но не читается (файл удалён или изменён): охват не берётся из scope-decision.json; "
                             "run_pipeline status называет файл — восстановить его нельзя, начни новый прогон: scan --new-run",
    "CANONICAL_DOCUMENT_ID": "document_id — безопасный идентификатор (буквы, цифры, . _ : -), как в заголовке пачки; поле не меняй",
    "CANONICAL_NONFINITE_NUMBER": "числа в JSON конечные: NaN и Infinity не допускаются",
    "CANONICAL_REVISION_TYPE": "revision — целое число, 1 для нового документа",
    "SEMANTIC_BLOCKER_PATH": _BLOCKER_RULE,
    "SEMANTIC_MISSING_ASSERTION_BLOCKER": _BLOCKER_RULE,
    "SEMANTIC_SPURIOUS_BLOCKER": _BLOCKER_RULE,
    "SEMANTIC_MISSING_OPERATION_BLOCKER": "у шага без operation (null) должен быть блокер с field_path /operation, например "
                                          '{"blocker_id": "BLOCK-<namespace>-1", "code": "UNRESOLVED_OPERATION", "field_path": "/operation", '
                                          '"reason": "…", "provenance": ["…"]}; либо опиши operation',
    "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING": "JSON-шаблон тела ответа должен быть ПОСЛЕДНИМ блоком text ожидания, с отступом (полями, на которые "
                                               "есть утверждения http_body); значения — из утверждений или плейсхолдеры строкой в кавычках \"<значение присутствующего поля>\". "
                                               "Пример тела обычно строит код из утверждений и выходов шага; здесь не построил — корневой указатель (matches, две проверки), пропуск индекса "
                                               "массива, два значения на один путь или литерал на предке: допиши ОДИН блок последним (убери слова после него); для not_exists блок не нужен; "
                                               "тело из одного значения (ответ строкой) — две последние строки text: Пример тела:\n\"Pet deleted\"\n; "
                                               "если в message названа позиция (line, column) — блок есть, но не JSON: поправь запятую, скобку или кавычки в этом месте; заглушка — строка в кавычках \"<…>\"",
    "SEMANTIC_HUMAN_EXPECTATION_BODY_DUPLICATE": "в text ожидания HTTP-шага один JSON-блок — шаблон тела ответа, последний: слей пример тела и шаблон в один, остальные убери",
    "SEMANTIC_HUMAN_EXPECTATION_FIELD_MISSING": "добавь в JSON-шаблон text ожидания поле, на которое есть утверждение (путь — в message)",
    "SEMANTIC_HUMAN_EXPECTATION_UNEXPECTED_FIELD": "убери из JSON-шаблона text поле, на отсутствие которого есть утверждение not_exists",
    "SEMANTIC_HUMAN_EXPECTATION_PLACEHOLDER": "для утверждения exists в шаблоне text — плейсхолдер вроде <идентификатор>, не придуманное значение",
    "SEMANTIC_HUMAN_EXPECTATION_LITERAL_MISMATCH": "значение в JSON-шаблоне text должно равняться литералу утверждения equals, а при contains на корне тела — быть строкой, в которой он есть",
    "SEMANTIC_HUMAN_BODY_MISSING": "в конец test_data шага допиши полный JSON тела запроса с отступом — по нему идут входы body; тело — валидный JSON: значение-заглушка — строка в кавычках (\"<…>\"), не голое <…>; "
                              "если в message названа позиция (line, column) — блок есть, но не JSON: поправь запятую, скобку или кавычки в этом месте; заглушка — строка в кавычках \"<…>\"",
    "SEMANTIC_HUMAN_BODY_UNBOUND": "каждое листовое поле JSON тела в test_data должно иметь вход location=body с pointer (RFC 6901) "
                                   "этого поля: добавь недостающие входы (их перечень — в message), контейнер объектом не связывай",
    "SEMANTIC_HUMAN_BODY_BINDING_MISSING": "вход body указывает на поле, которого нет в JSON тела test_data: поправь pointer или допиши поле",
    "SEMANTIC_HUMAN_BODY_LITERAL_MISMATCH": "значение в JSON тела test_data должно равняться literal входа body по этому pointer",
    "SEMANTIC_HUMAN_BODY_OPAQUE_CONTAINER": "вход не-литерал не может владеть объектом или массивом с конкретными листьями: "
                                            "свяжи листья отдельными входами или заблокируй входы (/inputs)",
    "SEMANTIC_HUMAN_BODY_DYNAMIC_LITERAL": "вход не-литерал показывай в JSON тела плейсхолдером вроде <идентификатор>, не значением",
    "SEMANTIC_HUMAN_HTTP_REQUEST_FORMAT": "test_data HTTP-шага: полный JSON тела с отступом или ровно «Тело запроса отсутствует.»",
    "SEMANTIC_HUMAN_HTTP_RESULT_FORMAT": "text ожидания: описание наблюдаемого результата, пустая строка и «HTTP <код> <причина>» "
                                         "подтверждённого статуса (причина как в стандарте)",
    "SEMANTIC_HUMAN_EXPECTED_PLACEHOLDER": "text ожидания описывает наблюдаемый результат системы, не отметку выполнения теста",
    "SEMANTIC_BODY_TARGET_OVERLAP": "pointer входов body не должны совпадать и не должны быть предком/потомком друг друга: оставь "
                                    "листовые входы, вложенные указатели того же поля удали",
    "SEMANTIC_DUPLICATE_TARGET": "у каждой цели HTTP-входа (location + name или pointer) одна привязка: удали повтор",
    "SEMANTIC_DUPLICATE_ID": "идентификаторы уникальны во всём документе: переименуй повтор",
    "SEMANTIC_CAPABILITY_TYPE_MISMATCH": "тип входа задаёт ИСТОЧНИК, а не semantic_type: literal — json-тип значения (строка — json string, named из неё не сделать), step_output — объявленный тип выхода. "
                                         "Аргумент named-типа (например json_text) питает только fixture/environment/secret_handle (semantic_type = тип аргумента, type_provenance — где он описан) "
                                         "или step_output с выходом того же named-типа; иначе шаг ручной. Выход project_action: semantic_type = типу результата capability. Оба типа — в message",
    "SEMANTIC_DUPLICATE_CAPABILITY_ACTION": "одно действие (adapter + action) — одна capability: объедини описания",
    "SEMANTIC_DUPLICATE_CAPABILITY_ARGUMENT": "у каждого аргумента capability не больше одного входа шага: удали повтор",
    "SEMANTIC_FORWARD_STEP_OUTPUT": "`step_output` берёт выход шага строго выше по порядку шагов кейса — не своего шага и не нижнего: путь в диагностике называет вход или "
                                    "утверждение с такой ссылкой. Утверждение о выходе своего шага — `actual` вида `http_status`/`http_body`/`project_result`, не `step_output`; "
                                    "нужен выход нижнего шага — перенеси это утверждение или вход в тот шаг или переставь шаги",
    "SEMANTIC_HTTP_PATH_BINDINGS": "каждому {плейсхолдеру} пути HTTP нужен вход location=path с тем же name (и наоборот)",
    "SEMANTIC_MANUAL_STEP_OUTPUT": "автоматизируемый шаг не берёт выход ручного шага (manual_only): возьми значение из другого источника "
                                   "или сделай и этот шаг ручным",
    "SEMANTIC_OPERATION_ASSERTION_KIND": "вид actual утверждения не подходит операции шага: у http — http_status, http_header, http_body; "
                                         "у project_action — project_result",
    "SEMANTIC_OPERATION_OUTPUT_KIND": "вид source выхода не подходит операции шага: у http — http_status, http_header, http_body; "
                                      "у project_action — project_result",
    "SEMANTIC_OPERATION_TARGET_KIND": "location входа не подходит операции шага: path/query/header/body — для http, arg — для project_action",
    "SEMANTIC_OPERATOR_TYPE": "оператор берётся по типу значения (у named-типа — по его representation): equals/not_equals — expected того же типа (named-значение и literal несовместимы: "
                              "сравнивай contains/matches или expected-fixture того же named-типа); contains — значение string и literal string; matches — значение string, expected "
                              "{kind: regex, dialect: portable-regex-v1, pattern}, не literal; больше/меньше — integer/number; length_equals — string/array/object и literal integer ≥ 0; "
                              "schema_matches — object/array и schema_ref. JSON-текст (named, representation string) — contains или matches",
    "SEMANTIC_OUTPUT_TYPE": "semantic_type выхода не подходит его источнику",
    "SEMANTIC_TARGET_TYPE": "semantic_type входа не подходит его цели: path — string, integer, number или boolean (id из ответа остаётся integer, URL печатает код), "
                            "header — string, query — скаляр; тип выхода не меняй, чтобы подойти пути",
    "SEMANTIC_TYPE_MISMATCH": "semantic_type входа равен типу его источника (оба в message): literal — json-тип значения, step_output — тип выхода; у fixture/environment/secret_handle — тип аргумента "
                              "и type_provenance. Нужен другой тип — меняй источник, а не semantic_type",
    "SEMANTIC_PARAM_GROUP_MISMATCH": "кейс группы param_group отличается от первого кейса группы не только вариантом. Сравнивается всё, кроме `case_id`, `display_order`, `title`, `objective`, "
                                     "`design_refs`, `param_group` (в группе с импортированным кейсом — ещё `management`, `priority`, `preconditions`: у каждого свои из CSV), у шагов — `step_id`, `action`, `test_data`, у входов и утверждений — `input_id`/`assertion_id`, литеральных значений и образцов `pattern` у `matches`; номер своего кейса (из `case_id`) в предусловии тоже не отличие: "
                                     "операции, capability, виды и места входов и утверждений, ссылки `step_output` (по номеру шага), `expectations`, `automation_blockers` и число шагов "
                                     "должны совпасть. Путь в диагностике — первое расхождение в этом кейсе. Отличие случайное — выровняй. Отличие нужно кейсу — убери у него `param_group`: он станет отдельным кейсом. "
                                     "Требования, шаги, проверки и данные ради группы не меняй. Тот же код при занятом имени: "
                                     "PG-… уже есть в прошлой пачке — дай группе новое имя, группа живёт в одной пачке",
    "SEMANTIC_PARAM_GROUP_PARAMETER": "в группе param_group варьируется ровно один параметр дизайна, у каждого кейса свой вариант: проверь design_refs; параметр нужен в design у каждого CREQ, к которому привязаны кейсы группы",
    "SEMANTIC_PARAM_GROUP_SINGLE": "param_group из одного кейса не бывает: убери группу или добавь вариант",
    "SEMANTIC_REQUIRED_CAPABILITY_ARGUMENT": "каждому обязательному аргументу capability нужен ровно один вход шага (location=arg)",
    "SEMANTIC_UNDECLARED_CAPABILITY_ARGUMENT": "вход arg ссылается на аргумент, которого нет в capability: объяви его или убери вход",
    "SEMANTIC_UNDECLARED_CAPABILITY_RESULT": "выход project_result ссылается на результат, которого нет в capability: объяви его или убери выход",
    "SEMANTIC_RU_RU_HUMAN_FIELDS": "человеческие поля (title, objective, action, text …) — по-русски, content_locale ru-RU",
    "SEMANTIC_SECRET_HANDLE_IN_HUMAN_FIELD": "значение секрета в человеческом поле не пишется: ссылка на secret_handle через safe_label",
    "SEMANTIC_UNCOVERED_REQUIREMENT": "у каждого требования должен быть кейс: добавь кейс с его requirement_ids",
    "SEMANTIC_UNKNOWN_CANONICAL_REQUIREMENT": "ссылка на требование, которого нет в requirements: поправь id или добавь требование",
    "SEMANTIC_WITHOUT_CASE_SHARE": "без кейса осталась больше чем пятая часть требований документа: напиши кейсы по тому, что документ задаёт, а вопросы оставь только о том, чего в нём нет",
    "SEMANTIC_UNKNOWN_CAPABILITY": "operation.capability_id ссылается на необъявленную capability: объяви её в operation_capabilities этого фрагмента; capability прошлой пачки — копия слово в слово из входа prior_capabilities",
    "SEMANTIC_UNKNOWN_REQUIREMENT": "requirement_ids кейса ссылаются на требование, которого нет в requirements: поправь id",
    "SEMANTIC_UNKNOWN_SOURCE_REQUIREMENT": "mapping ссылается на SREQ, которого нет в плане: возьми id из batch-plan.json",
    "SEMANTIC_UNKNOWN_STEP_OUTPUT": "step_output ссылается на несуществующий выход шага: step_id шага — STEP-<хвост case_id после TC->-<NN, номер шага в кейсе двумя цифрами> "
                                    "(STEP-B1-003-02 — шаг 2 кейса TC-B1-003), output_id — имя выхода этого шага; поправь ссылку или объяви выход",
    "SEMANTIC_UNKNOWN_SETUP_OUTPUT": "setup_output берёт выход подготовки этого же кейса: setup_id — из его `setup`, output_id — имя её выхода",
    "SEMANTIC_FORWARD_SETUP_OUTPUT": "подготовка берёт выход только той подготовки, что выше по порядку; выход шага ей недоступен — шаги идут после подготовки",
    # --- the setup of a case (canonical 1.2.0): the words for the agent ---
    "SETUP_PRECONDITION_UNKNOWN": "Подготовка <SETUP-id> ссылается на предусловие <N>, а у кейса их <M>",
    "SEMANTIC_UNMAPPED_CANONICAL_REQUIREMENT": "у каждого требования канона должен быть mapping с исходным SREQ",
    "SEMANTIC_UNMAPPED_SOURCE_REQUIREMENT": "у каждого SREQ пачки должен быть mapping: добавь недостающий",
    # --- the paths the agent names (tools.output_guard) ---
    "API_OUT_OUTSIDE_RUN": "--run-root — существующий прогон `<project>/.pilot-runs/<run_id>` (каталог из вывода `scan`); повтори команду с ним",
    "OUTPUT_DIR_OUTSIDE_RUN": "каталог публикации прогона `<run>/published` подменён ссылкой (junction) или ведёт за пределы прогона: код ничего туда не записал; агент ничего не правит — человек удаляет эту ссылку (на её месте должна быть обычная папка внутри прогона или её нет) и повторяет ту же команду",
    "INPUT_OUTSIDE_PROJECT": "передай --run-root <run> (или --project) и файл внутри этого проекта; без них — файл внутри прогона <project>/.pilot-runs/<run_id>/",
    # --- the pause after the marker (tools.scope_pause) ---
    "AUTOMATION_ORPHAN_FILE": "каждый файл из generated_files несёт хотя бы один символ, связанный строкой implementation_relations с шагом или утверждением кейса; файл-помощник без такого символа не принимается — держи помощники внутри тестового класса, а лишний файл убери",
    "AUTOMATION_MISSING_SETUP_COVERAGE": "Автотест не выполняет подготовку <SETUP-id> кейса <TC-id>: вызови помощник подготовки до первого шага, проверять её не нужно",
    "AUTOMATION_SETUP_ASSERTED": "Подготовка <SETUP-id> кейса <TC-id> проверяется в автотесте: убери проверку, помощник сам падает, если подготовка не удалась",
    "AUTOMATION_RELATION_ORDER": "строки implementation_relations — в порядке документа кейсов: по кейсу, внутри кейса сначала строки подготовки (setup) по её порядку, затем по шагу, у шага строка операции (operation) раньше строк проверок (assertion), затем по ожиданию и по проверке, при равенстве по file_id и symbol_id",
    "REPAIR_FILES_CHANGED": "файлы проекта или тестов правили или удалили после запуска: finish закроет прогон по первому запуску, правка в файлах останется как есть; если правка не нужна — верни файлы сам, и тогда починку можно начать",
    "REPAIR_VERDICT_MISSING": "в verdicts — по одной строке {group, side, case_id, quote, reason} на каждую группу подготовки (setup) входа починки: добавь недостающую",
    "REPAIR_VERDICT_EXTRA": "в verdicts только группы подготовки из repair-input.json (поле group); убери строку лишней группы",
    "REPAIR_VERDICT_DUPLICATE": "на группу — одна строка verdicts: убери вторую",
    "REPAIR_VERDICT_CASE": "case_id — один из кейсов этой группы (поле cases группы во входе)",
    "REPAIR_VERDICT_QUOTE": "quote у вердикта test и application — дословная подстрока текста требования этого кейса (не пересказ, не текст кейса), не короче 15 и не длиннее 200 знаков (или текст требования целиком, если он короче): скопируй из исходных требований кейса; у stand и unclear цитата не нужна",
    "REPAIR_VERDICT_REASON": "reason — одна-две фразы, до 300 знаков, не пустой",
    "REPAIR_FILE_UNKNOWN": "в files — только файлы из автотестов, которые запускали: тот же file_id и path; новый файл и удаление файла не принимаются",
    "REPAIR_FILE_TOO_BIG": "файл с правкой не длиннее 256 КБ: верни файл, как он был, и правь только нужные места",
    "REPAIR_DIFF_TOO_LONG": "правка слишком велика, чтобы ревьюер увидел её всю (до 12 000 знаков разницы на файл): сократи её до подготовки и запроса упавших тестов, не меняя концы строк и порядок всего файла",
    "REPAIR_FILE_TWICE": "каждый файл назван в files один раз: слей правки в одно содержимое",
    "REPAIR_FILE_UNCHANGED": "в files — только файлы, которые ты изменил; файл без изменений убери из списка",
    "REPAIR_FILES_FOR_APPLICATION": "ни у одной группы нет side: test (только application, stand, unclear): тесты таких групп не меняются, files — пустой список; либо признай группу тестовой и правь только её тесты и их подготовку",
    "REPAIR_NO_FILES": "группа отмечена как «тест» (side: test), а файла с правкой нет: приложи файл целиком, либо назови, чья это вина (side: application, stand или unclear)",
    "REPAIR_GUARD": "охранник не пускает правку: проверка, ожидаемое значение, аннотация, параметры теста, адрес стенда и тесты, которые не падали, не меняются; верни это место как было и правь только подготовку и запрос упавших тестов",
    "REPAIR_INPUT_UNREADABLE": "вход починки или запущенные тесты не читаются: ответ не проверить; повтори команду, если не помогает — закрой прогон командой finish",
    "REPAIR_REVIEW_MISSING": "в group_reviews — по строке {group, agree, reason} на каждую группу подготовки входа: добавь недостающую",
    "REPAIR_REVIEW_EXTRA": "строка group_reviews — объект {group, agree, reason} группы подготовки входа",
    "REPAIR_REVIEW_DUPLICATE": "на группу — одна строка group_reviews: убери вторую",
    "REPAIR_REVIEW_REASON": "reason — одна-две фразы, до 300 знаков, не пустой",
    "REPAIR_REVIEW_ACCEPT_DISAGREE": "ПРИНЯТЬ нельзя, пока по группе, которую правщик назвал делом теста, у тебя agree: false: либо согласись с группой (agree: true), либо поставь ОТКЛОНИТЬ",
    "AUTOTEST_REVIEW_LAST": "вторая версия автотестов последняя, правку уже никто не внесёт: правка не меняет того, что проверяет тест, — ПРИНЯТО с замечанием WARNING; "
                            "меняет — ТРЕБУЕТ ДОРАБОТКИ с замечанием BLOCKING; corrections в обоих случаях пустые",
    "AUTOTEST_REVIEW_COVERAGE": "reviewed_symbol_pairs — каждая пара (file_id, symbol_id) таблицы «символы» (generated_symbols) ровно один раз, из какого бы текста вида ты их ни собрал: ни пропущенной, ни лишней, ни повтора; порядок не важен",
    "AUTOTEST_REVIEW_FILE_COVERAGE": "reviewed_files — каждый файл из generated_files (file_id и его content_digest) ровно один раз: ни пропущенного, ни лишнего, ни повтора; порядок не важен",
    "RUNNER_COMMAND_TOO_LONG": "команда запуска тестов длиннее предела строки (длина и предел — в строке отказа): Java — меньше классов, без вложенных классов с тестами, без методов с @Test, не связанных с кейсами, помощник подготовки без @Test; "
                               "pytest — меньше файлов с тестами, без функций и методов test_*, не связанных с кейсами, помощник подготовки без префикса test_",
    "RUNNER_COMMAND_NOT_PRINTABLE": "в имени метода или класса теста (или в пути проекта и сборщика) есть символ, который cmd.exe, PowerShell или sh прочтут как подстановку: переименуй метод или класс (буквы, цифры, _; без $) и повтори submit; "
                                    "путь переименовывает или переносит человек",
    "AUTOMATION_PLACEHOLDER_LITERAL": "в content файла стоит токен метки прогона буквально: замени его суффиксом из букв, посчитанным один раз на запуск класса (длина поля канона держится); в комментарии пиши без угловых скобок",
    "STAGE_NO_PLAN": "в журнале есть запрос пачки, а плана пачек в прогоне нет (прогон начат версией без опубликованного плана): покажи это человеку; прогон не продолжается — новый прогон тем же scan с --new-run",
    "SCOPE_MARKER_UNREADABLE": "ответ разметки есть в журнале, но его файл не читается или изменён (контекст дрейфовал): покажи это человеку; прогон не продолжается — новый прогон тем же scan с --new-run",
    "SCOPE_DECISION_MISMATCH": "scope-decision.json расходится с опубликованным планом: верь плану (out_of_scope), файл не правь; другое решение — новый прогон (scan --new-run)",
    "SCAN_INCOMPLETE": "повтори тот же scan (те же --module, --docs, --profile): он достроит недостающие пачки контекста в этом прогоне",
    "SCOPE_DECISION_INVALID": "не правь артефакты прогона руками; другое решение — новый прогон (scan --new-run)",
    # --- the schema: every SCHEMA_* has the generic fix of fix_for; these are the ones that need more ---
    "SCHEMA_ENUM": "значение вне перечня — перечень в message; category: positive, negative, boundary, authorization, security, "
                   "concurrency, idempotency, observability, functional; priority: CRITICAL, HIGH, MEDIUM, LOW; technique: EP, "
                   "BVA, DT, PAIRWISE, OTHER",
    "SCHEMA_ONE_OF": "значение не подходит ни одной из форм: inputs — target {location: path|query|header, name, sensitive} или "
                     "{location: body, pointer, sensitive}, semantic_type — соседнее поле target, не внутри; outputs — source "
                     "{kind: http_status} | {kind: http_header|project_result, name} | {kind: http_body, pointer}, источников log и audit "
                     "нет: такое наблюдение — утверждение ожидания или его блокер",
    "SCHEMA_REQUIRED": "не хватает обязательного поля (его имя — в path): утверждение assertion требует assertion_id, display_order, "
                       "actual, operator и expected (кроме exists и not_exists)",
    # --- a delivery without the execution files ---
    "PROFILE_NOT_IN_PACKAGE": "в этой поставке нет исполнения тестов — повтори команду без --profile или с --profile cases-only: "
                              "кейсы и отчёт доступны, автотесты запускает тот, у кого есть полная поставка",
    "MODE_B_NOT_IN_PACKAGE": "эта поставка — для кейсов, режима автотестов в ней нет: не вызывай его команды; прогон «Кейсы и автотесты», сделанный полной "
                             "поставкой, продолжай её командами, а здесь начни новый — `scan --project <project> --docs <документ> --new-run` без --profile",
    # --- the build is run by a human (materialize prints the command, ingest takes the reports) ---
    "EXEC_REPLACED": "exec заменён: `materialize --project <project> --run <run_id>` кладёт тесты в проект и печатает команду, человек её запускает, "
                     "`ingest --project <project> --run <run_id>` принимает отчёты",
    "COMMAND_NOT_PRINTABLE": "переименуйте или переместите проект (или интерпретатор/модуль) в каталог без символов, которые назвал ответ, и начните прогон заново "
                             "(scan --new-run): путь входит в напечатанную команду, а в cmd.exe, PowerShell и sh они меняют её смысл",
    "INGEST_WITHOUT_MATERIALIZE": "сначала `run_pipeline materialize --project <project> --run <run_id>`: он кладёт тесты в проект и печатает команду для человека",
    "INGEST_REPORT_MISSING": "запустите команду из materialize (`materialize --run <run_id>` напечатает её снова) и повторите ingest; отчёты ищутся там, где напечатал "
                             "materialize, — `--reports` не нужен, а с ним путь абсолютный; сборка не дошла до тестов — `ingest --no-reports --reason BUILD_FAILED|TESTS_NOT_STARTED`; "
                             "тест завис и человек остановил команду — `ingest --no-reports --reason RESULT_UNAVAILABLE`: тесты останутся в проекте",
    "INGEST_REPORT_STALE": "в каталоге отчёты, лежавшие до materialize, или после запуска тестов меняли код: напечатайте новую команду — `materialize --run <run_id> --again`, — запустите её и повторите ingest",
    "INGEST_REPORT_OUTSIDE_MODULE": "отчёты читаются только там, куда их пишет команда из materialize (report_location, без ссылок): перенесите XML туда "
                                    "и повторите ingest без --reports",
    "INGEST_REPORT_MISMATCH": "в отчётах не те тесты, что рецензированы (чужой модуль, лишние, недостающие, дубликаты): напечатайте новую команду — `materialize --run <run_id> --again`, — "
                              "запустите её целиком и повторите ingest",
    "INGEST_TESTS_NOT_RUN": "ни один тест не запускался, новые тесты остаются в проекте: найдите в выводе сборки, почему (остановка до тестов, отбор настройкой), поправьте, "
                            "`materialize --run <run_id> --again`, запустите новую команду, потом ingest; больше не запускать — `ingest --no-reports --reason RESULT_UNAVAILABLE`",
    "INGEST_CHALLENGE_MISSING": "в отчёте нет слова команды из materialize: отчёт получен не этой командой; запустите её и повторите ingest. Запускали её — у surefire выключен enablePropertiesElement: `ingest --no-reports --reason RESULT_UNAVAILABLE`",
    "INGEST_CHALLENGE_MISMATCH": "в отчёте слово другого запуска: запустите команду этой попытки (materialize напечатает её) и повторите ingest",
    "INGEST_TESTS_CHANGED": "верните файлы тестов командой `materialize --run <run_id> --restore` — ваши правки сохранятся в <папка прогона>/replaced/<путь файла>, — запустите новую команду из её ответа и повторите ingest; "
                            "вернуть нельзя — `ingest --no-reports --reason RESULT_UNAVAILABLE`",
    "INGEST_REQUEST_CHANGED": "проект или среда модуля изменились после materialize (имена файлов в message): верните их (новые удалите). Меняли их вы — `materialize --run <run_id> --again`, запустите новую команду, потом ingest; их записали сами тесты — сразу ingest",
    "INGEST_REPORT_CHANGED": "отчёты другие, чем те, по которым записан результат; результат не меняется — для нового прогона `scan --new-run`",
    "INGEST_REASON_WITH_REPORTS": "оставьте одно: отчёты — `--reports <каталог>`, их отсутствие — `--no-reports --reason …`; отчёт последней команды уже лежит на месте — ingest без `--no-reports`; "
                                  "последняя сборка сорвалась до тестов — `materialize --run <run_id> --again`, запустите новую команду и повторите заявление; больше не запускать — `--reason RESULT_UNAVAILABLE`",
    "INGEST_REASON_UNKNOWN": "`--no-reports` требует `--reason BUILD_FAILED|TESTS_NOT_STARTED|RESULT_UNAVAILABLE`, а `--reason` без `--no-reports` не принимается",
    "INGEST_REASON_AFTER_RESULT": "результат попытки уже записан: ingest без --no-reports печатает его снова",
    "MATERIALIZE_RESTORE_NOTHING": "тесты ещё не положены в проект: `materialize` без --restore",
    "MATERIALIZATION_COMMAND_UNBOUND": "файл команды materialize лежит без событий журнала: повторите `materialize` с теми же аргументами",
    # --- the refusals of the cases-only path that had no fix ---
    "RUN_WRITE_FAILED": "файл прогона не записался (message называет его и причину системы): попроси человека освободить место или закрыть файл "
                        "(сам ничего не удаляй и программ не закрывай), потом повтори ту же команду; повтор стадии не потрачен",
    "CONCURRENT_WRITER": "с этим прогоном ещё работают другие команды (части из `ready` идут разом, это верно): подожди несколько секунд и повтори ту же команду",
    "JOURNAL_CORRUPT": "журнал прогона повреждён: начни новый прогон (`scan --new-run`); этот прогон не правь и не удаляй — он нужен для разбора",
    "RUN_FORMAT_OLD": "прогон сделан другой версией пакета: начни новый прогон — scan с теми же --module, --docs и --profile и --new-run; этот прогон не правь и не удаляй",
    "PUBLICATION_UNKNOWN": "исход записи в журнал неизвестен: повтори ту же команду с теми же входами один раз, затем `status` — он покажет, что записано",
    "INPUT_INVALID": "проверь --run-root (каталог прогона `<project>/.pilot-runs/<run_id>`) и входные файлы команды; повтори с исправленными аргументами",
    "PLAN_ANSWER_INVALID": 'файл `incoming/plan.json` — один JSON-объект {"subject": "<название предмета проверки по-русски>"}: непустая строка до 200 знаков '
                           "без управляющих символов, других ключей нет; исправь файл и повтори `submit --stage plan`",
    "GENERATOR_INPUT_CONFLICT": "у попытки уже есть другой такой вход (скелет, capabilities, план или header): продолжай с опубликованным, "
                                "`status` покажет следующий шаг; другое содержимое — новый прогон (`scan --new-run`)",
    "REVIEWER_SESSION_CLOSED": "сессия ревью закрыта: вердикт в неё не добавить; повтор `submit --stage tc-reviewer:canonical` выберет по записанному, "
                               "новое ревью — новый прогон (`scan --new-run`)",
    "REVIEWER_SESSION_OPEN_EVIDENCE": "запрос evidence ждёт ответа: ответь на него (ключ `evidence` с путями в проекте в слоте ответа, затем `submit`) или закрой сессию "
                                      "`submit --stage tc-reviewer:canonical --abort REVIEW_CONTEXT_LIMIT`",
    "REVIEWER_EVIDENCE_PATH_UNKNOWN": "этого файла нет в inventory попытки: `evidence` — только пути файлов проекта из inventory, относительно корня проекта и с `/` (`src/файл.py`) (файлы запросов и ответов прогона, например из model-stage-artifacts, туда не входят; уже выданные называет `status`); пустой `evidence` — убери ключ; правда прочитанный файл проекта из списка не убирай; не из проекта — файлы самого прогона и самого пакета (роли, схемы): их убери",
    "REVIEWER_EVIDENCE_CHANGED": "файл, который прочитал ревьюер, после scan изменили или удалили (message называет его): верните файл как был и подайте тот же ответ снова "
                                 "или уберите его путь из `evidence` (не осталось путей — уберите сам ключ) и подайте ответ; повтор стадии не потрачен, ревью не прерывайте",
    "REVIEWER_EVIDENCE_DUPLICATE": "эти файлы уже выданы ревьюеру: не проси их снова, а новые пути — отдельным запросом",
    "REVIEWER_ABORT_REASON_INVALID": "`submit --abort` — REVIEW_CONTEXT_LIMIT (ревью не помещается в окно модели) или REVIEW_UNUSABLE "
                                     "(ответ дважды не прошёл проверку)",
    "REVIEW_UNUSABLE": "ревью не может закончиться вердиктом: закрой сессию `submit --stage tc-reviewer:canonical --abort REVIEW_UNUSABLE`, затем `finish`; "
                       "следующий заход — команда `next_run` из его вывода",
    "REVIEW_CANDIDATE_NOT_PUBLISHED": "этот кандидат не тот, что опубликован журналом: повтори `prepare --stage tc-reviewer:canonical` — "
                                      "он возьмёт кандидата из журнала",
    "REVIEW_ALREADY_REQUESTED": "ревью этой стадии уже запрошено для другого кандидата: продолжи его (`status` → state, next), новое — новый прогон",
    "REVIEW_INPUTS_UNAVAILABLE": "вход ревью не найден в журнале прогона: проверь --run-root (`status` называет шаг, которого не хватает) и выполни его",
    "CONTEXT_MARKER_PARTS_INCOMPLETE": "не все части разметки отвечены: `status` называет недостающую (next.stage); "
                                       "ответь на неё (`prepare`, `submit`) — последний `submit` повторит слияние",
    "CONTEXT_MARKER_REQUIREMENTS_CHANGED": "требования части не совпали с требованиями шага `context-marker:requirements`: часть их не пишет, `submit` подставляет их сам — "
                                           "значит, журнал прогона нарушен (или часть записана мимо `submit`): начни разметку заново — `scan --new-run`",
    "HARDLINK_UNAVAILABLE": "диск не поддерживает жёсткие ссылки в `<run>/published`: проект и прогон должны лежать на локальном диске с NTFS/ext4 — сообщи человеку",
    "OUTPUT_DIRECTORY_ERROR": "каталог публикации `<run>/published` недоступен (это не папка или нет прав записи): человеку проверить права на каталог прогона",
    "TARGET_INSTALL_FAILED": "публикацию не удалось завершить: ничего не правь руками, повтори команду с теми же аргументами; повторный отказ — "
                             "проверь права записи и свободное место в `<run>/published`",
    "TEMPORARY_WRITE_FAILED": "временный файл публикации не записан: проверь права и свободное место в `<run>/published`, повтори команду",
    "TARGET_READ_FAILED": "опубликованный файл не читается: проверь права доступа `<run>/published`, повтори команду с теми же аргументами",
    "OPENSPEC_SOURCE_CONFLICT": "один прогон — одно изменение OpenSpec: назови в --docs папку или файлы одного openspec/changes/<имя>/ и spec.md его областей "
                                "(остальные живые изменения и неназванный архив код в модель не отдаёт), повтори scan; если отказ пришёл после шага модели — scan --new-run; прочие причины — в сообщении",
    "NEED_DOCS_LIMIT": "документы слишком велики: назови в --docs меньше областей (папку одной области или файлы), повтори scan",
    "PLAN_REVIEW_TOO_LARGE": "код версий пакета до 0.10: так останавливали прогон по оценке размера документа, теперь размер плана только предупреждает; прогон с этим кодом дальше не вести — закрой его и начни новый по разделам документа (`--docs путь#раздел`)",
    "STEP_INPUT_UNRESOLVED": "не стоп: вход шага нашёлся не по журналу (или два файла с одним digest) — одна строка человеку, шаг продолжай",
    # the answer of tc-to-autotest that the model writes and the code does not: the checks of ``submit`` that had an English ``message`` only (tools/automation_acceptance.py); the codes the model cannot reach stay without
    "AUTOMATION_SOURCE_DOCUMENT": "source.document_id — id документа из вида (строка TCDOC-…), как в виде, буква в букву",
    "AUTOMATION_SOURCE_REVISION": "source.revision — номер ревизии документа из вида, числом",
    "AUTOMATION_DUPLICATE_FILE": "у каждого файла в generated_files свой file_id (FILE-1, FILE-2, …): повтор переименуй",
    "AUTOMATION_DUPLICATE_PATH": "у каждого файла свой path, регистр букв путь не различает (Tests/A.java и tests/a.java — один путь): слей файлы в один или дай классам разные имена",
    "AUTOMATION_MIXED_LANGUAGE": "у всех файлов ответа один language — язык модуля (adapter в read): файл другого языка убери",
    "AUTOMATION_PORTABLE_PATH": "path — относительный путь от папки модуля, начинается с корня тестов модуля, через «/», без «..», «:» и «\\», без пустых сегментов, сегментов с точкой или пробелом на конце и имён con, prn, aux, nul, com1–9, lpt1–9; имя файла не длиннее 200 знаков; для Java — класс по FQN под этим корнем",
    "RUNNER_LANGUAGE_FRAMEWORK": "language и framework каждого файла — как у модуля: Java — java и junit5, Python — python и pytest",
    "AUTOMATION_UNKNOWN_FILE": "file_id символа в generated_symbols — только из generated_files этого ответа; символ неизвестного файла убери",
    "AUTOMATION_DUPLICATE_SYMBOL": "symbol_id уникален в пределах файла: у двух символов одного файла разные id",
    "AUTOMATION_DUPLICATE_LOCATOR": "один метод объявляется один раз: два символа одного файла с одним locator слей в один",
    "AUTOMATION_INVALID_JAVA_IDENTIFIER": "в locator Java class_fqn (имена через точки) и method_name — латинские буквы, цифры и _, не начинаются с цифры и не ключевые слова",
    "AUTOMATION_INVALID_PYTHON_IDENTIFIER": "в locator Python function_name, qualified_class_name (имена через точки) и method_name — идентификаторы, не ключевые слова",
    "AUTOMATION_LOCATOR_LANGUAGE": "locator.kind — по language файла: java_class_method для Java; python_module_function или python_class_method для Python",
    "RUNNER_GRADLE_TEST_NAME": "Gradle пишет в отчёт повторы, динамические тесты и строки параметризованного теста не по имени метода — отчёт не сопоставится: замени @RepeatedTest / @TestFactory на @Test; @ParameterizedTest вне группы param_group — тоже на @Test, значения перебери в его теле",
    "RUNNER_LOCATOR": "locator указывает на метод, который есть в тексте этого файла ровно один раз: Java — class_fqn = package файла + имя файла (класс назван как файл и объявлен один раз), method_name без перегрузок; Python — функция верхнего уровня или qualified_class_name и method_name, каждое имя объявлено один раз; или файл не разбирается: исправь синтаксис",
    "AUTOMATION_ORPHAN_SYMBOL": "каждый символ из generated_symbols назван в строке case_symbols или setup: нужный свяжи с кейсом, лишний убери из generated_symbols",
    "AUTOMATION_UNKNOWN_CASE": "case_id строки setup в implementation_relations — только из вида документа (TC-…)",
    "AUTOMATION_UNKNOWN_SETUP": "setup_id строки setup — подготовка того же кейса из вида (SETUP-…)",
    "AUTOMATION_DUPLICATE_RELATION": "одна строка setup на подготовку и символ: повтор убери",
    "AUTOMATION_DUPLICATE_MANUAL_DISPOSITION": "на ручной шаг одна строка manual_dispositions: повтор убери",
    "AUTOMATION_UNKNOWN_MANUAL_STEP": "case_id и step_id строки manual_dispositions — из вида документа, и шаг принадлежит этому кейсу",
    "AUTOMATION_MANUAL_DISPOSITION_READY": "в manual_dispositions — только шаги manual_only; шаг, который автоматизируется, свяжи с тестом строкой case_symbols",
    "AUTOMATION_MANUAL_DISPOSITION_BLOCKED": "шаг с блокером в manual_dispositions не пишется: кейс с блокером внеси в artifacts.excluded_cases",
    "AUTOMATION_MISSING_MANUAL_DISPOSITION": "каждому ручному шагу (manual_only) — одна строка manual_dispositions {case_id, step_id}",
    "AUTOMATION_MANUAL_ORDER": "manual_dispositions — в порядке документа: кейсы по порядку, внутри кейса шаги по порядку",
    "AUTOMATION_EXCLUSION_MISSING": "кейс с блокером внеси в artifacts.excluded_cases (в порядке документа)",
    "AUTOMATION_EXCLUSION_WITHOUT_BLOCKER": "в excluded_cases — только кейсы, у которых в каноне есть блокер: у этого кейса блокера нет — убери его из списка (ручные шаги — в manual_dispositions, готовые — в case_symbols)",
    "AUTOMATION_EXCLUSION_ORDER": "excluded_cases — в порядке документа, без повторов",
    "AUTOMATION_EXCLUDED_CASE_TARGET": "у кейса из excluded_cases нет ни строк setup, ни manual_dispositions, даже для готовых шагов: убери их",
    "AUTOMATION_NOTHING_TO_AUTOMATE": "автоматизировать нечего (у каждого кейса блокер): статус BLOCKED, diagnostics не пуст, четыре массива пусты, excluded_cases не нужен",
    "AUTOMATION_BLOCKED_WITHOUT_BLOCKER": "BLOCKED — только когда у кейса есть блокер в каноне; блокера нет — статус GENERATED",
    "AUTOMATION_BLOCKED_CONTENT": "при BLOCKED diagnostics не пуст, а generated_files, generated_symbols, implementation_relations и manual_dispositions — пустые массивы; excluded_cases не пишется",
    "AUTOMATION_GENERATED_DIAGNOSTICS": "diagnostics — только у BLOCKED; при GENERATED массив пуст",
    "RUNNER_COMPATIBILITY": "новый прогон: scan с теми же --module, --docs, --profile и флагом --new-run",
    # --- the choice of cases (v0.11 В1) ---
    "SELECTION_LINE_BROKEN": "строка выбора не читается или изменена по дороге, ничего не записано: попроси человека скопировать строку со страницы приёмки целиком "
                             "и передай её одним аргументом `select --line`; вместо строки можно номера — `--drop`",
    "SELECTION_ADD_NOT_YET": "дополнить набор пока нельзя, ничего не записано: попроси человека убрать на странице отметки «добавить» и скопировать строку заново",
    "SELECTION_DROP_BROKEN": "номера — через запятую, причина после двоеточия, вариант после точки: `--drop \"25:дубль,26,42.2\"`",
    "SELECTION_REASON_UNKNOWN": "спроси у человека, какая из трёх причин: лишний, дубль, неверный — или передай номер без причины",
    "SELECTION_OTHER_RUN": "строка другого прогона, ничего не записано: попроси человека открыть страницу приёмки этого прогона и скопировать строку там",
    "SELECTION_OTHER_SET": "набор не тот, что был на странице, ничего не записано: выполни `report` этого прогона и попроси человека отметить кейсы на свежей странице",
    "SELECTION_UNKNOWN_CASE": "такого номера в наборе нет, ничего не записано: номера — с карточек страницы приёмки",
    "SELECTION_NOTHING_LEFT": "ничего не записано: хотя бы один кейс остаётся",
    "SELECTION_MODE": "выбор кейсов есть только у прогона «Только кейсы», ничего не записано",
    "SELECTION_NOT_CLOSED": "сначала `finish` этого прогона, потом `select`",
    "SELECTION_PROJECT_MOVED": "прогон сделан в другой папке, ничего не записано: выбор меняется только в той папке или в новом прогоне здесь — скажи это человеку",
    "SELECTION_NOT_ACCEPTED": "у прогона нет принятого набора с файлом: выбирать не из чего (см. `status`)",
    "SELECTION_NO_RUN": "в проекте нет закрытого прогона «Только кейсы» с принятым набором, ничего не записано: сначала доведи прогон до конца (`status` покажет незаконченный)",
    "SELECTION_FILE_FOREIGN": "файл выбора записан не пакетом или изменён после записи, ничего не записано: человек удаляет или переименовывает его, потом повтори `select`",
    "CHECK_RUN_STEP": "у прогона проверки и у обычного прогона свои шаги: выполни `next_command` из `status` этого прогона",
    "CHECK_ANSWER_LINKED": "check-answer.txt в папке прогона — ссылка, пакет по ней не пишет: покажи это человеку; после того как он удалит ссылку, повтори команду",
    "CHECK_ANSWER_UNBOUND": "записанный ответ проверки изменён или повреждён, по нему ничего не говорится: новая проверка того же набора — тот же `scan` с --new-run",
    "CHECK_SECOND_NOT_FRESH": "второй взгляд делает только свежий субагент: есть — повтори prepare с --fresh-context yes; нет — finish, замечания пометятся «не перепроверены»",
    "RUN_CHECKED": "проверка закрыта, ничего не записано: новая проверка — простой `scan` того же запроса",
    "SELECTION_FILE_BUSY": "файл выбора занят другой программой (обычно открыт в Excel), запись не доведена до конца: человек закрывает его, потом повтори ту же команду",
    "COMPLEMENT_SOURCE_NOT_ACCEPTED": "дополнить можно только принятый и закрытый набор «Только кейсы»: назови номер такого прогона (причина названа в сообщении) или скажи это человеку",
    "COMPLEMENT_SOURCE_CHANGED": "сначала обычный повтор — `scan` без `--complement` — до принятия, потом «дополни набор» от нового прогона",
    "DEFECT_FILE_TOO_LARGE": "сократите описание дефекта до 32 КБ (шаги, «сейчас», «должно быть»; журналы и дампы не нужны) и повторите scan",
    "DEFECT_FILE_UNREADABLE": "сохраните описание дефекта непустым текстом в UTF-8 и повторите scan",
    "DEFECT_FILE_SECRET": "замените в описании значение, похожее на пароль или токен, на слово вроде <пароль> (само значение в чат не присылайте) и повторите scan",
    "DEFECT_SLOT_UNSAFE": "человек убирает ссылку или папку на месте .pilot-runs/init/defect.md, потом повторите `defect-slot`",
    "DEFECT_NEEDS_TESTS": "тест по дефекту нужен в модуле, где пакет пишет и запускает автотесты: почините сборку (строка execution:build команды ready) или назовите модуль --module",
    "DEFECT_REQUIREMENT_SOURCE": "provenance требования — только строки описания дефекта из списка read; другой документ упоминается в warnings; отдай исправленный ответ единственным повтором",
    "DEFECT_ONE_CASE": "один дефект — одно требование и один кейс: оставь то, что проверяет «должно быть» из описания, и отдай ответ единственным повтором",
    "DEFECT_NOW_EXPECTED": "ожидаемое — это «должно быть» из описания; «сейчас» — только контекст (в warnings), не ожидание; отдай исправленный ответ единственным повтором",
    "TRIAGE_NOT_MODE_B": "разбор падений есть только у прогона «Кейсы и автотесты»: ничего не делай",
    "TRIAGE_RUN_OPEN": "сначала круг починки или `finish` этого прогона, потом `triage`",
    "TRIAGE_NO_RESULT": "разбор — только после `ingest` с отчётами; без результата запуска разбирать нечего",
    "TRIAGE_NOT_PREPARED": "сначала `triage` без --submit, потом модель по файлам из read, потом `triage --submit`",
    "TRIAGE_ANSWER_UNREADABLE": "запиши ответ модели в answer_slot и повтори `triage --submit`",
    "TRIAGE_ANSWER_INVALID": "исправь файл в answer_slot по строкам diagnostics и повтори `triage --submit` один раз",
    "TRIAGE_ANSWER_SPENT": "разбор не принят: скажи человеку, что разбор не получился, отчёт остаётся без него",
    "TRIAGE_INBOX_UNSAFE": "человек убирает ссылку на месте <run>/incoming, потом повтори `triage`",
    "TRIAGE_DRAFTS_UNSAFE": "человек убирает ссылку или закрывает файл на месте <run>/published/defects, потом повтори `triage`",
    "TRIAGE_ANSWER_FORM": "объект той формы, что в роли разбора: без лишних полей, нужные поля на месте, тексты не длиннее указанного",
    "TRIAGE_GROUP_UNKNOWN": "вердикт — только на группу из входа (G1…)",
    "TRIAGE_GROUP_TWICE": "на группу ровно один вердикт",
    "TRIAGE_GROUP_MISSING": "добавь вердикт на каждую группу входа",
    "TRIAGE_PLACE_UNKNOWN": "file — знак в знак из source_files или test_files входа; места не видно — file и line null",
    "TRIAGE_PLACE_SIDE": "виновато приложение — файл из source_files; виноват тест — из test_files",
    "TRIAGE_PLACE_LINE": "номер строки этого файла, какой он на диске; не уверен — file и line null",
    "TRIAGE_REQUIREMENT": "для application — ID из requirements своей группы, нет такого — side unclear; иначе ID из requirements входа или null",
}

# not a row of the table: ``MATERIALIZATION_CONFLICT`` has many causes, and the table is read for any refusal of that code — this text belongs to the held path of ``submit`` only
HELD_PATH_FIX = ("путь файла уже занят в проекте (он есть в описи прогона, `materialize` его не запишет): в ответе назови другой путь и другое имя класса; "
                 "или человек убирает прежние тесты из проекта и делает `scan --new-run` (опись замораживает scan)")

OUTSIDE_PATH_FIX = "путь файла вне корня тестов модуля, `materialize` его не запишет: путь пишется от каталога модуля и начинается с `{root}/`: назови такой путь"
UNWRITABLE_PATH_FIX = ("путь файла `materialize` не запишет: он идёт через ссылку на папку или занят файлом или папкой вне описи прогона: "
                       "в ответе назови другой путь от каталога модуля, под `{root}/`, и другое имя класса")
FOLDER_CASE_PATH_FIX = ("папка этого пути в проекте уже пишется {detail}: на Windows регистр букв в имени папки не различается, `materialize` не запишет её под другим написанием — пиши "
                        "{detail} (путь от каталога модуля, под `{root}/`)")
UNDER_FILE_PATH_FIX = "путь идёт под файлом проекта {detail}: файл не может быть папкой — назови другой путь, не под этим файлом (от каталога модуля, под `{root}/`)"
PATH_FIXES = {"held": HELD_PATH_FIX, "outside": OUTSIDE_PATH_FIX, "unwritable": UNWRITABLE_PATH_FIX, "folder_case": FOLDER_CASE_PATH_FIX, "under_file": UNDER_FILE_PATH_FIX}
# by the kind ``generated_delta.path_refusals`` gives (the part before the colon); ``{root}`` is its ``test_root``, ``{detail}`` the part after it — how the project writes the folder, or the file
# the path runs under.  The two texts of a set of paths of the answer itself, by its kind: ``{first}`` and ``{second}`` are the paths (the folder written first, and the other path).
SELECTOR_FIX = ("в имени файла тестов или метода {selector} стоят символы из | > < ; & $ ` % ^ \" ( ) ! — командная строка прочтёт их как подстановку, запрос запуска их не примет: "
                "назови файл (и метод) буквами, цифрами, _, - и точкой")
COMPONENT_FIXES = {
    "file": "путь {first} — каталог для файла {second}: файл и каталог не могут называться одинаково; смени путь одного из них (под {root}/)",
    "spelling": "папка в пути {second} пишется иначе, чем в пути {first}: на Windows регистр букв в имени папки не различается, `materialize` не запишет два написания одной папки — пиши её одинаково, "
                "как в {first}",
}

_SCHEMA_GENERIC = "приведи значение по пути path к схеме: что именно не так, сказано в message"


def fix_for(code: str | None, cause: str = "") -> str | None:
    """The fix of a refusal code: the one of its ``cause`` when the raise site names it (``OPENSPEC_REASONS``), the table, else the generic one of a ``SCHEMA_*`` code, else None."""
    if not code:
        return None
    if (reason := _reason(code, cause)) and reason[1]:
        return reason[1]
    found = FIXES.get(code)
    if found is None and code.startswith("SCHEMA_"):
        return _SCHEMA_GENERIC
    return found


def delete_field_fix(name: str) -> str:
    """The fix of a field the code puts itself (a digest) that the answer gave with another value."""
    return _DELETE_FIELD.format(name=name)


# What the tester reads when the agent shows him a refusal: one phrase of what happened, one action (q7).  ``fix`` stays the agent's way
# out; the envelope carries this beside it as ``human``.  The one place for these words: no internal words, no commands, no flags.
_NO_AUTOTESTS = "В этой поставке нет автотестов, только тест-кейсы. Скажите агенту начать прогон только для кейсов."
_SELF_REVIEW = ("Ревью кейсов должен делать отдельный проверяющий (свежий субагент или новая сессия). Если его нет и вы согласны на проверку "
                "в той же сессии, скажите агенту «принять ревью в той же сессии» — в отчёте это отметят.")
HUMAN: dict[str, str] = {
    "SETUP_PRECONDITION_UNKNOWN": "Подготовка данных не привязана к предусловию кейса",  # the setup of a case
    "AUTOMATION_MISSING_SETUP_COVERAGE": "Автотест пропускает подготовку данных из предусловия кейса",
    "AUTOMATION_SETUP_ASSERTED": "Автотест проверяет подготовку данных, а не поведение",
    "SCOPE_PENDING": "Часть требований нечем проверить снаружи: у них нет видимого результата. Скажите агенту: исключить их из кейсов (и почему) или продолжать как есть.",
    "SKILLSRC_NOT_IN_INVENTORY": "Файл настроек проекта .skillsrc не войдёт в прогон. Поправьте его, как сказано ниже, и скажите агенту повторить команду.",
    "CASES_CSV_NOT_IN_INVENTORY": "Файл с кейсами лежит там, куда пакет не заглядывает. Переложите его в другую папку проекта и скажите агенту новый путь.",
    "SCAN_RUN_IN_PROGRESS": "Для этих документов уже есть незаконченный прогон, новый не начат. Скажите агенту продолжить прежний — или начать новый, если прежний не нужен.",
    "FINISH_FACT_UNDETERMINED": "Прогон нельзя закрыть сейчас: не все его шаги закончены. Скажите агенту продолжить прогон — следующий шаг ему назовёт пакет.",
    "INGEST_REPORT_MISSING": "Отчёта о запуске тестов не нашлось. Запустите команду сборки, которую напечатал пакет, и скажите агенту, когда она закончится. Если тест завис и вы остановили команду, так и скажите: тесты останутся в проекте.",
    "MODE_B_NOT_IN_PACKAGE": _NO_AUTOTESTS,
    "PROFILE_NOT_IN_PACKAGE": _NO_AUTOTESTS,
    "SCOPE_DECISION_CONFLICT": "Решение о границах в этом прогоне уже не меняется, прогон идёт. Нужно другое — скажите, начнём новый.",
    "RUN_LEFT": "Этот прогон уже закрыт. Скажите агенту начать заново: та же просьба заведёт новый прогон.",
    "STEP_OVER_WINDOW": "Ревью не вместится в окно модели: вход шага слишком велик. Скажите агенту закрыть этот прогон и начать заново с меньшим числом требований — по разделам документа.",
    "FRESH_CONTEXT_REQUIRED": _SELF_REVIEW,
    "INDEPENDENCE_UNVERIFIED": _SELF_REVIEW,
    "ANSWER_JSON_INVALID": "Ответ модели не читается как JSON: он целый, но в записи ошибка (лишний текст, пропущенная запятая или непарная кавычка). "
                           "Делать ничего не нужно: агент попросит модель отдать ответ заново одним JSON без текста вокруг.",
    "MODEL_OUTPUT_TRUNCATED": "Ответ модели оборвался на середине. Делать ничего не нужно: агент повторит его один раз; если и повтор оборвётся, прогон придётся начать заново тем же запросом.",
    "STEP_OVER_BUDGET": "Вход этого шага больше бюджета модели, но шаг идёт дальше. Делать ничего не нужно; в следующий раз ведите меньше требований за прогон — документ по разделам.",
    "RUNNER_REQUEST": "Запуск тестов не собрался: чаще всего файл обёртки сборки (mvnw или gradlew) не исполняемый. Выдайте ему право на выполнение сами "
                      "(chmod +x в папке модуля, пакет права не меняет) и скажите агенту начать новый прогон.",
    "PROJECT_NOT_FOUND": "Папки проекта по этому пути нет. Проверьте путь к проекту и скажите агенту правильный.",
    "STEP_OUTPUT_LARGE": "Ответ модели получился очень большим — это только замер. Делать ничего не нужно, прогон идёт дальше.",
    "RUN_FORMAT_OLD": "Этот прогон сделан другой версией пакета, эта его не открывает. Откройте его той версией или скажите агенту начать новый прогон.",
    "SELECTION_LINE_BROKEN": "Строка изменилась по дороге. Скопируйте её со страницы приёмки целиком.",
    "SELECTION_ADD_NOT_YET": "Дополнить набор пока нельзя. Уберите на странице отметки «добавить» и скопируйте строку заново.",
    "SELECTION_REASON_UNKNOWN": "Причина — одно из трёх слов: лишний, дубль или неверный. Можно и без причины.",
    "SELECTION_OTHER_RUN": "Это строка другого прогона. Откройте страницу приёмки этого прогона и скопируйте строку там.",
    "SELECTION_OTHER_SET": "Набор изменился после того, как открыта страница. Откройте свежую и отметьте кейсы заново.",
    "SELECTION_UNKNOWN_CASE": "Такого номера в наборе нет. Назовите номера с карточек страницы приёмки.",
    "SELECTION_NOTHING_LEFT": "Снять все кейсы нельзя: грузить будет нечего.",
    "SELECTION_MODE": "Выбор кейсов пока только для «Только кейсы».",
    "SELECTION_NOT_CLOSED": "Прогон ещё не закрыт. Скажите агенту довести его до конца, потом выбирайте кейсы.",
    "SELECTION_PROJECT_MOVED": "Проект перенесён, а прогон сделан в другой папке. Выбор кейсов меняется только там или в новом прогоне.",
    "SELECTION_NOT_ACCEPTED": "В этом прогоне нет принятого набора кейсов — выбирать не из чего.",
    "SELECTION_NO_RUN": "В проекте нет законченного набора «Только кейсы», выбирать не из чего. Доведите прогон до конца, потом выбирайте кейсы. (SELECTION_NO_RUN)",
    "SELECTION_FILE_FOREIGN": "Файл с выбором изменён не пакетом, и я его не заменяю. Удалите или переименуйте его и повторите.",
    "SELECTION_FILE_BUSY": "Файл с выбором занят другой программой (например, открыт в Excel). Закройте его и повторите.",
    "COMPLEMENT_SOURCE_NOT_ACCEPTED": "Дополнить можно только принятый набор «Только кейсы».",
    "COMPLEMENT_SOURCE_CHANGED": "Документ или код изменились после того прогона. Сначала обычный повтор, потом «дополни набор».",
    "REVIEWER_EVIDENCE_CHANGED": "Пока ревьюер работал, изменили файл проекта, который он прочитал. Верните файл как был — тот же ответ примут; или скажите агенту убрать этот файл из списка прочитанного и подать ответ снова.",
    "RUN_WRITE_FAILED": "Файл не записался: диск полон, запись запрещена или файл открыт в другой программе (например, отчёт в Word или Excel). Освободите место или закройте файл и скажите агенту повторить.",
    "ATTEMPT_TERMINAL": "Этот прогон уже закрыт, итог в отчёте. Делать ничего не нужно.",
    "CHECK_RUN_STEP": "Этот шаг не из этого прогона. Делать ничего не нужно: агент возьмёт следующий шаг из статуса.",
    "CHECK_ANSWER_LINKED": "Файл ответа проверки в папке прогона подменён ссылкой. Удалите ссылку и повторите — пакет запишет ответ заново.",
    "CHECK_ANSWER_UNBOUND": "Записанный ответ проверки изменён после записи, верить ему нельзя. Нужна новая проверка — скажите агенту проверить ещё раз.",
    "CHECK_SECOND_NOT_FRESH": "Перепроверить замечания может только свежий помощник агента. Делать ничего не нужно: без него агент закроет проверку, а замечания пометит как не перепроверенные.",
    "RUN_CHECKED": "Эта проверка уже готова. Нужна новая — скажите агенту проверить ещё раз.",
    "PROJECT_PATH_TOO_LONG": "Путь к проекту слишком длинный для этой настройки Windows. Переложите проект ближе к корню диска (например, C:\\work\\имя) или попросите администратора включить длинные пути.",
    "CONTEXT_DRIFTED": "Пока шёл прогон, изменили файл проекта. Верните его — прогон продолжится с того же места. Если изменение нужно, скажите агенту начать новый прогон.",
    "ANSWER_UNCHANGED": "Этот же файл пакет уже отклонил. Повтор не потрачен, делать ничего не нужно: агент исправит ответ и подаст снова.",
}


RETRY_SPENT = "повтор стадии исчерпан: это уже второй отклонённый ответ, третьего вызова модели нет; "  # the start of a fix once the one retry is spent
SPENT_HUMAN = ("Повтор уже был, а ответ модели всё равно не прошёл проверку: этот прогон дальше не пойдёт. "
               "Скажите агенту закрыть его и начать заново тем же запросом.")
# the second refused answer of the repair of the autotests: the run is not lost, ``finish`` closes it by the result it has
REPAIR_SPENT = RETRY_SPENT + "починка не принята: закрой прогон командой finish — он закроет попытку по результату первого запуска"
REPAIR_SPENT_HUMAN = "Починить автотесты не вышло: ответ модели дважды не прошёл проверку. Остаётся результат первого запуска тестов, агент закроет по нему прогон. Новый прогон не нужен."
CHECKS_MOST = 5  # refused checks of one step under ``submit --follow`` before the person is asked: they spend no retry, so nothing else ends them
CHECKS_HUMAN = ("Модель уже несколько раз подряд ответила с ошибкой, и пакет ответ не принял. Записанное цело. "
                "Скажите агенту, попробовать ещё раз или остановиться: другая модель может справиться лучше.")
ABORT_LEAD = "закрой стадию без ответа одной командой: "  # the start of the fix after the retry of a stage of ``spent_abort`` is spent, after ``RETRY_SPENT``
SPENT_ABORT_HUMAN = ("Повтор уже был, а ответ модели всё равно не прошёл проверку: эту стадию придётся закрыть без ответа. "
                     "Скажите агенту выполнить названную команду: прогон на этом не обрывается, дальше его шаги назовёт status.")


def spent_abandon(stage: str) -> str | None:
    """The cause that leaves the run when the retry of ``stage`` is spent: before the review of the cases the run is left, the automation is abandoned; None — no command is promised."""
    family = stage.split(":", 1)[0]
    if spent_abort(stage) or stage.endswith(":repair"):  # a session of the review and the rework end by ``submit --abort``, not by ``finish``; a repair that was not accepted leaves the run as the first result closes it
        return None
    return "STAGE_RETRY_EXHAUSTED" if family in ("tc-to-autotest", "autotest-reviewer") else "LEFT_BEFORE_REVIEW" if family in ("context-marker", "tc-generator", "plan") else None


def spent_abort(stage: str) -> str | None:
    """The reason of ``submit --abort`` that ends ``stage`` once its retry is spent (the review and the rework end without an answer, the run goes on); None — the stage has no abort."""
    family, _, name = stage.partition(":")
    return "REVIEW_UNUSABLE" if family == "tc-reviewer" else "REWORK_UNUSABLE" if family == "tc-generator" and name.startswith("rework-") else None


CLOSE_RUN_FIX = ("закрой прогон: `python -m tools.run_pipeline finish --project <проект> --run <id прогона> --abandon LEFT_BEFORE_REVIEW`, "
                 "затем тот же `scan` (простой scan начнёт новый прогон)")  # after a refused plan: the one command the run can be left by
_ONE_CHANGE = ("один прогон — одно изменение OpenSpec: спроси человека, какое проверять; назови в --docs папку одного openspec/changes/<имя>/ и spec.md его областей "
               "(остальные живые изменения и неназванный архив код в модель не отдаёт); остальные — отдельными прогонами; повтори scan, --new-run не нужен")
_WRITTEN_WRONG = ("В файле изменения или спецификации требование записано неверно: повтор, лишний или пропущенный раздел. "
                  "Агент назовёт файл и строку; попросите автора поправить и скажите агенту, когда готово.")
_TWO_CHANGES = "В проверку попали сразу два изменения OpenSpec, а за один прогон берётся одно. Скажите агенту, какое из них проверять; остальные — отдельными прогонами."
# OPENSPEC_SOURCE_CONFLICT has many causes (q8): by the ``cause`` of the refusal — a key its raise site names, never the words of the message (v0.9, B4) — the fix
# of the cause (None: the raise site has its own) and the tester's phrase (None: the agent closes it alone)
OPENSPEC_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("source-digest", "файл изменился после scan: повтори scan --new-run", None),
    ("unpaired-rename", "в дельте RENAMED каждое переименование — две строки подряд: FROM: со старым заголовком и TO: с новым; исправляет автор изменения: "
                        "назови человеку файл из сообщения, после правки повтори scan", _WRITTEN_WRONG),
    ("misplaced-requirement", "в spec.md области требование названо дважды или лежит вне раздела `## Requirements`; исправляет автор спецификации: "
                                           "назови человеку файл и строку из сообщения, после правки повтори scan", _WRITTEN_WRONG),
    ("no-delta-operation", "в дельте требование лежит вне разделов `## ADDED Requirements`, `## MODIFIED Requirements`, `## REMOVED Requirements`; исправляет автор "
                                           "изменения: назови человеку файл и строку из сообщения, после правки повтори scan", _WRITTEN_WRONG),
    ("unread-headings", "в дельте нет ни одного «### Requirement: <имя>»: заголовки названы в сообщении; правит автор изменения: назови человеку файл и строки, после правки повтори scan", _WRITTEN_WRONG),
    ("odd-section", "раздел дельты записан не по форме, поэтому удаление читалось бы как изменение: нужна отдельная строка `## ADDED Requirements` (MODIFIED, REMOVED, RENAMED) — два знака #, пробел, "
                    "без двоеточия; исправляет автор изменения: назови человеку файл и строку из сообщения, после правки повтори scan", _WRITTEN_WRONG),
    ("removed-unread", "в разделе REMOVED не прочитано имя требования, и на удалённое писались бы кейсы: каждое удалённое — строка `### Requirement: <имя из spec.md>`; если удалять нечего, раздел убирают; "
                       "исправляет автор изменения: назови человеку файл и строку из сообщения, после правки повтори scan",
     "Изменение что-то удаляет, но название требования записано не по форме, и пакет писал бы кейсы на удалённое. Попросите автора изменения записать его строкой "
     "«### Requirement: название» и скажите агенту, когда готово."),
    ("swallowed", "требование попало внутрь блока кода: выше него блок (```) не закрыт; исправляет автор файла — закрывает блок: назови человеку файл и строку из сообщения, после правки повтори scan",
     "В файле требований не закрыт блок кода, и требования ниже него пакет не видит. Агент назовёт файл и строку; попросите автора закрыть блок и скажите агенту, когда готово."),
    ("partial-change", None, "Названа только часть изменения, остальные его требования в кейсы не попали бы. Скажите агенту взять папку изменения целиком."),
    ("modified-renamed", "изменение переименовало требование, а в MODIFIED осталось прежнее имя: автор изменения пишет там новое имя (оба — в сообщении); после правки повтори scan",
     "Изменение переименовало требование и правит его под прежним именем. Попросите автора изменения указать в разделе MODIFIED новое имя и скажите агенту, когда готово."),
    ("delta-section", "дельту называют целиком: --docs openspec/changes/<имя> или её spec.md без #Раздел; разделом (путь#Раздел) называют только spec.md области", None),
    ("several-changes", _ONE_CHANGE, _TWO_CHANGES),
    ("archive-without-cases", "добавьте --cases <CSV кейсов этого изменения>, остальные --docs оставьте, или уберите архив из --docs",
     "Вы назвали архивное изменение, а файла с кейсами не дали: по архиву пакет обновляет готовые кейсы. Дайте файл с кейсами (CSV) и повторите."),
    ("several-changes-without-docs", None, _TWO_CHANGES),
    ("no-delta", "в изменении нет требований, которые читает пакет: в openspec/changes/<имя>/specs/<область>/spec.md под `## ADDED Requirements` (MODIFIED, REMOVED) нужны разделы "
                 "`### Requirement: <имя>` с текстом и `#### Scenario: <имя>`; по proposal, design, tasks и прозе кейсы не пишутся; дописывает автор изменения, после правки повтори scan; "
                 "не бери требования из proposal сам",
     "В этом изменении ещё нет требований в нужном виде. Их пишут в папке specs изменения разделами «### Requirement: название» со сценарием "
     "«#### Scenario: название». Попросите автора изменения дописать их, потом скажите агенту повторить."),
    ("only-removes", "изменение только удаляет требования, новых кейсов по нему нет: покажи человеку их имена из сообщения; обновить готовые кейсы — после переноса изменения в архив: --cases <CSV>",
     "Изменение только удаляет требования, новых кейсов по нему не нужно. Старые кейсы на эти требования уберите или пометьте устаревшими: какие требования удалены, назовёт агент."),
    ("archived", "спроси человека, что нужно: кейсы по нынешней спецификации — --docs openspec/specs/<область>; обновить готовые кейсы под это изменение — --cases <CSV> --docs openspec/specs "
                 "--docs <папка архива из сообщения>",
     "Это изменение уже в архиве, его требования вписаны в спецификацию. Скажите агенту, что вам нужно: кейсы по нынешней спецификации или обновить готовые кейсы — тогда дайте их файл CSV."),
    ("rename-mismatch", "в spec.md области должно быть только одно из двух имён переименования, старое или новое (в сообщении оба): назови человеку, что нашёл "
                                       "(нет ни одного или есть оба); после правки автором повтори scan",
     "Переименование в изменении не сходится со спецификацией: в ней должно быть только старое имя или только новое. Сверьте имена с автором изменения и скажите агенту, когда исправят."),
    ("added-differs", "требование уже есть в spec.md с другим текстом, изменение и спецификация расходятся: покажи человеку оба текста (оба места — в сообщении: дельта и spec.md), "
                               "спроси автора изменения, какой верный; прогон не продолжай, после правки повтори scan",
     "Требование из раздела ADDED уже есть в спецификации, но с другим текстом: изменение и спецификация расходятся. Спросите автора, какой текст верный, и скажите агенту, когда исправят."),
    ("modified-unmarked", "в spec.md области нет ни одного раздела `### Requirement:` — база написана прозой, MODIFIED сверять не с чем: скажи человеку — владелец базы "
                                        "размечает требования разделами `### Requirement:`, или автор изменения оформляет дельту как ADDED; после правки повтори scan",
     "В базе области, которую правит изменение, нет размеченных требований — сверять MODIFIED не с чем. Попросите владельца базы разметить разделы «### Requirement:» "
     "или автора изменения оформить дельту как ADDED и скажите агенту, когда готово."),
    ("baseline-unread", "спецификация области изменения не прочитана (путь в сообщении): проверьте, что файл есть в проекте и не исключён (.skillsrc paths.exclude, правило секретов); автора изменения "
                        "не спрашивайте, пока он не прочитан; после правки повтори scan",
     "Спецификацию области изменения пакет не прочитал, поэтому сверить изменение не с чем. Проверьте, что файл из сообщения есть в проекте и пакет его не исключает, и скажите агенту повторить."),
    ("modified-missing", "MODIFIED или REMOVED называет требование, которого нет в spec.md области: сверь имя с `### Requirement:` там (файл:строка и ближайшие имена — в сообщении), "
                                        "спроси автора изменения; после правки повтори scan",
     "Изменение правит требование, которого нет в спецификации: имя не совпало. Сверьте имя с автором изменения и скажите агенту, когда исправят."),
    ("repeated-requirement", "одно требование названо в дельте дважды: автор изменения убирает повтор (файл:строка из сообщения); после правки повтори scan", _WRITTEN_WRONG),
    ("duplicate-scenario", "у требования два сценария с одним названием: автор переименовывает один из них (файл из сообщения); после правки повтори scan", _WRITTEN_WRONG),
    ("gone-names", None,
     "Требования изменения не найдены в названных файлах спецификации, судить по ним нечего. Проверьте, то ли изменение выбрано, и скажите агенту, где эти требования лежат сейчас."),
)


# ZEPHYR_CSV_ROWS of a CSV with no case at all (only the header): no cell to fill — the export is empty or not the one (short wave of v0.8, C6)
CSV_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("extra-cell", "в названных строках CSV ячеек больше, чем колонок: попроси человека проверить кавычки (текст с «,» или «;» внутри берётся в кавычки), исправить строки и повтори команду",
     "В строке CSV значений больше, чем колонок, и колонки сдвинулись. Проверьте кавычки в названных строках: текст с запятой или «;» внутри берётся в кавычки. Исправьте и скажите агенту."),
    ("no-cases", "в CSV нет ни одной строки кейса — это пустая или не та выгрузка, ячейки этого файла править нечего: попроси человека выгрузить кейсы из Zephyr заново и повтори scan --cases с новым файлом",
     "В файле кейсов нет ни одного кейса — в нём только заголовки колонок. Выгрузите кейсы из Zephyr заново (проверьте папку и фильтр выгрузки) и скажите агенту, когда файл будет готов."),
    ("repeated-key", "у каждого кейса свой Key: попроси человека исправить Key в названных строках CSV и повтори команду",
     "У двух кейсов в файле один и тот же Key. У каждого кейса свой Key: исправьте Key в названных строках CSV и скажите агенту, когда файл будет готов."),
)


# TASK_DOC_OUTSIDE_CONTEXT of a document the inventory leaves out by the name or the place of its file: the fix names the word or the folder at the raise site
# (``named_docs.task_doc_fix``), the phrase of the tester is one for the four causes; the other causes keep the old fix and no phrase of their own
_DOC_NAME_HUMAN = ("Документ не пойдёт модели: слово в имени его файла или папки похоже на секрет. Переименуйте документ без слов вроде token, password, secret "
                   "(или перенесите его из такой папки) и скажите агенту.")
_DOC_EXTENSION_HUMAN = ("Документ не пойдёт модели: имя или расширение его файла такое же, как у файла с ключами или настройками. "
                        "Сохраните документ с расширением .md или .txt и скажите агенту.")
TASK_DOC_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("secret-filename", None, _DOC_NAME_HUMAN), ("secret-directory", None, _DOC_NAME_HUMAN),
    ("dotenv-name", None, _DOC_EXTENSION_HUMAN), ("private-extension", None, _DOC_EXTENSION_HUMAN))

# STEP_OVER_BUDGET by the role of the step (C5): the input of a review and of the autotest steps grows with the requirements of a run — fewer of them, and how many comes from the
# budget of the project (``{cap}``, put in by ``step_size.over_budget_human``); the input of the marker and of the generator grows with the code — a narrower context
_OVER_BUDGET_HEAD = "Вход этого шага больше бюджета модели, но шаг идёт дальше. Делать ничего не нужно; "
_OVER_BUDGET_FEWER = _OVER_BUDGET_HEAD + "в следующий раз ведите меньше требований за прогон — не больше {cap}: документ по разделам."
_OVER_BUDGET_NARROWER = _OVER_BUDGET_HEAD + "в следующий раз сузьте контекст: назовите путь одного модуля или оставьте меньше файлов шага."
OVER_BUDGET_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("context-marker", None, _OVER_BUDGET_NARROWER), ("tc-generator", None, _OVER_BUDGET_NARROWER),
    ("tc-reviewer", None, _OVER_BUDGET_FEWER), ("tc-to-autotest", None, _OVER_BUDGET_FEWER), ("autotest-reviewer", None, _OVER_BUDGET_FEWER),
    ("check", None, _OVER_BUDGET_HEAD + "в следующий раз проверяйте по частям: один раздел документа за раз."),
)

# STEP_OVER_WINDOW of a review (C5): the stage is left without an answer by the command the fix names — the review of the cases by ``submit --abort`` and ``finish``, the review of the
# autotests by ``finish --abandon`` (each run by a test as written); a new request names fewer requirements
WINDOW_ABORT, WINDOW_ABANDON = "REVIEW_CONTEXT_LIMIT", "STAGE_RETRY_EXHAUSTED"  # the ways out the fix below names: the abort of the review of the cases, the abandon of the autotest chain (each run by the commands as written)
WINDOW_CLOSED_WHY = "ревью не поместилось в окно модели; новый запрос — с меньшим числом требований: документ по разделам (`--docs путь#раздел`)"  # the closing after this stop (no ``next_run``: the same request stops at the same place)
_WINDOW_NEW_RUN = "новый запрос — с меньшим числом требований: документ по разделам (`--docs путь#раздел`); окно настроено неверно — изменить `limits.step_window_bytes` — только для нового прогона"
_WINDOW_HUMAN = "Ревью не вместится в окно модели: вход шага слишком велик. Скажите агенту закрыть этот прогон и начать заново с меньшим числом требований — по разделам документа. "
WINDOW_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("tc-reviewer", "ревью этого набора не вести: закрой стадию без ответа `python -m tools.api submit --run-root <run> --stage tc-reviewer:canonical --abort REVIEW_CONTEXT_LIMIT`, "
                    "затем прогон `python -m tools.run_pipeline finish --project <проект> --run <id прогона>`; " + _WINDOW_NEW_RUN,
     _WINDOW_HUMAN + "Кейсы, написанные в этом прогоне, без ревью не выйдут."),
    ("autotest-reviewer", "ревью автотестов этого набора не вести: закрой прогон `python -m tools.run_pipeline finish --project <проект> --run <id прогона> --abandon STAGE_RETRY_EXHAUSTED`; " + _WINDOW_NEW_RUN,
     _WINDOW_HUMAN + "Автотесты этого прогона без ревью не выйдут."),
    ("check", None, "Документ и кейсы вместе не помещаются в окно модели: она может прочесть не всё, и замечания будут неполными. Можно начать заново по частям — "
                    "назовите агенту один раздел документа."),
)

# the closing gate of ``materialize`` has closed the run: nothing put back reopens it
DRIFT_CLOSED_HUMAN = "Файлы проекта изменились после начала прогона, прогон закрыт. Начните новый."
DRIFT_UPDATED_HUMAN = "Пакет обновился после начала прогона, и правила стали строже: прогон закрыт. Начните новый, ваши файлы ни при чём."  # nobody changed a file
COMPLEMENT_UPDATED_HUMAN = ("Пакет обновился после того прогона, его набор уже не дополнить. Сделайте обычный повтор: дополнять можно будет его набор. "
                            "Что перенесётся из прежнего и что грузить в Zephyr, скажет отчёт повтора.")  # nobody changed a file either
COMPLEMENT_SETTINGS_HUMAN = ("Изменились настройки пакета (.skillsrc), документ и код прежние. Верните файл как был, новый файл шаблона Zephyr уберите и повторите «дополни набор». "
                             "Шаблон подключите после прогона. Не вернуть — обычный повтор, кейсы заново.")
COMPLEMENT_SETTINGS_FIX = ("верните .skillsrc как был: уберите добавленный шаблон Zephyr, а если его файл появился после прогона, то и файл; потом повторите «дополни набор» — ту же команду, "
                           "а шаблон подключите снова после прогона. Не вернуть — обычный повтор, `scan` без `--complement`: кейсы напишутся заново")
# «{run}»: the earlier run the refusal names (``run_pipeline._envelope``)
COMPLEMENT_EXPORT_HUMAN = ("К прогону {run} по вашей выгрузке проверки не дописываются. Требованиям без кейса кейсы уже написаны. Расхождения с кодом, если есть, названы в "
                           "questions-for-analyst.md — кейсы на них добавьте в Zephyr сами или попросите набор заново.")
COMPLEMENT_MOVED_HUMAN = ("Набор прогона {run} написан по прежнему состоянию проекта: с тех пор изменились документ или код. Набор уже в Zephyr — скажите „обнови кейсы из <выгрузка> "
                          "по <документ>“. Ещё нет — обычный прогон, потом „дополни набор“.")
BASELINE_DRIFT_REASONS = (("closed", None, DRIFT_CLOSED_HUMAN), ("updated", None, DRIFT_UPDATED_HUMAN), ("open", None, HUMAN["CONTEXT_DRIFTED"]))
CSV_OF_RUNS_FIX = "скопируйте этот CSV из .pilot-runs в папку проекта, например рядом с документом требований, и повторите команду с новым путём в --cases"
CSV_PLACE_REASONS = (("runs", CSV_OF_RUNS_FIX, "Файл с кейсами лежит в служебной папке прогонов .pilot-runs. Скопируйте его, например рядом с документом, и скажите агенту новый путь."),
                     ("own", f"{CSV_OF_RUNS_FIX}; набор уже в Zephyr — вместо этого файла нужна выгрузка из Zephyr",
                      "Это файл самого Камертона, а не выгрузка из Zephyr. Набор уже в Zephyr — дайте выгрузку из Zephyr. Ещё нет — скопируйте файл рядом с документом и назовите новый путь"))

# the codes with several causes, each with the table of its causes: a refusal of an OpenSpec change, a refused CSV, a document the inventory leaves out, a step over the budget
# (by its role), a review over the window (by its role)
# ``.skillsrc`` says documents only and the project has a build (``scan_plan._outdated``): the way out is the new file, not «only cases»
BUILD_REASONS = (("outdated", None, "В настройках проекта записано «только документы»: пакет записал это, пока сборки не было. Скажите агенту обновить настройки или сделать только кейсы."),
                 ("written", None, "В настройках проекта записано «только документы». Если нужны автотесты, скажите агенту заменить эту запись; если нет — сделать только кейсы."))
# a name of --docs that is no file of the project: said as it is, not «the document is outside the project»
NAMED_REASONS = (("missing", None, "Такого файла в проекте нет. Проверьте имя и назовите агенту снова."),
                 ("folder", None, "Названа папка, а нужен файл документа. Назовите агенту файл."))
# a file of the run itself that cannot be read: spoilt, gone or held by another program — no word of the agent mends it, and no other command does
RUN_RECORD_FIX = ("запись прогона не читается (файл в папке прогона повреждён, пропал или занят): повтори команду один раз; если отказ тот же — "
                  "начни новый прогон (`scan --new-run`), этот прогон не правь и не удаляй")
RUN_RECORD_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("run-record", RUN_RECORD_FIX, "Запись этого прогона не читается: файл в папке прогона повреждён, пропал или занят другой программой. "
     "Агент повторит команду; если не поможет, начните прогон заново тем же запросом."),
)
# a source of a reuse that was made in another folder of the project: its files are whole, the package takes none of them
MOVED_SOURCE_REASONS: tuple[tuple[str, str | None, str | None], ...] = (
    ("moved", "прошлый прогон сделан в другой папке проекта: кейсы из него не переносятся, в новый прогон ничего не записано; повтори prepare без --reuse-from и скажи это человеку",
     "Папку проекта переносили, кейсы прежнего прогона не переносятся. Скажите агенту продолжать без них."),
)
REASONS = {"REUSE_SOURCE_INVALID": MOVED_SOURCE_REASONS, "INPUT_INVALID": RUN_RECORD_REASONS, "EXECUTION_COORDINATES": RUN_RECORD_REASONS, "SNAPSHOT_DOCS": NAMED_REASONS, "NO_BUILD_MODULE": BUILD_REASONS, "OPENSPEC_SOURCE_CONFLICT": OPENSPEC_REASONS, "ZEPHYR_CSV_ROWS": CSV_REASONS, "TASK_DOC_OUTSIDE_CONTEXT": TASK_DOC_REASONS, "STEP_OVER_BUDGET": OVER_BUDGET_REASONS,
           "STEP_OVER_WINDOW": WINDOW_REASONS, "BASELINE_DRIFT": BASELINE_DRIFT_REASONS, "CASES_CSV_NOT_IN_INVENTORY": CSV_PLACE_REASONS,
           "COMPLEMENT_SOURCE_CHANGED": (("updated", None, COMPLEMENT_UPDATED_HUMAN), ("settings", COMPLEMENT_SETTINGS_FIX, COMPLEMENT_SETTINGS_HUMAN), ("moved", None, COMPLEMENT_MOVED_HUMAN)),
           "COMPLEMENT_SOURCE_NOT_ACCEPTED": (("export", None, COMPLEMENT_EXPORT_HUMAN),)}


def _reason(code: object, cause: str) -> tuple[str, str | None, str | None] | None:
    """The row of the ``cause`` of a code of ``REASONS``."""
    return next((row for row in REASONS.get(code, ()) if row[0] == cause), None) if isinstance(code, str) else None


CODE_ANSWER_FIX = ("ответ собрал код пакета из файлов OpenSpec, а не модель — повтор ответа модели его не исправит: это дефект пакета; "
                   "покажи человеку это сообщение и сохрани папку прогона для разработчиков пакета")
# the tester's words when the answer that failed the check was built by the code of the package, not by a model: a repeat does not mend it
CODE_ANSWER_HUMAN = ("Требования собрал код пакета, и они не прошли проверку формата — это ошибка пакета, а не модели. "
                     "Покажите это сообщение разработчикам пакета.")
HUMAN["IMPORT_REQUIREMENTS_INVALID"] = CODE_ANSWER_HUMAN  # the requirements of an import are always the code's (model_records.requirements_answer)
HUMAN["IMPORT_CSV_CHANGED"] = HUMAN["CONTEXT_DRIFTED"]  # the CSV is a file of the project: put back, the run goes on

# The codes that wait for a person or end the run and had only the phrase of their family (В14): one phrase for one cause, the code of the refusal at its end — for who mends the package.
_WORDED = (
    ("В описании дефекта есть похожее на пароль или ключ. Уберите это и скажите агенту повторить.",
     "DEFECT_FILE_SECRET"),
    ("Описание дефекта слишком длинное, больше 32 КБ. Оставьте главное и скажите агенту повторить.",
     "DEFECT_FILE_TOO_LARGE"),
    ("Описание дефекта пустое или не читается как текст. Сохраните его в файл .md или .txt в UTF-8 и назовите агенту.",
     "DEFECT_FILE_UNREADABLE"),
    ("Для этого модуля пакет не напишет автотест, а без него дефект не проверить. Назовите агенту другой модуль.",
     "DEFECT_NEEDS_TESTS"),
    ("Место для описания дефекта в папке .pilot-runs занято ссылкой или папкой. Уберите её и скажите агенту повторить.",
     "DEFECT_SLOT_UNSAFE"),
    ("В папке сборки уже лежит другой файл с таким именем. Переименуйте или удалите его и скажите агенту собрать ещё раз.",
     "ASSEMBLE_CONFLICT"),
    ("Файл прогона не тот, что записал пакет. Ничего не правьте руками: скажите агенту собрать набор этого прогона заново.",
     "ASSEMBLE_CSV_MISMATCH"),
    ("Для сборки нужен документ Markdown в UTF-8 внутри проекта. Назовите агенту такой файл.",
     "ASSEMBLE_DOC"),
    ("Собирать нечего: ни у одного прогона нет файла для Zephyr. Причина названа по каждому — сначала доведите прогон до конца.",
     "ASSEMBLE_NOTHING"),
    ("Часть прогонов сейчас не читается: их занимает другая команда или они повреждены. Подождите и скажите агенту повторить.",
     "ASSEMBLE_RUN ASSEMBLE_RUN_UNREADABLE"),
    ("Не по всем разделам документа есть прогон. Скажите агенту сделать недостающие или собрать только готовые.",
     "ASSEMBLE_SECTIONS_MISSING"),
    ("Файлы самого прогона повреждены или изменены не пакетом. Не правьте их; скажите агенту начать новый прогон.",
     "BASELINE_UNBOUND EVIDENCE_UNVERIFIED JOURNAL_CORRUPT SCOPE_DECISION_INVALID SCOPE_DECISION_MISMATCH SCOPE_MARKER_UNREADABLE SCOPE_PLAN_UNREADABLE CANDIDATE_REVISION"),
    ("Этот прогон начат старой версией пакета и дальше не пойдёт. Скажите агенту начать новый прогон.",
     "STAGE_NO_PLAN"),
    ("Разметка документа по частям не сошлась, и повтор даст то же самое. Скажите агенту начать новый прогон.",
     "CONTEXT_MARKER_MERGE_INVALID CONTEXT_MARKER_PARTS_REGROUPED CONTEXT_MARKER_REQUIREMENTS_CHANGED"),
    ("Ответ ревьюера не сходится с тем, что спрашивал пакет: это ревью не в счёт. Скажите агенту начать новый прогон.",
     "REVIEWER_VERDICT_INVALID REVIEW_CANARY_MISMATCH"),
    ("Ревью этого прогона уже закрыто или не может закончиться. Нужно новое — скажите агенту закрыть прогон и начать новый.",
     "REVIEW_CLOSED REVIEW_UNUSABLE"),
    ("Ревьюер видел задание автора кейсов, такое ревью не в счёт. Скажите агенту провести его в новой сессии.",
     "REVIEW_CODEWORD_NAMED"),
    ("Модель дважды не дала годный ответ на этом шаге. Скажите агенту начать новый прогон.",
     "MODEL_STAGE_RETRY_EXHAUSTED"),
    ("Пакет скопирован не целиком: не хватает его файла. Возьмите поставку заново и замените папку пакета.",
     "PACK_INCOMPLETE"),
    ("Проект перенесён в другую папку, этот прогон здесь не продолжается. Откройте прежнюю папку или скажите агенту начать новый прогон.",
     "PROJECT_MOVED"),
    ("Прогон не закрылся. Агент покажет, что мешает.",
     "FINALIZATION"),
    ("Ошибка внутри пакета. Покажите вывод этой команды разработчикам пакета.",
     "INTERNAL"),
    ("Файл прошлого прогона повреждён или изменён, из него ничего не берётся. Скажите агенту начать новый прогон.",
     "REUSE_SOURCE_INVALID"),
    ("В пути есть знак вроде &, команду с ним не напечатать. Переименуйте папку и запустите заново.",
     "COMMAND_NOT_PRINTABLE"),
    ("В коде проекта не осталось файлов, которые можно взять. Проверьте исключения в .skillsrc.",
     "CONTEXT_ALL_SKIPPED"),
    ("Документ с требованиями попал в исключения .skillsrc. Уберите его оттуда и скажите агенту повторить.",
     "CONTEXT_EXCLUDE_TASK_DOCUMENT"),
    ("Один из файлов кода слишком большой. Исключите его в .skillsrc и скажите агенту повторить.",
     "CONTEXT_FILE_TOO_LARGE"),
    ("Документы слишком большие для одного прогона. Назовите агенту нужный раздел или одну папку.",
     "CONTEXT_TASK_DOCUMENT_TOO_LARGE NEED_DOCS_LIMIT"),
    ("В настройках проекта .skillsrc ошибка. Поправьте их, как сказано в ответе, и скажите агенту повторить.",
     "CONTEXT_ROOT_INVALID MODULE_ROOT_INVALID SKILLSRC_UNREADABLE"),
    ("В .skillsrc включена настройка, которой пока нет (generator_context: own). Уберите её и скажите агенту повторить.",
     "GENERATOR_CONTEXT_NOT_IMPLEMENTED"),
    ("Документ не читается как текст: это Word, PDF, картинка или не UTF-8. Сохраните его как Markdown в UTF-8 и назовите агенту.",
     "DOCS_ENCODING"),
    ("Не назван документ с требованиями. Назовите его агенту.",
     "DOCS_REQUIRED"),
    ("Это выгрузка тест-кейсов, а не требования. Скажите агенту проверить эти кейсы — или назовите документ с требованиями.",
     "DOCS_ZEPHYR_CSV"),
    ("Документ должен лежать внутри проекта обычным файлом. Положите его в проект и назовите агенту.",
     "SNAPSHOT_DOCS"),
    ("Папки кода нет в модуле или она названа не так. Назовите агенту путь от папки модуля или проекта, без диска.",
     "SOURCE_TARGET_INVALID"),
    ("Один документ назван и целиком, и разделом. Скажите агенту что-то одно.",
     "TASK_DOC_SECTION_CONFLICT"),
    ("Такого раздела в документе нет. Назовите агенту раздел из списка в ответе, а если списка нет — документ целиком.",
     "TASK_DOC_SECTION_MISSING"),
    ("Модуль не выбран или назван неверно. Назовите агенту нужный из списка в ответе.",
     "MODULE_REQUIRED MODULE_UNKNOWN"),
    ("Пакет не нашёл в проекте модуль, с которым умеет работать. Проверьте путь к проекту и наличие файла сборки (pom.xml, build.gradle, pyproject.toml, package.json).",
     "NO_SUPPORTED_MODULE"),
    ("Для автотестов здесь нет подходящего языка или сборки. Скажите агенту сделать только кейсы.",
     "NO_BUILD_MODULE NO_AUTOTEST_LANGUAGE"),
    ("Это прогон «Только кейсы», шагов с автотестами в нём нет. Делать ничего не нужно.",
     "MODEL_STAGE_NOT_IN_PROFILE"),
    ("Исключены все требования — проверять нечего. Скажите агенту оставить хотя бы одно или закрыть прогон.",
     "SCOPE_EMPTY"),
    ("Чтобы исключить требование, нужна причина. Скажите агенту, почему его исключаете.",
     "SCOPE_REASON_REQUIRED"),
    ("Во время чтения проекта файлы менялись. Закройте программы, которые их пишут, и скажите агенту начать заново.",
     "INVENTORY_INVALID"),
    ("На месте папки .pilot-runs или прогона в ней — ссылка или файл. Верните обычную папку и скажите агенту повторить.",
     "RUN_ROOT_UNSAFE"),
    ("Папка в прогоне подменена ссылкой. Уберите ссылку и скажите агенту повторить.",
     "STAGE_INBOX_UNSAFE TRIAGE_INBOX_UNSAFE"),
    ("Папка результата прогона недоступна или подменена ссылкой. Проверьте права и уберите ссылку, потом скажите агенту повторить.",
     "OUTPUT_DIRECTORY_ERROR OUTPUT_DIR_OUTSIDE_RUN"),
    ("Этот диск не даёт записать результат. Перенесите проект на локальный диск с NTFS и начните заново.",
     "HARDLINK_UNAVAILABLE"),
    ("Страница результата не собралась. Покажите вывод этой команды разработчикам пакета.",
     "PARTIAL_HEADER_NOT_PLACED STATUS_HEADER_NOT_PLACED"),
    ("В файле с кейсами есть похожее на пароль или ключ. Уберите это из выгрузки и назовите файл агенту снова.",
     "IMPORT_CSV_SECRET"),
    ("Это выгрузка старого формата. Выгрузите кейсы из Zephyr заново и назовите агенту новый файл.",
     "IMPORT_CSV_V4"),
    ("Файл не похож на выгрузку тест-кейсов из Zephyr Scale. Выгрузите кейсы в CSV заново и назовите агенту.",
     "ZEPHYR_CSV_COLUMNS ZEPHYR_CSV_DELIMITER ZEPHYR_CSV_NOT_CSV"),
    ("Файл с кейсами не в UTF-8. Сохраните его как CSV UTF-8 и назовите агенту.",
     "ZEPHYR_CSV_ENCODING"),
    ("Такого формата файла для Zephyr пакет не знает или с ним это не работает. Скажите агенту оставить формат по умолчанию.",
     "ZEPHYR_CSV_PROFILE NAME_TEMPLATE_PROFILE"),
    ("Этот файл кейсов не из названного прогона. Назовите агенту прогон, который его сделал.",
     "ZEPHYR_EXPORT_CASES ZEPHYR_EXPORT_RUN_MISMATCH"),
    ("Рядом лежит файл для загрузки, записанный не пакетом или изменённый вами. Переименуйте или удалите его и скажите агенту повторить.",
     "ZEPHYR_EXPORT_CONFLICT"),
    ("Файла шаблона Zephyr по этому пути нет или он вне проекта. Положите его в проект и поправьте путь в .skillsrc.",
     "ZEPHYR_TEMPLATE_MISSING ZEPHYR_TEMPLATE_OUTSIDE"),
    ("Шаблон Zephyr не читается: причина названа в ответе. Выгрузите из Zephyr пустой кейс с заполненными обязательными полями в CSV UTF-8 заново.",
     "ZEPHYR_TEMPLATE_COLUMNS ZEPHYR_TEMPLATE_EMPTY ZEPHYR_TEMPLATE_ENCODING ZEPHYR_TEMPLATE_NOT_CSV ZEPHYR_TEMPLATE_TOO_LARGE"),
    ("Тесты здесь запустить нечем: причина названа в ответе. Установите или поправьте названное и скажите агенту повторить.",
     "EXECUTION_RUNTIME_UNAVAILABLE NOT_RUNNABLE RUNNER_ADAPTER RUNNER_INPUT"),
    ("Настройки сборки изменились, запуск тестов с ними не сходится. Скажите агенту начать новый прогон.",
     "RUNNER_COMPATIBILITY"),
    ("Отчёт сборки не читается или слишком велик. Запустите команду тестов ещё раз и скажите агенту.",
     "RUNNER_NATIVE_REPORT_INVALID RUNNER_NATIVE_REPORT_LIMIT RUNNER_REPORT_SCHEMA"),
    ("В отчёте сборки есть похожее на пароль или ключ, такой отчёт пакет не берёт. Уберите это из вывода тестов и запустите их заново.",
     "RUNNER_NATIVE_REPORT_SECRET"),
    ("Отчёты в папке не от того запуска, который напечатал пакет. Запустите эту команду целиком и скажите агенту, когда она закончится.",
     "INGEST_CHALLENGE_MISMATCH INGEST_CHALLENGE_MISSING INGEST_REPORT_MISMATCH"),
    ("Ни один тест не запускался, новые тесты остались в проекте. Посмотрите в выводе сборки, почему она остановилась до тестов, поправьте и скажите агенту напечатать новую команду.",
     "INGEST_TESTS_NOT_RUN"),
    ("Отчёты в папке старые: после того запуска меняли файлы, или он был до записи тестов. Запустите команду ещё раз и скажите агенту, когда она закончится.",
     "INGEST_REPORT_STALE"),
    ("Отчёты лежат не там, куда их пишет команда тестов. Запустите команду целиком, как напечатана, и скажите агенту.",
     "INGEST_REPORT_OUTSIDE_MODULE"),
    ("Результат запуска уже записан по другим отчётам и не меняется. Для нового запуска скажите агенту начать новый прогон.",
     "INGEST_REPORT_CHANGED"),
    ("После записи тестов в проект изменились его файлы или окружение сборки. Верните как было. Меняли сами — запустите тесты ещё раз, их записали тесты — запуск не нужен. Потом скажите агенту.",
     "INGEST_REQUEST_CHANGED"),
    ("Файлы тестов изменили после записи в проект. Скажите агенту вернуть их — ваши правки он сохранит рядом.",
     "INGEST_TESTS_CHANGED"),
    ("После запуска тестов правили файлы. Прогон закроют по первому запуску, ваши правки останутся.",
     "REPAIR_FILES_CHANGED"),
    ("Тесты нельзя записать в проект: мешают другие файлы. Агент покажет, какие, — решите, что с ними делать.",
     "MATERIALIZATION_CONFLICT"),
    ("Тесты записались не все, свои файлы пакет убрал и прогон закрыл. Устраните причину (место на диске, права, длинный путь, антивирус) и скажите агенту начать новый прогон.",
     "MATERIALIZATION_INCOMPLETE"),
    ("Модель дважды не смогла разобрать падения: отчёт останется без разбора. Делать ничего не нужно.",
     "TRIAGE_ANSWER_SPENT"),
    ("Черновик дефекта не записался: файл занят или на его месте ссылка. Закройте файл или уберите ссылку и скажите агенту повторить разбор.",
     "TRIAGE_DRAFTS_UNSAFE"),
    ("Разбор падений есть только в режиме «Кейсы и автотесты». Делать ничего не нужно.",
     "TRIAGE_NOT_MODE_B"),
    ("Разбирать пока нечего: у прогона нет результата запуска тестов. Сначала запуск тестов.",
     "TRIAGE_NO_RESULT"),
    ("Файлы проекта изменились после начала прогона. Агент покажет, какие: верните их или скажите начать новый прогон.",
     "BASELINE_DRIFT"),
    ("Файлы изменения OpenSpec противоречат друг другу: причина названа в ответе. Поправьте их и скажите агенту повторить.",
     "OPENSPEC_SOURCE_CONFLICT"),
    ("Этот документ пакет в прогон не возьмёт: причина названа в ответе. Назовите агенту другой файл внутри проекта.",
     "TASK_DOC_OUTSIDE_CONTEXT"),
)
for _words, _codes in _WORDED:
    for _code in _codes.split():
        HUMAN.setdefault(_code, f"{_words} ({_code})")


# SCOPE_PENDING says the reason the run stands on: what the person is told by the reason of the stop (``names.SCOPE_REASONS``) and what the agent asks of them.  The words of a gap are those of the table
# above, the one reason this phrase once named of the five.
SCOPE_PENDING_HUMAN = {
    "gap": HUMAN["SCOPE_PENDING"],
    "tbd": ("Часть требований помечена как неясные: пометка стоит в самом документе (TBD и подобные) или её поставила модель, у каждого пункта сказано, чья. Кейсов по ним пока не будет. Скажите агенту: поправить документ и начать новый прогон, "
            "продолжать как есть (кейсов у этих требований не будет) или оставить требование в кейсах, если метка в его строке — слово продукта."),
    "theme": "Документ не говорит, каким статусом или текстом отвечать. Скажите агенту: дописать это в документ и начать новый прогон или продолжать как есть.",
    "named": "Из названного раздела не взято ни одного требования. Скажите агенту: проверить название раздела в документе или продолжать как есть.",
    "again": "В прошлый раз вы исключили часть требований. Скажите агенту: исключить их снова или взять в кейсы.",
    "request": "Вы попросили сначала показать разметку. Посмотрите требования, которые показал агент. Скажите агенту: продолжать или исключить часть из них (и почему).",
}


def scope_pending_human(cause: str) -> str | None:
    """The phrase of ``SCOPE_PENDING`` by its *cause* — the codes of the reasons of the stop joined by «,» (``scope_pause.ScopePending``): the phrase of the one reason; of several, the words of
    each (as the stop says them) and one ask; None where the cause names none."""
    from tools.names import SCOPE_REASONS as REASONS  # ``REASONS`` of this module is the table of the causes

    codes = [code for code, _text in REASONS if code in cause.split(",")]
    if len(codes) < 2:
        return SCOPE_PENDING_HUMAN[codes[0]] if codes else None
    said = "; ".join(text for code, text in REASONS if code in codes)
    return f"Прогон остановлен: {said}. Скажите агенту: ответить на вопросы по документу и начать новый прогон, исключить требования (и почему) или продолжать как есть."


def long_path_human(cause: str) -> str | None:
    """The phrase of ``PROJECT_PATH_TOO_LONG`` with its two numbers, from the *cause* ``<length>:<room>``; None without them."""
    length, _, room = cause.partition(":")
    if not (length.isdigit() and room.isdigit()):
        return None
    return (f"Путь к проекту — {length} знаков, а при этой настройке Windows пакету хватает места только до {room}. Переложите проект ближе к корню диска "
            "(например, C:\\work\\имя) или попросите администратора включить длинные пути.")


def human_for(code: object, cause: str = "") -> str | None:
    """The own phrase of a refusal or a warning code (of its ``cause``, when the raise site names it), or None: a refusal envelope then says the one of its
    family (``envelope_human``), a warning carries no ``human``."""
    if (reason := _reason(code, cause)) and reason[2]:
        return reason[2]
    if code == "SCOPE_PENDING" and (words := scope_pending_human(cause)):
        return words
    if code == "PROJECT_PATH_TOO_LONG" and (words := long_path_human(cause)):
        return words
    return HUMAN.get(code) if isinstance(code, str) else None


# The five families of a refusal (v0.9, B4): what the agent does next, whatever the code — the field ``family`` of the envelope beside the code, which stays for
# the report and the tests.  FIX_ANSWER: mend the answer or the file the fix names and give it once more; FOLLOW_NEXT: another step or other flags — take
# ``next``; ASK_HUMAN: show the person and wait for their word or their fix; RETRY_OR_WAIT: the same command once more, then the person; STOP_NEW_RUN: this run
# goes no further.  Every refusal code of the package is named (tests/test_refusal_families.py); the rows of ``diagnostics`` get no family.
FAMILIES = ("FIX_ANSWER", "FOLLOW_NEXT", "ASK_HUMAN", "RETRY_OR_WAIT", "STOP_NEW_RUN")
_FAMILY_CODES = {
    "FIX_ANSWER": """ANSWER_FILE_UNREADABLE ANSWER_UNCHANGED ANSWER_JSON_INVALID MODEL_OUTPUT_TRUNCATED MODEL_STAGE_ARTIFACT_INVALID MODEL_RESPONSE_DIGEST_MISMATCH BATCH_ID_CONFLICT
        BATCH_PARTITION_CONFLICT BATCH_SEMANTIC_CONFLICT BATCH_CAPABILITY_CONFLICT BATCH_UNCOVERED_REQUIREMENT IMPORT_CASE_LINKS IMPORT_HUMAN_FIELD_CHANGED
        IMPORT_TRACE_CHANGED CONTEXT_MARKER_OPENSPEC CONTEXT_MARKER_REQUIREMENT_LABELS CONTEXT_MARKER_REQUIREMENT_OUTSIDE_SECTION SOURCE_REQUIREMENT_ORDER
        PLAN_ANSWER_INVALID SCOPE_ANSWER_INVALID SCOPE_UNKNOWN_REQUIREMENT STAND_URL_NAME ORCHESTRATION_SELECTION REVIEW_BLOCKING_NO_CASE REVIEW_DECISION_INVALID REVIEW_EVIDENCE_INVALID
        REVIEW_SUCCESSOR_DOCUMENT REVIEWER_EVIDENCE_DUPLICATE REVIEWER_EVIDENCE_PATH_UNKNOWN REWORK_ANSWER_FORM REWORK_CASE_IDENTITY REWORK_CASE_SET
        REWORK_FOREIGN_CASE_CHANGED REWORK_INVALID REWORK_REVIEW_FIX REWORK_REVIEW_CASES
        REWORK_REVIEW_CANDIDATE REWORK_FINAL_INVALID TRIAGE_ANSWER_INVALID TRIAGE_ANSWER_UNREADABLE TRIAGE_ANSWER_FORM TRIAGE_GROUP_UNKNOWN TRIAGE_GROUP_TWICE TRIAGE_GROUP_MISSING
        DEFECT_REQUIREMENT_SOURCE DEFECT_ONE_CASE DEFECT_NOW_EXPECTED TRIAGE_PLACE_UNKNOWN TRIAGE_PLACE_SIDE TRIAGE_PLACE_LINE TRIAGE_REQUIREMENT REPAIR_VERDICT_MISSING REPAIR_VERDICT_EXTRA REPAIR_VERDICT_DUPLICATE REPAIR_VERDICT_CASE REPAIR_VERDICT_QUOTE REPAIR_VERDICT_REASON REPAIR_FILE_UNKNOWN REPAIR_FILE_TWICE REPAIR_FILE_TOO_BIG REPAIR_DIFF_TOO_LONG REPAIR_FILE_UNCHANGED REPAIR_FILES_FOR_APPLICATION REPAIR_NO_FILES REPAIR_GUARD REPAIR_INPUT_UNREADABLE REPAIR_REVIEW_MISSING REPAIR_REVIEW_EXTRA REPAIR_REVIEW_DUPLICATE REPAIR_REVIEW_REASON REPAIR_REVIEW_ACCEPT_DISAGREE SETUP_PRECONDITION_UNKNOWN AUTOMATION_MISSING_SETUP_COVERAGE AUTOMATION_ORPHAN_FILE
        AUTOMATION_RELATION_ORDER AUTOMATION_SETUP_ASSERTED AUTOMATION_PLACEHOLDER_LITERAL RUNNER_COMMAND_TOO_LONG RUNNER_COMMAND_NOT_PRINTABLE AUTOTEST_REVIEW_COVERAGE AUTOTEST_REVIEW_FILE_COVERAGE AUTOTEST_REVIEW_LAST V2_1_BREAKING_CHANGE STAGE_REVISION
        AUTOMATION_SOURCE_DOCUMENT AUTOMATION_SOURCE_REVISION AUTOMATION_DUPLICATE_FILE AUTOMATION_DUPLICATE_PATH AUTOMATION_MIXED_LANGUAGE AUTOMATION_PORTABLE_PATH RUNNER_LANGUAGE_FRAMEWORK RUNNER_GRADLE_TEST_NAME AUTOMATION_UNKNOWN_FILE AUTOMATION_DUPLICATE_SYMBOL AUTOMATION_DUPLICATE_LOCATOR AUTOMATION_INVALID_JAVA_IDENTIFIER AUTOMATION_INVALID_PYTHON_IDENTIFIER AUTOMATION_LOCATOR_LANGUAGE RUNNER_LOCATOR AUTOMATION_ORPHAN_SYMBOL AUTOMATION_UNKNOWN_CASE AUTOMATION_UNKNOWN_SETUP AUTOMATION_DUPLICATE_RELATION AUTOMATION_DUPLICATE_MANUAL_DISPOSITION AUTOMATION_UNKNOWN_MANUAL_STEP AUTOMATION_MANUAL_DISPOSITION_READY AUTOMATION_MANUAL_DISPOSITION_BLOCKED AUTOMATION_MISSING_MANUAL_DISPOSITION AUTOMATION_MANUAL_ORDER AUTOMATION_EXCLUSION_MISSING AUTOMATION_EXCLUSION_WITHOUT_BLOCKER AUTOMATION_EXCLUSION_ORDER AUTOMATION_EXCLUDED_CASE_TARGET AUTOMATION_NOTHING_TO_AUTOMATE AUTOMATION_BLOCKED_WITHOUT_BLOCKER AUTOMATION_BLOCKED_CONTENT AUTOMATION_GENERATED_DIAGNOSTICS""",
    "FOLLOW_NEXT": """ATTEMPT_TERMINAL CHECK_RUN_STEP CHECK_SECOND_NOT_FRESH STAGE_UNKNOWN STAGE_WAITS STAGE_CLAIMED SCOPE_DECISION_CONFLICT STAGE_NOT_PREPARED STAGE_NO_ABORT STAGE_NO_ATTEMPT MODEL_REQUEST_INVALID MODEL_REQUEST_DUPLICATE MODEL_REQUEST_OUT_OF_ORDER
        MODEL_STAGE_ANSWERED MODEL_STAGE_NOT_REQUESTED MODEL_INPUTS_MISMATCH MODEL_REUSE_REFUSED MODEL_REUSE_MISMATCH INVALID_ARGUMENT INPUT_INVALID
        API_OUT_OUTSIDE_RUN INPUT_OUTSIDE_PROJECT EXECUTION_COORDINATES MODULE_MISMATCH FINISH_FACT_UNDETERMINED ABANDON_CODE_INVALID ABANDON_NOT_NEEDED
        REVIEW_NOT_OPEN REVIEW_ALREADY_REQUESTED REVIEW_CANDIDATE_NOT_PUBLISHED REVIEW_CONTEXT_LIMIT REVIEW_INPUTS_UNAVAILABLE REVIEW_INVOCATION_REQUIRED
        REVIEW_ATTEMPT_INVALID REVIEW_DIGEST_INVALID REVIEW_STAGE_INVALID REVIEWER_ABORT_REASON_INVALID REVIEWER_PROTOCOL REVIEWER_RESPONSE_MISSING
        REVIEWER_SESSION_CLOSED REVIEWER_SESSION_OPEN_EVIDENCE REWORK_ANSWERED REWORK_NOT_ANSWERED REWORK_NOT_PENDING SCOPE_NO_MARKER SCOPE_PLAN_MISMATCH
        SCAN_INCOMPLETE INVALID_INPUT FILE_UNREADABLE CONTEXT_MARKER_PARTS_INCOMPLETE IMPORT_LINKS_NOT_ANSWERED IMPORT_NOT_CASES_RUN GENERATOR_INPUT_CONFLICT GENERATOR_INPUT_CONTEXT
        STEP_INPUT_UNRESOLVED AUTOMATION_RESPONSE_MISSING AUTOMATION_REVISION_INVALID EXEC_REPLACED EXECUTION_NOT_PREPARED INGEST_WITHOUT_MATERIALIZE
        INGEST_REASON_AFTER_RESULT INGEST_REASON_UNKNOWN INGEST_REASON_WITH_REPORTS MATERIALIZE_RESTORE_NOTHING ZEPHYR_EXPORT_NOT_CLOSED ASSEMBLE_ARGUMENTS
        SELECTION_DROP_BROKEN SELECTION_NOT_CLOSED TRIAGE_NOT_PREPARED TRIAGE_RUN_OPEN""",
    "ASK_HUMAN": """RUN_WRITE_FAILED CHECK_ANSWER_LINKED INDEPENDENCE_UNVERIFIED CONTEXT_DRIFTED BASELINE_DRIFT IMPORT_CSV_CHANGED PROJECT_PATH_TOO_LONG REVIEWER_EVIDENCE_CHANGED FRESH_CONTEXT_REQUIRED REVIEW_CODEWORD_NAMED SCOPE_PENDING SCOPE_EMPTY SCOPE_REASON_REQUIRED SCAN_RUN_IN_PROGRESS
        OPENSPEC_SOURCE_CONFLICT NEED_DOCS_LIMIT SNAPSHOT_DOCS DOCS_ENCODING DOCS_ZEPHYR_CSV TASK_DOC_OUTSIDE_CONTEXT CASES_CSV_NOT_IN_INVENTORY SKILLSRC_NOT_IN_INVENTORY NO_SUPPORTED_MODULE TASK_DOC_SECTION_CONFLICT
        TASK_DOC_SECTION_MISSING CONTEXT_ALL_SKIPPED CONTEXT_EXCLUDE_TASK_DOCUMENT CONTEXT_FILE_TOO_LARGE CONTEXT_ROOT_INVALID CONTEXT_TASK_DOCUMENT_TOO_LARGE
        GENERATOR_CONTEXT_NOT_IMPLEMENTED PROJECT_NOT_FOUND MODULE_UNKNOWN NO_BUILD_MODULE NO_AUTOTEST_LANGUAGE SOURCE_TARGET_INVALID SKILLSRC_UNREADABLE INVENTORY_INVALID DOCS_REQUIRED MODULE_REQUIRED MODULE_ROOT_INVALID
        COMMAND_NOT_PRINTABLE RUN_ROOT_UNSAFE OUTPUT_DIR_OUTSIDE_RUN OUTPUT_DIRECTORY_ERROR HARDLINK_UNAVAILABLE PARTIAL_HEADER_NOT_PLACED
        STATUS_HEADER_NOT_PLACED REUSE_SOURCE_INVALID CANDIDATE_REVISION IMPORT_CSV_SECRET IMPORT_CSV_V4 ZEPHYR_CSV_COLUMNS ZEPHYR_CSV_DELIMITER
        ZEPHYR_CSV_ENCODING ZEPHYR_CSV_NOT_CSV ZEPHYR_CSV_PROFILE NAME_TEMPLATE_PROFILE ZEPHYR_CSV_ROWS ZEPHYR_EXPORT_CASES ZEPHYR_EXPORT_CONFLICT ZEPHYR_EXPORT_RUN_MISMATCH
        ZEPHYR_TEMPLATE_COLUMNS ZEPHYR_TEMPLATE_EMPTY ZEPHYR_TEMPLATE_ENCODING ZEPHYR_TEMPLATE_MISSING ZEPHYR_TEMPLATE_NOT_CSV ZEPHYR_TEMPLATE_OUTSIDE ZEPHYR_TEMPLATE_TOO_LARGE
        ASSEMBLE_CONFLICT ASSEMBLE_CSV_MISMATCH ASSEMBLE_DOC ASSEMBLE_NOTHING ASSEMBLE_RUN ASSEMBLE_RUN_UNREADABLE ASSEMBLE_SECTIONS_MISSING
        SELECTION_LINE_BROKEN SELECTION_ADD_NOT_YET SELECTION_REASON_UNKNOWN SELECTION_OTHER_RUN SELECTION_OTHER_SET SELECTION_UNKNOWN_CASE
        SELECTION_NOTHING_LEFT SELECTION_MODE SELECTION_NOT_ACCEPTED SELECTION_NO_RUN SELECTION_FILE_FOREIGN SELECTION_FILE_BUSY SELECTION_PROJECT_MOVED
        COMPLEMENT_SOURCE_NOT_ACCEPTED COMPLEMENT_SOURCE_CHANGED
        PROFILE_NOT_IN_PACKAGE MODEL_STAGE_NOT_IN_PROFILE EXECUTION_RUNTIME_UNAVAILABLE MATERIALIZATION_CONFLICT NOT_RUNNABLE RUNNER_ADAPTER
        RUNNER_COMPATIBILITY RUNNER_NATIVE_REPORT_INVALID RUNNER_NATIVE_REPORT_LIMIT RUNNER_NATIVE_REPORT_SECRET RUNNER_REPORT_SCHEMA RUNNER_REQUEST
        INGEST_CHALLENGE_MISMATCH INGEST_CHALLENGE_MISSING INGEST_REPORT_MISMATCH INGEST_REPORT_MISSING INGEST_REPORT_OUTSIDE_MODULE INGEST_REPORT_STALE INGEST_TESTS_NOT_RUN
        INGEST_REQUEST_CHANGED INGEST_TESTS_CHANGED REPAIR_FILES_CHANGED TRIAGE_NOT_MODE_B TRIAGE_NO_RESULT TRIAGE_ANSWER_SPENT TRIAGE_INBOX_UNSAFE TRIAGE_DRAFTS_UNSAFE DEFECT_FILE_TOO_LARGE DEFECT_FILE_UNREADABLE DEFECT_FILE_SECRET DEFECT_SLOT_UNSAFE DEFECT_NEEDS_TESTS FINALIZATION RUNNER_INPUT MATERIALIZATION_INCOMPLETE INTERNAL""",
    "RETRY_OR_WAIT": """CONCURRENT_WRITER PUBLICATION_UNKNOWN RECEIPT_FILE_UNBOUND REVIEW_LEDGER_UNBOUND REVIEW_ALREADY_OPEN ORCHESTRATION_INPUT
        ORCHESTRATION_PUBLICATION ORCHESTRATION_RECEIPT ORCHESTRATION_VERIFICATION TARGET_INSTALL_FAILED TARGET_READ_FAILED TEMPORARY_WRITE_FAILED
        EXECUTION_RECEIPT BASELINE_INCOMPLETE MATERIALIZATION_COMMAND_UNBOUND MATERIALIZATION_INTERRUPTED""",
    "STOP_NEW_RUN": """RUN_LEFT CHECK_ANSWER_UNBOUND RUN_CHECKED RUN_FORMAT_OLD JOURNAL_CORRUPT BASELINE_UNBOUND REVIEW_CLOSED REVIEW_UNUSABLE REVIEWER_VERDICT_INVALID
        REVIEW_CANARY_MISMATCH CONTEXT_MARKER_MERGE_INVALID CONTEXT_MARKER_PARTS_REGROUPED CONTEXT_MARKER_REQUIREMENTS_CHANGED PROJECT_MOVED
        STAGE_INBOX_UNSAFE STAGE_NO_PLAN SCOPE_DECISION_INVALID SCOPE_DECISION_MISMATCH SCOPE_MARKER_UNREADABLE SCOPE_PLAN_UNREADABLE
        MODEL_STAGE_RETRY_EXHAUSTED PLAN_REVIEW_TOO_LARGE STEP_OVER_WINDOW IMPORT_REQUIREMENTS_INVALID EVIDENCE_UNVERIFIED INGEST_REPORT_CHANGED
        PACK_INCOMPLETE MODE_B_NOT_IN_PACKAGE""",
}
FAMILY: dict[str, str] = {code: family for family, codes in _FAMILY_CODES.items() for code in codes.split()}


DEAD_ATTEMPT = "попытка не закрывается: "  # the start of the fix of an attempt that cannot be closed (``exec_commands._dead_attempt_fix``)
INGEST_AGAIN_FIX = "повторите ingest; если не помогает — новый scan"  # of a close an ingest did not finish: the ingest once more, then a new run

# The refusals of ``submit`` that refuse no answer of a model stage, though the family of some says «mend the answer»: they spend no retry.
NOT_A_STAGE_ANSWER = frozenset({
    "ANSWER_FILE_UNREADABLE",  # the file of the answer was not read: no answer was judged
    "PLAN_ANSWER_INVALID", "SCOPE_ANSWER_INVALID", "SCOPE_UNKNOWN_REQUIREMENT",  # the stages plan and scope ask no model: the agent names the subject, the human the scope
    "MODEL_STAGE_RETRY_EXHAUSTED",  # a third answer, refused before it is read
    "ANSWER_UNCHANGED",  # the very bytes refused last, refused again: the answer was not mended, no new answer of the model was judged
})


# a refusal of the check of ``submit --follow`` records nothing: the words of the refusals name the retry of a recorded one, and that command would spend it
_OF_THE_RETRY = (("then submit --transport-attempts 2", "then run next"), (" (submit --transport-attempts 2)", ""), (" (--transport-attempts 2)", ""),
                 ("тем же submit с --transport-attempts 2", "командой из next"), ("submit --transport-attempts 2", "next"), ("--transport-attempts 2", "next"),
                 ("единственным повтором стадии", "командой из next"), ("повтори стадию один раз", "повтори стадию командой из next"),
                 ("повтори submit (--dry-run проверяет, ничего не записывая)", "выполни next"), ("повтори --dry-run, затем submit; без прохода — сразу submit", "затем выполни next"),
                 ("повтори `tools.api prepare` / `submit` со стадией `tc-reviewer:canonical`", "выполни next"), ("повтори `tools.api submit --stage tc-reviewer:canonical`", "выполни next"),
                 ("повтори tools.api submit --stage tc-reviewer:canonical", "выполни next"), ("повтори `submit --stage tc-reviewer:canonical`", "выполни next"),
                 ("повтор `submit --stage tc-reviewer:canonical`", "next"), ("повторяет submit", "выполняет next"), ("ответ отдай в submit", "ответ отдай командой из next"),
                 ("повтори `submit`", "выполни next"), ("повтори submit", "выполни next"))
AFTER_A_CHECK = "Повтор не потрачен: исправь ответ в answer_slot и выполни next, а не другую команду."  # before the fix, whatever it said: a retry_prompt ends it and goes to the model as it is


def after_a_check(text: str) -> str:
    """The words of a refusal that recorded nothing, with no command of a retry in them."""
    for old, new in _OF_THE_RETRY:
        text = text.replace(old, new)
    return text


def refused_answer(code: object, fix: object = "") -> bool:
    """Whether a refusal of ``submit`` refused the answer of a model stage, so that it counts for the one retry of the stage (v0.9, strictness, item 6):
    its family says it — FIX_ANSWER, or a fix that already says the retry is spent — never the words of an advice."""
    text = str(fix or "")
    return str(code) not in NOT_A_STAGE_ANSWER and (text.startswith(RETRY_SPENT) or family_of(code, text) == "FIX_ANSWER")


# The stages whose answer a reviewer writes: the words of a refusal of theirs may name a case that holds a control error (``review_canaries``), and the session that
# reads them may have written the cases — so no file of refusals and no ``status`` keeps those words, the code alone.
def reviewer_stage(stage: object) -> bool:
    return str(stage).startswith(("tc-reviewer:", "autotest-reviewer:"))


def family_of(code: object, fix: str = "") -> str:
    """The family of a refusal.  A spent retry (but of the repair of the autotests: ``finish`` is next), an answer the code built and an attempt that cannot be closed end the run whatever the code, and so does a carry
    refused with the way to close the run; the fix of a close an ingest did not finish makes ``FINALIZATION`` a repeat; a code the table does not name is for
    the person."""
    name = str(code)
    if fix.startswith(REPAIR_SPENT):
        return "FOLLOW_NEXT"
    if fix.startswith((RETRY_SPENT, DEAD_ATTEMPT)) or fix in (CODE_ANSWER_FIX, RUN_RECORD_FIX) or (fix, name) == (CLOSE_RUN_FIX, "MODEL_REUSE_MISMATCH"):
        return "STOP_NEW_RUN"
    if fix == INGEST_AGAIN_FIX and name == "FINALIZATION":  # of no other code: one that ends the run keeps its family
        return "RETRY_OR_WAIT"
    return FAMILY.get(name) or ("FIX_ANSWER" if name.startswith(("SEMANTIC_", "SCHEMA_", "CANONICAL_")) else "ASK_HUMAN")


# The tester's phrase of a refusal whose code has none of its own — the one of its family (v0.9, B4) — and the families in the words of the report.  A code keeps
# a phrase of its own where it says what to answer or to do, and a warning keeps its own.
FAMILY_HUMAN = {
    "FIX_ANSWER": "Ответ модели не прошёл проверку. Делать ничего не нужно: агент исправит его по подсказке и подаст ещё раз.",
    "FOLLOW_NEXT": "Агент вызвал не тот шаг. Делать ничего не нужно: пакет назвал ему следующую команду.",
    "ASK_HUMAN": "Здесь решаете вы: агент покажет, что нужно ответить или поправить, и продолжит после вашего слова.",
    "RETRY_OR_WAIT": "Прогон занят или запись не завершилась. Делать ничего не нужно: агент повторит ту же команду, а если не поможет — скажет вам.",
    "STOP_NEW_RUN": "Этот прогон дальше не пойдёт. Скажите агенту закрыть его и начать заново тем же запросом.",
}
FAMILY_NAMES = {"FIX_ANSWER": "исправить ответ", "FOLLOW_NEXT": "следующая команда", "ASK_HUMAN": "решает человек", "RETRY_OR_WAIT": "повторить позже",
                "STOP_NEW_RUN": "начать заново"}


# the family phrase of a wrong call promises a command: where ``next`` holds none it says that the agent looks itself
FOLLOW_UNNAMED_HUMAN = "Агент вызвал не тот шаг. Делать ничего не нужно: он сам посмотрит, что дальше."
# after the outcome and the path of the report (``run_outcome.ask``), where requirements of an accepted «Только кейсы» set have no case: the number, and the word that writes them where it would be taken
LACKING_ASK = " Без кейсов осталось требований: {count}."
COMPLEMENT_ASK = " Скажите «дополни набор» — допишу только их."
# beside it, where another closed run holds the cases of another section of the same document
SECTIONS_ASK = " Есть кейсы и по другим разделам этого документа. Скажите «собери в один файл» — соберу общий CSV."
# «продолжай» where the code cannot choose a run (``tools.open_runs``)
CONTINUE_SEVERAL = "Незаконченных прогонов несколько. Назовите, какой продолжить."
CONTINUE_OFFER = "Незаконченных прогонов нет. Начать новый по тем же документам: {docs}, режим «{mode}»?"
CONTINUE_NOTHING = "Назовите документ с требованиями — начнём новый прогон."
CONTINUE_UNREADABLE = "Не читаются, пропущены прогоны: {ids}."
MODE_WORDS = {"cases": "Только кейсы", "autotests": "Кейсы и автотесты", "check": "Проверка"}
# the one thing of the person after ``materialize``: ``next`` of its answer (``ingest``) is for afterwards
MATERIALIZED_ASK = "Запустите именно эту команду и напишите, когда она отработает: отчёт другой команды пакет не примет."


def named_human(human: str, next_command: object) -> str:
    """*human* of a refusal, without the promise of a command where ``next`` holds none."""
    return FOLLOW_UNNAMED_HUMAN if not next_command and human == FAMILY_HUMAN["FOLLOW_NEXT"] else human


def envelope_human(code: object, fix: str = "", cause: str = "") -> str:
    """The tester's phrase of a refusal envelope: of a spent retry, of an answer the code built, of the code (of its ``cause``), else of its family."""
    if fix.startswith(RETRY_SPENT + ABORT_LEAD):  # the stage ends without an answer, the run goes on
        return SPENT_ABORT_HUMAN
    if fix.startswith(REPAIR_SPENT):  # the result of the first run stands
        return REPAIR_SPENT_HUMAN
    if fix.startswith(RETRY_SPENT):  # a spent retry says the same whatever the code
        return SPENT_HUMAN
    if fix == CODE_ANSWER_FIX:  # no repeat of a model mends it
        return CODE_ANSWER_HUMAN
    return human_for(code, cause) or FAMILY_HUMAN[family_of(code, fix)]


def family_counts(rows: Sequence[Mapping[str, object]]) -> dict[str, dict[str, int]]:
    """``{by_family: {name of the family: refusals}}`` of report.json, of the lines the journal confirms; ``{}`` without a line.  A line says ``family`` only
    where its fix said another one than its code (``family_of``); a spent retry is told by ``spent``."""
    found = [str(row.get("family") or ("STOP_NEW_RUN" if row.get("spent") is True else family_of(row.get("code")))) for row in rows]
    counted = {FAMILY_NAMES[family]: found.count(family) for family in FAMILIES if family in found}
    return {"by_family": counted} if counted else {}


def family_line(summary: Mapping[str, object]) -> list[str]:
    """The line of the refusals by family in the report a person reads; none without a refusal."""
    counted = summary.get("by_family")
    return ["- по семействам: " + ", ".join(f"{name} {count}" for name, count in counted.items())] if isinstance(counted, Mapping) and counted else []


_SECOND_PASS = {
    "REWORK": "ревью вернуло кейсы на доработку: следующий заход — новый scan того же запроса",
    "AUTOMATION_REJECTED": "автоматизация отклонена ревью: следующий заход — новый scan того же запроса",
    "AUTOMATION_BLOCKED": "автоматизация заблокирована: следующий заход — новый scan того же запроса",
    "NOTHING_TO_AUTOMATE": "автоматизировать нечего: все шаги ручные или у кейса блокер; следующий заход — после правки документов новый scan того же запроса",
    "AUTOMATION_NOT_MATERIALIZABLE": "принятую автоматизацию нельзя записать в проект: следующий заход — новый scan того же запроса",
    # finish --abandon
    "STAGE_RETRY_EXHAUSTED": "стадия автоматизации исчерпала единственный повтор: следующий заход — новый scan того же запроса",
    "ASSEMBLY_INVALID": "сборка или публикация ревизии автоматизации не прошла: следующий заход — новый scan того же запроса",
    "REVIEW_UNUSABLE": "ревью кейсов не может закончиться вердиктом: следующий заход — новый scan того же запроса",
}
SECOND_PASS = _SECOND_PASS  # the public name: the first line of the report names the reason from it
