---
name: i8-ci-retrigger
description: >
  Retrigger the failed jobs of a branch's CI runs axis-exact (retrigger, failed jobs neu starten, achsenspezifisch neu starten) as the priority line, the regular line resuming behind the proven stretch: print with make ci-retrigger, then hand the dispatch to the operator as a row. Infinito.Nexus specific.
routines: []
---

Follow the instructions from AGENTS.md. Never push and never dispatch: `gh workflow run` is an `ask` rule, so the dispatch is always an operator row. Building a line from scratch for open questions is the `i8-ci-trigger-priority` skill instead.

# Retrigger runs

## Defaults

Ask nothing; these hold unless the operator says otherwise:

- Hard failures only, exact axes (`--strict`, built into the target). `--roles-only` and `--any-axes` only on the operator's explicit word, through the CLI itself.
- Runs: the ones the operator names (URL or id), the run whose configuration should carry first. None named: the ledger chain, else the latest deploy run on the branch.
- Ledger: one file per branch, `/tmp/ci-ledger/<branch-slug>.json`, the same path for every print and dispatch of that branch.
- Print first, then the dispatch as an operator row.

## 1. Print

In the worktree of the runs' branch:

```bash
make ci-retrigger ledger=/tmp/ci-ledger/<slug>.json runs="<url 1> <url 2>" > /tmp/<slug>-line.txt 2> /tmp/<slug>-summary.txt
```

stdout is the line only; never paste it into the chat or a row, cite the file and its token count. stderr is the summary, plus one `remapped <old> -> <new>` or `dropped <old>: <reason>` line per token whose pinned axis the role no longer offers; report each of them.

| Exit | Meaning | Then |
|---|---|---|
| 0 | line on stdout | check the summary |
| 1 | a token cannot deploy and no remap or drop repairs it | report the token stderr names |
| 2 | argument error, `ledger` missing | fix the command |
| 3 | nothing failed, or every token was dropped | report and stop |
| 4 | the planner aborted on the line | report its message and stop |
| 5 | no deploy run on the branch | name the run |
| 6 | a run could not be read | fix the URL or report the `gh` error |

`Priority rows planned: <P> of <D> discovered` with `P` below `D` means a job limit (`INFINITO_CI_JOB_LIMIT` above 0) cuts priority rows: stop and report it.

## 2. Hand over

Rows of the `kvb-org-operator` skill, in this order:

```bash
~/.claude/skills/kvb-org-operator/scripts/operator.py add <slug>-trigger --dir <abs worktree> --command "make ci-retrigger ledger=/tmp/ci-ledger/<slug>.json runs=\"<url 1> <url 2>\" dispatch=true" --reason "dispatch is an ask rule; <N> tokens, <P> priority rows planned, regular line resumes at <offset>" --check manual
```

- A cancel row (`gh run cancel <id> --repo <repo>`) first, only while a wrong run still deploys on the branch.
- A push row (AGENTS.md, Pushing) ahead of the trigger when the fix is not pushed yet: the dispatch deploys the branch head.
- The trigger row repeats the print's `ledger` and `runs` exactly, or it dispatches a different line; the dispatch appends the new run to the ledger, so the next retrigger needs no `runs`.
- Never `--apps`, `--workspace`, `--chunk-gate` or a hand-set `offset`: the first run's configuration and the computed offset carry over.
