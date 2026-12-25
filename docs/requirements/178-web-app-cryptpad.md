# 178 - CryptPad Role with Platform Sign-In and End-to-End Encrypted Documents

## User Story

As a member of an organisation on Infinito.Nexus, I want to write a text or a table together with others in the browser so that nobody who runs the server can read it. I need it for drafts, minutes and lists that the office suite of the platform would store readable on the server. I want to open it with the account I already have.

## Background

[CryptPad](https://github.com/cryptpad/cryptpad) encrypts every document in the browser. The server stores and forwards only encrypted data. The key of a document is the part of its link behind the `#`, which a browser never sends to a server.

### Upstream facts

Checked on 2026-12-24 at tag `2026.10.2`, at the sign-in plugin `1.0.0` and at the package `cryptpad-server` `1.0.8`.

| Topic | Finding | Source |
|---|---|---|
| Releases | 2026.10.0 on 21 October, 2026.10.1 on 10 November, 2026.10.2 on 30 November 2026. | [releases](https://github.com/cryptpad/cryptpad/releases) |
| Security | Three published advisories, each with a fixed version. No published report without a fix. | [advisories](https://github.com/cryptpad/cryptpad/security/advisories) |
| Licence | AGPL-3.0-or-later for the client, the server package and the plugin. The office editors are under the AGPL-3.0 too, and their installer asks for a yes to it. Their archive also holds the fonts Arial and Calibri, which nobody may hand on. | [LICENSE](https://github.com/cryptpad/cryptpad/blob/main/LICENSE), `install-office.sh` |
| Image | `cryptpad/cryptpad:version-2026.10.2` for amd64 and arm64. Upstream gives no support for Docker setups. | [Docker Hub](https://hub.docker.com/r/cryptpad/cryptpad) |
| Needs | 2 GB of memory, 2 CPU cores, 20 GB of disk. No database, no cache, no mail server. Everything is a file. | [administrator guide](https://docs.cryptpad.org/en/admin_guide/installation.html) |
| Two addresses | The page runs on a second address, the sandbox. Code there cannot reach the keys, which stay on the main address. Both must be different origins. | [administrator guide](https://docs.cryptpad.org/en/admin_guide/installation.html) |
| Headers | CryptPad sends its own Content-Security-Policy. Its page `/checkup/` compares the policy with the expected one and fails on any added source. | `www/checkup/main.js` |
| Sign-in | Local accounts, or the plugin for OIDC and SAML. The plugin is not in the image. Its redirect address is `/ssoauth`. | [cryptpad/sso](https://github.com/cryptpad/sso) |
| Keys of a platform account | The plugin stores a random seed for each account on the server. Without a second password the server could derive the keys. The setting `forceCpPassword` makes that password compulsory. | `sso-utils.js` |
| Administrators | An administrator is a public key in the server's settings. The server knows no groups. | `config.example.js` |
| Office editors | Spreadsheets, documents and slides in office formats are not in the image. Upstream's installer fetches them from two GitHub releases, 626 MB together, and checks a pinned SHA-512. They are a changed Euro-Office. Rich text, code, kanban, forms, slides in Markdown and diagrams are built in. | `install-office.sh` |

## Decisions

Every line is a proposal by the agent that wrote this file. None of them is confirmed.

| # | Proposal | Reason | Way back |
|---|---|---|---|
| 1 | The role is `web-app-cryptpad`. The main address is `cryptpad.{{ DOMAIN_PRIMARY }}`, the sandbox is `sandbox.cryptpad.{{ DOMAIN_PRIMARY }}`. | Both share one parent, so one session of the sign-in gate covers both. | Change `meta/domains.yml`. |
| 2 | The platform's sign-in gate stands before both addresses and lets in only the groups `user` and `administrator`. | The plugin has no group check. A person without a group must not reach the application at all. | Remove `allowed_groups`. |
| 3 | Behind the gate the plugin signs the person in at the same Keycloak client, so no second account is needed. | One account for the person, and upstream's own way of doing it. | Set `sso.enabled` to false. |
| 4 | Every platform account must set a second password, the CryptPad password. | Without it the server could read the documents. This is the reason to run CryptPad. | None that keeps the promise. |
| 5 | The administration page is open only to the group `administrator`. The right inside CryptPad is given there by hand to the person's public key. | The server cannot tie a key to a group. | Automate once upstream maps groups. |
| 6 | The deployment creates one local administrator with the name and password of the platform administrator. It signs in at `/login/#standard-login`. Its keys come from a secret of the role, and the server's settings name its public key, so a changed password moves the login and keeps the account. | The project wants one local administrator and no second administrator password. With the key in the settings CryptPad offers no page on which a stranger could become the first administrator. | Remove the step from `tasks/00_core.yml` and `adminKeys` from the settings. |
| 7 | Registration of local accounts is closed before the first start, and every deployment closes it again. | Accounts come from the platform. | Remove the decree from the first start and from the administrator step. |
| 8 | CryptPad's own headers pass through the proxy unchanged. The platform adds no script or style to the pages, so Matomo, the shared design and the shared JavaScript stay off. | A foreign script on the main address could read the keys, and `/checkup/` would fail. | None that keeps the promise. |
| 9 | The dashboard tile opens CryptPad in its own tab. | The policy forbids foreign frames. | None without weakening the policy. |
| 10 | The role builds a small image on top of the pinned one and adds the pinned plugin. | Upstream's way is a manual copy into the running tree. | Drop it once upstream ships the plugin. |
| 11 | The office editors are built into the image with upstream's installer. | Without them there is no spreadsheet. The download happens while the image is built, so no browser and no start needs a foreign host. The image grows by about 1 GB. | Remove one line of the Dockerfile. |
| 12 | CryptPad has one address per network, so a host that serves the open web and Tor offers it on Tor only. | The address is one fixed value in its settings. | Follow upstream. |
| 13 | Shared database, cache and mail are not connected. | CryptPad has no use for them. The gate uses the shared sign-in and its session store. | None needed. |
| 14 | A small page of the role keeps the whole link in the browser tab while the person signs in. | The sign-in form loses the part behind the `#`, and a shared link would open nothing. | Remove the page from the proxy template. |
| 15 | After a sign-out only the tab the person used goes to the sign-out page of the platform. The other tabs stay on CryptPad's notice. When CryptPad ends its own session, the person gives the CryptPad password again and comes back to the document. | CryptPad opens each document in its own tab. Two tabs on that page make each other's form invalid, and the platform session stays open. | Remove one condition in the template. |
| 16 | The page of proposal 14 also deletes what CryptPad left in the browser, except the colour theme and the language. | Somebody may sign out elsewhere on the platform. The next person at the same browser would open the drive of the one before. | Remove two statements from the page. |
| 17 | The image gives the names of the fonts Arial and Calibri to the free fonts Arimo and Carlito. | Nobody may hand on the originals. The free ones have the same widths. | Install licensed fonts. |
| 18 | One small script writes the server's own secret before the first start. | On empty data CryptPad sometimes waits for ever while it makes this secret itself: 1 of 6 first starts on a busy machine, and 0 of 8 with the script. | Remove the script once upstream repairs the start. |
| 19 | Behind the gate a person logs in to CryptPad before any page but a shared link opens, and then comes back to that page. | Without the login the own document looks closed, and the key of a new document is lost with the next sign-in. | Remove `beforeLogin` from the template. |
| 20 | The image changes one text: the page for the CryptPad password shows CryptPad's own warning about a lost password before the choice. | Upstream's text invites people to leave the compulsory password empty. The warning exists in all of CryptPad's languages. | Remove one line of the Dockerfile. |

## Acceptance Criteria

Every box is a proposal too. Each one names how a command proves it.

### Requirement and registration

- [ ] The role `web-app-cryptpad` exists with the files that [099-role-skeleton.md](099-role-skeleton.md) names under "Rendered role", as far as CryptPad needs them, and with its specs in `tests/e2e/playwright/`. `make lint-role` passes for it.
- [ ] `make test` and `make lint` show no failure that the base commit does not show.
- [ ] The image is pinned by version, and the plugin by version and commit.
- [ ] `git diff --stat` against the base lists only the role, this file and the places where a role is registered.

### Start and data

- [ ] The rendered compose file starts, and the health check of the container reports healthy.
- [ ] The role deploys in compose mode, and a second deployment of the same variant reports no change in the role.
- [ ] The role deploys in swarm mode.
- [ ] Documents, uploads, login blocks and settings lie in named volumes, and the backup covers them.
- [ ] After a restart of the container a document written before opens with its words.

### Sign-in and groups

- [ ] A Playwright spec signs a member of the group `user` in through Keycloak, sets the CryptPad password and reaches the drive.
- [ ] A Playwright spec shows that a person without a group of this role gets the refusal page of the gate on the main address and on the sandbox.
- [ ] A Playwright spec shows that a member of `user` does not get `/admin/`, but the refusal page or the page where one asks for access. A member of `administrator` gets it.
- [ ] A Playwright spec signs the local administrator in at `/login/#standard-login` and opens the administration page.
- [ ] A local account cannot be registered: the server refuses the request.
- [ ] A Playwright spec signs out while a second tab is open and shows that the next page asks for the sign-in again.
- [ ] A Playwright spec signs out elsewhere on the platform. The next person at the browser gets the page for an own CryptPad password. The person before comes back to the drive with theirs.
- [ ] A Playwright spec ends the CryptPad session and shows that only the CryptPad password is asked for again.
- [ ] A unit test shows that a changed platform password never removes a second factor of the local administrator.
- [ ] A shared link that is opened without a session leads to its document after the sign-in, and the address of the sign-in does not hold the key.

### Encryption

- [ ] A Playwright spec creates a text, writes a random sentence, opens the link in a second browser and reads the sentence there.
- [ ] A Playwright spec does the same with a sentence in a cell of a spreadsheet.
- [ ] A Playwright spec uploads a picture and shows it in a second browser.
- [ ] After that spec the random sentence is in no file of the volumes, and the same search finds the identifier of the document, so the search looked at the right place.
- [ ] The settings that the server reports make the CryptPad password compulsory for platform accounts.
- [ ] A new person reads that nobody can restore a lost password on the page where the CryptPad password is chosen.
- [ ] The README says what a lost CryptPad password means for the documents, and that an administrator cannot help.

### Addresses, headers and policy

- [ ] The page `/checkup/` reports no failed check of the level error, over the public address and through the proxy.
- [ ] Both addresses answer with exactly one Content-Security-Policy, and it is the one CryptPad sends.
- [ ] A Playwright spec records every request while a text is written, and none goes to a host other than the two addresses and the sign-in.

### Platform

- [ ] The dashboard shows a tile that opens the main address.
- [ ] The variants follow [variants.md](../contributing/design/variants.md) and the rules of the file in [variants.md](../contributing/artefact/files/role/variants.md): the first one runs with the platform sign-in, the second one without it.
