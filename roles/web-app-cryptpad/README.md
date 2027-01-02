# CryptPad

## Description

[CryptPad](https://cryptpad.org/) is an office suite for the browser in which several people write the same document at the same time. It encrypts every document before it leaves the browser. The server stores and forwards words it cannot read.

## Overview

This role runs CryptPad from its official image. It adds the project's own sign-in plugin and the office editors while the image is built, so nobody's browser asks a foreign host for them.

CryptPad needs two addresses. People open the main address. Their browser loads the editors from the sandbox address, which cannot reach the keys that open the documents. The sign-in gate of the platform stands before both, and only the groups `user` and `administrator` of this role get in. Without the platform sign-in there is no gate: everybody who reaches the address can write as a guest.

## Features

- **Writing together:** Texts, spreadsheets, slides, boards, forms and code open for several people at once.
- **Encrypted in the browser:** The key of a document is the part of its link behind the `#`. A browser never sends that part to a server.
- **Platform sign-in:** People sign in with their platform account. At the first visit they choose one more password, the CryptPad password (see below).
- **Legal pages:** The start page and the entry About CryptPad in the user menu lead to the imprint and the privacy notice of the platform. The consent question of the platform does not appear here, because CryptPad stores only what it needs to run.
- **Sharing by link:** The menu "Share" makes the link that opens a document for somebody else. That person needs an account of the platform and one of the two groups.
- **No foreign code in the page:** CryptPad sends its own security headers, and the platform adds no style, no statistics, no bar and no shared script. Only CryptPad's settings file carries lines of this role, for the login, the sign-out, the legal pages and uploaded files. The page `/checkup/` of your installation shows whether the headers are still right. Its two hints about a missing contact address and support form are normal.

## What the server can see

The words, the names of documents and uploaded files are encrypted. The server still knows:

- the name of each account and the platform account it belongs to,
- which documents an account keeps, and when somebody opens or changes one,
- how large each document is.

## The CryptPad password

At the first visit CryptPad asks for a second password with at least 8 characters. It protects the keys of all documents of the account, and the server never sees it. It is not the platform password. CryptPad asks for it again after each new sign-in at the platform.

**Nobody can restore a lost CryptPad password.** The documents of that account stay encrypted for ever. An administrator cannot reset the password, cannot read the documents and cannot hand them to somebody else. A new platform password does not help either.

Write the password down in a safe place, for example in a password manager. Share important documents with a second person or with a team, because everybody who has the link or belongs to the team keeps access.

## Sharing and signing out

- Always take the link from the menu "Share". When you are logged in to CryptPad, the address in the browser's address bar opens the document only for you. When you are a guest, it is the full link and gives access.
- Whoever opens a shared link without a CryptPad login appears as "Guest". The own name appears after "Log in".
- "Log out" in CryptPad also leads to the sign-out of the platform. Confirm it on the page that follows. Until then the platform stays open in this browser.

## Administration

The administration page `/admin/` opens for the group `administrator` only. CryptPad knows its administrators by a public key that is made in the browser, so the group alone does not give the right to change settings. To give somebody that right:

1. The person opens the settings of their own account in CryptPad and copies the "Public Signing Key".
2. The local administrator adds the key on the administration page under "Administrators".

Somebody who leaves the group no longer reaches the page, but the right itself stays with the key. The local administrator must remove the key on the same page at once: until then it still authorizes administration commands.

### The local administrator

The deployment keeps one local administrator for this step. It signs in at `/login/#standard-login` with the name and the password of the platform administrator. This is a different account from the one the same person gets through the platform sign-in, although both have the same name.

- The gate also stands before this login. When Keycloak itself is down, deploy the role with `services.sso.enabled: false`, and the local administrator gets in without it.
- Change the password on the platform and never inside CryptPad. The next deployment moves the login and signs out the old browsers.
- A second factor stays when the password stays. Switch it off before you change the password, or the deployment stops with a message.
- When the account was deleted or its password was changed inside CryptPad, give the secret `administrator_seed` of the role a new value and deploy again. The administrator then has a new, empty account.

Two settings belong to the deployment, which sets them back each time: local accounts cannot be registered, and the CryptPad password is compulsory.

## Limits

- An account may store 50 MB, which is CryptPad's own value. An administrator raises it for an account on the administration page.
- One upload may be 20 MB large. The value is `services.cryptpad.upload.max_size`.
- Nothing is removed by itself, although CryptPad tells guests and people who delete their account that their documents expire after 90 days. See [TODO.md](./TODO.md).
- CryptPad has one fixed main address. A host that serves the open web and Tor offers it on Tor only.
- The name of a new account is copied from the platform once. A later change there does not reach CryptPad.

## Developer notes

These points look odd in the code and have a reason.

- **First start:** On empty data CryptPad makes a secret while it starts and sends it to processes that may not listen yet. Then it waits for ever. `files/javascript/first_start.js` writes the secret before the start, together with the closed registration.
- **Settings:** CryptPad catches an error in its settings file and starts with its example settings. So `files/javascript/config.js` ends the process itself when a value is missing.
- **Folder rights:** Swarm drops the mode of a tmpfs and takes the one of the folder in the image. The Dockerfile opens `customize` for this reason.
- **Links and the gate:** The key of a document stands behind the `#`, and a sign-in form loses that part. `files/javascript/keep_link.js` keeps the link in the browser tab. nginx takes the first `error_page` of a code, so the one in `templates/proxy.conf.j2` wins over the redirect of the gate.
- **Uploaded files:** CryptPad asks for them from its sandbox address, without the cookie of the gate. `templates/application_config.js.j2` sends the cookie along, and the proxy allows that for the sandbox address only. The proxy sets both headers with `auth_request_set`, because the question to the gate runs a plain `set` once more.
- **Login before writing:** A link with `#/3/` opens a document only for its logged-in writer. Links with `#/1/` and `#/2/` are shared ones and open without a login. CryptPad takes the link out of the address bar before it calls `beforeLogin`, so the settings file reads it earlier.
- **Sign-out:** CryptPad calls `customizeLogout` in every open tab and also when its own session has ended. Only the person's own sign-out leads to the sign-out of the platform.
- **Tests:** CryptPad opens its connection in a shared worker. Playwright sees no traffic there and does not ignore certificate errors there, so the specs set a browser argument and CryptPad's own switch `CryptPad_noWorkers`.

## Source code and licences

CryptPad, its sign-in plugin and the office editors are free software under the AGPL-3.0. The page names this role as its source, and the role names every part and every change:

- CryptPad comes from the image and version in [meta/services.yml](./meta/services.yml). Its source code is in [cryptpad/cryptpad](https://github.com/cryptpad/cryptpad) under the tag with the same version. The [Dockerfile](./files/Dockerfile) changes one text on the page for the CryptPad password.
- The settings file [application_config.js.j2](./templates/application_config.js.j2) follows the one of CryptPad and stays under the AGPL-3.0-or-later.
- The plugin comes from [cryptpad/sso](https://github.com/cryptpad/sso) at the commit in [meta/services.yml](./meta/services.yml).
- The installer of CryptPad fetches the editors and accepts their licence with `--accept-license`. Their source code is in [cryptpad/onlyoffice-editor](https://github.com/cryptpad/onlyoffice-editor) and [cryptpad/onlyoffice-x2t-wasm](https://github.com/cryptpad/onlyoffice-x2t-wasm).
- The archive of the editors holds the fonts Arial and Calibri, which nobody may hand on. The Dockerfile puts the free fonts Arimo and Carlito in their place. Letters have the same width, so pages break at the same place.

## Further resources

- [CryptPad user guide](https://docs.cryptpad.org/en/user_guide/index.html)
- [CryptPad administrator guide](https://docs.cryptpad.org/en/admin_guide/index.html)
