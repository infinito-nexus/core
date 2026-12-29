# 196 - New Authors Agree to the Licence Rule

## User Story

As a new author, I want to agree once, inside my first pull request, to what happens with my contribution, so that nobody has to ask me again and I know what I grant.

## Context (2026-12-25)

- Pull request 4573 changes the licence of core to the Business Source License 1.1. Every author of the past had to be asked by hand.
- GitHub names the author of a commit by login. The name and the address inside a commit are free text and prove nothing.
- [entry-pr-change-role-submission.yml](../../.github/workflows/entry-pr-change-role-submission.yml) is the existing pattern for a check of pull requests from strangers.

## Decisions

Operator, card `1b9f8ff699b28492` of 2026-12-25, on the order of card "Decks 165" of 2026-12-24.

1. **An author agrees by one line in a file of this repository, added in the own pull request.** The commit is the proof, and it stays with the code. Not chosen: an outside service for contributor agreements.
2. **The rule starts only after a lawyer has read the agreement.** It grants rights without an end, so a mistake in it cannot be taken back. Not chosen: start at once with a note that no lawyer has read it.

Implementing agent, proposal:

- **The rule looks forward.** It judges only commits that are newer than its own arrival on `main`. Past authors have answered by hand.
- **The pull request that brings the rule waits for the lawyer.** There is no switch and no draft mark in the repository: what stands on `main` applies.

## Acceptance Criteria

### Agreement

- [ ] `.github/CONTRIBUTOR_AGREEMENT.md` holds the agreement in plain English on one page, with the same text in German below it.
- [ ] The agreement says that the author keeps every right in the contribution.
- [ ] The agreement grants the licensor named in `LICENSE.md`, and any legal successor, a non-exclusive, worldwide, perpetual, royalty-free and irrevocable right to use, change, sublicense and license the contribution under any terms.
- [ ] The agreement covers patents that the contribution would infringe.
- [ ] The author confirms the right to submit the contribution and names parts of others with source and licence.
- [ ] The agreement tells the author that login, day and version are public, stay in the history of the repository and are kept as proof of the granted right.
- [ ] A lawyer has read the agreement before the pull request is merged, and the pull request names the day.

### Agreeing

- [ ] `.github/contributor-agreements.yml` holds one entry per person with the GitHub login, the day and the version of the agreement.
- [ ] A pull request whose authors have all agreed shows a green check.
- [ ] A pull request with an author who has not agreed shows one red check, and its message holds the exact line to add.
- [ ] An entry counts only when the commit that adds it was written by the login it names.
- [ ] An author who agreed to an older version of the agreement is asked to agree to the new one.
- [ ] A commit without a GitHub login is named together with the way to repair it.
- [ ] A bot of this repository passes by its account type and login as GitHub reports them; a person who copies its name does not.
- [ ] A commit older than the arrival of the rule on `main` is not judged.
- [ ] `CONTRIBUTING.md` and the template of pull requests each link the agreement in one sentence.

### Safety of the Check

- [ ] The workflow runs on `pull_request`, holds no secret and has only the permissions `contents: read` and `pull-requests: read`.
- [ ] The script of the check comes from the base branch; the pull request is read as data and nothing of it is executed.
- [ ] A login or a commit text with shell characters changes nothing in what the check runs.

### Tests

- [ ] Unit: one case each for an author who agreed, a new author without an entry, an entry added by somebody else, two authors of whom one is missing, a commit without a login, a bot, a person named like a bot and an old version of the agreement.
- [ ] Integration: a real pull request from a fork turns from red to green after the author adds the line.

## Open Points

- The lawyer decides whether a commit is enough as a declaration and what an employer has to confirm.
- Making the check a required one is a setting of the repository and stays with the operator.
- Depends on pull request 4573.

## Cross-linking

- Issue: opened with this document.
- Pull request: to be named by the implementing change.
