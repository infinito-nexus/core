# Legal declaration ⚖️

This page describes `roles/<role>/meta/legal.yml`, the file in which a role declares what its application does with personal data.
[web-svc-legal](../../../../../roles/web-svc-legal/README.md) generates the imprint, the privacy notice, the cookie list, the AI notice and the licence page from these declarations.
A role declares facts, never wording: every value is a key of a vocabulary, and the legal role owns the one text block per key.

For general documentation rules such as links, writing style and RFC 2119 keywords, see [documentation.md](../../../documentation.md).

## Rules 📏

- Every invokable role MUST carry `meta/legal.yml`; [test_legal_declared.py](../../../../../tests/lint/ansible/roles/meta/test_legal_declared.py) fails for a role without it or with an invalid one.
- The file root IS `applications.<app>.legal`, so an inventory and a variant override it like any other meta topic ([layout.md](layout.md)).
- A role that processes no personal data and sets no cookie says so with explicit empty lists; a missing key fails.
- A role declares only its own facts. The facts of the shared services it uses (sign-in, statistics, proxy, mail) come from the declarations of their provider roles.
- Unknown keys fail at every level.

Check one or more roles with:

```bash
python3 -m cli.contributing.role.legal web-app-gitea web-app-nextcloud
```

## Fields 🧾

| Key | Type | Content |
|---|---|---|
| `processing` | list | One entry per processing of personal data; `[]` when there is none. |
| `storage` | list | Every cookie and every key of browser storage the role sets; `[]` when there is none. |
| `external_hosts` | list | Every host outside the instance the browser of a visitor contacts; `[]` when there is none. |
| `ai` | mapping | `interaction` (a person talks to an AI system), `synthetic` (the role generates synthetic content), `models` (`none` exactly when both are false), optional `service` (key of `meta/services.yml` the AI runs through, such as `litellm`, or a list of such keys): while every named service is off, the role counts as one without AI and its processing entries of purpose `ai` drop out, unless the inventory names a recipient of the role by hand or the role takes its direct way. Optional `direct`, only beside `service`: the dotted path below the services of the role to a mapping with `enabled` and `url`, the way the AI takes to a provider while every named service is off, such as `chat.bridge`. Optional `pinned: true`, only beside `service`: the application asks the gateway for its chat model (`LITELLM_CHAT_MODEL`) alone. With `recipients: instance`, the page shows `provider` as soon as a recipient is known and `instance` without one, whatever `models` declares. |
| `publishes_user_content` | bool | Whether the role shows content of its users to other persons; adds the contact points of the Digital Services Act. |
| `native_entry` | mapping | Required exactly for a role with a web face (`meta/server.yml` or `meta/domains.yml`), forbidden otherwise. |

### `processing` entries

| Key | Content |
|---|---|
| `purpose` | Key of `purposes`. |
| `data` | Non-empty list of keys of `data`. |
| `basis` | Key of `bases`. |
| `retention` | Key of `retention`, or `{days: <path>}` while a setting of the role holds the number: the dotted path below its services, such as `matomo.tracking.retention_days`. The page then names the number in force, also when an inventory sets another one. |
| `recipients` | List of `{name, country}` with an ISO 3166-1 alpha-2 country; `safeguard` (key of `safeguards`) is required exactly when the country lies outside the EU and the EEA. Optional `onward`, a mapping of `country` and `safeguard`: the country outside the EU and the EEA the recipient can send the data on to, which the privacy notice says at the site and lists among the transfers. `[]` when the data stays on the instance. `instance` when the operator chooses the AI or upstream provider, see [Recipients of the AI providers](#recipients-of-the-ai-providers). |
| `evidence` | The upstream document (URL) or the setting of the role (e.g. `services.gitea.mirror`) the entry rests on. |

#### Recipients of the AI providers

A role whose application can send data to an AI provider the operator chooses MUST declare `recipients: instance` on that entry. The page then takes the recipients from the first of these that applies:

1. The list the inventory keeps by hand under `service_provider.legal.providers.<role>` while it names somebody, also while the AI services of the role are off. An empty list outvotes nobody: it only answers for a role the deploy finds no recipient for.
2. The recipients behind its AI services that are on:
   - `litellm`: the active providers of [`svc-ai-litellm`](../../../../../roles/svc-ai-litellm/README.md), that is every provider with a key (`<provider>_api_key` in its [`meta/secrets.yml`](../../../../../roles/svc-ai-litellm/meta/secrets.yml)) that serves a remote model (`services.litellm.remote_models`). FreeLLMAPI counts as soon as it is a backend of the gateway (`LITELLM_FREELLMAPI_BACKEND`), also before its own deploy stored the key. A model with `traits.local: true` names nobody when its `api_base` leads to another host than the provider's. A role with `ai.pinned` names the provider that serves `LITELLM_CHAT_MODEL` alone, nobody while that is a local model; a role whose users can choose another model MUST NOT declare it. The row of the gateway at the site of such a role names whom that role and the other AI roles it uses there name, not every active provider. On a host that uses the gateway of another host every role names the whole list by hand.
   - The service of another role in `ai.service`: whoever that role names, such as [`svc-ai-agent-broker`](../../../../../roles/svc-ai-agent-broker/README.md) for `agent-broker`. A role that reaches its models through another role MUST list that service there.

3. With all of them off and the way `ai.direct` names on, the provider whose `host` serves its `url`.

   Without a recipient the page names nobody and says that nothing is sent to an AI provider.

The deploy names every list by hand that may be out of date and goes on: a list beside providers it finds without the list, unless the deploy needs the list for another provider and it names all of them, and a list that alone keeps the AI of a role on the pages while its AI services are off.

The deploy fails and names the missing key when none applies: a role that runs without the gateway and whose AI does not drop out through `ai.service`, a host that uses the gateway of another host (`service_provider.legal.providers.svc-ai-litellm`), and FreeLLMAPI, whose operator picks its providers in its own dashboard (`service_provider.legal.providers.svc-ai-freellmapi`). FreeLLMAPI always sends the requests on, so its list has to name somebody; an empty one counts as missing.

[`roles/web-svc-legal/files/ai_providers.yml`](../../../../../roles/web-svc-legal/files/ai_providers.yml) maps each provider key of the gateway to its recipient: `name`, `country`, `safeguard`, `onward`, the `host` its requests go to and the `evidence`, or the `role` whose recipients the inventory lists. A new key slot of the gateway needs an entry there; an active provider without one, a model whose `api_base` leads to another host and a direct way to a host without an entry stop the deploy with their name. For a server of the operator the model carries `traits.local: true`, and the role with the direct way an empty list by hand.

### `storage` entries

| Key | Content |
|---|---|
| `name` | Exact name, or a pattern with `*` such as `_pk_id.*`. |
| `kind` | Key of `storage_kinds`. |
| `purpose` | Key of `purposes`. |
| `category` | Key of `cookie_categories`; it says when the entry may be stored. `essential`: always, and only for what the service the visitor expressly asked for strictly needs (§ 25 (2) TDDDG), such as a language picked in a menu or an unsent draft; a history of searches, videos, calls or pages is never essential. `preferences`: only once the visitor allowed comfort settings; until then the consent script deletes what it can reach at every page. `statistics`: Matomo stores it at the level `full` only; what an application sets by itself can stand until the visitor decides, and the script deletes it once they decline. `marketing`: only with consent; no role declares it, and the popup does not ask for it. When in doubt between the first two, use `preferences`. Where an entry of `preferences` and one of `essential` at the same site match the same key, `essential` wins and the script keeps the key. An entry the script cannot delete (`HttpOnly`, another path or host) and that needs consent MUST be stopped by a setting of the application. |
| `lifetime` | Key of `retention`. |
| `party` | Key of `parties`. |
| `evidence` | As for `processing`. |
| `cleared` | Where the application deletes the entry at sign-out, as for `evidence`; required by and only by the lifetime `session` of a `local_storage`, `indexed_db` or `cache` entry, which the browser keeps when it closes. An entry the application only empties has the lifetime `deletion`. |

### `external_hosts` entries

`host`, `purpose`, `country`, `evidence`, and `safeguard` exactly when the country lies outside the EU and the EEA.

### `native_entry`

| Key | Content |
|---|---|
| `route` | Key of `routes`, tried in this order: `setting` (the application's own legal link options), `redirect` (the proxy sends the application's legal addresses to the generated pages), `selector` (the shared script of the legal role inserts the entry at a declared place), `script` (the role's own injected JavaScript; its `templates/javascript.js.j2` writes the entry from `service_provider.legal` or `legal_entry_links`), `none`. |
| `selector` | CSS selector of the place that takes the entry; required by and only by `selector`. |
| `paths` | Legal page (`imprint`, `privacy`, `cookies`, `ai`, `licences`, `accessibility`, `terms`) mapped to the absolute URL path the application serves it at; required by and only by `redirect`, with at least one of `imprint`, `privacy` and `cookies`: `terms` and `accessibility` exist only where the operator writes a text. Every vhost of the role answers each path with a redirect to the generated page, the privacy path to the section of its site, while the page has an address. |
| `page` | Absolute URL path of the page that shows the entry; only for an application whose start page does not show it. The legal check of the Playwright run opens it. |
| `per_network` | `true`, only with `setting`: the role runs one instance per network and gives each the page addresses of its network. `false`, only with `selector`: the start page sends every visitor to one fixed address, so its entry leads to the pages of that address in every network. Without it, `setting` writes one address and `selector` one per network. |
| `reason` | Why the earlier routes do not fit; required for `script` and `none`. |

A role with route `setting` points its application's options at `service_provider.legal.imprint` and at `service_provider.legal.privacy` followed by `#<domain>`, the section of its site; both are empty while the legal role is not deployed.

Where the sign-in proxy hides the page of a `selector` entry from a visitor without a session, the shared legal check rests.
The Playwright spec of such a role MUST check the entry after the sign-in, with the `selector` and `entries` of `LEGAL_CHECK_JSON`.

On an instance that deploys the legal role, the deploy of `web-svc-legal` fails and names every deployed `web-app-` or `web-svc-` site whose `services.menu.enabled` is off and whose route is `none`.

## Vocabularies 📚

[vocabulary.yml](../../../../../roles/web-svc-legal/files/vocabulary.yml) is the SPOT of every key; its text blocks live in [legal.yml](../../../../../roles/web-svc-legal/locale/legal.yml) as `<prefix>_<key>`.

| Vocabulary | Text block prefix |
|---|---|
| `purposes` | `purpose_` |
| `data` | `data_` |
| `bases` | `basis_` |
| `retention` | `retention_` |
| `cookie_categories` | `category_` |
| `storage_kinds` | `kind_` |
| `parties` | `party_` |
| `ai_models` | `models_` |
| `safeguards` | `safeguard_` |
| `statistics_levels` | `level_` |

`routes` and `eea` carry no text block. A new key needs its English text block and its German translation in the same change; [test_catalog.py](../../../../../roles/web-svc-legal/tests/lint/python/test_catalog.py) fails otherwise.

## Example 🧪

```yaml
---
processing:
  - purpose: account
    data: [identity, contact, account]
    basis: contract
    retention: account
    recipients: []
    evidence: "https://docs.gitea.com/administration/config-cheat-sheet"
storage:
  - name: i_like_gitea
    kind: cookie
    purpose: authentication
    category: essential
    lifetime: session
    party: instance
    evidence: "https://docs.gitea.com/administration/config-cheat-sheet#session-session"
external_hosts: []
ai: {interaction: false, synthetic: false, models: none}
publishes_user_content: true
native_entry:
  route: selector
  selector: "footer .right-links"
```
