# Role lifecycle 🌱

This page enumerates the values the `meta/services.yml.<entity>.lifecycle` key MAY take and what each value commits the project to.
The on-disk shape of `lifecycle` itself is documented in [layout.md](layout.md); this page is the semantic counterpart.

For general documentation rules such as links, writing style, RFC 2119 keywords, and Sphinx behavior, see [documentation.md](../../../documentation.md).

## Overview 🗺️

[meta/lifecycle.yml](../../../../../meta/lifecycle.yml) is the SPOT for every status: its `description`, its `predecessors`, its reference-rule `flags` (`production`, `retired`), the CI trigger `contexts` that deploy it (`ci-deploy`), the `actions` the system takes on a role in it, and the `migrations` exemptions.
Consumers read it through [utils/roles/lifecycle.py](../../../../../utils/roles/lifecycle.py); no consumer spells a status list of its own.
The linear order below is derived from the predecessor graph, which MUST be acyclic, have exactly one entry, reach every status and sort into exactly one order; [test_lifecycle_spot.py](../../../../../tests/lint/repository/test_lifecycle_spot.py) enforces that.

A role's lifecycle value sits on a single linear axis from `planned` (no code yet) to `eol` (end of life).
Which stages CI deploys by default depends on the trigger context of the run: a push to or a schedule on `main` of the upstream repository deploys `beta`, `rc` and `stable`; every other run (a fork with its `main`, a pull request, any other branch, an act run, a local run) deploys `alpha`, `beta`, `rc` and `stable`.
An explicit `INFINITO_LIFECYCLES` from the caller environment, a CI dispatch input or `custom.env` overrides that default for one run.
Stages no context deploys MAY ship without automated coverage.

The documentation build renders the lifecycle diagram from `meta/lifecycle.yml` between the two markers below; the committed file keeps the block empty, which [test_lifecycle_diagram_not_committed.py](../../../../../tests/lint/repository/documentation/test_lifecycle_diagram_not_committed.py) enforces.

<!-- lifecycle-diagram:begin -->
<!-- lifecycle-diagram:end -->

## Stages 📋

Each stage entry below lists the criteria a role MUST satisfy to claim that stage.
Promotion to the next stage is a deliberate human decision, not an automated transition.
A role MAY only be tagged with a stage whose criteria are fully met; any drift MUST be corrected by either fixing the role or demoting the lifecycle key to the highest stage whose criteria still hold.

### planned 🛣️

The role does not exist on disk yet (or only as a placeholder `meta/services.yml`).
It is listed in this state so that contributors can discover what the project intends to ship next.

A role tagged `planned`:

- MUST appear in [docs/](../..) or in a referenced requirement so the intent is discoverable.
- MUST NOT have a working `tasks/` tree.
- MAY have stub `meta/` files.
- Is skipped by the version updaters: CI never deploys it, so no update PR could prove a bump (see [cli/contributing/update](../../../../../cli/contributing/update/README.md)).

### pre-alpha 🧪

Initial scaffolding exists but the role is too unstable to test.
Use this stage when the deploy can break in obvious ways and you do NOT want CI to treat that as a regression.

A role tagged `pre-alpha`:

- MUST have a `tasks/main.yml` and the minimum role-meta layout from [layout.md](layout.md).
- MAY ship without `templates/playwright.env.j2`.
- MUST NOT be added to any deploy matrix that gates a release.
- Is skipped by the version updaters: CI never deploys it, so no update PR could prove a bump. Its pins move again once it reaches `alpha`.

### alpha 🐣

The role deploys end-to-end on the project's reference distribution and is covered by **at least** a smoke-level Playwright spec, but neither the deploy nor the spec depth is considered production-grade.

A role tagged `alpha`:

- MUST deploy cleanly via `make compose-deploy mode=reinstall` against the reference distribution.
- MUST ship `templates/playwright.env.j2` and `tests/e2e/playwright/playwright.spec.js`, with at least one assertion that covers the role's canonical landing surface.
- MUST be exercised by the matrix-deploy on every run outside upstream `main` under the default envelope; upstream `main` deploys only the production stages by default.
- MAY have known minor issues documented in its `README.md` or in an open issue.

### beta 🌿

The role is functionally complete for the documented contract.
The minimum bar today is:

- All `alpha` criteria.
- The role's documented integrations (OIDC, RBAC, email, dashboard, service-gating, etc., as applicable) are exercised end-to-end by its Playwright spec or by a peer role's spec when the integration is cross-role.
- Single sign-on is wired in by default whenever the upstream software supports it: the role MUST configure OIDC against [web-app-keycloak](../../../../../roles/web-app-keycloak/) when an OIDC client adapter exists upstream, and MUST configure LDAP against [svc-db-openldap](../../../../../roles/svc-db-openldap/) when an LDAP adapter exists upstream. If a role offers both, it MUST default to OIDC and MAY expose LDAP behind a service flag. Roles whose upstream ships neither MUST document the exception in their `README.md`.
- The role does NOT carry "known broken" warnings in its `README.md`.

### rc 🚦

Release candidate.
The role meets every `beta` criterion AND has gone through at least one full `full_cycle=true` matrix run plus an external review pass without regression.
This stage exists so a role can be flagged "we intend to call this stable in the next release" without committing to it yet.

A role tagged `rc`:

- MUST be deployed on the public [infinito.nexus](https://infinito.nexus/) production instance and serving real traffic. The [infinito.nexus](https://infinito.nexus/) deploy is the project's burn-in environment for release-candidate roles; coverage gaps that only surface against real users get caught here before the role graduates to `stable`.

### stable 🟢

Production-grade.
The role meets every `rc` criterion AND has shipped in at least one tagged release without a hot-fix to its own `tasks/`, `templates/`, or `files/` tree.

### deprecated ⚠️

The role still ships, but operators MUST migrate away from it, and no CI run deploys it by default.

A `deprecated` role:

- MUST be tagged with a "Deprecated" banner in its `README.md` pointing at the successor.
- MUST NOT be referenced by a role whose status carries the `production` flag (`beta`, `rc`, `stable`): `deprecated` sorts beyond every production status, and no default CI run deploys it. The `lifecycle-reference` rule enforces it.
- Is left out of every default CI envelope, because the mirror does not carry its images; an explicit `lifecycles: deprecated` workflow dispatch still deploys it standalone and pulls them from their upstream registry.
- Is skipped by the version updaters and left out of image discovery, so no update PR bumps its pins and neither the image mirror nor the image scan covers it.
- SHOULD be removed within a small number of releases.

### eol 🪦

The role has reached end of life: it still ships in `roles/` for now but the project does NOT commit to testing or maintaining it (retired prototypes, proprietary products, superseded apps).

A role tagged `eol`:

- MUST clearly state in its `README.md` that the project does not maintain or test it and that operators use it at their own risk. The banner is a single blockquote line, the first non-blank line under the H1, opening with `> **End of life.**` and carrying both the `neither maintains nor tests` and the `at your own risk` wording. `test_eol_readme_banner.py` enforces exactly those three things: the position, the opening, and both clauses.
- SHOULD link to the upstream project / vendor for support. The link is not mechanical and `test_eol_readme_banner.py` does not check it.
- MUST store `enabled: false` as a literal on its own primary entity in `meta/services.yml`. A `"{{ '<role>' in group_names }}"` flag turns true the moment the role joins an inventory. `shared` stays at the value the role needs, normally `true`: it is what registers the entity in the service registry, and that registration is what makes `disable=<role-id>` resolve to the service key at all and what keeps the role in the `sys-service-loader` preload order. The literal forces two collateral suppressions, and a demotion that skips them hits two unrelated red lints: the own primary's key needs `# nocheck: playwright-service-flag` on the line above it, because a service stored off carries no `<NAME>_SERVICE_ENABLED=` line in `templates/playwright.env.j2`, and every consumer's literal flag needs `# nocheck: dynamic-flag` on its own line (or one marker in the comment block above the key, which covers both flags at once), because a literal where the dynamic form is the house shape is precisely what `dynamic-flag` reports.
- MUST NOT be pinned truthy by any variant in any `meta/variants.yml`, its own included, neither under `services:` nor under `addons:`. A variant pin re-enables the role for that round alone, which is the one place where neither the banner nor the stored flag is in view.
- MUST NOT be enabled as a dependency of any other role, another EOL role included: no `meta/services.yml` block, no variant pin, and no `meta/addons/*.yml` whose `bridges:` list names it. The `eol` status carries the `retired` flag, and a retired role may be referenced only by itself and by a `migrations` pair in `meta/lifecycle.yml` (`web-app-stalwart` importing `web-app-mailu`). The `eol-dependency` rule enforces all three, and `INFINITO_LIFECYCLES` is why: the envelope drops an EOL role from every CI round under the default envelope, so the dependency binds a partner no test deploys and first surfaces on a production host as an unreachable integration. An explicit `lifecycles: eol` workflow dispatch deploys the role standalone, and the literal flags keep every partner unbound even in that round.
- MUST NOT be named by any other role's role id either, except by the consumer of a `migrations` pair in `meta/lifecycle.yml`: no `run_after` or `required_by` entry, no `meta/main.yml` dependency, no `include_role`/`import_role`, no `'<role>' in group_names` gate and no `lookup(..., '<role>', ...)`. The `web-app-stalwart` to `web-app-mailu` pair gates its import on `'web-app-mailu' in group_names` and reads Mailu's volume and container through `lookup`. The `lifecycle-reference` rule ([test_lifecycle_references.py](../../../../../tests/lint/ansible/roles/meta/test_lifecycle_references.py)) enforces it; a case that cannot leave yet carries `# nocheck: lifecycle-reference` with a `Reason:`.
- MUST NOT block any release. CI MAY skip its deploy matrix entry entirely.
- Is skipped by the version updaters: no update PR bumps its image versions, refs or pins (see [cli/contributing/update](../../../../../cli/contributing/update/README.md)).
- MAY be removed without a deprecation cycle.

An addon that stays in the tree while its partner is EOL gates on exactly `{{ lookup('config', '<own-role>', 'services.<eol-key>.enabled') | bool }}`, which the stored literal holds at `false`; the rule matches that expression anchored over the whole value, accepting either quote character and whitespace after `lookup(` and around its commas, because a gate that merely mentions the lookup can still render true. An addon reaching an external SaaS provider through `lookup('api_enabled', …)` declares no `bridges:` and is not a dependency on the in-repo role at all.

The generated integration matrix (`roles/web-app-docs/files/python/infinito_docs/generators/integrations.py`) reads this `lifecycle` value and marks every edge whose target is `eol` with `(end of life)` on all three of its pages, so a declared integration with a dead partner does not read as a live one.

## The tested envelope 🧪

Each status's `ci-deploy` list in `meta/lifecycle.yml` names the CI trigger `contexts` that deploy it.
`contexts` are tried in file order: `upstream-main` matches a real GitHub Actions run whose `GITHUB_REPOSITORY` is `infinito-nexus/core`, whose `GITHUB_REF` is `refs/heads/main` and whose `GITHUB_EVENT_NAME` is `push` or `schedule`; `other` declares no criteria and takes every remaining run, act and local runs included.
The `INFINITO_LIFECYCLES` env handler derives its default from the run's context in lifecycle order: `beta rc stable` on upstream `main`, `alpha beta rc stable` everywhere else; a caller environment, a CI dispatch input or `custom.env` still overrides it.
The union over all contexts is the **tested envelope** that the README overview, the design queue, the Playwright coverage sweep and the complexity filter's default read.
The matrix-deploy + Playwright pipeline (see [variants.md](../../variants.md) and [inventory.md](../../inventory.md)) MUST exercise every role its run's context deploys.
A regression in any deployed role blocks the merge that introduced it.

Stages no context deploys (`planned`, `pre-alpha`, `deprecated`, `eol`) MAY skip the matrix-deploy gate.
CI MAY still exercise them on a best-effort basis through an explicit `lifecycles` dispatch input, but failures MUST NOT block unrelated work.

Promotion from `eol` back into the tested envelope is allowed but requires meeting the `alpha` criteria from scratch; it is a fresh entry at `alpha`, not a predecessor edge, because the predecessor graph stays acyclic.
Promoting also reverses the storage steps, in this order: change `lifecycle`, set the primary entity's `enabled` and `shared` to the values the role needs, restore the `bond` the primary carried before (`test_disabled_service_bond` is what required dropping it, because the resource model never reads a key on an entry stored off, so the number described a cost nobody paid), restore the consumer flags from their literal `false` to the dynamic form and drop the `# nocheck: dynamic-flag` markers that literal needed, re-add the variant pins the EOL ban removed, then re-run the matrix-deploy.
The consumer blocks themselves were never removed, only pinned off, so there is nothing to re-create; the step is the flag value and its marker.
Taking the `lifecycle` value off `eol` without the flags leaves the role in the envelope and off on every host, and the deploy matrix picks up a role no inventory enables.
Demoting to `eol` runs the same list the other way round: set the primary's `enabled` to a literal `false` and add `# nocheck: playwright-service-flag` above its key, drop the primary's `bond` in the same edit because `test_disabled_service_bond` rejects a weight on an entry stored off, pin every consumer flag to a literal `false` with `# nocheck: dynamic-flag`, remove the variant pins, and add the README banner.
The storage delta on a demoted primary is therefore not the flag alone, and it differs per role: `web-app-minio` went from `enabled: true` to `enabled: false` and lost its `bond: 1` (`test_disabled_service_bond`), `web-app-jira` and `web-app-confluence` gained both a stored `enabled: false` and `shared: true` where their primary declared neither before, and `web-app-phpldapadmin` gained the stored `enabled: false` on its own.
Examples of `eol` roles at the time of writing include `web-app-confluence`, `web-app-jira`, `web-app-minio`, `web-app-phpldapadmin`.

A `deprecated` role MAY return to the stage it held before deprecation when the maintainers reverse the deprecation and the role still meets that stage's criteria; like the `eol` re-entry this is no predecessor edge, so the graph stays unchanged, and none of the `eol` storage steps above apply.

## Setting the value ✏️

Set `lifecycle` on the role's primary entity in `meta/services.yml`.
The exact placement and multi-entity rule live in [layout.md](layout.md#run_after-and-lifecycle-).

```yaml
# roles/web-app-<role>/meta/services.yml
<primary_entity>:
  image: ...
  lifecycle: beta
```

Any value `meta/lifecycle.yml` does not declare is rejected by [test_layout.py](../../../../../tests/lint/ansible/roles/meta/test_layout.py).
Do NOT introduce new values without amending `meta/lifecycle.yml` and this page together.
