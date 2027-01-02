# 217 - A View for the People in Charge of One Application

> Approved by the operator on 2027-01-01. Nothing in this document is built yet.

## User Story

As a person in charge of one application, I want to see the state, the alerts and the findings of my application in Wazuh and nothing of any other, so that I can act on them myself without getting the rights of an analyst.

## Context (2027-01-01)

[Requirement 169](169-wazuh-watches-every-app.md) (Wazuh Watches Every App) gives analysts full lines and auditors masked ones. People in charge of an application get messages there, and decision 9 of 169 leaves a view of their own to a requirement of its own. This is that requirement.

### What main has already

- Wazuh 5.0.0 with three roles ([rbac.yml](../../roles/web-app-wazuh/meta/rbac.yml)): the administrator holds the built-in `all_access`, security analyst and read-only auditor stand in [roles.yml](../../roles/web-app-wazuh/files/roles.yml). Each reads every application.
- The mapping of a group of the platform onto a role of the indexer, for Keycloak by the full group path and for LDAP by the group name ([roles_mapping.yml.j2](../../roles/web-app-wazuh/templates/roles_mapping.yml.j2)).
- The sign-in through Keycloak. With `sso` off only internal accounts and the platform administrator can sign in, and LDAP adds groups but signs nobody in ([README.md](../../roles/web-app-wazuh/README.md), section Login methods). So this view needs Keycloak.
- One shared space for saved dashboards and searches and one landing page for everybody ([opensearch_dashboards.yml.j2](../../roles/web-app-wazuh/templates/opensearch_dashboards.yml.j2)).
- An `administrator` group for every deployed application, also for one that declares no roles ([build_ldap_role_entries.py](../../roles/svc-db-openldap/filter_plugins/build_ldap_role_entries.py)). Where an application splits its groups by domain, this group exists once per domain and not for the whole application. WordPress does so in one variant ([variants.yml](../../roles/web-app-wordpress/meta/variants.yml)). The model is described in [rbac.md](../contributing/design/iam/rbac.md).

From 169 this requirement needs the field `service.name` that carries the application (part B2), the alerts and their history (parts B4 and B5) and the masks for auditors and the audit log of the indexer (part B8).

### What the server can enforce

Read in the documentation and source of Wazuh 5.0.0 and of the OpenSearch 3.6 security plugin it ships with. Part V0 proves each line on a running stack.

| Need | What Wazuh 5.0.0 offers | What follows |
| --- | --- | --- |
| Only documents of one application | Yes, on the server: a role of the indexer carries a query, and every read passes it. `service.name` is a `keyword` field and travels from the event into the finding | One role per application with a query on `service.name` |
| Hide fields | Yes, on the server, as a list of allowed fields per role | An allow list, so that a new field stays hidden until somebody adds it |
| Mask fields | Yes, on the server, but only text. `source.ip` has the type `ip` and cannot be masked. The documentation says that a masked field cannot be searched | Addresses are shown from `source.address` and masked there, `source.ip` stays hidden. If V0 finds a query that still tells a masked name apart, the field is hidden instead |
| Alerts of one application | No. Alerts and monitors lie outside the document filter. They can only be limited by the groups of the person who created the monitor, and 169 shares its monitors between all applications | No access to the Alerting API. One document per alert and application in an index of its own |
| Two roles at once | By default the filter wins: an analyst who is also in charge of one application would see only that one | `plugins.security.dfm_empty_overrides_all: true`, so that a role without a filter wins. This is decided apart for documents, hidden fields and masks. Every role whose index pattern matches counts, whatever it allows. Masks of two roles that both mask are added up |
| Acknowledge a finding | Wazuh's own case status is an update. The security plugin refuses every update by a person whose role filters or hides something, and the case takes its author from the request | An entry of its own beside the finding, not the case status |
| Write only for one application | No. The filter covers reading, not writing. Wazuh itself solves this for its assistant with an endpoint that takes the author from the sign-in | No right to write in any index. An endpoint writes |
| The plain title of a finding | Wazuh fills placeholders in title and tags of a rule with values of the event, for example the user name | Title and tags stay hidden. What happened comes from `event.action` and the runbook |

The answer to the main question: Wazuh 5 can keep findings of other applications away from a person on the server. It cannot do the same for alerts and for acknowledgements, so these two need a small part of their own.

## Words

- **Application**: a deployed role with an `application_id` that Wazuh watches.
- **Person in charge**: a member of the group that [Decisions 1 and 2](#decisions) name for an application.
- **Finding**: an entry in the findings index. This is narrower than in 169, which also counts alerts.
- **Alert**: an alert of a monitor of 169, which counts several events.
- **Remark**: the entry with which a person in charge says that they have seen an alert or a finding. 169 already uses the word note for what analysts write.

## Decisions

Confirmed by the operator with the approval of this document; do not re-litigate.

1. **In charge is who administrates the application.** That is the group `administrator`, which every deployed application has already unless it splits its groups by domain (Decision 2): `/roles/<application_id>/administrator` in Keycloak, `<application_id>-administrator` in LDAP. It is declared, granted and withdrawn where all groups are, and the path comes from `rbac_group_path`. Rejected: a list of people in the Wazuh role, because a second place for the same question goes stale.
2. **An administrator of one domain is not in charge.** A finding does not say which domain of an application it belongs to. An application that splits its groups by domain names one of its roles with `scope: global` as the one in charge, in the same file that splits the groups. For WordPress that is `network-administrator` in `meta/variants.yml`. As long as it names none, nobody is in charge and the analysts see that.
3. **One generated role of the indexer per application**, built from the list of deployed applications. Rejected: one role for all with a placeholder for the person, because one mistake in it would open every application at once.
4. **An allow list decides what is visible**, see [Fields](#fields).
5. **The wider role wins.** Whoever is analyst, auditor or administrator of Wazuh keeps that view, also when in charge of an application. Auditors and people in charge take their masks from one list, so adding them up changes nothing for an auditor.
6. **A remark says "seen", and nothing else.** It holds the name, the time and up to 500 characters. It does not close the alert, stop a message, change a rule, set an exception or block an address. Those stay with the analysts.
7. **An endpoint writes the remark.** It takes the name from the sign-in and asks the indexer with the person's own token whether the finding or alert exists for them. So the same filter decides about reading and about writing. Remarks are never changed or deleted by a person.
8. **The view is one page in the Wazuh dashboard, in a space of its own.** The spaces of OpenSearch Dashboards are switched on, and the analysts keep the shared one. Rejected: letting people in charge into the shared space, because saved searches of analysts hold names and addresses.
9. **No other door.** People in charge get no role in the API of the Wazuh manager, no access to rules, detectors, monitors, agents and the state of hosts.

### Fields

| Shown | Masked, the same value gives the same mask | Hidden |
| --- | --- | --- |
| `@timestamp`, `service.name` | `user.name`, `user.target.name` | `event.original`, `message` |
| `event.action`, `event.category`, `event.outcome` | `source.address` | `source.ip`, `client.ip`, `related.ip` |
| `wazuh.rule.id`, `wazuh.rule.level` | | `wazuh.rule.title`, `wazuh.rule.tags` |
| of an alert document also: count, state, start, end | | `url.*`, `user_agent.original`, `process.*`, `host.*` and every field that is not in this table |

The page builds the link to the runbook from `wazuh.rule.id`. Of the events (`wazuh-events-v5-*`) only `@timestamp` and `service.name` are visible. They give the time of the last event, which 169 uses for the state of an application.

## Approach

```mermaid
flowchart LR
    U["👤 Person in charge of app A"] -- "sign-in, groups" --> D["🖥️ Wazuh dashboard,<br/>space for people in charge"]
    D -- "token of the person" --> S{"🛡️ Indexer: role of app A"}
    S -- "query service.name = A" --> F[("🔎 Findings")]
    S -- "query service.name = A" --> A[("🚨 One document per alert and app")]
    S -- "time and app only" --> E[("🕒 Events")]
    F --> C["🙈 Allowed fields, masked names"]
    A --> C
    E --> C
    C --> D
    D -- "seen, with a remark" --> N["✍️ Endpoint for remarks"]
    N -- "does this finding exist for this person?" --> S
    N -- "name from the sign-in" --> W[("🗒️ Remarks, only added")]
    W --> Y["🧑‍💻 Analysts see the remark beside the alert"]
    M["⏱️ Alerts of the shared monitors"] -- "every minute" --> A
```

## Acceptance Criteria

The tests use two deployed applications A and B with findings, events and alerts each, a person in charge of A only, and an analyst. "Nothing of B" means that no document of B, no value from one and no number that counts one comes back.

### Who is in charge

- [ ] A person whose `administrator` group of A comes from Keycloak sees the view of A after the sign-in.
- [ ] A person whose `administrator` group of A comes only from LDAP sees the view of A after the sign-in.
- [ ] A person without such a group gets no data of any application.
- [ ] A person in charge of A and B sees the findings of both.
- [ ] A person removed from the group gets no data of A 10 minutes later, in a session that stayed open.
- [ ] An administrator of a single domain of an application whose groups are split by domain gets no data.
- [ ] A member of the role which that application names as in charge sees its view.
- [ ] An application that is deployed for the first time has its role and mapping after that deploy without a change in the files of the Wazuh role.
- [ ] An application that is no longer deployed has no role in the indexer after the next deploy of Wazuh.
- [ ] Analysts see a list of the watched applications whose group has no member.
- [ ] That list also holds an application with split groups that names no role in charge.

### Nothing of the others

Each request goes straight to the indexer with the token of the person in charge of A, not through the page. "The findings" are `wazuh-findings-v5-*`, "the events" are `wazuh-events-v5-*`.

- [ ] A search over the findings returns nothing of B.
- [ ] A count over the findings returns the number of A alone.
- [ ] An aggregation by `service.name` names A alone.
- [ ] A request for a finding of B by its identifier is answered as "not found".
- [ ] A query through the SQL interface returns nothing of B.
- [ ] A query through the PPL interface returns nothing of B.
- [ ] A search over the alert documents returns nothing of B.
- [ ] A search over the events returns nothing of B.
- [ ] An export from the dashboard holds nothing of B.
- [ ] A finding without the field `service.name` is returned to an analyst and to no person in charge.
- [ ] A search over `wazuh-states-*` is answered with "forbidden".
- [ ] A search over `wazuh-events-raw-v5*` is answered with "forbidden".
- [ ] A search over `wazuh-metrics-*` is answered with "forbidden".
- [ ] A list of alerts from the Alerting API is answered with "forbidden".
- [ ] A list of detectors is answered with "forbidden".
- [ ] A list of rules is answered with "forbidden".
- [ ] An update of a case is answered with "forbidden".
- [ ] The API of the Wazuh manager refuses the list of agents.
- [ ] A saved search of an analyst is not offered in the space for people in charge.
- [ ] A search over the index that stores the saved searches of analysts is answered with "forbidden".
- [ ] A refused request stands in the audit log of the indexer with the name of the person.

### Masked and hidden fields

- [ ] A search result for A holds only fields of the columns Shown and Masked of the table [Fields](#fields).
- [ ] The raw log line of a finding of A is not returned, also when the request asks for the field by name.
- [ ] `user.name` is returned masked.
- [ ] `user.target.name` is returned masked.
- [ ] `source.address` is returned masked.
- [ ] Two findings with the same user name return the same mask.
- [ ] Two installations return different masks for the same user name.
- [ ] An exact, a prefix, a wildcard and a range query for the clear user name each return the same hits as a query for a name that does not exist.
- [ ] An aggregation by `user.name` returns no clear name.
- [ ] A result sorted by `user.name` returns no clear name in its sort values.
- [ ] A finding whose rule title contains the user name returns no clear name.
- [ ] A new field that a decoder adds to the findings is not returned until the role names it.

### Two roles at once

- [ ] An analyst who is also in charge of A sees the findings of B.
- [ ] The same analyst sees the findings of A unmasked.
- [ ] An auditor who is also in charge of A gets the same answer for a search over the findings as an auditor who is not.
- [ ] A test fails when a role other than administrator, analyst, auditor and the service accounts of Wazuh has an index pattern that matches findings, events or alert documents and lacks the filter, the field list or the masks.

### State and alerts

- [ ] The page names the state of A.
- [ ] The page names the time of the last event of A.
- [ ] The number of open alerts on the page is the number of open alert documents of A.
- [ ] The page names the findings of A of the last 24 hours by severity.
- [ ] An application without events shows "unknown since", as on the first page of 169.
- [ ] An alert of a shared monitor for A stands in the view of A within two minutes.
- [ ] An alert of a shared monitor that fires for A and B at once gives one document for each.
- [ ] An alert that ended stays visible with its end until the retention of 169 removes it.
- [ ] An alert that an analyst acknowledged shows this state in the view of A.
- [ ] A finding shows a link that opens its runbook.

### Remarks

- [ ] A person in charge of A adds a remark to an alert of A and sees it there.
- [ ] A person in charge of A adds a remark to a finding of A and sees it there.
- [ ] An analyst sees the remark with name and time beside the alert.
- [ ] A remark for an alert of B is refused.
- [ ] A remark for a finding of B is refused.
- [ ] A person in charge of A gets no remark that belongs to B.
- [ ] A remark whose request names another author is stored with the name of the signed-in person.
- [ ] A remark with 501 characters is refused.
- [ ] After a remark the alert has the same state as before.
- [ ] After a remark the message for the next equal alert is still sent.
- [ ] A request to change an existing remark is refused for a person in charge.
- [ ] A request to delete an existing remark is refused for a person in charge.
- [ ] A write request straight to the indexer is refused for a person in charge, for each index the role may read.

### The page

- [ ] A person in charge lands on the page of this requirement after the sign-in, not on `/app/wz-home`.
- [ ] A person in charge of A and B chooses between exactly these two.
- [ ] The page passes the automated accessibility check of 169 without a serious error.
- [ ] An analyst still lands on `/app/wz-home`.
- [ ] An auditor still lands on `/app/wz-home`.

## Delivery

Paths of new roles are proposals. Ports, networks and the final names are PENDING.

| Part | Content | Paths | Needs |
| --- | --- | --- | --- |
| V0 | Proof of the table [What the server can enforce](#what-the-server-can-enforce) on a running Wazuh 5.0.0, as tests that stay | `roles/web-app-wazuh/tests/`, this document | part B2 of 169 |
| V1 | One generated role and mapping per application, the setting for two roles, the test for roles without a filter, the mark for the role in charge | `roles/web-app-wazuh/` (`files/roles.yml` becomes a template, `templates/roles_mapping.yml.j2`, `templates/compose.yml.j2`, `filter_plugins/`), `roles/web-app-wordpress/meta/` | V0 |
| V2 | Allowed and masked fields, one list of masks with the auditors, generated salt for the masks | `roles/web-app-wazuh/` (`meta/secrets.yml`, the role template) | V1 and part B8 of 169 |
| V3 | One document per alert and application | `roles/web-app-wazuh/` | V1 and part B5 of 169 |
| V4 | Space, page, a landing page per space instead of one value for everybody, list of applications without a person in charge | `roles/web-app-wazuh/` (saved objects, `templates/opensearch_dashboards.yml.j2`) | V2, V3 |
| V5 | Endpoint for remarks and their place beside the alert | `roles/web-svc-security-remarks/` | V4 |
| V6 | Browser tests with the two people of the criteria, documentation of the access | `roles/web-app-wazuh/` (`tests/e2e/`, `README.md`), [rbac.md](../contributing/design/iam/rbac.md) | V4, V5 |

V1 and V2 land in one pull request, so that no state exists in which a person in charge sees unmasked fields. If V0 disproves a line of its table, the document changes before V1 starts. Without V5 the view is complete and read-only.

## Norms

As in [216](216-source-code-in-git-is-protected.md#norms), only texts that were read are named, and nothing is claimed for ISO/IEC 27001.

| Norm, edition | Section | Covered by |
| --- | --- | --- |
| OWASP ASVS 5.0.0 | 8.1.2: rules for field access are documented | [Fields](#fields) |
| OWASP ASVS 5.0.0 | 8.2.1: functions only with an explicit permission | Decision 9 |
| OWASP ASVS 5.0.0 | 8.2.2: data only with an explicit permission for the item | Decision 3, [Nothing of the others](#nothing-of-the-others) |
| OWASP ASVS 5.0.0 | 8.2.3: fields only with an explicit permission | Decision 4 |
| OWASP ASVS 5.0.0 | 8.3.1: rules are enforced on a trusted layer, not in the page | The indexer enforces them, the tests bypass the page |
| OWASP ASVS 5.0.0 | 8.3.3: the rights of the person count, not those of a service in between | Decision 7 |
| OWASP ASVS 5.0.0 | 16.3.2: refused access is logged | Audit log of the indexer |
| NIST SP 800-53 Rev. 5 (release 5.2.0) | AC-3 and AC-6: approved access is enforced, least privilege | Decisions 3, 4 and 9 |
| NIST SP 800-53 Rev. 5 (release 5.2.0) | AU-9 a: audit information is protected from access and change | Decisions 6 and 7 |

## Answers of the Operator (2027-01-01)

The document follows each of them.

- Who is in charge: the existing `administrator` group of the application.
- Whether names and addresses are masked: both are.
- Whether the raw log line is visible: no.
- What a remark does: it says "seen" and changes nothing.
- Where the view lies: in the Wazuh dashboard.

## Not in This Requirement

- Messages to people in charge. Requirement 169 sends them.
- Access to the log lines in Grafana, which has groups of its own.
- Closing or silencing alerts, exceptions, blocking and changes of rules by people in charge.
- A view per domain of an application that serves several.
- A view for people who use an application without administrating it.
- State, vulnerabilities and files of hosts. They belong to no single application.

## Cross-linking

- [Requirement 169](169-wazuh-watches-every-app.md), decision 9.
- Group model: [rbac.md](../contributing/design/iam/rbac.md), granting of roles: [rbac.md](../administration/configuration/rbac.md).
- Wazuh on main: [README.md](../../roles/web-app-wazuh/README.md) and [PR #4753](https://github.com/infinito-nexus/core/pull/4753).
- State on the tiles of the dashboard: [077](077-dashboard-folders-search-and-app-status.md).
- Source code in Git: [216](216-source-code-in-git-is-protected.md).
