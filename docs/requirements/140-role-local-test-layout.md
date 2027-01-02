# 140 - Role-local Test Layout

## User Story

As a contributor changing one role, I want every test that concerns only that role to live inside the role, ordered by kind and then by language, so that a role carries, moves and loses its tests as one unit and nobody has to search five trees for them.

## Context (2026-12-06)

- Role-bound tests are filed under the top-level `tests/` by kind and language first: 1099 files in `tests/unit/python/roles/`, 54 in `tests/unit/php/roles/`, 92 in `tests/unit/javascript/roles/`, the role-named folders of `tests/integration/roles/` (for example `web-app-keycloak/`, `svc-net-tor/`, `sys-svc-certs/`), and `tests/unit/ruby/roles/`.
- End-to-end tests already live in the role, at `roles/<role>/files/playwright/` and `roles/<role>/files/test/`, read by `roles/test-e2e-playwright/tasks/02_run_one.yml`, `roles/test-e2e-cli/tasks/run_one.yml`, and `scripts/tests/e2e/rerun-spec.sh`.
- `tests/lint/filesystem/test_mirrored_unit_tests.py` enforces `roles/<role>/files/<rel>` ↔ `tests/unit/<lang>/roles/<role>/files/<rel>` with the `nocheck: mirrored-unit-test` exemption.
- `scripts/tests/code/run.sh` collects `tests/${INFINITO_TEST_TYPE}` only, with `--import-mode=importlib` and `consider_namespace_packages=true` already set; `scripts/tests/unit/javascript.sh` and `scripts/tests/unit/ruby.sh` hard-code `tests/unit/<lang>`, `scripts/tests/unit/php.sh` relies on the PHPUnit configuration.
- The decision record is [ADR 0004](../architecture/decisions/0004-role-local-tests-and-fingerprint-selection.md).

## Decisions (operator-confirmed 2026-12-06; do not re-litigate)

1. **Kind, then language.** `roles/<role>/tests/{unit,integration,lint,e2e}/<lang>/`. Rejected: language first, because gates and budgets are per kind; flat with name suffixes, because runners would filter by name and the folder lint fires early.
2. **Every single-role test moves, of every kind.** A test belongs to the role whose folder under `tests/` holds it; `covers:` values in other roles are dependencies on their interfaces and do not keep it under `tests/` (operator pick on decision 8cc937eb, 2026-12-20). Python shared by several roles moves out of one role's `files/` under [160](160-shared-role-code-in-one-module.md). Cross-role tests (`tests/integration/roles/meta/`, `naming/`, `when/`, repository lints) stay under `tests/`. Rejected: unit tests only, and unit plus integration with lints kept central, because both leave ownership split.
3. **Unit-test duty for `py`, `php`, `js`, `rb`, `sh` and script templates `*.<ext>.j2`, existing gaps on a shrink-only baseline.** Shell is tested through pytest with a subprocess. Rejected: excluding templates, a hard fail without baseline, bats for shell.
4. **E2E moves to `tests/e2e/playwright/` and `tests/e2e/cli/`.** Rejected: keeping them under `files/`, which splits a role's tests across two places.
5. **Selector first, then `git mv` per kind.** The move lands after [141](141-fingerprint-test-selection-with-passledger.md) is integrated. Rejected: moving first, role by role, big bang in one commit.
6. **Hard cut without a freeze, guarded by permanent layout tests written first.** The move lands and the lints are active at once; open branches resolve their conflicts at their next merge. A test another branch adds at an old location after the move raises no git conflict, so permanent lints catch it and name the new path (operator pick on decision 8f3690e7, 2026-12-20). The lints cover every rule that stays fast: old locations, also in the Python package spelling of a role (`web_app_keycloak`), the kind and language grammar below `roles/<role>/tests/`, and references to old paths, also as a glob over every language (`tests/unit/*/roles/<role>/**`). A `covers:` line naming another role is no finding, since decision 2 counts it as a dependency on that role's interface. Only the relocate tool, which carries open branches across the move, is removed by 2027-03-20 ([#4424](https://github.com/infinito-nexus/core/issues/4424)). Rejected: a transition period collecting both locations, a freeze window, transition lints removed after a deadline.
7. **Delivery as one collective pull request against `main`.** Work happens in the side clone `feature/tests-role-local` on `main`; one commit per step (layout tests, move, runners, lints) keeps the review and `git log --follow` readable (operator pick on decision fd738b2a, 2026-12-20). Rejected: patches to Stage 2.0 on the IAM head, which reached `main`; one pull request per kind.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 ADR 0004 + requirements 140, 141"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> S1
    subgraph S["🔗 1 · Selector integrated (requirement 141)"]
        S1["⏳ 141 phases A-C green"]
    end
    S1 --> M1
    subgraph M["📦 2 · Move"]
        M1["🧮 Move script classifies every test file"] --> M2["🚚 git mv per kind: unit, integration, lint, e2e"]
        M2 --> M3["🔧 Runners collect roles/*/tests and tests/"]
        M3 --> M4["🎭 E2E loaders read tests/e2e/"]
        M4 --> M5{"🧪 make test green?"}
        M5 -- "🔴 no: fix" --> M3
    end
    M5 -- "🟢 yes" --> L1
    subgraph L["📏 3 · Lints"]
        L1["🪞 Mirror lint targets roles/*/tests/unit"] --> L2["🚧 Layout lint: no single-role test under tests/, no cross-role test in a role"]
        L2 --> L3["🧾 Unit-test duty incl. *.ext.j2 with shrink-only baseline"]
        L3 --> L4{"🧪 make test-lint green?"}
        L4 -- "🔴 no: fix" --> L1
        L4 -- "🟢 yes" --> LF{"💬 Operator feedback?"}
        LF -- "✏️ changes" --> L1
    end
    LF -- "👍 fits" --> D1
    subgraph D["🏁 4 · Hand-over"]
        D1["🧹 kvb-code-clean, review, make quality-high via queue"] --> D2["📨 One collective pull request against main"]
        D2 --> D3["📢 Newsletter to all agents: old test paths are gone"]
    end
```

## Acceptance Criteria

### Layout

- [x] `find tests -path '*/roles/<role>/*'` matches no file for any directory name that exists under `roles/`, nor for its Python package spelling.
- [x] Every file formerly under `tests/unit/<lang>/roles/<role>/<rel>` exists at `roles/<role>/tests/unit/<lang>/<rel>`, and `git log --follow` on a sample of three moved files shows their history before the move.
- [x] Every role-named folder of `tests/integration/roles/` exists at `roles/<role>/tests/integration/python/`; `tests/integration/roles/` keeps only cross-role folders.
- [x] `roles/<role>/files/playwright/` and `roles/<role>/files/test/` no longer exist for any role; their content lives at `roles/<role>/tests/e2e/playwright/` and `roles/<role>/tests/e2e/cli/`.
- [x] The move script is a tracked file, classifies a test by the role segment of its path, and a unit test proves it leaves a cross-role folder such as `tests/integration/roles/meta/` in place.

### Runners

- [x] `scripts/tests/code/run.sh` collects `tests/<kind>` and every `roles/*/tests/<kind>/python` for the suite it runs, and every test that ran before the move runs after it. The JUnit reports of run 51046231615 (old layout) and run 51056664697 (this branch), compared test by test: 21900 unit and 3280 integration tests are all still there, beside 44 and 2 new ones.
- [x] `scripts/tests/unit/php.sh`, `scripts/tests/unit/javascript.sh` and `scripts/tests/unit/ruby.sh` collect from `roles/*/tests/unit/<lang>` as well; each suite reports the same tests before and after the move: 467 PHP, 634 JavaScript and 160 Ruby in the same two runs.
- [x] `roles/test-e2e-playwright` and `roles/test-e2e-cli` read the specs from `tests/e2e/playwright/` and `tests/e2e/cli/`, and `scripts/tests/e2e/rerun-spec.sh` resolves the new path.
- [x] No tracked file outside the history (`docs/requirements/`, `docs/architecture/decisions/`, `CHANGELOG`) and the generated translation catalogs (`locale/`) references an old e2e directory: `git grep -nE 'files/(playwright|test)/'` returns only those, the fixtures of the relocate tool's tests, which carry `nocheck: test-layout`, and the path of one unit test of `web-app-gitea`, whose folder keeps the name `files/playwright/`.

### Lints

- [x] `tests/lint/filesystem/test_mirrored_unit_tests.py` maps `roles/<role>/files/<rel>` to `roles/<role>/tests/unit/<lang>/files/<rel>`, keeps the `nocheck: mirrored-unit-test` exemption, and still fails a file that carries both a test and an exemption.
- [x] The unit-test duty covers `*.py`, `*.php`, `*.js`, `*.rb`, `*.sh` and `*.<ext>.j2` script templates through the mirror rules of `[tool.passledger]`; a shell script or shell template is tested by pytest with a subprocess below `tests/integration/python/`. Existing gaps are listed in `tests/unit/mirror-baseline.txt`; `tests/lint/repository/test_passledger_lint.py` runs `passledger lint` and fails when the baseline grows past its ceiling or when a listed file gained a test.
- [x] A layout lint fails a test under `tests/` whose path names a single existing role and names its role-local path, a path under `roles/<role>/tests/` outside the kind and language grammar, and a reference to an old test location outside the requirement history.
- [x] `tests/lint/filesystem/test_init_files.py` and `tests/lint/repository/structure/test_prefix_grouped_files.py` pass on the new layout (run 51056664697).

### Hand-over

- [x] One pull request against `main` ([4423](https://github.com/infinito-nexus/core/pull/4423)) carries the whole move, and its CI is green on the exact head. That run replaces a local `make quality-high` (operator pick c3549b4c).
- [x] A radio newsletter told every agent the old paths and the new ones on the day the move landed.

### Tests

- **Unit**
  - [x] The move script's classifier has a test with one single-role path, one cross-role path and one path whose segment names no existing role.
  - [x] The layout lint has a test with a fixture holding one single-role test at an old location and one cross-role test, and reports only the single-role one, since the folder decides the role (decision 2).
- **Integration**
  - [ ] The test jobs of the collective pull request are green, and each suite's collected count equals that of the `main` commit last merged into the branch plus the tests the branch adds.
- **E2E**
  - [ ] The CI run of the collective pull request shows a Playwright spec of one moved role with a `✓` line, read from `tests/e2e/playwright/`.
