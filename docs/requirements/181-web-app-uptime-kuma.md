# 181 - Uptime Kuma as a Status Page for Every Deployed App

## User Story

An operator of Infinito.Nexus needs one simple page that shows whether every deployed app answers. The same operator wants to show such a page to customers, without giving them an account. Prometheus and Checkmk measure more, but their pages are made for administrators and not for a customer.

As an operator, I want [Uptime Kuma](https://github.com/louislam/uptime-kuma) as a role `web-app-uptime-kuma` that watches every deployed app by itself, so that I see an outage at once and can publish a status page when I choose to.

## Context (2026-12-24)

Checked in the image `louislam/uptime-kuma:2.5.13-slim-rootless`, on its Docker Hub page and in the upstream repository.

| Topic | Finding |
|---|---|
| Project | MIT licence. Newest stable release 2.5.13 of 2026-12-01; 3.0.0 is a beta. |
| Image | Official, for `amd64`, `arm64` and `arm/v7`. The `-slim` tags leave out the bundled Chromium and the bundled MariaDB, and `-slim-rootless` also runs without root. |
| Database | SQLite or MariaDB, chosen by `UPTIME_KUMA_DB_*`. Upstream advises against NFS for `/app/data` because of the SQLite file, which the app does not open when it uses MariaDB. |
| Sign-in | One local account. No OIDC, no LDAP. The setting `disableAuth` signs every visitor in as that account. |
| Interface | Monitors, settings and status pages are changed through socket.io events only. There is no REST interface for them. |
| Status pages | The app shows every status page to everybody. It has no switch that keeps a page private. |
| Public data | `/api/status-page/<slug>` names a monitor's address only when its `sendUrl` is on. |
| Memory | 124 MiB for the app after the first start against MariaDB, without monitors. |

## Proposed Decisions

Every row is a proposal of the implementing agent. Nobody has confirmed one yet.

| # | Proposal | Reason |
|---|---|---|
| 1 | The role is `web-app-uptime-kuma`, its address `status.{{ DOMAIN_PRIMARY }}`. | A customer understands the word, and no role uses it. |
| 2 | The image is `louislam/uptime-kuma` with a pinned `-slim-rootless` tag. | The database comes from the platform, no browser check is needed to see whether an app answers, and nothing in the container needs root. |
| 3 | The database is the shared MariaDB. No cache is wired. | The app can use MariaDB and has no use for Redis. |
| 4 | The sign-in is the oauth2-proxy gate, open to the administrator group of the role only. | The app has no OIDC, and whoever enters can change every monitor. |
| 5 | Behind the gate the app's own sign-in is off. Without the gate it is on, with the platform administrator as its account. | One sign-in is enough, and no installation is ever without one. |
| 6 | A setting `status_page.public` decides whether one status page is reachable without sign-in. It is `false` in the role. | A page for customers is a choice of the operator. |
| 7 | With the setting on, the proxy opens the paths of that one page and nothing else. With it off, or for any other page, the proxy refuses a visitor without sign-in. | The app itself protects no page. |
| 8 | A deploy keeps one HTTP monitor per deployed `web-app-*` role that serves a domain, and marks it as managed. | The mark separates it from monitors made by hand. |
| 9 | The deploy talks to the app through its own socket interface, with the client library in the image. | A write into the database would bypass the running app and its checks. |
| 10 | The public page lists the managed monitors by name, and never with an address. A setting `status_page.hidden` keeps the named apps off the page. | An address tells a stranger where to knock, and a customer need not see internal tools. |
| 11 | An outage is mailed to the platform administrator through the platform's mail service. | A page nobody looks at does not report an outage. |
| 12 | `/app/data` is a named volume and part of the backup. | It holds uploaded logos and the app's copy of its database access. |
| 13 | The proxy adds a secret header behind its sign-in, and a small preload in the app refuses the socket interface, the metrics, the badges and every other status page without it. | With its own sign-in off, the app would trust everybody who finds a way past the proxy's rules. |
| 14 | Behind the gate the preload ends each connection after five minutes, and the browser connects again through the proxy. | The proxy checks a connection only when it opens, so without a limit an open dashboard would outlive a lost membership. |

## Out of Scope

- Checks inside an app, such as a sign-in or a database query.
- Uptime Kuma 3, which is a beta.
- A second status page kept by the deploy. An operator can still make one by hand; it stays behind the sign-in.

## Acceptance Criteria

### Role

- [ ] `make compose-deploy mode=initialize apps=web-app-uptime-kuma full_cycle=true` ends without a failed task for every variant of the role.
- [ ] The role runs in compose and in swarm, and its container becomes healthy in both.
- [ ] The database lies in the shared MariaDB when the platform shares one, and `/app/data` is a named volume that the backup covers.
- [ ] `make lint` and `make test` show no failure that `main` does not show as well.

### Sign-in

- [ ] A Playwright spec shows that a member of the role's administrator group signs in through the platform and reaches the dashboard without a second sign-in.
- [ ] A Playwright spec shows that a signed-in person outside the group gets no access.
- [ ] A connection opened before somebody lost access ends within five minutes, and an open form of everybody else keeps what was typed.
- [ ] A Playwright spec shows that a visitor without sign-in reaches neither the dashboard nor the socket interface, also when the public page is on and the path is disguised, for example as `/socket.io/..%2Fassets/`.
- [ ] Without the gate, a Playwright spec signs in with the platform administrator's account.

### Status page

- [ ] With `status_page.public: true`, a Playwright spec opens the page without sign-in and finds the name of a deployed app.
- [ ] The same spec finds no monitor address and no private IP address in the page or in the answers it loads.
- [ ] With `status_page.public: false`, a Playwright spec gets no status page without sign-in.
- [ ] No page of the app loads anything from a foreign host.

### Monitors

- [ ] After a deploy, a Playwright spec finds exactly one monitor for a deployed app, and its state is up.
- [ ] A second deploy without a change adds, edits and removes no monitor, and its task reports no change.
- [ ] After an app leaves the deployment, the next deploy removes its monitor.
- [ ] A monitor made by hand is still there, unchanged, after a deploy.

### Platform

- [ ] The dashboard shows a tile for the role, and the platform's logout ends the session at the gate.
- [ ] The health check of the platform accepts the role's domain.
- [ ] With the mail service on, the managed monitors use one mail notification to the platform administrator.
