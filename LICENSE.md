# Business Source License 1.1

## Parameters

Licensor: Kevin Veen-Birkenbach

Licensed Work: Infinito.Nexus Core, the contents of this repository: its roles, scripts, templates, code and configuration. The Licensed Work is (c) 2026 Kevin Veen-Birkenbach. Each commit the Licensor publishes on the main branch of its repository is a separate version of the Licensed Work, with the Change Date written in its own copy of this file.
Infinito.Nexus deploys third-party software. Apart from the copies and quotations named below, it neither contains nor distributes that software: each deployment fetches it from its upstream sources (container images, packages, repositories) onto the target host, and the licence of each deployed application applies to it.
Some files are verbatim copies of third-party works: single icons, and test fixtures under [`tests/`](tests/) and under the test folders of the [`roles/`](roles/). The fixtures are kept so that tests can check a patch against the exact upstream code. Each copy keeps its own licence, given in a `.LICENSE` or `LICENSES.md` file in its folder or in a folder above it, and is not part of the Licensed Work.
Patch files change the code of a deployed application and quote parts of it. The quoted code keeps the licence of that application and is not part of the Licensed Work.
Some source files are adapted from third-party code. The top of such a file names its origin, and a `.LICENSE` file beside it holds the licence of the original, which continues to apply to the parts taken from it.

Additional Use Grant: You may make production use of the Licensed Work if all of the following conditions are met:

1. You are one of the following:
   1. a natural person using the Licensed Work for private, non-commercial purposes;
   2. an enterprise that, together with its linked and partner enterprises as defined in Article 6 of the Annex to Commission Recommendation 2003/361/EC, had fewer than ten annual work units and an annual turnover of less than EUR 100,000 in its last closed financial year, both measured as in Articles 4 and 5 of that Annex, or that expects such figures in its first financial year; an enterprise that exceeds either figure keeps this grant until the end of the following financial year;
   3. a legal person recognised as pursuing tax-privileged non-profit purposes under sections 51 to 68 of the German Fiscal Code (Abgabenordnung) or holding an equivalent status under the law of its seat, with fewer than 250 annual work units measured as in Article 5 of that Annex, that does not act against the charter in the file [`.github/CHARTER.md`](.github/CHARTER.md) contained in this version of the Licensed Work;
   4. a public or state-recognised school or institution of higher education, using the Licensed Work for teaching, research or its own administration, that does not act against the charter in the file [`.github/CHARTER.md`](.github/CHARTER.md) contained in this version of the Licensed Work.
2. You use the Licensed Work for your own purposes, including your members, employees, pupils, students and beneficiaries.
3. You operate the Licensed Work yourself, only through your own staff. Your own staff are:
   1. you yourself, if you are a natural person; otherwise the members of your management or board;
   2. persons employed by you, or by the public body that maintains or staffs you, including civil servants and trainees;
   3. if you meet condition 1.1, 1.3 or 1.4: also your members, volunteers, relatives and friends who help you without pay; an allowance for voluntary work and the refund of expenses do not count as pay.

   Operation by a third party on your behalf is not covered by this grant. For the operation of the Licensed Work, everyone else is a third party, and so is anyone who does it as part of a business other than yours or is paid for it by someone other than you or that public body. Freelancers, external service providers and workers hired out by an agency are therefore third parties, even if they are also your member or volunteer.
4. You do not offer the Licensed Work, or a service based on it, to third parties. The following is no such offer and counts as use for your own purposes:
   1. you meet condition 1.1 and let your relatives and friends use the Licensed Work, or a service based on it, free of charge, for private, non-commercial purposes;
   2. visitors read or watch, free of charge and without an account, the public pages with your own content that you run for your own purposes, such as your website or your published films and events. This covers reading and watching only, not placing orders, making bookings or paying. If you are a natural person, running such pages counts as a private purpose under condition 1.1 as long as they are non-commercial; if you meet condition 1.4, it counts as part of your own administration.

For all other purposes of these conditions, a third party is any natural or legal person other than you and your members, employees, pupils, students and beneficiaries and, as far as they use the Licensed Work in their work for you, the members of your management or board, persons employed by the public body that maintains or staffs you, including civil servants and trainees, and, if you meet condition 1.3 or 1.4, your volunteers. To operate the Licensed Work means to install, configure, update and run it. Renting servers, virtual machines, storage or network capacity from a provider is not operation by a third party, as long as only you and your own staff operate the Licensed Work on them.

In addition, some parts of the Licensed Work extend or change a deployed application: they install files into it, such as plugins, add-ons, hooks or initializers that the application loads into its own process, or scripts that run beside it and load its code, or they change its code by a patch. Where the licence of that application requires such an extension or change to be licensed under it or under a compatible licence, those files are additionally licensed under the licence of that application, for that combination only. This grant does not extend to any other part of the Licensed Work.

Change Date: 2030-12-31

Change License: GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later)

For information about alternative licensing arrangements for the Licensed Work, please contact the Licensor through <https://infinito.nexus>.

## Notice

The Business Source License (this document, or the "License") is not an Open Source license. However, the Licensed Work will eventually be made available under an Open Source License, as stated in this License.

License text copyright (c) 2017 MariaDB Corporation Ab, All Rights Reserved. "Business Source License" is a trademark of MariaDB Corporation Ab.

---

## Terms

The Licensor hereby grants you the right to copy, modify, create derivative works, redistribute, and make non-production use of the Licensed Work. The Licensor may make an Additional Use Grant, above, permitting limited production use.

Effective on the Change Date, or the fourth anniversary of the first publicly available distribution of a specific version of the Licensed Work under this License, whichever comes first, the Licensor hereby grants you rights under the terms of the Change License, and the rights granted in the paragraph above terminate.

If your use of the Licensed Work does not comply with the requirements currently in effect as described in this License, you must purchase a commercial license from the Licensor, its affiliated entities, or authorized resellers, or you must refrain from using the Licensed Work.

All copies of the original and modified Licensed Work, and derivative works of the Licensed Work, are subject to this License. This License applies separately for each version of the Licensed Work and the Change Date may vary for each version of the Licensed Work released by Licensor.

You must conspicuously display this License on each original or modified copy of the Licensed Work. If you receive the Licensed Work in original or modified form from a third party, the terms and conditions set forth in this License apply to your use of that work.

Any use of the Licensed Work in violation of this License will automatically terminate your rights under this License for the current and all other versions of the Licensed Work.

This License does not grant you any right in any trademark or logo of Licensor or its affiliates (provided that you may use a trademark or logo of Licensor as expressly required by this License).

TO THE EXTENT PERMITTED BY APPLICABLE LAW, THE LICENSED WORK IS PROVIDED ON AN "AS IS" BASIS. LICENSOR HEREBY DISCLAIMS ALL WARRANTIES AND CONDITIONS, EXPRESS OR IMPLIED, INCLUDING (WITHOUT LIMITATION) WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, NON-INFRINGEMENT, AND TITLE.

MariaDB hereby grants you permission to use this License's text to license your works, and to refer to it using the trademark "Business Source License", as long as you comply with the Covenants of Licensor below.

## Covenants of Licensor

In consideration of the right to use this License's text and the "Business Source License" name and trademark, Licensor covenants to MariaDB, and to all other recipients of the licensed work to be provided by Licensor:

1. To specify as the Change License the GPL Version 2.0 or any later version, or a license that is compatible with GPL Version 2.0 or a later version, where "compatible" means that software provided under the Change License can be included in a program with software provided under GPL Version 2.0 or a later version. Licensor may specify additional Change Licenses without limitation.
2. To either: (a) specify an additional grant of rights to use that does not impose any additional restriction on the right granted in this License, as the Additional Use Grant; or (b) insert the text "None".
3. To specify a Change Date.
4. Not to modify this License in any other way.
