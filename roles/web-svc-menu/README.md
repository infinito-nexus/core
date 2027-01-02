# Platform Bar

## Description

The platform bar is a slim strip of 40 px across the bottom of every page of an Infinito.Nexus instance. It carries the logo of the instance and the menu of the dashboard: home, the applications, the account, documentation, source code, follow us, contact and the legal links.

## Overview

This role owns the one menu definition of the instance, `services.menu.entries` in [services.yml](./meta/services.yml), and renders it once per network into a menu file in the CDN, next to the bar script and its stylesheet. [web-app-dashboard](../web-app-dashboard/) renders its header and footer from the same definition. [sys-front-inj-menu](../sys-front-inj-menu/) loads the bar into the pages of every application whose `services.menu.enabled` is on. The role runs no container and serves no page; its own address redirects to [web-svc-cdn](../web-svc-cdn/).

## Features

- **One definition:** an entry added to `services.menu.entries` appears in the dashboard and in the bar without a second edit.
- **A service like the others:** every role with a web face declares `menu` in its `meta/services.yml`, on exactly when this role is deployed; a role or an inventory switches it per application with `services.menu.enabled`.
- **Folded start:** `services.menu.folded: true` in a role starts the bar folded into a small tab for that application; every visitor folds and opens it with one click, and the browser keeps the choice in `localStorage` under `infinito-menu-folded`. `services.menu.tab_offset` raises the tab by that many pixels above the lower edge, for an application with a strip of its own controls there. `services.menu.tab_docked: true` puts the tab at the end of the page instead, where it moves with the page and covers nothing, for an application whose lists reach the lower corner.
- **Room of its own:** while the bar is open, the page ends above it, so the last line of a page stays in reach, and so does the message field of Mattermost, Element and Open WebUI; a folded bar gives the room back. An application that sizes elements by the height of the window names them in `services.menu.full_height`, a CSS selector, and they shrink by the height of the bar. An application that fixes its content to the window, as Nextcloud does, does not follow: there the open bar covers the lower edge until the visitor folds it.
- **Legal links:** the legal group carries the pages of [web-svc-legal](../web-svc-legal/): imprint, the section of the site in the privacy notice, cookie settings and, where they apply, the AI notice and the way to report content.
- **Hidden in the dashboard:** inside the dashboard frame the bar stays away, because the dashboard shows the same entries.
- **Narrow screens:** below 640 px the bar shows the legal entry and one menu button that opens the other entries.
- **Design and access:** the bar reads the colours and fonts of the design of the instance, is a labelled navigation landmark, works with the keyboard and closes its popups on Escape.
- **No tracking:** the bar sets no cookie and loads its files from the same origin as the page; the logo comes from `service_provider.platform.logo` and is left out on a network its host does not belong to.

## Developer Notes

An entry of `services.menu.entries` is keyed by its id and holds:

| Key | Meaning |
| --- | --- |
| `order` | Position, ascending. |
| `surfaces` | `bar`, `dashboard` or both; a child inherits the surfaces of its parent. |
| `area` | `header` or `footer` of the dashboard, for an entry the dashboard shows. |
| `label`, `description` | Keys of [menu_i18n.yml](./files/menu_i18n.yml) or of the legal catalog. |
| `icon` | Font Awesome class; the bar draws its own icon for the classes it knows. |
| `url`, `application`, `path` | The target; `application` alone links to that application and leaves the entry out while it is not deployed. |
| `iframe`, `frame` | `iframe: false` opens the entry of the dashboard outside its frame. `frame` names the application that serves `url`: the address follows the network of the page, and the entry opens in the frame only when that page may show it there. |
| `requires` | Applications of which at least one must be deployed. |
| `sign_in` | A surface mapped to whether its page signs the visitor in; the entry stays away from a surface that does not. |
| `children`, `source` | Nested entries, or the computed `applications`, `followus` or `contact` list. |
| `enabled` | `false` switches an entry off. |

An inventory extends the definition with a new id under `applications.web-svc-menu.services.menu.entries`, replaces keys of an existing entry under its id, or switches one off with `enabled: false`. A new label goes into [menu_i18n.yml](./files/menu_i18n.yml); `make i18n-extract` carries it into the catalogs.
