# Consent Popup

## Description

Injects the consent popup and the cookie settings of [web-svc-legal](../web-svc-legal/README.md) into every site of the instance and logs each consent event pseudonymously.

## Overview

[sys-front-inj-all](../sys-front-inj-all/README.md) adds this feature to every vhost while `web-svc-legal` is deployed. `services.legal.popup` of that role switches only the popup; the legal links, the notice on AI systems and the cookie settings stay.
The script is served from the CDN; its per-site settings travel in the `data-config` attribute of the script tag, so no inline script needs a hash. A deploy of single sites leaves the settings of the others as they are, so the script has to work with settings that lack a newer key; a decline there removes what these settings name. Settings without the key `consent` ask about statistics alone and keep the comfort settings, until the next deploy of that site.

## Features

- **First visit:** the popup links the cookie list, the imprint and the privacy section of the site and asks about the categories `statistics` and `preferences` (comfort settings), each as soon as some deployed role declares an entry of it. The entries of Matomo count only while consent changes the level it measures at. The question names a measurement on every site of the instance, also on one Matomo does not measure, because the answer holds for all of them. Two buttons of the same size decline or allow all, and a part to unfold explains each category and picks one by one, with nothing picked in advance. The purpose of each category and the measurement stay in sight beside the buttons, because consent has to be informed. Without such an entry it only informs.
- A visitor whose stored answer leaves one category open is asked about that one alone, and the earlier answer stays.
- Until the visitor allows comfort settings, every page deletes the cookies and the keys of the browser storage that the roles of the site declare in the category `preferences`: when the script runs, at a decline and when the visitor leaves the page, because an application can write its store back in between. That holds in a frame and without the popup too. A key that an entry of the category `essential` of the site covers as well stays ([lookup legal_consent](../../plugins/lookup/legal_consent.py)).
- One choice holds for every site under the base domain (`infinito_consent` cookie, declared as essential in `web-svc-legal/meta/legal.yml`). A site under another domain has a cookie of its own, which the cookie page cannot write; there the link to the cookie settings opens the popup with both categories instead, also while `services.legal.popup` is off. The bar of [web-svc-menu](../web-svc-menu/README.md) carries that link, and the native entry below adds it on such a site; a site with neither has no way to change the choice.
- The cookie settings on the cookie page show both categories and change or withdraw the choice; declining statistics deletes the cookies and the keys of the browser storage that the roles declare in the category `statistics`, leaves every other category alone and reloads the page so the tracker stops at once.
- For a role whose `meta/legal.yml` declares `native_entry.route: selector`, the same script appends the imprint and the privacy section of the site to the element the selector names, also when the application draws that element later or draws it anew; where the selector matches nothing, the page stays unchanged.
- For a role that declares `native_entry.route: redirect`, [templates/redirect.conf.j2](templates/redirect.conf.j2) answers every address of `native_entry.paths` with a redirect to the generated page, the privacy address to the section of the site. [sys-front-inj-all](../sys-front-inj-all/README.md) renders it into every vhost while `web-svc-legal` is deployed.
- On the sites of a role whose `meta/legal.yml` declares `ai.interaction: true`, the same script shows a notice at the top of the page that a person talks to an AI system there, with a link to the AI notice, before the first interaction. It stays away while every service of `ai.service` is off, unless the inventory lists a recipient of the role by hand or the way `ai.direct` names is on. Dismissing it sets the mark `ai=1` in the consent cookie, so it shows once per browser across the base domain. The cookie carries the popup's own mark `seen=1` as well; neither mark is a consent category or reaches the consent log.
- **Place on the page:** the popup is a bar fixed to the lower edge over the whole width. While it stands there, the root element carries its height as `--consent-height`, the bar of [web-svc-menu](../web-svc-menu/README.md) moves up by it, and the page can be scrolled above it.
- **Keyboard and screen reader:** the popup is a labelled dialog, takes the focus itself, unless the visitor types in a field already, and works by keyboard and screen reader. It stays hidden inside the dashboard frame, where the dashboard page itself asks.

## Consent log

Every choice sends `GET /.infinito/legal/consent?id=<random id>&choice=<summary>`; a reload the choice needs waits for the answer, two seconds at most.
The location answers 204 and replaces the access log of the vhost with the `legal_consent` format: time, site, the random id kept in the consent cookie and the choice; no IP address and no user agent.
The lines carry `"log":"legal-consent"` in the log stream of the proxy.
