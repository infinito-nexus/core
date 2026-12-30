# A ticket of Zammad becomes a work package

The help desk marks a ticket, and the people who do the work find it in OpenProject.
When the work package is closed, the ticket says so.

## Switch it on

Nothing goes over by itself.
Say in the inventory, below `applications.web-app-openproject`, which tickets belong into which project:

```yaml
services:
  nodered:
    syncs:
      zammad-openproject:
        enabled: true
        rules:
          - tag: development
            project: garden
          - group: Workshop
            project: repairs
```

| Setting of a rule | Meaning |
|---|---|
| `tag` | Every open ticket with this tag goes over. |
| `group` | Every open ticket of this group goes over. With a tag as well, both have to fit. |
| `project` | The identifier of the project in OpenProject. |
| `name` | The project is made when it is missing, private, under this name. Without it a missing project stops the deploy. |

A ticket that fits more than one rule follows the first one.
When the project of a rule cannot be read, its tickets wait, and the other rules go on.

Deploy OpenProject again.
The sync now only looks: the page of the runs in Node-RED lists the work packages it would create.
Read the list, set `dry_run: false` for the sync, and deploy once more.

## What goes over

| Zammad | OpenProject |
|---|---|
| Title | Title |
| Link to the ticket | Text |
| Priority | Priority |

The words of the customer and the name of the customer stay in Zammad.
Mind the title: whoever writes a name into it sends it along.

The type of the work package is `Task`; `type` changes it.
Which priority belongs to which one stands below `priorities` in [meta/services.yml](./meta/services.yml).
A priority without an entry becomes the default one of OpenProject, and the page of the runs says so.

A ticket goes over once.
What changes in it later, its title for example, does not follow.

## The work package is closed

The ticket gets one internal note with a link to the work package.
Customers do not see it.
The ticket stays open, because the answer to the customer is the decision of a person.
A work package that is opened again and closed a second time leaves a second note.

## Something is deleted

- A deleted work package is not made again, and the ticket is not told.
- A deleted ticket leaves its work package as it is.

## Who can see what

Members of the project see the title and the priority of the ticket.
The link opens for people who may read the ticket in Zammad.
Nothing goes into a project everybody can read; the page of the runs names the ticket that stays.

The sync has an account of its own on both sides, and neither is an administrator.
In Zammad it reads the tickets of the groups the rules name.
A rule with only a tag needs all groups, so give it a group as well where that is enough.
A group that is added to Zammad later is known to the sync after the next deploy.

## Switch it off

1. Set `rules: []` and deploy OpenProject. The account of the sync leaves every project and every group in Zammad.
2. Set `enabled: false` and deploy again. The sync itself is gone.

Tickets and work packages stay as they are.
