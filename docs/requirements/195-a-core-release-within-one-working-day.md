# 195 - A Core Release Within One Working Day

## User Story

As the operator, I want a release of the core to be out within one working day after my decision, so that repaired faults reach every server soon and the checks stay as thorough as today.

## Context (2026-12-25)

- The last release is 17.0.0 of 2026-11-08. The security audit of the next one covers all changes since then at once and had to be split into twelve parts.
- The release notes are written from the whole range at the end. Changes that need work on a server have to be found again at that point.
- A full run of `main` takes five to six hours. A release needs one full green run on exactly the released commit.
- [097](097-release-skills.md) describes how the texts of a release are made. This requirement is about what has to be ready before the decision.

## Decisions

Decisions 1 to 3: operator, message `e79188dd58819f3e` of 2026-12-23 and card `1b9f8ff699b28492` of 2026-12-25.
Decisions 4 to 7: proposal of the implementing agent.

1. **The quality stays the same.** Nothing that is checked today is left out, it only happens earlier.
2. **The security audit is done per pull request at its merge.** The release joins the results. Not chosen: one block before each release.
3. **A release every two weeks when `main` is green.** Not chosen: only on the operator's word. The operator still decides on every single release.
4. **One full green run of `main` is the only thing that is waited for.** It must be of the released commit.
5. **A pull request brings its own release note.** The author knows best what changed and what a server needs.
6. **A gap stops the release, not the merge.** A merge without a note or audit result is listed at once, so that it is closed long before the release.
7. **A critical or high finding is repaired before the release.** Smaller ones become issues.

## Approach

```mermaid
flowchart TD
    A["🔀 Pull request"] --> B["📝 Brings its release note"]
    A --> C["🛡️ Audit of its change at the merge"]
    B --> D["📚 Collection grows with each merge"]
    C --> D
    D --> E{"📆 Two weeks over and main green?"}
    E -- "no" --> A
    E -- "yes" --> F{"🔎 Every merge has note and audit, nothing high open?"}
    F -- "no" --> G["📋 List of gaps to their owners"]
    G --> D
    F -- "yes" --> H["🗳️ One card for the operator: release or wait"]
    H -- "release" --> I["🏷️ Version, changelog, tag, published"]
```

## Acceptance Criteria

### Release Notes

- [ ] A pull request that changes the behaviour of a role, a command or a setting brings one note as a file.
- [ ] The note names its kind: breaking, added, changed or fixed.
- [ ] A breaking note says what the administrator has to do on an existing server.
- [ ] A pull request without a note says so in one marked line, and a check on the pull request asks for either of them.
- [ ] The check reads the note as data and runs nothing out of it.
- [ ] One command joins all notes since the last tag into the changelog entry and the upgrade page.
- [ ] The joined text names every merged pull request since the last tag either by its note or in the list of changes without one.
- [ ] After a release the used notes are gone from the repository.

### Security Audit

- [ ] Every merged pull request has one audit result, bound to the content of its change.
- [ ] A result says which files were read, by which method, and what was found.
- [ ] A result is not valid for a change that differs from the one that was read.
- [ ] One command joins the results from the last tag to a given commit and lists every file that no result covers.
- [ ] A file that was changed by several pull requests counts as covered only when its last state was read.
- [ ] Results with findings lie where only the maintainers can read them, and the public repository holds none of them before the repair.

### Decision and Publication

- [ ] One command says in under one minute whether a given commit can be released, and names each gap with its pull request.
- [ ] It says yes only with a full green run of exactly this commit, all notes, all audit results and no open critical or high finding.
- [ ] Every two weeks, when it says yes, the operator gets one card with the notes and two choices: release now, or wait.
- [ ] Without a choice of the operator nothing is released.
- [ ] After the choice, version, changelog, tag, images and release page are made without another manual text.
- [ ] A step that fails can be started again and does not make a second tag.

### Measured

- [ ] The time from the choice to the published release is written down for every release.
- [ ] It is below eight hours for two releases in a row.
- [ ] The first release after this requirement is compared with 17.0.0: the same kinds of checks, with the place where each one now runs.

### Tests

- [ ] Unit: joining the notes keeps every kind, reports a missing one, and refuses a note without a kind.
- [ ] Unit: joining the audit results reports an uncovered file, a changed file and an open high finding.
- [ ] Integration: in a small repository with three merges, the command names the gap, and after closing it says yes.
- [ ] Integration: a second start after a failed step continues and makes no second tag.

## Open Points

- The notes of the merges before this requirement are written by hand for the next release.
- The audit itself is a tool of the quality repository. Whether it can already read the change of one pull request is checked first; a missing part is built there.
- Who audits a pull request of a person outside the team, and when, is decided with the first such case.

## Cross-linking

- Issue: opened with this document.
- Pull request: to be named by the implementing change.
