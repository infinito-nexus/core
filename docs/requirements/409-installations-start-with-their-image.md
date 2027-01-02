# 409 - Every Installation Starts as Soon as Its Image Is Ready

## User Story

As the operator of the project, I want each test installation to start as soon as the image of its own distribution is ready, so that a pull request gets its answer hours earlier and no free runner waits.

## Context (measured on 2027-01-01)

- Every installation waits for lint, for all tests and for the images of every distribution ([call-orchestrator.yml](../../.github/workflows/call-orchestrator.yml)).
- In the runs of the pull requests 5223 and 5374 the images were ready after 11 to 13 minutes. The integration test still ran after 27 to 31 minutes, so no installation had started and 28 of 500 runner places were busy.

## Decisions (operator)

- 2026-12-31: an installation starts as soon as the image of its own distribution is ready. Runs of one commit are kept apart by their concurrency group.
- 2026-12-26: no check is lost for speed.

## Acceptance Criteria

- [ ] An installation waits for the image of its own distribution and architecture only. A test of the workflow graph proves it with a slow second distribution (`test_a_slow_second_distribution_holds_back_its_own_rows_only` and `test_the_other_architecture_does_not_count` in `tests/integration/meta/workflows/test_installation_waits_for_its_own_image.py`; `test_the_first_batches_wait_for_no_check_and_no_image` in `tests/integration/meta/workflows/test_batches_side_by_side.py` for the graph). Open: batches 1 to 5 in line also wait for the batch before them.
- [ ] An installation does not wait for lint or tests. The pull request stays red until lint, tests and every installation are green.
- [x] A red lint or a red unit test ends the installations of the same commit that have not started yet, so a broken commit does not fill the runners (`test_a_red_lint_ends_every_installation`, `test_only_the_unit_and_the_lint_suite_end_installations` and the control `test_nothing_ends_while_every_check_is_green` in `tests/integration/meta/workflows/test_red_check_ends_waiting_installations.py`).
- [x] The integration test runs in parts side by side; together they hold every test of today (the test compares both lists: `test_the_parts_hold_every_file_of_the_suite_once` in `tests/integration/scripts/tests/code/test_run_parts.py`; `test_the_legs_run_every_suite_of_make_test_once` and its control in `tests/integration/meta/workflows/test_test_matrix_covers_make_test.py`).
- [ ] A new commit on a branch cancels the run of the commit before it, and two runs of different commits never share a concurrency group.
- [ ] No run exceeds the limit of 500 places; waiting installations stay in the queue and are not lost.
- [ ] A measured run of ten roles starts its first installation within 15 minutes.
- [ ] [pipeline.md](../contributing/artefact/git/pipeline.md) describes the order.

### Tests

- Unit: the selection of the image per row, and the cancelled rows after a red lint, each with a negative control.
- Integration: the graph of the workflows, the parts of the integration test against the whole list.
- On GitHub: one run with two distributions, one of them delayed.
