# RomM

## Description

[RomM](https://romm.app/) manages a library of retro games, shows them with pictures and plays them in the browser.

## Overview

This role deploys the official `rommapp/romm` image behind the reverse proxy of the platform, with sign-in through the platform.
The operator names one folder that holds the games.
RomM reads that folder, looks up a picture for every game and starts a game with one click, without anything to install.
The same folder can feed a console menu on a projector, so no game is copied twice.

RomM uses the shared MariaDB and the shared Redis of the platform.
The role ships no game and no firmware, and it names no source for either.

## Features

- **Play in the browser:** EmulatorJS runs most systems, Ruffle runs Flash, js-dos runs Windows 3.x and 9x, FAKE-08 runs PICO-8 and EasyRPG runs RPG Maker games. Every player loads from the own server.
- **One library folder:** `services.romm.library.root` names the folder on the host, read-only for RomM unless `services.romm.library.uploads` is `true`.
- **Automatic scan:** RomM watches the folder and scans it after a change, and it scans the whole library once per night.
- **Pictures without a key:** The server fetches covers from the libretro thumbnails by file name. Optional keys add better pictures.
- **Own save games per person:** Saves and save states live in the volume `romm_saves`, which the volume backup covers.
- **Roles from the platform:** The groups `player`, `editor` and `administrator` decide who gets in and what they may do.
- **Readable refusal:** A person without a role sees a page that says so and links to the access request.

## Library

The role mounts `<root>/roms` and nothing else of the folder.
The deploy stops when `<root>/roms` does not exist, so an unmounted drive never looks like an empty library.

```yaml
applications:
  web-app-romm:
    services:
      romm:
        library:
          root: /srv/games
          uploads: false
```

| Path | Used by |
| --- | --- |
| `<root>/roms/<platform>/<file>` | RomM and the console menu |
| `<root>/saves` | the console menu only |

RomM keeps its own saves in the volume `romm_saves`, because it stores them per account under encoded folder names that no console menu reads.
Without a `root` the library is the named volume `romm_library`, which only an upload can fill.
The deploy prints a warning when uploads are off as well, because nobody can fill that library.
The volume backup covers `romm_library`, but not a folder on the host.
In swarm mode a `root` keeps RomM on the stack host, because only that node holds the folder.

### Platform folders

The folder names are the platform names of RomM.
A console menu that shares the library MUST use the same names.

| Player | Folders |
| --- | --- |
| EmulatorJS, Nintendo | `nes` `famicom` `fds` `snes` `sfam` `n64` `gb` `gbc` `gba` `nds` `nintendo-dsi` `virtualboy` |
| EmulatorJS, Sega | `sms` `gamegear` `genesis` `segacd` `sega32` `saturn` |
| EmulatorJS, Sony | `psx` `psp` |
| EmulatorJS, Atari | `atari2600` `atari5200` `atari7800` `lynx` `jaguar` |
| EmulatorJS, NEC | `tg16` `turbografx-cd` `supergrafx` `pc-fx` |
| EmulatorJS, SNK | `neogeoaes` `neogeomvs` `neo-geo-pocket` `neo-geo-pocket-color` |
| EmulatorJS, Bandai | `wonderswan` `swancrystal` `wonderswan-color` |
| EmulatorJS, arcade | `arcade` `mame` `fbneo` `fba` |
| EmulatorJS, home computers | `amiga` `amiga-cd32` `acpc` `c64` `c128` `c-plus-4` `cpet` `vic-20` `zxs` `dos` |
| EmulatorJS, other | `3do` `colecovision` `doom` `philips-cd-i` |
| Ruffle | `flash` `browser` |
| js-dos | `win3x` `win9x` |
| FAKE-08 | `pico` |
| EasyRPG | `rpg-maker` |

Some systems start only with a firmware file.
The role mounts no firmware folder.

## Sign-in and roles

| Role | Rights in RomM |
| --- | --- |
| `player` | see the library, play, keep own saves |
| `editor` | the rights of a player, correct names and pictures, delete entries, and add or delete game files when uploads are on |
| `administrator` | everything, including the scan by hand and the settings |

When an editor deletes an entry, RomM also deletes the notes, the play status and the own pictures that every person added to that game.
The save games stay.

RomM creates no account at sign-in.
The hook [rbac_sync.py](./files/python/rbac_sync.py) of [sys-ctl-mtn-rbac-sync](../sys-ctl-mtn-rbac-sync/) creates the account of every member of a role group, gives it the rights of the role and disables every other account.
It runs at every deploy and on the timer of that role, so a new member waits for the next run.
Without OpenLDAP the inventory names the members and the timer stays off, so a changed role takes effect with the next deploy.
The email address identifies a person, so every member needs one that no other member uses.
The hook reports a member without such an address and creates no account for that member.
A member who changes the name in RomM and gets a new address before the next sign-in receives a second, empty account.

RomM stores the name and the email address of every member.
A person who loses every role keeps a disabled account with both until an administrator deletes it in RomM.

While single sign-on is on, the proxy refuses the calls of RomM that create an account, invite somebody or reset a password.
Covers, screenshots and manuals need a session as well, so an app that loads covers without signing in shows none.

[sitecustomize.py](./files/python/sitecustomize.py) adds the rules of the platform to the services of RomM itself:

- While single sign-on is on, only the local administrator signs in with a password, and nobody changes a password inside RomM.
- While single sign-on is on, a person without any group counts as a person without a role.
- The heartbeat names no platform folder, so the list under "Folder mappings" in the settings stays empty.

[start.sh](./files/shell/start.sh) loads these rules for the services alone, because the hook has to write accounts without them.

**Login methods:** `services.romm.login.method` declares `sso` and `native`.
While `native` is off, RomM sends every visitor straight to the sign-in of the platform.
The sign-in button carries only the domain, because RomM writes "Login with" before the name.
The hook also removes the password of every account except the local administrator.

**Break-glass path:** while single sign-on is on, the local administrator is the separate account `romm-breakglass`.
It signs in at `/login?bypass_autologin=true` with its password when the sign-in of the platform is unavailable.
While single sign-on is off, the local administrator is the platform administrator.
[start.sh](./files/shell/start.sh) creates the account before the web server listens, and every run of the hook repairs it.
The break-glass account keeps no access token.

## Picture services

Every key is an optional secret of the role, and an empty one switches its service off.

| Service | Secrets |
| --- | --- |
| IGDB | `igdb_client_id`, `igdb_client_secret` |
| SteamGridDB | `steamgriddb_api_key` |
| MobyGames | `mobygames_api_key` |
| ScreenScraper | `screenscraper_user`, `screenscraper_password` |
| RetroAchievements | `retroachievements_api_key` |

## Memory

The image exists for amd64 and arm64.
The numbers below come from an x86 virtual machine and count the RomM container alone, without the shared MariaDB, Redis and Keycloak.
No Raspberry Pi was measured.

| State | Memory |
| --- | --- |
| At rest after a start | 401 to 435 MiB |
| At rest after some use | 542 to 573 MiB |
| Scan of 500 new games, without picture downloads | up to 705 MiB |

[services.yml](./meta/services.yml) limits the container to 1.5 GiB.

## Content security policy

[csp.yml](./meta/csp.yml) loosens four lines of the platform policy, and a game of EmulatorJS starts only with all four.

| Line | Needed by | Without it |
| --- | --- | --- |
| `script-src 'unsafe-eval'` | EmulatorJS: every core builds its control functions from strings. The line also admits WebAssembly, which Ruffle, js-dos, FAKE-08 and EasyRPG need. | The core stops with an `EvalError` before the first picture. |
| `script-src-elem blob:` | EmulatorJS: it unpacks the core in the browser and starts it from memory. | The core never starts. |
| `connect-src blob:` | EmulatorJS: the core loads its WebAssembly part from memory. | The core starts and stops without a picture. |
| `worker-src blob:` | EmulatorJS: a worker unpacks the core. js-dos: the DOS machine runs in a worker. | The core is never unpacked. |

EmulatorJS, js-dos and RomM name foreign hosts as a fallback for a missing file and for version checks.
The policy names none of these hosts, so the browser blocks such a request before it leaves.
[config.yml](./files/config.yml) turns netplay off, because EmulatorJS loads its netplay cores from a foreign host.

[vhost_extra.conf.j2](./templates/nginx/vhost_extra.conf.j2) sends further headers:

- The policy of the platform goes out with every answer, because a browser replaces the stored policies of a page with those of a 304 answer.
- A second policy limits pictures to the own hosts and the host of the platform logo, because RomM falls back to the address of the picture service for a cover it did not store.
- The policy of RomM is passed on, because it puts uploaded manuals and library files into a sandbox.
- The player pages use `Cross-Origin-Embedder-Policy: credentialless`, because `require-corp` would block the shared stylesheet of the CDN host.

## Container start

The container starts without `SSL_CERT_FILE`, because the image reads the file behind every `*_FILE` variable into the environment and the CA bundle is too large for that.

## Test game

The Playwright suite plays [Libbet and the Magic Floor](https://github.com/pinobatch/libbet) by Damian Yerrick, a free homebrew game for the Game Boy under the zlib License.
The suite downloads version 0.08 from the release page of its author, compares it with the sha256 in [_shared.js](./tests/e2e/playwright/_shared.js) and removes it from the library at the end.
The empty folder `gb` stays, because RomM deletes no platform folder.
The repository holds no copy of the game.

## Persona contract opt-outs

[playwright.env.j2](./templates/playwright.env.j2) declares `PERSONA_BIBER_BLOCKED=true`, because `biber` belongs to no role group of RomM.
[test-administrator-persona.js](./tests/e2e/playwright/test-administrator-persona.js) does not use the shared `runAdminFlow`, because RomM hands over to Keycloak only a moment after the page loads.

## Biber coverage

[test-refused.js](./tests/e2e/playwright/test-refused.js) covers `biber` as the person without a role: `biber` signs in at the platform, gets the refusal page with status 403 and holds no session.
No spec signs in as `player` or `editor`, because the platform has no persona with one of these roles.
The unit tests of [rbac_sync.py](./files/python/rbac_sync.py) cover the mapping of both groups.

## Licence

RomM is licensed under [AGPL-3.0-only](https://github.com/rommapp/romm/blob/5.5.2/LICENSE).
The role uses the image as published, but [sitecustomize.py](./files/python/sitecustomize.py) changes the sign-in and the heartbeat of RomM while it runs, so people use a modified version.
Section 13 of the licence gives everybody who uses such a version over a network a right to its source.
The source is the one of RomM at the version in [services.yml](./meta/services.yml) together with the Python files of this role, which lie beside [sitecustomize.py](./files/python/sitecustomize.py).
An operator who offers RomM to others MUST tell them where to find both, because no page of RomM names the files of the role.
These Python files run inside RomM, so the paragraph of [LICENSE.md](../../LICENSE.md) on files that extend a deployed application licenses them under AGPL-3.0-only as well, for this combination only.

## Further resources

- [RomM documentation](https://docs.romm.app/)
- [RomM source code](https://github.com/rommapp/romm)
- [EmulatorJS](https://emulatorjs.org/)
