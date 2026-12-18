---
name: i8-quality-high
description: >
  Run the full quality gate (make quality-high: docs, autoformat, then the whole
  test suite and every lint target in parallel) in a loop until it is green end
  to end. Trigger on /i8-quality-high or when the operator asks for the high
  gate before a commit, a pull request, or a release. Infinito.Nexus specific.
routines: []
---

# High Quality Gate

Follow the instructions from AGENTS.md, then drive `make quality-high` to green.
It runs `make autoformat`, then `make test` and `make lint` (every lint target)
in parallel, so a pass takes as long as the slower of the two phases.

Both phases run in the shared test runner `infinito-test-<hash>` of this checkout's toolchain image, with the checkout as working directory, and the gate starts no deploy stack (`coredns`, `infinito`, `target`, `target-resolver`).
The first test or lint call on the machine starts that runner, and every later call from a checkout with the same image reuses it.
`make test-runner-status` shows the runner, whether it runs and the worktree roots it mounts; `make test-runner-down` removes it, and the next call starts a new one.
With `INFINITO_STACK_NAME` set, the gate runs in that stack's `infinito` container instead.

The fix loop and its forbidden shortcuts are those of the `kvb-code-test` skill's
fix mode; this skill only pins the command and how to read its result.

## Running a pass

Run it in the background, streaming the full output to a log, and give the
operator the literal command to follow it:

    make quality-high 2>&1 | tee <logdir>/make-quality-high-<N>.log
    tail -f <logdir>/make-quality-high-<N>.log

`<logdir>` is the log directory of the *Command output logging* rule in `AGENTS.md`; the operator gets it expanded.

Increment `<N>` per pass so runs stay comparable. Nothing else may run while it
does — no other test, script, or agent. The wall-clock budgets fail under
self-made load, and a stale `.ansible/.lock` from a parallel run breaks
ansible-lint silently.

## Reading the result

Judge by the `📊 per-target wall-clock` tables (one for the test phase, one for
lint, and a last one for the two phases) and the last `FAILED TARGETS:` line,
which names every failed test and lint target of both phases. Never judge by
the pipe exit code, which is unreliable here. `docs` and `autoformat` write to the tree: run `git status`
after every pass and treat an unexpected diff as a finding, not as noise.

## Fixing

Every failure is fixed at its root. A lint hit is resolved by deleting the
offending construct, not by a `nocheck` marker, a loosened rule, or a target
dropped from the gate — any suppression needs the operator's explicit approval
and a stated reason.

Re-run the specific failing target first (`make test-unit`, `make lint-ansible`,
…), then the full `make quality-high` before declaring the gate green: a fix that
breaks a neighbouring target is not a fix.

## Working mode

Begin by clarifying every open requirement with the `kvb-think-listen` skill,
escalating any root-cause question you are not ~99% sure of to the
`kvb-think-dialectic` skill, then work under the `kvb-org-robot` skill until both phases pass clean. Report
fix confidence and break risk as the `kvb-check-score` block: the two lines
`score.py` prints, pasted verbatim. Do not commit unless the operator asked for
a commit.
