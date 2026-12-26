# 197 - Retire the Old Presentation

## User Story

As a visitor with an old link, I want to land on the new slides site, so that printed links keep working. As a maintainer, I want one presentation instead of two, so that no outdated page speaks for the platform.

## Context (2026-12-25)

- `web-app-navigator` builds the presentation of the repository `infinito-presentation` with Reveal.js and serves it from a container at `navigator.<domain>`.
- The external role `web-app-slides` of the repository `i8-role-slides` replaces it. It serves static files at `slides.<domain>` and needs no container.
- The dashboard links the old presentation in its footer. No other role needs it.
- A role turns every entry of `aliases` in its `meta/domains.yml` into a permanent redirect to its own address.
- The role clones the presentation during the deploy, so an older core release still needs the repository.

## Decisions

Operator, card `1b9f8ff699b28492` of 2026-12-25, on the order of card "Decks 162" of 2026-12-23: the old presentation goes once the new site is online.

1. **The old address leads to the new site for one year.** Printed links and QR codes keep working. Not chosen: the old address ends at once.
2. **The repository `infinito-presentation` is archived, not deleted.** That can be undone, and older core releases can still clone it. Not chosen: deletion.

Implementing agent, proposal:

- **The removal is a breaking change and gets a pull request of its own.** An inventory that still names the role has to change.
- **The redirect lives in the slides role**, because it belongs to the address that stays. It ships in the first release of that role that pins a core without `web-app-navigator`, so that two roles never claim the same address.

## Acceptance Criteria

### Before the Removal

- [ ] `slides.infinito.nexus` answers with the new start page before anything is removed.

### Core

- [ ] `roles/web-app-navigator` is gone, and no role, plugin or test of core names it. Records of the past, such as the changelog and the architecture decisions, stay as they are.
- [ ] The footer of the dashboard links the slides site as "Slides" on an instance that runs `web-app-slides`, and shows no such entry on an instance without it.
- [ ] The changelog names the removal under "Breaking" and says in one sentence what an operator changes in the inventory.
- [ ] The local port and the networks of the role are free again.
- [ ] A deploy on a host that still runs the old container ends without the container, its volume and its vhost, or the changelog names the one command that removes them.

### Redirect

- [ ] `https://navigator.<domain>/` answers with a permanent redirect to the start page of the slides site, on an instance that runs `web-app-slides`.
- [ ] The slides role names the day one year after its first public deploy on which the redirect ends.

### Old Repository

- [ ] The README of `infinito-presentation` says in its first line where the presentation lives now.
- [ ] The repository is archived on GitHub, and `git clone` of it still works.

### Tests

- [ ] Unit: the footer of the dashboard with and without the slides site.
- [ ] E2E: the Playwright scenario of the slides role opens the old address and arrives on the start page.

## Open Points

- The slides site is not online yet. It waits for the privacy page of pull request [4538](https://github.com/infinito-nexus/core/pull/4538) and for a core release.
- Archiving the repository is a step of the operator.
- The part "Redirect" is built in `i8-role-slides`.

## Cross-linking

- Issue: opened with this document.
- Pull request: to be named by the implementing change.
