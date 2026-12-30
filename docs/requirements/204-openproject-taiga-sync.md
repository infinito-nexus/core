# 204 - OpenProject and Taiga Show the Same State

## User Story

As a member of a team that uses Taiga and OpenProject on one server, I want both to show the same work, so that it does not matter where I change it.

## Background

No finished two-way sync between OpenProject and Taiga was found on 2026-12-29.
Both apps send signed notices about changes ([OpenProject](https://www.openproject.org/docs/system-admin-guide/api-and-webhooks/), [Taiga](https://docs.taiga.io/webhooks.html)).
The guide of Taiga names no notice for epics, so a regular comparison runs beside the notices.
The sync runs on the engine of [203](203-web-app-nodered.md).

## Confirmed Decisions

| # | Decision | Source |
|---|---|---|
| 1 | Synced are projects, user stories, tasks, epics, sprints, issues, comments and attachments, with title, text, status, assigned person and date. | Operator, 2026-12-29, decision 10695f42626a669c |
| 2 | The newest change wins, per field. | Operator, 2026-12-29, decision 9831b32e64905b35 |
| 3 | The sync runs within one server. Two servers are never connected. | Operator: private work stays apart from the work of Infinito.Nexus |
| 4 | It runs on Node-RED. | Operator, 2026-12-29, decision 9dc07882eb4634ca |

## What Belongs to What

| Taiga | OpenProject |
|---|---|
| Project | Project |
| Epic | Epic |
| User story | User story |
| Task | Task below the user story |
| Issue | Bug |
| Sprint | Version |
| Comment, attachment | Comment, attachment |

Times, costs and plans exist only in OpenProject and stay there.

## Acceptance Criteria

### First step, a trial

- [x] One test project syncs title and status of user stories in both directions.
- [x] The trial names in its report whether both apps give the time of a change per field; where one does not, the sync finds the change by comparing with the last known value.
- [ ] The next steps start only after the trial has passed its tests in Compose.

### Sync

- [x] Only projects that are switched on are synced; the default is none.
- [ ] Each row of the table above is created and changed in both directions.
- [x] A change of the status in one app and of the date in the other, made at the same time, are both kept.
- [x] When both apps changed the same field, the later change stands in both, and the other value is kept as a comment.
- [ ] Comments show who wrote them, also when that person has no account in the other app.
- [ ] People are matched by their Keycloak identity, never by name alone.
- [x] An item deleted in one app is closed and marked in the other, never deleted.
- [x] The accounts of the sync see only the projects that are switched on, and none of them is an administrator.
- [x] A private project is never visible to more people in the other app; the sync refuses to switch it on when the members differ, and says why.

### Safety

- [x] A change made by the sync starts no further change.
- [x] A notice with a wrong signature is refused.
- [ ] The same notice twice, or a restart in the middle of a run, creates nothing twice.
- [x] A change made while the sync was off arrives after it is on again.
- [x] When a project is switched on that has items in both apps, a dry run shows first what would be joined, created or changed.

### Tests

- [x] The rules have unit tests without Node-RED and without either app.
- [ ] An end-to-end test with both apps shows a person changing a user story in Taiga and finding it in OpenProject, and the other way round.
- [ ] An end-to-end test shows the conflict of one field and the kept comment.

### Documentation

- [x] A page in plain words shows how a project is switched on, what is synced and what happens in a conflict.

## Report of the Trial

The trial syncs title and status of the user stories of one project.
It ran on 2026-12-29 with the engine of [203](203-web-app-nodered.md), PostgreSQL 16 and Taiga 6.10.1 as real programs.
OpenProject first answered through a stand-in written after the source of its version 18.0.3.
Later the same day the trial ran again with OpenProject 18.0.3 itself, started without a container from the files of its image, with the same result.
A run of both applications in Compose is still open.

| Question | Taiga | OpenProject |
|---|---|---|
| Time of a change per field | Yes. The history of an item names the time, the person, and the old and new value of every field. | Not as a value of its own. An activity names its time and the person, and describes the change in a sentence that starts with the label of the field. |
| How the sync finds the time | It reads the history. | It reads the activities as an account whose language is English, and looks for the label. Without such a sentence the time of the last change of the whole work package counts. |
| How the sync finds a change | It compares with the last known value of the field. | The same. |
| Two writers at once | The version is checked per field. | The version is checked per work package; a stale one is refused. |

What the trial showed:

- A story made in one application arrives in the other, with its status, in both directions.
- A changed title and a changed status arrive in both directions, and the change of the sync starts no other one.
- A status changed on one side and a title changed on the other are both kept.
- When both sides change the title, the later one stands in both, and both items get one comment with the other value.
- A change made while the engine was stopped arrives after it runs again, once.
- The notices of Taiga carry the signature the rules check.

## Report of the Full Sync

The rest of the table ran in the same way on the same day, with the engine, PostgreSQL 16 and Taiga 6.10.1 as real programs.
Every single field ran with the stand-in for OpenProject, and the cases below ran again with OpenProject 18.0.3 itself.
The accounts were made by the scripts the deploy runs, and the account of the sync held exactly the permissions `meta/services.yml` of [web-app-openproject](../../roles/web-app-openproject/README.md) declares.

What it showed:

- Sprints, epics, user stories, tasks and issues arrive in both directions, with their places in the tree, and every field of them changes in both directions.
- A status changed in Taiga and a date changed in OpenProject at the same time are both kept.
- Comments arrive with their writer. A changed original changes the copy, a deleted one is marked.
- Files arrive with their bytes.
- A deleted item is closed and marked on the other side.
- A person who can read the work on one side only stops a private project, and the reason is shown.
- A role in Taiga that hides a kind of item stops a private project until it shows it.
- A project that cannot be read fails alone, and the others go on.

The run with OpenProject itself found three faults the stand-in had hidden, and all three are repaired:
OpenProject refuses a webhook without a description, it calls the field of the version by another name in its activities, and it drops the dates of an item when that item gets its first child.

What the applications do not allow, and what the sync does instead:

| Limit | Way taken |
|---|---|
| Taiga works out by itself whether a sprint is closed. | Names and dates of a sprint are synced, its closing is not. |
| An epic of Taiga has no date. | The date of an epic stays in OpenProject. |
| A user story of Taiga can have several epics, a work package has one parent. | The sync keeps the epic that belongs to the parent and leaves the others alone. |
| A task of Taiga takes the sprint of its user story. | The version of a task is not synced on its own. |
| Taiga gives no sign when a comment is edited. | The sync reads all comments once an hour. |
| OpenProject joins the changes of one person within a few minutes. | The time of such a change is the time the first of them was made. |
| OpenProject waits five minutes before it sends a notice, and sends none to a private address. | The regular look every five minutes finds the change. The guard of OpenProject stays as it is. |
| OpenProject works out the dates of an item from its children as soon as it has one. | The sync sets the item back to dates of its own after it made the first child. |
| OpenProject gives the same answer for a deleted work package and for one that moved to a project the sync cannot see. | The counterpart is closed in both cases, and the comment there names both reasons. |

A run in a deployment, with the browser tests, is still open.

## Out of Scope

- A sync between two servers.
- Times, costs and plans of OpenProject.
- Moving the old data of OpenProject.
