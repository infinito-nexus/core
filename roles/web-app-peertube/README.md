# PeerTube

## Description

PeerTube is a decentralized, open-source video hosting platform that empowers creators to share videos without relying on centralized services. It leverages federated architecture and peer-to-peer technologies to provide scalable, secure, and community-driven video streaming.

## Overview

This Docker Compose deployment sets up PeerTube with integrated support for essential services such as a PostgreSQL database, Redis cache, and an NGINX reverse proxy for secure HTTPS termination and domain routing. The configuration supports advanced security settings, modular service scaling, and automated environment injection.

## Features

- **Decentralized Video Hosting:**
  Distribute video hosting across multiple instances to enhance resilience and avoid single-point control.

- **Scalability and Performance:**
  Efficiently manage video transcoding, live streaming, and storage through containerized microservices.

- **Customizable Configuration:**
  Tailor settings such as storage, email delivery, and administrative parameters using environment variables and configuration files.

- **Secure and Private:**
  Built-in support for TLS, secure SMTP integration, and strict administrative controls to ensure data protection.

- **Federated Communication:**
  Designed to operate within a federated network, enabling seamless sharing and interconnection with other PeerTube instances.

- **Fork images:**
  Deploys a fork of PeerTube that the inventory names, as a published image or as a build from an address and a commit, see [Running a fork](#running-a-fork).

- **Automatic Upgrades:**
  Detects the release the existing data was written by, runs the upstream migration scripts up to the pinned release and reseeds the client assets, see [Upgrade.md](./Upgrade.md).

- **Replacing a video file:**
  `services.peertube.video_file.update.enabled` in [meta/services.yml](./meta/services.yml) lets everyone who manages a video replace its file while its address and number stay; it is `true` by default. An owner, an editor of the channel, a moderator or an administrator can therefore change what stands behind an address other people already shared; `false` in the inventory forbids it.
  The inventory wins over the same setting in PeerTube's administration.

- **Upload accounts:**
  `services.peertube.uploaders` in [meta/services.yml](./meta/services.yml) lists accounts for tools that upload films. It is empty by default. Such an account holds the role User, owns one channel and signs in with name and password over the API, with and without single sign-on. The section [Upload accounts](#upload-accounts) says how to declare one.

- **Profile from the identity provider:**
  An account created through the OpenID Connect plugin takes its display name, email and interface language from the `name`, `email` and `locale` claims.

- **Role groups:**
  The work splits by channel, because in swarm PeerTube and its database can run on different nodes and PeerTube publishes no host port there. At deploy time, once on the stack host, [tasks/rbac/provision.yml](./tasks/rbac/provision.yml) runs [files/python/rbac/provision.py](./files/python/rbac/provision.py) inside PeerTube's network namespace on its node: as root it creates the accounts of the `administrator` and `moderator` role group members that have an e-mail and no account yet. A member whose username or e-mail a local account of somebody else holds is not created but named as a warning, because that account could be a self-registration waiting for the member's role; the warning does not fail the deploy, so a stranger's signup cannot block it. A member whose username or e-mail an OpenID Connect account already holds is skipped, since PeerTube keeps the e-mail it first saw and the directory may have changed it since. It retries the whole run three times, 10 seconds apart; a 409 counts only when an account with the member's username and e-mail exists afterwards. A creation error that outlasts the retries fails the deploy after the hook below has run, so one bad member blocks neither the linking nor a demotion. The deploy also fails when the stack host is not among the play's hosts, instead of skipping the creation. Unlike the former hook, the timer does not retry a creation, so such a failure waits for the next deploy. [files/python/rbac/sync.py](./files/python/rbac/sync.py) then runs as a host hook of [sys-ctl-mtn-rbac-sync](../sys-ctl-mtn-rbac-sync/) on the node of the database container, at every deploy and on its timer, and only talks SQL: [files/sql/rbac/link-preprovisioned-accounts.sql](./files/sql/rbac/link-preprovisioned-accounts.sql) hands a local account to the OIDC plugin only when one role group member carries both its username and its e-mail and nobody has used it yet (no `lastLoginDate`, no OAuth token), so an account a failed deploy created but never linked is linked on the next run while an account someone registered and logged into is never taken over, and [files/sql/rbac/reconcile-roles.sql](./files/sql/rbac/reconcile-roles.sql) converges the PeerTube role of every OpenID Connect account to Administrator, Moderator or User from its groups. The same statement deletes every password-grant token of an OpenID Connect account: PeerTube refuses password logins to those, so such a token only stems from a login that read the account just before the link committed. A second statement there sets `noWelcomeModal` on every OpenID Connect administrator: PeerTube 8 otherwise opens its first-run setup wizard, a modal with a static backdrop that Escape does not close, on every page of such an administrator, although the deployment owns the platform name, logos, colours and sign-up settings the wizard writes. A member added between deploys therefore has its role within one timer interval once the account exists, and gets a pre-provisioned account at the next deploy or its own at the first OIDC login. The local `root` account keeps its role, and its password never reaches the hook.

- **Login methods:**
  `services.peertube.login.method.<method>.enabled` in [meta/services.yml](./meta/services.yml) declares `sso`, `native`, `2fa` and `registration`. `registration` sets `PEERTUBE_SIGNUP_ENABLED` and `sso` together with `native` sets `PEERTUBE_CLIENT_MENU_LOGIN_REDIRECT_ON_SINGLE_EXTERNAL_AUTH`, so the header login link goes straight to Keycloak while the OIDC entry is the only one ([templates/env.j2](./templates/env.j2)). PeerTube has no setting that drops the local form, the OIDC entry or the TOTP second factor, so [templates/javascript.js.j2](./templates/javascript.js.j2) hides the `/login` form while `native` is off, the "Sign in with" block while `sso` is off and the two-factor section of the account settings while `2fa` is off; PeerTube has no setting that requires its TOTP second factor, so `login.method.2fa.enforced` only offers it for enrollment here. Break-glass: `/login?fallback=local` shows the form again for the local `root` account; the OAuth password grant of `/api/v1/users/token` that [tasks/03_admin.yml](./tasks/03_admin.yml) uses stays open as well.

## Addons

Role-level extensions are declared in `meta/addons/`, one file per addon:

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| `peertube-plugin-auth-openid-connect` | `plugin` | enabled whenever the `sso` service is present (`web-app-keycloak` co-deployed) | `sso` → `web-app-keycloak` |

The plugin is installed through PeerTube's own `plugin:install` and its settings row is upserted by [tasks/oidc/enable.yml](./tasks/oidc/enable.yml), so its enablement derives directly from the `sso` service flag. Coupling is asserted by [tests/e2e/playwright/addons/peertube-plugin-auth-openid-connect.spec.js](./tests/e2e/playwright/addons/peertube-plugin-auth-openid-connect.spec.js).

## Running a fork

By default the role deploys the upstream image `chocobozzz/peertube` at the pinned version, and an inventory that sets none of the keys below gets exactly that. An inventory can name a fork instead, in one of two ways. The role checks these keys before it clones or starts anything, and stops with the name of the key when they do not fit together.

### Published image

Name the image and its tag:

```yaml
applications:
  web-app-peertube:
    services:
      peertube:
        image: registry.example/fork/peertube
        version: v9.0.1-audio-tracks
        fork:
          migration_version: 1211
```

The tag starts with the upstream release the fork is based on, `vX.Y.Z`, and may add a suffix. Use a new tag for every image: the role replaces the web client only when the image reference changes.

### Build from a commit

Name the address of the repository and a commit:

```yaml
applications:
  web-app-peertube:
    services:
      peertube:
        custom: true
        version: v9.0.1
        fork:
          repository: https://git.example/fork/peertube.git
          commit: 0123456789abcdef0123456789abcdef01234567
          migration_version: 1211
```

The role clones that commit on the stack host, builds `support/docker/production/Dockerfile` from it and tags the image `peertube_custom:<version>`. In Swarm mode it also pushes the image to the registry of the swarm.

| Key below `services.peertube` | Meaning |
|---|---|
| `custom` | `true` builds the image, `false` pulls it. |
| `image` | The image to pull. A build ignores it. A name that ends with `/chocobozzz/peertube` is a mirror and counts as the upstream image. A mirror under another name counts as a fork: the next deploy replaces the web client once and writes the longer record of a fork into `peertube.release`. |
| `version` | The upstream release the image is based on, for a published image also its tag. The release has to be listed in [peertube_upgrade.py](./filter_plugins/peertube_upgrade.py). |
| `fork.repository` | `https://` without credentials, or `file://` with an absolute path on the stack host. The address contains no `@`. |
| `fork.commit` | The full 40-character commit id. A branch, a tag or a short id is refused, because it can name another source on the next deploy. |
| `fork.migration_version` | `LAST_MIGRATION_VERSION` from `server/core/initializers/constants.ts` of the fork. Leave it out when the fork adds no migration. |

No value may contain whitespace. `services.peertube.repository`, `services.peertube.ref` and `services.stack.checkout` follow the fork keys, and the role refuses other values there.

A fork that stores audio tracks receives them at `/api/v1/videos/<id>/audio-tracks/<language>`. The proxy gives this path the size limit of a video upload, `services.peertube.upload.video_max_size`, hands the file on while it arrives, and passes only `PUT`, `DELETE` and `OPTIONS`.

### Limits

- The role passes no login to the repository or the registry of the fork, so both have to be readable without one.
- The commit pins the source of the fork. It does not pin what the Dockerfile downloads: its base image tag and its distribution and npm packages.
- A build compiles the server and the web client on the stack host. Plan several gigabytes of memory and disk for it, or publish an image.
- Instances that mirror the videos of this one and run without audio tracks download the added tracks too, but allow only 5 % more than the size of the video files. They cannot mirror a video whose added tracks exceed that.
- Once a fork has migrated the data, the upstream image no longer takes it over. See [Upgrade.md](./Upgrade.md) for the way back.

### Source offer

PeerTube is licensed under the AGPL-3.0. Whoever lets others use a modified version over the network has to offer them its source. PeerTube has no setting for that address, and its About page keeps linking to the upstream project, so the role cannot do this for you. Add a link to the source of the deployed commit yourself, for example to the terms of the instance under Administration, Settings, Information.

## Developer Notes

The native `root` account signs in with the **first 50 characters** of the platform administrator's password, not the whole secret. PeerTube caps a user password at 50 characters and 72 bytes (`CONSTRAINTS_FIELDS.USERS.PASSWORD`, "Limited by bcrypt algorithm"), and a declared user's password is 64 characters: handed over in full, `/api/v1/users/token` answers `too_long_password` and `npm run reset-password` refuses it with "New password is invalid.". `PEERTUBE_ROOT_PASSWORD` in [vars/main.yml](./vars/main.yml) is the single place that bounds it; the deploy, the design token and `templates/playwright.env.j2` all read it from there. Signing in through Keycloak uses the full password.

The root password never enters the container environment. PeerTube's installer prints the initial root password to its log on first start, so `PT_INITIAL_ROOT_PASSWORD` stays unset: PeerTube logs a random password nobody uses, and [03_admin.yml](./tasks/03_admin.yml) replaces it right after through `npm run reset-password`, which reads the real password from stdin.

PeerTube needs no `ulimits` in the compose file. Node.js raises its own soft limit for open files to the hard limit when it starts, and the programs it starts, such as ffmpeg, inherit the raised value. `services.peertube.pids_limit` in [services.yml](./meta/services.yml) caps the processes and threads of the container.

See [Upgrade.md](./Upgrade.md) for guidance on upgrading your PeerTube deployment.

### Upload accounts

The inventory pins the password of a user without platform accounts and names the user, the channel and the storage limit in the list of the role:

```yaml
users:
  films:
    username: films
    accounts: []
    password: "{{ vault_films_password }}"
applications:
  web-app-peertube:
    services:
      peertube:
        uploaders:
          - user: films
            channel: platform_films
            storage: 20G
```

- `accounts: []` keeps the user out of Keycloak, the directory and the mail provider. The deploy stops and names the key when `accounts` holds an account of the platform, when no password is pinned or when PeerTube would refuse the password: it takes 8 to 50 characters and at most 72 bytes.
- [07_upload_accounts.yml](./tasks/07_upload_accounts.yml) runs [upload_accounts.js](./files/javascript/upload_accounts.js) inside the PeerTube container. It gets every secret on stdin and uses the token the deploy already holds for `root`. It never signs in as an upload account: a changed password shows in the stored hash.
- The program marks its accounts with `infinito-upload-account` in `"user"."pluginAuthExternalId"`, a column PeerTube reads only for plugin accounts. Only a marked account is changed or blocked. An unmarked account of the same name stops the deploy, unless it is a local User that owns the channel and already holds the pinned password, which is what an interrupted deploy leaves behind. So keep the entry until a deploy ran through: only then a later removal blocks the account. The mark also sets `lastLoginDate`, so the role group hook never links the account to the OIDC plugin.
- An account that leaves the list is blocked and keeps its films. When it returns, it is unblocked. An account an administrator blocked by hand stays blocked and stops the deploy, and so does one whose role somebody changed by hand.
- The deploy also stops when the list names another channel for an existing account, because PeerTube cannot rename a channel.

## Biber coverage

No `biber:` assertion pins the application role that [`meta/rbac.yml`](./meta/rbac.yml) offers biber: none checks a role-scoped element or the absence of an admin-scoped one, so the scenarios prove the non-admin sign-in but not the role it maps to. A follow-up tightens them.

## Further Resources

- [PeerTube Official Documentation](https://docs.joinpeertube.org/install-docker)
- [PeerTube GitHub Issues](https://github.com/Chocobozzz/PeerTube/issues/3091)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/VN7YZTQM34SyQJDeXU5Q2B)
