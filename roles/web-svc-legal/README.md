# Legal Notices

## Description

Generates the legal notices of an instance from what the instance deploys: imprint, privacy notice, cookie list with settings, notice on AI systems, licences and, once the inventory supplies them, an accessibility statement and terms of use.

## Overview

Every invokable role declares its personal-data facts in `meta/legal.yml` ([fields and vocabularies](../../docs/contributing/design/role/services/legal.md)).
This role joins the declarations of the deployed roles, including the shared services each site uses, with the facts of the instance in `service_provider` and renders one page per topic into the web root of [web-svc-html](../web-svc-html/README.md), where the design injection styles it.
A part without facts is left out.

## Pages

| Page | Address | Content |
|---|---|---|
| Imprint | `legal/imprint.html` | § 5 DDG, every optional part the inventory sets, contact points under the Digital Services Act (`#dsa`) while a deployed role publishes user content. |
| Privacy notice | `legal/privacy.html` | Article 13 GDPR: controller, officer, statistics levels, one section per site (`#<domain>`, for every address the site answers on), recipients and transfers of the whole instance, rights, supervisory authority. |
| Cookies | `legal/cookies.html` | Cookie settings (`#settings`), one table of the whole instance, one per site. |
| AI notice | `legal/ai.html` | Only while a deployed role lets a person talk to an AI system or generates synthetic content. |
| Licences | `legal/licences.html` | The upstream licence of every deployed role from its `meta/license.yml`, linked to the source `url` of that file. |
| Accessibility, terms | `legal/accessibility.html`, `legal/terms.html` | Only when `service_provider.legal.statements.<page>` is set. |

Every page has the same tabs and a list of its sections once it has more than three. Every page the role writes itself opens with a short plain version before the binding text (blocks `*_short*`, chosen in `utils/legal/pages/`); the statements the operator writes, accessibility and terms, have none. A link to another site opens a new tab and says so.

Each page exists as `<page>.en.html` and `<page>.de.html`; the proxy serves the German one to a browser that prefers German, and `?lang=en` or `?lang=de` switches the language.

## Published values

Consumers read the addresses from `service_provider.legal`; each is the empty string while this role is not deployed or the page has no facts: `imprint`, `privacy`, `cookies`, `ai`, `licences`, `accessibility`, `terms` and `report` (the reporting way of the Digital Services Act).
`service_provider.legal.released` is true only when every text block is checked; a form that needs the privacy notice stays hidden on production while it is false.

A role with `native_entry.route: setting` writes the links of the filter `legal_entry_links` (imprint, the privacy section of its site, cookie list) into its application's options; with `redirect` the proxy answers the addresses of `native_entry.paths` with the filter `legal_redirects`.

## Legal links on every site

The role deploys [web-svc-menu](../web-svc-menu/README.md), but a site loads the platform bar only on a host the inventory puts into the group `web-svc-menu`. An inventory with the group `web-svc-legal` therefore needs that group too, unless every site of the host has a native entry. The deploy fails and names every deployed `web-app-` or `web-svc-` site that shows the legal links neither through the platform bar (`services.menu.enabled`) nor through a native entry (`native_entry.route` other than `none`), as the lookup `legal_unlinked` lists them.

`infinito administration inventory validate` reports the same sites, the keys of `service_provider.legal.providers` the inventory leaves out, and every provider or processor that breaks the rules of [Instance values](#instance-values).
It reads the inventory only, so it does not see a value you give the deploy with `-e`.
A deploy runs it before it touches the server and stops there, unless you give it `--validate false`.
With `--limit`, the legal pages of the other hosts do not count.
A deploy of single applications with `--id` that does not run this role only prints a warning, so you can repair an application before you complete the inventory.

No page mentions a deployed role without a `meta/legal.yml`, such as one from outside the repository; the deploy names each of them.

## End-to-end checks

The shared Playwright runner [test-e2e-playwright](../test-e2e-playwright/README.md) runs `files/legal.spec.js` next to every role spec, fed by `LEGAL_CHECK_JSON`, the lookup `legal_check` of the role while this role is deployed: the native entry of route `selector`, `redirect` or `setting` is visible on the start page and leads to a generated page, failing when a declared selector matches nothing, while a `selector` entry behind the sign-in proxy is checked after the sign-in by the role's own spec; and, only while `TEST_E2E_PLAYWRIGHT_LEGAL_STORAGE_CHECK` is true (off by default), the browser holds no undeclared cookie or storage key and no cookie of a category that needs consent before consent.

## Instance values

Set under `service_provider.legal` in the inventory; an empty value leaves its part out:
`representative`, `register`, `vat_id`, `supervisory_authority`, `professional_rules`, `editorial_responsible`, `dispute_resolution` (`unwilling` or `willing` with `dispute_board`), `dsa_contact` (empty for `service_provider.contact.email`), `officer` (`name`, `email`, `address`), `authority` (`name`, `address`, `url`), `processors` (list of `name`, `purpose`, `country` and, outside the EEA, `safeguard`), `providers` and `statements` (`accessibility`, `terms`).

A role whose AI or upstream provider the operator chooses declares `recipients: instance` on that processing entry of its `meta/legal.yml` instead of fixed recipients. While such a role reaches its models through [svc-ai-litellm](../svc-ai-litellm/README.md), directly or through another role, the privacy notice names the providers that hold a key and serve a model there, with the facts of [files/ai_providers.yml](files/ai_providers.yml). A role that asks for the chat model of the gateway alone (`ai.pinned`) names the provider behind that model only, and the row of the gateway at its site names whom that role and the other AI roles it uses name. Without an active provider it says that nothing is sent to one.

The deploy does not see a provider that an administrator adds inside an application, such as an AI environment in the settings of WordPress while the gateway is off. The operator then names it under `service_provider.legal.processors`.

The inventory lists the recipients by hand under `service_provider.legal.providers.<role>`, as a list of `name`, `country` and, outside the EEA, `safeguard`, with `onward` (`country`, `safeguard`) for a recipient in the EEA that can send the data on to a country outside it, `[]` when the instance runs its own models. A list that names somebody wins over the derived one, also while the gateway is off; an empty list hides no provider the deploy finds by itself. Drop the list of a role whose providers follow the gateway: the deploy names every list it finds beside derived providers. A list it needs, because it does not know every provider behind the role, it names only while the list leaves out one it knows. The deploy fails and names every key that is still needed:

| Key | Needed while |
|---|---|
| the role itself, such as `web-app-presenton` | the role runs without the gateway and keeps its AI |
| `svc-ai-litellm` | the host uses the gateway of another host; the list then holds for every role behind it |
| `svc-ai-freellmapi` | FreeLLMAPI is deployed; its operator picks the providers in its dashboard, so the role does not know them |

## Consent

[sys-front-inj-legal](../sys-front-inj-legal/README.md) injects the consent popup into every site while this role is deployed; `services.legal.popup: false` switches the popup off and leaves the legal links and the cookie settings in place. Nobody then asks the visitor, so comfort settings are deleted on every page until the visitor allows them in the cookie settings, and the cookie page says so. The deploy refuses `false` while Matomo measures at the level `full` before consent. It refuses `full` before and after consent as well, because the answer to the popup would then change nothing.
The visitor's choice holds for every site under the base domain, and each consent event is logged pseudonymously by the proxy.

## Register of checked blocks

[files/register.yml](files/register.yml) records each text block a lawyer checked: its key, the date and the SHA-256 digest of its wording per language.
A page that renders a block whose wording differs from the register carries the line "Draft, not yet checked by a lawyer".
After a check, print the entries to paste into the register with:

```bash
python3 -m cli.contributing.role.legal.register --date 2026-12-20 imprint_title privacy_title
```

## Adding a text block

1. Add the key and its English text to [locale/legal.yml](locale/legal.yml); a vocabulary key also goes into [files/vocabulary.yml](files/vocabulary.yml).
2. Run `make i18n-extract root=roles/web-svc-legal domain=legal` and translate the German entry in `locale/de/LC_MESSAGES/legal.po`; the catalog test fails for a missing or fuzzy German entry.
3. Use the key from `utils/legal/`; the block renders as a draft until the register records it.

## Features

- **Generated from declarations:** every statement traces back to one line of one role.
- **Two languages:** English source, complete German catalog.
- **No conformity claim:** the pages help an operator meet the GDPR, the TDDDG and the EU AI Act; they are no seal.
