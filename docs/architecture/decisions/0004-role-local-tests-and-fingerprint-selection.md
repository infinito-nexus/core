# 0004: Role-local tests and fingerprint-based test selection 🧪

**Status:** accepted

> **Work:** TODO, in [140 - Role-local Test Layout](../../requirements/140-role-local-test-layout.md) and [141 - Fingerprint-based Test Selection with passledger](../../requirements/141-fingerprint-test-selection-with-passledger.md). The selector and ledger are built in [`passledger`](https://github.com/kevinveenbirkenbach/passledger).

## Context 🎯

Tests are filed by kind and language first and by owner last: `tests/unit/python/roles/<role>/…`, `tests/unit/php/roles/<role>/files/…`, `tests/integration/roles/<role>/…`, `tests/lint/ansible/roles/…`. A role's end-to-end tests already live in the role, under `roles/<role>/files/playwright/` and `roles/<role>/files/test/`. Measured on `feature/iam-profile-rbac`:

| Tree | Test files | Of those role-bound |
|---|---:|---:|
| `tests/unit/python` | 2112 | 1099 under `roles/`, about 80 more under `cli/`, `utils/` |
| `tests/unit/php` | 54 | 54 |
| `tests/unit/javascript` | 92 | 92 |
| `tests/integration` | 226 | 108 under `roles/` |
| `tests/lint` | 552 | 139 under `ansible/roles/` |

Three forces make this shape expensive:

- **Ownership is split.** Changing a role means editing up to five trees, and deleting a role leaves orphaned tests that only a lint notices.
- **Every local gate runs everything.** `make test` fans out to the four suites over the whole tree, although a typical change touches one role. Gate wall-clock is queue flow time for every agent.
- **The mapping from source to test is a path convention only.** [`test_mirrored_unit_tests.py`](../../../tests/lint/filesystem/test_mirrored_unit_tests.py) enforces `roles/<role>/files/<rel>` ↔ `tests/unit/<lang>/roles/<role>/files/<rel>`, but nothing records what else a test reads, so no tool can tell which tests a change can break.

## Decision ✅

### 1. A test that concerns one role lives in that role

```text
roles/<role>/tests/
├── unit/
│   ├── python/        mirrors the role tree: files/, filter_plugins/, library/, …
│   ├── php/
│   ├── javascript/
│   └── ruby/
├── integration/
│   └── python/
├── lint/
│   └── python/
└── e2e/
    ├── playwright/    was files/playwright/
    └── cli/           was files/test/
```

Kind comes first, language second, because the kind decides the runner budget and the gate a test belongs to, while the language only picks the interpreter.

A test belongs to a role if and only if everything it covers lies inside `roles/<role>/`. A test whose coverage spans several roles, or the repository as a whole, stays under the top-level `tests/<kind>/<lang>/`. A lint enforces both directions: no single-role test at the top level, no cross-role test inside a role.

### 2. Every executable file has a unit test in its own language

The existing mirror rule is retargeted, not replaced. `roles/<role>/files/<rel>` is tested by `roles/<role>/tests/unit/<lang>/files/<rel>` under the framework's naming convention:

| Source | Test | Runner |
|---|---|---|
| `*.py` | `test_<name>.py` | pytest |
| `*.php` | `<Name>Test.php` | PHPUnit |
| `*.js` | `<name>.test.js` | node:test |
| `*.rb` | `<name>_test.rb` | minitest |
| `*.sh` | `test_<name>.py` | pytest, subprocess |

The `nocheck: mirrored-unit-test` exemption stays, with its rule that a file carrying both a test and an exemption fails.

### 3. Every test declares what it covers

The mirrored path is the implicit coverage of a unit test. Anything else a test reads is declared in a header the selector parses without importing the test:

```python
# covers: roles/web-app-nextcloud/vars/main.yml
# covers: roles/web-app-nextcloud/templates/config/*.j2
```

A `covers:` value is a glob by default and a regular expression over the repository-relative path when prefixed with `re:`. It may name any file type, so a test that only checks Markdown or YAML content declares `covers: docs/**/*.md` or `covers: re:^roles/[^/]+/meta/.*\.yml$`.

PHP, JavaScript and Ruby use the same line in their comment syntax. `covers:` joins `nocheck:` as a directive comment, so the comment rule in [AGENTS.md](../../../AGENTS.md) lists it among the permitted kinds. For Python tests the selector adds the static import closure inside the repository, so a change to `module_utils/` or `plugins/` reaches every test importing it without a declaration. A lint fails a `covers:` line that matches no file.

### 4. A test runs again only when its fingerprint changes

```text
fingerprint(test) = sha256(
    global inputs   runner image digest, lockfiles, conftest.py chain,
                    tests/utils/**, scripts/tests/**, the selector itself
    test file       its git blob id
    covered files   mirrored source, covers: globs, Python import closure
)
```

Blob ids come from git: `git ls-files -s` for tracked, unchanged files at no hashing cost, `git hash-object --stdin-paths` for the dirty and untracked rest. Modification times are not used, because a checkout, a rebase or a second worktree rewrites them without changing content.

### 5. A local ledger records passes, never failures

The ledger is one SQLite table keyed by fingerprint:

```sql
CREATE TABLE passes (
    fingerprint TEXT PRIMARY KEY,
    test_path   TEXT NOT NULL,
    suite       TEXT NOT NULL,
    passed_at   TEXT NOT NULL,
    duration_s  REAL NOT NULL
);
```

After a run, the JUnit reports that [`run.sh`](../../../scripts/tests/code/run.sh) already writes to `build/test-reports/` are folded in: a test file whose cases all passed gets a row, any other gets none. A failure therefore needs no bookkeeping, it simply has no row and runs again. Because the key is content-addressed, a row stays true wherever the same content appears, in another branch or another worktree.

The ledger lives in the shared host cache at `/var/cache/infinito/core/cache/tests/ledger.sqlite3`, mounted into the test runner, so every clone and worktree on the host reads and writes the same passes.

### 6. CI runs everything, locally only what changed

```mermaid
flowchart TD
    A["make test"] --> B{"INFINITO_TEST_LEDGER"}
    B -->|"off (CI default)"| C["collect every test"]
    B -->|"on (local default)"| D["collect every test"]
    D --> E["fingerprint each test file at HEAD and at origin/main"]
    E --> P{"equal to origin/main and main CI green?"}
    P -->|yes| G["skip, report as cached"]
    P -->|no| F{"fingerprint in ledger?"}
    F -->|yes| G
    F -->|no| H["select"]
    C --> I["run pytest, PHPUnit, node:test, minitest"]
    H --> I
    I --> J["JUnit reports in build/test-reports"]
    J --> K{"ledger on?"}
    K -->|yes| L["record a pass row per all-green test file"]
    K -->|no| M["done"]
    L --> M
```

CI starts from no ledger and runs every test, so CI stays the proof for a change. `make test ledger=off` reproduces that locally. Selection only removes tests whose exact inputs already passed, so a local gate never reports green for content that has not passed somewhere on this host.

### 7. The selector and the ledger are a separate library

The mechanism knows nothing about Infinito.Nexus and ships as [`passledger`](https://github.com/kevinveenbirkenbach/passledger), a Python package built on the standard library only and published on PyPI. It runs no test itself:

| Command | Does |
|---|---|
| `passledger select` | prints the test files whose fingerprint has no pass row |
| `passledger record` | folds JUnit reports into the ledger |
| `passledger lint` | fails an executable file without a test and a `covers:` line that matches nothing |

The repository supplies the configuration: mirror rules per language, global inputs, the ledger path. Core pins `passledger` as a dev dependency in [`pyproject.toml`](../../../pyproject.toml) and calls it from [`run.sh`](../../../scripts/tests/code/run.sh) and the unit wrappers.

### Structure at a glance

```mermaid
flowchart LR
    subgraph role["roles/ROLE/"]
        SRC["files/, filter_plugins/, library/, templates/"]
        subgraph rt["tests/"]
            U["unit/LANG/"]
            I["integration/python/"]
            L["lint/python/"]
            E["e2e/playwright/, e2e/cli/"]
        end
    end
    subgraph top["tests/ (cross-role only)"]
        TU["unit/LANG/ for cli/, utils/, plugins/"]
        TI["integration/ for meta, ports, naming"]
        TL["lint/ repository-wide"]
    end
    SRC -- "mirror + covers:" --> U
    SRC -- "covers:" --> I
    SRC -- "covers:" --> L
    SEL["selector"] -- "fingerprint" --> LED[("ledger.sqlite3")]
    U --> SEL
    I --> SEL
    L --> SEL
    TU --> SEL
    TI --> SEL
    TL --> SEL
```

## Alternatives weighed ⚖️

- **pytest-testmon.** Derives dependencies from coverage data, so it needs no declarations. It covers Python only, misses YAML and Jinja inputs read as data, and its database is per checkout. Kept as a possible source for the Python import closure, not as the mechanism.
- **Turborepo, Nx, moon.** Hash declared input globs per task and replay a local cache, independent of language. Their unit is a task, not a test file, so per-file selection would need one task per role and suite, and none reads a coverage declaration from the test itself.
- **Bazel, Pants.** Cache test results by input digest per target, the same principle at full strength. They require build files across the repository and support PHP and Ruby poorly, which is a rebuild of the repository, not a test change.
- **Modification times as the key.** Free to read, but `git checkout` and `git worktree add` rewrite them, so they invalidate too much after a branch switch and cannot be shared between worktrees.
- **Recording failures as well.** Adds state that must be cleared and can mask a fixed test; absence of a pass row already means "run".
- **Language first (`tests/python/unit/`).** Groups by interpreter, but every gate and budget is per kind, so the runner configuration would repeat per language.

## Consequences ⚠️

- Pytest must collect from `roles/*/tests/` with `--import-mode=importlib`, because hyphenated role directories are not importable packages. Duplicate test basenames across roles become legal.
- The runner and the Playwright and CLI e2e loaders read from the new paths; [`roles/test-e2e-playwright`](../../../roles/test-e2e-playwright) and [`roles/test-e2e-cli`](../../../roles/test-e2e-cli) change with the move.
- Removing a role removes its tests with it.
- A repository-wide lint covers a glob over most of the tree and is therefore rarely skipped. That is correct, not a defect: its inputs did change.
- A missing `covers:` line on a test that reads an undeclared file is the one way selection can skip a test it should run. CI catches it on the next push; the lint on dangling `covers:` lines and the Python import closure narrow the window.

## Decisions taken 🗳️

Answered by the operator on 2026-12-06.

| # | Decision | Answer |
|---|---|---|
| D1 | Axis order inside `roles/<role>/tests/` | kind, then language |
| D2 | Which tests move into roles | every single-role test of every kind |
| D3 | How a test states what it covers | mirror convention plus `covers:` header plus Python import closure; `covers:` accepts globs and `re:` regular expressions over any file type |
| D4 | Fingerprint input | git blob ids; everything that differs from the main line is tested unless the ledger holds a pass for its fingerprint |
| D5 | Ledger location | shared host cache, mounted into the runner |
| D6 | Ledger granularity | per test file |
| D7 | Scope of the unit-test duty | `py`, `php`, `js`, `rb`, `sh` and script templates `*.<ext>.j2`, existing gaps on a shrink-only baseline |
| D8 | Migration order | selector first, then scripted `git mv` per kind |
| D9 | E2E location | move to `tests/e2e/{playwright,cli}/` |
| E1 | Existing tool or own library | own library: selector and ledger, independent of the runner |
| E2 | Where it lives | own repository, independent of Infinito.Nexus, usable by other software |
| E3 | Coverage notation | in-file `covers:` directive, matched by one regular expression over comment prefixes |
| E4 | Implementation language | Python, standard library only |
| E5 | Name | `passledger`, at `kevinveenbirkenbach/passledger`, tested through and integrated with `infinito-nexus/quality` |
| F1 | When the main line counts as proof | a test whose fingerprint at `HEAD` equals its fingerprint at the freshly merged `origin/main` is skipped only when the CI run of that main commit was green |
| F2 | Dependency between `passledger` and `infinito-nexus/quality` | both ways: `passledger` uses `quality` as a pinned dev dependency in its CI, `quality` uses `passledger` at runtime; `passledger` is released first |
| G1 | How the core change reaches `feature/iam-profile-rbac` | a side clone on the IAM head, delivered as patches to the line's owner |
| G2 | How `covers:` enters the comment rule of [AGENTS.md](../../../AGENTS.md) | category 3 becomes "Directive", listing `nocheck` and `covers` |
| G3 | How open branches survive the move | a hard cut without a freeze: the move lands, the lint forbidding the old locations is active at once, open branches resolve conflicts at their next merge |
| G4 | Licence of `passledger` | MIT |
