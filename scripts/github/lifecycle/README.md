# Lifecycle Wave 🌱

Shell helpers that drive the weekly [cron-lifecycle-wave.yml](../../../.github/workflows/cron-lifecycle-wave.yml) workflow.

| Script | Purpose |
|---|---|
| [previous_plan.sh](previous_plan.sh) | Downloads the `LIFECYCLE_PLAN_ARTIFACT` plan of the newest successful earlier wave run into `LIFECYCLE_OUT_DIR/previous/plan.json`; when no earlier run carries one, it writes an empty plan there and says so in the log. |
| [propose.sh](propose.sh) | Writes the production inventory from `LIFECYCLE_INVENTORY_YAML`, runs `infinito meta roles lifecycle evidence --live` with that previous plan and then `infinito meta roles lifecycle wave`, which applies the changes, takes back every change the `lifecycle-reference` or `eol-dependency` rule rejects, and writes `commits.tsv` and `body.md` into `LIFECYCLE_OUT_DIR`. |
| [open_pr.sh](open_pr.sh) | Commits each line of `commits.tsv` as its own commit, force-pushes the wave branch and opens or refreshes the one wave pull request; an empty `commits.tsv` opens none. |

Every setting arrives as an environment variable from the workflow, and a missing one aborts the script with its name.
Helpers MUST NOT be called from another workflow: the `CI_ENABLE_AUTO_UPDATES` gate and the upstream repository check live at the workflow's job level.

For what counts as evidence see [lifecycle.md](../../../docs/contributing/design/role/services/lifecycle.md#promotion-on-evidence-).
