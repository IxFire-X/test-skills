# Stand mode — review of autotests for a stand

Read only when the `read` has `stand`. BLOCKING when a stand test:
- reads the address otherwise than from the variable `stand.service_url_env`, or uses MockMvc, SpringBootTest or application classes;
- lacks `@EnabledIfEnvironmentVariable(named = "<NAME>", matches = ".+")` on its class (pytest: `skipif` on the variable).
- leaves a record the test made without a cleanup in `finally` / `@AfterEach` that runs after a failed assertion too — a negative case included:
  its record exists if the application is faulty (unless the case's «Уборка:» says in words that it is left, or the requirements have no delete
  for it: the test then leaves it and says so in one line of output). A cleanup that reports its own failure as one line of output is the rule
  here, not a swallowed error and not a lost assertion; nothing more is asked of the cleanup;
- changes, deletes or counts records it did not make, or checks a total before and after;
- uses a constant id, or a name without the run's suffix where the case has `<метка прогона>`.
- `SHARED_CLEANUP_LINK`: deletes a record that refers to one the test did not create
  when the code shows a cascade (ORM `cascade`, schema `ON DELETE CASCADE`) or there is no code; fails on the status of `DELETE`.
