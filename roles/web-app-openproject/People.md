# Lists for coming and going

A new account in Keycloak gives a list of tasks for the start.
A locked account gives a list for the hand-over.
Both are work packages in OpenProject, and only the group that takes care of them can read them.

## Switch it on

First make the group.
Open OpenProject as an administrator, make a group under *Administration → Users and permissions → Groups*, and put the people into it who take care of starts and hand-overs.

Then say in the inventory, below `applications.web-app-openproject`:

```yaml
services:
  nodered:
    syncs:
      keycloak-openproject:
        enabled: true
        group: Care for accounts
```

Deploy OpenProject again.
The deploy makes the private project *Coming and going*.
Add the group to it as a member, with a role that may see and edit work packages.

The sync now only looks: the page of the runs in Node-RED says how many accounts it would leave without a list.
Set `dry_run: false` for the sync, and deploy once more.
From the next run on, new and locked accounts get their lists.
The accounts that are there at that moment get none.

## The lists

One work package stands for the list, and one below it for each task.
A new account gets the title and the tasks of `lists.start`, a locked one those of `lists.end`.

The texts stand in [meta/services.yml](./meta/services.yml).
Write your own into the inventory; `{account}` becomes the name of the account.

| Setting | Meaning |
|---|---|
| `project` | Identifier and name of the project. |
| `group` | The group that may read the lists. The sync does not start without it. |
| `type` | The type of the work packages. |
| `lists.start`, `lists.end` | Title and tasks. The title has to hold `{account}`. |
| `ignore` | Names of accounts that get no list, for example accounts of programs. |
| `limit_per_day` | So many lists are made in one day at most. |

A deploy that adds an application can make accounts for programs in Keycloak.
Name them below `ignore`, or close their list.

## Who can see what

The lists hold the name of the account and nothing else about the person.
The page of the runs and the mails do not even hold that; they name the number of the account in Keycloak.

Before each run the sync checks who can read the project.
It writes nothing while

- the project is public,
- the group is no member of it, or
- anybody is a member who does not belong to the group.

The page of the runs and one mail a day say what is wrong.
Nothing is lost: the lists are made up for as soon as it is put right.

Administrators of OpenProject can read every project, this one too.

The account of the sync in OpenProject is no administrator.
It is a member of this one project and cannot delete anything.
Its client in Keycloak only reads the accounts of the realm.
Keycloak has no smaller right than reading the whole profile; the sync keeps the number, the name, the lock and the day of creation, and drops the rest at once.
Its memory in Node-RED holds the numbers of the accounts that were there at the first look, so no clock decides which one is new.

## When something happens twice

- An account that is opened and locked again gives a new list, unless the old one is still open. Then the old one goes on.
- An account that is made and already locked gives the list for the start alone.
- An account that is deleted gives no list. Lock it first, and delete it when the hand-over is done.
- An account that Keycloak takes over from a directory counts as new on the day Keycloak first sees it.

More accounts than `limit_per_day` can come at once, for example when a directory is connected.
The sync then makes the lists of locked accounts first and waits with the others until the next day.
One mail says so.

## Switch it off

Set `enabled: false` and deploy OpenProject again.
The lists stay.
The account in OpenProject and the client in Keycloak stay too, without any use; delete them by hand when you do not want the sync back.
