# Java / JUnit 5 V5 convention

Use only after authorized discovery confirms Java and JUnit 5; do not add dependencies or replace project-native setup. Direct canonical/provider-backed execution runs global provider/adapter preflight; an exact accepted generated-source chain executes through the project-native JUnit process without fabricated provider values.

Target the selected module's active test root. The controller materializes reviewed files
and invokes only `maven-wrapper:selected-symbols-v1` or
`gradle-wrapper:selected-symbols-v1`; generation never runs Maven or Gradle itself.

Every generated symbol has identity `(file_id, symbol_id)` and a `java_class_method` locator.

At the `http-binding-v1` boundary perform one transport attempt. Use no implicit redirects, no retries, no cookies, no implicit credentials, no default headers, and no decompression. Preserve ordered explicit headers and use only runtime secret handles. Do not claim execution from static generation.

Readable Java tests: one `LocalDate today = LocalDate.now()` per test, passed to helpers; `findById`, not `findAll().stream()`; `"A".repeat(N)` for a long uniform literal (`java_level` ≥ 11); no `checks.add` on a step that only prepares data; `assertAll` only in an end-to-end test, else plain `assertThat`.
