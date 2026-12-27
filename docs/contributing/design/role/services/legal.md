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
| `ai` | mapping | `interaction` (a person talks to an AI system), `synthetic` (the role generates synthetic content), `models` (`none` exactly when both are false), optional `service` (key of `meta/services.yml` the AI runs through, such as `litellm`): while that service is off, the role counts as one without AI and its processing entries of purpose `ai` drop out. |
| `publishes_user_content` | bool | Whether the role shows content of its users to other persons; adds the contact points of the Digital Services Act. |
| `native_entry` | mapping | Required exactly for a role with a web face (`meta/server.yml` or `meta/domains.yml`), forbidden otherwise. |

### `processing` entries

| Key | Content |
|---|---|
| `purpose` | Key of `purposes`. |
| `data` | Non-empty list of keys of `data`. |
| `basis` | Key of `bases`. |
| `retention` | Key of `retention`. |
| `recipients` | List of `{name, country}` with an ISO 3166-1 alpha-2 country; `safeguard` (key of `safeguards`) is required exactly when the country lies outside the EU and the EEA. `[]` when the data stays on the instance. `instance` when the operator chooses the AI or upstream provider: the inventory then lists the recipients under `service_provider.legal.providers.<role>` and the deploy fails while it does not. |
| `evidence` | The upstream document (URL) or the setting of the role (e.g. `services.gitea.mirror`) the entry rests on. |

### `storage` entries

| Key | Content |
|---|---|
| `name` | Exact name, or a pattern with `*` such as `_pk_id.*`. |
| `kind` | Key of `storage_kinds`. |
| `purpose` | Key of `purposes`. |
| `category` | Key of `cookie_categories`; `essential` needs no consent, every other category does. |
| `lifetime` | Key of `retention`. |
| `party` | Key of `parties`. |
| `evidence` | As for `processing`. |

### `external_hosts` entries

`host`, `purpose`, `country`, `evidence`, and `safeguard` exactly when the country lies outside the EU and the EEA.

### `native_entry`

| Key | Content |
|---|---|
| `route` | Key of `routes`, tried in this order: `setting` (the application's own legal link options), `redirect` (the proxy sends the application's legal addresses to the generated pages), `selector` (the shared script of the legal role inserts the entry at a declared place), `script` (the role's own injected JavaScript), `none`. |
| `selector` | CSS selector of the place that takes the entry; required by and only by `selector`. |
| `paths` | Legal page (`imprint`, `privacy`, `cookies`, `ai`, `licences`, `accessibility`, `terms`) mapped to the absolute URL path the application serves it at; required by and only by `redirect`, with at least one of `imprint`, `privacy` and `cookies`: `terms` and `accessibility` exist only where the operator writes a text. Every vhost of the role answers each path with a redirect to the generated page, the privacy path to the section of its site, while the page has an address. |
| `page` | Absolute URL path of the page that shows the entry; only for an application whose start page does not show it. The legal check of the Playwright run opens it. |
| `per_network` | `true` for a role that runs one instance per network and gives each the page addresses of its network; allowed only with `setting`. Without it, `setting` writes one address, the same in every network. |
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
