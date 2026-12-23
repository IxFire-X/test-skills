---
name: test-skills
description: Пишет тест-кейсы для Zephyr по документу требований и коду проекта. Использовать, когда просят написать, обновить или проверить тест-кейсы по документу, разделу или изменению OpenSpec, продолжить прогон test-skills или показать его готовность.
permissions:
  read: "project files by inventory with exclusions; --docs, --reference and --cases only inside the project; module sources by code-check.md, with the exclusions it names"
  write: "<project>/.pilot-runs/<run_id>/ (the run directory); <project>/.pilot-runs/.trace/ (the call trace, only with TRASSA_TRACE=1); <project>/.pilot-runs/init/ (the answers file of init, when saved there; and the text of a defect from the chat, at the slot the package names); <project>/.skillsrc when created or replaced (the replaced bytes are copied into --immutable-evidence-dir inside the project), and in an existing one the one key projection.zephyr.template, at the human's request while no run is open (the rest of the file stays as it is); the --output report of tools.init_skillsrc below <project>/docs/to_do/ (a file of that name is replaced); publication directory: <run>/published; with autotests (mode B) only: the generated test files in the test root of the module, with their finding marks after FAIL; with the human's consent only, by the agent: the answers of a pause in the documents of the run (the files --docs names and the OpenSpec files of the run), each at the insert_after of its pause_items entry; with the human's consent only, by the agent: the answers file `otvety.md` / `<name>.otvety.md` next to a document of the run, at the path the package names, lines appended"
  network: "none"
  external_delivery: "none"
  dependencies: "the package installs nothing; the agent does not run pip"
  rollback: "with autotests (mode B), first delete the test files that <run>/receipts/<attempt_id>.generated-delta.json lists as MATERIALIZED (record.delta.files[].path, from the module directory; materialize only creates new files; a file changed since carries your edits, keep them first; after a cut materialize without this receipt repeat materialize first); then delete <project>/.pilot-runs/<run_id>/, <project>/.pilot-runs/.trace/<run_id>.jsonl, <project>/.pilot-runs/init/ and the --output report; delete the created <project>/.skillsrc, or put a replaced one back from the copy made at its first replacement (<sha256 of the replaced bytes>.skillsrc in --immutable-evidence-dir) and then delete the copies"
---

# Камертон — вход

Папка этого файла — папка пакета. Прочитай целиком `skills/orchestrate/SKILL.md` в ней и выполняй его: он ведёт весь прогон. Просьбу человека передай ему как есть. Остальные навыки в `skills/` сам не запускай: их вызывает он.
