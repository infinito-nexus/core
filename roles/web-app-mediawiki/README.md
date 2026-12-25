# MediaWiki

## Description

Empower your knowledge base with MediaWiki, a versatile and collaborative platform designed to build comprehensive, user-driven documentation. MediaWiki offers a rich extension ecosystem, robust content management capabilities, and customizable configurations to transform your information into a vibrant, living resource.

## Overview

This role deploys MediaWiki using Docker, automating the setup of your wiki instance along with its underlying MariaDB database. It handles generating the essential configuration file (LocalSettings.php) from a seeded template and integrates with an NGINX reverse proxy for secure, efficient web access.

## Features

- **Collaborative Editing:** Enable multiple users to create and update content simultaneously through an intuitive interface.
- **Extensible Architecture:** Leverage a wide range of extensions and customization options to tailor the wiki experience to your needs.
- **Robust Content Management:** Organize, categorize, and retrieve information efficiently with powerful content management tools.
- **Scalable Deployment:** Utilize Docker for a portable and scalable setup that adapts as your community grows.
- **Secure and Reliable:** Benefit from secure access via an NGINX reverse proxy combined with a MariaDB backend for reliable data storage.
- **Role mapping:** PluggableAuth's `mapped` group sync sets the wiki groups from the `groups` claim at every OIDC login: `administrator` grants `sysop`, `bureaucrat` and `interface-admin`; the `bureaucrat` and `interface-admin` roles grant their namesake group alone. A user who leaves a role group loses the wiki group at the next login.
- **Account adoption:** `$wgOpenIDConnect_MigrateUsersByUserName` links the first OIDC login to the local account of the same name, so the platform administrator keeps the account `createAndPromote` provisioned.
- **Profile sync:** Every OIDC login rewrites the real name and email address of the wiki account from the `name` and `email` claims.
- **Language and time zone sync:** A `UserLoggedIn` hook in `templates/oidc.php.j2` reads the `locale` and `zoneinfo` claims through `OpenIDConnect::getAttributes` at every OIDC login and saves them as the `language` and `timecorrection` preferences; a claim that names no supported language or no known time zone resets its preference to the wiki default. Special:Preferences shows both preferences disabled.
- **Login Methods:** `services.mediawiki.login.method.*` in [meta/services.yml](./meta/services.yml) drives the sign-in page through [vars/main.yml](./vars/main.yml). `sso` loads PluggableAuth with OpenIDConnect (together with the `sso` service) and grants `autocreateaccount` so a first OIDC login creates its wiki account. `native` sets `$wgPluggableAuth_EnableLocalLogin` and whether `files/shell/realign_admin_password.sh` gives the administrator a local password. `registration` sets `$wgGroupPermissions['*']['createaccount']`, the local sign-up on Special:CreateAccount. `$wgPluggableAuth_EnableAutoLogin` is on while neither `native` nor `registration` is, so `sso` is then the single entry. MediaWiki has no LDAP path, second factor, passkey or magic link here, so the role declares none of them.
- **Break-Glass:** With SSO on, PluggableAuth keeps no local password form, so the break-glass path is the CLI: `maintenance/run.php createAndPromote` and `changePassword` in the MediaWiki container, which `tasks/04_admin.yml` already runs for the administrator.

## Addons

This role ships its OIDC login stack, its AI editing stack, its object-store backend and its cross-role integrations as unified addons declared in `meta/addons/`. Each is a MediaWiki extension installed from upstream and gated on a service flag. Secrets are rendered through the role's templates and never inlined into an addon declaration.

| Addon | Mechanism | Default state | Bridges |
|---|---|---|---|
| PluggableAuth | extension | enabled when `services.sso.enabled` | none |
| OpenIDConnect | extension | enabled when `services.sso.enabled` | `sso` |
| VisualEditorPlus | extension | enabled when `services.litellm.enabled` | `litellm` |
| AIEditingAssistant | extension | enabled when `services.litellm.enabled` | `litellm` |
| AWS | extension | enabled when `services.seaweedfs.enabled` | `seaweedfs` |
| DiscourseSsoConsumer | extension | off; no release is compatible with the PluggableAuth this image carries | `discourse` |
| MachineTranslation | extension | enabled when `services.translate.enabled` | `translate` |
| PeerTubeEmbed | extension | off; no public archive resolves for this extension | `peertube` |

The three partner-bridging addons are `required: false`: they install with their partner and stay out of a deployment that does not carry it. `templates/LocalSettings.php.j2` loads every staged addon that no dedicated block already loads, each behind a `file_exists` guard so a failed stage leaves the wiki up rather than fatal; `MEDIAWIKI_EXT_LOADED_BY_OWN_BLOCK` lists the names a dedicated block already loads, which the generic loop then skips. `tests/e2e/playwright/addons/<id>.spec.js` asserts the loaded state and `tests/e2e/playwright/test-partner-extensions.js` asserts the absent-partner branch.

`meta/addons/` is also the download list: `MEDIAWIKI_EXT_ENABLED` keeps only the addons whose `enabled` resolves true, so a deployment without the matching service never pulls that tarball or runs composer for it.

An addon resolves its tarball from `MEDIAWIKI_EXT_URL_PREFIX` plus its own id and the `REL<major>_<minor>` branch matching the pinned image. An addon that declares `config.archive` in `meta/addons/<id>.yml` uses that URL instead; `AWS` does, because Extension:AWS lives at `edwardspec/mediawiki-aws-s3` rather than under `wikimedia/mediawiki-extensions-*`, and the only `REL` branch it carries is `REL1_34`.

`AWS` therefore carries the tag twice: in `version` (what the drift checker compares against the upstream catalog) and in `config.archive` (what the deploy downloads and what `tests/external/roles/test_pinned_addon_archives_available.py` probes). Move both in the same edit.

## Version upgrades

The `mediawiki_extensions` volume holds the extensions bundled with the image next to the installed addons, and Docker seeds it from the image only once. Every deploy therefore runs [refresh_extensions.sh](files/shell/refresh_extensions.sh) in a one-shot container of the pinned image before the addons are installed:

- It compares `MEDIAWIKI_VERSION` of the image with the version recorded in `.infinito-mediawiki-version` in the volume.
- A volume without the record whose bundled `extension.json` files equal the image's, such as one Docker just seeded, only gets the record.
- On any other difference, including a patch release, it replaces the volume content with the image's bundled extensions and records the new version. The addons are then missing from the volume, so the addon install fetches them again from the `REL<major>_<minor>` branch of the new version and runs composer for them, and `update.php` runs afterwards.
- A record newer than the image stops the deploy and leaves the volume untouched.
- `.infinito-mediawiki-updated` records the version whose `update.php` succeeded. Until it equals the image's version, every deploy runs `update.php` again, so a version change whose deploy stopped before or in the update is finished by the next one.

## AI editing assistant

With `services.litellm.enabled`, `templates/LocalSettings.php.j2` loads `VisualEditor` (bundled in the image), `VisualEditorPlus` and `AIEditingAssistant`, then points the extension's `open-ai` provider at the in-cluster gateway:

- `$wgAIEditingAssistantActiveProvider` is `open-ai`.
- `$wgAIEditingAssistantActiveProviderConnection` is the JSON object `{url, endpoint, model, secret}` built from `MEDIAWIKI_LITELLM_CONNECTION`; `url` is `LITELLM_OPENAI_BASE_LOCAL_URL` and `secret` is this role's own `credentials.litellm_api_key`. The braces are mandatory: a brace-free value is re-wrapped as `{"legacy": ...}` upstream and the provider falls back to the vendor endpoint at `api.openai.com`.
- `$wgHTTPTimeout` is raised inside the same block because core's 25s is below a cold local model's first token.

The wiring block sits behind a `file_exists` guard on `extensions/VisualEditorPlus/vendor/autoload.php`, because `LocalSettings.php` is rendered before the extensions are installed and `VisualEditorPlus` fatals until its composer step has run.

[`tasks/addons/AIEditingAssistant.yml`](tasks/addons/AIEditingAssistant.yml) runs after `update.php`. It includes the shared gateway consumer contract, then reads both globals back out of the running container with `maintenance/run.php getConfiguration --format=json` and asserts the provider, the base URL and the model, so an unconfigured surface cannot reach a green deploy.

## Machine translation

With `services.translate.enabled`, `templates/LocalSettings.php.j2` loads `MachineTranslation` in its own block and sets `$wgMachineTranslationServiceConfig` to `MEDIAWIKI_TRANSLATE_SERVICE_CONFIG`: `type` is `LibreTranslate` and `url` is `MEDIAWIKI_TRANSLATE_URL`, the container-network endpoint `http://<translate service name>:<internal port>` resolved from `web-svc-translate`. The gateway speaks LibreTranslate's shapes, so the extension's own `/languages` and `/translate` suffixes reach it unchanged, and it routes onward to whichever backend serves the pair. Leaving the global unset ships the value from the extension's own `extension.json`, `https://trans.zillyhuhn.com`, and every page the extension translates goes to that third-party host.

The gateway reports only what its backends catalogue, and its chat backend declares none, so `/languages` lists the dedicated engines' coverage rather than every language the gateway can reach. The extension gates on that list, so a language served only by the chat fallback is not offered in the wiki today.

Because the block loads the extension, `MachineTranslation` is listed in `MEDIAWIKI_EXT_LOADED_BY_OWN_BLOCK` and the generic loop skips it.

[`tasks/addons/MachineTranslation.yml`](tasks/addons/MachineTranslation.yml) asserts the endpoint shape before the container is touched (plain `http`, an undotted service name, the engine's internal rather than published port), then reads the global back out of the running container with `maintenance/run.php getConfiguration --format=json` and asserts `type` and `url`, so an extension that fell back to its upstream default cannot reach a green deploy.

## Network siblings

On a node serving the wiki on several networks ([network_modes.md](../../docs/contributing/design/network_modes.md)), `templates/LocalSettings.php.j2` answers each request within the network it arrived on:

- `$wgServer` is the origin of the network sibling the request host names, read with `WebRequest::detectServer()` and looked up in a map rendered from `lookup('network_siblings', …)` with each sibling's `lookup('tls', …, 'url.base')`. A host outside that map, a spoofed `Host` header or a maintenance script without one, gets `$wgCanonicalServer`, the canonical URL that e-mails, feeds and the print footer use.
- Every URL MediaWiki builds from `$wgServer` follows it, including the OpenID Connect redirect URI and the PluggableAuth return URL.
- `$wgRenderHashAppend` carries the selected server, which keys the parser cache per network.
- The design logos, the favicon and the touch icon take the CDN origin of the request's network from a second rendered map, with the canonical CDN as fallback.

## Biber coverage

No `biber:` assertion pins the application role that [`meta/rbac.yml`](./meta/rbac.yml) offers biber: none checks a role-scoped element or the absence of an admin-scoped one, so the scenarios prove the non-admin sign-in but not the role it maps to. A follow-up tightens them.

## Further Resources

- [MediaWiki Official Website](https://www.mediawiki.org/)
- [MediaWiki Documentation](https://www.mediawiki.org/wiki/Manual:Configuration_settings)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/KCD9GhgsLXY4kFwxQeSLUs)

## Swarm + NFS pilot

Volume layout under `DEPLOYMENT_MODE: swarm` with `storage.backend: nfs`:

- **`images/`** opts into NFS (`nfs: true` in the `compose_volumes`
  call from `templates/compose.yml.j2`). The volume is shared across
  all swarm nodes so the MediaWiki application service can be
  rescheduled freely.
- **`extensions/`** stays local. Extensions are rebuilt from the
  role-managed git source on every install — no shared state needs
  to survive a node move.
- **MariaDB data** stays local on the manager node via
  [svc-db-mariadb](../svc-db-mariadb/) pinning. NFS for the DB data
  directory is intentionally out of scope for v1 (locking / `fsync`
  semantics). See 023's Future Extensions.

CI gate: [.github/workflows/call-test-deploy.yml](../../.github/workflows/call-test-deploy.yml)
provisions a 3-node DinD swarm, deploys this role as a stack, drains
the worker running the application service, and asserts that wiki
content survives the reschedule.

## Object storage

With `services.seaweedfs.enabled`, `templates/LocalSettings.php.j2` loads `AWS` and points it at the SeaweedFS S3 gateway:

- `$wgAWSCredentials`, `$wgAWSRegion` and `$wgAWSBucketName` come from `lookup('objstore', application_id, …)`, so the wiki signs with its own per-consumer identity from the engine's `s3.json`.
- `$wgFileBackends['s3']['endpoint']` is the in-cluster `http://…:8333` URL and `$wgFileBackends['s3']['use_path_style_endpoint']` is true. SeaweedFS serves buckets under a path, not a subdomain, so virtual-host addressing resolves nowhere. `$wgAWSUseHTTPS` is false for the same endpoint.
- `$wgAWSBucketDomain` is the public `objstore.public_url` (scheme, the provider's canonical API domain and the bucket path). The extension appends the zone root directory to it and prefixes `https://` only when the value carries no scheme, so a path-style value renders `…/<bucket>/thumb` correctly. `services.seaweedfs.public: true` with `object_acl: true` lets the browser fetch those URLs unsigned only for objects stored with the `public-read` ACL: the extension writes the `public`, `thumb` and `transcoded` zones that way and the `deleted` and `temp` zones as `private`, and a private wiki stores every object as `private`, so its images need `img_auth.php`.
- `$wgEnableUploads` follows the same flag. Extension:AWS only replaces `$wgLocalFileRepo`; it opens no upload surface of its own, so without the object store the wiki keeps its uploads switched off rather than filling the local `images` volume.
- `AWS_REQUEST_CHECKSUM_CALCULATION` and `AWS_RESPONSE_CHECKSUM_VALIDATION` are set to `WHEN_REQUIRED` through `putenv`, the workaround the extension's README prescribes for S3-compatible providers: `aws/aws-sdk-php` is resolved as `^3.67` at install time, and from v3.337.0 the SDK sends checksum trailers by default.

The block sits behind a `file_exists` guard on `extensions/AWS/vendor/autoload.php`, because `LocalSettings.php` is rendered before the extensions are installed and the S3 backend `require`s that autoloader. `tasks/02_extensions.yml` asserts `Aws\S3\S3Client` resolves inside the container afterwards, so an unfinished composer step cannot reach a green deploy.

## Persona contract opt-outs

This role declares `PERSONA_ADMINISTRATOR_BLOCKED` and `PERSONA_BIBER_BLOCKED` in `templates/playwright.env.j2`. Both personas are blocked by `$wgPluggableAuth_EnableAutoLogin`, which this role sets to true in `vars/main.yml`: every anonymous request is bounced straight back into the identity provider, so the verified unauthenticated landing after in-app logout that the persona contract demands can never be observed here. The path back to the generic personas is auto-login off.

The wiki's bureaucrat and sysop is the platform administrator's account, which `files/shell/realign_admin_password.sh` in `tasks/04_admin.yml` creates through `maintenance/run.php createAndPromote` only while local login is on. With `sso` on, `$wgPluggableAuth_EnableLocalLogin` is false, the script sends no password and leaves a missing account to its first OIDC login, which `$wgOpenIDConnect_MigrateUsersByUserName` links to an existing account of the same name. The script promotes an existing account that is no sysop to sysop and bureaucrat only while local login is off and its email, which PluggableAuth confirms when it creates the account, equals `MEDIAWIKI_ADMINISTRATOR_EMAIL`; otherwise the deploy fails and names the reason (local login on, email differs, email unconfirmed). `tests/e2e/playwright/test-rbac-groups.js` asserts the group sync: it adds biber to each role group, signs in through Keycloak, reads the wiki groups from `Special:ListUsers`, then removes the membership and asserts the next login revokes them. It also signs the administrator in and asserts the session belongs to the provisioned account and holds `sysop`, `bureaucrat` and `interface-admin`. `tests/e2e/playwright/test-profile-sync.js` sets `locale` and `zoneinfo` on biber in Keycloak, signs in, and asserts the interface language, the disabled preference fields on `Special:Preferences` and the saved `language` and `timecorrection` options.

The SeaweedFS scenario (`tests/e2e/playwright/test-seaweedfs.js`) is not the biber persona journey and does not read `PERSONA_BIBER_BLOCKED`: it only needs a session that may upload, so it follows the auto-login bounce with biber's Keycloak credentials and gates on `services.sso.enabled` and `services.seaweedfs.enabled`. PluggableAuth auto-creates the wiki account on that sign-in, and it lands in the `user` group, which carries MediaWiki's default `upload` right.
