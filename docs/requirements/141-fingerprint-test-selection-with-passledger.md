# 141 - Fingerprint-based Test Selection with passledger

## User Story

As an agent or contributor waiting for a local gate, I want `make test` to run only the test files whose inputs changed since they last passed, while CI keeps running every test, so that a gate on a one-role change costs minutes instead of the whole suite and the queue moves faster.

## Context (2026-12-06)

- Every local `make test` runs the four suites over the whole tree (`Makefile`, targets `test`, `test-unit`, `test-integration`, `test-lint`, `test-external`). Nothing records which test passed on which content.
- `scripts/tests/code/run.sh` writes `build/test-reports/${INFINITO_TEST_TYPE}.xml`, `scripts/tests/unit/php.sh` passes `--log-junit`, and `scripts/tests/unit/ruby.sh` loads `tests/utils/minitest_junit.rb`: every unit runner already emits JUnit XML.
- `utils/tests/pytest/longest_first.py` orders `loadscope` scopes by the durations of the previous JUnit report, so a report of a selected subset loses the durations of every skipped file.
- The test runner container mounts the worktree roots only (`infinito_test_runner_up` in `scripts/tests/runner/lib.sh`); the host cache `/var/cache/infinito/core/cache` is in the sandbox `allowWrite` but not mounted.
- Existing tools were weighed in [ADR 0004](../architecture/decisions/0004-role-local-tests-and-fingerprint-selection.md): Turborepo, Nx and moon select per task, Bazel and Pants need build files across the repository, pytest-testmon covers Python only.

## Decisions (operator-confirmed 2026-12-06; do not re-litigate)

1. **Own library `passledger`, independent of the runner and of Infinito.Nexus.** It selects and records, it never runs a test. Repository `kevinveenbirkenbach/passledger`, MIT, Python standard library only, Python 3.11 or newer, published on PyPI. Rejected: Turborepo, Nx, moon, Bazel, Pants, pytest-testmon (see ADR 0004).
2. **Coverage notation.** The mirrored source is implicit; further inputs are declared as `covers:` directives in the test's comment syntax, found by one regular expression over comment prefixes. A value is a glob, or a regular expression over the repository-relative path when prefixed `re:`, over any file type including `*.md`. For Python tests the static import closure inside the repository is added. Rejected: annotation only, convention only, coverage tracing.
3. **Fingerprint from git blob ids.** `git ls-files -s` for tracked unchanged files, `git hash-object --stdin-paths` for dirty and untracked ones; modification times are never read. Global inputs (runner image digest, lockfiles, the `conftest.py` chain, `tests/utils/**`, `scripts/tests/**`, the `passledger` version) enter every fingerprint.
4. **Main as proof only when its CI was green.** Before a gate, fresh `origin/main` is merged. A test whose fingerprint at `HEAD` equals its fingerprint at `origin/main` is skipped only when the CI run of that main commit was green; otherwise, and for every differing fingerprint, it runs unless the ledger holds a pass for it. Rejected: trusting main unconditionally, ledger only, the parent line as base.
5. **Ledger of passes only, per test file, in the shared host cache.** SQLite at `/var/cache/infinito/core/cache/tests/ledger.sqlite3`, mounted into the runner; a failure leaves no row. Rejected: per-test-case rows, per-role rows, a per-worktree ledger under `build/`, stamp files.
6. **CI runs everything.** `INFINITO_TEST_LEDGER=off` is the CI default and `make test ledger=off` reproduces it locally.
7. **`covers:` is a directive comment.** Category 3 of the comment rule in `AGENTS.md` becomes "Directive" and lists `covers:` beside `nocheck:`. Rejected: a fourth category.
8. **`passledger` depends on `infinito-nexus/quality` only through a dev dependency.** `passledger` runs `quality` as a pinned dev dependency in its CI; `quality` does not use `passledger`. Changes to `quality` are ordered from the Quality agent, its owner.
9. **Delivery as patches on the IAM head to Stage 2.0**, from the side clone `feature/tests-role-local-passledger`. Rejected: an own pushed branch.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 ADR 0004 + requirements 140, 141"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
        P2 -- "🤖 yes" --> P3["🔑 Operator: GitHub repo, allowWrite path, PyPI trusted publisher"]
    end
    P3 --> A1
    subgraph A["📚 A · passledger library"]
        A1["🧩 fingerprint, covers parser, ledger, select, record, lint, prune"] --> A2{"🧪 own unit tests + quality checks green?"}
        A2 -- "🔴 no: fix" --> A1
        A2 -- "🟢 yes" --> AF{"💬 Operator feedback on CLI and config?"}
        AF -- "✏️ changes" --> A1
        AF -- "👍 fits" --> A3["🏷️ Operator release row: tag + PyPI publish"]
    end
    A3 --> B1
    subgraph B["🔗 B · core integration"]
        B1["📌 Pin passledger, [tool.passledger] config"] --> B2["🔧 run.sh and unit wrappers: select, run, record"]
        B2 --> B3["💾 Ledger dir mounted into the runner"]
        B3 --> B4["📝 AGENTS.md directive rule, comment lint accepts covers:"]
        B4 --> B5{"🧪 make test twice: second run selects nothing?"}
        B5 -- "🔴 no: fix" --> B2
    end
    B5 -- "🟢 yes" --> R1["📦 Requirement 140: move"]
    R1 --> D1
    subgraph D["🏁 D · Hand-over"]
        D1["🧹 kvb-code-clean, review, make quality-high via queue"] --> D2["📨 Patch bundle to Stage 2.0 by radio call"]
    end
```

## Acceptance Criteria

### passledger library

- [x] `https://github.com/kevinveenbirkenbach/passledger` exists with an MIT `LICENSE`, and `pyproject.toml` declares no runtime dependency and `requires-python = ">=3.11"`.
- [x] `passledger select` prints the repository-relative paths of the test files to run, one per line, and nothing else on stdout.
- [x] `passledger record <junit.xml>...` writes one row per test file whose test cases all passed and none for a file with a failed, errored or skipped case.
- [x] `passledger lint` exits non-zero for an executable file without a mapped test and for a `covers:` value that matches no file, naming each offender.
- [x] `passledger prune --older-than 30d` deletes pass rows older than 30 days.
- [x] The `covers:` parser recognises the prefixes `#`, `//`, `--`, `;`, `*`, `{#` and `<!--`, a glob value and a `re:` value.
- [x] The fingerprint changes when the test file, a mirrored source, a `covers:` match, a file in the Python import closure or a global input changes, and stays equal after `git checkout` of another branch and back.
- [x] The configuration is read from `[tool.passledger]` in the consuming repository's `pyproject.toml`: mirror rules per language, global inputs, ledger path, base ref and the base-proof command.
- [x] The CI of `passledger` runs the checks of `infinito-nexus/quality` through its reusable workflow pinned by commit and is green on the released tag (`v0.5.0`, run 50615968294).
- [x] Version `0.1.1`, the first release, is installable with `pip install passledger==0.1.1`; core pins the current release.

### core integration

- [x] `pyproject.toml` pins `passledger` as a dev dependency and holds a `[tool.passledger]` table.
- [x] `scripts/tests/code/run.sh` passes only the selected files to pytest when `INFINITO_TEST_LEDGER` is on and records the JUnit report afterwards; with it off it collects as before.
- [x] `scripts/tests/unit/php.sh`, `scripts/tests/unit/javascript.sh` and `scripts/tests/unit/ruby.sh` do the same for their runner.
- [x] The CI test job runs `make test` with `ledger=off`, which exports `INFINITO_TEST_LEDGER=false`, and its report holds every test: all 21944 unit tests in run 51056664697.
- [ ] `/var/cache/infinito/core/cache/tests/` is mounted into the test runner at the same path, and two worktrees on the host read each other's pass rows.
- [ ] A run with no change since the last green run selects only the always-run test files (an `always-` fingerprint: an import closure `passledger` cannot resolve statically), and its wall-clock is logged next to the full run's in `/tmp/` for comparison.
- [ ] After a change to one role file, the selected files are that role's tests (the role default makes `roles/<role>/**` an input of each), the tests whose `covers:` line, default rule, mirror rule or Python import closure reach the file, and the always-run files; no test of another role is selected. Since [148](148-faster-and-more-specific-test-selection-with-passledger.md) the unit suite requires `covers:`, so a test outside the roles is no longer selected for every role change.
- [x] A test that failed is selected on the next run although nothing changed.
- [x] A test unchanged against `origin/main` is skipped when the CI run of that main commit is green, and selected when that run is red or missing.
- [x] `utils/tests/pytest/longest_first.py` still has a duration for every test file after a selected run.
- [x] `AGENTS.md` category 3 reads "Directive" and lists `# covers:`; the comment lint accepts a `covers:` line and still rejects a plain narrating comment.

### Hand-over

- [ ] `make quality-high` is green on the exact branch head, run through `queue.py hold`.
- [x] Stage 2.0 confirmed by radio that the patch bundle is on `feature/iam-profile-rbac`; that line reached `main` through pull request 2006 (merge `508fc5ab`).

### Tests

- **Unit**
  - [x] `passledger` has a test per command: `select` against a fixture git repository with one changed and one unchanged test, `record` against a JUnit file with one passing and one failing test file, `lint` against a fixture with one untested file and one dangling `covers:`, `prune` against rows of two ages.
  - [x] `passledger` has a test that the fingerprint is equal across a checkout round trip and differs after a one-byte change of a covered file.
  - [x] core has a test that `run.sh` builds the pytest target list from `passledger select` output when the ledger is on and from the suite directory when it is off.
- **Integration**
  - [ ] Two consecutive `make test-unit` runs on an unchanged branch: the second selects only the always-run files and is green.
  - [ ] A one-line change in one role file followed by `make test-unit` selects that role's tests, the tests whose `covers:`, default rule or import closure reach the file and the always-run files, and no test of another role.
- **E2E**
  - n/a: selection changes which unit, integration and lint tests run locally; e2e tests are deploy-based and stay outside the ledger.
