# Stand mode — autotests against a raised stand

Read only when the `read` has `stand`: the tests call the external API at the address `stand.service_url_env`.
- The address only from `System.getenv("<NAME>")` (Python: `os.environ["<NAME>"]`); no MockMvc, SpringBootTest or application classes
  (`stand.tests_only`: not on the test classpath).
- Every stand test class carries `@EnabledIfEnvironmentVariable(named = "<NAME>", matches = ".+")` (JUnit skips it without the variable);
  pytest: `pytest.mark.skipif(not os.environ.get("<NAME>"), reason="<NAME> is not set")`.
- Shared stand: `<метка прогона>` is one letter suffix per run of the class, the only varying value. Ids only from responses; no
  check of a total before and after.
- Cleanup (`finally` / `@AfterEach`, after a failed assertion too) deletes by the id from the response every record the test made: those the
  case's «Уборка» names and those that appear only if the application is faulty (a negative case that got 201, not the refusal). No call, one
  line of output: the case says the record is left, or the requirements have no delete for it. A record the test did not make, or one whose
  delete cascades (ORM `cascade`, schema `ON DELETE CASCADE`) to a record the test did not create, is not deleted, whatever the case says.
- Cleanup never fails the test: a failed delete or a record not gone (`GET`: 404) is one line of output with the case's cleanup assertion ID;
  the test's own failure stays. After deleting a record that referred to another's, `GET` of that one: 200, else the test fails.
