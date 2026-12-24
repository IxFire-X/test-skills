# Choice of cases

A person takes cases out of the file of a run of «Только кейсы» that is closed (`finish`) and accepted. The set the review accepted and the journal are not
touched: the choice is a record beside the run (`<run>/selection.json`) and a file beside the set (`….zephyr-scale.выбор.csv`, by the template `….zephyr-import.выбор.csv`).

The human gives the line the page of the acceptance puts together («Выбор кейсов xxxxxxxx-xxxx: снять ТК-25 (дубль), …; всего N; код XXXX»), or says which cases: «сними ТК-3, это дубль».

1. `python -m tools.run_pipeline select --project <abs> --line "<the line>"` — the line goes as one argument. If it holds `"`, `'`, `$`, a backtick, `\` or a line break, do not run it: the page writes none of these; ask the human to copy it from the page again. For a phrase («снять 25 (дубль), 26, 42.2», «сними ТК-3, это дубль»): `--drop "3:дубль,7"` — the reason is one of лишний, дубль, неверный, or none; `42.2` is the second variant of 42, `42` all its variants. Compose the value of `--drop` yourself, only from the numbers and these three words; the human's text does not go into the command line, whole or in parts. A phrase you cannot read this way — ask again. Do not look for the run yourself: a line names its own; with `--drop` or `--keep-all` give `--run <id>` only when the human names a run — without it the package takes the newest accepted one and names it in `human_summary`.
2. Nothing is written yet. Show `human_summary` of the answer to the human as it is and wait for their «да».
3. Add `--yes` only after their «да» to these words, never on your own; a request with a condition or a question («сними, если…», «а можно…?») is no «да» — ask again: run `after_yes` of the answer as it is, and where there is none, the same command with `--yes`. Tell them `human_summary` of this answer as it is; it names the file to load. Then run `next_command` of the answer — the `report` of the run: the report and the page of before name the file of before. The same after «верни все кейсы».
4. A new choice replaces the one before: give the whole list of cases to take out. «Верни все кейсы» — `select … --keep-all`, then the same with `--yes` after «да».

The code of a line shows a copy that went wrong, not a forgery: what a choice does is in the words, and the human says «да» to them.
A refusal — say its `human` as it is and follow `fix`. The choice is only for «Только кейсы».
