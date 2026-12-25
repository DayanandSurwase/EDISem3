# Dataset field guide

The file `change_test_records.csv` is intentionally empty except for its header. Add one row for each candidate test considered for each code change. Quote CSV values when they contain commas. Leave unavailable measurements blank. Do not invent values to fill a row.

| Column | Meaning | Example source |
| --- | --- | --- |
| `repo_id` | Stable anonymized identifier for the analyzed repository | Local collection config |
| `change_id` | Commit or change identifier, consistent across every test row for that change | Git commit SHA or internal ID |
| `change_timestamp` | Time of the change, in ISO 8601 UTC | Git commit metadata |
| `test_id` | Stable identifier for one test case or test command | Test framework discovery |
| `changed_files_count` | Number of files changed in this change | Git diff |
| `lines_added` | Added lines in the change | Git diff |
| `lines_deleted` | Deleted lines in the change | Git diff |
| `base_coverage_overlap_pct` | Percent of changed code that existed in the base revision and was covered by this test in baseline coverage; new/unmapped lines stay blank | Baseline coverage report |
| `dependency_distance` | Shortest dependency/call graph distance from changed code to the test; `-1` means explicitly no path | Static analysis |
| `prior_test_runs` | Number of prior recorded runs for this test before the change | Test history |
| `prior_test_failures` | Number of those prior runs that failed, before the change | Test history |
| `prior_test_duration_ms` | Median duration over prior runs, before the change | Test history |
| `static_import_overlap_pct` | Heuristic estimate of whether test imports match changed Python modules; this is only a static hint, not measured coverage | Python AST import scan |
| `label` | `relevant`, `not_relevant`, or `unknown` | Coverage, known regression test, mutation result, or reviewed evidence |
| `label_source` | Short code for the source supporting the label | `coverage`, `regression_test`, `mutation`, `manual_review`, or `unknown` |
| `label_notes` | Short explanation of evidence, without secrets or private code | Human review note |

`label_source` and `label_notes` are audit fields, not model features. Do not use values collected after a test run to predict whether that same test should have been selected. In particular, the test's outcome for the current change is not an input feature.

The automated starter collector labels `relevant` when the test executed a changed executable Python line in the target revision, `not_relevant` when it ran but executed none of those lines, and `unknown` when the test or changed-line coverage could not be measured. It leaves `base_coverage_overlap_pct`, `dependency_distance`, and prior-history fields blank because this collector does not measure them. Changes that only delete source lines are skipped because no target-side changed lines remain to measure. This is a direct-coverage target. It does not claim that a test detects a bug or captures all indirect impact.

The initial automated pilot is saved separately as `itsdangerous_pilot_records.csv`. Its label counts and limitations are documented in `../README.md`. The header-only `change_test_records.csv` remains the manual collection ledger.
