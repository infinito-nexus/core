# 167 - Games Page: web-app-romm

## User Story

As somebody who finds the safety copies of my old games in a box, I want to play one of them now, on the sofa, without installing anything.
I want to sign in with my household account, see my own games with their pictures, click one and play it in the browser.
I want the same folder to feed the console menu on the projector, so that a game never has to be copied twice.

## Background

[RomM](https://github.com/rommapp/romm) manages a game library and plays it in the browser.
The role `web-app-romm` deploys the published image, adds the account rules of the platform when the services start, and connects RomM to the other services.

### Upstream facts

All facts were read from the source of RomM 5.5.2, commit `5c58486b`.

| Topic | Finding |
|---|---|
| Licence | AGPL-3.0. |
| Image | `rommapp/romm:5.5.2` is published for `linux/amd64` and `linux/arm64` and carries every browser player. It declares the volumes `/romm` and `/redis-data`, runs as root, and has no `HEALTHCHECK`. |
| Database | MariaDB, MySQL or PostgreSQL. |
| Redis | An own Valkey starts only while `REDIS_HOST` is empty. |
| Library | `roms/<platform>/<file>` below `/romm/library`. |
| Players | EmulatorJS 4.2.3, Ruffle, js-dos, FAKE-08 for PICO-8 and EasyRPG. Each one loads from the image first and from a foreign CDN only when the own file is missing. |
| Sign-in | One OIDC provider, matched by email. A user without a matching group gets HTTP 403 as raw JSON. |
| Roles | The application knows only `admin` and `user`. What a `user` may do comes from a permission group. The database seeds the groups Viewer and Editor. |
| Scan | Only an `admin` starts a scan by hand. |
| Pictures | The libretro thumbnail server needs no key. IGDB, SteamGridDB, MobyGames, ScreenScraper and RetroAchievements need one. The server fetches them, the browser never does. |
| Foreign request | Every page asks `api.github.com` for a newer release. The application has no switch for it. |

## Decisions

Every decision is a proposal until the maintainer accepts it.

| # | Status | Decision |
| --- | --- | --- |
| 1 | Proposal | The role deploys the full image, not the slim one, because the slim one has no browser players. |
| 2 | Proposal | RomM uses the shared MariaDB and the shared Redis. The Valkey of the image stays off. |
| 3 | Proposal | The operator names one folder, `services.romm.library.root`. The role mounts `<root>/roms` and nothing else of it. An empty value uses a named volume, so the role also deploys without a folder. |
| 4 | Proposal | The library is read-only for the application. `services.romm.library.uploads: true` makes it writable. |
| 5 | Proposal | `<root>/saves` belongs to the console menu. RomM keeps its own save games per account in the volume `romm_saves`, because its save tree carries encoded account folders that no console menu reads. |
| 6 | Proposal | RomM watches the folder and scans it when a file changes, and it scans once per night. A new game appears without an administrator. |
| 7 | Proposal | The platform groups decide who gets in. `administrator` becomes an administrator of RomM, `editor` corrects names and pictures, `player` plays. An account without one of them gets a readable page with a link to the access request instead of raw JSON. |
| 8 | Proposal | RomM creates no account at sign-in. The central RBAC sync creates the account of every member, sets the rights of the role and disables every other account. The email address identifies a person, because RomM lets everybody change the own username. |
| 9 | Proposal | While single sign-on is on, the local administrator is the separate account `romm-breakglass`. RomM refuses single sign-on for an address that already has a local password, so the platform administrator cannot hold both. |
| 10 | Proposal | Keys for picture services are optional. Without any key the role uses the libretro thumbnails. |
| 11 | Proposal | The content policy names no foreign host. It blocks the release check in the browser, before a request leaves it. |
| 12 | Proposal | Netplay stays off and the configuration file is read-only, because netplay loads its player from a foreign CDN first. |
| 13 | Proposal | The role mounts no firmware folder, ships no game and no firmware, and names no source for them. |
| 14 | Proposal | While single sign-on is on, the proxy refuses the calls of RomM that create an account, invite somebody or reset a password, and only the local administrator signs in with a password. The platform groups stay the only way in. |
| 15 | Proposal | Covers, screenshots and manuals need a session. |
| 16 | Proposal | The Python files of the role that run inside RomM are offered under AGPL-3.0-only as well, because they change an AGPL program. Until the maintainer accepts this, they stay under the licence of the repository, and an operator SHOULD NOT offer RomM to others with this role. |

## Acceptance Criteria

### Role

- [ ] The role deploys with `make compose-deploy apps=web-app-romm` and its health check turns healthy.
- [ ] The image version is pinned in `meta/services.yml` and exists for amd64 and arm64.
- [ ] The README states the memory at rest and during a scan, and on which machine it was measured.
- [ ] RomM uses the shared MariaDB and the shared Redis, and no second database or Redis runs in its stack.
- [ ] The stack runs in compose and in swarm mode, and every volume the image declares is mounted.

### Library and saves

- [ ] With `services.romm.library.root` set, the games of `<root>/roms/<platform>/` appear on the page.
- [ ] The application cannot write to the library unless `services.romm.library.uploads` is `true`.
- [ ] A new file in the library appears without a manual scan.
- [ ] Save games live in the volume `romm_saves`, and the backup covers it.
- [ ] The README lists the platform folder names that the console menu shares.

### Sign-in

- [ ] A member of `player`, `editor` or `administrator` signs in through the platform and gets the matching rights.
- [ ] An account without one of these roles sees a readable refusal and no game.
- [ ] Sign-out ends the session of RomM and of the platform.
- [ ] The local administrator signs in while single sign-on is on, as the README describes.

### Pictures

- [ ] The role deploys without a key of a picture service and still shows pictures.
- [ ] Every key is an optional secret of the role.

### Browser

- [ ] A game starts, the picture moves, and a save survives a reload.
- [ ] While a game runs, the browser sends requests to the own hosts only.
- [ ] The README names, for every loosened line of the content policy, the player that needs it and what happens without it.
- [ ] Library, game, sign-in and refusal are usable on a phone and on a desktop.

### Tests

- [ ] A Playwright spec signs in through the platform, adds a free homebrew game, scans, starts it, sees a moving picture, saves and signs out.
- [ ] The spec downloads the homebrew game with a pinned sha256 digest, and the README names its licence and its author.
- [ ] A Playwright spec proves that an account without a role gets no access.
- [ ] `make test` passes.
