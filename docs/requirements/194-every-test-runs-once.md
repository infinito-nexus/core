# 194 - Every Test Runs Once

## User Story

As the operator, I want a deploy job to leave out a browser suite that another job of the same run has already passed under the same conditions, so that a run answers sooner and still proves everything it proves today.

## Context (2026-12-25)

- A deploy job installs one role together with the roles it needs, and then runs the browser suite of every one of them.
- In 163 deploy jobs of pull requests from December 24 and 25, 1698 browser suites ran for 60 roles. The suite of `web-app-keycloak` ran in 135 of these jobs, the one of `web-svc-cdn` in 147.
- [#4778](https://github.com/infinito-nexus/core/pull/4778) and [#4788](https://github.com/infinito-nexus/core/pull/4788) are the first half: the suites of `web-app-semaphore` are spread over its variants, and each row runs its part.
- [148](148-faster-and-more-specific-test-selection-with-passledger.md) leaves out unchanged Python tests in local runs. This requirement is about browser suites inside one CI run and shares no records with it.

## Decisions

Decisions 1 to 3: operator, message `af86d2a60c464a51` of 2026-12-23 and card `1b9f8ff699b28492` of 2026-12-25.
Decisions 4 to 8: proposal of the implementing agent.

1. **No coverage is lost over all jobs together.** Updates stay tested, the solution can be checked by a person, and other jobs can use it.
2. **Only the repeated browser suite is left out, the role is still installed.** So every job goes on testing that the roles work together. Not chosen: to leave out the repeated installation too.
3. **It starts with `web-app-semaphore` and `web-app-keycloak`.** The others follow after two green weeks. Not chosen: all roles at once.
4. **A suite is left out only after another job has passed it.** A job never relies on a result that is still to come, so it never waits, and no later failure can make a left-out suite wrong.
5. **The role a job was started for always runs its own suite.** Only the suites of the roles beside it can be left out.
6. **Same conditions means the same key.** The key is a digest of: commit, role, variant, deploy mode, network, distribution, architecture, first deployment or update, the digests of the role's images, the files of its suite, and the settings its suite reads. Values that are new in every installation, such as passwords, count by their name only.
7. **A record is valid inside its own run.** A run of another commit or another pull request never reads it.
8. **In doubt the suite runs.** A missing, unreadable or incomplete record leads to a normal run and never to a red job.

## Approach

```mermaid
flowchart TD
    A["🚀 Job installs its roles"] --> B{"🎯 Suite of the role the job was started for?"}
    B -- "yes" --> R["▶️ Run the suite"]
    B -- "no" --> C{"📋 Role switched on for leaving out?"}
    C -- "no" --> R
    C -- "yes" --> D["🔑 Build the key from the installed role"]
    D --> E{"📦 Passed record with this key in the same run?"}
    E -- "no, or unreadable" --> R
    E -- "yes" --> F["⏭️ Leave out, name the job that passed it"]
    R -- "✅ passed" --> G["📝 Write a record: key, counts, job"]
    R -- "❌ failed" --> H["🔴 Job is red, no record"]
    F --> I["📊 Summary lists run and left-out suites"]
    G --> I
```

## Acceptance Criteria

### Record

- [ ] A suite that passed writes one record with its key, the parts of the key in plain text, the number of passed and skipped tests, and the link of the job.
- [ ] A suite that failed writes no record.
- [ ] A suite that passed only on its retry writes no record.
- [ ] A record holds no password, token or other secret value.

### Leaving Out

- [ ] A job leaves out a suite when a record with the same key exists in the same run.
- [ ] A change of any single part of the key makes the suite run again.
- [ ] The suite of the role a job was started for runs in every case.
- [ ] A record of another run is not read.
- [ ] A record that is missing, cut off or changed makes the suite run, and the job stays green when the suite passes.
- [ ] A job does not wait for the record of another job.
- [ ] A suite that other suites need to run first is left out only when those suites pass without it.
- [ ] A role is switched on in its own `meta/tests.yml`; without this setting its suite always runs.
- [ ] One input of the manual workflow switches the leaving out off for a whole run.

### Visible to a Person

- [ ] The log of a job names each left-out suite, its key and the link of the job that passed it.
- [ ] The summary of a run lists for every role, variant and mode which job passed its suite.
- [ ] The summary turns red when a suite was left out and the job it names did not pass it.
- [ ] The table on a pull request counts a left-out suite as proven only with the link of the job that ran it on the same commit.

### First Two Roles

- [ ] `web-app-keycloak` and `web-app-semaphore` are switched on.
- [ ] A full run of `main` lists the same set of passed combinations of role, variant, mode and test as the last full run without leaving out.
- [ ] The document names the minutes of both runs, taken from the job times.
- [ ] After two weeks without a fault that a left-out suite would have found, the other roles are switched on in one change.

### Tests

- [ ] Unit: the key changes with each of its parts, and does not change with a new password.
- [ ] Unit: failed, retried, foreign, cut off and changed records are refused.
- [ ] Integration: two jobs with stand-ins for the browser run one after another; the second leaves out the shared suite and runs its own.
- [ ] E2E: a manual run with two jobs that both install `web-app-keycloak` shows one passed suite, one left-out suite and the link between them.

## Open Points

- Where the records lie during a run: as artifacts of the run, or in the cache of the workflow. The implementing change measures how soon a record can be read by another job.
- Which settings a suite reads differs by the roles beside it. How often the keys of two jobs really agree is measured before the first suite is left out.

## Cross-linking

- Issue: opened with this document.
- Pull requests: [#4778](https://github.com/infinito-nexus/core/pull/4778) and [#4788](https://github.com/infinito-nexus/core/pull/4788) for the first half, the second half is named by the implementing change.
