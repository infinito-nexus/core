# 162 - Legal Framework: `meta/legal.yml`, Generated Legal Pages and Consent

## User Story

As a visitor of any site of an instance, I want to find on every page who runs the site, what happens with my data and which cookies are set, and to decide about statistics before they run, so that I use the site informed.

As the operator of an instance, I want these notices generated from what my instance deploys, so that they stay true without hand work and I can show where each statement comes from.

As the author of a role, I want one file in my role where I declare what the application does with personal data, so that the notices cover my role without a change to the legal role.

## Context (2026-12-20)

- [web-svc-legal](../../roles/web-svc-legal/) renders one page, `imprint.html`, in English, from the `service_provider` values into the web root of [web-svc-html](../../roles/web-svc-html/). Its heading still names § 5 TMG; the duty has stood in § 5 DDG since 14 May 2024. Only the footer of [web-app-dashboard](../../roles/web-app-dashboard/) links it.
- No role renders a privacy notice, a cookie list or a notice on AI, and no page asks for consent.
- [sys-front-inj-matomo](../../roles/sys-front-inj-matomo/) loads Matomo into every application whose `services.matomo.enabled` is true. The tracker sets cookies and links them across the sites of the instance; nothing asks the visitor first. Statistics cookies need consent (§ 25 TDDDG).
- [sys-front-inj-all](../../roles/sys-front-inj-all/) already adds snippets to the pages of every proxied application, switched per application by `services.<feature>.enabled`: design, statistics, logout, dashboard, JavaScript. Cosmos reaches a page through [sys-front-inj-design](../../roles/sys-front-inj-design/).
- Every role declares the licence of its upstream in `meta/license.yml`. Nothing comparable exists for personal data.
- On `main`, 211 of 323 roles are invokable; 119 of them carry a `meta/server.yml` or `meta/domains.yml`, so they serve a web face.
- Article 50 of the EU AI Act has applied since 2 August 2026: a person who talks to an AI system must be told so at the latest at the first interaction.
- Roles keep their translations in gettext catalogs under `locale/<language>/LC_MESSAGES/` ([054](054-gettext-catalogs-libretranslate.md)).

## Decisions (operator, 2026-12-20)

| # | Decision | Source |
| --- | --- | --- |
| D1 | The platform serves the legal notices itself; every site of an instance links them. | card 63 |
| D2 | One requirement with three parts: every invokable role declares its facts in `meta/legal.yml`; the legal role renders the pages from the declarations; a cookie check and the embedding in every role. | card 64 |
| D3 | The pages are generated from the declarations, per domain and as a whole, well formatted, in the corporate design of the instance, and hold everything legally relevant plus the popups with the notices. | card 65 |
| D4 | Built so that an operator can meet the GDPR, the TDDDG and the EU AI Act. Never a claim of conformity and never a seal. | card 65 |
| D5 | Statistics are a setting of the Matomo service in its `meta/services.yml`. The default measures as much as EU law allows; an inventory sets another level. | card 66 |
| D6 | The legal links stand in a bar across the bottom of every page. What else the bar holds is [requirement 163](163-platform-bar.md), built in the same pull request. | card 67 |
| D7 | The pages hold all that applies: imprint, privacy notice per site and as a whole, cookie list with settings, AI notice, licences and, once the instance supplies their facts, an accessibility statement and terms of use. | card 68 |
| D8 | A lawyer checks the text blocks once. Until then every page carries the line "Draft, not yet checked by a lawyer", and forms that need the notice stay hidden on production. A block changed later is marked for a new check. | card 69 |
| D9 | English is the base, the texts live in gettext catalogs, and the German translation ships with the first version. Other languages are not needed yet. | card 70 |
| D10 | Besides the bar, every application shows the legal entry natively in its own menu, through a script or another means that fits the application. | card 73 |
| D11 | One page per topic (imprint, privacy, cookies, AI, licences); the privacy page holds one section per site. | card 04efbe03 |
| D12 | The legal role records every consent event pseudonymously in its own server log. | card 702922e4 |

## Approach

```mermaid
flowchart LR
    subgraph R["🧩 Every invokable role"]
        L["📄 meta/legal.yml: data, cookies, hosts, AI"]
        LI["📄 meta/license.yml"]
    end
    I["🗂️ Inventory: provider, officer, authority, processors"]
    L --> G["⚖️ web-svc-legal"]
    LI --> G
    I --> G
    G --> P["📚 Legal pages: imprint, privacy, cookies, AI, licences"]
    P --> B["🧭 Platform bar on every page (163)"]
    P --> E["🔗 Legal entry in the own menu of each application"]
    G --> Q["💬 Popup on the first visit"]
    Q --> C{"🍪 Visitor allows statistics?"}
    C -- "yes" --> M["📈 Level after consent"]
    C -- "no" --> N["📉 Level before consent"]
    L --> T["🧪 Check: the browser holds and contacts only what is declared"]
```

- **Declare.** A role states facts, not wording: which data it processes, for what, on which basis, how long, who receives it, which cookies and browser storage it sets, which hosts outside the instance the browser contacts, and whether a person talks to an AI system. Each fact is a key of a fixed vocabulary.
- **Render.** The legal role owns one text block per key and joins the blocks of the deployed roles into the pages. A statement on a page therefore traces back to one line of one role, and the wording has one home.
- **Link and ask.** The platform bar of requirement 163 carries the legal links on every page, and each application shows them in its own menu as well. A popup informs on the first visit and asks where consent unlocks more.
- **Check.** A test compares what the browser really holds and contacts with what the roles declare.

## Acceptance Criteria

### 1 · Declaration

- [ ] Every invokable role carries `meta/legal.yml`, and a lint fails for an invokable role without it.
- [ ] The file declares the processing of personal data as a list of entries with purpose, categories of data, legal basis, retention, recipients and transfers outside the EU and the EEA.
- [ ] Each processing entry names its evidence: the upstream document or the setting of the role it rests on.
- [ ] The file declares every cookie and every key of browser storage the role sets, with name or pattern, purpose, category (`essential` or one that needs consent), lifetime and the party that sets it.
- [ ] The file declares every host outside the instance that the browser of a visitor contacts, with purpose and country.
- [ ] The file declares whether a person interacts with an AI system in the role, whether the role generates synthetic content, and whether its models run on the instance or at a provider.
- [ ] The file declares whether the role publishes content of its users to other persons.
- [ ] A role with a web face declares the route by which its application shows the legal entry in its own menu or footer: `setting`, `redirect`, `selector`, `script`, or `none` with a reason.
- [ ] Purposes, categories, legal bases, retention rules and cookie categories are keys of vocabularies the legal role ships; a lint fails for an unknown key.
- [ ] A role that processes no personal data and sets no cookie says so with explicit empty lists.
- [ ] The declaration is a root of the role's assembled meta payload, so an inventory and a variant can override it.

### 2 · Legal pages

- [ ] The legal role renders the pages from the declarations of the roles deployed on the instance and from no other role.
- [ ] The privacy notice holds every item of Article 13 GDPR: the controller with address and contact from `service_provider`, the data protection officer and the supervisory authority when the inventory sets them, purposes and legal bases, recipients, transfers, retention, the rights of the person, the right to withdraw consent and the right to complain to an authority.
- [ ] The privacy notice holds one section per site of the instance, addressed by its domain, with the purposes, data, legal bases, retention, recipients and transfers of the application behind it.
- [ ] A site's section includes the facts of the shared services it uses, such as sign-in, statistics, web server and mail, drawn from their own declarations.
- [ ] The privacy notice holds one summary of the whole instance: every recipient and every transfer outside the EU and the EEA.
- [ ] The cookie list shows every declared cookie and storage key of the deployed roles with purpose, category, lifetime and party, per site and as one table.
- [ ] The AI notice lists every deployed role in which a person interacts with an AI system or that generates synthetic content, and where its models run.
- [ ] The licence page lists every deployed role with the licence of its upstream from `meta/license.yml`.
- [ ] The imprint names § 5 DDG and shows every part the inventory sets: representative, register entry, VAT number, supervisory authority, professional rules, the person responsible for editorial content and the statement on consumer dispute resolution.
- [ ] When a deployed role publishes content of its users, the pages show the contact points for authorities and for users and the way to report illegal content (Articles 11, 12 and 16 DSA).
- [ ] The accessibility statement and the terms of use are rendered when the inventory supplies them.
- [ ] A part without facts is left out and never rendered empty.
- [ ] The pages take the design of the instance through the design injection, as the imprint does today.
- [ ] The role publishes the address of each page; a consumer reads it from `service_provider.legal` and gets the empty string while the legal role is not deployed.

### 3 · Wording, release and languages

- [ ] Every text block, the popup and the legal entries of the bar are gettext messages with English as the source, in a catalog of the legal role.
- [ ] The German catalog ships complete; a test fails for a German message that is missing or marked fuzzy.
- [ ] The pages and the popup show German to a browser that prefers German and English to every other; the visitor switches the language on the page.
- [ ] The legal role keeps a register of checked blocks: key, digest of the checked wording per language and date of the check.
- [ ] A page that renders a block whose wording differs from the register carries the line "Draft, not yet checked by a lawyer".
- [ ] The role publishes whether every rendered block is checked; a form that needs the privacy notice reads that value and stays hidden on production while it is false.

### 4 · Statistics

- [ ] `services.matomo.tracking` in `meta/services.yml` of [web-app-matomo](../../roles/web-app-matomo/) holds two levels: the one before the visitor chose and the one after the visitor allowed statistics. An inventory overrides both.
- [ ] Three levels exist. `none` sends nothing to Matomo. `anonymous` measures without cookie, without browser storage, without reading the device beyond what the browser sends with every request, and with a shortened IP address. `full` measures with cookies as today.
- [ ] Until the lawyer check of D8 is recorded, the shipped default is `none` before the choice and `full` after it. The check decides whether `anonymous` before the choice is lawful across the EU; if so, it becomes the default.
- [ ] The tracker snippet follows the level in force: nothing loads under `none`, and under `anonymous` cookies and browser feature detection are off.
- [ ] Under every level the visitor switches statistics off entirely in the cookie settings.
- [ ] The privacy notice and the cookie list state the levels in force.

### 5 · Embedding and consent

- [ ] Where the platform bar of requirement 163 is on, it carries the legal entries: imprint, the section of that site in the privacy notice, cookie settings and, where they apply, the AI notice and the way to report content.
- [ ] On an instance that deploys the legal role, every site shows the legal links through the bar or through its native entry; the deploy fails for a site with neither.
- [ ] On the first visit a popup tells which cookies are set and asks about every category that needs consent. When consent would unlock nothing, the popup only informs.
- [ ] Before the visitor allows a category, the browser holds no cookie of that category and sends no request to a host declared for it.
- [ ] Allowing and declining take one click each and look the same.
- [ ] One choice holds for every site of the instance under the same base domain, and the visitor changes it at any time under the cookie settings; a withdrawal stops the category at once and removes its cookies.
- [ ] An application in which a person interacts with an AI system shows the AI notice at the latest at the first interaction.
- [ ] The popup is operable by keyboard and by screen reader.

### 6 · Native legal entry

- [ ] `setting`: the role sets the application's own options for imprint and privacy links to the generated pages.
- [ ] `redirect`: the proxy of the role sends the application's own legal addresses to the generated pages.
- [ ] `selector`: the role declares the place in its menu or footer that takes the entry, and one shared script of the legal role inserts it; the role ships no script of its own for it.
- [ ] `script`: the role's own injected JavaScript inserts the entry, for an application the declared form cannot serve.
- [ ] The routes are tried in this order; a role that declares `script` or `none` states why the earlier routes do not fit.
- [ ] A lint fails for a role with a web face that declares no route, and for `none` without a reason.
- [ ] The label of the entry comes from the catalogs of the legal role.
- [ ] Where the declared place is missing on a page, nothing else on the page changes.
- [ ] A Playwright check per role asserts that the native entry is visible on the start page and leads to a generated page; it fails when a declared place matches nothing.

### Cookie check

- [ ] A Playwright check per role compares the cookies and storage keys the browser holds after the role's spec with the declarations of the role and of the shared services it uses; an undeclared one fails the check.
- [ ] The same check records every host outside the instance the browser contacted and fails on an undeclared one.
- [ ] The same check fails when a cookie of a category that needs consent exists before consent.

### Tests

- [ ] Unit: the generator renders pages from fixture declarations; the schema lint rejects an unknown key, a missing field and a missing file; a changed block brings the draft line back.
- [ ] Integration: the lint passes for every invokable role of the repository.
- [ ] E2E: the Playwright spec of `web-svc-html` opens every legal page in English and in German; the spec of one application walks the popup (allow, decline, change, withdraw) and asserts the requests and cookies before and after, once per statistics level.
- [ ] One variant of the legal role runs with the popup on and one with it off.

### Documentation

- [ ] [layout.md](../contributing/design/role/services/layout.md) lists `meta/legal.yml`, and a page next to it describes its fields and vocabularies.
- [ ] The README of `web-svc-legal` describes the pages, the instance values, the register of checked blocks and how a new text block is added.
- [ ] The README of `web-app-matomo` describes the statistics levels.

## Operator actions (outside the repository)

- Have a lawyer check the text blocks and the default statistics level (D5, D8).
- Supply the facts of the instance: data protection officer, supervisory authority, processors such as the hosting provider, register entry and VAT number, and, where they apply, the accessibility statement, the terms of use and the contact for reports of illegal content.

## Cross-linking

- [163 - Platform Bar](163-platform-bar.md), [056 - Corporate Design Overhaul](056-corporate-design-overhaul.md), [100 - Cosmos Background](100-cosmos-background.md), [054 - gettext Catalogs](054-gettext-catalogs-libretranslate.md), [039 - Core i18n Consumers](039-core-i18n-consumers.md), [142 - Official Roles](142-official-roles.md)
