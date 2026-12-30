# 177 - Polis Role for Opinion Mapping at Scale

## User Story

A town, an association or a cooperative needs this role when it wants to ask many people for their opinion at once.
[Polis](https://compdemocracy.org/polis/) collects short statements, lets everybody vote agree, disagree or pass on them, and draws the groups that think alike.
The people who run the survey see where the groups agree, which the proposals and votes of [Decidim](../../roles/web-app-decidim/) do not show.

As an operator of a consultation, I want Polis as the role `web-app-polis` with the platform's sign-in, so that administrators open conversations with their platform account and people take part either as guests or with a verified account.

## Upstream Facts

Checked on 2026-12-24 at the tag `v2.55.1`, which is commit `c510fc7b56cd4982120d98c3f827cea7642f0866`.

| Topic | Finding | Source |
|---|---|---|
| Life | Release `v2.55.1` is of 2026-12-22, `v2.55.0` of 2026-12-21. No security advisory is published. | [releases](https://github.com/compdemocracy/polis/releases), [advisories](https://github.com/compdemocracy/polis/security/advisories) |
| Licence | AGPL-3.0 with an added permission for listed Clojure libraries. A changed version has to offer its source to its network users. | [LICENSE](https://github.com/compdemocracy/polis/blob/v2.55.1/LICENSE) |
| Images | No current official image exists. The repository ships Dockerfiles. | [server/Dockerfile](https://github.com/compdemocracy/polis/blob/v2.55.1/server/Dockerfile), [file-server/Dockerfile](https://github.com/compdemocracy/polis/blob/v2.55.1/file-server/Dockerfile) |
| Parts | Node server, static files of the clients, Python statistics worker, PostgreSQL, migration program in Rust. Every other part of the upstream compose file is optional. | [docker-compose.yml](https://github.com/compdemocracy/polis/blob/v2.55.1/docker-compose.yml) |
| Database | The migrations pass on PostgreSQL 17 and stop on PostgreSQL 19 with `queue catalog drift: polis_queue_jobs`. They compare the catalog with a print taken on PostgreSQL 17. | [000019_create_polis_queue.sql](https://github.com/compdemocracy/polis/blob/v2.55.1/server/postgres/migrations/000019_create_polis_queue.sql), local run |
| Sign-in | A public OIDC client in the browser. The server checks the access token against the key set of the issuer. | [index.js](https://github.com/compdemocracy/polis/blob/v2.55.1/client-admin/src/index.js), [jwt-middleware.ts](https://github.com/compdemocracy/polis/blob/v2.55.1/server/src/auth/jwt-middleware.ts) |
| Rights | Every account that signs in may create a conversation. Upstream reads no group and no role. | [common.ts](https://github.com/compdemocracy/polis/blob/v2.55.1/server/src/utils/common.ts) |
| Guests | A vote without a token creates an anonymous user. The columns `auth_needed_to_vote` and `auth_needed_to_write` are stored and never checked. | [ensure-participant.ts](https://github.com/compdemocracy/polis/blob/v2.55.1/server/src/auth/ensure-participant.ts) |
| Votes of accounts | The voting page looks for the sign-in in a storage shape the sign-in no longer writes, so a signed-in person votes as an anonymous one. | [polisStorage.js](https://github.com/compdemocracy/polis/blob/v2.55.1/client-participation/js/util/polisStorage.js) |
| Mail | Amazon SES only. | [senders.ts](https://github.com/compdemocracy/polis/blob/v2.55.1/server/src/email/senders.ts) |

## Proposed Decisions

Every row is a proposal of the agent that wrote this file. Nobody has confirmed one of them.

| # | Proposal | Reason |
|---|---|---|
| 1 | The role is `web-app-polis` on `polis.{{ DOMAIN_PRIMARY }}`. | One host per application is the convention. |
| 2 | The role builds its images from the pinned commit of the release tag. | Upstream publishes no current image. |
| 3 | The stack has four containers: server, static files, statistics worker, database. | They cover asking, voting and the result. The proxy of upstream only routes, and the platform has its own. |
| 4 | The role runs its own PostgreSQL 17 and does not use the shared database. | The shared database is PostgreSQL 19, where the migrations of this release stop. They also create roles for the whole database cluster. |
| 5 | The role has no Redis. | Polis keeps its caches in memory and has no setting for one. |
| 6 | Sign-in runs through a public Keycloak client of its own, with PKCE. | The browser holds the sign-in, so the client cannot keep a secret. |
| 7 | Two groups exist: `user` and the implicit `administrator`. An account in neither group is refused, except that it counts as a guest where a guest may read or vote. Only an administrator creates a conversation, and every administrator manages every conversation. | The platform builds its rights on groups, and upstream has none. |
| 8 | `services.polis.participation` is `guest` or `verified` for the whole installation. The default is `guest`. | A public survey needs open doors. A vote of members needs verified accounts. |
| 9 | With `verified`, the server refuses each vote and each statement that does not come from a signed-in account. Reading stays open. | A rule in the page alone could be passed by with a direct request. |
| 10 | The role carries small patches for the upstream source, kept as files beside the Dockerfile. | Upstream has no setting for proposals 7 to 9, 11, 12, 14 and 15. |
| 11 | Mail goes through the mail server of the platform. Without one, Polis sends none. | Amazon SES is an outside service. |
| 12 | Every other outside service is off, see [Outside Services](#outside-services). | A consultation must not hand its people to third parties. |
| 13 | Polis has no local administrator. The way in without the sign-in is the database. | Upstream stores no passwords any more. |
| 14 | The installation offers the source it runs, patches included, at `/source.tar.gz`. | The AGPL asks for it as soon as the version is changed. |
| 15 | Links that the server writes into a page follow the address the visitor used. Links in mails and feeds use the domain. | The same installation answers on its domain and on its onion address. |

## Outside Services

| Service in the original | What the role does |
|---|---|
| Amazon SES (mail) | Replaced by the mail server of the platform. |
| Amazon S3, SQS, DynamoDB, CloudWatch (exports, jobs, topic maps, metrics) | Off. No address and no key is set. |
| Google Translate | Off. |
| Anthropic, OpenAI, Gemini (summaries, topic names, moderation) | Off. |
| Comment filter | This release has none, neither its own nor an outside one. The switches for it are stored and never read. An administrator accepts or refuses statements by hand. |
| Simple Analytics (visit counter in three pages) | Taken out of the pages at build time. The platform can add Matomo. |
| Google Analytics | Off. No tracking number is set. |
| Topic map of an example conversation, loaded from Amazon S3 on the start page | Taken out at build time. |
| Datadog | Off. |
| Donation advert in every mail | Taken out together with the Amazon sender. |

## Acceptance Criteria

### Build

- [ ] `make compose-deploy mode=initialize apps=web-app-polis variant=0` builds the server, the static files and the statistics worker from the pinned commit and ends without an error.
- [ ] The build stops when a patch no longer fits the pinned source.
- [ ] Every base image of the build is declared in `meta/services.yml` and listed by the image discovery.
- [ ] Every page offers the source of the running version, patches included, as a download from the installation itself.

### Data

- [ ] A start with an empty database applies every migration before the server answers.
- [ ] A conversation and its votes are still there after every container was created anew.
- [ ] The database lies in a named volume that the backup covers.

### Sign-in and rights

- [ ] An administrator signs in with the platform account and creates a conversation.
- [ ] An account of the group `user` signs in, and the server refuses its request to create a conversation with HTTP 403.
- [ ] The server refuses the token of an account in neither group with HTTP 403, and the page shows an error instead of starting the sign-in again.
- [ ] The vote of an account in neither group is stored with `participation: guest` and refused with HTTP 403 with `participation: verified`.
- [ ] An account that is no longer an administrator cannot change a conversation it created.
- [ ] After the logout the administration page asks for a sign-in again.

### Taking part

- [ ] With `participation: guest`, two people vote without an account, and the result shows both votes.
- [ ] With `participation: verified`, a vote without a sign-in gets HTTP 401 and is not stored.
- [ ] With `participation: verified`, the vote of a signed-in account is stored for that account.
- [ ] A statement stays in its box until the server has stored it, also over the way to the sign-in and back.
- [ ] A value other than `guest` or `verified` stops the deploy with a message that names both.

### Outside services

- [ ] The browser asks no foreign host while an administrator creates a conversation, people vote and the report opens.
- [ ] A mail that Polis sends arrives over the mail server of the platform.

### Platform

- [ ] The dashboard shows a tile for Polis.
- [ ] Every container has a health check, and the deploy waits until the server answers.
- [ ] The pages work under a content security policy that names no foreign host.
- [ ] Variant 0 runs with every platform service on, except the documentation, and with guests as participants. Variant 1 runs with only the sign-in, the onion address and the documentation on, and with verified accounts.
- [ ] The role deploys in compose and in swarm.
- [ ] A second deploy changes nothing.

## Out of Scope

- Topic maps, summaries and moderation by language models. They need the large statistics image, an object store with the DynamoDB interface and an outside model.
- The new voting page of upstream (`client-participation-alpha`).
- Import of a conversation from pol.is.

## Validation

```bash
make compose-deploy mode=initialize apps=web-app-polis variant=0 full_cycle=true
```
