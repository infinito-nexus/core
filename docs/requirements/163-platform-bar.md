# 163 - Platform Bar: the Dashboard Menu on Every Page

## User Story

As a visitor inside any application of an instance, I want the menu of the platform at the bottom of every page, so that I reach the other applications, my account, help and the legal notices without going back to the dashboard.

As the operator of an instance, I want one menu definition for the dashboard and for the bar, so that an entry I change shows up everywhere.

As the author of a role, I want the bar to arrive through the front injection, so that my role needs no markup of its own.

## Context (2026-12-20)

- [web-app-dashboard](../../roles/web-app-dashboard/) renders its menu from the templates under `templates/menu/`. The upper part holds the applications, three buttons that act on the dashboard frame (full screen, new tab, reload) and the account or the sign-in. The lower part holds documentation, slides, solutions, source code, follow us, contact and the imprint.
- The dashboard shows every deployed application to every visitor. A role-gated application shows a lock, and the sign-in gate decides.
- An application opened inside the dashboard frame sits under that menu. An application opened directly, through its own address, a deep link or a link in a mail, shows none of it and offers no way back to the platform.
- [sys-front-inj-all](../../roles/sys-front-inj-all/) adds snippets to the pages of every proxied application, switched per application by `services.<feature>.enabled`: JavaScript, logout, design, statistics, dashboard. [sys-front-inj-dashboard](../../roles/sys-front-inj-dashboard/) only tells the dashboard where the framed application navigated.
- [Requirement 162](162-legal-framework.md) needs the legal links on every page of every site.

## Decisions (operator, 2026-12-20)

| # | Decision | Source |
| --- | --- | --- |
| D1 | The legal links stand in a bar across the bottom of every page. | card 67 |
| D2 | By default the bar holds what the dashboard menu holds. This is its own requirement, built in the same pull request as requirement 162. | card 67 |
| D3 | The bar holds the whole dashboard menu: home, applications, account (profile, security, sign out), documentation, source code, follow us, contact and the legal links. The three buttons that act on the dashboard frame stay out. | card 71 |
| D4 | Every visitor may fold the bar into a small tab, and the browser remembers it. In an application where the bar would cover a control, it starts folded; a test finds those applications. | card 72 |
| D5 | The bar is a service of each application and shows where that service is on. By default it is on everywhere as soon as the menu is deployed; each application overrides it in its `meta/services.yml`, as for every service. | card 73 |
| D6 | The bar is slim, 40 px high, and shows the logo of the instance and every entry as icon with label. | card 9e313357 |

## Approach

```mermaid
flowchart LR
    LG["⚖️ Legal entries (162)"] --> D["🗂️ One menu definition"]
    D --> DB["🏠 Menu of the dashboard"]
    D --> F["📄 Menu file of the instance"]
    INJ["🧷 Front injection where services.menu is on"] --> B["🧭 Bar on every page"]
    F --> B
    B --> H{"🖼️ Inside the dashboard frame?"}
    H -- "yes" --> X["🙈 Bar hidden"]
    H -- "no" --> S["👀 Bar shown"]
```

- **One definition.** The menu entries move to one place that the dashboard and the bar both render. The legal entries of requirement 162 join it.
- **One file per instance.** The deploy renders the definition once into a file the browser caches. The snippet on a page is the same few lines everywhere and holds no entry.
- **A service like the others.** The bar is one more feature of the front injection, switched by `services.menu.enabled`, so it reaches every application the way design and statistics do.

## Acceptance Criteria

### 1 · One menu

- [ ] The entries live in one definition that the dashboard and the bar both render; an entry added there appears in both without a second edit.
- [ ] The bar shows home, the applications as the dashboard lists them, the account with profile, security and sign out, documentation, source code, follow us, contact and the legal group. The buttons for full screen, new tab and reload appear in the dashboard only.
- [ ] The list of applications is the one the dashboard shows to every visitor.
- [ ] An entry whose role is not deployed is left out.
- [ ] An inventory replaces or extends the definition.
- [ ] The legal group holds the entries requirement 162 publishes: imprint, the section of the site in the privacy notice, cookie settings and, where they apply, the AI notice and the way to report content.
- [ ] The labels are gettext messages with English as the source, and the German catalog ships complete.

### 2 · The bar

- [ ] One provider role owns the menu definition, the menu file and the bar.
- [ ] Every role with a web face carries the service `menu` in its `meta/services.yml`, on by default exactly when the provider role is deployed.
- [ ] A role or an inventory switches `services.menu.enabled` per application, as for every service, and the front injection adds the bar only where it is on.
- [ ] A lint fails for a role with a web face that pins the bar off and declares no native legal entry (requirement 162).
- [ ] The snippet injected into a page holds no menu entry; the entries come from one file per instance that the browser caches.
- [ ] Inside the dashboard frame the bar is hidden, and the dashboard shows the same entries in its own menu.
- [ ] The bar takes colours and fonts from the design of the instance and stays readable over Cosmos.
- [ ] On a narrow screen the bar shows the legal entry and one menu button; the other entries open from that button.
- [ ] One click folds the bar into a small tab labelled as the menu and one click opens it again; the browser remembers the state.
- [ ] A role sets the folded start for its application in its service configuration; folded, the legal entries stay at most two clicks away.
- [ ] The bar is a navigation landmark, operable by keyboard and by screen reader, with a contrast of at least 4.5 to 1.
- [ ] The bar and its file pass the content security policy of every application through the hashes the injection already computes.
- [ ] The bar sets no cookie, contacts no host outside the instance and stores at most its own folded state, declared as essential in `meta/legal.yml` of the legal role.

### Tests

- [ ] Unit: the definition renders to the menu file; an entry of an undeployed role is left out.
- [ ] E2E: an application opened directly shows the bar with the entries of the definition; the same application inside the dashboard frame shows none; the home entry leads to the dashboard and the privacy entry to the section of that site.
- [ ] E2E: a check per role opens the start page at a desktop and at a phone size and fails when the bar, in the state the role starts it in, covers a control of the application.
- [ ] E2E: folding and opening the bar survives a reload.
- [ ] One variant of the provider role runs with the bar on and one with it off.

### Documentation

- [ ] The README of the provider role describes the bar, its switch and how an entry is added to the definition.
- [ ] The README of `web-app-dashboard` names the definition as the source of its menu.

## Cross-linking

- [162 - Legal Framework](162-legal-framework.md), [056 - Corporate Design Overhaul](056-corporate-design-overhaul.md), [100 - Cosmos Background](100-cosmos-background.md), [054 - gettext Catalogs](054-gettext-catalogs-libretranslate.md)
