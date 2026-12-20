# 159 - Lifecycle Promotion on Evidence

## User Story

As a maintainer, I want the project to propose lifecycle promotions (`alpha` to `beta`, `beta` to `rc`, `rc` to `stable`) from recorded evidence, so that a role's stage says what CI, production and the release history have actually proven, and no role sits below its proven stage or above it.

## Context (2026-12-20)

- On `main`, 231 roles are `beta`, 38 `alpha`, 48 `pre-alpha`, 7 `eol`, and none is `rc` or `stable`. Every promotion so far was a hand edit of `lifecycle:` in `meta/services.yml`.
- [lifecycle.md](../contributing/design/role/services/lifecycle.md) defines each stage by evidence: `beta` by Playwright end-to-end coverage of the role's integrations, `rc` by a `full_cycle` matrix run, an external review and a deploy on the [infinito.nexus](https://infinito.nexus/) production instance, `stable` by a tagged release without a hotfix to the role's own `tasks/`, `templates/` or `files/`.
- The CI dedicated deploy job runs every role with `--full-cycle` ([dedicated.sh](../../scripts/tests/deploy/ci/dedicated.sh)), so a green dedicated job of the role on upstream `main` is the `full_cycle` matrix evidence.

## Decisions (operator pick c588101b, 2026-12-19)

- Promotion follows evidence and is proposed automatically; a maintainer merges the proposal. Nothing promotes a role without a merged pull request.
- One pull request per wave carries every proposal of that wave, so the review stays one decision per wave.
- Demotion is out of scope here; a failing role is handled by CI triage and the `eol` rules.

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

- [ ] A CLI under `cli/meta/roles/lifecycle/` prints, for every role or a given selection, its current stage, the next stage, and for each criterion of the next stage the evidence found or the missing piece.
- [ ] CI evidence: the CLI counts a role's `full_cycle` criterion as met when its dedicated deploy job on upstream `main` passed in the last N consecutive runs that deployed it; N is a CLI argument without a default.
- [ ] Playwright evidence: the `beta` criterion is met when every integration the role declares in `meta/services.yml` (OIDC, RBAC, email, dashboard, service gating, as applicable) is exercised by a Playwright spec of the role or of the peer role named for that integration, and the spec ran green in the counted CI runs.
- [ ] Production evidence: the CLI reads the production inventory from a path passed as an argument and counts the role as deployed when the inventory enables it on a production host; a missing path aborts with the argument name.
- [ ] Release evidence: the `stable` criterion is met when the role was in at least one tagged release and no commit after that tag touched its `tasks/`, `templates/` or `files/` through a pull request labelled `🚑 hotfix`.
- [ ] External review evidence: the `rc` review criterion is met when a merged pull request touching the role carries an approving review from a maintainer who is neither its author nor an agent account.

### Proposal

- [ ] A scheduled workflow runs the CLI weekly on upstream `main` and opens one pull request that changes `lifecycle:` of every role whose next stage is fully evidenced, one commit per role.
- [ ] The pull request body lists each role with its evidence links (CI job, Playwright spec, inventory entry, tag, review).
- [ ] A wave without any evidenced promotion opens no pull request.
- [ ] A role promoted to `beta` or higher is never proposed while a `lifecycle-reference` or `eol-dependency` rule would fail for it.

### Tests

- [ ] Unit tests feed recorded CI, inventory, tag and review data into the evidence CLI and assert the proposal per stage, including a role missing exactly one criterion.
- [ ] A unit test asserts the CLI aborts when the inventory path or N is missing.

### Documentation

- [ ] [lifecycle.md](../contributing/design/role/services/lifecycle.md) names the CLI and the weekly workflow as the way roles are promoted, and states what counts as external review.
