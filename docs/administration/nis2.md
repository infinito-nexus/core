# NIS 2 📋

This page helps you with the work for an audit against NIS 2 and replaces no audit.
NIS 2 is a law of the European Union on the security of IT systems in certain companies, and this page does not judge whether it binds yours.
It is no legal advice, and it does not say whether you meet the law.
It sets each demand beside what Infinito.Nexus does for it, what stays with you and where the proof is.
The same work for ISO 27001 with IT-Grundschutz is in [iso27001.md](iso27001.md).

## How to Read the Table 🚦

| State | Meaning | What you can answer |
|---|---|---|
| covered | The platform does the technical part in full, and a test or command in this repository proves it. | Yes, when the role runs on your server and your part is done. |
| partly | The platform does only some of the technical part, or no test proves all of it. | Partly, with what you do yourself. |
| customer's own work | It needs people, rules or contracts, which no software delivers. | Yes only with your own paper, contract or record. |
| missing | Software could do it, and the platform does not. | No, or your own solution. |

- A state speaks only about the software and never means that you meet the demand.
- A row is true only for a server that has the role named in it.
- No test shows that a timer starts its job at the fixed time, so a row that promises work at fixed times says partly.
- A test shows what the software does on a test system, not how your own server is set up.
- The entry `lifecycle` in the `meta/services.yml` of a role says how mature the role is, and [lifecycle.yml](../../meta/lifecycle.yml) explains the words.
- If your audit needs more detail on a row, ask through the private way in [SECURITY.md](../../SECURITY.md).
- "Art." is an article of the directive, "§" is a paragraph of the German law, see [Sources](#sources-).

## Words 📖

| Word | Meaning |
|---|---|
| role | The part of the platform that sets up one program. |
| inventory | The list of what each server runs, with its settings. |
| deploy | To install or update a server with the platform. |
| container | A closed box in which a program runs; an image is the file it starts from. |
| swarm | A group of servers that run the programs together. |
| timer | It starts a job at fixed times. |
| drill | A test that does the whole job on a test server. |
| vault password | It opens the encrypted passwords and keys in the inventory. |
| Keycloak | The program where users sign in. |
| BSI | The German federal office for information security. |
| IT-Grundschutz | The catalogue of security rules of the BSI. |

## Demands 📑

The table names Articles 20, 21 and 23 and the matching German rules, and it is not complete.
No row gives you a plain yes: each demand of the law is wide, so a part of it stays with you or has no proof yet.
The directive asks for encryption, several factors at the sign-in, protected voice, video and text, and emergency channels where appropriate.
The German law has this limit only for the emergency channels, and it weighs all measures by risk, size and cost, so write down each decision.

| Demand | State | What the platform does | Your part | Where | Proof |
|---|---|---|---|---|---|
| **Management duties.** The management approves the measures, watches over them and answers for them. Art. 20(1); in Germany it carries them out and watches over them, § 38(1) and (2) | customer's own work | Nothing. | Let the management sign the list of measures, and report to it at fixed dates. | None | None |
| **Management training.** The management takes part in training. Art. 20(2), § 38(3) | customer's own work | Nothing. | Book the training and keep the proof of attendance. | None | None |
| **Risk-based measures.** The measures fit the risk, the size and the cost, and they are written down. Art. 21(1), § 30(1) | customer's own work | The settings of a server lie in inventory files, which you can keep under version control. | Write down why each measure fits your risk, and keep the inventory in a private repository of your own, without the file with the vault password. | [deploy.md](deploy.md) | None |
| **Security policy and risk analysis.** Rules for risk analysis and for information security exist. Art. 21(2)(a), § 30(2) Nr. 1 | customer's own work | A wiki such as XWiki can hold the documents. | Write the rules, let the management approve them, and review them at fixed dates. | [web-app-xwiki](../../roles/web-app-xwiki/README.md) | None |
| **Monitoring and alarms.** Faults and incidents are noticed. Art. 21(2)(b), § 30(2) Nr. 2 | partly | Timers check containers, web pages, disk space and the log of the server at fixed times, and a failed check sends a mail to the administrator. Each check and the mail have a test, the container check only for a swarm. | Compare the times with your needs, let alarms arrive on two ways that do not share a server, watch the server from outside too, and trigger a test alarm at fixed dates. | [sys-ctl-hlth-container](../../roles/sys-ctl-hlth-container/README.md), [sys-ctl-hlth-webserver](../../roles/sys-ctl-hlth-webserver/README.md), [sys-ctl-alm-email](../../roles/sys-ctl-alm-email/README.md), [07_schedule.yml](../../group_vars/all/07_schedule.yml) | [web page check test](../../roles/sys-ctl-hlth-webserver/tests/unit/python/files/test_script.py), [disk space check test](../../roles/sys-ctl-hlth-disc-space/tests/unit/python/files/test_script.py), [log check test](../../roles/sys-ctl-hlth-journalctl/tests/unit/python/files/test_script.py), [container check test](../../roles/sys-ctl-hlth-container/tests/integration/python/files/test_script.py), [alarm mail test](../../roles/sys-ctl-alm-email/tests/integration/python/templates/test_script.py) |
| **Logging.** Logs make an incident traceable. Art. 21(2)(b), § 30(2) Nr. 2 | partly | Each server keeps its log on disk for a time that you can set. Loki, a store for logs, and Grafana, which shows them, gather the logs in one place once you deploy them. | Decide how long you need logs, set that time, and deploy Loki. | [sys-svc-journalctl](../../roles/sys-svc-journalctl/README.md), [web-svc-loki](../../roles/web-svc-loki/README.md) | [server log settings test](../../roles/sys-svc-journalctl/tests/unit/python/templates/test_journald_conf.py), [Loki drill](../../roles/web-svc-loki/tests/e2e/cli/test.sh) |
| **Incident handling.** Incidents are worked through and recorded. Art. 21(2)(b), § 30(2) Nr. 2 | partly | Zammad, a ticket system, can keep one ticket for each incident. It comes without a queue for incidents, and the alarms do not reach it. | Write down who decides, who acts and who speaks, and practise it. | [web-app-zammad](../../roles/web-app-zammad/README.md) | [Zammad ticket test](../../roles/web-app-zammad/tests/e2e/playwright/test-rest-api-ticket-create.js) |
| **Informing your customers.** The recipients of your services are told without delay about a serious incident or threat that can reach them, where it is appropriate. Art. 23(1) and (2); in Germany the BSI can order the first, and the second binds only the sectors in § 35(2) | customer's own work | Nothing. | Keep a list of the people to tell, and a text ready. | None | None |
| **Incident reporting.** A serious incident is reported without delay, at the latest 24 hours after you learn of it. A fuller report follows at the latest 72 hours after you learn of it, and a final one at most one month after the second. Art. 23(4), § 32(1) and (2) | customer's own work | Nothing. | Keep the reporting way, the names and the deputies ready, also outside the platform. When the incident still goes on after that month, send a progress report first. In Germany the report goes to the joint reporting office of the BSI and the federal office for civil protection. | None | None |
| **Backup.** Backups are made. Art. 21(2)(c), § 30(2) Nr. 3 | partly | Every night the backup role saves the stored files of the applications and a copy of each MariaDB and PostgreSQL database that a role registers. Another role saves the certificates and keys of the server. Files that a role marks as not worth saving are left out, and the drill does not count single databases. | Put the backup roles into the inventory, and make sure that the [update report](../../playbooks/update/README.md) has a line for the backup of each server. | [svc-bkp-volume-2-local](../../roles/svc-bkp-volume-2-local/README.md), [svc-bkp-secrets-2-local](../../roles/svc-bkp-secrets-2-local/README.md), [07_schedule.yml](../../group_vars/all/07_schedule.yml) | [backup drill](../../roles/svc-bkp-volume-2-local/tests/e2e/cli/test.sh), [backup check test](../../roles/svc-bkp-volume-2-local/tests/integration/python/files/test_verify_backup.py), [backup drill with several servers](../../scripts/tests/deploy/swarm/routine/backup/base.sh) |
| **Recovery, tested backup.** Data can be restored. Art. 21(2)(c), § 30(2) Nr. 3 | partly | Commands restore files and databases. On a single server the drill deletes the stored files of the applications, restores them, loads the databases back into the running database server, and finds its test data again. In a swarm no drill loads a database back. | Keep the inventory and the vault password apart from the server. Practise on a spare server at fixed dates: deploy first, then restore, and write down how long it takes. Say yes to a tested backup only after that. | [restore commands](../../cli/administration/recover/README.md), [backup.md](../architecture/backup.md) | [restore drill](../../roles/svc-bkp-volume-2-local/tests/e2e/cli/restore_cycle.sh), [restore command test](../../tests/unit/python/cli/administration/recover/test_full.py) |
| **Off-site backup.** A copy of the backups lies on a second machine. Art. 21(2)(c), § 30(2) Nr. 3 | partly | A second server fetches the newest backup each night through an account that may only read the backup folder, once you name that server. Another role copies the backups to an external disk that is connected. | Name the second server in the inventory, put it in another building, and connect an encrypted disk at fixed dates. | [svc-bkp-remote-2-local](../../roles/svc-bkp-remote-2-local/README.md), [svc-bkp-local-2-device](../../roles/svc-bkp-local-2-device/README.md) | [read-only access test](../../roles/svc-bkp-remote-2-local/tests/integration/python/test_rsync_sender.py), [backup drill with several servers](../../scripts/tests/deploy/swarm/routine/backup/base.sh) |
| **Business continuity.** Work goes on when a server fails. Art. 21(2)(c), § 30(2) Nr. 3 | partly | Several servers can work together as a swarm. The applications then move to another server when you take one out of service. The drill covers a planned stop. | Decide how long you can work without each application, and plan for the loss of each server. | [svc-swarm-node](../../roles/svc-swarm-node/README.md) | [planned stop drill](../../scripts/tests/deploy/swarm/routine/06_drain_worker.sh), [state after the stop](../../scripts/tests/deploy/swarm/routine/07_assert_state.sh) |
| **Crisis management.** A plan for a crisis exists. Art. 21(2)(c), § 30(2) Nr. 3 | customer's own work | The backup page describes the restore steps, which you can take over into the plan. | Write the plan with duties, phone numbers and the order of the restart, and practise it. | [backup.md](../architecture/backup.md) | None |
| **Supply chain, contracts.** Suppliers are chosen with care and bound by contract. Art. 21(2)(d) and (3), § 30(2) Nr. 4 | customer's own work | Each role names the licence of its software. | Rate your hosting provider and each other supplier, and put security duties into the contracts. | [licenses.yml](../../meta/licenses.yml) | None |
| **Supply chain, software.** Delivered software is known and kept current. Art. 21(2)(d), § 30(2) Nr. 4 | partly | A test fails when a version number in a role is neither watched for updates nor excluded on purpose. A release comes without a parts list (SBOM). | Follow the releases, and list the roles you use as supplied software. | [cron-update.yml](../../.github/workflows/cron-update.yml), [image copy command](../../cli/contributing/mirror/README.md) | [watched versions test](../../tests/lint/repository/test_version_pins_are_watched.py) |
| **Secure development.** Software is tested before it ships. Art. 21(2)(e), § 30(2) Nr. 5 | partly | The project runs its test suites and scans its code for weaknesses. A failed run warns the maintainers, who decide what follows. | Try each update on a test server of your own first. | [call-orchestrator.yml](../../.github/workflows/call-orchestrator.yml), [branch rules](../contributing/tools/github/branch/security.md) | [pipeline coverage test](../../tests/integration/meta/workflows/test_test_matrix_covers_make_test.py), [code scan coverage test](../../tests/integration/meta/workflows/test_security_coverage.py) |
| **Vulnerability scan.** Known weaknesses are found. Art. 21(2)(e), § 30(2) Nr. 5 | partly | Each server with containers scans its own packages and the images of its running containers once a day and at the end of a deploy. A critical weakness that has a fix raises an alarm and a high one gives a warning, unless the project has accepted it with a reason and an end date. Weaknesses without a fix are not in the report. | Read the report with the accepted findings, decide on each, and follow the warnings of the BSI for what the scan leaves out. | [sys-ctl-hlth-runtime](../../roles/sys-ctl-hlth-runtime/README.md) | [weakness scan test](../../roles/sys-ctl-hlth-runtime/tests/unit/python/files/test_script.py), [accepted weaknesses test](../../tests/lint/ansible/services/test_cve_suppressions.py) |
| **Patch management.** Updates are installed without delay. Art. 21(2)(e), § 30(2) Nr. 5 | partly | A deploy updates the packages of the server, the container engine and the images. Only the update of the container engine has a test of its own. | Take over the newest release of the platform and deploy it, on fixed dates and at once after a critical finding, and restart the server after each update of its kernel, the core of the system. | [update](../../roles/update/README.md), [sys-svc-container](../../roles/sys-svc-container/README.md) | [engine update test](../../roles/sys-svc-container/tests/integration/python/files/test_reconcile_runtime.py) |
| **Vulnerability disclosure.** Weaknesses can be reported and are made public in an agreed way. Art. 21(2)(e), § 30(2) Nr. 5 | partly | The project takes private reports. It names no time for an answer. | Name a contact for weaknesses in your own services. | [SECURITY.md](../../SECURITY.md) | None |
| **Effectiveness.** The measures are checked for their effect. Art. 21(2)(f), § 30(2) Nr. 6 | partly | The update report compares a server with the code, and names old backups, certificates near their end and full disks. | Do internal audits at fixed dates, and write down what you changed after them. | [update report](../../playbooks/update/README.md) | [update report test](../../tests/unit/python/plugins/filter/update/test_check.py) |
| **Corrections.** A measure that falls short is put right without delay. Art. 21(4) | customer's own work | Nothing. | Keep a list of open points with a person and a date for each. | None | None |
| **Malware protection.** Malware is stopped, as part of basic hygiene. Art. 21(2)(g), § 30(1) | partly | The mail server Stalwart hands mail to ClamAV, a virus scanner. | Protect the computers of the staff, check regularly that the scanner runs, and test it with a harmless test file. | [web-app-stalwart](../../roles/web-app-stalwart/README.md) | None |
| **Passwords and keys.** Passwords and keys are strong. Art. 21(2)(g) and (h), § 30(1) and (2) Nr. 8 | partly | The inventory command creates passwords and keys and stores them encrypted with Ansible Vault. Another command replaces them, except the keys that encrypt stored data. | Keep the created values and the vault password safe, and replace them at fixed dates. | [value_generator.py](../../utils/manager/value_generator.py), [deploy.md](deploy.md) | [account password test](../../tests/unit/python/cli/administration/inventory/provision/test_users_generator.py), [vault test](../../tests/unit/python/cli/administration/inventory/credentials/test_vault.py), [secret reset test](../../tests/unit/python/cli/administration/inventory/provision/test_reset.py) |
| **Security training.** The staff is trained in security. Art. 21(2)(g), § 30(2) Nr. 7 | customer's own work | Moodle, a learning platform, can carry courses. It comes without a course on security. | Choose the content, train everyone each year, and keep the proof of attendance. | [web-app-moodle](../../roles/web-app-moodle/README.md) | None |
| **Cryptography rules.** Rules say which cryptography is allowed. Art. 21(2)(h), § 30(2) Nr. 8 | customer's own work | Nothing. | Write down which methods and key lengths you allow, and who holds the keys. | None | None |
| **Encryption in transit.** Data is encrypted on its way. Art. 21(2)(h), § 30(2) Nr. 8 | partly | Public pages use TLS 1.2 or 1.3 with certificates from Let's Encrypt, and tell browsers to stay on HTTPS. In a swarm the networks between the servers are encrypted. The TLS versions and the renewal of the certificates have no test. | Test your domains from outside with a TLS checker, and watch the end dates of the certificates. | [sys-front-tls](../../roles/sys-front-tls/README.md), [18_swarm.yml](../../group_vars/all/18_swarm.yml) | [HTTPS rule test](../../roles/sys-front-tls/tests/unit/python/templates/test_nginx_ssl_header.py), [network encryption test](../../roles/web-app-stalwart/tests/unit/python/test_mail_network.py) |
| **Encryption at rest.** Stored data is encrypted. Art. 21(2)(h), § 30(2) Nr. 8 | partly | The encryption of the disks is set up before the platform comes, and its guide for administrators asks for it. The restore can open an encrypted backup disk. | Set up the encryption of the disks before the first deploy, and keep the keys in another place. | [administrator.md](../security/administrator.md), [svc-bkp-local-2-device](../../roles/svc-bkp-local-2-device/README.md) | [backup drill with several servers](../../scripts/tests/deploy/swarm/routine/backup/base.sh), [restore scripts test](../../tests/unit/python/utils/recovery/test_role_recover_scripts.py) |
| **Staff security.** The staff is checked, instructed, and leaves in an orderly way. Art. 21(2)(i), § 30(2) Nr. 9 | customer's own work | Nothing. | Agree on steps for entry, change and exit with the personnel department. | None | None |
| **Access control, administrator rights.** Each person gets only the rights the work needs. Art. 21(2)(i), § 30(2) Nr. 9 | partly | The group of a person in Keycloak decides what they may do. A signed-in user can ask for a right with a reason, and an approver grants it. No list shows all rights of all applications. Only some applications have a test that refuses a person outside the group. | Decide who needs which group, and review all groups at fixed dates. | [rbac.md](configuration/rbac.md), [web-svc-access-request](../../roles/web-svc-access-request/README.md) | [Keycloak console test](../../roles/web-app-keycloak/tests/e2e/playwright/test-console-rbac.js), [EspoCRM rights test](../../roles/web-app-espocrm/tests/e2e/playwright/test-rbac.js), [access request test](../../roles/web-svc-access-request/tests/e2e/playwright/test-request-flow.js) |
| **Offboarding.** Rights end when a person leaves. Art. 21(2)(i), § 30(2) Nr. 9 | partly | The time depends on the application: a sync job passes a changed group on within minutes, others take it over at the next sign-in or deploy. No command shuts a person out of everything at once. | Take the person out of the inventory and the directory on the last day, check each application, and record the result. | [sys-ctl-mtn-rbac-sync](../../roles/sys-ctl-mtn-rbac-sync/README.md), [rbac.md](configuration/rbac.md) | [group sync test](../../roles/sys-ctl-mtn-rbac-sync/tests/unit/python/files/test_script.py) |
| **Asset management.** The assets are known and managed. Art. 21(2)(i), § 30(2) Nr. 9 | partly | The update report lists the system, containers, images, stores and networks of each server. Snipe-IT, an asset register, can hold the list, and nothing fills it by itself. | Keep the register up to date, with laptops, phones and contracts. | [update report](../../playbooks/update/README.md), [web-app-snipe-it](../../roles/web-app-snipe-it/README.md) | [Snipe-IT rights test](../../roles/web-app-snipe-it/tests/e2e/playwright/test-rbac.js) |
| **Multi-factor authentication (MFA).** The sign-in needs more than one factor. Art. 21(2)(j), § 30(2) Nr. 10 | partly | Keycloak asks for a one-time code as second factor, which new users set up at their first sign-in. Some applications have a second factor of their own. The tests check the settings, not the sign-in itself. | Write down which accounts need a second factor, and keep a proof that each of them has one. | [web-app-keycloak](../../roles/web-app-keycloak/README.md) | [second factor setting test](../../roles/web-app-keycloak/tests/unit/python/templates/test_realm_import_json.py), [second factor test](../../tests/unit/python/roles/test_second_factor_enforcement.py) |
| **Secure communication.** Voice, video and text are protected. Art. 21(2)(j), § 30(2) Nr. 10 | partly | Matrix for chat and Jitsi for video run on your own server. The tests show that a message arrives and that a user joins a meeting after the sign-in, not how the content is encrypted. | Tell the staff which channel is meant for confidential matters. | [web-app-matrix](../../roles/web-app-matrix/README.md), [web-app-jitsi](../../roles/web-app-jitsi/README.md) | [Matrix message test](../../roles/web-app-matrix/tests/e2e/playwright/test-dm-admin-biber.js), [Jitsi meeting test](../../roles/web-app-jitsi/tests/e2e/playwright/test-login-biber.js) |
| **Emergency communication.** A protected channel for emergencies exists. Art. 21(2)(j), § 30(2) Nr. 10 | partly | Matrix or Jitsi can be this channel when you run them on a server apart from the platform. No ready setup for that exists. | Set up a protected chat or call service that works without the platform, and keep a phone list on paper as well. | [web-app-matrix](../../roles/web-app-matrix/README.md), [web-app-jitsi](../../roles/web-app-jitsi/README.md) | None |
| **Registration.** The company is registered with the BSI at the latest three months after it first falls under the law, and changes are reported without delay, at the latest two weeks after you learn of them. § 33(1) and (5) | customer's own work | Nothing. | Register, and name who reports changes. | None | None |
| **Attack detection.** Operators of critical installations use systems that detect attacks. § 31 | partly | Wazuh, a system for attack detection, brings the server for it. The role does not connect the other servers to it. | Find out whether § 31 applies to you, connect each server, and write the rules that raise an alarm. | [web-app-wazuh](../../roles/web-app-wazuh/README.md) | None |
| **Proof to the authority.** Operators of critical installations prove their measures every three years. § 39(1) | customer's own work | Nothing. | Plan the audit, and collect the evidence during the year. | None | None |

## What Is Missing 🧩

Most of these gaps belong to rows that say partly.
They are sorted by how often a customer would fail because of them.
The order and the third column are an estimate from the wording of the demands, not a count of real audits.
The size is the work for the project, not for you: small means days, medium means weeks, large means months.
The letter H marks a requirement of IT-Grundschutz for a higher need of protection.

| # | Gap | Why it matters in an audit | NIS 2 | IT-Grundschutz | Size |
|---|---|---|---|---|---|
| 1 | Templates for the written rules: security policy, risk analysis, incident process, backup plan, emergency plan | An audit asks for the papers first, and each customer starts with an empty page. | Art. 21(2)(a), (b), (c) | ISMS.1.A3, CON.3.A4, DER.2.1.A2, DER.4.A1 | medium |
| 2 | A report which account signs in with which factor | An audit asks for a proof for each account. | Art. 21(2)(j) | ORP.4.A10 | medium |
| 3 | A restore onto an empty server with the time it took, as a record | A restore that nobody wrote down proves little. | Art. 21(2)(c) | CON.3.A15 | medium |
| 4 | Updates of the server on a schedule | An audit asks for fixed dates that do not depend on a person. | Art. 21(2)(e) | OPS.1.1.3.A15 | medium |
| 5 | One list who holds which right in which application | Without it, a review of the rights takes a visit to each application. | Art. 21(2)(i) | ORP.4.A3 | medium |
| 6 | One command that shuts a person out of all applications | An audit asks how fast the rights of a person end. | Art. 21(2)(i) | ORP.4.A2 | medium |
| 7 | A register of assets that each deploy fills | A register kept by hand is out of date at the audit. | Art. 21(2)(i) | OPS.1.1.1.A6, APP.6.A9 | medium |
| 8 | A way from the alarms into a ticket with the reporting times of 24 and 72 hours | The time runs, and the ticket shows when the incident became known. | Art. 21(2)(b), Art. 23(4) | DER.1.A3, DER.2.1.A2 | medium |
| 9 | A test that the timers for backup, scan and checks start their work | Many demands ask for regular work, and only a test of the timers proves that it happens. | Art. 21(2)(b), (c), (e) | CON.3.A5, OPS.1.1.1.A20 | small |
| 10 | A drill that counts each database in the backup, and that loads databases back in a swarm too | The proof of the backup ends at the database server and at the single server. | Art. 21(2)(c) | CON.3.A15, APP.4.3.A9 | medium |
| 11 | A proof that the central logs work on each kind of server | An audit asks whether the logs of all servers arrive. | Art. 21(2)(b) | OPS.1.1.5.A6 | medium |
| 12 | Attack detection that connects each server to Wazuh and brings rules | An audit asks which servers are watched. | Art. 21(2)(b), § 31 | DER.1.A9 | large |
| 13 | A test for the malware scan, and a product with support for companies | IT-Grundschutz allows only such products. | Art. 21(2)(g) | OPS.1.1.4.A3 | medium |
| 14 | A drill for the loss of each kind of server in a swarm, and a setup that passes it | An audit asks what happens when a server fails. | Art. 21(2)(c) | SYS.1.1.A28 (H), SYS.1.6.A25 (H) | large |
| 15 | A release that starts only after a green run of all tests | The proof that software is tested then belongs to each release. | Art. 21(2)(e) | CON.8.A7 | small |
| 16 | A parts list (SBOM) with each release | It shows what was delivered. | Art. 21(2)(d) | None | small |
| 17 | MTA-STS and DANE for the mail server | IT-Grundschutz names both. | Art. 21(2)(h) | APP.5.3.A9 | medium |
| 18 | A time source that the platform sets on each server | The clocks of the logs have to agree. | Art. 21(2)(b) | OPS.1.1.5.A4 | small |
| 19 | A file that links each demand to its proofs, a command that lists them, and a test that keeps both right | This page has to be checked by hand after each change. | Art. 21(2)(f) | None | medium |

## Run a Proof 🧪

Each link under "Proof" leads to a file.
Run it from the root of a checkout of this repository, with the name of that file:

| Folder in the path of the file | Command |
|---|---|
| `tests/unit/python` | `make test-unit-python ledger=off INFINITO_TEST_PATTERN=<file>` |
| `tests/integration` | `make test-integration ledger=off INFINITO_TEST_PATTERN=<file>` |
| `tests/lint` | `make test-lint ledger=off INFINITO_TEST_PATTERN=<file>` |
| `tests/e2e`, `scripts/tests/deploy` | A deploy to a test system runs it, see [testing.md](../contributing/actions/testing.md). |

`git log` shows each change of the project with author, date and reason.
You can also give the auditor the link to the file.
With `ledger=off` a test runs even when it passed before.
Several tests share a name such as `test_script.py`, and the command then runs all of them.
No command lists the proofs of one demand, because no file of the project links demands to tests.

## Sources 📚

All sources were opened on 2026-12-24.

| Short name | Source | Version |
|---|---|---|
| Art. | [Directive (EU) 2022/2555](https://publications.europa.eu/resource/cellar/9b84d482-85bd-11ed-9887-01aa75ed71a1.0006.03/DOC_1) of the European Union, from its Publications Office | 14 December 2022, OJ L 333, 27.12.2022, p. 80, without later corrections |
| § | [BSI-Gesetz](https://www.gesetze-im-internet.de/bsig_2025/__30.html) of Germany, the law that carries out the directive | 2 December 2025, BGBl. 2025 I Nr. 301, last changed by BGBl. 2026 I Nr. 364 |

- Other member states have laws of their own, which this page leaves out.
- § 28 says which companies the German law binds.
- For some providers, for example for cloud, data centre and managed services, the EU has set more detailed rules under Art. 21(5), and § 30(3) puts them first; this page leaves them out.
