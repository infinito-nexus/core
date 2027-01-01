# 216 - Source Code in Git Is Protected

> Approved by the operator on 2027-01-01. Nothing in this document is built yet.

## User Story

As the platform operator, I want to be told when somebody changes the code of a repository on a forge of the platform without going through the review, so that I can undo the change before it reaches a server.

## Context (2027-01-01)

[Requirement 169](169-wazuh-watches-every-app.md) (Wazuh Watches Every App) connects every app to Wazuh. It leaves the source integrity of Git repositories out and names section G of requirement 059 as the earlier draft, which is not on main. This document takes up section G, [point by point](#what-becomes-of-section-g-of-059).

### What main has already

- Gitea 28.5.0 ([services.yml](../../roles/web-app-gitea/meta/services.yml)) and GitLab Community Edition 19.7.0 ([services.yml](../../roles/web-app-gitlab/meta/services.yml)). There is no role for Forgejo.
- A check of the `workspaces` organization in Gitea at every deploy that has workspaces switched on ([gitea_workspaces.py](../../roles/web-app-gitea/filter_plugins/gitea_workspaces.py), called by [check.yml](../../roles/web-app-gitea/tasks/utils/workspaces/check.yml)). It fails on a third deploy key, a second writing key, a collaborator and a team with too many rights. It reads one database snapshot ([workspaces-snapshot.sql](../../roles/web-app-gitea/files/sql/workspaces-snapshot.sql)). This requirement keeps it and does not repeat it.
- The rule of [114](114-inventory-commit-pinned-per-task.md), decision 3: in a workspace repository only the writing deploy key of the store pushes to `main`, and the store protects the branch itself.
- Gitea's access log on the console with address, account, method, path and status ([access-log.tmpl](../../roles/web-app-gitea/files/access-log.tmpl)).
- Health checks with a timer whose failure is reported through [sys-ctl-alm-compose](../../roles/sys-ctl-alm-compose/README.md), for example [sys-ctl-hlth-runtime](../../roles/sys-ctl-hlth-runtime/README.md).

[PR #1231](https://github.com/infinito-nexus/core/pull/1231) holds a first version for GitHub, Gitea and GitLab that is not on main: `sys-ctl-hlth-git-settings`, `sys-ctl-hlth-deployed-code` and `web-svc-git-webhook`.

### Who sees what

Read in the source of Gitea 28.5.0 and in the documentation and source of GitLab Community Edition at 19.6.0-pre, because 19.7.0 was not readable when this was written. Part G0 repeats the GitLab column at the version main runs.

"Refuses" means with the protection of [Decision 2](#decisions) switched on. "History" is the activity list that both forges offer over their API. It names the account and the branch or tag, and for a push to a branch the old and the new commit.

| Event | Gitea refuses | Gitea shows | GitLab CE refuses | GitLab CE shows | Only the check from outside |
| --- | --- | --- | --- | --- | --- |
| Rewritten protected branch | yes | history, without the word "forced" | yes | history, without the word "forced" | that the old commit is no longer part of the branch |
| Deleted protected branch | yes | history | over Git: yes. Through the web page or the API a maintainer may, except for the default branch | history | nothing more |
| Moved or deleted release tag | yes | history. A moved tag looks like a new one, without the old commit | over Git: yes. Through the web page or the API a maintainer may delete it | history | that the tag names another commit than before |
| Unsigned commit, or one signed with a foreign key | unsigned: yes. A foreign key only when the forge does not know it | the state of the signature beside the commit, no record | no, paid editions only | same | that the key is not on the list of the inventory |
| Change without pull or merge request | yes | history shows the push, not the missing request | yes | same | that no merged request holds the commit |
| Protection changed or switched off | no, a right of every repository administrator | audit log | no, a right of every maintainer | request log: page, account, time and filtered parameters | what the protection is now |
| New deploy key | no | audit log | no | request log | keys written straight into the database |
| New access token | no | audit log, but not for a token made on the command line | no | request log | tokens made on the command line |
| New member or administrator | no | audit log | no | request log, for members also a system hook | members written straight into the database |
| Changed webhook | no | audit log | no | request log | what the webhook is now |
| Changed Git hook | yes, as long as Git hooks stay off, which is the default | access log: page and account only | the application does not offer it | nothing | what the hook is now |
| New or changed runner | no | access log: page and account only | no | request log | what the runner may do now |
| Changed default branch | no | audit log | no | request log | what the default branch is now |

Three facts carry the decisions:

- Gitea 28.5.0 has an audit log of its own. It is off by default, is written only to the table `audit_event` of the database and has no API. It holds account, kind of credential, address and time, and no Git push.
- GitLab Community Edition has nothing comparable. The list of audit events, the refusal of unsigned commits and required approvals belong to the paid editions.
- Neither forge marks a push as forced in its history. Whether history was rewritten can only be told by somebody who remembers the old commit.

## Words

- **Forge**: Gitea or GitLab on this platform, and Forgejo once a role for it exists.
- **Watched repository**: a repository of an organization or group that the inventory lists as protected.
- **Protected branch**: the default branch of a watched repository and every branch the inventory adds.
- **Release tag**: a tag of a watched repository that matches the pattern of the inventory.
- **Witness**: the check outside the forge that remembers the last commit of every protected branch and release tag.
- **Exception**: an entry of the inventory that lets one account (Gitea only) or one writing deploy key push directly to the protected branches of one repository.
- **Finding**: as in 169, an entry in the findings index of Wazuh or an alert of a monitor that counts. Every finding of this requirement is of the first kind.

## Decisions

Confirmed by the operator with the approval of this document; do not re-litigate.

1. **Three layers, each for what the others cannot do.** The forge refuses. Its own records say who did what. The witness proves that the history is still the one it saw before. Rejected: trusting the forge alone, because whoever takes over the forge also controls its rules and records.
2. **The deploy sets the protection of the watched repositories.** No direct push, no force push, no deletion, release tags fixed. In Gitea site administrators are bound as well (`block_admin_merge_override`). Rejected: only reporting a missing protection, because a refused push needs no repair. Exceptions are possible for an account on Gitea and for a deploy key on both forges, because the free edition of GitLab lets only roles and deploy keys push. Gitea opens a branch to all writing keys of a repository at once and calls each of them `(deploy-key)` in its history, so such a repository may hold exactly one writing key. Two values per organization stand in `meta/services.yml` and are off: a second person must approve, and Gitea refuses unsigned commits. The protection that 114 gives the workspace repositories stays untouched, and the key of the store is an exception for the witness.
3. **The witness asks, the forge does not call.** Every five minutes it reads branches, tags and the history through Git and the API. Rejected for now: the webhook receiver of #1231. It answers in seconds, but adds an address that accepts data from outside, a secret per forge and the handling of forged, repeated and oversized deliveries, and GitLab's payload does not say "forced" either.
4. **The witness keeps commits, not code.** It fetches with Git's own filter for commits only, so its store holds who, when, signature and parents, and no file of any repository.
5. **The witness has its own list of accepted signing keys** in the inventory. The deploy gives each forge a key for the merges made on its web page, and that key is on the list. Gitea gets `MERGES = always`, because by default it signs only for users with a key of their own and a second factor. Where an edition cannot sign them, an unsigned commit counts as accepted only when the forge names it as the merge commit of a merged request. The forge's own word "verified" does not count, because a key added to the forge would then pass.
6. **Gitea's audit log is switched on and carried out of the database within a minute**, into the journal and from there to Wazuh, like every other log line of 169. Rejected: reading it once a day, because whoever can write the database can empty the table. The table keeps its rows for 30 days, which is the default of Gitea, and the value stands in `meta/services.yml`.
7. **What no record shows is compared with an expected state.** Keys, tokens, members, webhooks, Git hooks, runners, protections, default branch and visibility of the watched repositories stand in a reviewed file. The check reports every difference and generates the file once, so that nobody types it. The file belongs to the inventory and never to this repository, because it names accounts.
8. **"Not checkable" is an answer, "no difference" is not its replacement.** A forge that cannot be reached, a missing right or a field that an edition does not offer is named as such.
9. **The adapters of #1231 are carried over**, its author is credited in the commits, and they get what they lack: tags, runners, tokens, Git hooks and protection rules with a pattern.
10. **Only rules that read one line.** No monitor is added, so the shared budget of 169 stays as it is.

## Approach

```mermaid
flowchart LR
    P["👤 Push, settings change"] --> F{"🛡️ Forge: allowed by the protection?"}
    F -- "no" --> R["⛔ Refused"]
    F -- "yes" --> G["📦 Repository on the forge"]
    G --> H["📜 Gitea audit log, GitLab request log"]
    H -- "within a minute" --> J["📝 Journal of the host"]
    G -- "every 5 minutes: commits, tags, history" --> W["👁️ Witness, outside the forge"]
    G -- "every hour: settings" --> S["📋 Check against the expected state"]
    M[("🔒 Commits seen before,<br/>accepted keys")] --- W
    E[("✅ Reviewed expected state")] --- S
    W -- "difference" --> J
    S -- "difference" --> J
    W -- "cannot look" --> A["🔔 Own alert, never an all-clear"]
    S -- "cannot look" --> A
    J --> Z["🚨 Finding in Wazuh, message of 169"]
```

## Acceptance Criteria

Criteria that name no forge are proven once for Gitea and once for GitLab. "Raises a finding" means a finding in Wazuh that names the forge, the repository and the object. A test lifts the protection first where the forge would refuse.

### The forge refuses

"Protected branch" means the default branch and one further branch of the inventory. Where a forge refuses something for the default branch without any setting, the test uses the further branch.

- [ ] A force push to a protected branch is refused.
- [ ] The deletion of a protected branch over Git is refused.
- [ ] A direct push to a protected branch without a pull or merge request is refused.
- [ ] Moving a release tag to another commit over Git is refused.
- [ ] The deletion of a release tag over Git is refused.
- [ ] In an organization that demands a second person, a site administrator of Gitea cannot merge a pull request without the approval.
- [ ] With the value for signed commits switched on, Gitea refuses an unsigned commit on a protected branch.
- [ ] A deploy key with an exception pushes directly to the repository of the exception.
- [ ] The same deploy key is refused on a protected branch of another watched repository to which it may write.
- [ ] An account with an exception on Gitea pushes directly to the repository of the exception.
- [ ] A merge made on the web page of Gitea by a user without a key and without a second factor is signed with the key the deploy gave it.
- [ ] A protection that was removed by hand is back after the next deploy.
- [ ] A second deploy without a change of the inventory reports no change for the protections.
- [ ] The protection of a workspace repository is the same before and after a deploy.

### The witness

- [ ] A force push to a protected branch raises a finding with the old and the new commit within 10 minutes.
- [ ] That finding names the account the forge recorded.
- [ ] A force push that is undone by a second force push before the next run of the witness raises a finding.
- [ ] A deleted protected branch raises a finding.
- [ ] A release tag that names another commit than before raises a finding with both commits.
- [ ] A deleted release tag raises a finding.
- [ ] An unsigned commit on a protected branch that the forge does not name as the merge commit of a merged request raises a finding.
- [ ] A commit signed with a key that is not on the list of the inventory raises a finding, also when the forge shows it as verified.
- [ ] A commit on a protected branch that belongs to no merged pull or merge request raises a finding.
- [ ] A direct push with an exception raises no finding.
- [ ] A pull or merge request with signed commits that is merged on the web page raises no finding.
- [ ] A watched repository that is deleted raises a finding.
- [ ] A watched repository that is renamed raises a finding with the old and the new name.
- [ ] A rewrite that the inventory announces with repository, branch, new commit, reason and end date raises a finding of level informational.
- [ ] The same rewrite with another new commit than the announced one raises a finding of level high.
- [ ] The same rewrite after the end date raises a finding of level high.
- [ ] The first run over a repository raises exactly one finding, "under watch since", of level informational.
- [ ] After a run over a repository with files the store of the witness holds no file content.
- [ ] On a host that runs both, the user of the forge's containers is refused when reading the store of the witness.
- [ ] On such a host the same user is refused when writing to it.

### Records of the forges

- [ ] A protection that is switched off and on again within one minute raises a finding with the account.
- [ ] A deploy key that is added and removed within one minute raises a finding with the account.
- [ ] An access token that is created on the web page and deleted within one minute raises a finding with the account.
- [ ] An event of Gitea's audit log stands in the journal of the host within one minute.
- [ ] After a restart of the reader during a burst of 100 audit events each of them stands in the journal exactly once.
- [ ] A row that is deleted from Gitea's audit table before it is 30 days old raises a finding.
- [ ] The database account of the reader is refused when it writes to the audit table.
- [ ] Once a day the journal holds the record of a deploy key that an account with one empty repository and nothing else added there and removed again.
- [ ] A day without that record in the journal is reported through `sys-ctl-alm-*`.

### Comparison with the expected state

Each change is made in a way that leaves no record in the forge, for example on its command line or in its database, so that the test proves the comparison and not the log.

- [ ] A new deploy key raises a finding within 70 minutes.
- [ ] A second writing deploy key in a Gitea repository whose exception is a deploy key raises a finding of level high.
- [ ] A new access token raises a finding.
- [ ] A new member raises a finding.
- [ ] A new site administrator raises a finding.
- [ ] A changed branch protection raises a finding.
- [ ] A missing branch protection raises a finding.
- [ ] A changed tag protection raises a finding.
- [ ] A missing tag protection raises a finding.
- [ ] A changed webhook raises a finding.
- [ ] A changed Git hook in Gitea raises a finding.
- [ ] A new runner raises a finding.
- [ ] A changed default branch raises a finding.
- [ ] A watched repository that becomes public raises a finding.
- [ ] A repository that is new in a watched organization raises a finding until the expected state holds it.
- [ ] The command that generates the expected state writes a file with which the next check reports no difference.
- [ ] A deploy that renews the tokens of the platform itself raises no finding.
- [ ] The value of a made-up token and of a private key is found in no finding, no report and no expected state.
- [ ] A write request with the credentials of the witness is refused by the forge.
- [ ] A write request with the credentials of the comparison is refused by the forge.

### When the check itself is blind

- [ ] A forge that does not answer raises an alert of its own.
- [ ] The report of that run names the forge as "not checked".
- [ ] A credential that lost a right raises an alert that names what could not be read.
- [ ] A setting that an edition does not offer stands in the report as "not checkable".
- [ ] An empty list of watched organizations is reported as "nothing is watched".
- [ ] An adapter that lacks a function fails the shared set of tests with the name of that function.
- [ ] A made-up forge in the tests is watched after one adapter file is added and no other file is changed.

### Reading a finding

- [ ] Every rule of this requirement passes the lint of 169 for titles and runbook pages.
- [ ] Every runbook page of this requirement names the way back to the state before the change.
- [ ] A rewritten protected branch raises a finding of level high.
- [ ] A moved release tag raises a finding of level high.
- [ ] A deleted release tag raises a finding of level high.
- [ ] A protection that is switched off raises a finding of level high.
- [ ] The steps of the runbook page about a rewritten branch end with the old commit on the branch.
- [ ] After these steps the protection of the branch is the same as before the rewrite.

## Delivery

Paths of new roles are proposals. Ports, networks and the final names are PENDING.

| Part | Content | Paths | Needs |
| --- | --- | --- | --- |
| G0 | Proof on a running Gitea 28.5.0 and GitLab 19.7.0: the table [Who sees what](#who-sees-what), the fetch without file content, the request log in the journal, the signing of merges made on the web page | this document | nothing |
| G1 | Adapters for Gitea and GitLab with the shared tests, carried over from #1231 | `utils/git_forge/` or the target that [160](160-shared-role-code-in-one-module.md) picks | G0 |
| G2 | Protection set by the deploy, list of watched organizations with its two values, exceptions, signing key of each forge | `roles/web-app-gitea/`, `roles/web-app-gitlab/` (`meta/services.yml`, `tasks/`) | G1 |
| G3 | The witness with its store, its key list and announced rewrites | `roles/sys-ctl-hlth-git-history/` | G1 |
| G4 | Gitea's audit log switched on, reader into the journal, daily proof | `roles/web-app-gitea/` | G0 |
| G5 | Expected state, hourly comparison, command that generates it | `roles/sys-ctl-hlth-git-settings/` | G1 |
| G6 | Decoders, rules, samples and runbooks for the lines of G3, G4 and G5 and for the settings pages in GitLab's request log. Rules for sign-in and use of both forges stay with part C2 of 169 | `roles/web-app-gitea/files/wazuh/`, `roles/web-app-gitlab/files/wazuh/`, `files/wazuh/` of both checks | G3, G4, G5 and parts B2 and B4 of 169 |
| G7 | Optional: GitHub as a further adapter | as G1, G3 and G5 | G6 |

G1 to G5 work without 169: until G6 a difference fails the check and is reported like any other failed health check.

## What Becomes of Section G of 059

| No. | Point of section G | Verdict | Reason |
| --- | --- | --- | --- |
| 1 | GitHub: force push raises an alert | changed | The witness finds it on Gitea and GitLab, from GitHub in G7 |
| 2 | GitHub: deleted branch | changed | Same |
| 3 | GitHub: changed workflow file | dropped | A workflow is a file of the branch. It passes the same review, and its push without one is found as such |
| 4 | GitHub: changed branch protection | changed | Record of the forge and expected state, from GitHub in G7 |
| 5 | GitHub: changed ruleset | changed | Same, only in G7 |
| 6 | GitHub: new collaborator | changed | Same as 4 |
| 7 | GitHub: new member of the organization | changed | Same as 4 |
| 8 | GitHub: new deploy key | changed | Same as 4, and extended to access tokens |
| 9 | GitHub: secret scanning alert | dropped | Not a change of the code, and GitHub reports it itself |
| 10 | GitHub: Dependabot alert | dropped | Same |
| 11 | Delivery without a signature is rejected and raises an alert | dropped | No webhook receiver (Decision 3) |
| 12 | Repeated delivery | dropped | Same |
| 13 | Oversized delivery | dropped | Same |
| 14 | Malformed delivery | dropped | Same |
| 15 | GitHub: push without a merged pull request | changed | Taken for Gitea and GitLab, from GitHub in G7 |
| 16 | GitHub: hourly check of the settings, a failed check is never "no drift" | changed | Taken for Gitea and GitLab, from GitHub in G7 |
| 17 | Hosts with a Git checkout: local change, commit not on main or commit that GitHub does not verify | dropped | About a host, not a forge. Needs the witness first and is listed under [Not in This Requirement](#not-in-this-requirement) |
| 18 | Hosts without a checkout record the deployed commit | dropped | Same |
| 19 | GitHub: webhook of the organization, two read-only tokens, generated expected state | changed | No webhook. The generated and reviewed expected state is taken. Read-only credentials are taken |
| 20 | Gitea: signed deliveries for pushes and deletions, others are rejected and raise an alert | changed | The event is taken. The delivery is replaced by asking, so the rejection is dropped with it |
| 21 | GitLab: signed deliveries; the old token alone, a wrong signature and an old timestamp are rejected and raise an alert | changed | Same |
| 22 | Gitea and GitLab: push without a merged request | taken | Found by the witness |
| 23 | Gitea and GitLab: hourly check of the settings, unsupported settings are named | taken | Extended by tags, tokens, runners and Git hooks |
| 24 | Checkouts from Gitea and GitLab are verified through the forge's signature API | dropped | As 17. Where it returns, the own key list of the witness replaces the word of the forge |
| 25 | A new forge takes one adapter and its tests | taken | Without the webhook path |

## Norms

Only texts that were read while writing this. ISO/IEC 27001 was not available, so nothing is claimed for its Annex A.

| Norm, edition | Part | What covers it here |
| --- | --- | --- |
| SLSA v1.2, Source track | Level 2, "History": a protected branch only moves forward, `git push --force` is prohibited | Decision 2, the witness |
| SLSA v1.2, Source track | "Configure the SCS to control access and enforce history": tags are not moved or deleted | Decision 2, the witness |
| SLSA v1.2, Source track | From level 2, "Continuity": a lapse of a control is known | Records of the forges |
| SLSA v1.2, Source track | "Safe Expunging Process" | Not claimed. It allows a rewrite only for legal or privacy reasons, an announced rewrite is open to others |
| SLSA v1.2, Source track | Level 4, "Two-party review" | Not claimed. GitLab Community Edition cannot enforce it |
| NIST SP 800-218 (SSDF) v1.1 | PS.1.1: code is stored with least privilege | Expected state for keys, tokens and members |
| NIST SP 800-53 Rev. 5 (release 5.2.0) | CM-6 d: changes to settings are monitored and controlled | Comparison with the expected state |
| NIST SP 800-53 Rev. 5 (release 5.2.0) | SI-7: unauthorized changes to software are detected | The witness |
| NIST SP 800-53 Rev. 5 (release 5.2.0) | AU-9 b: the deletion of audit information raises an alert | Records carried out within a minute, deleted row |
| OWASP Top 10 CI/CD Security Risks (commit 74b2c790) | CICD-SEC-1: branch protection without exclusions where possible | Decision 2, listed exceptions |
| OWASP Top 10 CI/CD Security Risks (commit 74b2c790) | CICD-SEC-10: audit logs of the source system are switched on and sent to a central place | Decision 6 |
| OWASP ASVS 5.0.0 | 16.4.3: logs go to a logically separate system | Decision 6 |

This requirement does not claim a SLSA level. A level also needs attestations, which are not part of it.

## Answers of the Operator (2027-01-01)

The document follows each of them.

- Which repositories are watched: the organizations and groups listed in the inventory.
- How fast a bypass must be noticed: within ten minutes by asking.
- What happens to unsigned commits: they are reported and not refused.
- Whether a second person must approve: a value per organization, off by default, enforced only on Gitea.
- Whether GitHub is watched as well: later as part G7.

## Not in This Requirement

- Code that runs on a host and differs from the repository. Requirement 169 watches changed files on hosts, and a comparison with the witness can follow as its own requirement.
- Attestations of the source (SLSA Source VSA) and signatures of releases.
- The content of a change: secrets in code, vulnerable dependencies, harmful workflow files.
- The paid editions of GitLab.
- Putting a rewritten branch back automatically. The runbook names the steps, a person takes them.

## Cross-linking

- Draft this builds on: section G of requirement 059 and [PR #1231](https://github.com/infinito-nexus/core/pull/1231).
- [Requirement 169](169-wazuh-watches-every-app.md), decision 15.
- Workspaces in Gitea: [111](111-gitea-repository-per-workspace.md) and [122](122-gitea-workspace-access-levels.md).
- Inventory commits in workspaces: [114](114-inventory-commit-pinned-per-task.md).
- Shared role code: [160](160-shared-role-code-in-one-module.md).
