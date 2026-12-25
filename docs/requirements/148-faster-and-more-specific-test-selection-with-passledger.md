# 148 - Faster and More Specific Test Selection with passledger

## User Story

As an agent or contributor waiting for a local gate, I want `passledger select` to finish in seconds instead of minutes and to select only the test files whose inputs really changed, from general rules in `pyproject.toml` plus individual `covers:` lines per test file, so that a small change runs only the tests it can break and the gate queue moves faster.

## Context (2026-12-13)

- [Requirement 141](141-fingerprint-test-selection-with-passledger.md) brought `passledger` into core; core pins `passledger==0.1.2`.
- A cProfile run of `passledger select --suite unit` on core (1906 test files) took 746 s under the profiler. Parsing cost 3.3 s (0.45 %). The time went into `ImportGraph._scan`, which ran 11373 times for 3837 parsed files: once per file and extra import base, with several AST walks each (53 million `ast.walk` steps). Module resolution was not memoized either (180 000 `_module_files` calls, 7.3 million `Tree.resolve` calls).
- After the unit test cleanup, 963 of 1928 Python unit test files have the default inputs `**`, so any change selects them. Core uses `covers:` in no file, and 404 of 1906 unit test files carry an `always-` fingerprint.
- Two skeptic rounds checked the design and refuted five alternatives:
  - A persistent parse cache keyed by git blob id: an edit during `select`, symlinks and clean filters poison it, and SQLite writes during `select` lock.
  - A plan cache: it misses ignored modules on disk, the Python version and the ledger state.
  - Plain audit-hook recording: it misses `os.stat` calls, reads inside subprocesses, reads hidden by per-process caches and source loads behind a warm `.pyc` cache.
  - `--` as the reason separator: it is illegal inside XML comments.
  - A second `covers:` parser inside Quality.

## Decisions (operator-confirmed 2026-12-13; do not re-litigate)

1. **Speed: one AST walk per file and a memo per run.** Facts that depend on a file's source alone are collected in one walk. Module resolution is memoized for the run. No cache outlives the run. Rejected: a persistent parse cache, a plan cache.
2. **Precision: spike first, then a proposal recorder.** A spike on core's history decides whether the recorder is built. The recorder only proposes `covers:` lines for tests whose inputs are every file. Role and other narrower default rules stay. Proposals are reviewed in the diff, and a scheduled job reports drift. Recording only generates declarations and selection stays static, so decision 2 of requirement 141 holds. Rejected: directory rules only, automatic recording on every pull request. The spike gave a go (decision 8488333495cc44f8, 2026-12-13): with an allowlist of library probes that read no repository file, the median non-`always-` unit selection on core main's last 50 commits shrinks from 591.5 to 129 files (78.2 %); without it, 311.5 (47.3 %).
3. **Enforcement: Quality runs `passledger lint` through an adapter.** There is one parser. Quality takes no package dependency on `passledger`, so decision 8 of requirement 141 holds. The Quality agent designs the adapter. Rejected: a separate Quality rule with its own parser; `passledger lint` without Quality.
4. **The test file stays the unit of selection.** Files that mix unrelated concerns are split. Rejected: selection per test case.
5. **The parked hardening ships in the same release.** These are the open follow-ups from the 0.1.1 audit rounds.
6. **Delivery as in requirement 141, decision 9.** The library goes through its own gated and reviewed main and an operator release. Core changes go as patches on the IAM head to Stage 2.0.
7. **No test covers only itself (operator 2026-12-16).** A test file and its import closure always count, so a `covers:` line naming only its own test says nothing. `passledger lint` fails such a line, also when globs, `re:` values or links match only the test, unless a `self-exempt` expression matches the test text. A test that read nothing beyond its imports is proposed the repository modules it imports instead. Rejected: accepting self-only lines as "reads nothing".

## Approach

```mermaid
flowchart TD
    P1["📋 Requirement 148 approved"] --> A1
    subgraph A["⚡ A · Speed"]
        A1["🧩 One AST walk per file, memo per run"] --> A2{"🧪 Differential test + core comparison equal?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> S1
    subgraph S["🔬 S · Spike"]
        S1["🎙️ Prototype recorder + replay of 50 main commits"] --> S2{"📉 Median non-always unit selection -30 %?"}
    end
    S2 -- "✅ go" --> B1
    S2 -- "⛔ no go: card to operator" --> C1
    subgraph B["🎙️ B · Recorder"]
        B1["passledger observe: proposals, unrecordable reasons"] --> B2["👀 Proposals reviewed on core"]
    end
    B2 --> C1
    subgraph C["🛡️ C · Enforcement + hardening"]
        C1["covers: reason:, require-covers, strict keys"] --> C2["🔧 Parked hardening items"]
        C2 --> C3["🔌 Quality adapter (Quality agent)"]
    end
    C3 --> R1["🏷️ Gate, review, audit, operator release row"]
    R1 --> D1
    subgraph D["🔗 D · Core adoption"]
        D1["📌 Pin, runner arguments, covers, require-covers"] --> D2["📨 Patches to Stage 2.0"]
    end
```

## Acceptance Criteria

### Speed

- [x] `ImportGraph` walks each parsed file's AST once per run and keeps every fact that depends on the source alone: import statements, `pytest_plugins`, plain assignments, a module `__getattr__`, import-path changes and mentions.
- [x] Resolution against the extra bases, `_basedirs` and the missing-file branch still run on every call.
- [x] Module resolution, `Tree.resolve`, binary lookups and disk-only lookups are memoized in plain dictionaries on the `ImportGraph` and `Tree` instances. Nothing of it outlives one `select` or `record` run, and the worktree and base sides never share a memo.
- [ ] A differential test compares the 0.1.2 `ImportGraph` with the new one. It runs on the same worktree `Tree` and on the base `Tree` from `commit_blobs`, over fixture repositories with a conftest, `pytest_plugins`, a star import, a root `__init__.py`, symlinks and binary modules. It asserts equal `direct`, `closure`, `unparsed` and `Inputs.of` results.
  - Superseded (operator decision ff68a0d4): since 0.2.0 links, generated sources, the environment and the pytest configuration are inputs on purpose, so equality with 0.1.2 no longer holds; `tests/test_imports.py` compares a warm graph with a fresh one per query instead.
- [x] The same comparison over every Python file of core's IAM tree finds no difference (passledger commit `5f7adb1`).
  - Superseded (operator decision ff68a0d4): see the differential test above.
- [x] For every core suite, the plan JSON of `select` before and after the change is identical once the `always-` tokens are masked (all seven suites, passledger commit `5f7adb1`).
  - Superseded (operator decision ff68a0d4): see the differential test above.
- [x] On the same host, `passledger select --suite unit` on core's IAM tree takes at most a quarter of the 0.1.2 wall time. Both runs are logged side by side.

### Spike

- [x] A spike script on the library API replays core's last 50 first-parent main commits in a scratch clone. For each commit it computes the unit selection from `git diff --name-only C^1 C`, once without and once with the proposed `covers:` lines. It uses neither `plan`, nor the base proof, nor the ledger.
- [x] Per commit and as medians, the spike reports the selected unit test files with and without proposals. It reports them over all files and over the files without an `always-` fingerprint. It also lists the non-role unit test files marked unrecordable, each with its reason.
- [x] The result goes to the operator as a Match card. Go means the median selection of non-`always-` unit test files shrinks by at least 30 %. Without a go, the Recorder section and the `covers:` criteria of the Core adoption section are dropped.

### Recorder (after a go)

- [x] `passledger observe --suite <suite> [paths]` runs each test file in its own fresh interpreter. It passes the suite's configured runner arguments plus `-p passledger.observe -p no:xdist -p no:cacheprovider`, with an empty fresh `PYTHONPYCACHEPREFIX` and `PYTHONDONTWRITEBYTECODE=1`.
- [x] It counts file opens, directory listings and `os.stat`, `os.lstat`, `os.access` and `os.readlink` calls only while a repository frame is on the stack. It resolves relative paths at the time of the event, so a test that changes directory is recorded correctly.
- [x] It maps a `.pyc` open to its source with `importlib.util.source_from_cache`. It widens a listing of directory `D` to `D/**` and a missing path to its parent directory's `/**`.
- [x] It ignores writes, global inputs, conftests, files of the static import closure and git-ignored paths.
- [x] A test file is reported as unrecordable, with its reason and without a proposal, when it starts a process, connects to SQLite, uses `ctypes` or `lxml`, opens a path it cannot resolve, maps a `.pyc` to no source, or has a skipped or xfailed case.
- [x] A fixed allowlist of library probes that read no repository file does not make a file unrecordable: ansible-core's `ctypes.util.find_library` and the `ldconfig` it starts, `uuid.getnode` and the `ip` or `ifconfig` it starts, and the libselinux load through `ctypes`. An entry matches the library frame that starts the probe, never a test or repository frame, and the report counts each ignored probe.
- [x] `observe` proposes `covers:` lines only for test files whose effective inputs select every file, and writes them into the files only with `--write`. It never replaces a role default or any other narrower default rule.
- [x] `observe --check` exits non-zero when an observed read lies outside a test file's declared inputs, and prints the line that would fix it.
- [x] The README states that `covers:` precision is only safe where CI runs every test or runs `observe --check`.

### Enforcement

- [x] A `covers:` line may end in `reason: <text>`. The values stop at the `reason:` token in every comment syntax the directive accepts. An XML file holding `<!-- covers: x reason: y -->` still parses.
- [x] A per-suite key `require-covers = true` makes `passledger lint` fail every test file of that suite whose effective inputs select every file, unless it has a `covers:` line with a `reason:`. Effective inputs are the default rule or `covers:`, without the import closure and the global inputs. A mirror rule counts only together with a narrower default or `covers:`.
- [x] "Selects every file" is judged on the real file set with a check that stops at the first unmatched file, memoized per distinct tuple of values. `passledger lint` over all core suites finishes within 30 s.
- [x] An unknown key in `[tool.passledger]` or in a suite table fails the configuration with exit status 2 and names the key.
- [x] `passledger lint` fails a test file whose `covers:` values match nothing beyond the test's own inputs (its path, the links it passes and the file it reaches), unless the `self-exempt` expression matches its text; `observe` proposes such a test the repository modules its own import statements name.
- [x] Quality runs `passledger lint` through an adapter when the checked repository has a `[tool.passledger]` table, and reports its findings as Quality findings. Quality's package metadata names no dependency on `passledger`.

### Hardening

- [x] A looping or unreadable symlink in a listed directory is skipped per entry instead of failing `select` with exit status 2.
- [x] An ignored Python source on disk, such as a generated `_version.py`, is hashed and parsed by content like an untracked file and no longer forces always-run.
- [x] In-repository `PYTHONPATH` entries are import bases, and the repository-relative form of `PYTHONPATH` and `PYTEST_ADDOPTS` is salted by default.
- [x] The pytest configuration file pytest actually uses is an input of every Python test.
- [x] `passledger lint` reports a default rule whose expanded inputs match no file for a test it applies to.
- [ ] Every other open follow-up of the 0.1.1 audit rounds is fixed or stays a README limit, and the release notes list it.

### Release

- [x] The CI of `passledger`, with the pinned Quality checks, is green on the release tag.
- [x] The audit attestation for the release range passes.
- [x] The release, bumped by the changelog rule, is installable from PyPI.

### Core adoption

- [x] `pyproject.toml` pins the new `passledger`, and the unit suite's table declares the runner arguments `scripts/tests/code/run.sh` passes to pytest.
- [x] After a go, the reviewed `covers:` proposals for non-role unit test files are committed. Every remaining non-role unit test file whose inputs are every file carries `# covers: ** reason: <why>`.
- [x] `require-covers = true` is set for the unit suite, and `passledger lint` is green on core.
- [x] After a go, `make test-observe-unit observe=check` runs `passledger observe --check` for the unit suite in the shared test runner and fails on a read outside the declared inputs, naming the fix.
- [ ] A scheduled run of that check follows once Quality honours the repository's actionlint runner labels (operator decision 2f426b82, 2026-12-17): `.github/workflows` holds its limit of 40 files, so it needs a way that adds no file there.
- [ ] After a one-line change in a non-role module, `make test-unit` with the ledger on selects the `always-` files plus the test files whose `covers:`, default rule or import closure reach the module, and no role test. The count is logged next to the count 0.1.2 selects for the same change.
- [ ] Each unit test file the recorder widens to `**` because of a minority of its cases is split, so that the remaining cases get narrower `covers:`. The pull request lists the splits.

### Hand-over

- [ ] `make quality-high` is green on the exact sidetree head, run through `queue.py hold`.
- [x] Stage 2.0 confirmed by radio that the core patches are on `feature/iam-profile-rbac`.

### Tests

- **Unit**
  - [ ] `passledger` has the differential `ImportGraph` test of the Speed section.
    - Superseded (operator decision ff68a0d4): see the differential test of the Speed section.
  - [x] `passledger` has a test per recorder rule: a `.pyc` mapped to its source, a changed directory, a widened listing, an event without a repository frame ignored, and each unrecordable class.
  - [x] `passledger` has grammar tests for `reason:` in every accepted comment syntax, including an XML file that still parses.
  - [x] `passledger` has `require-covers` tests for a mirror, for `**`, `**/*`, `re:.*` and `re:^` counting as every file, for a reasoned `covers: **`, and for an unknown key.
- **Integration**
  - [x] `passledger observe` on a fixture repository proposes the source of a module that a test loads by path while a warm `.pyc` cache exists.
  - [x] The spike script runs on a fixture repository with three commits and reports both medians.
- **E2E**
  - n/a: selection decides which unit, integration and lint tests run locally; deploy-based end-to-end tests stay outside the ledger.
