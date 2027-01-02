# 203 - Node-RED as an App and as the Engine for Syncs Between Apps

## User Story

As an operator of Infinito.Nexus, I want Node-RED as an app that also runs our reviewed syncs between apps, so that a finished engine does the scheduling and the connections, we maintain only the rules, and I decide whether people may change them.

## Background

The operator decided on 2026-12-29 that n8n and Node-RED are both offered, and that the syncs Infinito.Nexus ships run on Node-RED.
The reasons are its Apache 2.0 licence, which sets no limit on running it for paying customers, and its setting `disableEditor`, which takes the editor away completely ([Node-RED configuration](https://nodered.org/docs/user-guide/runtime/configuration)).
Node-RED brings no history of runs and no retries of its own, so this requirement adds both once, for every sync.
The first sync is [204](204-openproject-taiga-sync.md).

```mermaid
flowchart LR
  R[Rules and flows in the repository, tested] -->|deploy| N[Node-RED]
  N --> A[App A]
  N --> B[App B]
  N --> S[(State: pairs, last values, runs)]
  M[Mail to the operator] --- N
```

## Confirmed Decisions

| # | Decision | Reason |
|---|---|---|
| 1 | Node-RED is the one place for every sync Infinito.Nexus ships. n8n is an additional app for the automations people build themselves; no shipped sync runs on it. | Operator, 2026-12-29. Each sync would have to be built and tested twice. |
| 2 | The rules of a sync are plain JavaScript modules with unit tests, apart from the flow. | They run without Node-RED in a test, and a later change of the engine keeps them. |
| 3 | Changing flows is locked by default and opened by one setting in the inventory. | Operator decision: people may change the rules, and it must be possible to lock that. |
| 4 | The programs that set roles and groups during a deploy do not move to Node-RED. | An app must be deployable without Node-RED. |
| 5 | Existing programs that connect two apps all the time move to Node-RED: the bridge of `web-app-atmo` and the crossposter of `web-app-openpost`. This replaces decision 1 of [063](063-openpost-crossposter.md). | Operator, 2026-12-29: one new standard for everything that exists. |
| 6 | Mailbox watch and the agent orchestrator stay as they are. Programs that need root on the node or access to containers never move. | Node-RED would need the password of the directory administrator or control over every container; a weakness in it would then open the whole server. |

## Acceptance Criteria

### Role

- [ ] `web-app-nodered` deploys green in Compose and in Swarm, with an image pinned in `meta/services.yml`.
- [ ] A person signs in through Keycloak; a person without a role for Node-RED does not get in.
- [x] A person with the viewer role sees the flows and cannot save a change, checked against the server and not only in the page.
- [x] A person with the editor role can save a change while the lock is open.
- [x] Additional nodes are pinned and installed by the deploy; nobody can install one from the editor.
- [x] Credentials of flows are stored encrypted, and the key comes from the inventory secrets.
- [x] `meta/license.yml` and `meta/legal.yml` describe the app as the lints ask.

### Lock

- [x] With the lock closed, which is the default, the editor is not served and the deploy restores the reviewed flows.
- [x] With the lock open, a deploy keeps the flows a person changed and names them in its output as differing from the reviewed ones.
- [x] Closing the lock again saves the changed flows to a file before it restores the reviewed ones.

### Engine for syncs

- [x] Another role hands its sync over by files in its own folder; `web-app-nodered` holds no name of another app.
- [x] A sync is active only when both of its apps are deployed and its setting is on.
- [ ] The state of a sync survives a restart and a new container, and it is part of the backup.
- [x] A failed call is tried again with growing pauses and respects `Retry-After`; after the last try the item is kept as failed.
- [x] Each run leaves an entry with start, end, number of changes and errors; the entries are deleted after a time set in the inventory.
- [x] The operator gets one mail for a failed item, not one per try.
- [x] No entry and no mail holds a password, a token or the text of a private item.

### Move of existing programs

- [ ] The bridge of `web-app-atmo` runs on Node-RED, and its own container is gone.
- [ ] The crossposter of `web-app-openpost` runs on Node-RED with every criterion of [063](063-openpost-crossposter.md) still met, and its own container is gone.
- [ ] Every test of a moved program still exists and passes against the new one.
- [ ] The state of an existing installation is taken over: nothing that was published before is published again.
- [ ] The old and the new program never run at the same time.
- [x] A part Node-RED cannot do stays in its old form and is named with the reason.

### Always there

- [ ] After a crash or an update Node-RED starts by itself and catches up on everything that changed meanwhile.
- [ ] A check outside Node-RED sends the operator an alarm when it does not answer or when a sync has not run for a set time.

### Tests

- [x] Unit tests cover the retries, the entries of runs and the lock.
- [ ] A Playwright test shows sign-in, the refusal without a role, the viewer and the editor.
- [x] A test proves the lock: a changed flow is restored with the lock closed and kept with it open.

### Documentation

- [x] The README of the role explains the lock in plain words, and a page shows how a role adds a sync, with the smallest example that works.

## Report

A tick stands where a proof exists without a deployment.
"Real" below means Node-RED 5.0.12 with PostgreSQL 16, started without a container.
The unit tests lie below `roles/web-app-nodered/tests/unit/`.

| Ticked criterion | Proof |
|---|---|
| Viewer and editor | Real: a viewer reads the flows and gets 401 for a save. An editor gets 200 with the lock open and 401 with it closed. |
| Nodes | The lockfile of the image; real: the address that installs a node answers 404. |
| Credentials | Real: the file with the credentials holds no readable value. The key is a secret of the role. |
| Lock | `lock/deploy.test.js`, `lock/merge.test.js`, `lock/seal.test.js` and `lock/start.test.js`; real, with a changed flow, a changed setting and a sync that is switched off, in both states of the lock. |
| Files of another role, active syncs | The example of [Sync.md](../../roles/web-app-nodered/Sync.md) runs as printed; `test_active_syncs.py`. |
| Tries, entries, mail | `engine/retry.test.js`, `engine/engine.test.js`, `engine/mail.test.js`, `nodes/sync.test.js`; real, with a mail server that keeps what it gets. |
| What Node-RED cannot do | Nothing of the two programs had to stay. The timer of `web-app-atmo` keeps its container unless a switch is on, because it belongs to the app itself. |

The two moves ran with the old program of each role, its state and the tasks of the deploy, which were killed on the way: nothing was published twice, and the two programs never published at the same time.
For the crossposter, stand-ins took the place of OpenPost and the platforms it reads.
These criteria stay open until a server of today has made the move.

The tests of both programs were carried over, but for three that have no counterpart.
Their criterion stays open until somebody has decided on these three.

## Out of Scope

- The syncs themselves: [204](204-openproject-taiga-sync.md) and [205](205-syncs-between-business-apps.md).
- Flows for smart home devices. The role makes them possible, no flow is shipped.
