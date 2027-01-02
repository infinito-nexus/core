# Run Cancellation 🚫

Shell helpers that cancel GitHub Actions workflow runs whose original trigger is no longer relevant.

## Scope 📋

This directory contains helpers invoked from workflows that listen on `pull_request_target`, `push`, and `delete`. The helpers call the GitHub Actions API to cancel runs made obsolete by a closed PR, a deleted branch, or a newer commit on the same PR or branch. Helpers MUST NOT be called from workflows that have not received one of those events, because cancelling unrelated runs would mask real failures and waste accumulated work.

## Superseding runs 🔁

Runs that test two commits never share a concurrency group, because the group keys of their entries hold the commit. So no run parks on `pending` behind an older one, and no group ends the older one either. [entry-cancel-superseded.yml](../../../.github/workflows/entry-cancel-superseded.yml) does that: it calls these helpers on every new commit. It declares no concurrency group, so nothing can hold it back.

The workflow first has to win a runner slot, from the very pool the superseded sweep is using. Measured waits in this repository range from under a minute to about twenty. Until then both runs take runners. A group would end the older run within seconds, but on a long sweep it sometimes failed to, and the newer run then waited behind it for hours.

Three variables decide which runs are superseded:

- `KEEP_NEWEST_PER` — keeps the newest run of each group instance alive and cancels only the older ones. It is what makes the helper safe against races: the head SHA from the event payload goes stale while the job waits for a runner, and a `[skip ci]` or `GITHUB_TOKEN` push moves the branch tip without creating a run at all. Selecting by "not the current head" would then cancel the newest commit's CI and spare the stale one, or leave the branch with no CI at all. Selecting by "not the newest run" cannot, in any ordering.

  The value must mirror how the group of the entry is keyed, its commit left out. `all` treats every matched run as one instance — correct for `global-ci-<repo>-<ref_name>-<sha>`, which spans both `entry-push-latest.yml` and `entry-manual-steer.yml`, so a push must be able to reap a manual sweep. `event` keeps one instance per event name — correct for `pr-ci-<repo>-<event_name>-pr-<number>-<sha>`. A `labeled` run never counts as the newest, and only a newer run of another commit ends it: a label CI does not read puts it in a group of its own, `pr-label-<run_id>`, where it skips every job, and a CI label starts a run of the same commit, which supersedes through `pr-ci-*` itself. Counted as the newest, the no-op run that an update bot's labels start right after `opened` would have the helper cancel the only real run of the pull request, and its green run would never arrive to merge it. Spared for good, a sweep that `🏃 Marathon` started would run on beside the run of the next push. Grouping any finer spares a superseded run: per-workflow grouping leaves the manual sweep alive, because it is the newest run of its own workflow.
- `CURRENT_RUN_ID` — keeps the calling run itself alive.
- `INCLUDE_PATHS` — newline-separated workflow paths, the entries that share one kind of group key. Without it the helpers would also cancel runs no commit supersedes, such as the `cron-*` workflows that listen on `push`. Derive the list from the `concurrency:` blocks, not from what looks related. A value that lists no path at all aborts rather than silently matching nothing.

Leave `KEEP_NEWEST_PER` and `INCLUDE_PATHS` unset to cancel every matching run, as the lifecycle events do — a closed PR and a deleted branch have no run left that deserves to survive. The workflow also mirrors whatever gates the group: `global-ci-*` cancels on every ref except `main` (where only a `Release version ` head commit cancels), so the push job carries the same predicate and does not listen on `main`, leaving the release case to the group, while `pr-ci-*` is declared `cancel-in-progress: true` unconditionally, so the pull request job is ungated too.

`FORCE_CANCEL_AFTER_SECONDS` turns the cancel into an escalation. A cancel request does not stop a running step: the runner asks it to end, and a step that ignores the signal keeps going until its own `timeout-minutes`, which is 350 for a deploy. A superseded sweep can therefore keep its runners for hours after being told to stop -- measured at eight minutes and counting, with ten deploy jobs untouched. After the wait, every run that is still not `completed` gets [`force-cancel`](https://docs.github.com/en/rest/actions/workflow-runs), which bypasses the conditions that keep it alive. The skipped cleanup steps are the price, and for a run that has already been superseded its artefacts are of no use to anyone. Leave the variable unset to cancel and walk away, which is what a closed pull request and a deleted branch want.

Every selected run is attempted before anything is reported; abandoning the rest on the first rejection would leave them burning runners. `HTTP 409` means the run already finished and is not a rejection at all. Any other rejection is logged as an `ERROR` line, but only a denied token fails the job — a rate limit or a run that vanished between listing and cancel is transient, and a red check for those is a red check nobody reads.

"Newest" means the run that entered the group last, so the helpers sort on `run_started_at` and fall back to `created_at`. A re-run keeps the `created_at` of its first attempt while re-entering the group as the newest member, and sorting on `created_at` would cancel it as the oldest.

Two open pull requests that share a head repository *and* a head branch, to different bases, cannot be told apart from the run payload: the runs of a fork PR carry an empty `pull_requests` array, the same `head_branch` and the same `head_sha`. The helper therefore asks the API whether any other open pull request shares that head, and drops the branch matcher while one does — cancelling nothing beats cancelling the wrong pull request. If that lookup itself fails the matcher stays on, because a failed lookup is far more likely than a shared head.

The branch-name matcher normally also requires the run's head repository to be the pull request's own. Two cases relax that: a run whose `head_repository` the API omits, and a pull request whose head fork has been deleted, where the event payload carries no head repository either. Both are matched on the branch name alone, because otherwise their runs would keep going forever — and neither field is something a contributor can influence. The ambiguity check above is what makes that safe: it runs whenever a head branch is known, with or without a repository, so a shared branch name still disables the matcher rather than cancelling the wrong pull request.

For the workflow catalog that drives these calls see [workflows.md](../../../docs/contributing/tools/github/actions/workflows.md).
