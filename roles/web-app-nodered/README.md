# Node-RED

## Description

[Node-RED](https://nodered.org/) is a flow-based tool that connects applications: small nodes are wired to a flow in the browser, and each flow reacts to a timer, a web request or an event.

## Overview

This role deploys Node-RED as an application of its own and as the one engine for the syncs between two applications of the platform.
It names no other application: the role that owns a sync hands over its rules, its addresses and its credentials at its own deploy.
[Sync.md](./Sync.md) describes how a role adds a sync, with the smallest working example.

## Features

- **One sign-in:** The platform's sign-in stands in front of every page. The groups `administrator`, `editor` and `viewer` decide what a person may do; anybody else is turned away.
- **A lock on the flows:** The flows come from the repository and are locked by default. See [The lock](#the-lock).
- **Page of the runs:** The start page lists for every sync when it ran, what it changed, how many errors it met, and each item that failed or waits for its next try. It never shows a credential or the content of a record.
- **Nothing is lost or done twice:** The state of every sync, the pairs of matching records included, lies in PostgreSQL. A restart in the middle of a run goes on from there.
- **Retries with growing pauses:** An application that does not answer is asked again later. After the last try the item counts as failed and one mail reaches the operator. Without the mail service of the platform only the page of the runs shows it.
- **Watched:** A sync that has finished no run for the time it sets itself makes the health check fail. The platform then reports the container and starts it again, which is the cure for a run that hangs. A sync that runs but cannot reach its application is not cured by a new start, so it does not count as late: the page of the runs shows its error, and the mail about a failure names it.
- **Dry run:** A new sync can first show what it would change, without changing anything.
- **No modules from the browser:** The page installs no nodes. The image holds Node-RED, its e-mail node and the PostgreSQL client in fixed versions with checksums.

## The lock

The lock is one setting, `services.nodered.lock.open`. It is `false` unless an administrator changes it in the inventory.

| | Locked, the default | Open |
|---|---|---|
| Flows | Those of the repository, as reviewed | May be changed in the browser |
| Editor at `/editor/` | Off | On for `administrator` and `editor`; `viewer` only reads |
| Settings and passwords of the nodes | Those of the inventory | May be changed in the browser |
| A deploy | Restores everything that was changed | Keeps what was changed and names it in its output |
| A sync that is switched off | Goes at the next deploy | Goes too, also when somebody changed its flow, which is saved first |

**What a person risks who opens the lock:**

- A flow is a program. Whoever may change flows can run any code inside the container, and thereby read every credential the syncs were given and use every right these credentials have in the connected applications. Give the group `editor` only to a person you would give those credentials to.
- A changed flow is no longer the reviewed one. It can delete or overwrite records in the connected applications, and a later release does not repair it: the deploy keeps it and only names it.
- An error in a changed flow stops the sync until somebody corrects it.

**Closing the lock again** is a deploy with the setting back at `false`. Before the reviewed flows and settings come back, the changed ones are saved inside the volume `nodered_data` below `lock/saved/`, in one folder per point in time, and the deploy names that folder. Credentials are saved only in the encrypted form Node-RED itself uses.
At the start with the lock closed Node-RED also moves programs somebody left in its data folder there, so that none of them is loaded, and every sign-in from before counts no longer.
It then runs the flows and settings of the last deploy only: when somebody changed one of them, no flow starts until a deploy has brought the reviewed ones back. The page of the runs says so meanwhile.
It does not compare the programs of the syncs below `syncs/`: the deploy of the application a sync belongs to writes them anew.

A person who had the right to change flows could read every credential of the syncs. Closing the lock does not take that knowledge back: when you no longer trust the person, give the accounts of the syncs new passwords.

With the lock closed the editor is off for everybody, also for reading: the page of the runs is what remains to be seen.

## Sign-in without the platform's single sign-on

A deployment without Keycloak has one local account, the platform administrator. Its password is the generated secret `local_password`, not the platform password. The start page opens without a sign-in and shows nothing but its frame; the entries of the runs and the editor ask for the account.

## Persona contract opt-outs

- **Biber:** The gate admits only the three groups, and biber holds none of them. `test-rbac.js` covers the refusal and the visits as `viewer` and as `editor`.
- **Administrator without single sign-on:** The browser asks for the local account in a dialogue of its own, which the shared flow cannot fill in. `test-local-account.js` signs in there instead.

## Developer Notes

- [Sync.md](./Sync.md): how a role adds a sync.
- The image adds the packages of [files/javascript/package.json](./files/javascript/package.json) to the official one, each pinned with everything it brings along in `files/javascript/package-lock.json`:

  | Package | Task | License | Maintainer |
  |---|---|---|---|
  | [node-red-node-email](https://flows.nodered.org/node/node-red-node-email) | Sends the mail about failed items | Apache-2.0 | Node-RED project |
  | [pg](https://node-postgres.com/) | Reaches PostgreSQL | MIT | Brian Carlson |
  | [sharp](https://sharp.pixelplumbing.com/) | Turns pictures into JPEG | Apache-2.0, with libvips under LGPL-3.0-or-later | Lovell Fuller |

- Node-RED's nodes that start programs or read and write files of the container are left out.

## Further Resources

- [Node-RED documentation](https://nodered.org/docs/)
- [Securing Node-RED](https://nodered.org/docs/user-guide/runtime/securing-node-red)
