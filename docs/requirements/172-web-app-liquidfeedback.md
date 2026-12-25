# 172 - web-app-liquidfeedback and a web-app-decidim extension

## User Story

As a party or an association, I want my members to write proposals, discuss them, vote on them and hand their vote to somebody they trust, so that members decide together without meeting in one room.
The executive board needs this for binding decisions, so each member counts once and only verified members vote.
The operator needs an app that signs members in through the platform directory and that somebody still maintains.

## Background

[LiquidFeedback](https://www.public-software-group.org/liquid_feedback) is a well known software made for this purpose.
It has four parts: Core, Frontend, WebMCP and Moonbridge.
The facts below were checked in December 2026.

| Question | Answer |
|---|---|
| Last public release | Core 4.2.2 on 2021-02-05, the other three parts on 2021-04-28. The maker sells paid editions with maintenance. |
| Source repository | The linked Mercurial repositories answer with status 404, so the public release archives are what is left. |
| Licence | MIT for all four parts, which allows this use. The frontend also ships parts under Apache 2.0 (Material Design Lite, Roboto, Material Icons). |
| Image | No official one. An account named `liquidfeedback` published one image, `demokratiedirekt`, in 2021 for amd64 only. The account ownership was not confirmed. |
| Sign-in | A local password or LDAP. The release has no OpenID Connect client. The maker lists an OAuth 2.0 client that the release does not contain. |
| Memory | About 15 MB proportional memory for the idle server, or about 70 MB resident when shared pages are counted once per process, without the database. |
| Database | The schema loads on PostgreSQL 16. PostgreSQL 19, which [svc-db-postgres](../../roles/svc-db-postgres/meta/services.yml) uses, was not tried. |

## Proposed Decisions (not confirmed)

The Decidim pin named below is 0.31.6, the version in the role's [meta/services.yml](../../roles/web-app-decidim/meta/services.yml), checked in December 2026.
Elsewhere this file writes "the pinned image".

| # | Proposal | Reason |
|---|---|---|
| 1 | The role `web-app-liquidfeedback` is not built with these releases. | There is no public release for more than five years and the source repositories are gone, so the platform would carry the software alone or pay the maker for it. |
| 2 | [web-app-decidim](../../roles/web-app-decidim/README.md) covers most of the need instead, extended by the modules `decidim-elections` and `decidim-action_delegator`. | The role exists and both modules fit the pinned image. |
| 3 | The Decidim pin stays on a version that both modules accept, which is the 0.31 line. | `decidim-action_delegator` 0.9.x accepts Decidim 0.31 only, while the newest Decidim is 0.32.3. The delegation module's own last release was 2025-10-09. |
| 4 | A later version of the role builds a Decidim image for the newer fix releases, or keeps the pin and documents the gap. | The pinned image is 0.31.6, while 0.31.7 to 0.31.9 exist as gems without an image. |
| 5 | A verified member is a member of one role group in the platform directory. | The role maps two role groups today, `administrator` and `user-manager`, so a member group and a verification that fills the module's own participant list from it have to be added. |
| 6 | An administrator enters the delegations in the first version. | The module lets only an administrator create a delegation or import a list of them. |
| 7 | The platform proposes a change to the module's maintainers so that members can delegate themselves. | The platform would otherwise carry a private fork. |
| 8 | The deployment offers its full source, including the modules and the patches, to every visitor. | Decidim and both modules are licensed AGPL, and the role already patches Decidim in its image. |
| 9 | The first version keeps SMS verification and administrator invitations off, and names who may read the stored votes and how long they are kept. | A stored vote is personal data, and for a party it shows a political opinion. |
| 10 | LiquidFeedback is looked at again when every point of the gate below is met. | The need for chains of trust and ranked votes stays open until then. |

## Open Questions

These are not settled and change what gets built.

1. Neither product keeps a ballot secret.
   Which decisions must be secret by law or by the statutes, and are those kept out of this app?
2. The delegation module had its last release in October 2025 and has one maintainer group.
   Is that maintenance enough for binding votes, or is a paid support contract needed?

## Comparison

The column for LiquidFeedback comes from its source code and its website.
The columns for Decidim come from the role, the pinned image and the source code of the modules.
The two modules were read, not run.

| Need | LiquidFeedback | web-app-decidim today | Missing in web-app-decidim |
|---|---|---|---|
| Write proposals | Yes, with competing proposals for one topic | Yes, with amendments and shared drafts as options | Nothing |
| Discuss | Suggestions for a proposal | Comments, debates and meetings | Nothing |
| Show support | Yes, with a quorum | Yes, with a limit for each member and a threshold for each proposal | Nothing |
| Hold a counted vote | Yes | Only on budget projects, because the pinned image leaves the elections module out | The elections module |
| Hand the vote to a trusted person | Yes, set by the member | No | The delegation module, and a way for members to set it themselves |
| Limit a delegation | To a unit, a subject area or one topic | No | The module limits it to the elections that share one member list |
| Pass a delegated vote on | Yes, through a chain of people | No | Chains of trust, which the module does not have either |
| Rank several options | Yes, with the Schulze method | Only as a survey sorting question, which counts no winner | A counted ranked vote |
| Run a topic through its phases by fixed rules | Yes, with times and quorums for each rule set | An administrator changes the phase | The job that Decidim ships for the phase change knows dates but not quorums |
| Let only verified members vote | Yes, by a voting right for each unit | No, the role switches no verification on | A member group and a verification that fills the module's participant list from it |
| Sign in through the platform | LDAP | OpenID Connect | Nothing |
| Keep a ballot secret | No, each ballot is shown by name after the vote | The public result shows totals only | A secret ballot, see Open Question 1 |
| Offer the source to visitors | Not needed, the licence is MIT | Not yet | A visible link to the deployed source, which AGPL requires |
| Get fixes | No public release since 2021 | Yes within the 0.31 line | An image for 0.31.7 to 0.31.9, or a self-built image |
| Run on arm64 | Only with a self-built image, which was not tried | No, the pinned image is for amd64 only | An arm64 image |

## Acceptance Criteria

Each criterion below is shown by a Playwright test.
A verified member is a member of the role group named in Proposed Decision 5.

- [ ] The image of `web-app-decidim` contains `decidim-elections` and `decidim-action_delegator` at pinned versions.
- [ ] A verified member publishes a proposal.
- [ ] A second verified member comments on that proposal.
- [ ] A verified member casts a vote, and the result counts it once.
- [ ] An account outside the role group cannot cast a vote.
- [ ] An administrator enters a delegation for two members.
- [ ] A delegation from an account outside the role group adds no counted vote.
- [ ] A member who holds a delegation casts both votes, and the result counts two.
- [ ] A member's own vote stays when their trusted person votes later.
- [ ] No delegated vote can be cast for a member who has left the role group.
- [ ] A member who left the role group cannot cast a vote after the next sign-in.
- [ ] Every visitor finds a link to the source of the deployed version, including the modules and the patches.
- [ ] SMS verification and administrator invitations are off.
- [ ] During these tests the browser sends requests only to hosts below the platform domain.
- [ ] The tests pass on a compose deploy.
- [ ] The tests pass on a swarm deploy.

## Gate for a future web-app-liquidfeedback

This is not a task list for this repository.
LiquidFeedback is looked at again only when all of these hold.
The first three depend on the LiquidFeedback project, so they are conditions, not work that this repository can do.

- The project publishes a release of the core and the frontend that is newer than 2021.
- The source of that release is publicly readable.
- The project names a contact for security reports and has answered a report within 30 days.
- The core schema loads on the PostgreSQL version that `svc-db-postgres` pins.
- An image for amd64 and arm64 builds from pinned archives with checksums.
- A member of the role group signs in through the platform directory and casts a vote.
- An account outside the role group cannot cast a vote.
- A security review of the running image has no open finding of high or critical severity.
