# Etherpad

## Description

[Etherpad](https://etherpad.org/) is a web editor for shared text pages, called pads. Everybody who opens the same pad types at the same time and sees the others write, each in an own color.

## Overview

This role deploys the official Etherpad image without changes on Docker Compose or Swarm. The pads are stored in PostgreSQL. The oauth2-proxy gate of `web-app-keycloak` signs people in, and a small plugin of this role hands the identity to Etherpad.

## Features

- **Writing together:** Several people edit one pad at the same time, with chat, history, import and export.
- **Single sign-on:** Keycloak signs people in, and their name from Keycloak appears in the pad.
- **Two groups:** `user` opens and creates pads. `administrator` also opens the administration page.
- **Guests by link:** One setting lets people without an account write in an existing pad. It is off by default.
- **No calls to other hosts:** Etherpad's update check and plugin catalogue are off. The plugin is part of the role and is never downloaded.
- **Corporate design:** The start page and the pad toolbar take the platform colors in light and dark mode.

## Guests

Set `services.etherpad.guests.enabled` to `true` to let guests in. A guest who knows the link of a pad reads and writes it without an account. A guest never creates a pad and never sees the start page or the administration page. The gate opens only the addresses in `services.etherpad.guests.paths`, which the pad page needs.

Know this before you switch guests on:

- **The link is the key:** Whoever has the link has the pad, with its history and the names of its authors. The link can also stand in the logs of the front proxy and in Matomo. Choose pad names that nobody can guess.
- **Free names:** A guest types any name. The names of signed-in people come from Keycloak.
- **Members count as guests until they sign in:** A member who opens a pad link without a session writes as a guest. Open the start page first to sign in.

## Single sign-on

Etherpad has no sign-in of its own that reads the headers of the gate. The plugin [`ep_infinito_sso`](./files/javascript/ep_infinito_sso/index.js) reads them.

- **Trust:** The front proxy sends the `sso_proxy_secret` credential as `X-Infinito-Sso-Proxy` with every request. The plugin ignores every identity header that comes without this secret, so a client that reaches the container port cannot sign in as somebody else.
- **Changes in Keycloak:** The plugin compares the session with the headers at every request. A person who lost the `administrator` group loses the administration page as soon as the gate sends the new groups. An open pad reports back every five minutes. The plugin closes a connection whose session made no allowed request for ten minutes, and checks the person again when the page connects anew.
- **One author for each person:** The name in a pad comes from Keycloak and its field is locked. The same person is the same author in every browser. Somebody without a name in Keycloak appears with the user name.
- **No import of `.etherpad` files:** Such a file names its own authors, so it could put a text under the name of somebody else. The plugin refuses it for everybody. Text, HTML and `.docx` files still work, and so does every export.
- **Locked actions:** The settings file and the plugin directory are mounted read-only. The plugin also drops the requests of the administration page that install or remove plugins or save settings. Change these things in the inventory.

## Local administrator

The role keeps one local administrator, with the name and the password of the platform administrator.

- **With single sign-on on Compose:** The public address never accepts this password. If Keycloak fails, sign in with HTTP Basic authentication at the port `services.etherpad.ports.local.http`, which listens only on the host itself.
- **With single sign-on on Swarm:** The service publishes no port. The password works only from inside the container, at `http://127.0.0.1:9001`.
- **Without single sign-on:** The browser asks for this name and password at the public address, and it is the only account.
- **Digits only:** Etherpad reads a password that looks like a number as a number. A leading zero or a very long one then stops working, so use a password with letters.

The script [`test.sh`](./tests/e2e/cli/test.sh) signs in with this password from inside the container.

## Stored data

- **Pads:** PostgreSQL keeps every pad with its full history, its chat and the names of its authors. Etherpad never deletes a pad on its own.
- **Sessions:** The session of a member stays in the database for ten days. The session of a guest ends ten minutes after the last sign of the open pad. A browser that was a guest first keeps the ten minutes after the sign-in. The browser of a guest keeps the cookie `token` for 60 days, so the guest stays the same author.
- **Logs:** Etherpad writes the user name to the container log at every sign-in and at every visit to a pad, without the address of the client.
- **Erasure:** The administration page can remove the name of an author from all pads and chats. The text stays.

## Persona contract opt-outs

The persona flags are declared in [`playwright.env.j2`](./templates/playwright.env.j2).

- **`biber`:** No inventory puts `biber` into a group of this role, so the gate refuses `biber`. [`test-rbac.js`](./tests/e2e/playwright/test-rbac.js) asserts the refusal, then adds `biber` to the `user` group and asserts the access.
- **`administrator`:** Blocked only without single sign-on, because Etherpad then asks for HTTP Basic authentication and shows no form. [`test-local-administrator.js`](./tests/e2e/playwright/test-local-administrator.js) covers that sign-in.
- **`guest`:** Blocked only without single sign-on, because a browser without a password then shows its own error page. [`test-baseline.js`](./tests/e2e/playwright/test-baseline.js) asserts the refusal.

## Further Resources

- [Etherpad Official Website](https://etherpad.org/)
- [Etherpad Documentation](https://docs.etherpad.org/)
- [Etherpad on GitHub](https://github.com/ether/etherpad)
