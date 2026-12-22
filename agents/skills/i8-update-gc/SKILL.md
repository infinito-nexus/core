---
name: i8-update-gc
description: >
  Close the older open updater pull requests of every update stream whose CI
  failed entirely and whose files the newest pull request of the stream covers:
  run `scripts/github/update/gc.sh` as a dry run, show the list, then
  run it for real. Trigger on /i8-update-gc or when the operator asks to
  garbage-collect superseded update pull requests. Infinito.Nexus specific.
routines: []
---

# Garbage-Collect Update Pull Requests

Follow the instructions from AGENTS.md, then run the collector that the
`cron-update-gc.yml` workflow runs nightly and after every update PR's CI run, with the operator's own `gh` login.

## Rules

- Per update stream (the branch without its `-<YYYYMMDD>-<fingerprint>` suffix)
  with two or more open pull requests of the updater app from this repository,
  the newest stays.
- An older one closes with a comment linking the newest only when its files are
  a subset of the newest one's and every CI run of its head commit failed,
  was cancelled or timed out, with none queued, in progress or successful.
- An older one with a commit the updater did not author is never closed; the
  collector posts one comment on the newest pull request that names it and its
  extra commits, and does not repeat it.

## Steps

1. Dry run, which changes nothing:
   `REPOSITORY=infinito-nexus/core APP_LOGIN='infinito-nexus-updater[bot]' DRY_RUN=true bash scripts/github/update/gc.sh 2>&1 | tee /tmp/update-gc-1.log`
2. Show the operator the list: which pull requests it would close, which stay
   open and why, which would be noted on the newest.
3. Run it for real, only after the operator confirmed the list, with the same
   command and `DRY_RUN=false`, logging to `/tmp/update-gc-2.log`.
4. Report the pull requests it closed and noted, read from that log.
