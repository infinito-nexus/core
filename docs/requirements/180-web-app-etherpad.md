# 180 - Etherpad Role

## User Story

As a member of a group, I want one web page where everybody types into the same text at the same time so that we can take notes and write drafts together.
Many groups know this page from Etherpad and need nothing else from a larger suite such as Nextcloud.
They also invite people from outside, and those guests should not need an account.

## Background

[Etherpad](https://github.com/ether/etherpad) is a web editor for shared plain documents, called pads.
The facts below were read from the release 3.3.30, its image and its source.

| Topic | Finding |
|---|---|
| Project | Active. 3.3.30 is the newest release, published on 2026-12-19, with several releases a month. |
| Security | GitHub lists the published advisories. The ten newest ones match fixes in the release notes up to 3.3.30. 3.3.28, 3.3.29 and 3.3.30 close attacks that need no account, so nothing older is acceptable. |
| Licence | Apache-2.0. |
| Image | `etherpad/etherpad`, official, for amd64 and arm64. It runs as uid 5001 and ships a health check on `/health`. |
| Memory | 201 MiB for the idle container, measured on amd64 with PostgreSQL. |
| Sign-in | Etherpad has no login for ordinary users. Its built-in `sso` block makes Etherpad an OIDC issuer for its own administration page and API, not a client of Keycloak. Plugins add a login through hooks. |
| Storage | Pads, authors and sessions lie in the database. The container writes only caches to its own file system. |
| Outbound calls | The update check and the plugin catalogue contact foreign hosts, and both can be switched off. |

## Decisions

Every decision here is a proposal of the implementing agent. None of them is confirmed.

| # | Proposal | Reason |
|---|---|---|
| 1 | The role runs the official image unchanged, pinned to one release. | No build, and an update is one version line. |
| 2 | Sign-in uses the platform gate, `sso.flavor: oauth2`. A role-local Etherpad plugin takes the user and the groups from the headers of the gate. | The plugin `ep_openid_connect` speaks OIDC itself, but it cannot refuse a person outside a group, and it reads administrators from a claim that the shared Keycloak client does not send. |
| 3 | The plugin accepts these headers only together with a secret that the front proxy sends. | A client that reaches the container port cannot name itself administrator. |
| 4 | Members of the group `user` open and create pads. Members of `administrator` also open the administration page. | One group for users and one for administrators. |
| 5 | The setting `guests.enabled` decides whether a person without an account may open a pad by its link. It is off by default. | Off is the safe state. |
| 6 | With guests on, a guest reads and writes an existing pad. A guest never creates a pad and never sees the start page or the administration page. | A link is an invitation to one pad, not to the service. |
| 7 | Pads lie in the shared PostgreSQL. The role adds no volume, no cache and no mail account. | Etherpad needs none of them, and the volume of the shared database is in the backup already. |
| 8 | The settings file is mounted read-only, and the plugin refuses every installation from the administration page. | The list of plugins stays the one of the role, and nothing is loaded from the internet. |
| 9 | One local administrator exists. While single sign-on is on, it signs in only at the container port, which Compose binds to the host itself and Swarm does not publish. | This is the break-glass access that the login rules ask for. |
| 10 | Keycloak owns the name of a signed-in person. The pad shows it, locks the field, and keeps one author for each person in every browser. | Nobody types the name of another person into a pad. A guest still chooses a free name. |
| 11 | The plugin closes the connection of a page whose session made no allowed request for ten minutes. The session of a guest ends at the same time. | A pad or an administration page that stays open loses its rights soon after the group is taken away. Visits without an account do not fill the database. |
| 12 | Nobody imports a file in the format `.etherpad`. | Such a file names its own authors and could put a text under the name of somebody else. |

## Acceptance Criteria

### Role

- [ ] `make lint-role role=web-app-etherpad` passes.
- [ ] The rendered compose file starts the pinned image, and `GET /health` on the container answers 200.
- [ ] The role renders for compose and for swarm, and the swarm render passes `docker stack config`.
- [ ] `docker diff` of the running container lists no pad data, and a pad survives the removal and new creation of the container.
- [ ] The container starts with the role plugin while it has no route to the internet.

### Sign-in

- [ ] A signed-in member of `user` opens the start page, creates a pad and sees the own name from Keycloak in the user list, where the field is locked.
- [ ] A signed-in person outside both groups gets the 403 page of the gate.
- [ ] A forged identity header without the proxy secret signs nobody in, on every path that the proxy serves.
- [ ] When the headers of the gate no longer name the group `administrator`, the next request to the administration page is refused, without a restart. A new connection gets no administration data, and a connection that was already open closes within ten minutes.

### Pads

- [ ] Two browsers with two users open one pad, and each sees the text that the other one types.
- [ ] With `guests.enabled: false`, a browser without a session that opens a pad link is sent to the login.
- [ ] With `guests.enabled: true`, a browser without a session opens an existing pad by its link and writes into it.
- [ ] With `guests.enabled: true`, a browser without a session cannot create a pad, and the start page and `/admin` send it to the login.
- [ ] An import of a `.etherpad` file is refused, and an import of a text file works.

### Administration

- [ ] A member of `administrator` opens `/admin`, and a member of `user` is refused there.
- [ ] An installation request from the administration page is refused, and the list of plugins stays unchanged.
- [ ] The local administrator signs in at the container port while single sign-on is on, as the README describes.

### Platform

- [ ] The dashboard shows a tile for Etherpad, and the logout button in a pad ends the session in Keycloak.
- [ ] No browser request of the start page, a pad or the administration page goes to a host outside the platform.
- [ ] Every hash in `meta/csp.yml` is needed: without it the browser reports a violation on the start page, in a pad or on the administration page.
- [ ] A pad follows its own dark mode switch in the toolbar and in the text, and the administration page stays light.
- [ ] Each variant in `meta/variants.yml` deploys, and every Playwright spec of the role passes in it or skips with a reason.
