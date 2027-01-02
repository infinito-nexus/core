# Continuous Integration 🔄

This document describes the CI pipeline structure, entry points, and gates used in Infinito.Nexus. For the catalog of every workflow file (description, triggers, inputs) see [workflows.md](../../tools/github/actions/workflows.md).

## Overview 🗺️

CI is triggered automatically on pull-request events and on pushes to the branches listed in the entry-workflow row in [workflows.md](../../tools/github/actions/workflows.md); a push to a branch without an open PR runs only when the repository variable `CI_RUN_ON_BRANCH_PUSH` is `true`, see [configuration.md](../../tools/github/actions/configuration.md). The pipeline is composed of reusable workflow files under [.github/workflows/](../../../../.github/workflows/). The central coordinator is [call-orchestrator.yml](../../../../.github/workflows/call-orchestrator.yml), which is called by the entry workflows.

## Entry Points 🚪

Every external CI trigger MUST route through one of the entry workflows. Each entry translates its event into a call to the orchestrator; the catalog of triggers and inputs lives in [workflows.md](../../tools/github/actions/workflows.md).

- [entry-pr-change-orchestrate.yml](../../../../.github/workflows/entry-pr-change-orchestrate.yml): detects PR scope and conditionally calls the orchestrator.
- [entry-push-latest.yml](../../../../.github/workflows/entry-push-latest.yml): calls the orchestrator for pushes on the supported branch prefixes that its push policy admits (a branch without an open PR only when the repository variable `CI_RUN_ON_BRANCH_PUSH` is `true`, see [configuration.md](../../tools/github/actions/configuration.md)) and additionally invokes the release workflow on version tags. For the contributor-facing release procedure see [release.md](../../actions/release.md).
- [entry-manual-steer.yml](../../../../.github/workflows/entry-manual-steer.yml): dispatches the orchestrator manually for a chosen distro set and whitelist.

The push entry synchronizes the current repository's `main` branch from the configured source repository before CI policy and deploy discovery run.
The default source is `infinito-nexus/core`, and `CI_SYNC_MAIN_SOURCE_REPOSITORY` MAY override or disable the sync as documented in [configuration.md](../../tools/github/actions/configuration.md).
This sync **force-overwrites** the local `main`, so on a synced repository you MUST NOT work directly in `main`; use a `feature/**` or `fix/**` branch and treat `main` as a read-only mirror.

## PR Scope Detection 🔎

Before the full pipeline runs, CI detects the scope of the PR based on the changed files and the branch prefix (see [branch.md](branch.md)).

- Documentation-only and agent-only PRs MUST pass a lightweight gate without running the full orchestrator.
- All other scopes MUST run the full [call-orchestrator.yml](../../../../.github/workflows/call-orchestrator.yml).
- The branch name MUST follow [branch.md](branch.md) and its prefix MUST match the detected scope, otherwise the `validate-pr-branch-prefix` job fails.

## Draft Pull Requests 📝

The `✂️ Resolve the part of the pipeline this event needs` step runs [part.sh](../../../../scripts/meta/resolve/pr/part.sh) and hands the orchestrator one of three parts:

| Part | When | What runs |
|---|---|---|
| `fast` | the PR is a draft | security scan, lint, code tests and install test; no image, no deploy |
| `deploy` | the PR is ready and the fast part is green on the same commit | everything but these four |
| `all` | every other case | everything |

- A green fast part ends in the check `⚡ Finish fast tests`, the other two in `🏁 Finish pipeline`. A draft that was marked ready therefore never looks proven before its deploys ran.
- A draft MAY lag its base: the tests run on GitHub's merge of the branch with its base. A ready PR MUST contain its base commit, so the commit the fast part tested and the commit the deploys use are the same tree.
- A draft from a fork gets the fast part without any repository secret. A fork's branch never skips the fast part, because a fork can write a check of that name itself.

### One part by hand 🕹️

The input `part` of [entry-manual-steer.yml](../../../../.github/workflows/entry-manual-steer.yml) takes the same three values, `all` by default. Nothing checks the choice: a run with `deploy` skips the security scan, lint, code tests and install test even when no other run has covered them, so it proves the deploys only.

## Pipeline Stages 🏗️

The orchestrator runs the following stages. Most of them run side by side; [When an installation starts](#when-an-installation-starts-%EF%B8%8F) says what a deploy test waits for.

### 1. Fork Prerequisites ⏳

For fork PRs, CI waits for privileged images built by the `pull_request_target` event before proceeding. That build and the mirror producer run only for the commit a maintainer released with the `🛡️ Trusted` label; for every other fork commit the `🛡️ Gate fork trust` job fails instead, and the waiting `pull_request` run fails fast with it. See [Trusted fork PRs](#trusted-fork-prs-).

### 2. Security 🛡️

The `security-codeql` job runs the CodeQL scan (catalogued in the `Security and linting` table of [workflows.md](../../tools/github/actions/workflows.md)). A failing scan MUST fail `code-quality-gate` and thereby block all downstream deploy, install, and environment tests.

### 3. Linting 🧹

The `lint` job runs [call-lint.yml](../../../../.github/workflows/call-lint.yml): `make lint` fans every lint check out in parallel, hadolint on `Dockerfile` included. It MUST pass. When it is red, no installation starts any more.

### 4. CI Image Build 🐳

The `build-ci-images` stage uses [call-images-build-ci.yml](../../../../.github/workflows/call-images-build-ci.yml) to build Docker images for the target distributions (`arch`, `debian`, `ubuntu`, `fedora`, `centos`). Each image gets its own tag `ci-<sha>-<architecture>` as soon as it is pushed, and a deploy test waits for the one image it deploys. The shared tag `ci-<sha>` follows when every image is there; the DNS tests, the agents tests and a release read that one.

### 5. Code Tests 🧪

The `test` job runs [call-test.yml](../../../../.github/workflows/call-test.yml): `make test` runs on one runner host per suite (unit, lint, external) and on four for the integration suite, each with its own part of the test files, and the job fails unless every one of them passed. It MUST pass `code-quality-gate`.

### 6. Code Quality Gate 🚦

The `code-quality-gate` requires linting, code tests, and security checks to all pass. The deploy tests do not wait for it, see [When an installation starts](#when-an-installation-starts-%EF%B8%8F).

### 7. DNS Tests 🌐

[call-test-dns.yml](../../../../.github/workflows/call-test-dns.yml) validates DNS configuration across all target distributions.

### 8. Image Mirroring 🪞

[call-images-mirror-missing.yml](../../../../.github/workflows/call-images-mirror-missing.yml) mirrors any missing upstream images in parallel with the DNS tests so later deploy jobs pull from GHCR instead of Docker Hub, MCR, or other external registries. This shields CI from upstream rate limits, geo-blocking, and transient registry outages.

Fork PRs cannot publish mirror packages directly, so their runs wait for the `pull_request_target` mirror producer before continuing. The producer runs only for a released commit ([🛡️ Trusted](#trusted-fork-prs-)) and is the only fork-facing job that receives the Docker Hub credentials. It checks the fork tree out with `core.symlinks=false` and refuses any symlink left in it, so the scan reads the tree's own files and nothing outside it. See [mirror.md](../image/mirror.md) for the mirroring architecture and naming convention.

GHCR publication uses the workflow `GITHUB_TOKEN`; optional Docker Hub secrets are used only to reduce source-side Docker Hub rate limits while mirroring. See [authentication.md](../../tools/ghcr/authentication.md).

### 9. Deploy Tests 🚀

The two deploy-test workflows listed in the `Infrastructure tests` table of [workflows.md](../../tools/github/actions/workflows.md) (compose and swarm modes) run in parallel once mirroring has completed. Both cover all deployment types (`INFINITO_DISCOVER_ALL`, lifecycle-filtered to the `INFINITO_LIFECYCLES` envelope), not just the `web-*` server scope.

#### When an installation starts ⏱️

One row of the deploy matrix is one installation. It waits only for what it uses:

| It waits for | Where |
|---|---|
| the selection of the rows, the mirrored images and the vulnerability databases | `needs` of its batch |
| the image of its own distribution and architecture, tag `ci-<sha>-<architecture>` | the step `⏳ Wait for the image of this installation`, right before the deploy, at most 80 minutes |

- A slow image holds up the installations of that image only. A failed one ends only those, but on a pull request with the chunk gate the first red row cancels the rest of its batch and the gate stops the batches after it.
- Batch 0 and the batches beside it do not wait for lint or the code tests. Batches that follow one after the other still do, because they wait for batch 0 anyway.
- A red lint, a red lint suite or a red unit suite ends every installation of the run that has not started. A failed image build ends the ones of that image. The red job leaves a stop mark, an artifact `installation-stop-<attempt>-<source>`, and each installation reads the marks in its first steps, right before it waits for its image, and right after.
- Such an installation ends red in the step `🛑 End here when the run is already red` and has deployed nothing. No issue names its role, and `--failed` picks it again. An installation that is already deploying runs to its end.
- The integration and external suites leave no mark. They keep the pull request red like every other check.
- The pull request stays red until lint, the code tests and every installation are green, because `done` needs all of them.

#### Diff-driven app selection 🎯

[call-test-deploy.yml](../../../../.github/workflows/call-test-deploy.yml) narrows its app matrix to the set of roles actually impacted by the branch's diff against `origin/main`. The `discover` job resolves an effective whitelist before [output_apps.sh](../../../../scripts/github/resolve/output_apps.sh) runs, using the following precedence:

1. **Sentinel `__ALL__` in the `whitelist` input** (case-insensitive). The diff logic MUST be skipped and an empty whitelist MUST be emitted, which deploys everything in the workflow's scope. This is the explicit opt-out from diff narrowing for manual dispatch.
2. **Any other non-empty `whitelist`** (forwarded from `entry-manual-steer.yml` and similar). The explicit value MUST win over the diff and is passed through verbatim.
3. **Diff vs `origin/main`**, applied only when the `whitelist` input is empty:
   - **Skipped paths:** `.md` and `.rst` files and everything under `tests/` outside `roles/<role>/...` neither seed a role nor widen the deploy.
   - **Role tests:** a path under `roles/<role>/tests/` seeds that role like any other file of it. When a pull request changes nothing but tests no deploy runs, [scope.sh](../../../../scripts/meta/resolve/pr/scope.sh) skips the deploy jobs altogether.
   - **No diff at all**, OR **any other changed path outside `roles/<role>/...`**, OR **only skipped paths**: no whitelist is set, so the full deploy across the workflow's scope runs.
   - **All remaining changed paths under `roles/<role>/...`**: the changed roles become the seed set, and the candidates are the transitive closure of those seeds expanded upwards over `dependencies` and shared services. In other words, every role whose prerequisite set as defined by [combined resolver](../../../../cli/meta/roles/applications/resolution/combined/resolver.py) contains one of the seeds is a candidate, together with the seeds themselves. The closure reads each role's services as the union of `meta/services.yml`, every `meta/variants.yml` entry, and every nested `services` demand another role makes of it, so it contains every round's closure.
   - **Includers**: a role whose task or handler files run a seed through `include_role`/`import_role` ([`role_includes`](../../../../utils/roles/invocations.py)), transitively, counts as a seed itself, because each of its rounds runs the seed's tasks. An include whose task or enclosing block requires the included role in `group_names` is skipped: it only runs where the round deploys that role anyway.
   - **Roles without `application_id`**: no round closure can contain such a seed, so the applications that run or read it take its place ([users.py](../../../../cli/meta/roles/applications/resolution/affected/users.py)). The search follows includes, galaxy dependencies, quoted role names, `roles/<role>` paths and bare YAML values, whatever condition guards them, over other roles without `application_id` until it meets an application.

Each role in that closure is then narrowed to the variants that actually reach a seed: variant `i` of a role is kept only when round `i`'s closure — walked on the same variant-merged services maps [the matrix planner](../../../../cli/administration/deploy/development/inventory/planner.py) builds its rounds from, and therefore variant-aware at every generation of the chain — contains one of the seeds. A role whose variants do not all qualify enters the whitelist as a `role#0,2` selection token, so an image bump in a provider no longer redeploys the variants that switch that provider off. This applies to every auto-derived whitelist — the weekly update PRs, Dependabot, and any other diff-driven run — because they all resolve through this one path.

The reverse closure is fail-safe: a seed without `application_id` MUST trigger a fall-back to a full deploy when code outside `roles/` names it or a role on its way to an application, or when no application reaches it, as MUST any resolver runtime error. The closure MUST NOT silently shrink the deploy matrix on partial information. A seed role and every includer keep every variant, because the code they run changed. Every other role none of whose rounds contains a seed is left out of the whitelist, including one reached only through a `run_after` edge: `run_after` is an ordering hint the planner never follows, so no round of that role deploys the seed's change.

The PR-scope short-circuits in [scope.sh](../../../../scripts/meta/resolve/pr/scope.sh) (documentation-only, agent-only) still apply at the entry layer. They skip the orchestrator entirely and are independent of the diff-driven whitelist resolution above.

The reverse closure is implemented in [affected resolver](../../../../cli/meta/roles/applications/resolution/affected/__main__.py) and invoked from [affected_roles.sh](../../../../scripts/meta/resolve/diff/affected_roles.sh). The workflow glue lives in [effective_whitelist.sh](../../../../scripts/github/resolve/effective_whitelist.sh).

#### Migration rows 🪜

The deploy matrix carries a `migration` axis next to mode, network and mesh; every row shows 🪜 for an upgrade or 🆕 for a fresh install. A row whose role has a baseline release, as [cli.meta.ci.baseline](../../../../cli/meta/ci/baseline.py) resolves it from the release tags and the role's `meta/services.yml`, may deploy that release first with its own tooling and then upgrade the same stack from the tree under test. A release tag is a baseline candidate only from `BASELINE_FLOOR` (`v16.2.0`) on, when its own tooling deploys the row's mode, its own CI deployed on the row's architecture and it declares the row's variant; its images must still be pullable, or pass 1 fails naming the tag. On host and compose rows both passes share one compose project and the baseline teardown keeps its volumes, so `/var/lib/infinito` and `/etc/letsencrypt` survive with the Docker root, while of the inventory pass 1 generated only the credentials carry over ([carry](../../../../cli/meta/ci/carry/__main__.py)) and init rebuilds every other key. This proves the automatic major upgrades before they reach an operator, in host, compose and swarm mode alike. The `migration` input of [call-test-deploy.yml](../../../../.github/workflows/call-test-deploy.yml), [call-orchestrator.yml](../../../../.github/workflows/call-orchestrator.yml) and [entry-manual-steer.yml](../../../../.github/workflows/entry-manual-steer.yml) is `auto` (rotated, never random), `enabled`, `latest` (from the newest release, as a server that follows the releases) or `disabled`; the workflow [README](../../../../.github/workflows/README.md) documents the baseline rule, the rotation and the token syntax.

#### Subset label 🧩

Add a `## Roles` section with a fenced `roles:` YAML list to the PR body and apply the `🧩 Subset` label:

````markdown
## Roles

```yaml
roles:
  - web-app-nextcloud
  - web-app-matomo
  - sys-version
```
````

With the label set, the `detect-affected-roles` job in [entry-pr-change-orchestrate.yml](../../../../.github/workflows/entry-pr-change-orchestrate.yml) calls [pr_affected_roles.sh](../../../../scripts/github/resolve/pr_affected_roles.sh), which runs the [cli.meta.ci.subset_roles](../../../../cli/meta/ci/subset_roles.py) module. The module reads the first fenced block whose YAML carries a `roles:` key (the heading text is not matched) and emits that list as the `whitelist` output, which flows into the deploy tests as precedence rung 2 above. The priority line then holds only those changed roles that the list names. Without the label, the diff-driven precedence applies.

The subset path fails the run when:

- the YAML is invalid,
- no `roles:` block is found,
- the `roles:` list is empty, or
- any listed id is not an existing `roles/<id>` directory.

The `🧩 Subset` label must exist in the repository's label set and is applied through the PR labels UI. Both the `pull_request` and `pull_request_target` events carry a `labeled` trigger, so adding it starts a fresh run.

#### Marathon label 🏃

By default a PR run stops at its first failure: a failed deploy row cancels the rest of its batch (matrix `fail-fast`), and the `1️⃣ Gate` stops every later batch. Apply the `🏃 Marathon` label to see every failure of a PR in one run instead: [entry-pr-change-orchestrate.yml](../../../../.github/workflows/entry-pr-change-orchestrate.yml) then calls the orchestrator with `chunk_gate: false`, so every row of every batch deploys to its end. The batches then start together, and a row that finds no free runner waits for one, as long as the last row still starts inside the 24 hours of the queue. That makes a full run hours shorter; see [when chunks run side by side](../../../../.github/workflows/README.md#when-chunks-run-side-by-side). The changed roles get no priority line of their own: they rotate through their combinations like every other role, and a manual run with a priority line covers all of them. A red lint or unit suite still ends every row that has not started. Adding the label starts a fresh run; removing it changes nothing until the next push.

### 10. Installation Tests 📦

The install-test workflows listed in the `Infrastructure tests` table of [workflows.md](../../tools/github/actions/workflows.md) run in parallel once `code-quality-gate` is green. All of them MUST pass `test-install-gate`.

### 11. Development Environment 🛠️

The `test-workspace` stage runs the workspace workflow listed in the `Infrastructure tests` table of [workflows.md](../../tools/github/actions/workflows.md).

### 12. Done 🏁

The final `done` job aggregates all deploy, install, and development gates. CI is considered green only when this job succeeds.

A green `done` does not prove a deploy, since a skipped chunk passes it too. For an update PR the green run therefore hands over to [entry-pr-green-update-merge.yml](../../../../.github/workflows/entry-pr-green-update-merge.yml), which merges only when the run's `role-runtimes-*` artifacts list every role the PR changes; see the automatic merge section of [configuration.md](../../tools/github/actions/configuration.md).

## Concurrency 🔀

- Two runs that test different commits never share a concurrency group: the group keys of the push, manual and pull request entries, and of every workflow and job below them, hold the commit. Helpers that test nothing, such as the translation of a pull request, keep one group per pull request. No run and no installation waits behind an older commit, unless `CI_CONCURRENCY_SCOPE` is `repo`.
- A new commit cancels the run of the commit before it: [entry-cancel-superseded.yml](../../../../.github/workflows/entry-cancel-superseded.yml) ends the older run through the API, see [cancel/README.md](../../../../scripts/github/cancel/README.md).
- A second run of the same commit enters the same group and cancels the first, for example after a label CI reads.
- `main` is the exception: its runs keep one group without the commit. No automatic trigger cancels there, except a release push, and a manual run (`entry-manual-steer.yml`) replaces the run in progress. See [configuration.md](../../tools/github/actions/configuration.md).

See [configuration.md](../../tools/github/actions/configuration.md) for all repository variables that control CI behaviour.

## Fork PRs 🍴

Fork PRs run under the `pull_request` event without write permissions. Privileged steps (image builds, package writes) run via `pull_request_target`. The fork CI waits for those privileged images before proceeding. See [pull-request.md](pull-request.md) for the contributor-facing fork workflow.

For an **untrusted** fork PR the privileged `pull_request_target` jobs stop at the `🛡️ Gate fork trust` job: it fails, so neither the image build nor the mirror producer runs fork content next to the `packages: write` token, and the fork's `pull_request` run fails its prerequisite wait as soon as that run ends. Because `actions/checkout` otherwise refuses to fetch a PR ref under `pull_request_target`, the source checkouts set `allow-unsafe-pr-checkout: true`; the lint `tests/lint/repository/test_workflow_fork_checkout_gated.py` fails any `pull_request_target` job with such a checkout that does not need the gate.

### Trusted fork PRs 🔓

When a maintainer applies the `🛡️ Trusted` label, the commit at the head of the fork PR is treated as deliberately released code:

- The privileged `pull_request_target` build and the mirror producer check out that commit by its id (`head.repo.full_name` @ `head.sha`), so a push that arrives in between is not picked up.
- The trusted mirror producer receives the Docker Hub mirror credentials; untrusted fork PRs get no privileged job at all.
- A fork-sourced build imports the shared `buildcache-<arch>` registry cache but never exports to it, so only base-sourced builds write the cache every trusted build reads.
- The built image **keeps the merge-SHA tag** (`ci-<merge_sha>`) so the `pull_request` orchestrator finds it unchanged and no consumer workflow has to know about the label.

Security gates:

- The `🛡️ Trusted` label is the only way a fork PR reaches the privileged build and mirror. Restrict who may set the label via repository label permissions / branch protection so only maintainers can grant it. Only the event that sets the label opens the gate. The label stays on the PR across later pushes but releases none of them: read the new commit, remove the label and apply it again. Set `🧩 Subset` or `🏃 Marathon` before `🛡️ Trusted`, because the run a later label starts finds the gate closed.
- Build-orchestration scripts (`scripts/image/push.sh` and the helper checkout) always come from the base repo at `github.sha`; only the Docker build **context** (`_src`) is the fork head. `persist-credentials: false` keeps the token out of the source checkout, and `USE_NIX_TOKEN` stays disabled for fork-sourced builds.
- Fork `pull_request` runs always receive a read-only token (GitHub-enforced); the label never grants write tokens or secrets to the untrusted event.

Both events carry a `labeled` trigger, so applying the `🛡️ Trusted` label starts fresh runs that already observe it: the `pull_request_target` build takes the released commit, and the `pull_request` run waits in `wait-fork-prereq-run` until that build has published the images. No extra push is needed. (Re-running an existing run does not pick up a new label, because GitHub replays the original event payload.) Only the labels CI reads (`🧩 Subset`, `🛡️ Trusted`, `🏃 Marathon`) start a fresh run; any other label gets a concurrency group of its own and skips every job, so it neither cancels nor restarts the running pipeline.
