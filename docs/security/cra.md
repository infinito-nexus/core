# Cyber Resilience Act 🇪🇺

This page shows where Infinito.Nexus stands on the European Cyber Resilience Act, Regulation (EU) 2024/2847.
It lists each duty that touches a software project, what the project does today, the file that proves it, and what is missing.
It is not legal advice, and it does not claim that the project fulfils the act.
It does not say either that the act applies to the project.
The word missing means that the repository shows no proof, not that a duty is broken.
The repository was read for this page on 24 December 2026.

## In Short 📌

- The role of the project under the act is open, and a lawyer has to answer it.
- If the project is a maker ("manufacturer" in the act), the duties to report already apply, and a plan for them exists as a proposal only.
- All other duties start on 11 December 2027 at the earliest.
- What is missing most is listed under [Larger Gaps](#larger-gaps-).

## Dates 📅

| Date | What starts to apply | Article |
|---|---|---|
| 10 December 2024 | The act is in force. | 71(1) |
| 11 June 2026 | The rules for bodies that check products. | 71(2), 35 to 51 |
| 11 September 2026 | Makers report exploited vulnerabilities and severe incidents, also for products from before that date. | 71(2), 69(3), 14 |
| 11 December 2027 | All other duties, and the reports of open source stewards. | 71(2), 24(3) |

Unless a section says otherwise, its duties apply from the last of these dates.
A product placed on the market before that date is covered only when it is substantially modified from that date on, except for the reports of Article 14 (Article 69(2) and (3)).
The Commission proposed the Digital Omnibus in November 2025, and its page of 5 November 2026 still calls it a proposal.
The text of that proposal did not open for this page, so it is not checked whether it would change a date above.

## Role of the Project ⚖️

Which role the project has is an open question for a lawyer.
This page gives each reading and does not choose one.

| Role | The reading fits when | What it would mean |
|---|---|---|
| Maker ("manufacturer"), Article 3(13) | A person or a company develops the software, or has it developed, and supplies it under their own name in the course of a commercial activity, for a price or free of charge (Article 3(22)). Possible signs of such an activity are a price, paid support beyond the costs, or money earned with other services (recital 15). | All duties on this page except those of a steward. Fines reach 15 million euros, or 2.5 % of the worldwide yearly turnover of an undertaking if that is more (Article 64(2)). A micro or small enterprise pays no fine for a late 24-hour warning (Article 64(10)(a)). |
| Open source steward, Article 3(14) | The software is free and open source, it is meant for commercial activities, and a legal person gives it lasting support without placing it on the market itself. | Only the duties of Article 24: a security policy, cooperation with the authorities, and some of the reports. No fines (Article 64(10)(b)). |
| Outside of the act | The software is not supplied in the course of a commercial activity, and nobody is a steward for it. | No duty. A report to the authorities is voluntary (Article 15). Whoever builds the software into a product of their own must check it with care (Article 13(5)). |

Whoever passes on products of others in the course of a commercial activity can also be a distributor (Article 3(17), recital 20).
This question concerns the public mirror of the images of others.

These facts decide between the readings:

| Fact | Why it matters | File |
|---|---|---|
| The licence forbids commercial use and the redistribution of modified versions without permission. | Open source software in the sense of Article 3(48) needs a licence with all rights to use, modify and redistribute. Without it, the steward role and the relief for open source software in recital 18 are both in doubt. | [LICENSE.md](../../LICENSE.md) |
| Commercial use is possible with written permission. | Money for such a permission would speak for the maker role. The repository does not say whether anybody pays. | [LICENSE.md](../../LICENSE.md) |
| The copyright holder is a natural person, and the repository names no legal person behind the project. | Only a legal person can be a steward. A natural person can be a maker. | [LICENSE.md](../../LICENSE.md) |
| A professional setup is offered beside the software. | If the software counts as open source, a separate paid service does not make a maker on its own, but a payment for the software itself does (Commission guidance, 55 to 57). If it does not count as open source, paid support beyond the costs can be a sign of a commercial activity (recital 15). | [SUPPORT.md](../../SUPPORT.md) |
| The project asks for donations. | If the software counts as open source, donations alone are unlikely to make a maker as long as access does not depend on them (Commission guidance, 60 to 62). If it does not, donations beyond the costs can be a sign of a commercial activity, unless nobody intends a profit (recital 15). | [README.md](../../README.md) |
| The source is free of charge, and the repository names no price for it. | Without other earnings this speaks for the reading outside of the act (recitals 15 and 18). | [LICENSE.md](../../LICENSE.md) |
| An online service with sign-up runs on the software, and there is a contact for investors. | Software through which its maker earns money with other services can count as commercial (recital 15). The repository does not say whether the service earns money. | [README.md](../../README.md), [SUPPORT.md](../../SUPPORT.md) |
| The project publishes images of its own, and a public mirror of the images of others that it made for its CI. | Each published item can be a product with a role of its own (Commission guidance, 72 to 74). | [release.md](../contributing/actions/release.md), [mirror.md](../contributing/artefact/image/mirror.md) |
| The licence says that the project neither contains nor distributes the software it deploys. | It decides what the product is. In the narrow reading the product is the code of the project only. In the wide reading the pinned images of others are parts of it. | [LICENSE.md](../../LICENSE.md) |

The tables below follow the wide reading of the product, because it shows more gaps.

## Reports to the Authorities 📣

These duties apply to a maker since 11 September 2026, also for releases without support (Commission guidance, 210).

| Duty | What the project does today | Proof | What is missing |
|---|---|---|---|
| Report an exploited vulnerability on the reporting platform of the EU without delay: a warning within 24 hours at the latest, details within 72 hours, a final report within 14 days after a fix or workaround is available, and a report in between on request (Article 14(1), (2) and (6)). | A plan exists as a proposal. | [exploited-vulnerability.md](exploited-vulnerability.md) | People for the roles of the plan, access to the platform, a rehearsal. |
| Report a severe incident in the same way, with a final report within one month after the details (Article 14(3) to (6)). | The same proposal has a section on it. | [exploited-vulnerability.md](exploited-vulnerability.md) | A list of the systems that count, such as the build and the registry. |
| Tell the affected users, and all users where that fits, what happened and what they can do (Article 14(8)). | The changelog lists the changes of a release. | [CHANGELOG.md](../../CHANGELOG.md) | A channel that reaches the operators of an installation. |

## Handling of Vulnerabilities 🩹

These duties apply to a maker for the whole support period (Article 13(8), Annex I Part II).

| Duty | What the project does today | Proof | What is missing |
|---|---|---|---|
| Know the parts of the product and keep a parts list (SBOM) that a machine can read (Annex I Part II (1)). | A scheduled scan builds a parts list of the upstream images that the project mirrors, and keeps it for the scan only. | [security scan](../../cli/contributing/security/README.md), [cron-images-mirror-all.yml](../../.github/workflows/cron-images-mirror-all.yml) | A parts list of the images that the project builds itself. |
| Fix vulnerabilities without delay, where possible apart from new features (Annex I Part II (2)). | Bots open pull requests that raise pinned versions. Fixes ship in normal releases. | [cron-update.yml](../../.github/workflows/cron-update.yml), [dependabot.yml](../../.github/dependabot.yml), [SECURITY.md](../../SECURITY.md) | A target time for a fix, and releases that hold security fixes only. |
| Test and review the security of the product regularly (Annex I Part II (3)). | Code scanning runs in the CI. A supply chain score, the image scan and the fuzzing of one parser run on a schedule. | [cron-security-codeql.yml](../../.github/workflows/cron-security-codeql.yml), [cron-security-scorecard.yml](../../.github/workflows/cron-security-scorecard.yml), [cron-images-mirror-all.yml](../../.github/workflows/cron-images-mirror-all.yml), [cron-security-fuzz.yml](../../.github/workflows/cron-security-fuzz.yml) | A review by somebody from outside of the project. |
| Publish what was fixed, which versions are affected, how bad it is and what users do (Annex I Part II (4)). | The changelog lists the changes. | [CHANGELOG.md](../../CHANGELOG.md) | A security advisory for each fixed vulnerability in the code of the project. |
| Have a policy for reports and their publication, and follow it (Annex I Part II (5)). | The security policy asks for private reports and says what they contain. | [SECURITY.md](../../SECURITY.md) | Times that are in force, a rule for the publication, and a word on reporters who act in good faith. |
| Name a contact for reports (Annex I Part II (6)). | The security policy names the contacts. | [SECURITY.md](../../SECURITY.md) | A shared mailbox with a deputy. |
| Deliver updates in a secure way (Annex I Part II (7)). | A release puts its version tag on the images that the CI built for the tagged commit. The build tool adds a proof of origin to them by default. | [release.sh](../../scripts/image/release.sh), [push.sh](../../scripts/image/push.sh) | A signature on each image, and a check of it before an update. |
| Give security updates away without delay and without charge, with a message that says what to do (Annex I Part II (8)). | The source is public and free to use for non-commercial purposes. | [LICENSE.md](../../LICENSE.md) | The message for users. |
| Check the parts that come from others with care (Article 13(5)). | Images carry a declared version, and a moving tag needs a reason. A scan is described for each new image version. A finding is accepted only with a reason and an end date. | [testing.md](../contributing/actions/testing.md), [suppression.md](../contributing/actions/testing/suppression.md) | A described check for new packages and libraries. |
| Report a vulnerability in a part from others to its maker and share the fix (Article 13(6)). | A workaround names the upstream issue it waits for. | [upstream.md](../contributing/actions/testing/upstream.md) | A rule in force for vulnerabilities. The plan proposes a private report. |
| Keep a record of the known security facts of the product (Article 13(7)). | The scan keeps one issue per upstream image. GitHub keeps alerts for the code and its dependencies. | [security scan](../../cli/contributing/security/README.md), [repository.md](../contributing/tools/github/repository.md) | A written record that also holds what was decided and why. |

## Support Period and Information ℹ️

These duties apply to a maker.

| Duty | What the project does today | Proof | What is missing |
|---|---|---|---|
| Set a support period of at least five years, or less when the product is used for a shorter time (Article 13(8)). | Only the newest release gets fixes. | [SECURITY.md](../../SECURITY.md) | A period that is in force, and the reasons for it. |
| Keep fixing older versions, unless users can move to the newest one without charge and without additional costs (Article 13(10)). | A major release can break an existing inventory. Normal work on an update is no additional cost (Commission guidance, 130). | [release.md](../contributing/actions/release.md) | An answer whether the work for a major release is still normal. |
| Keep each security update available for at least ten years, or for the rest of the support period if that is longer (Article 13(9)). | The clean-up of the registry keeps every image with a version tag. | [cleanup.sh](../../scripts/image/cleanup.sh) | A time that is in force. |
| Warn users of old public versions about the risk of software without support (Article 13(11)). | The security policy warns of it. | [SECURITY.md](../../SECURITY.md) | The same warning where the old releases are offered. |
| Say which support users get, and with month and year when it ends (Article 13(19), Annex II (7)). | The support page lists the ways to get help. | [SUPPORT.md](../../SUPPORT.md) | An end date for each release. |
| Name one point of contact where users reach a person in the way they prefer (Article 13(17), Annex II (2)). | Two pages list contacts. | [SECURITY.md](../../SECURITY.md), [SUPPORT.md](../../SUPPORT.md) | A word which one is the single point of contact. |
| Give the name, the address and the contact of the maker (Article 13(16), Annex II (1)). | The licence names the copyright holder, the support page gives contacts. | [LICENSE.md](../../LICENSE.md), [SUPPORT.md](../../SUPPORT.md) | If there is a maker, a word who it is. |
| Mark each product so that it can be identified (Article 13(15), Annex II (3)). | Each release has a version number, and its images carry it as a tag. | [release.md](../contributing/actions/release.md) | A check whether the version number is enough. |
| Give users instructions for a safe setup, use and removal, and keep them online for at least ten years, or for the support period if that is longer (Article 13(18), Annex II (4), (5) and (8)). | There are guides for the installation, the deploy and the secure use. | [installation.md](../administration/installation.md), [Deploy Guide](../administration/deploy.md), [administrator.md](administrator.md), [user.md](user.md) | The known risks of the product, the safe removal, and a rule how long the guides stay. |
| Say where the parts list is, when users get one (Annex II (9)). | The security policy has a section for it. | [SECURITY.md](../../SECURITY.md) | The place, once parts lists are published. |

## Safe Product 🛡️

These duties apply to a maker, as far as the risk assessment of the product asks for them (Annex I Part I).

| Duty | What the project does today | Proof | What is missing |
|---|---|---|---|
| Write down the security risks of the product and keep the paper up to date (Article 13(2) to (4)). | Nothing. | missing | A risk assessment. |
| Ship without known exploitable vulnerabilities (Annex I Part I (2)(a)). | A scheduled scan checks the mirrored upstream images, a host that runs containers scans itself, and the rules for `main` ask for code scanning without high findings. | [cron-images-mirror-all.yml](../../.github/workflows/cron-images-mirror-all.yml), [runtime scan role](../../roles/sys-ctl-hlth-runtime/README.md), [branch rules](../contributing/tools/github/branch/security.md) | A check of the images that can stop a release. |
| Ship with safe settings and a way back to them (Annex I Part I (2)(b)). | Two-factor login is on by default with listed exceptions, and backend ports stay on the host. | [login.md](../contributing/design/iam/login.md), [deploy.md](../contributing/actions/deploy.md) | A described way back to the original settings. |
| Bring security updates to users, by default automatically, with a notice and a way to turn it off (Annex I Part I (2)(c)). | A deploy updates the packages of the host. The operator starts it. | [update role](../../roles/update/README.md), [01_constructor.yml](../../tasks/stages/01_constructor.yml) | A notice of a new release, and security updates that run without a deploy. |
| Protect against access without permission and report it (Annex I Part I (2)(d)). | Login and roles are managed in one place. | [login.md](../contributing/design/iam/login.md), [rbac.md](../contributing/design/iam/rbac.md) | A report of access attempts. |
| Protect stored and sent data against reading and change (Annex I Part I (2)(e) and (f)). | Web traffic runs over TLS or over Tor, secrets lie in a vault, and an encrypted server is recommended. | [architecture.md](../contributing/design/architecture.md), [network_modes.md](../contributing/design/network_modes.md), [administrator.md](administrator.md) | A check that reports changed files. |
| Process only the data that is needed (Annex I Part I (2)(g)). | Roles with a `telemetry` switch ship it off. | [settings.md](../contributing/design/role/services/settings.md) | A review of the data that each app keeps and sends. |
| Keep the main functions running, also after an incident (Annex I Part I (2)(h)). | Most backup roles run every night, and the way back from a backup is described. | [backup.md](../architecture/backup.md) | A description of the protection against overload. |
| Offer few points of attack and do no harm to other systems (Annex I Part I (2)(i) and (j)). | Backend ports stay on the host, and roles can declare firewall rules. | [deploy.md](../contributing/actions/deploy.md), [firewall role](../../roles/svc-net-firewall/README.md) | A list of the ports an installation opens. |
| Limit the damage of an incident (Annex I Part I (2)(k)). | A content security policy limits what a page may load, and a check crawls it. | [CSP check role](../../roles/sys-ctl-hlth-csp/README.md) | A description of the limits between the apps of one host. |
| Record security events and let the user turn that off (Annex I Part I (2)(l)). | Logs of all hosts go to one store when that app is part of the installation. | [log collector role](../../roles/sys-svc-log-collector/README.md), [Loki role](../../roles/web-svc-loki/README.md) | A list of the recorded security events. |
| Let users remove all data and settings for good (Annex I Part I (2)(m)). | Purge commands exist for the local development stack, and a deploy with `RESET` cleans up files of the project. | [purge scripts](../../scripts/tests/deploy/local/purge/README.md), [01_modes.yml](../../group_vars/all/01_modes.yml) | A guide for the safe removal of a real installation with all its data. |

## Papers and Authorities 📁

These duties apply to a maker.

| Duty | What the project does today | Proof | What is missing |
|---|---|---|---|
| Find out whether the product belongs to a stricter class, such as identity management or network management (Article 7, Annex III). | Nothing. | missing | A check of the classes. |
| Write the technical documentation (Article 13(12), Article 31, Annex VII). | The design is documented in public, but not in the form of the act. | [architecture.md](../contributing/design/architecture.md) | The technical documentation of Annex VII. |
| Prove the conformity, declare it, hand out the declaration and put the CE mark on the product (Article 13(12) and (20), Articles 28, 30 and 32). | Nothing. | missing | The assessment, the declaration and the mark. |
| Keep these papers for at least ten years, or for the support period if that is longer (Article 13(13)). | Nothing. | missing | A place and a rule. |
| Keep every new release in conformity and correct what is not (Article 13(14) and (21)). | Nothing. | missing | A process and a responsible role. |
| Answer the authorities, also on suppliers and customers (Article 13(22), Article 23). | Nothing. | missing | A responsible role and a list of both. |
| Tell the authorities and the users before the project stops (Article 13(23)). | Nothing. | missing | A rule for this case. |

Open source software of a stricter class may be assessed by its maker alone when the technical documentation is public (Article 32(5)).

## Duties of a Steward 🌱

These duties apply to an open source steward from 11 December 2027.

| Duty | What the project does today | Proof | What is missing |
|---|---|---|---|
| Write down a security policy that supports secure development, the handling of vulnerabilities and voluntary reports (Article 24(1)). | The security policy and the rules for `main` cover parts of it. | [SECURITY.md](../../SECURITY.md), [branch rules](../contributing/tools/github/branch/security.md) | One policy that covers all points of Article 24(1). |
| Work with the authorities and hand them the policy when they ask (Article 24(2)). | Nothing. | missing | A responsible role. |
| Report exploited vulnerabilities as far as the steward takes part in the development (Article 24(3), Article 14(1)). | A plan exists as a proposal. | [exploited-vulnerability.md](exploited-vulnerability.md) | The same as for a maker. |
| Report severe incidents in the systems that the steward runs for the development, and tell the users (Article 24(3), Article 14(3) and (8)). | The same proposal has a section on it. | [exploited-vulnerability.md](exploited-vulnerability.md) | The same as for a maker. |

## Larger Gaps 🧱

Small means a text, a setting or a decision.
Medium means a change to the release path or to a few roles.
Large means work across many roles or help from outside.

| Gap | Size |
|---|---|
| Let a lawyer answer the question of the role, with the licence, the product and whether a legal person stands behind the project. | small |
| Fill the roles of the plan, name deputies, set up a shared mailbox and rehearse the plan. | small |
| Check whether the product belongs to a stricter class. | small |
| Put the proposed targets of the security policy in force. | small |
| Write a security advisory for each fixed vulnerability and reach the operators with it. | medium |
| Publish a parts list with each image of a release. A separate change builds it. | medium |
| Sign the images and check the signature before an update. | medium |
| Add a check that stops a release when its images hold a known exploitable vulnerability. | medium |
| Ship security fixes apart from new features. | medium |
| Keep tags, images, guides and security updates for a time that is in force. | medium |
| Describe and test the safe removal of an installation with all its data. | medium |
| Bring security updates to installations automatically, with a notice and a way to turn it off. | large |
| Write the risk assessment for the core and its roles. | large |
| Write the technical documentation, assess the conformity and declare it. | large |
| Have the security reviewed from outside of the project. | large |

## Sources 📚

| Source | Date | State |
|---|---|---|
| [Regulation (EU) 2024/2847](https://data.europa.eu/eli/reg/2024/2847/oj) | 20 November 2024 | Read in the text of the Official Journal. EUR-Lex lists no later consolidated version on 24 December 2026. |
| [Corrigendum to the regulation, OJ L 2025/90555](https://eur-lex.europa.eu/eli/reg/2024/2847/corrigendum/2025-07-02/oj/eng) | 2 July 2025 | Read. It corrects Article 64(10), so the relief from fines also covers Article 64(2). |
| [Commission guidance C/2026/6013](https://ec.europa.eu/newsroom/dae/redirection/document/131455) | 17 November 2026 | Read. It is not binding. |
| [Commission FAQ on the act, version 1.4](https://ec.europa.eu/newsroom/dae/redirection/document/122331) | 4 September 2026 | Read in part. |
| [Commission page on the reports](https://digital-strategy.ec.europa.eu/en/policies/cra-reporting) | 23 November 2026 | Read. |
| [Commission page on open source](https://digital-strategy.ec.europa.eu/en/policies/cra-open-source) | 30 November 2026 | Read. |
| [Commission page on makers](https://digital-strategy.ec.europa.eu/en/policies/cra-manufacturers) | 14 December 2026 | Read. |
| [Commission page on the digital rulebook](https://digital-strategy.ec.europa.eu/en/policies/digital-rulebook) | 5 November 2026 | Read. The proposal of the Digital Omnibus itself did not open. |
| [BSI page on the act](https://www.bsi.bund.de/dok/cra-en) | shows no date | Read on 24 December 2026. |
| [BSI TR-03183-2, parts lists, version 2.1.0](https://www.bsi.bund.de/dok/TR-03183) | 20 August 2025 | Read in part. |
| [BSI TR-03183-3, vulnerability reports, version 1.0.0](https://www.bsi.bund.de/dok/TR-03183) | 20 August 2025 | Read. |
