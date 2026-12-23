# Human request → mode

- «…только ready…» — only `ready --profile cases-only-v1`, the table to the human; do not call `scan`.
- «тест-кейсы по изменению OpenSpec <имя>» — `cases-only-v1`; «Код: <папка>» — `--target <папка>` (и в `ready`); названную папку не переспрашивай.
- «…в архиве: обнови кейсы из <csv>» — `cases-only-v1`, `--cases <csv> --docs openspec/specs --docs openspec/changes/archive/<date>-<name>` (find the folder by the name).
- «проверь код, документа нет» — `references/code-check.md`: read only, no run of the package (no `doctor`, no `scan`).
- «по документу <путь>» — `--docs <путь>`; autotests — by the line about the delivery in `SKILL.md`.
- «запиши ответы в файл», «не хочу править документ» — the answers file of the pause (step 2 of `SKILL.md`, `answers_file`); in a later request of this document add it to `--docs`, last.
- «Выбор кейсов xxxxxxxx-xxxx: …» (the line of the acceptance page), «снять 25 (дубль), 26» (the page's short phrase), «сними ТК-3», «верни все кейсы» — the cases of a closed run of «Только кейсы»: `references/select.md`; `--yes` only after the human's «да».
- «возьми поля Zephyr из файла <X>» (also «шаблон Zephyr — <X>») — the file of an export of an empty case from Zephyr inside the project. The run is open (no `finish` yet) — do not touch `.skillsrc`: an edit of it stops the run; tell the human «подключу после закрытия прогона», go on to `finish`. The run is closed or there is none — put the path of `<X>` from the project root into the key `projection.zephyr.template` of `.skillsrc` (no other key of the file changes; there is no `.skillsrc` yet — it appears at the first `scan`, then do this), then run `zephyr_template_export` of the run the human names (the last one by default) as `import.md` says and name the path of `….zephyr-import.csv`; then run `report` again — the report and the page name the new file, not the one whose fields are empty. Its errors — the `hint` as it is.

`--docs` of a change: `openspec/changes/<name>` only — the run takes the change only; add `openspec/specs/<area>` of each of its deltas `specs/<area>` that has a base `spec.md` when the human asks for the full regression of the area, and always with `--cases` or a plain document; no name, or several fit — ask the human.
Run the pipeline yourself, in the main session; a subagent gets only the review in a fresh context.
The final answer: the review verdict, the gaps, the full paths to the HTML, Markdown and JSON of the accepted revision, to the review report and to the run folder, and the words about the fields of Zephyr from `human_summary` as they are; the review rejected the revision or a file is missing — say it plainly; a draft — «черновик».
