# 159 - Lifecycle Promotion on Evidence

## User Story

As a maintainer, I want the project to propose lifecycle promotions (`alpha` to `beta`, `beta` to `rc`, `rc` to `stable`) from recorded evidence, so that a role's stage says what CI, production and the release history have actually proven, and no role sits below its proven stage or above it.

## Context (2026-12-20)

- On `main`, 231 roles are `beta`, 38 `alpha`, 48 `pre-alpha`, 7 `eol`, and none is `rc` or `stable`. Every promotion so far was a hand edit of `lifecycle:` in `meta/services.yml`.
- [lifecycle.md](../contributing/design/role/services/lifecycle.md) defines each stage by evidence: `beta` by Playwright end-to-end coverage of the role's integrations, `rc` by a `full_cycle` matrix run, an external review and a deploy on the [infinito.nexus](https://infinito.nexus/) production instance, `stable` by a tagged release without a hotfix to the role's own `tasks/`, `templates/` or `files/`.
- The CI dedicated deploy job runs every role with `--full-cycle` ([dedicated.sh](../../scripts/tests/deploy/ci/dedicated.sh)), so a green dedicated job of the role on upstream `main` is the `full_cycle` matrix evidence.

## Decisions (operator pick c588101b, 2026-12-19)

- Promotion follows evidence and is proposed automatically; a maintainer merges the proposal. Nothing changes a role's stage without a merged pull request, so promotion stays the deliberate human decision [lifecycle.md](../contributing/design/role/services/lifecycle.md) requires.
- One pull request per wave carries every proposal of that wave, so the review stays one decision per wave.
- Demotion uses the same evidence: a role whose current stage is no longer evidenced is proposed for the highest stage whose criteria still hold, as the drift rule of lifecycle.md requires.

## Decisions (operator picks, 2026-12-21)

- The criteria tell two role kinds apart: a web role (`web-app-*`, `web-svc-*`) has a browser surface, a backend role (every other role in the tested envelope) has none. The kind rule lives in one function.
- `alpha` asks every role for a green dedicated deploy, a web role for a Playwright spec with a `test()` asserting with `expect()`, and a backend role for the CLI test files of `test-e2e-cli` (`templates/test.env.j2`, `files/test/test.sh`).
- The `beta` integrations criterion accepts a Playwright spec or a CLI test of the role, or a consumer test of the providing peer; integrations of backend services are proven by a consumer test of the providing role, e.g. the `svc-db-openldap` CLI test checking every LDAP consumer. `sso` applies to web roles only, `production-traffic` at `rc` to web roles only.
- A demotion needs the same criterion of the current stage failed in two consecutive waves. The previous wave's plan is an explicit CLI input; the first wave passes an empty plan explicitly.
- `hotfix/` is no branch prefix of the project (pick 662c396d): hotfixes are `fix/...` branches whose pull request carries the `🚑 hotfix` label, and only that label marks a commit as a hotfix for the `stable` release criterion.

## Approach

```mermaid
flowchart LR
    S["⏰ Weekly schedule"] --> C["🔎 Evidence CLI"]
    C --> E1["✅ CI: dedicated jobs on main"]
    C --> E2["🎭 Playwright integration coverage"]
    C --> E3["🌐 Production inventory"]
    C --> E4["🏷️ Tags and hotfix history"]
    C --> E5["👀 External review"]
    E1 & E2 & E3 & E4 & E5 --> P["📋 Proposal per role"]
    P --> PR["🔀 One PR per wave"]
    PR --> M{"👤 Maintainer merges?"}
```

## Acceptance Criteria

### Evidence

- [x] A CLI under `cli/meta/roles/lifecycle/` prints, for every role or a given selection, its current stage, the next stage, and for each criterion of the next stage the evidence found or the missing piece.
- [x] CI evidence: the CLI counts a role's `full_cycle` criterion as met when its dedicated deploy job on upstream `main` passed in the last N consecutive runs that deployed it; N is a CLI argument without a default.
- [x] Role kind: one function classifies a role as web (`web-app-*`, `web-svc-*`) or backend (every other role), and every kind-specific criterion reads it.
- [x] Alpha evidence: the CLI counts the `alpha` criteria as met when the role's dedicated deploy passed in the counted CI runs and, for a web role, it ships `templates/playwright.env.j2` and `files/playwright/playwright.spec.js` with a `test()` asserting with `expect()` in its own body, or, for a backend role, it ships `templates/test.env.j2` and `files/test/test.sh`.
- [x] Integration evidence: the `beta` integration criterion is met when every integration the role declares in `meta/services.yml` (OIDC, RBAC, email, dashboard, service gating, as applicable) is exercised by a Playwright spec or CLI test of the role, or by a consumer test of the providing peer (a `roles_with_service` manifest in its `playwright.env.j2` or `test.env.j2`, or a spec or CLI script naming the role), and the test's owner ran green in the counted CI runs.
- [x] Single sign-on evidence: the `beta` SSO criterion of a web role is met when the role enables OIDC against `web-app-keycloak` by default, or LDAP against `svc-db-openldap` when upstream has no OIDC adapter, or its `README.md` documents that upstream ships neither. A backend role has no SSO criterion.
- [x] README evidence: the `beta` criterion fails while the role's `README.md` carries a known-broken warning.
- [x] Production inventory evidence: the CLI reads the production inventory from a path passed as an argument and requires the role to be enabled on a production host; a missing path aborts with the argument name.
- [x] Production traffic evidence: for a web role, the `rc` deploy criterion is met only when, in addition, a probe of the role's production URL on the infinito.nexus instance answers successfully at the time of the run; a backend role is not probed.
- [x] Release evidence: the `stable` criterion is met when the role was in at least one tagged release and no later commit changed its `tasks/`, `templates/` or `files/` through a pull request labelled `🚑 hotfix`; the head branch name (hotfixes come from `fix/...` branches) never marks a hotfix.
- [x] External review evidence: the `rc` review criterion is met when a merged pull request touching the role carries an approving review from a maintainer who is neither its author nor an agent account.

### Proposal

- [x] A scheduled workflow runs the CLI weekly on upstream `main`.
- [ ] The workflow opens one pull request per wave that changes `lifecycle:` of every role whose next stage is fully evidenced.
- [x] The same pull request demotes a role only when the same criterion of its current stage failed in this wave and in the previous one, to the highest stage whose criteria hold, never below `alpha`.
- [x] The evidence CLI reads the previous wave's plan from `--previous-plan` and aborts naming the flag when it is missing; the workflow uploads each plan as an artifact, downloads the previous successful run's plan, and writes an empty plan, saying so in its log, when no earlier run carries one.
- [ ] Each stage change in the pull request is its own commit, named after the role.
- [x] The pull request body lists each role with its evidence links (CI job, Playwright spec, inventory entry, tag, review).
- [x] A wave without any evidenced promotion or demotion opens no pull request.
- [x] A role promoted to `beta` or higher is never proposed while a `lifecycle-reference` or `eol-dependency` rule would fail for it.

### Tests

- [x] Unit tests feed recorded CI, inventory, tag and review data into the evidence CLI and assert the proposal per stage, including a role missing exactly one criterion and a role proposed for demotion.
- [x] A unit test asserts the CLI aborts when the inventory path, N or the previous plan is missing.
- [x] Unit tests assert the web and backend criteria sets, the `cli` criterion, a spec without `expect()` failing `playwright`, integrations proven through a CLI test flag and through a provider consumer test, and a demotion only after the same criterion failed in two consecutive waves.

### Documentation

- [x] [lifecycle.md](../contributing/design/role/services/lifecycle.md) names the CLI and the weekly workflow as the way roles are promoted, and states what counts as external review.
