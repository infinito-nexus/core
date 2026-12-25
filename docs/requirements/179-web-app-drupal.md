# 179 - web-app-drupal: Drupal With the Platform Sign-In

## User Story

As an operator who runs sites for a larger organisation or a public office, I want Drupal as an application of the platform, so that my editors keep the system they know and will not leave for WordPress or Joomla. They need it to publish public pages, and they need to sign in with the account they already have. Visitors read the pages without an account.

## Status

This is a proposal. No decision below is confirmed by the maintainers of this repository. Each one is the choice of the agent who wrote this file, and each one may be changed.

## Context

| Fact | Checked at |
|---|---|
| Drupal 11.5.1 is the newest release of the 11 line, of 2026-12-16. Drupal 12.0.1 came out on the same day. | [Release feed](https://updates.drupal.org/release-history/drupal/current) |
| 11.5.1 closes the core advisory SA-CORE-2026-020. The Drupal project reports attacks on sites that lack the fix. | [Core advisories](https://www.drupal.org/security) |
| Security fixes for 11.5 end on 2027-08-18. Drupal 11 ends in December 2028. | [Release cycle](https://www.drupal.org/about/core/policies/core-release-cycles/schedule) |
| Core and contributed modules are GPL-2.0-or-later. | [Licensing](https://www.drupal.org/about/licensing) |
| The official image `drupal` exists for amd64 and arm64. It holds PHP, Apache and Composer, and no Drush. | [Docker Hub](https://hub.docker.com/_/drupal) |
| `openid_connect` 8.x-1.7 is covered by the security team of Drupal. It runs on Drupal 9.5, 10 and 11, and not on 12. | [Release feed](https://updates.drupal.org/release-history/openid_connect/current) |
| `openid_connect` 3.0 is an alpha release and is not covered. | [Release feed](https://updates.drupal.org/release-history/openid_connect/current) |
| `keycloak` 2.2.2 is covered itself, but it needs `openid_connect` 3.0, which is not. | [Release feed](https://updates.drupal.org/release-history/keycloak/current) |
| `olivero` 2.0.0 is covered by the security team of Drupal. It follows the copy in Drupal core, which core marks as deprecated. | [Release feed](https://updates.drupal.org/release-history/olivero/current) |
| `openid_connect` 1.7 maps no group to a role and does not end the session at the provider. | [Source of the module](https://git.drupalcode.org/project/openid_connect) |

## Decisions

Every row is a proposal.

| # | Topic | Proposal | Proposed by |
|---|---|---|---|
| D1 | Core line | Drupal 11.5, because no sign-in module that the security team covers runs on Drupal 12 yet. | Agent |
| D2 | Sign-in module | `openid_connect` 8.x-1.7 alone. The module `keycloak` is left out, because it pulls in an alpha release without security cover. | Agent |
| D3 | Gap of the module | One small module of the role, `infinito_sso`, turns platform groups into Drupal roles and ends the session at the provider on logout. It has the licence of Drupal, GPL-2.0-or-later. | Agent |
| D4 | Groups | Two groups. `editor` becomes the Drupal role `content_editor`, `administrator` becomes the Drupal role `administrator`. The roles are set again at each sign-in, so a lost group takes the role away. | Agent |
| D5 | Person without a group | Such a person can sign in and gets no role. The administration stays closed. This is the rule of the other publishing applications here. | Agent |
| D6 | Local administrator | One local account exists as the emergency entrance, as the login rules of the project ask. The normal sign-in page offers the platform sign-in only. | Agent |
| D7 | Code | Core, Drush and every module are pinned in `files/drupal/composer.lock.json` and built into the image. The file ends in `.json`, because the repository ignores every `*.lock`. The running container cannot install or change code. | Agent |
| D8 | Data | One volume for public files and one for private files. Both are in the backup. Code and settings are in neither. | Agent |
| D9 | Database and cache | The shared MariaDB and the shared Redis of the platform. | Agent |
| D10 | Mail | The mail transport that is part of Drupal core, with the values of the mail service of the platform. | Agent |
| D11 | Update | Each deploy asks the new image whether the database needs updates, also when no old site runs. Only then it stops the site, saves the database, runs the updates, and brings the saved database back when an update fails. The old release then serves the old database again, and the deploy ends red. | Agent |
| D12 | Variants | Variant 0 runs with every platform service but the documentation. Variant 1 runs without them, with the documentation, its own database and cache, and the local sign-in. The onion network is on in both, because the network tests ask for it. | Agent |
| D13 | Directory sign-in | No LDAP. The platform sign-in covers the same people, and a second module would need its own upkeep. | Agent |
| D14 | First content | A new site gets Drupal's standard recipe, the page type "Basic page", the public theme Olivero and one home page. An editor may write and publish every page, take it offline, choose its address and delete their own pages. Menus stay with the administrators. Later deploys leave the content alone. | Agent |
| D15 | Roles from groups | The account form locks the two roles that groups give, and a save cannot change them. Only a sign-in does. The local administrator is not locked. | Agent |
| D16 | Look | Drupal keeps the look of its own themes. A design in the colours of the platform is work of its own and not part of this requirement. | Agent |
| D17 | One way in | An account from the platform signs in through the platform alone. Drupal refuses its local password and its one-time link, because both would skip the groups. | Agent |

## Acceptance Criteria

### Role

- [ ] The role `web-app-drupal` exists and is built like `web-app-joomla` and `web-app-wordpress`. `make lint` and `make test` report no error that names it.
- [ ] The image is pinned by version in `meta/services.yml`, and the modules are pinned in `files/drupal/composer.lock.json`. `composer install` from that file gives the same versions each time, and `composer audit` reports no open advisory.
- [ ] The image builds for amd64 and arm64.
- [ ] The container starts from the rendered compose file, and its health check turns healthy.

### Sign-in and roles

- [ ] A Playwright spec shows that an editor signs in through the platform and publishes a page, and that a visitor without an account reads it.
- [ ] A Playwright spec shows that a person without a group signs in and gets no access to `/admin`.
- [ ] A Playwright spec shows that a member of the group `administrator` opens `/admin`.
- [ ] A test shows that a person who has lost the group loses the Drupal role at the next sign-in.
- [ ] A Playwright spec shows that Drupal refuses the local password of a person from the platform.
- [ ] A Playwright spec shows that a logout in Drupal ends the session at the provider too.
- [ ] A Playwright spec shows that the local administrator can sign in through the emergency entrance.
- [ ] A Playwright spec shows that nobody can register a local account.

### Operation

- [ ] A second deploy without a change reports no changed task of the role and keeps the published page.
- [ ] A test starts an update that succeeds, and the database has the new schema afterwards.
- [ ] A test starts an update that fails. The database then equals the state before the update, and the old release serves the published page.
- [ ] Both file volumes are named and appear in the backup set.
- [ ] A Playwright spec records every request of the browser on the public page and in the editor, and none goes to a foreign host.
- [ ] A Playwright spec shows that the content security policy is sent and that the browser reports no violation.
- [ ] The dashboard shows a tile for Drupal when the dashboard is part of the deploy.
- [ ] The role deploys in compose mode and in swarm mode.

## Out of Scope

- Drupal 12. It follows once a covered release of `openid_connect` runs on it.
- More than one Drupal site per deployment.
- Themes, distributions and extra modules for a single customer.
- Moving an existing Drupal site into the platform.

## See Also

- Login methods: [064-login-methods-per-application.md](064-login-methods-per-application.md)
- Logout: [066-server-side-logout-everywhere.md](066-server-side-logout-everywhere.md)
- Role skeleton: [099-role-skeleton.md](099-role-skeleton.md)
- Requirement format: [requirements.md](../contributing/requirements.md)
