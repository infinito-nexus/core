# Jellyfin

## Description

[Jellyfin](https://jellyfin.org) is a free, open-source media server. This role deploys the official `jellyfin/jellyfin` container behind the Infinito.Nexus reverse proxy, with Keycloak OIDC (web) and central LDAP authentication provisioned via the Jellyfin auth plugins.

## Overview

Jellyfin stores its metadata in internal SQLite under `/config` - it needs **no external database**. The role persists three named volumes: `/config`, `/cache`, and `/media`. Media libraries are added in-app against `/media`.

## Features

- **Open-source media streaming** - movies, shows, music, live TV from the official Jellyfin server.
- **Keycloak OIDC (web)** - one-click web sign-in via the [`jellyfin-plugin-sso`](https://github.com/9p4/jellyfin-plugin-sso) plugin against the platform Keycloak.
- **Central LDAP** - the [`jellyfin-plugin-ldapauth`](https://github.com/jellyfin/jellyfin-plugin-ldapauth) plugin checks name and password against the platform OpenLDAP. It answers where LDAP is on without SSO, and beside SSO only while the [native apps](#native-apps) are switched on.
- **Native apps** - with SSO on, an app signs in through Quick Connect; a switch lets the members of one group use their directory password instead, see [Native apps](#native-apps).
- **Break-glass admin** - a local administrator seeded via the first-run wizard (`/Startup`), independent of SSO/LDAP.
- **Login methods:** `services.jellyfin.login.method` declares `sso`, `ldap` and `native`. Jellyfin has no setting that hides its own sign-in form, so [configure-auth.sh](./files/shell/configure-auth.sh) writes the sign-in page through the server branding: `sso` puts the "Sign in with Keycloak" button into the login disclaimer, and with `ldap` and `native` both off the custom CSS hides the password form, the user picker, "Manual Login", "Quick Connect" and "Forgot Password". Local and LDAP accounts share one form (shared form), so `native: false` in LDAP mode cannot keep other local accounts out. Jellyfin has no second factor, passkey or self-registration of its own. The CSS only shapes the web client: native Jellyfin apps keep their own sign-in screen, and [Native apps](#native-apps) describes who gets in there.
- **Break-glass path:** the local administrator signs in through `POST /Users/AuthenticateByName` of the Jellyfin API or through any native Jellyfin app with its local password, whatever the web sign-in page shows; the Playwright helper `signInViaBreakGlass` hands such an API session to the web client.
- **No sign-in without a password:** Jellyfin takes an empty password for an account that has none. The proxy refuses every password sign-in whose password is missing or empty, and each deploy gives accounts without a password a random one that nobody knows.
- **Administrator role from the IdP:** every realm user may sign in; members of the `administrator` RBAC group of `web-app-jellyfin` get the Jellyfin administrator flag. The SSO plugin reads it from the `groups` claim, the LDAP plugin from the `memberOf` entry of the group, and both remove the flag at the next login of a user who left the group.
- **Account updates by administrators only:** the proxy lets `POST /Users` and `POST /Users/<id>` through only after Jellyfin confirmed an administrator session ([vhost_extra.conf.j2](./templates/nginx/vhost_extra.conf.j2)). The dashboard works as before; a script needs its token in a header, because the check does not read `api_key` from the address.
- **LDAP profile image:** an account the LDAP plugin creates takes the directory photo (`jpegPhoto`) as its avatar, and [photo_sync.py](./files/python/photo_sync.py) pushes a changed photo to the existing account as a host hook of [sys-ctl-mtn-rbac-sync](../sys-ctl-mtn-rbac-sync/) at every deploy and on its timer. The hook reads the directory itself and writes as the local administrator, so it needs LDAP but not the LDAP plugin.
- **No external database** - self-contained SQLite under `/config`.
- **CPU transcoding** - the container gets no GPU device, so Jellyfin transcodes in software on the CPU.
- **No root under Kubernetes:** The pod runs as `1000:1000` and may write to its three volumes and `/tmp` only. Its image has no Python, so [tasks/utils/request.yml](./tasks/utils/request.yml) sends the API calls of the deploy with the pod's own `curl`; Compose and Swarm send them from the host through the network namespace of the container.

## Authentication & Admin Model

Jellyfin has **no native OIDC/LDAP**; auth is plugin-based with an important client-coverage caveat:

- **LDAP plugin** works on **every client** (web + native Android/iOS/TV/desktop apps).
- **OIDC SSO plugin** is **web-UI only** - native apps cannot open it, but a person signed in on the web can let an app in through Quick Connect.

Where the deployment does not use the LDAP plugin, [remove-ldap-plugin.sh](./files/shell/remove-ldap-plugin.sh) first removes the plugin and its settings, and the deploy restarts Jellyfin.
Then [configure-auth.sh](./files/shell/configure-auth.sh) completes the first-run wizard (seeds the break-glass admin), installs the plugins the deployment uses and writes their settings.
The deploy restarts Jellyfin once to load the plugins and once more to apply the settings.

## Native apps

This section applies where SSO is on.
Without SSO, the switch below has no effect: every directory user signs in with name and password on the web and in the apps where `services.ldap.enabled` is `true`, and no directory password works where it is `false`.

### Switch off (default)

A directory password opens nothing, neither on the web page nor in an app nor through the API.
Apps sign in through Quick Connect:

1. Choose "Quick Connect" in the app, which shows a short code.
2. Sign in to Jellyfin in the browser through SSO.
3. Open "Quick Connect" in the user menu there and enter the code.

An app without Quick Connect cannot sign in while the switch is off.

### Switch on

1. Set `services.jellyfin.native_apps.enabled` to `true` for `web-app-jellyfin` in the inventory; LDAP MUST be enabled as well.
2. Add the people who need an app with a password to the group `/roles/web-app-jellyfin/native-app-user`, as described in [Administration RBAC](../../docs/administration/configuration/rbac.md).
3. Deploy the role.

Only members of that group can then sign in with their directory name and password; for everybody else SSO and Quick Connect stay the way in.
Application administrators MUST be members of that group too if they want to use a password.
Group members can use the password in the API and in every form that Jellyfin shows, not only in apps, because Jellyfin cannot tell the two apart.
The switch decides this alone: `services.jellyfin.login.method.ldap` only shapes the web sign-in page.
Whoever signed in through SSO first can use the password after the next run of the photo hook, which also opens these accounts for the directory and runs at every deploy and on its timer.

### What a deploy does to apps in use

A deploy with the switch off takes the LDAP plugin away and restarts Jellyfin before it sets up anything else.
If that deploy stops half way, the next one finishes the removal.
If Jellyfin does not take the SSO settings while the switch is off, the deploy fails, because nobody but the local administrator could sign in.
Accounts, watch history and settings stay, and the same person reaches the same account through SSO.
An app that is signed in stays signed in until it signs out or an administrator removes its device in the dashboard.
When it signs in again, it needs Quick Connect.
The same holds for an app of a person who leaves the group: the password stops working, the running session does not.

The local administrator is independent of the switch and keeps its local password.

## Further Resources

- [Jellyfin website](https://jellyfin.org)
- [Container installation](https://jellyfin.org/docs/general/installation/container/)
- [LDAP plugin](https://github.com/jellyfin/jellyfin-plugin-ldapauth)
- [SSO/OIDC plugin](https://github.com/9p4/jellyfin-plugin-sso)
- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/Q1AHrVLgKVPErMC2BH4hU4)

## Persona contract opt-outs

The shared `biber` persona journey is opted out via `PERSONA_BIBER_BLOCKED` in `templates/playwright.env.j2`.
A Jellyfin account binds to exactly one authentication provider, so biber's login is owned by the per-addon specs that know which provider is live: `tests/e2e/playwright/addons/sso-authentication.spec.js` for OIDC and `addons/ldap-authentication.spec.js` for the LDAP-only matrix variant.
The OIDC spec also proves that the server lists the LDAP plugin only while the native apps are switched on, that the API refuses biber's directory password while they are off, and that Quick Connect signs an app in.
The generic persona cannot pick between them and would duplicate or contradict that coverage; `playwright.spec.js` keeps the `guest` scenario and the native administrator login.
