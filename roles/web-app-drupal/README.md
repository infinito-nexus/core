# Drupal

## Description

[Drupal](https://www.drupal.org/) is a free content management system for websites with many authors, content types and languages. Editors write and publish pages in the browser, and modules extend the system with new functions.

## Overview

This role deploys Drupal in compose and swarm mode. It builds an image that holds Drupal core, Drush and every module in the versions of [composer.lock.json](./files/drupal/composer.lock.json), so the running container never loads or changes code. The sign-in runs through Keycloak, and the groups of a person become roles in Drupal. The database and the cache are the shared MariaDB and Redis of the platform.

## Addons

Role-level extensions are declared in `meta/addons/` (unified addon contract, requirement 026):

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| `infinito_sso` | `module` | enabled with `services.sso`; without it the module is installed but does nothing | `sso` → `web-app-keycloak` |
| `openid_connect` | `module` | enabled with `services.drupal.login.method.sso`, which is on whenever the `sso` service is present (`web-app-keycloak` co-deployed) | `sso` → `web-app-keycloak` |
| `redis` | `module` | always installed, holds the cache | - |

The security team of Drupal covers release 8.x-1.7 of the module. The module `keycloak` needs a later alpha release that the team does not cover, so the role does not use it.

## Features

- **Platform sign-in:** the sign-in page shows the Keycloak button alone. A first sign-in creates the account.
- **Login methods:** `services.drupal.login.method` declares `sso`, `native` and `registration` (see [login.md](../../docs/contributing/design/iam/login.md)). `sso` enables the client of `openid_connect`. `native` decides whether the local form and the password reset stay on the sign-in page beside the button. `registration` sets whether visitors may register.
- **Groups become roles:** the module [infinito_sso](./files/drupal/infinito_sso/infinito_sso.info.yml) gives the group `editor` the Drupal role `content_editor` and the group `administrator` the Drupal role `administrator`. Every sign-in sets both roles again, so a lost group takes its role away at the next sign-in. A session that is already open keeps its role until then. To stop a person at once, set the status of the account to blocked on its form. A person without a group signs in without a role, and the administration stays closed.
- **One way in:** an account from Keycloak signs in through Keycloak alone. Drupal refuses its local password and its one-time link with status 403, so nobody gets past the groups.
- **Locked roles:** these two roles are read-only on the account form of a person from Keycloak, and a save through any other way keeps them. Roles that no group gives stay in the hands of the Drupal administrators.
- **Local administrator:** user 1 is the platform administrator, whatever its name is. Keycloak opens the same account, but only for the person who has both the user name and the group `administrator`. Each deploy sets its name, mail address and password again. When another person becomes the platform administrator, delete that person's own account in Drupal first, its pages can stay. The next deploy then renames user 1 and cuts its link to the person before.
- **Break-glass access:** while Keycloak is away, `/user/login?showcore` shows the local form for user 1.
- **Logout:** a logout in Drupal goes on to the logout address of Keycloak, so the session there ends too.
- **Ready site:** an empty database gets the site of [recipe.yml](./files/drupal/recipe/recipe.yml): the standard profile, basic pages, the theme Olivero, a home page and a link to it in the main menu. Later deploys leave content and layout alone. Keep at least one link in that menu: without one, the menu button of Olivero does nothing on a phone. The site name comes from `services.design.title`.
- **Editors:** the role `content_editor` writes and publishes every page, takes it offline, chooses its address and deletes its own pages. Menus stay with the administrators, because Drupal has one permission for all of them.
- **Languages:** a new site speaks English. For another language, an administrator switches on the modules Language and Interface Translation and adds it under Configuration.
- **Updates with a way back:** a failed database update brings the old database and the old site back (see [Updates](#updates)).
- **Data in two volumes:** `files` holds the public files and `private` the private ones. Both are in the backup, and so is the database.
- **Content security policy:** scripts run only from the own origin. [csp.yml](./meta/csp.yml) allows the one inline script of Drupal's navigation toolbar by its hash. It is a copy from `core/modules/navigation/layouts/navigation.html.twig`. The publish test ends red when a new release of Drupal changes that script.
- **Mail:** Drupal sends through the mail service of the platform. Without that service it sends nothing.

## Updates

The pins stand in [composer.json](./files/drupal/composer.json) and [composer.lock.json](./files/drupal/composer.lock.json). The second one is the `composer.lock` of Composer. It has another name here, because this repository ignores every file that ends in `.lock`. To change a pin:

1. Copy both files into an empty directory, the second one as `composer.lock`.
2. Change the version in `composer.json` and run `composer update --no-install --with-all-dependencies`.
3. Take the names and mail addresses of the authors out: `jq --indent 4 'del(.packages[].authors)' composer.lock > composer.lock.json`.
4. Copy both files back. For a new version of Drupal, also set `services.drupal.version` in [services.yml](./meta/services.yml). The image build stops when the two differ.

A pull request of the update bot raises only one of these files. Add the others in the same way, the image build stays red until then.

The image tag holds the version and the start of a hash over every file of the image, so the next deploy sees each change.

The deploy then works in this order:

1. It builds the new image while the old site still runs.
2. A single container of the new image asks Drupal whether the database needs updates and whether anything speaks against them. Without any update, the new site simply takes over. When Drupal refuses, for example because the installed version is too old, the deploy names the reason and ends red, and the old site runs on.
3. The deploy stops the site.
4. A second container saves the database and runs the database updates of Drupal.
5. The new site starts.

The question of step 2 comes with every deploy, also when no old site is there, as after a pause or on a new host. So a database that is restored from an older backup gets its updates too. In swarm mode, the question needs the service of the site. A first deploy onto an old database therefore ends red, and the next one runs the updates.

When an update fails, stays open or takes longer than `DRUPAL_UPDATE_SECONDS`, the container brings the saved database back, the deploy starts the unchanged old site again and ends red. Do not start the compose project by hand before the next deploy succeeds: its file already names the new image.

A crash of the host during step 4 leaves the dump `before-update.sql` in `volumes/update` beside the compose file of the role. The site then stays off, and the next deploy ends red before it touches the site. Bring the old database back in the directory of the compose project:

```bash
compose run --rm --user www-data --env DRUPAL_REDIS={} \
  --volume ./volumes/update:/update drupal infinito-drupal restore /update
```

In swarm mode, start the container as [swarm.yml](./tasks/update/swarm.yml) does, with `restore /update` as its command. Then deploy again. Delete the dump instead when the database is already as you want it.

In swarm mode, the container of step 4 does not see the uploaded files, because Docker would create their volumes on a node that lacks them. A module whose update changes uploaded files needs a deploy in compose mode or an update by hand.

An older release cannot work with a newer database. Restore the backup of the database from before the update, then deploy the older release.

## Developer Notes

- `openid_connect` stores the link between a person of Keycloak and an account in the table `openid_connect_authmap`. To unlink a person, delete the account in Drupal. The link goes with it, and the next sign-in creates a new account. Never delete the row alone: the old account stays active with its roles and is a local account from then on. "Cancel account" with one of the choices that disable the account deletes the row too, so do not activate such an account again.
- [settings.php](./files/php/settings.php) reads its values from the environment and stops the site when one is missing. Values in `DRUPAL_CONFIG` override the stored configuration, so the forms in Drupal show them but cannot change them.
- The cache prefix holds a hash of code and configuration, so an old and a new site never share cached pages. Each deploy clears the cache once, and cached pages leave Redis after seven days.
- The container that updates the database runs without Redis and keeps its cache in memory. Drupal would otherwise take the database, and the next update would read a cache that the site itself never clears.
- A refused local sign-in empties the session before the logout. The logout alone leaves the account in the session data, and drawing the 403 page stores it again.
- The image build keeps the folder `web/` of the base image and deletes only `web/core` and `vendor` before Composer runs. An earlier build deleted the whole folder in a layer of its own. On a server whose Docker uses fuse-overlayfs, Composer still saw the deleted files and did not write them again, so the finished image had no `web/index.php`. The build now stops when that file or `web/.htaccess` is missing.
- The PHP unit tests run in processes of their own, because a test of Shopware declares the same Symfony classes.

## End-to-end tests

The Playwright specs of [playwright.spec.js](./tests/e2e/playwright/playwright.spec.js) cover:

- an editor signing in through Keycloak, publishing a page that a visitor reads and taking it offline, and the same with the local administrator, both without a request to a foreign host and without a violation of the content security policy ([test-publish.js](./tests/e2e/playwright/test-publish.js));
- a guest and `biber` without a group getting status 403 for the administration and the page editor, and `biber` in each group getting exactly what the group gives until it leaves the group ([test-rbac-groups.js](./tests/e2e/playwright/test-rbac-groups.js));
- the sign-in page with and without Keycloak, the break-glass access, the refused local password of a person from Keycloak, the closed registration and the missing installer ([test-login-methods.js](./tests/e2e/playwright/test-login-methods.js));
- the menu on a phone, which leads a guest to the sign-in page ([test-phone-menu.js](./tests/e2e/playwright/test-phone-menu.js));
- the locked roles on the account form and in a direct save ([test-profile-lock.js](./tests/e2e/playwright/test-profile-lock.js));
- the logout in Drupal ending the session at Keycloak ([test-sso-logout.js](./tests/e2e/playwright/test-sso-logout.js));
- a broken-off sign-in that names Keycloak and opens no session ([infinito_sso.spec.js](./tests/e2e/playwright/addons/infinito_sso.spec.js));
- the live connection to the cache ([redis.spec.js](./tests/e2e/playwright/addons/redis.spec.js));
- the client of `openid_connect` leading to the configured realm and back ([openid_connect.spec.js](./tests/e2e/playwright/addons/openid_connect.spec.js));
- the shared personas for guest, `biber` and administrator.

Tests of the platform sign-in are gated on `sso`, so a deploy without it reports them as skipped.

Without `sso` the role sets `PERSONA_ADMINISTRATOR_BLOCKED`. The shared persona looks for a local form at `/login`, `/admin` and `/accounts/login`, and Drupal serves it at `/user/login`. The local administrator is covered there by [test-login-methods.js](./tests/e2e/playwright/test-login-methods.js) and [test-publish.js](./tests/e2e/playwright/test-publish.js).

## Further Resources

- [Drupal Official Website](https://www.drupal.org/)
- [Drupal Documentation](https://www.drupal.org/documentation)
- [Security advisories of Drupal core](https://www.drupal.org/security)
- [Module openid_connect](https://www.drupal.org/project/openid_connect)
