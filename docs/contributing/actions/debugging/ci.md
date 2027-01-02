# CI Failures and Debugging 🐛

If CI fails, follow a clean debugging workflow:

1. Download every failed job's logs and artefacts with the tooling below.
2. Inspect the raw logs to find each root failure, then cluster the failures that share a cause.
3. Decide whether each failure belongs to your branch or to something unrelated.
4. Fix related failures in the same branch.
5. Open an issue for unrelated failures instead of mixing them into your branch.

## Fetching and Clustering 📥

The CLI under [cli/meta/ci/logs](../../../../cli/meta/ci/logs/README.md) pulls a run's job logs and artefacts in one shot and clusters them by root failure.

```sh
# All failed jobs' logs + artefacts into /tmp/logs/<run-id>/ (logs/, artifacts/, jobs.json, summary.tsv)
python -m cli.meta.ci.logs.download <run-url> -f

# Group the downloaded logs by their shared failing task, largest cluster first
python -m cli.meta.ci.logs.analyze /tmp/logs/<run-id>
```

`download` accepts conclusion filters (`-s` success, `-f` failed, `-c` cancelled, `-k` skipped; none fetches all), `-d` for the destination, and `-j` for the worker count. Agents pass `-d <logdir>/ci/<run-id>` and analyze that directory, per the *Command output logging* rule of [AGENTS.md](../../../../AGENTS.md).
The per-job logs carry the real failing task and its error, and the artefacts carry the Playwright `error-context.md`, screenshots, and `playwright-junit.xml`.

### A Runner That Went Away 📡

A job that ends with "The hosted runner lost communication with the server" uploads no artefact, and its log stops too early. GitHub receives a job log in pieces of about 2 MiB, and a lost runner never sends the piece it was writing.

- You MUST NOT take the last task of such a log for the cause, nor its last figures for the state of the host at the end. A Swarm row fills one piece in about an hour, a Compose row in a few minutes.
- Read the `host-metrics` lines for a trend instead. Once a minute they carry the memory, the load, the free disk space and the answer of the GitHub server. A `curl_exit` other than `0` says that the request failed.
- Read the annotation of the job as well. A runner whose disk ran full names the disk there, although its log looks healthy.

## Important 🚨

- You MUST NOT debug from screenshots alone. Use raw logs.
- You MUST NOT commit log files to the repository.
- If a [Playwright](https://playwright.dev/) job fails, you MUST also download the Playwright assets, store them next to the job logs (`/tmp/logs/<run-id>/`, for agents `<logdir>/ci/<run-id>/`), and analyze them together with the logs.

## Manual CI Jobs 🎯

You SHOULD use targeted manual CI jobs instead of rerunning the full pipeline if you only need one focused check.

Prefer the manual workflow in [entry-manual-steer.yml](../../../../.github/workflows/entry-manual-steer.yml):

- Select your branch.
- Use `debian` unless you have a clear reason to use a different distro.
- Limit the run to the affected app when possible.
- Choose the part `deploy` when another run covers the same commit, for example its pull request. It skips the security scan, lint, code tests and install test and installs as soon as its images are built.

This gives faster feedback and protects shared CI runners.

More information [here](https://hub.infinito.nexus/t/infinito-nexus-ci-cd-debugging-guide/462).

## Reproducing Runner Resource Limits Locally 💾

Some CI failures (most notably OOM-kills such as [#162](https://github.com/infinito-nexus/core/issues/162), PeerTube plugin install with `rc=137`) only surface under the memory and CPU ceiling of the GitHub-hosted runner and cannot be reproduced on a workstation with plenty of RAM. To reproduce these failures locally, you MUST cap the resources of the top-level `infinito` service in [compose.yml](../../../../compose.yml) to values that match (or undercut) the runner specs below.

### GitHub-Hosted Runner Specs

All [workflows](../../../../.github/workflows/) target `runs-on: ubuntu-26.04`, the GitHub-hosted standard Linux runner pinned to one Ubuntu release. GitHub still refreshes that image weekly. The `🏃 Update GitHub-hosted runner labels` job of [cron-update.yml](../../../../.github/workflows/cron-update.yml) opens or updates an issue when a newer GA x64 Ubuntu image is listed in [actions/runner-images](https://github.com/actions/runner-images), and `tests/lint/repository/test_workflow_runner_pinned.py` rejects `*-latest` labels. The effective ceiling depends on the repository's visibility and plan:

| Repository / plan                        | vCPU | RAM    | SSD   |
|------------------------------------------|------|--------|-------|
| Public repo (this repo, `ubuntu-26.04`)  | 4    | 16 GB  | 14 GB |
| Private repo on Free / Pro / Team        | 2    | 7 GB   | 14 GB |
| Private repo on Enterprise               | 4    | 16 GB  | 14 GB |

The effective budget for the actual workload is lower than the table suggests because the runner itself plus the nested `infinito` container (systemd, nested Docker, Ansible) reserve a non-trivial baseline. Plan for roughly **1–2 GB of overhead** before any role deploys a service.

For the authoritative specs, see the upstream docs for [standard hosted runners](https://docs.github.com/en/actions/using-github-hosted-runners/using-github-hosted-runners/about-github-hosted-runners#standard-github-hosted-runners-for-public-repositories) and [larger runners](https://docs.github.com/en/actions/using-github-hosted-runners/using-larger-runners).

### Env-Var Knobs

[compose.yml](../../../../compose.yml) exposes three env vars on the `infinito` service that cap its memory, swap, and CPU ceiling. For the authoritative variable reference (names, defaults, purpose) see the SPOT in [compose.yml.md](../../artefact/files/compose.yml.md). This page SHOULD NOT duplicate that table and MUST link back to it when a contributor needs the precise definitions.

### Canonical Reproduction Profiles

Pick the profile that matches the runner you want to mimic:

```sh
# Public repo runner (ubuntu-26.04, 4 vCPU / 16 GB): the default CI target
INFINITO_MEM_LIMIT=16g INFINITO_MEMSWAP_LIMIT=16g INFINITO_CPUS=4 make <target>

# Private repo runner on Free/Pro/Team (2 vCPU / 7 GB)
INFINITO_MEM_LIMIT=7g INFINITO_MEMSWAP_LIMIT=7g INFINITO_CPUS=2 make <target>

# Aggressive OOM reproducer: forces the memory spike that surfaces #162
INFINITO_MEM_LIMIT=4g INFINITO_MEMSWAP_LIMIT=4g INFINITO_CPUS=2 make <target>
```

Verify the caps applied with `docker compose -f compose.yml config | grep -E 'mem_limit|memswap_limit|cpus'` before starting the deploy.
