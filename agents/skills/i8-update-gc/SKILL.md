---
name: i8-update-gc
description: >
  Close the older open updater pull requests of every update stream that a
  newer pull request of the same stream supersedes: CI failed entirely and the
  newest one covers its files. Run `scripts/github/update/gc.sh` as a dry run,
  show the list, then run it for real bound to that list. Trigger on
  /i8-update-gc or when the operator asks to garbage-collect superseded update
  pull requests. Infinito.Nexus specific.
routines: []
---

# Garbage-Collect Superseded Update Pull Requests

Follow the instructions from AGENTS.md, then run the collector that the
`cron-update-gc.yml` workflow runs nightly and after every update PR's CI run, with the operator's own `gh` login.

## Rules

- Per update stream (the branch without its `-<YYYYMMDD>-<fingerprint>` suffix)
  and base branch with two or more open pull requests of the updater app from
  this repository, the newest stays.
- An older one closes with a comment linking the newest only when its files are
  a subset of the newest one's and every CI run of its head commit failed,
  was cancelled or timed out, with none queued, in progress or successful.
- Right before the close, the collector reads the older pull request, its CI
  and the newest pull request again; a moved head, a restarted run or a newest
  pull request that closed or moved keeps the older one open.
- While `CI_ENABLE_AUTO_BASE_MERGE` is on, a pull request whose CI failed for
  lagging its base belongs to the lagging-base repair; the collector takes it
  over only once the repair cannot merge (conflict or draft) or the head no
  longer lags.
- An older one with a commit the updater did not author is never closed; the
  collector posts one comment on the newest pull request that names it, its
  head and its extra commits, and does not repeat it for that head.
- A live run closes only the pull requests the confirmed dry run listed, each
  at the head commit the dry run judged.

## Steps

1. Dry run, which changes nothing:
   `REPOSITORY=infinito-nexus/core APP_LOGIN='infinito-nexus-updater[bot]' COLLECTOR_LOGIN="$(gh api user --jq .login)" RUNS_GH_TOKEN="$(gh auth token)" BASE_MERGE="$(gh variable get CI_ENABLE_AUTO_BASE_MERGE --repo infinito-nexus/core)" DRY_RUN=true bash scripts/github/update/gc.sh 2>&1 | tee /tmp/update-gc-1.log`
2. Show the operator the list: which pull requests it would close, which stay
   open and why, which would be noted on the newest.
3. Run it for real, only after the operator confirmed the list, with the same
   command, `DRY_RUN=false` and `CONFIRMED` set to the value of the last
   `CONFIRMED=` line of `/tmp/update-gc-1.log`, logging to
   `/tmp/update-gc-2.log`. A pull request that became eligible after the dry
   run stays open; show it in a new dry run instead.
4. Report the pull requests it closed and noted, read from that log.
