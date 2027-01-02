# 169 - Wazuh Watches Every App

## User Story

Today a Wazuh dashboard can be deployed, but it does not know the apps that run beside it. This requirement connects every app of the platform, so that an attack on any of them is seen, reaches a person with a next step, and can be followed back to the app and its log line.

As the platform operator, I want Wazuh to watch every deployed app and every host and to tell me about real attacks in plain words, so that I notice and stop an intrusion on any Infinito.Nexus server.

## Context (2026-12-24)

- [PR #1231](https://github.com/infinito-nexus/core/pull/1231) adds the host agent, log collection for all apps and the first rules, written for Wazuh 4.14. Independent reviews (architecture, security, coverage, workflow, operation, review comments, Wazuh 5) recommend keeping its ideas and evidence and rebuilding it in small parts.
- `web-app-wazuh` on main runs Wazuh 5.0.0 ([PR #4753](https://github.com/infinito-nexus/core/pull/4753)). Wazuh 5 reads no XML rules or decoders, has no `wazuh-logtest`, `agent_control`, `alerts.json` or `archives.json`, and by default drops a line that no decoder classifies without saying so.
- 170 roles on main are apps or services (`web-*`, `svc-*`), 138 of them render a compose file.
- Requirement [060](060-grafana-full-logs.md) gives every container one journald tag, the `application_id`, and stores all logs in Loki. Requirement [070](070-hlth-runtime-vulnerability-engines.md) scans hosts and images for vulnerabilities.
- Requirement 059 (Wazuh Agent and Container Logs) exists only on the branch of #1231 and does not land.

## Words

- **Finding**: an entry in the findings index of Wazuh 5 or, for repeated events that a single rule cannot count, one alert of an Alerting monitor.
- **Open**: an alert that nobody has acknowledged yet.
- **Marker**: a line with a random value of the running deploy or check, written into the real log path of an app and searched for in Wazuh.
- **Watched host**: a server host of the inventory with a distribution for which Wazuh offers a package.

## Decisions

Confirmed by the operator with the approval of this document; do not re-litigate.

1. **Every app means tier 1.** Each app reaches tier 1, except where none of its probes can apply, and 25 named apps reach tier 2 (see [Tiers](#tiers)). Rejected: opt-in per app, because a gap then stays invisible.
2. **Wazuh 5 only.** Every part builds on the 5.x that #4753 put on main. Agents run the same 5.x version as the manager. Rejected: 4.14 agents on a 5.x manager, because inventory, file state and vulnerability data are missing there.
3. **Small parts instead of one merge.** The work lands in the parts under [Delivery](#delivery), each commit that carries over work of #1231 credits its author, and #1231 closes when the last part landed. Rejected: merging #1231 as a whole (626 files, rules that Wazuh 5 cannot read).
4. **Wazuh reads every app, after redaction.** Loki is the store for full logs and search, Wazuh finds attacks. Apps with staff, mail or chat data send only sign-in and administration lines by default. The inventory can switch each of them to full lines, and the privacy text on the legal page says which level is active.
5. **One shared rule set, own rules only where they add something.** The app name travels as a field. Rejected: a copy of the rules or a number range per app, because Wazuh's default limits and roles from other repositories break it. A rule sees one line at a time, so everything that counts repeats is an Alerting monitor. Wazuh allows ten monitors by default, so they are shared by all apps and budgeted.
6. **Alertmanager tells people.** By default findings of level high and critical go to mail and Telegram through the Alertmanager of `web-app-prometheus`. Without it on the host only mail is sent, through Wazuh's own channel. Telegram stores messages outside the platform, so a Telegram message holds no network address and no user name, only what happened, where, the next step and the link to the finding. `sys-ctl-alm-*` reports only that Wazuh itself is down.
7. **Wazuh reports. Blocking is an option and off by default.** With the option on, the agent blocks the address of an attacker for at most 60 minutes with Wazuh's own `block-ip` and lifts the block by itself. The time is short because an office or a mobile network puts many people behind one address. Apart from a restart or reload of the agent no other command from the manager runs on a host: remote upgrade and configuration pushed from the manager stay off. Rejected: blocking by default, because a false alarm locks out real users.
8. **Retention is 90 days for findings and 7 days for events**, both settable in the inventory.
9. **Analysts see full lines, auditors masked ones.** App owners get messages first; a view limited to their own app follows as its own requirement.
10. **Every watched host has an agent**, also hosts without the manager and every swarm node. A deploy that cannot connect a watched host fails and names it.
11. **A silent app stops CI and warns in production.**
12. **One vulnerability scanner.** `sys-ctl-hlth-runtime` scans, Wazuh shows its findings, and Wazuh's own scan stays off.
13. **Apps that log only to files are switched to stdout**, as 060 says, so Loki and Wazuh see the same lines.
14. **An app never brings Wazuh along.** It is watched when Wazuh is deployed, and deploying it alone installs nothing. Rejected: Wazuh as a dependency of each app, because one small app would then need the memory of a whole Wazuh.
15. **Source integrity of Git repositories gets its own requirement** (section G of 059 on the branch of #1231), after the parts below.
16. **Tiers are for `web-*` and `svc-*`.** `sys-*` roles belong to the host: their units and containers are collected under their unit or tag and covered by [Hosts](#hosts). Workstation roles (`dsk-*`, `drv-*`, `dev-*`) and `gen-*`, `pkgmgr*`, `test-*`, `update` and `user*` are exempt. Arch Linux hosts are skipped with a visible warning until Wazuh offers a package.
17. **In the shop Wazuh is off by default for a new customer server** and offered with its cost in memory and disk.
18. **In production a host that runs the manager beside apps has at least 32 GB of memory.** Smaller hosts run only the agent and report to a manager elsewhere. The deploy refuses a production host that is too small; CI and development only warn.
19. **24 hours without the manager lose nothing.** The journal is sized for it, and a longer gap is reported.
20. **CI proves rules without a full Wazuh in every job.** One shared job tests the rules of all roles against recorded log lines, three variants deploy everything, and each night three more apps take a turn. Rejected: Wazuh in each of about 100 jobs, estimated at 35 to 40 machine hours per cycle.
21. **Findings of a 4.x manager are kept as one read-only backup** for the retention period and are not migrated.

## Tiers

`tier` in the metadata is the target. The committed table shows the targets. A CI artifact adds the tier that the last green job of each role proved.

| Tier | Meaning | Proof |
| --- | --- | --- |
| none | No process, no virtual host and no sign-in of its own, or Wazuh itself | `reasons` in the metadata |
| 0 | Its log lines arrive | A marker under its tag or unit is found in Wazuh with its app name. For `log: proxy` the marker is a request to the app, found under the tag of the front proxy |
| 1 | Common attacks are seen | Tier 0, and each probe that applies raised a finding that names the app: attack request, wrong password, shell in the container, image with a known critical vulnerability |
| 2 | Its own events are seen | Tier 1, and the role ships decoders and rules with samples taken from the real container |

Which probes apply follows from the role: attack request with a virtual host, wrong password with `login_probe: true`, shell with a container, image with a container image. A role to which none applies, such as `svc-opt-swapfile`, has tier 0 as its highest tier.

A role that CI does not deploy (`planned`, `pre-alpha`, `deprecated` or `eol` in `meta/lifecycle.yml`) keeps its target, and the artifact shows "not proven" with its stage. It gets no own rules.

Tier 2 roles of this requirement:

| Part | Group | Roles |
| --- | --- | --- |
| C1 | Base | `web-app-keycloak`, `svc-prx-openresty`, `svc-db-openldap`, `svc-db-postgres`, `web-app-openbao` |
| C2 | Code and automation | `web-app-semaphore`, `web-app-gitea`, `web-app-gitlab`, `web-app-jenkins`, `web-app-n8n` |
| C3 | Mail and collaboration | `web-app-stalwart`, `web-app-matrix`, `web-app-mattermost`, `web-app-nextcloud`, `web-app-opencloud` |
| C4 | Knowledge, web and storage | `web-app-xwiki`, `web-app-openproject`, `web-app-wordpress`, `web-svc-seaweedfs`, `web-app-checkmk` |
| C5 | Business and AI | `web-app-erpnext`, `web-app-odoo`, `web-app-suitecrm`, `web-app-shopware`, `svc-ai-litellm` |

`web-app-pixelfed` is the pilot: part B3 ports its rules from #1231 to Wazuh 5.

## Role Contract

Each role under `roles/web-*` and `roles/svc-*` carries the key `monitoring` in its own service entry of `meta/services.yml`. The key `security` of that entry already holds CVE suppressions and stays as it is.

```yaml
gitea:
  monitoring:
    tier: 2
    log: stdout
    profile: full
    login_probe: true
    reasons: {}
```

- `tier`: `none`, `0`, `1` or `2`.
- `log`: where failed sign-ins and errors are written: `stdout`, `unit:<systemd unit>` for a role without a container, `proxy` for a role whose only lines are those of the front proxy, such as `web-svc-html`, or `none` for a role without a container that leaves no lines. A role with flavors names one source per flavor, such as `svc-storage-nfs-server`.
- `profile`: `full`, or `events` for apps that send only sign-in and administration lines. The inventory can override it per app. These roles use `events` by default: `web-app-mailu`, `web-app-stalwart`, `svc-net-tor-smtp`, `web-app-matrix`, `web-app-mattermost`, `web-svc-xmpp`, `web-app-nextcloud`, `web-app-opentalk`, `web-app-jitsi`, `web-app-bigbluebutton`, `web-app-listmonk`, `web-app-openwebui`, `web-app-hermes`, `web-app-openclaw`, `web-app-flowise`, `web-app-erpnext`, `web-app-odoo`, `web-app-suitecrm`, `web-app-espocrm`, `web-app-zammad`, `web-app-kix`, `svc-ai-litellm`, `svc-ai-ollama`, `svc-ai-lmstudio`. So do these services, because several roles share them and their log can hold content of a role that uses `events`:
  - Databases, which quote statements, searches or values: `svc-db-postgres`, `svc-db-mariadb`, `svc-db-elasticsearch`, `svc-db-openldap`, `svc-db-qdrant`, `svc-db-rabbitmq`, `svc-db-redis`, `svc-db-typesense`.
  - Storage and backups, which name files: `web-svc-seaweedfs`, `web-app-seaweedfs`, `svc-storage-nfs-server`, `svc-bkp-volume-2-local`, `svc-bkp-nfs-2-local`, `svc-bkp-remote-2-local`, `svc-bkp-local-2-device`.
  - Documents and talks, which name documents or people: `web-svc-collabora`, `web-svc-onlyoffice`, `svc-ai-tika`, `web-svc-coturn`.
  - Translation, search and models, which quote what somebody asks: `web-svc-translate`, `web-svc-libretranslate`, `svc-ai-libretranslate-engine`, `svc-ai-ltengine`, `svc-ai-nllb-engine`, `svc-ai-searxng`, `svc-ai-speech`, `svc-ai-s1`, `svc-ai-freellmapi`, `svc-ai-jupyter`.
  - Programs between the roles, which quote messages or searches: `web-app-n8n`, `svc-ai-agent-broker`, `svc-ai-agent-orchestrator`, `web-svc-loki`.
- `login_probe`: `true` when the role has a sign-in, its own or through Keycloak.
- `reasons`: one text per key that lowers the coverage (`tier: none`, `tier: 0`, `log: none`, `profile: events`, `login_probe: false`), and `until: YYYY-MM-DD` for `tier: 0` when a probe applies to the role.
- Everything a role adds to Wazuh lives in `roles/<role>/files/wazuh/`: Engine decoders and Sigma rules in YAML, `monitors.yml` for alerts that count repeats, `runbooks/` with one page per finding family, and `samples.yml`. One loader reads this folder in every role.
- The app name is stored in the Wazuh Common Schema field `service.name`. Part B2 proves first that rules, dashboards and document filters can read it. If not, B2 names the field that replaces it here before any other part uses it.
- `web-app-wazuh` carries `tier: none` with this reason: it is exempt from its own collection and covered by [Wazuh Protects Itself](#wazuh-protects-itself).

## Rules for Every Part

- Each part carries over what #1231 already solved and does not write it again.
- No code comment beyond parameter docs and `nocheck` directives, also not as an exception.
- Every value that can be tuned lives in `meta/services.yml`, not in templates, tasks or `vars/main.yml`.
- No logic in Jinja templates and no inline program code in tasks; both go into a lookup, a filter or a script with a test.
- No rule matches a Docker field. Rules match the platform's own fields for app, instance and source.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 Preparation"]
        P1["📋 Requirement"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "👍 yes" --> A1
    P2 -- "👍 yes" --> A3
    subgraph A["🧱 A · Apps and packages, start at once"]
        A1["📦 A1, A2: packages, swarm diagnosis"]
        A3["🪵 A3, A4, A6: clean logs of apps, proxy, Keycloak"] --> A5["🏷️ A5: tier of every role, lint, table"]
        A5 --> AQ{"🧪 Lint and deploy green?"}
        AQ -- "🔴 no: fix" --> A3
    end
    W["✅ W: Wazuh 5 is on main"] --> B1
    A1 --> B1
    AQ -- "🟢 yes" --> B1
    subgraph B["📡 B · Platform"]
        B1["🤝 B1: agent on every host"] --> B2["🔎 B2: every app visible"]
        B2 --> B3["🚨 B3: shared detection, pilot Pixelfed"]
        B3 --> T["🧪 T: shared rule test, rotation"]
        B3 --> B4["📬 B4: messages"]
        B3 --> B6["🖥️ B6, B7: hosts, reliability"]
        B4 --> B5["📊 B5: dashboards, runbooks"]
        B5 --> BQ{"💬 Operator feedback with screenshots?"}
        BQ -- "✏️ changes" --> B5
        BQ -- "👍 fits" --> B8["🔐 B8, B9: retention, restore, optional blocking"]
        B8 --> L["⚖️ L: privacy page"]
        B8 --> B10["📏 B10: size and settings"]
        L --> B11["🛒 B11: switches in the shop"]
        B10 --> B11
    end
    subgraph C["🧠 C · Own rules"]
        C1["🧩 C1 to C5: five groups of five apps"] --> CQ{"🧪 Samples and live probes green?"}
        CQ -- "🔴 no: fix" --> C1
    end
    T --> C1
    CQ -- "🟢 yes" --> D["🏁 D: every app at its tier, PR 1231 closed"]
    B6 --> B8
    B11 --> D
```

## Acceptance Criteria

### Coverage

- [ ] A lint fails for every role under `roles/web-*` and `roles/svc-*`, pulled custom roles included, that has no `monitoring.tier`, and names the role.
- [ ] The lint fails when `reasons` has no text for `tier: none`, `tier: 0`, `log: none`, `profile: events` or `login_probe: false`.
- [ ] The lint fails for `tier: 0` without `until` when a probe applies to the role, for an `until` in the past, and for a tier above 0 when no probe applies.
- [ ] The lint fails when a `web-*` or `svc-*` role uses `roles/sys-svc-container/templates/logging.yml.j2` and is not in the list of collected apps; `web-app-bigbluebutton` is in that list.
- [ ] A fixture role with only a compose file, a port and `tier: 1` is collected, probed and named in its findings without a change to any Wazuh file.
- [ ] A table of all roles with target tier, log source and probes is generated, and CI fails when the committed table differs.
- [ ] A CI artifact adds the proven tier of each role with a link to the job.
- [ ] At the end of part D the proven tier of every role that CI deploys by default equals its target, and no role to which a probe applies has the target 0.
- [ ] No role metadata contains a rule number.
- [ ] Deploying an app without Wazuh in the inventory installs neither manager nor agent.

### Logs of the Apps

- [ ] For each role that logs only to files on #1231 (`svc-cache-package`, `web-app-checkmk`, `web-app-discourse`, `web-app-hermes`, `web-app-pretix`, `web-app-snipe-it`, `web-app-stalwart`, `web-app-xwiki`, `web-svc-onlyoffice`), one request is found in journald under the role's tag. `web-app-confluence`, `web-app-fusiondirectory` and `web-app-jira` have reached end of life and are not required to change.
- [ ] A log file that an app of this list no longer writes is deleted 90 days after its last line. The age is a value in the `meta/services.yml` of the role.
- [ ] For each role with `login_probe: true` that CI deploys by default, a wrong password writes a line to journald under the role's tag or under `web-app-keycloak`.
- [ ] The access line of the front proxy carries the `application_id` of its virtual host, also for the plain-HTTP redirect.
- [ ] After requests to every virtual host, the proxy's error log has no warning about an uninitialized variable.
- [ ] The access line carries no query string.
- [ ] The access line carries one class for a suspicious request (`sqli`, `xss`, `traversal`, `probe`); `GET /?id=1%27%20OR%201%3D1--` is logged as `sqli`.
- [ ] A line of an onion visitor is marked as onion, and no finding shows the address of the Tor service as an attacker.
- [ ] Keycloak writes administrator sign-ins, role grants, client changes, password resets, new users and removed second factors to stdout.
- [ ] A failed sign-in line of Keycloak names the app also when several apps share one client, through the host of its `redirect_uri`.

### Agents

- [ ] After a deploy to two compose hosts, one of them without the manager, the manager lists both agents as active.
- [ ] After a deploy to a three-node swarm, the manager lists three active agents, each with its own key.
- [ ] The first deploy of an empty swarm worker ends green with an active agent.
- [ ] A deploy that leaves a watched host without an active agent fails and names the host.
- [ ] On Arch Linux the deploy ends green and says that this host is not watched.
- [ ] An agent with a wrong CA does not connect to the manager.
- [ ] A probe of the agent port from an address outside the inventory gets no connection.
- [ ] No host stores a value from which another host's key can be computed.
- [ ] A deploy with a rotated key ends green in one run.
- [ ] A second deploy without changes reports no change for the agent.
- [ ] The agent installs from the signed vendor package on Debian, Ubuntu, Fedora and CentOS Stream 10, and on Debian for 64-bit ARM.
- [ ] The install stops when the key file holds any key other than the pinned one.
- [ ] A changed certificate tool stops the deploy before the tool runs.
- [ ] Without the blocking option, an active response sent by the manager runs no script on the host.
- [ ] An upgrade sent by the manager is refused.
- [ ] A shared configuration set on the manager makes the agent read no additional file.
- [ ] In a running swarm, certificates that are due for renewal are replaced by a normal deploy without a manual step, and the agents stay connected.
- [ ] A certificate that expires within 30 days, the dashboard's included, is reported without a deploy.
- [ ] After a deploy with the agent switched off, the host has no Wazuh package, unit, timer, user or directory, and the manager no longer lists it.
- [ ] After a version bump and a deploy back to the previous version with an explicit switch, manager and agents run the older version and the marker arrives.

### Visibility

- [ ] For every deployed app, a marker under its tag or unit is found in the events index with the app's name, in compose and in swarm. For `profile: events` the marker has the form of a sign-in line, for `log: proxy` it is a request to the app.
- [ ] A line that carries the marker of an older deploy is treated like any other line.
- [ ] Of a line above 16 KB, which Docker splits, the agent reads the first part only: a marker in the first part arrives, one in the second part does not.
- [ ] A deploy without Wazuh runs no Wazuh task for an app.
- [ ] The probe run checks all apps before it reports, and prints for each silent app the last station its marker reached and the next command.
- [ ] A silent app fails the deploy in CI.
- [ ] A silent app in production raises a warning and a message, and the deploy goes on.
- [ ] With one broken decoder the deploy fails in the Content Manager test, and the previous rules still produce a finding.

### Detection for Every App

- [ ] For every deployed app with a virtual host, the `sqli` request of the proxy criterion raises a finding that names the app.
- [ ] For every deployed app with `login_probe: true`, ten wrong passwords from one address, over IPv6 from one /64 network, raise exactly one alert that names the app.
- [ ] One wrong password raises no alert.
- [ ] A shell opened in any app container outside a deploy raises one finding that names the app.
- [ ] A host with 20 idle apps raises fewer than 10 container findings per hour, health checks defined in an image included.
- [ ] A container that is killed for lack of memory raises one finding that names the app.
- [ ] A container that restarts in a loop raises one alert that names the app.
- [ ] A new container that is privileged, uses the host network or mounts the Docker socket without being declared raises a finding.
- [ ] An app whose image has a known critical vulnerability shows one finding from `sys-ctl-hlth-runtime` with app, image and CVE.
- [ ] Adding a role without own rules adds no detector and no rule.
- [ ] With all roles loaded, the shared part holds at most 50 rules, each C group is one integration with at most 25 rules, and Wazuh's default limits are unchanged, with one exception: `plugins.alerting.monitor.max_monitors` may be raised to a value in `meta/services.yml`.
- [ ] The number of monitors of all roles together stays within that value. Each C group has a fixed share of it, and a lint fails when a group or the sum is above its share.
- [ ] Each category of the OWASP Top 10:2025 with a visible signal is mapped to at least one rule, and a lint checks the mapping.

### Own Rules of the 25 Roles

- [ ] Every rule of a tier 2 role has one sample from the real container that matches and one that must not match, and all of them pass in CI.
- [ ] For each tier 2 role, one live probe per rule group raises its finding in a deploy of that role.
- [ ] Granting the administrator role of an app in Keycloak raises a finding that names the user, the actor and the app, although Keycloak's own line holds only their ids.
- [ ] A changed Keycloak client raises a finding that names the client and the actor. `adminEventsDetailsEnabled` stays off.
- [ ] Slow guessing on one Keycloak account from many addresses raises an alert.
- [ ] Ten failed binds at OpenLDAP raise an alert.
- [ ] A superuser sign-in at Postgres from outside its own container raises a finding.

### Hosts

- [ ] A new user on the host raises one finding.
- [ ] A failed `su` raises one finding.
- [ ] A failed backup unit raises one finding.
- [ ] A new systemd unit raises one finding.
- [ ] A new cron job raises one finding.
- [ ] A systemd unit that is added and removed within one minute still raises a finding.
- [ ] A port scan that the firewall drops raises one alert.
- [ ] A manual change below `/opt/scripts`, `/usr/local/bin`, `/usr/local/sbin`, `/etc/pam.d` or a role's instance directory raises a finding with the file.
- [ ] On a kernel with BPF LSM that finding also names the user.
- [ ] A file changed by a deploy is marked as changed by that deploy and sends no message.
- [ ] The configuration check of the host against a hardening baseline shows its result per host.

### Messages

- [ ] A critical finding reaches the configured mail and Telegram receiver within 5 minutes. The address of the Telegram API is a setting, and CI proves the delivery against a stand-in.
- [ ] The indexer reaches the Alertmanager.
- [ ] A webhook to any other address of the ranges that Wazuh blocks by default is still refused.
- [ ] 50 equal findings of one app within one minute give one message with their number.
- [ ] A message names the app, what happened, since when, the host, the next step and a link to the finding. A mail to a mailbox on the instance also names the source.
- [ ] A Telegram message about ten wrong passwords holds neither the network address nor the user name.
- [ ] A message holds no raw log line.
- [ ] A message to a receiver with German as language has a German subject, severity and next step.
- [ ] Without `web-app-prometheus` on the host, the same finding arrives through Wazuh's own mail channel.
- [ ] A missing daily test finding is reported by `sys-ctl-alm-*`.
- [ ] A deploy that updates ten healthy apps sends no message.
- [ ] Ten failed sign-ins during such a deploy send a message.
- [ ] An exception to a rule has a reason, an owner and an end date in the inventory, and stops working after that date.

### Optional Blocking

- [ ] A fresh deploy has blocking off, and the ten wrong passwords of the detection criterion block nobody.
- [ ] With blocking on, the same ten wrong passwords block their address within 5 minutes. The mail names the address, the app and the length of the block.
- [ ] Only one account of its own may write a request to block. Wazuh 5 starts a response from a single finding, never from an alert that counts, so part B9 adds the step that turns such an alert into a request.
- [ ] Over IPv6 the whole /64 network of the attacker is blocked and lifted as one, because one visitor can use every address in it. A network that holds an address of the never-blocked list stays open. Wazuh's `block-ip` takes only single addresses, so part B9 adds this step on the host.
- [ ] In a swarm the address is blocked on every node that accepts visitors.
- [ ] After the configured time the address reaches the app again without a step by anyone, also when the manager is stopped.
- [ ] The hosts of the inventory, the container networks, the Tor service and the addresses listed in the inventory are never blocked. The list lies on each host, so the manager cannot change it.
- [ ] A forged address in a header, a user name or a line written with `logger` blocks nobody.
- [ ] An app whose log names only the address of the proxy blocks nobody, and the documentation lists it.
- [ ] With blocking on, the agent runs no script except `block-ip`, also when the manager asks for another one.
- [ ] One documented command on the host lifts all blocks at once.
- [ ] Only alerts of a list in `meta/services.yml` block an address, and the time is a value there with an upper limit of 60 minutes. The host enforces the limit itself: a block without an end, one above the limit and one left behind by a killed agent are lifted at the limit.

### Dashboard and Workflow

- [ ] The first page after sign-in lists every deployed app with its display name, its state, its open alerts, its findings of the last 24 hours by severity and the time of its last event.
- [ ] An app without events shows "unknown since", never zero findings.
- [ ] A click on an app shows only its findings.
- [ ] A finding links to the app, to its log lines in Grafana and to the runbook.
- [ ] The tile of an app on `web-app-dashboard` shows its security state to users who may read it, and nothing to others.
- [ ] A lint fails for a rule from level medium up whose title does not name app and event, or whose page in `files/wazuh/runbooks/` of the same role does not exist.
- [ ] `web-app-docs` collects these pages and serves one runbook per finding family with meaning, urgency, three checks, how to stop it and known false alarms.
- [ ] An analyst can acknowledge an alert.
- [ ] An analyst can add a note to an alert.
- [ ] An analyst can save a search.
- [ ] An auditor sees acknowledgements, notes and saved searches and can change none of them.
- [ ] An alert that ended last night is still listed in the morning.
- [ ] During a restore every visitor gets a translated page with status 503, the reason and a contact.
- [ ] The dashboards pass the corporate design checks of [056](056-corporate-design-overhaul.md).
- [ ] The dashboards pass an automated accessibility check without a serious error.

### Privacy and Access

- [ ] For every deployed app, a made-up password, token and reset code sent in query, header, Referer and form are found in no Wazuh index and no file of agent or manager.
- [ ] Wazuh and Loki use the same `LOG_REDACTION_RULES`.
- [ ] A chat message or mail subject written into an app with `profile: events` is found in no Wazuh index.
- [ ] After the inventory sets `profile: full` for one such app, its ordinary lines arrive after redaction, and those of the other apps still do not. After the way back no new ordinary line arrives.
- [ ] `web-svc-legal` serves a privacy page of its own, linked from the imprint, in English and German. It covers security monitoring: purpose, legal basis, data, readers, the outside services that get messages (such as Telegram), retention, and whether addresses are blocked. It names the apps whose full lines are read, and changes with these settings on the next deploy.
- [ ] A deploy with Wazuh but without `web-svc-legal` warns that the privacy text is missing.
- [ ] An index older than its configured retention is deleted.
- [ ] A retention outside the allowed range is refused with the range.
- [ ] A query by a member of the auditor group returns no complete client address and no raw log line.
- [ ] A member of the analyst or auditor group gets 403 when reading an agent key.
- [ ] Every directory account that Wazuh uses is read-only.
- [ ] The documentation has one page with purpose, legal basis, data, readers, retention and the way to delete a person's data.
- [ ] The backup of a 4.x manager is readable during the retention period and deleted after it.

### Wazuh Protects Itself

- [ ] A changed rule, a deleted index, a new Wazuh user and an administrator sign-in at Wazuh each send a message within 5 minutes.
- [ ] The record of each of these events also exists in Loki.
- [ ] A check that runs outside Wazuh sends a marker every 15 minutes and looks for it in the index.
- [ ] A stopped manager, a stopped indexer, a stopped agent and a dead process inside the manager are each reported by that check within 30 minutes.

### Reliability

- [ ] 1,000 of 1,000 numbered lines of an app arrive exactly once.
- [ ] After a manager stop with a backlog of 24 hours at 50 lines per second, every numbered line arrives, or a message names the gap.
- [ ] The same holds for a manager that answers 503.
- [ ] After a reboot of the host while an app writes 10 numbered lines per second, every number is in the index.
- [ ] While one app writes 5,000 lines per second for 10 minutes, a failed SSH sign-in and a failed Keycloak sign-in raise their finding within 3 minutes.
- [ ] The dropped lines of that noisy app are reported with their number.
- [ ] Each findings and events index has one primary shard, and a message is sent at 80 percent of the shard limit of the node.
- [ ] When the disk reaches the watermark, Wazuh stops writing first, a message comes from outside Wazuh, and PostgreSQL on the same host still accepts writes.
- [ ] A finding raised while the backup runs is in the index after the backup.
- [ ] A scheduled drill in compose and in swarm raises a finding, backs up, removes all Wazuh volumes, restores with one command and finds the same finding.
- [ ] After that drill all agents connect with their old keys.
- [ ] A second deploy without a rule change spends less than 30 seconds on Wazuh rules with the rules of all roles loaded.

### Operation and Shop

- [ ] Memory and disk use are measured with one app, ten apps and all apps of a CI host, and `meta/services.yml` declares values within 25 percent of the measurement.
- [ ] A production deploy to a host with less memory or disk than declared stops before any change and names the missing amount.
- [ ] Retention, message level, receivers and maintenance window are values in `meta/services.yml` with label, unit, allowed range and help text in `meta/schema.yml`.
- [ ] The shop shows these four settings and refuses a value outside its range.
- [ ] The shop shows one switch for blocking and one for full lines at each app with `profile: events`, all of them off. The first warns that a false alarm can lock out real users, also people who share an address with the attacker in an office or a mobile network, the others that private content can reach Wazuh.
- [ ] In the shop a customer switches the monitoring off for one app; after the deploy no new line of this app arrives while the others go on.
- [ ] The shop shows the memory and disk need beside the switch and refuses a server that is too small.
- [ ] A lint finds no `com.docker`, `dockerd` or `/var/lib/docker` below `roles/*/files/wazuh/`.
- [ ] `web-app-wazuh` renders no `ulimits` key, and manager and indexer start without a file limit warning, so that the role fits the planned Kubernetes mode.

### Tests

#### Unit

- [ ] The tier lint, the list of collected apps, the redaction rules, the key check and the message template each have a test that fails when their logic is broken.

#### Integration

- [ ] The deploy job of each role records its real log lines of a normal request, a wrong password and a shell as an artifact.
- [ ] One shared CI job loads the decoders, rules, samples and recorded lines of all roles into one Wazuh 5 and gets every expected finding.
- [ ] A changed log format of one image makes this job fail and name the app.
- [ ] A job whose variant switches Wazuh on fails when no finding of its app was indexed.
- [ ] A skipped Wazuh test is reported as "not proven", never as passed.

#### E2E

- [ ] Three variants deploy the full stack in CI: `web-app-pixelfed`, `web-app-keycloak` with the front proxy, and a three-node swarm.
- [ ] The nightly rotation deploys three further apps with the full stack, so that the live proof of each app is at most two months old, and its log holds the line with app and finding.
- [ ] A Playwright spec signs in as analyst, opens an app from the first page, follows a finding to its log line and saves a search.
- [ ] A Playwright spec shows that the auditor can change nothing and that `biber` is refused.
- [ ] Every role touched by a part is deployed green on the commit that is merged, in each mode the role supports, and the pull request page shows it.
- [ ] A ticked criterion of this requirement links the CI job that proves it.

## Delivery

One part is one pull request of at most 100 files without translation catalogs, unless its row says more. Parts that run at the same time never edit the same file.

| Part | Content | Paths | Needs |
| --- | --- | --- | --- |
| A1 | Pinned packages, check of the signing key, hashes for pip | `utils/packages/`, `plugins/action/package_install.py`, `roles/sys-pip-install/` | nothing |
| A2 | Swarm diagnosis with journal lines, stricter template checks | `roles/sys-svc-compose/`, `plugins/lookup/compose_volumes.py` | nothing |
| A3 | File-only apps to stdout, access logs without query strings, failed sign-ins visible; one pull request per group of four apps | the nine named roles and each role whose failed sign-in is missing in journald | nothing |
| A4 | Proxy line with app and attack class, onion mark | `roles/sys-front-tls/`, `roles/sys-svc-webserver-core/`, `roles/svc-prx-openresty/` | nothing |
| A5 | Role contract, tier lint, generated table; one pull request for the lint with a list of open roles, then two that fill in the roles and empty the list, proven by one full CI run | `meta/services.yml` of all `web-*` and `svc-*` roles, `tests/lint/`, `utils/roles/applications/wazuh/` | A3, A4, A6 |
| A6 | Keycloak events to stdout, with the app behind each sign-in | `roles/web-app-keycloak/` | nothing |
| W | Wazuh 5.0.0 | #4753 | done, merged 2026-12-24 |
| B1 | Agent on every watched host, transport, keys, certificates and their renewal, removal, return to an older version, nothing installed or run without Wazuh in the inventory | `roles/sys-svc-wazuh-agent/`, `utils/roles/applications/wazuh/`, `tasks/stages/02_server.yml`, `roles/web-app-wazuh/` (agent port, certificates, registration) | A1, A5 |
| B2 | Shared integration, app field, redaction, journal filter that reads only the first part of a split line (`CONTAINER_PARTIAL_ORDINAL`), `profile` per app with its override in the inventory, marker probe, check outside Wazuh | `roles/web-app-wazuh/` (integration, probe), `roles/sys-ctl-hlth-wazuh-agent/`, `plugins/lookup/wazuh_ruleset.py` | B1 |
| B3 | Loader for `files/wazuh/` of every role with its monitors, monitor budget, lint for titles and runbooks, shared detection, container events, vulnerability findings, OWASP map, pilot rules | `roles/web-app-wazuh/files/wazuh/`, `roles/sys-svc-wazuh-agent/`, `roles/sys-ctl-hlth-runtime/`, `roles/web-app-pixelfed/files/wazuh/` | B2 |
| T | Shared rule test over recorded log lines, lint against Docker fields, full variants, nightly rotation | `.github/workflows/`, `tests/`, `scripts/tests/` | B3 |
| B4 | Notification channels, messages through Alertmanager, exceptions, silence during a deploy | `roles/web-app-wazuh/` without `files/wazuh/` (channels, exceptions), `roles/web-app-prometheus/` | B3 |
| B5 | Dashboards, access rights, alert history, runbooks collected in the documentation, restore page, tile state | `roles/web-app-wazuh/` (saved objects, roles), `roles/web-app-docs/`, `roles/web-app-dashboard/` | B4 |
| B6 | Host sources, file integrity, firewall log with its port scan monitor, deploy marks | `roles/sys-svc-wazuh-agent/`, `roles/svc-net-firewall/`, `roles/web-app-wazuh/files/wazuh/` | B3 |
| B7 | Budget per app, 24-hour outage, reboot, loss measurement | `roles/sys-svc-wazuh-agent/`, `roles/sys-svc-journalctl/` | B6 |
| B8 | Retention, shards, disk watermark, masking, directory account, audit log of Wazuh, 4.x backup, restore with one command, `ulimits`, the documentation page on privacy | `roles/web-app-wazuh/` | B5, B6 |
| B9 | Optional blocking, off by default: request from a counting alert, limit on the host, reliable visitor address | `roles/sys-svc-wazuh-agent/`, `roles/web-app-wazuh/` (blocking), `roles/sys-svc-proxy/` | B7, B8 |
| B10 | Measured size, refusal of a host that is too small, settings with label and range | `roles/web-app-wazuh/meta/` | B9 |
| B11 | Switches, settings and cost in the shop | the GUI repository | B10, L |
| L | Public privacy page beside the imprint in `web-svc-legal` and the warning when it is missing, as its own pull request | `roles/web-svc-legal/`, `roles/web-svc-html/tests/`, `roles/web-app-wazuh/tasks/` | B9 |
| C1 to C5 | Own rules, one part per group of the tier 2 table | `roles/<role>/files/wazuh/` of the group | T |
| D | Every target proven and shown, #1231 closed | `docs/requirements/`, the generated table | all |

A1, A2, A3, A4 and A6 start as soon as this requirement is approved. C1 to C5 run side by side.

## Not in This Requirement

- Locking user accounts automatically, isolating a host or deleting a file. Blocking stops at network addresses.
- A filtered dashboard for app owners.
- Source integrity of Git repositories (section G of 059 on the branch of #1231).
- Agents on workstations, on Arch Linux and on the nodes of a Kubernetes cluster.

## Cross-linking

- First implementation: [PR #1231](https://github.com/infinito-nexus/core/pull/1231).
- Wazuh 5: [PR #4753](https://github.com/infinito-nexus/core/pull/4753).
- Logging contract: [060](060-grafana-full-logs.md).
- Vulnerability scan: [070](070-hlth-runtime-vulnerability-engines.md).
