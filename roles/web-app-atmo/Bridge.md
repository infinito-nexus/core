# Bridge

The sync `atmo-mobilizon` mirrors the calendar events of the platform PDS into [Mobilizon](../web-app-mobilizon/), which publishes them at `event.<primary domain>` and federates them over ActivityPub. The direction is one-way, AT Protocol to ActivityPub.

[Node-RED](../web-app-nodered/README.md) runs it and brings the timer, the retries, the state and the page of the runs. The rules lie in this role, because every record they read and translate is one of atmo's: [index.js](./files/javascript/sync/atmo-mobilizon/index.js) compares both sides, and the mapping, the PDS and Mobilizon each have a module beside it.

## Scheduling

The sync is on when `web-app-mobilizon` and `web-app-bluesky` are both in `group_names`, and it needs `web-app-nodered` too. A deploy with both partners but without Node-RED stops before it touches atmo and says so. To go on without the mirror, switch it off:

```yaml
applications:
  web-app-atmo:
    services:
      nodered:
        syncs:
          atmo-mobilizon:
            enabled: false
```

With `dry_run: true` the page of the runs lists what the sync would do, and nothing reaches Mobilizon.

## Cycle

Every `interval_seconds`, 60 by default, the sync:

1. lists the repositories of the platform PDS with `com.atproto.sync.listRepos`;
2. skips every deactivated repository and every repository whose `rev` it already mirrored;
3. lists the `community.lexicon.calendar.event` records of each changed repository with `com.atproto.repo.listRecords`;
4. creates a Mobilizon event for each new record, updates the event when the record's CID changed, and deletes the event when the record is gone;
5. stores the repository `rev` once all its changes are applied.

It signs in to Mobilizon only when there is something to change.

A failed change leaves the repository `rev` unstored, so the next run plans it again, while every other event goes on. The engine tries it up to eight times with growing pauses, then sends one mail, and tries once more every day. While the PDS or the sign-in to Mobilizon fails, the pause between two runs grows up to `stale_seconds`, 15 minutes by default.

A mirrored event deleted by hand in Mobilizon is recreated on the next update of its record and forgotten on the next delete.

Mobilizon wants a title of 3 to 200 letters. It refuses an event with another one, and the sync names that event in the log of Node-RED and goes on with the rest.

## Nothing is published twice

A run can end between the event and its stored pair. Before the sync creates an event, it therefore looks through the events of its own profile for one that carries the link to the same record and has no pair, and takes it over. Only the link that the sync writes itself counts, never a link in the text of an event.

## Mobilizon identity

The sync signs in to Mobilizon's GraphQL API as `atmo_bridge`, the local account `atmo-bridge` that [web-app-mobilizon](../web-app-mobilizon/meta/users.yml) declares. The account holds the Mobilizon role `user` and its own password, which the inventory pins for it like for every declared user, so no credential of the platform administrator reaches Node-RED. `web-app-mobilizon` creates it with a profile whenever this sync is on, and events are published as that profile. This needs Mobilizon's database login, which `web-app-mobilizon` switches off when its native login method is off.

## State

The state lies in the database of Node-RED, as pairs of the sync `atmo-mobilizon`:

| Kind | Left | Right | Known |
|---|---|---|---|
| `event` | `at://` address of the record | Number of the event in Mobilizon | `cid` of the mirrored record |
| `repository` | DID | DID | `rev` last mirrored |

A number of Mobilizon belongs to one pair only. A future ActivityPub to AT Protocol path can therefore look an incoming event up and recognise the sync's own mirror before echoing it back.

A server that holds the volume `atmo_bridge_state` does not need it once the mirror runs. Delete it there by hand with `container volume rm atmo_bridge_state`.

## Field mapping

| Lexicon field | Mobilizon argument | Rule |
|---|---|---|
| `name` | `title` | Required; a record without it is not mirrored. |
| `description` | `description` | Plain text, HTML-escaped, blank lines become paragraphs. A link back to the event on atmo is appended. |
| `uris[].uri` | `description` | Appended as links after the atmo link. |
| `startsAt` | `beginsOn` | Required, converted to UTC; a record without it is not mirrored. |
| `endsAt` | `endsOn` | Converted to UTC; an end before the start stops the record from being mirrored. |
| `status` | `status` | `#scheduled` and `#rescheduled` become `CONFIRMED`, `#planned` and `#postponed` become `TENTATIVE`, `#cancelled` becomes `CANCELLED`. A missing status is the lexicon default `#scheduled`; an unknown value stops the record from being mirrored. |
| `mode` | `physicalAddress`, `onlineAddress` | `#inperson` maps the address, `#virtual` maps the online address, `#hybrid` maps both. A missing mode is the lexicon default `#inperson`; an unknown value stops the record from being mirrored. |
| first `community.lexicon.location.address` | `physicalAddress` | `street`, `locality`, `postalCode`, `region` and `country` keep their names, `name` becomes `description`. |
| first `community.lexicon.location.geo` or `community.lexicon.location.fsq` | `physicalAddress.geom` | `longitude;latitude`; its `name` fills `description` when the address has none. |
| first `community.lexicon.calendar.event#uri` location | `onlineAddress` | The location's `uri`. |
| — | `visibility`, `draft` | Always `PUBLIC` and `false`. |

## Unmapped fields

These fields have no Mobilizon counterpart. The sync names every one it meets in the log of Node-RED, per record, instead of dropping it silently:

- `createdAt`: Mobilizon records its own publication time.
- `rsvpExpected`: Mobilizon has no such flag.
- any key outside the lexicon, for example atmo's `additionalData`, `preferences` or `media`;
- every location not consumed by the rules above, logged as `locations[<index>]:<type>`: further addresses and coordinates, `#uri` locations of in-person events, addresses of virtual events, and every `community.lexicon.location.hthree` cell;
- the `altitude` of a geo location and the `fsq_place_id` of a Foursquare location;
- an IANA time zone: the lexicon carries UTC offsets only, so Mobilizon shows the event in its own time zone.

## Out of scope

- RSVPs (`community.lexicon.calendar.rsvp`) are not mirrored.
- Events of accounts on other PDSes are not mirrored; the sync reads the platform PDS only.
- The ActivityPub to AT Protocol direction needs an AT identity to write records as and is not implemented.
