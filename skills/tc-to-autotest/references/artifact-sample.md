# Образец ответа автотестов (r1)

Один JSON-файл. Значения в `<…>` — из вида документа и `read`; id кейсов, шагов, ожиданий и проверок — как в виде, целиком.

```json
{"schema_version":"5.0.0","stage":"tc-to-autotest","warnings":[],"artifacts":{"automation_status":"GENERATED","automation_revision":1,"predecessor_automation_sha256":null,"correction_review_sha256":null,
"source":{"document_id":"<TCDOC-…>","revision":1},
"generated_files":[{"file_id":"FILE-1","path":"<test_root>/<путь класса по FQN>","language":"java","framework":"junit5","content":"<текст класса>"}],
"generated_symbols":[{"file_id":"FILE-1","symbol_id":"SYMBOL-001","locator":{"kind":"java_class_method","class_fqn":"<FQN>","method_name":"<метод>"}},
{"file_id":"FILE-1","symbol_id":"SYMBOL-SETUP-01","locator":{"kind":"java_class_method","class_fqn":"<FQN>","method_name":"<помощник>"}}],
"case_symbols":[{"case_id":"TC-B1-001","file_id":"FILE-1","symbol_id":"SYMBOL-001"}],
"implementation_relations":[{"kind":"setup","case_id":"TC-B1-001","setup_id":"SETUP-B1-001-01","file_id":"FILE-1","symbol_id":"SYMBOL-SETUP-01"}],
"manual_dispositions":[],"diagnostics":[]}}
```

Код ставит сам (не пиши): `source.source_digest`, `source.effective_bundle_receipt_digest`, `content_digest` файлов, операции и проверки кейса по его строке `case_symbols`. В r1 и r2 оба ключа `predecessor_automation_sha256` и `correction_review_sha256` — `null`, как в образце (digest r1 и его ревью код ставит сам; своё значение — отказ). Строка `setup` — по одной на каждый `setup` кейса. Ответ r2 — только изменённое (SKILL.md, п. 5), с `automation_revision: 2`; `manual_dispositions` и `excluded_cases` в нём не пиши — они из r1.
