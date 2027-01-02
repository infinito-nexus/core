# 212 - Crawler Protection for Public Apps

## User Story

As a person who works with a public app of Infinito.Nexus, I want crawlers to stop using up the whole server so that the app stays fast for me while git, federation, feeds, honest search engines and people without JavaScript still get in.

## Background

Crawlers read public apps page by page, and a code forge has millions of pages: every version of every file has one. On one public Gitea they made 4977 of 7482 visits in 15 minutes, from 688 networks. Each address asked for only a few pages, so a limit per address finds nothing to stop.

### Facts established by research

Read on 29 December 2026. Gitea was read at `v28.5.0`, the version `web-app-gitea` pins, and Anubis at its newest release `v1.29.1`.

| Topic | Finding | Source |
| --- | --- | --- |
| Gitea's own switch | `REQUIRE_SIGNIN_VIEW=expensive` asks visitors to sign in before the pages that cost much: file versions, history, blame, comparisons, archives, issues, pull requests, wiki. Start page, repository page, git over HTTPS and the feeds of a person, a repository, its releases and its tags stay open. | [blockexpensive.go](https://github.com/go-gitea/gitea/blob/e8593fc0200c32cf9a6511de73fe87d93f8fceb2/routers/common/blockexpensive.go) |
| Price of that switch | The feed of a single branch, direct links to a file and the pictures a README takes from its own repository ask for a sign-in too. | blockexpensive.go |
| Forgejo | The project has no Forgejo role, so there is nothing to change. | `roles/` |
| GitLab | It has no such switch. Its own limits count per address or per account, and it can hide public pages only altogether. | From knowledge of GitLab, not read at the pinned version |
| Anubis, licence | MIT, Copyright 2025 Xe Iaso. | [LICENSE](https://github.com/TecharoHQ/anubis/blob/1b50fc1955294af9ebfd74383e07ad0d409c275f/LICENSE) |
| Anubis, images | `ghcr.io/techarohq/anubis:v1.29.1` exists for AMD64 and ARM64. | Registry |
| Anubis, way of working | The browser solves a small sum and gets a cookie for seven days. The cookie holds for one address, so a phone that changes its network gets the check again. The page needs JavaScript and exists in 31 languages. | [lib](https://github.com/TecharoHQ/anubis/tree/1b50fc1955294af9ebfd74383e07ad0d409c275f/lib) |
| Anubis, search engines | It knows search engines by their name together with their published addresses. A name alone proves nothing. | [_allow-good.yaml](https://github.com/TecharoHQ/anubis/blob/1b50fc1955294af9ebfd74383e07ad0d409c275f/data/crawlers/_allow-good.yaml) |
| Anubis, visitor data | It keeps the address of a visitor in memory for 30 minutes and writes it to its log with every message. | lib |
| Logs today | The access log of the front proxy holds visitor addresses. The host keeps it for seven days. | [services.yml](../../roles/sys-svc-journalctl/meta/services.yml) |

### In-repo analogues

- [`sys-svc-app-control`](../../roles/sys-svc-app-control/): a page of the front proxy in every language of the platform.
- [`svc-ai-agent-broker`](../../roles/svc-ai-agent-broker/): two containers that talk over a socket file instead of a port.
- [`sys-svc-proxy`](../../roles/sys-svc-proxy/): the one place every app's location comes from.

## Picture

```mermaid
flowchart TD
    A[Request to a public app] --> B{Style, script or picture?}
    B -- yes --> OK[The app answers]
    B -- no --> C{Does the app itself say: this person is signed in?}
    C -- yes --> OK
    C -- no --> D{Way for machines or for the sign-in?}
    D -- yes --> F
    D -- no --> E{Check page switched on and not yet passed?}
    E -- yes --> P[Check page, with a way to sign in]
    P -- passed --> F
    E -- no --> F{Room left in the common limit?}
    F -- yes --> OK
    F -- no --> W[Busy page: wait or sign in]
```

## Proposed Decisions

The owner ordered the protection in two stages with a check page, beginning with this requirement. Everything more exact than that order is a proposal of an agent. The operator has confirmed none of the decisions below.

| # | Decision | Reason | Rejected |
| --- | --- | --- | --- |
| 1 | The apps go first. Gitea gets `expensive` as the default of its role, and the inventory can change it. | The app knows best which of its pages are expensive. | `true`: it would hide public code altogether. |
| 2 | One common limit per app for all visitors without a sign-in together. A single address may use up a quarter of it. | Hundreds of networks with few visits each only show up as a sum. The quarter keeps one rude visitor from shutting out all others. | Only a limit per address or per network: it stops none of the 688 networks. |
| 3 | The proxy asks the app whether a request belongs to a signed-in person. It sends only the cookie or the `Authorization` header of that request and remembers the answer for a minute. | Only the app can tell a real session from an invented one. | Trusting that a cookie or header is there: anybody can invent one. Asking only the sign-in gate: people with a password, a token or a remembered session would be shut out. |
| 4 | The proxy remembers a fingerprint of the cookie, never the cookie itself, and only in memory. | A copy of the memory opens no account. | Keeping the session. |
| 5 | Questions about unknown cookies share a budget, and unknown passwords and tokens share a smaller one. A password is never free to guess, not even on an open way. | Invented credentials must not become a new way to overload the app, and each password costs the app a slow sum. | Asking without a bound. |
| 6 | Every app has four kinds of ways: open (style, scripts, pictures, and downloads and jobs that bring a token of their own), sign-in, machines (git, feeds, API, federation, well-known addresses, start page) and pages. Each kind except open has its own limit, so full pages never stop git or the sign-in. | A person must always be able to sign in, and a program cannot solve a check. | One limit for everything. Free ways by the name of the program: every crawler can call itself git. |
| 7 | Over the limit a visitor gets status 429, a time to wait and a page with the way to sign in, in the visitor's language. git gets status 401 instead. | Programs understand 429, people understand the page. git sends its password only after a 401, so a 429 would shut out people with an account. | Letting visitors wait in line: that keeps connections open. |
| 8 | The check page is Anubis in its own container beside the front proxy, reached over a socket file. | No port and no address range of its own. One place for all apps. | One Anubis per app in the way of every request: more parts, and signed-in people would pass through it as well. A check page of our own: more to keep safe. |
| 9 | Only search engines whose published addresses prove them pass the check without solving it: Google, Apple, Bing, DuckDuckGo, Qwant, Kagi, Marginalia and Mojeek. Everybody else gets it, and nobody is refused by name. | One plain rule. | Lists of bad names: they are never complete and hit innocent people. Yandex: it proves itself only over DNS, and a slow DNS answer would open the check to everybody who calls themselves Yandex. Archives and collectors of texts: they are no search engines. |
| 10 | If the check page fails, visitors pass on to the common limit, and the fault is logged. | A broken extra must not close the app. | Refusing everybody. |
| 11 | Limit and check are off unless the app's `meta/services.yml` switches them on. First Gitea: the limit on, the check off. | Each app has other ways for machines, and they have to be written down first. | On for all apps at once. |
| 12 | The name and picture of Anubis stay on its page. | The authors ask for it, and the page is their work. | Removing them. |

## Acceptance Criteria

### Requirement

- [ ] The operator has read this text and approved it before the merge.

### Apps

- [ ] A fresh Gitea asks a visitor to sign in before a page with the history of a repository.
- [ ] The start page and the page of a public repository open without a sign-in.
- [ ] A value in the inventory replaces the default.
- [ ] The README of Gitea says which feeds and links need a sign-in.

### Signed-in people

- [ ] A signed-in person gets every page while the limit for visitors is used up.
- [ ] A signed-in person never sees the check page.
- [ ] A request with a personal token counts as signed in.
- [ ] An invented cookie, an invented token and an invented user header count as a visitor.
- [ ] After the sign-out a cookie counts as a visitor's within two minutes.
- [ ] The proxy hands no cookie from its question on to the visitor.

### Visitors

- [ ] Many addresses with few visits each use up one common limit.
- [ ] A single address leaves room in the limit for the others.
- [ ] A visitor over the limit gets status 429 with `Retry-After` and a page with the way to sign in.
- [ ] The sign-in page opens while the limit for pages is used up.
- [ ] A visitor without JavaScript finds the way to sign in on the check page and comes back to the wanted page afterwards.
- [ ] After the check the visitor stands on the wanted page, with every part of its address.

### Machines

- [ ] `git clone` over HTTPS works without a sign-in while the check is on and the limit for pages is used up.
- [ ] git with a password or a personal token works while the limit for git is used up. A deploy token counts as a visitor, because Gitea has no address that tells whether it is valid.
- [ ] The feeds of a repository, the API, federation, the well-known addresses and the health checks never meet the check page.
- [ ] The above holds with Compose and with Swarm, on the ClearNet address and on the onion address.
- [ ] A program that only calls itself a search engine gets the check.

### Pages for people

- [ ] The busy page and the added part of the check page appear in every language the platform is translated into.
- [ ] Both pages can be used with the keyboard alone, and a screen reader reads their state.

### Privacy

- [ ] The limit stores no cookie, and an address only in memory and for less than a minute.
- [ ] The check page keeps an address in memory for at most 30 minutes, and its log holds no address of a visitor whose check goes well.
- [ ] No log of this protection is kept longer than the access log of today. The documentation names each log with its lifetime.
- [ ] The legal page of the server names the two cookies of the check page.

### Load

- [ ] A small load test in CI sends visits from many addresses and measures that a signed-in person still gets fast answers. Without the limit it fails.

### Settings

- [ ] An app without the setting gets a vhost without any change.
- [ ] An app that switches the check on without a way to sign in stops the deploy with a message.

## Out of Scope

- Apps besides Gitea. Each needs its own list of ways for machines.
- Protection against an attack that fills the network line.
- Blocking of countries, networks or names.
- Git over SSH.

## Validation Apps

`web-app-gitea` with `svc-prx-openresty`, and `web-app-gitea` together with `web-app-keycloak`.

```bash
make compose-deploy mode=initialize apps=web-app-gitea variant=0 full_cycle=true
make compose-deploy mode=initialize apps=web-app-gitea variant=2 full_cycle=true
```
