# Events of a group stand in the calendar of Nextcloud

Whoever plans with the calendar of Nextcloud sees the public events of a Mobilizon group there, next to their own dates.
Mobilizon offers every group as a calendar feed, and Nextcloud subscribes to it.
Nothing runs between the two.

## Switch it on

The calendar is off by default.
Say in the inventory, below `applications.web-app-mobilizon`, whose calendar shows which group:

```yaml
services:
  nextcloud:
    calendar:
      enabled: true
      groups:
        - group: town
          name: Events of the town
          color: "#2e7d32"
          accounts:
            - alice
            - bob
```

| Setting of a group | Meaning |
|---|---|
| `group` | The short name of the group in Mobilizon, the part after the `@` in its address. |
| `name` | The name of the calendar in Nextcloud. Every group of one account needs its own. |
| `color` | The color of the calendar. Without it Nextcloud takes its own. |
| `accounts` | The names of the Nextcloud accounts that get the calendar. |

Look first at what will show up: open `https://<Mobilizon>/@town/feed/ics` in a browser.
The file holds exactly the events the calendar gets.

Deploy Mobilizon again.
Nextcloud has to run by then, and every account has to exist there.
An account that nobody signed in with yet may be unknown to Nextcloud; the deploy then stops and names it.

Anyone can also do this without a deploy: choose *New calendar* and then *New subscription from link (read-only)* in the calendar of Nextcloud, and paste the address above.

## What shows up

- **Every public event of the group that is still to come**, with title, time, place, text and the link to Mobilizon.
- **Changes**, such as another title or another day.
- **Cancellations**: the event stays and is marked as cancelled.

Events that are only for members or only reachable by link never show up, because the feed leaves them out.

The calendar is a view of Mobilizon and not a copy of it:

- Nobody can change an event in Nextcloud. That is done in Mobilizon.
- An event that is over, or that somebody deletes in Mobilizon, leaves the calendar.

## How soon it shows up

Nextcloud looks once an hour.
`refresh_rate` below `services.nextcloud.calendar` changes that, written as an ISO 8601 duration such as `PT15M`.
Nextcloud knows only one value for every calendar somebody subscribes to, so this one counts for all of them.

A new event can take one hour more: Mobilizon keeps each feed for an hour, and only a changed or deleted event makes it write a new one.

## When nothing shows up

- Nextcloud refuses addresses of the local network. Mobilizon needs an address that resolves to a public one, seen from Nextcloud.
- A group whose events are all private has an empty feed.
- What went wrong stands in the log of Nextcloud, under `Subscription`.

## Switch it off

Set `enabled: false` and deploy Mobilizon again; no account gets a new calendar from then on.
A calendar that is already there stays until its owner removes it in Nextcloud.
