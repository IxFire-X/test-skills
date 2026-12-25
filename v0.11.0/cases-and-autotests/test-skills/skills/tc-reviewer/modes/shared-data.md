# Shared data — review of cases that run among other people's and demo records

Read only when the module's data are shared (`shared_data` in `.skillsrc`, the default).
- BLOCKING: a case that changes, deletes or counts records it did not create; checks a total before and after; uses a constant id; gives a
  unique name without `<метка прогона>`; creates records the system can delete without a last step «Уборка: …» that deletes them or says in
  words why it must not (`SHARED_CLEANUP_LINK`); a record the system has no delete for is no finding.
- BLOCKING `SHARED_CLEANUP_LINK`: «Уборка» deletes a record that refers to a record the case did not create, and neither (a) the case
  created that record itself with `<метка прогона>`, nor (b) the code in the context shows no cascade to it — the ORM (`cascade`) and the
  schema (`ON DELETE CASCADE`) both; no code is no proof. Also BLOCKING: «Уборка» that expects a status of `DELETE`, not the record gone.
