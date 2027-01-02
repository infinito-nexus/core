# GitHub Workflow Helpers 🔧

This directory holds the shell helpers that GitHub Actions workflows under [`.github/workflows/`](../../.github/workflows/) call. Helpers are grouped by responsibility into subfolders so each workflow file pulls only from the clusters it actually needs.

## Subfolders 🗂️

| Subfolder | Responsibility |
|---|---|
| [runner/](runner/) | Host-runner hygiene around image builds and deploys (disk, swap, Docker daemon, diagnostics). |
| [mirrors/](mirrors/rank_apt.sh) | Measuring the package mirrors at the start of a job, so that it asks the fastest first and keeps the others as fallback. |
| [cancel/](cancel/) | Cancellation of in-progress workflow runs on PR-close and branch-delete events. |
| [gate/](gate/trusted_label.sh) | What decides whether a job may go on: the privileged images of a fork, its trust label, symlinks in its tree, and in [installation_stop/](gate/installation_stop/refuse.sh) the marks that end installations of a red run. |
| [cleanup/](cleanup/) | Scheduled repository maintenance that prunes stale GitHub resources. |
| [resolve/](resolve/) | Derivation of structured workflow inputs and outputs from repository state. |
| [update/](update/) | The scheduled `🔄 Update versions` pipeline (version bumps and PR open/refresh). |
| [i18n/](i18n/) | Catalog extraction and machine translation for the per-language runners of `🌐 Translate catalogs`. |
| [release/](release/) | Release-time gates that decide whether a tagged commit may be released. |
| [custom_roles/](custom_roles/pull.sh) | Roles from outside core: pulling them, in [verify/](custom_roles/verify/place.sh) the verify run a role repository calls, and in [submission/](custom_roles/submission/) for the official `i8-role-*` repositories the submission check, the core release dispatch and the core installs both need. |
| [lifecycle/](lifecycle/) | The weekly `🌱 Propose lifecycle wave` wave: evidence collection, the per-role commits and the wave pull request. |
| [sync/](sync/) | Mirroring the source repository's `main` into a fork on every push. |

A new helper MUST live in the subfolder that matches its responsibility. New responsibilities MAY motivate a new subfolder, but MUST NOT flatten back into the top level.

For the workflow catalog see [workflows.md](../../docs/contributing/tools/github/actions/workflows.md). For the repository Make target index see [make.md](../../docs/contributing/tools/make.md).
