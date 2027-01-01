# CI Configuration ⚙️

This page lists every repository variable that controls GitHub Actions CI behaviour in this repo. For the workflow catalog see [workflows.md](workflows.md); for the CI flow see [pipeline.md](../../../artefact/git/pipeline.md).

Repository variables are set under **Settings → Secrets and variables → Actions → Variables**.

## Variables 📋

| Variable | Workflow | Default (unset) | Set to activate |
|---|---|---|---|
| `CI_SYNC_MAIN_SOURCE_REPOSITORY` | [entry-push-latest.yml](../../../../../.github/workflows/entry-push-latest.yml) | Syncs `main` from `infinito-nexus/core` before CI scope discovery | `<owner>/<repo>` to use another source, or `false`, empty, or the current repository to skip |
| `CI_RUN_ON_MAIN` | [entry-push-latest.yml](../../../../../.github/workflows/entry-push-latest.yml) | Pushes to `main` skip CI | `true` to run CI on `main` pushes too |
| `CI_RUN_ON_BRANCH_PUSH` | [entry-push-latest.yml](../../../../../.github/workflows/entry-push-latest.yml) | Pushes to any other branch skip CI; a branch with an open PR is covered by its PR run either way | `true` to run CI on pushes to branches without an open PR |
| `CI_RELEASE_SIDE_BY_SIDE` | [entry-push-latest.yml](../../../../../.github/workflows/entry-push-latest.yml) | A push to `main` that carries a version tag or whose subject starts with `Release version ` starts every batch at once, as long as the last row still gets a runner inside the queue window, and batch 0 holds the roles that are new since the last release, together with the changed ones while both are at most 20 | `false` to run a release push one batch after the other, like every other push to `main` |
| `CI_ENABLE_AUTO_UPDATES` | [cron-update.yml](../../../../../.github/workflows/cron-update.yml), [cron-role-reverify.yml](../../../../../.github/workflows/cron-role-reverify.yml), [cron-lifecycle-wave.yml](../../../../../.github/workflows/cron-lifecycle-wave.yml), [entry-pr-open-dependabot-close.yml](../../../../../.github/workflows/entry-pr-open-dependabot-close.yml), [entry-pr-change-dependabot-label.yml](../../../../../.github/workflows/entry-pr-change-dependabot-label.yml), [entry-pr-green-update-merge.yml](../../../../../.github/workflows/entry-pr-green-update-merge.yml) | Update jobs skipped; the official roles are not re-verified; Dependabot PRs auto-closed; no update PR is labelled or merged automatically | `true` to allow update PRs (workflow-driven and Dependabot), the daily re-verify of the official roles, and their automatic merge |
| `LIFECYCLE_AGENT_ACCOUNTS` | [cron-lifecycle-wave.yml](../../../../../.github/workflows/cron-lifecycle-wave.yml) | No login counts as an agent account; GitHub bot accounts still never count as external review | Space-separated GitHub logins of agent accounts, whose approvals the lifecycle evidence never counts as external review |
| `CI_ENABLE_ROLE_DISPATCH` | [entry-push-tag-dispatch-roles.yml](../../../../../.github/workflows/entry-push-tag-dispatch-roles.yml) | A core release tag notifies no `i8-role-*` repository | `true` to send `infinito-core-release` through the Roles App to every `i8-role-*` repository that installed it; needs the `ROLES_APP_*` secrets of the `updater` environment, see [secrets.md](secrets.md) |
| `CI_AUTO_MERGE_RULES` | [entry-pr-change-orchestrate.yml](../../../../../.github/workflows/entry-pr-change-orchestrate.yml), [entry-pr-green-update-merge.yml](../../../../../.github/workflows/entry-pr-green-update-merge.yml) | Every update PR runs the deploy matrix and merges only on its deploy proof | A JSON array of fast-lane rules, see [below](#ci_auto_merge_rules-); needs `CI_ENABLE_AUTO_UPDATES=true` |
| `CI_ENABLE_AUTO_BASE_MERGE` | [entry-pr-red-base-merge.yml](../../../../../.github/workflows/entry-pr-red-base-merge.yml), [cron-update-gc.yml](../../../../../.github/workflows/cron-update-gc.yml) (leaves a PR to the repair while it may still merge) | A pull request whose validation fails for lagging its base stays red until someone merges the base | `true` to merge the base into such a pull request automatically, or comment when that cannot happen |
| `CI_ENABLE_AUTO_TRANSLATIONS` | [entry-pr-translate.yml](../../../../../.github/workflows/entry-pr-translate.yml) | Pull requests against `main` open no translation PRs | `true` to machine-translate the entries a PR leaves empty or fuzzy, one PR per language |
| `INFINITO_CI_DB_TOPOLOGY` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | The db topology axis is off and every swarm row deploys the standalone database form | `true` to deploy swarm rows in the standalone or the HA database form (priority rows both); a `db_topology` dispatch input of `true` overrides it per run |
| `INFINITO_CI_KUBERNETES_DATA` | [call-orchestrator.yml](../../../../../.github/workflows/call-orchestrator.yml) | The data failover suite on Kubernetes runs in no orchestrator run but a manual one that names it in `kubernetes_data` | `true` to run [call-test-kubernetes-data.yml](../../../../../.github/workflows/call-test-kubernetes-data.yml) in every pull request, push and manual sweep |
| `INFINITO_CI_KUBERNETES_DATA_WEEKLY` | [cron-test-kubernetes-data.yml](../../../../../.github/workflows/cron-test-kubernetes-data.yml) | The weekly schedule skips the suite; a manual dispatch still runs it | `true` to run the suite once a week on the default branch |
| `INFINITO_CI_SWARM_DATA` | [call-orchestrator.yml](../../../../../.github/workflows/call-orchestrator.yml) | The swarm data failover suite runs in no orchestrator run but a manual one that names it in `failover` | `true` to run [call-test-swarm-data.yml](../../../../../.github/workflows/call-test-swarm-data.yml) in every pull request, push and manual sweep |
| `INFINITO_CI_SWARM_DATA_NIGHTLY` | [cron-test-swarm-data.yml](../../../../../.github/workflows/cron-test-swarm-data.yml) | The nightly schedule skips the suite; a manual dispatch still runs it | `true` to run the suite nightly on the default branch |
| `PLAYWRIGHT_KEEP_ALL` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | Playwright keeps trace, screenshot and video only when a test fails | `true` to keep them for every test (passing runs included); the workflow forwards it as `INFINITO_PLAYWRIGHT_KEEP` |
| `API_OPENAI_KEY` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | The gateway publishes no `openai/*` model, and the CLI test asserts their absence | An OpenAI key, to deploy and test the route |
| `API_ANTHROPIC_KEY` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | The gateway publishes no `anthropic/*` model | An Anthropic key |
| `API_OPENROUTER_KEY` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | The gateway publishes no `openrouter/auto` model | An OpenRouter key |
| `INFINITO_MAIL_PRODUCTION_HOST` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | The read-only production mail assertions are skipped, because the task that runs them is gated on this host being set | The public hostname of a deployed mail server, to assert its MX, SPF, DKIM, DMARC and PTR records and its SMTP greeting after a deploy; nothing is sent and nothing is mutated |
| `INFINITO_MAIL_PRODUCTION_RESOLVER` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | Those assertions resolve through the runner's own resolver | A DNS server address, to resolve the records against it instead; ignored while `INFINITO_MAIL_PRODUCTION_HOST` is unset |
| `CI_CONCURRENCY` | [call-validation.yml](../../../../../.github/workflows/call-validation.yml), [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | Deploy chunks are sized from the runner slots [default.env](../../../../../default.env) declares (`INFINITO_CI_CONCURRENCY`, 20) | The jobs the account runs at once, e.g. `500` on GitHub Enterprise; a chunk never outgrows the 256-row matrix cap. The same number decides whether a run without the chunk gate starts its chunks [side by side](../../../../../.github/workflows/README.md#when-chunks-run-side-by-side). Both workflows forward it as `INFINITO_CI_CONCURRENCY`, so the batch count and every chunk's cut agree |
| `CI_JOB_LIMIT` | [call-validation.yml](../../../../../.github/workflows/call-validation.yml), [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml) | No run job cap (`INFINITO_CI_JOB_LIMIT`, 0): the declared chunk blocks bound a sweep | A positive deploy-planning budget for one workflow run, forwarded as `INFINITO_CI_JOB_LIMIT`: deploy rows get what is left after the jobs the run reserves, other jobs are not stopped by it, and a value at or below the reserved jobs plus the worst entry-workflow overhead aborts deploy planning (see [slots](../../../../../.github/workflows/README.md#how-many-chunks-a-sweep-spends)); a standalone `call-test-deploy.yml` dispatch needs the same minimum |
| `CI_CONCURRENCY_SCOPE` | [call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml), [call-test-workspace.yml](../../../../../.github/workflows/call-test-workspace.yml), [call-test-agents-local.yml](../../../../../.github/workflows/call-test-agents-local.yml), [call-test-agents-saas.yml](../../../../../.github/workflows/call-test-agents-saas.yml) | Their job-level groups end in the pull request number, else the ref (a `pull_request_target` run's ref is always `refs/heads/main`): an identical matrix entry queues only behind a run of the same pull request or branch, others run in parallel | `repo` to serialize every identical entry across all branches, e.g. while an external budget such as a provider key's rate limit allows only one at a time |
| `WITHDRAWN_RELEASE_TAGS` | [cron-release-highest.yml](../../../../../.github/workflows/cron-release-highest.yml), [call-release-version.yml](../../../../../.github/workflows/call-release-version.yml) | Every version tag may be released, and the highest one carries `latest` | Space-separated version tags whose images were taken back, e.g. `v1.2.3 v1.2.4`: the nightly backfill passes over them, a release of one of them fails, and `latest` belongs to the highest tag that is left |

## Provider keys: variable or secret? 🔑

The three `API_*_KEY` entries are read as `${{ secrets.X || vars.X }}`, so a
secret of the same name wins and the variable is the fallback. Prefer the
secret: a repository **variable is not masked**, and the development inventory
sets `MASK_CREDENTIALS_IN_LOGS: false`, so a key supplied as a variable can be
printed by a task that echoes its own arguments.

An unset key is not an error. The provider's route stays unpublished, the
gateway serves whatever local backend the round deploys, and
[the litellm CLI test](../../../../../roles/svc-ai-litellm/tests/e2e/cli/probe.py)
asserts the absence rather than skipping.

They travel as `INFINITO_API_OPENAI_KEY`, `INFINITO_API_ANTHROPIC_KEY` and
`INFINITO_API_OPENROUTER_KEY` through the workflow `env:` block, the passthrough
allowlist in [passthrough.py](../../../../../utils/env/handlers/passthrough.py),
the `infinito` service environment in
[compose.yml](../../../../../compose.yml), and land in `API.<provider>.api_key`
in the development inventory, whose path is the SPOT behind
`INFINITO_INVENTORY_VARS_FILE`. Skipping the compose forwarding makes them
resolve to empty inside the container without any error.

## Cancelling in-progress runs 🛑

Not a variable: cancellation is derived from the trigger. Every automatic run on a branch other than `main` is cancelled by a newer run in the same concurrency group; automatic runs on `main` are not, because a half-finished pipeline on the default branch is worse than a queued one. The one exception on `main` is a release push: a head commit whose subject starts with `Release version `, the subject pkgmgr writes for every release commit, cancels the run in progress so the release starts at once. A manual dispatch always supersedes, `main` included: someone typed it, so it is the intent that counts, not the ref.

```yaml
cancel-in-progress: ${{ github.ref_name != 'main' || (github.ref_name == 'main' && startsWith(github.event.head_commit.message, 'Release version ')) }}
```

`entry-push-latest.yml` declares exactly that expression, and it fires only on `push`, where `github.ref_name` is always the pushed branch. [entry-cancel-superseded.yml](../../../../../.github/workflows/entry-cancel-superseded.yml) carries no concurrency group of its own — it is the API fallback for that group — but its push job repeats the same predicate as a job `if`. It does not listen on `main`, so a release push there relies on the group alone.

> ⚠️ **Do not paste that expression into a workflow that listens on `pull_request_target`.** There `github.ref` is the *base* branch, so `github.ref_name` is literally `main` and the rule collapses to a constant `false` — every pull request would stop cancelling its predecessor. `entry-pr-change-orchestrate.yml` therefore declares `cancel-in-progress: true` outright.

[call-orchestrator.yml](../../../../../.github/workflows/call-orchestrator.yml) compares `github.ref` for the same reason: a called workflow inherits the caller's ref, which is `refs/pull/<n>/merge` for a `pull_request` caller but `refs/heads/main` for a `pull_request_target` one. The `ci-orchestrator` job of `entry-pr-change-orchestrate.yml` is fenced to `github.event_name == 'pull_request'`, so the ref the orchestrator sees from that caller is always the merge ref; widening that fence would silently put fork runs into main's group.

`entry-manual-steer.yml` declares `cancel-in-progress: true` outright on its own group, and the orchestrator reads `github.event_name` — which a called workflow inherits from its caller — so a manual sweep supersedes on both levels without an input to pass down.

## `CI_SYNC_MAIN_SOURCE_REPOSITORY` 🔄

Controls whether the push workflow updates the current repository's `main` branch before any later job derives deploy scope from `origin/main`.
This keeps fork branch pushes aligned with the canonical default branch so diff-driven role discovery sees only the branch's own changes.

> ⚠️ **Forced overwrite — do not work in `main`.**
> When the sync runs, the current repository's `main` is **force-pushed** from the source repository's `main`. Any commit that exists only on the fork's `main` is **discarded without warning** on the next push to any covered branch.
> Never commit or merge work directly into `main` on a synced repository. Always work on a `feature/**` or `fix/**` branch; treat `main` as a read-only mirror of the source.
> If you must use `main` as a working branch, disable the sync first (see **To disable the sync** below).

**Default behaviour (variable not set):**
The workflow uses `infinito-nexus/core` as the source repository.
When the current repository is already `infinito-nexus/core`, the same-repository skip applies.

**To use a different source repository:**

1. Open the repository on GitHub.
2. Go to **Settings → Secrets and variables → Actions**.
3. Switch to the **Variables** tab.
4. Click **New repository variable**.
5. Set **Name** to `CI_SYNC_MAIN_SOURCE_REPOSITORY` and **Value** to `<owner>/<repo>`.
6. Save.

**To disable the sync:**

Set the variable to `false`, `0`, `no`, `off`, `none`, an empty value, or the current repository name.

| Variable value | Behaviour |
|---|---|
| *(not set)* | Uses `infinito-nexus/core`; syncs forks and skips in `infinito-nexus/core` itself ✓ |
| `infinito-nexus/core` in a fork | Syncs the fork's `main` from `infinito-nexus/core` ✓ |
| current repository | Sync skipped ✓ |
| `false`, `0`, `no`, `off`, `none`, or empty | Sync skipped ✓ |

## `CI_RUN_ON_MAIN` 🎯

Controls whether pushes to `main` trigger the CI pipeline. Pushes to all other branches covered by the workflow (`feature/**`, `fix/**`, `update/**`, `chore/**`, `alert-autofix-*`) are gated by `CI_RUN_ON_BRANCH_PUSH` instead.

**Default behaviour (variable not set or set to any value other than `true`):**
Pushes to `main` are gated out at the `run-policy` job and CI is skipped.

**To enable CI on `main` pushes:**

1. Open the repository on GitHub.
2. Go to **Settings → Secrets and variables → Actions**.
3. Switch to the **Variables** tab.
4. Click **New repository variable**.
5. Set **Name** to `CI_RUN_ON_MAIN` and **Value** to `true`.
6. Save.

**To disable again:**

Delete the variable or change its value to anything other than `true`.

**How it works:**

The gate is applied inside [push_ci_policy.sh](../../../../../scripts/meta/resolve/push_ci_policy.sh), which the `run-policy` job invokes. When `GITHUB_REF == refs/heads/main` and `CI_RUN_ON_MAIN != 'true'`, the job emits `should_run=false` and every downstream job is skipped.

| Variable value | Ref is `main` | Behaviour |
|---|---|---|
| *(not set / empty)* | yes | CI skipped ✓ |
| `true` | yes | CI runs ✓ |
| any other value | yes | CI skipped ✓ |
| *(any)* | no | Unaffected; branch pushes follow `CI_RUN_ON_BRANCH_PUSH` ✓ |

## `CI_ENABLE_AUTO_UPDATES` 🔄

Controls whether automated update PRs are created. Covers both the workflow-driven jobs in [cron-update.yml](../../../../../.github/workflows/cron-update.yml) (Docker image versions, agent skills) and PRs opened by Dependabot (gated via [entry-pr-open-dependabot-close.yml](../../../../../.github/workflows/entry-pr-open-dependabot-close.yml), which auto-closes them).

The workflow-driven jobs additionally require the `BOT_APP_CLIENT_ID` and `BOT_APP_PRIVATE_KEY` secrets of the `updater` environment, see [secrets.md](secrets.md). Without those secrets, runs fail at the token-minting step and no PR is opened.

**Default behaviour (variable not set or set to any value other than `true`):**
The `update-docker-image-versions` job is skipped. Dependabot PRs are auto-closed on open with a comment pointing to this variable.

**To enable update PRs:**

1. Open the repository on GitHub.
2. Go to **Settings → Secrets and variables → Actions**.
3. Switch to the **Variables** tab.
4. Click **New repository variable**.
5. Set **Name** to `CI_ENABLE_AUTO_UPDATES` and **Value** to `true`.
6. Save.

**To disable again:**

Delete the variable or change its value to anything other than `true`.

**How it works:**

In [cron-update.yml](../../../../../.github/workflows/cron-update.yml) each job carries a job-level guard:

```yaml
if: vars.CI_ENABLE_AUTO_UPDATES == 'true'
```

Dependabot cannot read repository variables itself, so [entry-pr-open-dependabot-close.yml](../../../../../.github/workflows/entry-pr-open-dependabot-close.yml) listens on `pull_request_target` (`opened`, `reopened`) and closes any PR authored by `dependabot[bot]` while `CI_ENABLE_AUTO_UPDATES != 'true'`. The workflow does not check out PR code, which keeps the elevated `pull_request_target` context safe.

| Variable value | Workflow update jobs | Dependabot PRs |
|---|---|---|
| *(not set / empty)* | Skipped ✓ | Auto-closed on open ✓ |
| `true` | Run ✓ | Stay open ✓ |
| any other value | Skipped ✓ | Auto-closed on open ✓ |

The same guard sits on [entry-pr-change-dependabot-label.yml](../../../../../.github/workflows/entry-pr-change-dependabot-label.yml), which labels Dependabot PRs `⬆️ update` plus `🔴 major`, `🟡 minor` or `🟢 patch`, and on [entry-pr-green-update-merge.yml](../../../../../.github/workflows/entry-pr-green-update-merge.yml), which merges an update PR once CI proved it. With the variable unset, neither labels nor merges anything.

### Automatic merge 🔀

An update PR merges itself only when all of these hold; otherwise the job prints the failing condition and the PR waits for a manual merge:

1. Its `🔀 Pull Request` run of the `pull_request` event concluded `success`.
2. `infinito-nexus-updater[bot]` opened it from `update/*`, or `dependabot[bot]` from `dependabot/*`, in this repository, against the default branch, not as a draft, and it carries the `⬆️ update` label.
3. The repository's activity log names that bot as the only account that pushed to the branch, from its creation to the tested head. After a push of anybody else, an admin included, a maintainer merges the PR by hand.
4. Every latest check run on its head commit completed as `success`, `skipped` or `neutral`, and every commit status is `success`. A check still running counts as not green; no later run retries the merge.
5. Every role under `roles/<role>/` the PR changes appears in the `role` column of a `role-runtimes-*` artifact of that run. A PR that changes no role needs no artifact; a missing artifact proves nothing. A PR on the [`CI_AUTO_MERGE_RULES`](#ci_auto_merge_rules-) fast lane skips this condition.

The merge goes through `PUT /repos/{owner}/{repo}/pulls/{number}/merge` with `merge_method=merge` and the tested head `sha`, so a commit pushed after the run makes it fail instead of merging untested code. `gh pr merge` is not used because it refuses a PR the ruleset still blocks before the server can apply the App's bypass. The token comes from the separate merge App in the `auto-merge` environment, which becomes a bypass actor of the `Main` ruleset in `pull_request` mode only once the [prerequisites](secrets.md#prerequisites-for-the-bypass-) hold; until then the merge step fails and the PR stays open for a manual merge. Setup: [secrets.md](secrets.md#merge_app_client_id-and-merge_app_private_key-).

After every merge the job comments on the PR with the merged commit, why it merged and a link to this page.

## `CI_AUTO_MERGE_RULES` 🚀

Declares which update PRs take the fast lane: the merger waives the deploy proof of their changed roles, and their PR run skips the deploy matrix, the workspace test and the agents test when the rule already matches as the run starts, so they merge as soon as everything else is green. The idea is that a patch release should never break a system, so waiting hours for the deploy matrix buys little. The push run on `main` deploys the change afterwards only while [`CI_RUN_ON_MAIN`](#ci_run_on_main-) is `true`; with it unset, a fast-lane change is deployed by no CI run at all.

**Default behaviour (variable not set or empty):** no fast lane. Every update PR runs the full pipeline and merges only on its deploy proof, as [Automatic merge](#automatic-merge-) describes.

**Format:** a JSON array of rules. A rule matches a PR that its `author` opened and that carries every label in `labels`; the first matching rule wins.

```json
[{"author": "infinito-nexus-updater[bot]", "labels": ["⬆️ update", "🟢 patch"]}]
```

Set it from the CLI:

```bash
gh variable set CI_AUTO_MERGE_RULES --repo infinito-nexus/core \
  --body '[{"author":"infinito-nexus-updater[bot]","labels":["⬆️ update","🟢 patch"]}]'
```

Delete the variable, or set it to an empty value, to turn the fast lane off again.

**Safety:**

- `author` must be one of the update bots the merger knows (`infinito-nexus-updater[bot]`, `dependabot[bot]`). Any other author makes the variable invalid. The rule is matched against the PR author, not against whoever added a label, so a label put on a human PR never takes the fast lane.
- A matching PR must still pass every other condition of [Automatic merge](#automatic-merge-): the bot's branch prefix, this repository, no draft, the default branch as base, the `⬆️ update` label, and every remaining check green at the tested head `sha`.
- The fast lane only applies while `CI_ENABLE_AUTO_UPDATES` is `true`. The PR workflow never skips the deploy matrix for a PR the merger would not merge.
- An invalid value fails the merge job loudly and merges nothing. The PR workflow prints a warning and runs the full pipeline for every PR, so a typo never turns unrelated PRs red.
- The PR workflow reads the labels when its run starts; the merger reads them again when it decides. The updater labels a PR right after opening it, so the run can still miss the labels and run the full deploy matrix and workspace test; that only costs time. The merger then matches the rule and waives the role deploy proof, but the deploy jobs that did run must still be green like every other check.

**How it works:** the `🔎 Detect PR scope` job of [entry-pr-change-orchestrate.yml](../../../../../.github/workflows/entry-pr-change-orchestrate.yml) runs `python3 -m cli.contributing.update.lane`. On a match it passes `deploy: false` and `workspace: false` to [call-orchestrator.yml](../../../../../.github/workflows/call-orchestrator.yml), which skips deploy batches 0 to 3 and the workspace test matrix, and the `🤖 Agents (local)` job does not start. Lint, tests, CodeQL, the image builds, the mirror and the DNS test still run. [entry-pr-green-update-merge.yml](../../../../../.github/workflows/entry-pr-green-update-merge.yml) then matches the same rules, skips the role deploy proof for that PR, merges it and comments with the rule that matched.

## `CI_ENABLE_AUTO_BASE_MERGE` 🔀

Controls whether [entry-pr-red-base-merge.yml](../../../../../.github/workflows/entry-pr-red-base-merge.yml) merges the base branch into a pull request whose `🔀 Pull Request` run failed because the head lags its base: the step of [call-validation.yml](../../../../../.github/workflows/call-validation.yml) that runs [main_merged.sh](../../../../../scripts/git/assert/main_merged.sh) failed. The workflow recognises that step by its name, which [test_base_merge_step_name.py](../../../../../tests/integration/meta/workflows/test_base_merge_step_name.py) keeps in step with the CLI.

**Default behaviour (variable not set or set to any value other than `true`):**
Every job is skipped. Nothing is merged and nothing is commented.

**To enable:** create the repository variable `CI_ENABLE_AUTO_BASE_MERGE` with the value `true`, as described for the other variables above. The merge additionally needs the `BOT_APP_CLIENT_ID` and `BOT_APP_PRIVATE_KEY` secrets of the `updater` environment, see [secrets.md](secrets.md).

**How it works:**

The workflow listens on `workflow_run` of `🔀 Pull Request`, so it runs `main`'s own code with `main`'s secrets and never checks out the pull request. It acts only on a run of the `pull_request` event that concluded `failure`, in three jobs:

1. `inspect` reads with the read-only `GITHUB_TOKEN` through [cli.contributing.update.branch](../../../../../cli/contributing/update/branch/__main__.py). It goes on only when the jobs API lists the assertion step above as failed in the run's latest attempt, the run's head commit is still the head of exactly one open pull request, and the compare API still counts base commits the head lacks. A draft or a pull request from a fork gets the manual comment only.
2. `update` mints an updater App token narrowed to `contents` and `pull-requests` write, reads the pull request once more and, only while it targets the default branch, calls `PUT /repos/{owner}/{repo}/pulls/{number}/update-branch` with the failed head as `expected_head_sha`, so a push made meanwhile wins. The App's merge commit fires `synchronize`, so CI restarts on its own. When GitHub refuses the merge, the job reads the pull request again: a moved head or a closed pull request ends silently, `mergeable: false` is a conflict, any other refusal gets the manual comment and fails the job.
3. `comment` writes one sticky comment per pull request with `GITHUB_TOKEN`, found by a hidden marker among the comments `github-actions[bot]` wrote and edited on every later event. It names the base commit and either announces the automatic merge or asks for a manual one, calling out a conflict when GitHub reports one.

The superseded-PR collector of [cron-update-gc.yml](../../../../../.github/workflows/cron-update-gc.yml) reacts to the same failed runs. While this variable is `true`, it leaves an older update pull request alone as long as the repair may still merge it: the assertion step failed, the head still lags its base, and the pull request is neither a draft nor reported conflicting. It takes over once the head no longer lags its base, or once the repair can only ask for a manual merge.

| Variable value | Behaviour |
|---|---|
| *(not set / empty)* | Skipped ✓ |
| `true` | Base merged or comment written ✓ |
| any other value | Skipped ✓ |

## `INFINITO_PLAYWRIGHT_KEEP` 🎬

Controls whether Playwright keeps trace, screenshot, and video for every test or only for failing tests in the deploy-test workflow ([call-test-deploy.yml](../../../../../.github/workflows/call-test-deploy.yml)).
For the full propagation chain, the inventory override, and the local equivalents, see [Playwright Tests](../../../actions/testing/playwright.md#artefact-retention-%EF%B8%8F).

**Default behaviour (variable not set or set to any value other than `true`):**
Artefacts are retained only when a test fails.

**To retain artefacts for every test:**

1. Open the repository on GitHub.
2. Go to **Settings → Secrets and variables → Actions**.
3. Switch to the **Variables** tab.
4. Click **New repository variable**.
5. Set **Name** to `INFINITO_PLAYWRIGHT_KEEP` and **Value** to `true`.
6. Save.

**To disable again:**

Delete the variable or change its value to anything other than `true`.

**How it works:**

Each deploy-test workflow forwards the variable into its own `env:` block:

```yaml
INFINITO_PLAYWRIGHT_KEEP: ${{ vars.INFINITO_PLAYWRIGHT_KEEP }}
```

| Variable value | Behaviour |
|---|---|
| *(not set / empty)* | Trace / screenshot / video kept only on failure ✓ |
| `true` | Trace / screenshot / video kept for every test ✓ |
| any other value | Trace / screenshot / video kept only on failure ✓ |
