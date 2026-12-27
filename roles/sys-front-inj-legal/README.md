# Consent Popup

## Description

Injects the consent popup and the cookie settings of [web-svc-legal](../web-svc-legal/README.md) into every site of the instance and logs each consent event pseudonymously.

## Overview

[sys-front-inj-all](../sys-front-inj-all/README.md) adds this feature to every vhost while `web-svc-legal` is deployed. `services.legal.popup` of that role switches only the popup; the legal links, the notice on AI systems and the cookie settings stay.
The script is served from the CDN; its per-site settings travel in the `data-config` attribute of the script tag, so no inline script needs a hash.

## Features

- On the first visit the popup tells which cookies the site sets and links the cookie list. Where statistics run at a different level after consent than before, it asks with two buttons of equal weight; otherwise it only informs.
- One choice holds for every site under the base domain (`infinito_consent` cookie, declared as essential in `web-svc-legal/meta/legal.yml`).
- The cookie settings on the cookie page change or withdraw the choice; a withdrawal deletes the cookies of categories that need consent and reloads the page so the tracker stops at once.
- For a role whose `meta/legal.yml` declares `native_entry.route: selector`, the same script appends the imprint and the privacy section of the site to the element the selector names, also when the application draws that element later or draws it anew; where the selector matches nothing, the page stays unchanged.
- For a role that declares `native_entry.route: redirect`, [templates/redirect.conf.j2](templates/redirect.conf.j2) answers every address of `native_entry.paths` with a redirect to the generated page, the privacy address to the section of the site. [sys-front-inj-all](../sys-front-inj-all/README.md) renders it into every vhost while `web-svc-legal` is deployed.
- On the sites of a role whose `meta/legal.yml` declares `ai.interaction: true` and whose `ai.service`, if it names one, is on, the same script shows a notice at the top of the page that a person talks to an AI system there, with a link to the AI notice, before the first interaction. Dismissing it sets the mark `ai=1` in the consent cookie, so it shows once per browser across the base domain. The cookie carries the popup's own mark `seen=1` as well; neither mark is a consent category or reaches the consent log.
- On a wide screen the popup stands in the lower left corner, in the lower right one on a right-to-left page, so it leaves the middle free, where sign-in forms stand; on a phone it takes the width of the screen.
- The popup is a labelled dialog, focuses its first button and works by keyboard and screen reader. It stays hidden inside the dashboard frame, where the dashboard page itself asks.

## Consent log

Every choice sends `GET /.infinito/legal/consent?id=<random id>&choice=<summary>`; a reload the choice needs waits for the answer, two seconds at most.
The location answers 204 and replaces the access log of the vhost with the `legal_consent` format: time, site, the random id kept in the consent cookie and the choice; no IP address and no user agent.
The lines carry `"log":"legal-consent"` in the log stream of the proxy.
