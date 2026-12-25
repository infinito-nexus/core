# 170 - Role Proof on the Pull Request

**State:** proposal, nobody has accepted it yet.

## User Story

As a maintainer, I want the page of a pull request to show which touched role passed which tests on the commit that would be merged, so that I never take a green job or an old run for a proof.

## Context (2026-12-24)

- The proof of a manual run lies in job logs of about 60 MB each, and the browser reports of one row take 10 to 46 MB.
- A green job was taken for a proof although its test had printed SKIP, and a finished test was reported as missing.
- A command line test that prints SKIP ends with exit code 0, so its job stays green.
- The JUnit report of Playwright writes a flaky test as a passed one; only the HTML report of the same run counts it as flaky.
- 209 of 320 roles can be deployed as a row of their own, and 79 of these hold neither a browser test nor a command line test.
- The log of a swarm row names a command line test without its exit code and output, because that deploy runs without `-v`.

## Decisions

"Task" marks what the order for this work says, "proposal" what its author chose.

1. **A pull request without visible role tests is not mergeable** (task).
2. **One comment per pull request, one commit status, and nothing makes the status required** (task).
3. **A helper role counts as covered when a row ran it, and metadata decides what a helper is** (task). The rule itself is a proposal: no category marks the role invokable, or its metadata leaves CI no mode to deploy it in.
4. **A flaky test counts as passed and is shown** (proposal, open for the owner).
5. **A command line test that prints a SKIP line does not count as passed** (proposal). When it ran other checks too, the page says that it passed in part.
6. **A deployable role without any test stays missing** (proposal, follows from decision 1).
7. **The page judges one run** (proposal). A later run of the same commit replaces the verdict and adds nothing to the earlier one.
8. **Only a pull request into the default branch gets a proof** (proposal). The status belongs to the commit, so a second base with another list of files could turn it green.
9. **A run without a row proves nothing, and a green row with a failed test in its file is not green** (proposal).
10. **A command line test whose result the log does not hold proves nothing and fails nothing** (proposal). A failed one still turns its row red.

## Approach

```mermaid
flowchart TD
    A["🚀 Deploy row ends, green or red"] --> B["🧾 Row writes its result file and uploads it"]
    B --> C{"🔀 Open pull request that merges exactly this commit into main?"}
    C -- "❌ no" --> D["📋 One line in the run summary"]
    C -- "✅ yes" --> E["🔐 Job from main reads jobs, files and changed paths"]
    E --> F{"🔎 File valid and fits one job of this run?"}
    F -- "❌ no" --> G["🔴 Row counts as not green"]
    F -- "✅ yes" --> H["🧮 Verdict per touched role"]
    G --> H
    H --> I["💬 One comment"]
    H --> J["📋 Run summary"]
    H --> K["🚦 Commit status role-proof"]
```

## Acceptance Criteria

### Result file

- [ ] Every deploy row, green or red, except in a run with private custom roles, uploads one `role-proof-<row>` artifact below 1 MiB that names role, variant, mode, network, tunnel, distribution, filesystem and architecture.
- [ ] The file holds passed, failed, flaky and skipped browser tests per role, network, variant and pass, and the result and the SKIP lines of every command line test.

### Table

- [ ] The page lists every role the pull request touches and the tested commit still holds, with each row that ran it, the numbers and a link to the job.
- [ ] A touched role without a passed test stands on top as MISSING, and the reason tells apart: no row ran it, no test of it, only skipped, passed in part, no result in the log, failed.
- [ ] A row without a valid result file is listed, and no role is then reported as never run.
- [ ] A test that passed in a row that is not green carries a warning.

### Comment and summary

- [ ] A second run on the same pull request replaces the comment of the first one.
- [ ] The summary of the run holds the same table.

### Commit status

- [ ] The status `role-proof` on the tested commit is `success` only when the run had a row, no touched role is missing, every row is green and GitHub listed every changed file.
- [ ] The status is `pending` from the moment the job starts to judge until the comment stands, so a job that breaks in between, also because GitHub refuses a call, leaves no older `success` in force and does not turn the run red.
- [ ] A pull request that gets another commit, another base or is closed while the job judges gets neither a comment nor a `success`.
- [ ] No ruleset and no repository setting asks for the status.

### Helper roles

- [ ] A role that CI cannot deploy as a row of its own counts as covered when a row ran it, and no list of role names decides that.

### Security

- [ ] The job that writes to the pull request runs the program of the default branch, and it holds `actions: read`, `contents: read`, `pull-requests: write` and `statuses: write` only.
- [ ] A result file with foreign Markdown, a wrong type, an endless field, another commit or the name of another row reaches neither the table nor a green status.
- [ ] A word in a SKIP line that is no plain word, or that no file of the role and of `test-e2e-cli` holds, stands neither on the page nor in the result file.
- [ ] A row whose job title nobody can read, and a batch that broke before it had rows, count as a row that is not green.
- [ ] A new role in a category that the same pull request adds does not count as a helper.
- [ ] A run in a fork, and a pull request from a fork, write nothing.
