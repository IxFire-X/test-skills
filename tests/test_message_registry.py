"""v0.9 fx9: the one registry of the messages that quote the input (a cell of the CSV, a heading, a line of a document).  A message that quotes the input
passes the one owner of the text a person is shown (``hide_text``, ``quoted_line_rule``, ``hide_passwords``) or is a row here; the watch reddens on a new one."""
from __future__ import annotations

import ast
import csv
import io
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests.test_openspec_change_only import CHANGE, DELTA
from tests.test_openspec_selection import _project
from tests.test_task_docs_context import _write
from tools import run_pipeline
from tools.cases_import import refuse_secrets
from tools.style_samples import select
from tools.cases_import import parse_zephyr_csv

TOKEN, VALUE = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2", "Qw" + "erty" + "-9137x"  # a token by its signature, a password by its word: built in pieces
ROOT = Path(__file__).resolve().parent.parent
OWNERS = {"hide_text", "quoted_line_rule", "hide_passwords"}
SCOPE = ("cases_import zephyr_csv doc_sections requirements_file zephyr_template zephyr_template_export cases_scope openspec_scope style_samples "
         "reference_match requirement_lines command_text named_docs run_status module_ids set_trust").split()
RENDERS = {"case_projections"}  # renders the accepted document: an f-string there is the document itself; a message about an input is what it raises
B, S, R, T = "test_secret_bypasses::", "test_secret_replace_third::", "test_cases_import::", "test_message_registry::"
Q = "test_c10_quoted::"
# (kind, "module:function,function", the owner a closed row calls, the tests that hold it, why, the number of its quoting interpolations).  Kinds: closed — through the owner; upstream — the text
# of a file the inventory or ``refuse_secrets`` judged first; id — numbers, digests, codes, closed words, paths; carrier — the error class; pattern — no message; debt — v0.10.
ROWS = (
    ("closed", "cases_import:parse_zephyr_csv", "hide_text", (B + "test_no_steps_refusal_does_not_print_a_token_of_the_name", S + "test_a_header_that_is_a_token_of_a_service_is_not_printed"), "Name, header cells; the rest: numbers of rows, columns of a closed list", 6),
    ("closed", "repair_shown:shown_files", "hide_text", ("test_repair_shown::test_a_token_in_the_change_hides_it", "test_repair_shown::test_a_change_of_a_check_is_not_shown",
                                                        "test_repair_shown::test_a_token_in_the_name_of_the_module_hides_the_change"),
     "the names of the files of the repair (the module of the run before the path) and the lines of their change, printed only where the rules of secrets read nothing in the whole diff; the rest: closed words of the reason", 3),
    ("closed", "doc_sections:find_section", "quoted_line_rule", (B + "test_missing_section_listing_does_not_print_a_heading_with_a_secret",), "headings of a missing section; a file with no heading: its own path, as the person named it", 7),
    ("closed", "doc_sections:not_led", "quoted_line_rule", ("test_sections::test_the_sections_led_of_a_document_without_numbers_are_the_ones_the_runs_name",), "headings no run was led for", 3),
    ("closed", "requirement_lines:named_line", "quoted_line_rule", ("test_c12_named::test_the_name_of_a_section_that_looks_like_a_secret_is_not_shown",), "the name of a section --docs named", 4),
    ("closed", "requirements_file:_cell", "quoted_line_rule", ("test_requirements_file::test_a_line_the_inventory_would_call_a_secret_is_not_shown",), "lines quoted in requirements.md", 0),
    ("closed", "cases_import:refuse_secrets,password_cells", "hide_passwords", (B + "test_a_key_that_is_a_value_hidden_in_another_cell_is_refused",), "row and column, never the value", 8),
    ("closed", "cases_import:refuse_repeated_keys,report_lines,_named", "", (R + "test_a_repeated_key_that_is_a_secret_is_the_secret_refusal_and_never_quoted",), "Key, in its form of a Key, after refuse_secrets", 8),
    ("upstream", "style_samples:select,hint_lines,_within", "", (T + "test_a_long_sample_is_named_by_a_title_with_the_password_hidden",), "cases after refuse_secrets", 6),
    ("upstream", "openspec_scope:_regression,_regression_line,lines,gone_line,dropped_line,summary_tail,question", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone", "test_openspec_unread::test_a_dropped_scenario_that_reads_as_a_secret_is_not_shown"),
     "names of a scanned document; the names of the dropped scenarios go through shown_heading; counts", 37),
    ("upstream", "open_runs:_named,no_open", "", ("test_continue::test_a_name_of_a_document_is_shown_without_hidden_signs_and_passwords",),
     "names of documents, already through shown_name (hidden signs out, hide_text); the mode is a closed word; a count", 3),
    ("id", "open_runs:with_unreadable", "", (), "names of run folders: 32 signs of 0-9a-f", 1),
    ("id", "open_runs:_moved_project_note", "", (), "the folders the project was and is in, the names of at most five files that are not there (debt: file names)", 5),
    ("upstream", "doc_sections:view", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "headings of a scanned document", 5),
    ("upstream", "requirement_lines:_block", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "lines of a scanned document", 2),
    ("id", "cases_import:read_cases", "", (), "words of the closed set _SERVICE_EXPECTED", 1),
    ("id", "cases_import:slice_value,_pinned", "", (), "digest, rule id", 2),
    ("id", "model_steps:import_requirements", "", (), "attempt id", 1),
    ("id", "pult:_date,_result_line,_taken_lines", "", (), "the page of the acceptance: a date, counts, numbers of the requirements (those left without a case too), the closed words of the state of the run, of why it is not accepted and of the kind of a fall", 35),
    ("upstream", "set_trust:_places_listed", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "the line of a place of a document the inventory judged (a line read as a secret refuses the document), through shown_heading in model_steps; paths and numbers of lines", 4),
    ("id", "set_trust:words,_several,said", "", (), "why a set is not ready: closed words, counts, the names of the requirements as the page has them (judged in pult._requirements), paths of the files and records of the run", 28),
    ("id", "pult:_code_line", "", (), "the line of the report about the code: numbers of requirements, of disagreements and of tests, the closed words of the kind of a fall (NOT_CODE_LINE), the names of the requirements the line counts (a number of the page or the code of the document, judged in _requirements)", 9),
    ("id", "pult:_by_hand_line", "", (), "the numbers «ТК-n» the code gave the cases that have no autotest or a step it does not make", 2),
    ("upstream", "pult:questions_top", "", ("test_pult_words::test_a_question_with_a_password_is_not_shown_at_the_top_of_the_questions_of_the_analyst",),
     "the texts of a question and of what is unclear are the rows of the page, judged by plain and _shown (quoted_line_rule) in build; the place is a path and a number of a line; the ready line of an answer is answer_head, with no word of a line the rules read as a secret", 8),
    ("id", "pult:case_labels,requirement_cases", "", (), "«ТК-n» and the place of a variant in its group; the number or the code of a requirement, judged in _requirements", 4),
    ("id", "pult:nothing_added,gap_words", "", (), "the report and the page of a complement: the number of the added cases, eight signs of the run the base is from, the names of the requirements as the page has them and closed words, the words of a note of the review on the set as shown_words of the complement gave them", 11),
    ("upstream", "requirement_lines:text_before_rename", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "names of a scanned document, put together to be compared, never said", 3),
    ("upstream", "requirement_lines:words,right", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",),
     "the words of a line of a scanned document, put together to be compared, never said; the place of a requirement in the recorded answer: the path and the number, what the marker wrote after them stays", 4),
    ("id", "requirement_lines:missing_said", "", (), "the number of a requirement the marker left out, as the package reads a number (letters, digits, «.», «-»), its line and the name of its file (debt: file names); a count", 5),
    ("id", "pult:say_ids", "", (), "the words of the ids of the package: the number or the code of a requirement (judged in _requirements), «ТК-n», a number of a line", 2),
    ("upstream", "pult:_scene,build", "", ("test_pult_data::test_a_requirement_with_a_password_is_not_shown", "test_pult_rules::test_the_words_why_a_requirement_was_left_out_are_under_the_rule_of_the_secrets",
                                          "test_pult_round3::test_the_words_of_a_part_are_under_the_rule_of_the_secrets"),
     "the words of a requirement and of why it was left out, judged by quoted_line_rule in _requirements and _shown before they come here; the rest: numbers of cases and of requirements, the plural words; the line of the questions left unbound (a number and a plural word) and the short line of the trust (the head and the other reasons: the same closed words and numbers as the trust line); the name in an id of an operation (the form of the schema)", 18),
    ("id", "pult:_blamed_note", "", (), "whom the recorded triage blames: two closed words of the sides of its causes, no word of the model", 1),
    ("closed", "requirements_file:_render,_row,_where", "quoted_line_rule", ("test_i5_marker_words::test_the_words_of_the_marker_that_look_like_a_secret_are_not_shown_in_the_file_of_requirements",
     "test_openspec_headings::test_a_renamed_name_that_reads_as_a_secret_is_not_shown"),
     "requirement ids, table layout, numbers; the words of the marker under their title and the two names of a renamed requirement go through quoted_line_rule before they are cut", 10),
    ("closed", "openspec_headings:shown_heading,unread_line,kept_line", "quoted_line_rule", ("test_openspec_headings::test_a_heading_that_reads_as_a_secret_is_not_quoted",
     "test_openspec_unread::test_a_heading_kept_in_a_requirement_that_reads_as_a_secret_is_not_shown"),
     "a heading of a spec.md goes through quoted_line_rule before it is cut, the name of the requirement that keeps one too; the rest: the path of the file, line numbers, the words of the package", 14),
    ("pattern", "requirements_file:_renamed", "", (), "the mark of a renamed requirement is looked for; no message", 2),
    ("id", "run_scan:_openspec_beside", "", (), "the folder of a change by its name in a path of --docs; no message", 1),
    ("id", "requirements_file:write_draft", "", (), "the name of the kept draft of the questions: the start of the id of the attempt; no message", 1),
    ("id", "requirements_file:_scope", "", (), "the words of a mark of unset in the column of the next step: mark_said, a match of the closed set _CUT", 2),
    ("id", "requirement_lines:mark_said,doubt_said", "", (), "the words of a mark of unset: the mark is a match of the closed set _CUT («TBD», «требует уточнения» and the like), never a line of the document; the rest are closed words of where the mark stands", 8),
    ("upstream", "pause_text:render,_said,_tail,environment,_pool,place_words,requirements_count", "", ("test_c12_pause_text::test_a_line_that_looks_like_a_secret_is_not_quoted", "test_c12_pause_text::test_an_item_without_a_quote_names_the_place_only",
                                                                 "test_c12_pause_text::test_the_text_has_no_code_numbers_even_where_the_model_wrote_them", "test_c12_pause_text::test_a_place_is_named_by_the_mark_and_the_line_and_by_the_path_where_the_document_is_another"),
     "the words of the marking and the quote of a line go through _words and shown_line (quoted_line_rule) before the render, the pool and the tail see them; the mark of another requirement is a short word of its line, judged by shown_line; the other questions of a requirement (the line «Ещё») are words of the marking through _words; a count is a number", 27),
    ("upstream", "pause_text:answer_head", "", ("test_document_lines::test_the_head_of_an_answer_quotes_no_line_that_looks_like_a_secret",), "", 4),
    ("pattern", "requirement_lines:held_by_place", "", (), "the number of a requirement put into the expression that looks for it as a word in the lines of a document; no message", 1),
    ("id", "requirement_lines:changed_document_lines", "", (), "a path (see debt: file names)", 2),
    ("id", "zephyr_template_export:export_import_csv", "", (), "a path of the package, and the names of the files of the set (made from the document and the run: no word of the input)", 4),
    ("id", "zephyr_template:not_built_words", "", (), "the command that builds the file, which _command judged whole by command_token (printed) before it went into the key; the paths of the files are made of the run and the document; the rest of the placeholders are words chosen by the state of the key (a file lies or not, one file or two)", 14),
    ("id", "zephyr_template:empty_fields_words", "", (), "the names of the required fields of Zephyr the template has empty: the closed list REQUIRED_FIELDS, no word of the input", 4),
    ("id", "zephyr_template:gone_why", "", (), "the paths of the files of the set (made of the run and the document), as in export_import_csv", 2),
    ("id", "zephyr_template_export:_command", "", (), "an interpreter, a project, a run id and a path of the set in the command a person runs: each judged whole by command_token (printed) before it is put in", 4),
    ("closed", "zephyr_template:read_template", "hide_text", ("test_set_file::test_a_column_named_twice_in_the_template_is_refused_by_its_name",), "the name of a column of the template, hidden where it reads as a secret", 1),
    ("id", "zephyr_template_export:_as_written", "", (), "the name of the file of the set (made from the document and the run), «кейсов» or «шагов», counts", 5),
    ("id", "zephyr_template_export:resaved_words", "", (), "the names of the files of the set, as in export_import_csv", 1),
    ("upstream", "zephyr_template_export:_after_build", "", ("test_zephyr_fields::test_a_template_path_that_looks_like_a_secret_is_not_named",),
     "the path of the template is judged by quoted_line_rule in _template_words before it is in the key (None: the words go without it); the file is a path of the package", 3),
    ("carrier", "cases_import:__init__", "", (), "code and detail are judged where raised", 1),
    ("carrier", "zephyr_csv:__init__", "", (), "code and detail are judged where raised", 1),
    ("id", "zephyr_csv:nothing_to_load", "", (), "a count of cases and its word", 2),
    ("carrier", "zephyr_template:__init__", "", (), "code and detail are judged where raised", 1),
    ("pattern", "cases_import:_alternation,_masked,_quoted,hide_passwords,tree", "", (), "builds a regex or a view, no message", 6),
    # c10, the plan of scan and its stops (scan_plan, run_scan): a text of the person's own files — a module id, an interpreter, a wrapper, a line of an older .skillsrc, the text of its error — passes ``shown_word``
    ("closed", "module_ids:_id,module_unknown", "shown_word",
     (Q + "test_ids_that_are_secrets_are_not_listed_when_the_module_is_unknown", Q + "test_a_module_named_on_the_command_line_that_is_a_secret_is_not_said_back"), "the id of a module and the value of --module, each through shown_word", 6),
    ("closed", "module_ids:module_words", "quoted_line_rule", (Q + "test_a_module_named_on_the_command_line_that_is_a_secret_is_not_said_back",),
     "the value of --module in a command that is printed: left out where the rules read it as a secret", 1),
    ("id", "module_ids:legacy_module_id,legacy_warning", "", (), "the hex of a folder name; the value of --module only where it is that hex, and the id made of the folder", 4),
    ("closed", "scan_plan:check_module,check_shared_data,check_test_level,lowering,module_choice", "shown_word",
     (Q + "test_an_id_of_a_module_that_is_a_secret_is_in_no_row_of_ready", Q + "test_ids_that_are_secrets_are_not_listed_when_the_module_is_not_named", Q + "test_ids_that_are_secrets_are_not_listed_when_the_module_is_unknown",
      Q + "test_a_module_named_on_the_command_line_that_is_a_secret_is_not_said_back", Q + "test_a_module_whose_root_is_no_folder_is_named_by_its_place_when_its_id_is_a_secret", Q + "test_an_old_form_of_the_id_does_not_print_the_id_that_is_a_secret",
      Q + "test_the_lowering_over_a_stand_does_not_print_the_id_that_is_a_secret"),
     "the id of a module, the one of .skillsrc and the one typed; the rest of these functions: the root folder (debt: file names), codes, closed words, the text of a refusal judged where raised", 22),
    ("closed", "scan_plan:_question_text,_skillsrc_rows,_stages,_init_command,execution_facts", "shown_word",
     (Q + "test_the_question_about_a_module_does_not_print_its_id", Q + "test_an_id_a_person_asked_for_that_is_a_secret_is_not_said_back_by_the_check_of_the_file", Q + "test_the_text_of_an_error_of_the_file_is_not_said_when_it_holds_a_secret",
      Q + "test_the_questions_of_a_file_that_is_not_there_are_not_said_when_they_hold_a_secret", Q + "test_an_error_of_the_file_that_scan_meets_is_not_said_when_it_holds_a_secret", 
      Q + "test_the_row_of_an_older_yaml_does_not_print_a_secret_of_it", Q + "test_an_interpreter_that_is_a_secret_is_not_in_the_row_of_the_build", Q + "test_a_wrapper_that_is_a_secret_is_not_in_the_facts_of_the_build",
      Q + "test_a_module_that_is_a_secret_is_left_out_of_the_command_that_writes_the_file", Q + "test_a_module_that_leaves_or_gets_its_tests_does_not_print_its_id_that_is_a_secret"),
     "fields, ids, lines and error texts of .skillsrc, the interpreter, the wrapper; a secret module is left out of the command (module_ids.module_words); the rest: the project path, codes, digests, the tail of the questions in details (ids of folders: debt, file names)", 39),
    ("closed", "skillsrc_manifest:legacy_yaml_keys", "shown_word", (Q + "test_a_line_of_an_older_yaml_that_is_a_secret_is_named_by_its_place", Q + "test_the_row_of_an_older_yaml_does_not_print_a_secret_of_it"),
     "the lines of an older YAML .skillsrc the person is told to carry over, each judged as a line", 3),
    ("closed", "scan_plan:_module_folders_row", "shown_word", ("test_first_run_review::test_the_folders_of_the_module_are_offered_and_their_answer_is_taken",),
     "the id of a module and the names of its folders, each through shown_word, and the answer built of them", 4),
    ("id", "scan_plan:_outdated", "", ("test_documents_only::test_the_refusal_of_an_older_record_does_not_print_an_id_that_is_a_secret",),
     "the ids of the modules through module_ids.module_said, the command of init", 3),
    ("closed", "scan_plan:check_closed", "shown_word", ("test_context_filter::test_a_glob_that_looks_like_a_secret_is_not_printed",),
     "the globs of paths.exclude, as they stand and from the root, and the root of the module as .skillsrc writes it; the folder on the disk; counts and names of keys", 12),
    ("closed", "scan_plan:_code_folder_row", "shown_word", ("test_code_folder::test_one_folder_of_code_is_taken_and_said",),
     "the id of a module and the name of its one folder of code, both through shown_word", 3),
    ("closed", "scan_plan:_build_tool_row", "shown_word", ("test_first_run_questions::test_the_row_of_two_build_files_does_not_print_an_id_that_is_a_secret",),
     "the id of a module and the name of a build file of the project, both through shown_word; the names of the tools are a closed list", 5),
    ("closed", "discover_project:unproven_framework", "shown_word", (Q + "test_the_framework_taken_by_default_does_not_print_the_id_or_the_framework",),
     "the id and the framework of .skillsrc", 3),
    ("closed", "command_text:command_token", "shown_word", (Q + "test_a_value_no_shell_takes_is_not_said_back_when_it_is_a_secret", Q + "test_a_value_no_shell_takes_is_said_as_it_was"),
     "the value no shell takes (a path, a heading of --docs), judged whole and then cut", 2),
    ("id", "command_text:printed,abort_command", "", (), "a path, a run id or the name of a stage, said back in the command a person or the agent runs, once ``command_token`` took it", 4),
    ("closed", "scan_plan:_docs_form,section_rows", "quoted_line_rule", ("test_c10_round2::test_a_defining_heading_with_a_value_like_a_password_is_named_by_its_line_and_never_shown", "test_c10_round2::test_a_named_heading_with_a_value_like_a_password_is_not_put_in_the_form_of_the_advice", T + "test_a_document_with_a_token_is_refused_by_its_name_alone",
                                                                  "test_c10_step2_tails::test_a_neighbour_with_a_title_that_reads_as_a_secret_is_never_said", "test_c10_step2_tails::test_a_chapter_that_reads_as_a_secret_is_not_named_beside_its_subsection"),
     "a heading left out and a heading named are said where the rules read them (by its line, or not in the form of the advice); the rest: the path (debt: file names), the line numbers; the chapter a subsection lies in, said unless it reads as a secret", 11),
    ("closed", "run_scan:skillsrc_left_out", "quoted_line_rule", ("test_c10_skillsrc::test_the_stop_names_the_file_the_line_and_the_reason_and_never_the_value",), "the line of .skillsrc the rules read, never the value; the rest: a rule id", 3),
    ("closed", "run_scan:_said_path,_outside_stop,secret_warnings", "shown_word", ("test_secret_words::test_a_file_name_that_reads_as_a_password_is_not_said",),
     "a path of the project through shown_word; the rest: counts and numbers of lines", 8),
    ("closed", "scan_plan:check_size", "shown_word", ("test_doc_sections::test_ready_and_scan_say_a_block_of_code_that_is_not_closed",), "the path of a document and the headings a block of code took through shown_word, the numbers of their lines", 6),
    ("closed", "run_scan:twin_headings,twin_heading_warnings", "shown_word", ("test_doc_sections::test_a_heading_that_reads_as_a_password_is_not_said",),
     "the heading --docs named and the chapters over its twins through shown_word (a chapter it hides is left out), the path through _said_path; the rest: numbers of lines", 12),
    ("id", "case_projections:_reject_unknown_profile,_render_zephyr_csv_validated", "", (), "the profile of the CSV a command or a receipt names, and the closed list of them: no text of the input", 3),
    ("id", "run_scan:_lines_said", "", (), "numbers of lines", 2),
    ("upstream", "run_scan:_module_warnings", "", (Q + "test_the_derived_level_of_a_module_does_not_print_its_id",), "the note is made by level_derived_note, which names the module through shown_word", 2),
    ("upstream", "scan_plan:request_verdicts", "", (Q + "test_a_cell_of_the_cases_that_is_a_secret_is_not_said_by_the_row_of_the_cases",), "the note of the hidden passwords of --cases: places (row, column), never a value", 2),
    ("upstream", "run_scan:_task_document_scope", "", (T + "test_a_document_with_a_token_is_refused_by_its_name_alone",), "the names of a delta that are gone come from a document the inventory judged first; the rest: paths of the project, counts, names of OpenSpec folders", 29),
    ("carrier", "run_scan:_style_samples,_reference_cases", "", (Q + "test_a_header_that_is_a_secret_is_not_said_by_the_samples_of_style", Q + "test_a_header_that_is_a_secret_is_not_said_by_the_reference"),
     "the text of ZephyrCsvError and CasesImportError, judged where raised (parse_zephyr_csv, refuse_secrets); the path of the CSV", 3),
    ("carrier", "run_scan:_inventory_invalid_detail", "", (), "ModulePathError is a reason that carries nothing of the project's text, the schema cause is fixed", 2),
    ("closed", "scan_plan:foreign_stack_rows", "shown_word", (Q + "test_the_module_to_name_for_code_after_the_file_does_not_print_a_secret",), "the names of the stacks and their signs, the suffixes of scan_rules.is_source: closed words, no name of a file of the project; the id of the module through module_said, the one to name through shown_word", 14),
    ("pattern", "scan_plan:module_by_path", "", (), "the folder of a module and --target joined into a path to look at, no message", 2),
    ("carrier", "scan_plan:verdict", "", (), "the detail and the fix of a stop are judged where the stop is raised", 3),
    ("id", "run_scan:project_not_found,_missing_path_fix,_archived,_input_files,_read_docs,_context_scope_ids,_target_path,_scan_execution_baseline,outside_task_problems,cases_csv_stop,left_out_documents,_exclusion_note", "", (),
     "a path or an option the person typed (--project, --docs, --target, --cases, --reference), a path of the project, a run id: said back in the command a person runs (debt: file names); counts, rule ids, the names of the large files a run of cases left out; the run id of a complement, the documents and the number of the cases of a check, the folder of the OpenSpec change it is asked of, the path of --defect", 30),
    ("id", "run_scan:refuse_long_root", "", (), "the length of the path of the project and the most there is room for: two numbers, never the path", 4),
    ("id", "run_scan:_section_entry,_open_run_of,_scan_cut", "", (), "a count, a run id, a number of lines", 7),
    ("id", "run_status:_durable_status,_init_skillsrc_run", "", (), "a count, a run id", 2),
    ("id", "run_status:_next_command,_run_in_progress,_scan_payload", "", (), "the path of the project, a run id, the name of a stage: said back in the command a person or the agent runs (debt: file names); counts, the names of the large files a run of cases left out", 26),
    ("id", "named_docs:_local_input,expand_docs,openspec_dir_files", "", (), "a path or a flag the person typed (--docs, --cases, --reference), said back (debt: file names); counts and sizes; the folder of OpenSpec joined into the paths to look for, no message; the path of --docs cut at an openspec/ that is not at the root", 13),
    ("id", "named_docs:_name_fix", "", (), "a closed word of the rule of a file name, a folder of the closed list SECRET_DIRS", 2),
    ("id", "scan_plan:check_openspec_base,_docs_id,_doc_rows,_each_document,early_document_verdicts,check_scan,check_context,left_out_words", "", (), "paths of --docs, names of OpenSpec folders (debt: file names), rule ids, counts, sizes, the closed list of suffixes", 32),
    ("closed", "pause_text:_left_named", "shown_words", ("test_scope_again::test_a_password_in_the_lines_about_what_was_left_out_is_not_quoted",),
     "the words of a requirement left out before; the mark of it", 1),
    ("id", "pause_text:again_lost,again_unasked", "", ("test_scope_again::test_a_password_in_the_lines_about_what_was_left_out_is_not_quoted",),
     "the requirements through _left_named; counts, the folder of a run", 4),
    ("id", "pause_text:again_gaps", "", ("test_scope_again::test_a_password_in_the_gap_said_with_the_question_is_not_quoted",),
     "the requirement through _left_named; what is missing and the question as gap_rows shows them, under the rule of the secrets", 2),
    ("closed", "pause_text:again_said", "shown_words", ("test_scope_again::test_a_password_in_the_words_or_the_reason_is_not_quoted",),
     "the words of a requirement and the reason of the person; the rest: the folder of a run, the count of those not named", 7),
    ("closed", "pause_text:answers_said,some", "shown_words", ("test_answers_read::test_a_line_that_looks_like_a_secret_is_not_shown",),
     "the words of an answer, a heading or a question of the person; the rest: the path of the file, marks and numbers of lines, counts, the closed words of why and of what was not taken for an answer", 16),
    ("closed", "pause_text:differences,_counted", "shown_words", ("test_differences_shown::test_ids_and_secrets_do_not_leave", "test_differences_shown::test_differences_are_one_visible_line_each"),
     "the words of the document and of the marking about a disagreement with the code, each one visible line under the rule of the secrets before it is cut; the rest: numbers of the causes, of the places, of the requirements and of the disagreements", 12),
    ("id", "run_scan:_answers_left", "", ("test_answers_file::test_a_forgotten_one_is_said_by_scan", "test_answers_file::test_a_linked_one_is_named_and_not_followed",
                                          "test_answers_file::test_a_misnamed_answers_file_is_told_its_right_name"),
     "the name of a file beside a document of --docs as one visible line, and the path in the command a person runs; of a misnamed one also the name it is meant to have (debt: file names)", 6),
    ("debt", "cases_import:_verdict_errors,require_case_links", "", (), "v0.10: ids of the model answer returned in IMPORT_CASE_LINKS (answers are not scanned)", 8),
    ("debt", "requirements_file:write_requirements_file", "", (), "v0.10: the text of an exception of the render in requirements_file_error", 2),
    ("debt", "*:Key", "", (), "v0.10: a password under six characters is no secret; as a Key it is printed by the repeat of a Key", None),
    ("debt", "*:file names", "", (), "v0.10: a token in the name of a CSV or a document is printed with its path", None),
    ("closed", "failure_triage:check_answer,_context,causes,_place,_tests,report_section,draft_text,_write_drafts,_said,prepare,_noted,_sure,_code,_names", "quoted_line_rule",
     ("test_triage::test_model_words_in_a_draft_are_one_inert_line", "test_triage::test_an_opaque_bearer_and_basic_are_hidden_in_a_draft",
      "test_triage::test_a_value_made_of_a_test_name_and_its_message_is_hidden_in_a_draft", "test_assumption_defect::test_a_value_in_a_guess_is_hidden"),
     "the words of the model, of the cases and of the run go through words() (repair_circle.said_words: quoted_line_rule; then the token rules and the hosts) before they stand in a line, and draft_text passes every line through quoted_line_rule once more; the rest: ids of the groups of the input, paths of the inventory taken by exact match, numbers, closed words, names of the drafts", 72),
    ("debt", "*:clean replaced by clean", "", (), "v0.10: a CSV replaced by a CSV without a secret between check and read", None),
    ("debt", "*:zephyr template", "", (), "v0.10: the template of the Zephyr export is not scanned, its column names are printed", None),
)


def _defs(path: Path) -> dict[str, ast.AST]:
    return {node.name: node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _own(node: ast.AST):
    """The nodes of a function, those of the functions inside it left to them."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        item = stack.pop()
        yield item
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(item))


def _safe(e: ast.AST) -> bool:
    """A number, a place, a constant, a length, a digest, a name of capitals or an owner's call: the interpolation that quotes no text of the input."""
    if isinstance(e, ast.Constant):
        return True
    if isinstance(e, ast.Name):
        return e.id in {"row", "number", "column", "shown", "wide", "cap", "code", "delimiter", "batch_id", "attempt_id", "path", "rel", "unread", "empty"} or e.id.lstrip("_").isupper()
    if isinstance(e, ast.Call):
        name = e.func.id if isinstance(e.func, ast.Name) else e.func.attr if isinstance(e.func, ast.Attribute) else ""
        args = [*e.args, *(k.value for k in e.keywords)]
        return name in OWNERS | {"len", "hexdigest"} or name in {"str", "min", "max", "join", "format"} and all(_safe(a) for a in args) or name == "get" and len(args) == 1 and isinstance(args[0], ast.Constant) and args[0].value == "row"
    if isinstance(e, ast.Subscript):
        return isinstance(e.slice, ast.Constant) and e.slice.value == "row"
    if isinstance(e, ast.BinOp):
        return _safe(e.left) and _safe(e.right)
    if isinstance(e, ast.IfExp):
        return _safe(e.body) and _safe(e.orelse)
    if isinstance(e, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
        return _safe(e.elt)
    return isinstance(e, ast.JoinedStr) and all(_safe(v.value) for v in e.values if isinstance(v, ast.FormattedValue))


def _quoting(node: ast.AST) -> list[str]:
    out = []
    for item in _own(node):
        if isinstance(item, ast.FormattedValue):
            parts = [item.value]
        elif isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == "format":
            parts = [*item.args, *(k.value for k in item.keywords)]
        elif isinstance(item, ast.BinOp) and isinstance(item.op, (ast.Add, ast.Mod)) and isinstance(item.left, ast.Constant) and isinstance(item.left.value, str):
            parts = [item.right]
        else:
            continue
        out += [ast.unparse(part) for part in parts if not _safe(part)]
    return out


def _messages(module: str, node: ast.AST) -> list[str]:
    """The quoting interpolations of *node* that are messages: of a module of ``RENDERS`` those it raises, of any other every one."""
    if module not in RENDERS:
        return _quoting(node)
    return [part for item in _own(node) if isinstance(item, ast.Raise) and item.exc is not None for part in _quoting(item.exc)]


def _modules() -> list[str]:
    """``SCOPE`` and any other module of ``tools`` that imports an owner: it reads the input and answers about it."""
    auto = {path.stem for path in (ROOT / "tools").glob("*.py") if any(
        isinstance(n, ast.ImportFrom) and any(a.name in OWNERS for a in n.names) for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))}
    return sorted(set(SCOPE) | auto)


def _rows() -> set[str]:
    return {f"{where.split(':')[0]}:{name}" for _kind, where, *_rest in ROWS if not where.startswith("*") for name in where.split(":")[1].split(",")}


def test_every_function_that_quotes_a_text_of_the_input_has_a_row() -> None:
    found = {f"{m}:{name}" for m in _modules() for name, node in _defs(ROOT / "tools" / f"{m}.py").items() if _messages(m, node)}
    assert sorted(found - _rows()) == [], "a message that quotes the input and has no row in ROWS: through hide_text / quoted_line_rule, or a row"


def test_no_row_names_a_function_that_is_gone() -> None:
    gone = [row for row in sorted(_rows()) if row.split(":")[1] not in _defs(ROOT / "tools" / (row.split(":")[0] + ".py"))]
    assert gone == []


def test_a_row_holds_the_number_of_quoting_interpolations_it_was_written_for() -> None:
    """A new ``f"…{text}"`` in a function that has a row is a new message: through the owner, then the number here changes with it."""
    now = {where: sum(len(_messages(where.split(":")[0], _defs(ROOT / "tools" / f"{where.split(':')[0]}.py")[name])) for name in where.split(":")[1].split(",")) for _k, where, *_ in ROWS if where[0] != "*"}
    assert now == {where: n for _k, where, *_, n in ROWS if where[0] != "*"}


def test_a_closed_row_calls_its_owner() -> None:
    for kind, where, owner, *_ in ROWS:
        if kind == "closed" and owner:
            module, names = where.split(":")
            calls = {n.func.id for name in names.split(",") for n in ast.walk(_defs(ROOT / "tools" / f"{module}.py")[name]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            assert owner in calls, where


def test_a_debt_names_its_version() -> None:
    assert all("v0.10" in why for kind, _where, _owner, _tests, why, _n in ROWS if kind == "debt")


def _tests() -> list[str]:
    return sorted({ref for _kind, _where, _owner, tests, *_ in ROWS for ref in tests})


def test_the_tests_a_row_names_exist() -> None:
    absent = [ref for ref in _tests() if ref.split("::")[1] not in _defs(ROOT / "tests" / (ref.split("::")[0] + ".py"))]
    assert absent == []


def test_the_tests_a_row_names_hold() -> None:
    ids = [f"tests/{ref.split('::')[0]}.py::{ref.split('::')[1]}" for ref in _tests() if not ref.startswith(T)]
    done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", *ids], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout[-1500:]


def test_a_long_sample_is_named_by_a_title_with_the_password_hidden() -> None:
    steps = [f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result")]
    out = io.StringIO(newline="")
    csv.writer(out).writerows([["Name", *steps], ["Вход пароль: " + VALUE, "x" * 2200, "—", "Вход выполнен"]])
    data = out.getvalue().encode()
    cases, _note = refuse_secrets(Path("."), "s.csv", data, parse_zephyr_csv(data), "style.samples ")
    said = " ".join(select(cases, "s.csv")[1])
    assert "длиннее 2 КБ" in said and VALUE not in said


@pytest.mark.parametrize("path, docs", [(DELTA, CHANGE), ("docs/req.md", ["docs/req.md#Нет такого"])])
def test_a_document_with_a_token_is_refused_by_its_name_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, docs: list[str]) -> None:
    project, out = _project(tmp_path), []
    _write(project, path, f"## MODIFIED Requirements\n### Requirement: Токен {TOKEN}\ntext\n#### Scenario: Ok\n- WHEN a\n- THEN b\n")
    monkeypatch.setattr(run_pipeline, "_print", out.append)
    args = types.SimpleNamespace(project=str(project), module=None, target=None, docs=docs, profile="cases-only-v1", new_run=True)
    assert run_pipeline.cmd_scan(args) == 2 and TOKEN not in json.dumps(out[-1], ensure_ascii=False)
