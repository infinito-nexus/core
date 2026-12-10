# WordPress

## Description

[WordPress](https://en.wordpress.org/) is a versatile and widely used [content management system (CMS)](https://en.wikipedia.org/wiki/Content_management_system) that powers millions of websites, from blogs and portfolios to e-commerce and corporate sites. This deployment provides a containerized WordPress instance optimized for multisite operation, advanced media management, and extensive plugin support, allowing you to fully leverage the rich features of the WordPress software.

## Overview

WordPress offers an extensive array of features that make it a robust platform for building and managing digital content:

- **User-Friendly Interface:**
  Enjoy a modern, intuitive dashboard for effortless content creation, editing, and management.

- **Customizable Themes and Plugins:**
  Extend your site's functionality with thousands of themes and plugins, enabling you to tailor your website's look, feel, and capabilities to your exact needs.

- **Multisite Management:**
  Easily create and maintain multiple sites with a single WordPress installation, ideal for networks of blogs, corporate intranets, or educational institutions.

- **Responsive Design:**
  Ensure that your website looks great on all devices with mobile-friendly themes and layouts.

- **Advanced SEO Tools:**
  Optimize your site's visibility in search engines using built-in support for SEO best practices and a rich ecosystem of SEO plugins.

- **Robust Media Management:**
  Manage your images, videos, and other media with an integrated media library, including options for enhanced upload limits and dynamic content delivery.

- **Extensive Community and Ecosystem:**
  Benefit from a massive community with frequent updates, security patches, and a wide range of third-party tools that continuously enhance the platform.

This automated Docker Compose deployment streamlines the process by building a custom WordPress image (which includes tools like msmtp for email delivery) and configuring the necessary PHP settings, ensuring that your WordPress site is secure, scalable, and always up to date.

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.
- **Core follows the image pin:** the data volume holds WordPress core, which the image never replaces once it is there. [core_sync.yml](tasks/utils/core_sync.yml) therefore copies the core of the pinned image (`version` in [meta/services.yml](meta/services.yml)) over an older core in the volume, leaving `wp-content` and `.htaccess` alone and never going back to an older version. It runs before the health gate of [07_manager_ops.yml](tasks/07_manager_ops.yml), so a copy that stopped halfway and left the container unhealthy is repaired by the next deploy. [02_install.yml](tasks/02_install.yml) sets `WP_AUTO_UPDATE_CORE` to `false`, so WordPress no longer updates its core in the background (operator decision, 2026-12-09). After the Multisite conversion, [07_manager_ops.yml](tasks/07_manager_ops.yml) runs `wp core update-db`, with `--network` under Multisite, so the database schema matches the core before anything signs in. A background update to 7.2 under the 7.1.5 pin had left every wp-admin page on "Database Update Required".
- **WordPress options from the configuration:** `WORDPRESS_OPTIONS` in [main.yml](vars/main.yml) is one map: `admin_email` is the platform administrator's email, `blogname` is the design title while the `design` service is on, and the `config.options` of the `freedomtranslate-wp` addon join while that addon is on; `services.wordpress.options` from [services.yml](meta/services.yml) and the inventory overlay them, so an inventory entry wins. Every entry is written with `wp option update` whenever WordPress stores a different value, and a write that changes the stored value flushes the rewrite rules. Every deploy therefore sets `admin_email`, and `blogname` while the design is on, back to the configured value: a change made in wp-admin is reverted. An inventory sets any option through `applications.web-app-wordpress.services.wordpress.options.<name>`: the key carries `# nocheck: inventory-open-subtree`, so the inventory validator accepts names [services.yml](meta/services.yml) does not declare. Options the role computes or WordPress manages (`WORDPRESS_OPTIONS_OWNED_ELSEWHERE` in [main.yml](vars/main.yml)) and keys that name a secret are refused. `permalink_structure` is pinned to `/blog/%year%/%monthnum%/%day%/%postname%/`, the structure the blog published its post URLs under.

## Purpose

The goal of this deployment is to provide a production-ready, scalable WordPress instance with multisite capabilities and enhanced performance. By automating the custom image build and configuration processes via Docker Compose and Ansible, it minimizes manual intervention, reduces errors, and allows you to concentrate on building great content.

## Multisite

WordPress Multisite is opt-in. Set `services.wordpress.multisite.enabled: true` in the inventory to convert the deployed instance into a sub-domain Multisite network. Every entry in `domains.canonical` becomes a site in the network; the first entry is the network primary, subsequent entries are child sites.

RBAC under Multisite uses the hierarchical Keycloak group path:

- Per-site role: `/roles/web-app-wordpress/<canonical-domain>/<role>`
- Network-wide super-admin: `/roles/web-app-wordpress/network-administrator`

Operator-facing instructions for assigning these groups live in [Administration RBAC](../../docs/administration/configuration/rbac.md). The design contract is in [RBAC design](../../docs/contributing/design/iam/rbac.md).

## Addons

Every plugin and mu-plugin is declared in `meta/addons/` under
the unified addon contract. The OIDC and WP-Discourse runtime config lives in each addon's `config:` block. Both install paths read those declarations: a `required` addon that fails to install stops the deploy, an optional one warns and is skipped.

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| `daggerhart-openid-connect-generic` | `plugin` | enabled with the `sso` service | `sso` → `web-app-keycloak` |
| `wp-discourse` | `plugin` | enabled with the `discourse` service | `discourse` → `web-app-discourse` |
| `activitypub` | `plugin` | enabled in variant 0 (Fediverse federation); off in later variants | none |
| `infinito-oidc-rbac-mapper` | `mu_plugin` | `required` (always installed, vendored) | `sso` → `web-app-keycloak` |
| `infinito-http-ca-trust` | `mu_plugin` | `required` (always installed, vendored) | none |
| `s3-uploads` | `plugin` | enabled with the `seaweedfs` service | none |
| `infinito-s3-uploads` | `mu_plugin` | enabled with the `seaweedfs` service | none |

The OIDC plugin finds an account only by the Keycloak user id it stored for it (the `sub` claim, user meta `openid-connect-generic-subject-identity`). `link_existing_users` is off: plugin 3.11.4 lets a verified email match replace the identity an account is already bound to, so a new Keycloak user holding a reused address could take over that account. A sign-in without a bound account creates a new one. An email that already belongs to an account fails that sign-in closed; a user name that is already taken does not, the plugin creates the account under the next free name (`<name>2`). Every deploy binds the install administrator to the id of the Keycloak user with the same name, removes that id from every other account under each site-prefixed key that holds it, and fails when any other account, under any site prefix, still holds it; the deploy log names each account and key it unbound. Before the bind writes anything, the deploy fails when the administrator already carries a different id under any subject-identity key and names each such key, not its value; an operator checks which Keycloak user that value belongs to, clears the key with `wp user meta delete <administrator> <key>` and deploys again. The bind reads the id from the local Keycloak, so a deploy with this addon fails before it writes the plugin settings when `OIDC_OVERRIDE` points WordPress at another issuer. A WordPress user that existed before and was never bound can no longer link itself; an administrator binds it in two steps. First, find every other account that holds the Keycloak user id under the global or a site-prefixed subject-identity key (`wp user list --blog_id=0 --meta_key=openid-connect-generic-subject-identity --meta_compare_key=LIKE --meta_value=<id> --fields=ID,user_login`), list that account's keys ending in `openid-connect-generic-subject-identity` (`wp user meta list <account> --fields=meta_key`), and remove the id under each of those keys that holds it (`wp user meta delete <account> <key> <id>`). Then set `openid-connect-generic-subject-identity` on the user to the Keycloak user id.

The OIDC login + RBAC paths are covered by `test-admin-oidc-login.js` /
`test-rbac-roles.js`, the Discourse round-trip by `test-discourse-roundtrip.js`.

## Playwright service dependencies

The Playwright suite in [files/playwright/playwright.spec.js](files/playwright/playwright.spec.js) gates its scenarios on the following shared services. Scenarios that depend on a service report as `skipped` when the corresponding `<SERVICE>_SERVICE_ENABLED=false` in the staged `.env`:

- `oidc`: baseline admin OIDC round-trip plus the three RBAC scenarios (subscriber/editor/administrator).
- `ldap`: the three RBAC scenarios additionally depend on LDAP group sync; disabling LDAP skips them alongside OIDC.
- `discourse`: the WP->Discourse post round-trip scenario. Disabling Discourse skips it; front-page reachability and CSP baselines stay active.
- `seaweedfs`: the media-library upload scenario in `test-seaweedfs.js`, which lists the role's bucket over the S3 API before and after the upload.

The front-page CSP + canonical-domain baseline is ungated and always runs.

## Further Resources

- [WordPress Official Website](https://wordpress.org/)
- [WordPress Multisite Documentation](https://wordpress.org/support/article/create-a-network/)
- [WordPress Plugin Repository](https://wordpress.org/plugins/)
- [WP Discourse Plugin](https://wordpress.org/plugins/wp-discourse/)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/FZWdjPsZkLfEqUEe3bQ6zj)

## Persona contract opt-outs

WordPress's canonical surface is the public blog front page. The OIDC round-trip fires on `/wp-login.php`, which the `daggerhart-openid-connect-generic` addon auto-redirects to Keycloak (`login_type: auto`, see [`meta/addons/daggerhart-openid-connect-generic.yml`](./meta/addons/daggerhart-openid-connect-generic.yml)); the shared personas enter at the site root and never visit that path.
[`templates/playwright.env.j2`](./templates/playwright.env.j2) therefore declares `PERSONA_BIBER_BLOCKED=true` and `PERSONA_ADMINISTRATOR_BLOCKED=true`. The journeys themselves are not dropped: `test-admin-oidc-login.js` drives the admin login, logout and landing assertion, and `test-rbac-roles.js` drives the Keycloak-group-to-WordPress-role mapping over the same entry point.
