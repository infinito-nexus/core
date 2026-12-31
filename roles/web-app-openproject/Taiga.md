# OpenProject and Taiga show the same work

A team can plan in Taiga while another one works in OpenProject.
What one side changes shows up on the other within minutes.

## Switch a project on

No project is synced by itself.
List it in the inventory, below `applications.web-app-openproject`:

```yaml
services:
  nodered:
    syncs:
      openproject-taiga:
        enabled: true
        projects:
          - openproject: garden
            taiga: team-garden
```

`openproject` is the identifier of the project in OpenProject, `taiga` its short name in the address of Taiga.
Deploy OpenProject again, and the sync starts.

| Setting of a project | Meaning |
|---|---|
| `name` | The project is made in the application that does not have it yet, private, under this name. Without it a missing project stops the deploy. |
| `confirmed` | Both projects had items before, and the preview was read. See below. |
| `public` | Everybody may read the project in both applications. A public project is not synced without it. |

## Both projects have items already

The first run then changes nothing.
The page of the runs in Node-RED lists what it would join, create and change.
Items of the same title are joined, all others are created on the other side.
Read the list, set `confirmed: true` for the project, and deploy again.

## What is synced

| Taiga | OpenProject | Fields |
|---|---|---|
| Sprint | Version | Name, start date, end date |
| Epic | Epic | Title, text, status, assigned person |
| User story | User story | Title, text, status, assigned person, due date, sprint, epic |
| Task | Task below the user story | Title, text, status, assigned person, due date, user story |
| Issue | Bug | Title, text, status, assigned person, due date, sprint |
| Comment | Comment | Text and writer |
| Attachment | File | Content, name and who added it |

- Which status belongs to which one stands below `statuses` in [meta/services.yml](./meta/services.yml). A status without an entry is not guessed: the page of the runs names it, and the rest of the item is synced.
- An assigned person needs an account in both applications that signs in through Keycloak, and has to be a member of both projects. Otherwise nobody is assigned on the other side, and the page of the runs says so.
- Taiga switches epics off by default. Switch the module on in the settings of the project to sync them.
- Taiga works out by itself whether a sprint is closed. Closing a version is a decision in OpenProject and stays there.
- A version without a start and an end date does not go over, because Taiga needs both.
- A file with more megabytes than `file_megabytes` is not copied.
- When a run breaks off right after it copied an item, the next one knows the copy by its title. If somebody changed that title in between, both items wait, and the page of the runs names them. Give the copy its title again, or delete it. A sprint is only taken for such a copy while it has the dates of its original.

- A task the sync adds to a user story leaves the finish date of the story as it is. When a person adds the first task in OpenProject, OpenProject lets the dates of the story follow from its tasks, and Taiga shows that date too.

These things stay on their own side:

- Times, costs and plans of OpenProject, and its start date of a work package.
- Internal comments of OpenProject.
- The names and texts of the projects themselves.
- A second epic of a user story in Taiga, because a work package has one parent. The epic that was synced first stays the one of the sync until somebody takes it off.

## How fast it is

The sync looks at both applications every `interval_seconds`, and earlier when one of them sends a notice.

- Taiga sends a notice with every change.
- OpenProject waits five minutes, until a person seems to be done, and sends the notice then.
- OpenProject sends no notice to an address of a private network, as on a server that is not public. Its changes then arrive with the next regular look.

## Comments and files

A copied comment starts with the name of its writer, also when that person has no account in the other application, and ends with a link to the original.
When the writer changes the original, the copy follows after `recheck_seconds` at the latest, with the next look of the sync.

## Two people change the same thing

- Different fields of one item: both changes are kept.
- The same field: the later change stands in both applications, and the other value is added as a comment to both. For a sprint it is added to the text of the version.

OpenProject joins the changes one person makes within a few minutes into one entry.
Two changes of the same field that close together can be told apart only as well as that entry allows.

## Something is deleted

Nothing is deleted on the other side.

| Deleted | What happens on the other side |
|---|---|
| Epic, user story, task, issue | The item is closed and gets a comment. After that it is no longer synced. |
| Sprint | It is closed. The version says so in its text, the sprint of Taiga in its name. |
| Comment | The copy says that the original was deleted, and keeps its words. |
| File | The copy stays, and a comment says that the original was deleted. |

An item that only moves to another project of the sync, or becomes an item of another kind, is not closed.
The page of the runs names it, and its counterpart stays as it is.

A work package that moves to a project the sync has no access to looks like a deleted one, because OpenProject answers the same for both.
Its counterpart is closed, and the comment there names both reasons.
Open it again when the work goes on in Taiga.

When a whole project is replaced, nothing is closed.
That is the case when the settings name another project, or when one was deleted and made anew under its old name.
The sync then starts again with the two projects as described in [Both projects have items already](#both-projects-have-items-already).
Take `confirmed` out of the settings before, so that you see the preview first.
As long as the sync only shows that preview, you can go back to the former project as if nothing had happened.
Comments and files that came from the former project stay, but the sync notes there that the original was deleted, because it no longer sees it.

## Who can see what

A private project is synced only when it is private on both sides and the same people can read it.
People are the same when they sign in with the same Keycloak account.

- In OpenProject the role of a member has to show work packages.
- In Taiga the role of every member has to show sprints, epics, user stories, tasks and issues, as far as the project uses them.

The sync refuses the project otherwise, and the page of the runs says why.
A person who is new in one of the applications is known to the sync after the next deploy.
The administrators of an application can open every project there, member or not; the sync does not count them.

## Switch it off

1. Set `projects: []` and deploy OpenProject. The accounts of the sync leave every project.
2. Set `enabled: false` and deploy again. The sync itself is gone.

Both projects keep all their items.
With step 2 alone the sync stops too, but its accounts stay members of the projects.
