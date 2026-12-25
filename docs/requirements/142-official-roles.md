# 142 - Official Roles: External `i8-role-<name>` Repositories, Verification and Catalog

## User Story

As a role author, I want to create an Infinito.Nexus role in its own repository `i8-role-<name>`, keep the product it wraps (for example the MIT core of Quality) in a separate repository under its own licence, prove the role against a pinned Infinito.Nexus version with exactly the checks core runs, get updated automatically when core releases, and submit it to the official catalog. As a maintainer, I want every listed role pinned by tag and commit, verified by hashes, and shown on the catalog pages.

## Context (2026-12-16, base fcf042cb6b)

- [046](046-custom-roles.md) pulls inventory-declared custom roles `web-app-cst-<name>` into `roles/`; [129](129-custom-roles-manifest.md) pins public ones in `meta/custom_roles.yml` (one entry, `web-app-cst-cosmos`) with an updater in `cron-update.yml`; [099](099-role-skeleton.md) renders a role skeleton from Jinja templates ([cli/contributing/role/skeleton/render.py](../../cli/contributing/role/skeleton/render.py)).
- Wrapper roles live inside product repositories today (`cosmos/ansible/roles/web-app-cst-cosmos`, `quality/ansible/roles/web-app-cst-quality-check`), mixed with code under another licence.
- Nothing states which core version a role works with, no workflow lets a role repository run core's checks, the README and Sphinx overviews skip custom roles, and nothing audits a repository for misplaced or non-standard roles.

## Decisions (operator, 2026-12-16)

Binding; not reopened by this document. Cards c74b9387 .. e4fd2ef0 (round 1), 1a8d232c .. 88a228c2 (round 2) and d6081a99 (tiers).

| # | Decision |
|---|---|
| D1 | `web-app-cst-*` is deprecated. External roles carry normal names of any category (`web-app-quality-check`, `svc-foo`); a name is free when no in-tree role and no registry entry holds it (entity name included). The repository is named `i8-role-<entity name>`. |
| D2 | One role per repository, at `roles/<role>/`. The repository root holds `infinito.yml`, `LICENSE`, `README.md`, `CHANGELOG.md` and `.github/workflows/`. |
| D3 | `infinito.yml` is the single source of the core version a role targets: `core.repository`, `core.version` (release tag) and `core.commit` (40-hex). |
| D4 | On every core release, core sends `repository_dispatch` through the GitHub App "Infinito.Nexus Roles" to every role repository that installed it; a daily cron in the role repository is the fallback. The role repository runs the full verify on the new version; green bumps `infinito.yml`, merges and tags a patch release. Core's updater then sees the new tag with a green verify and opens the PR against core itself, whose CI runs the role again. |
| D5 | The verify runs everything core's axis logic gives the role (every variant, mode, network, distro, filesystem, architecture as core computes them), through a thin caller `uses: infinito-nexus/core/.github/workflows/call-role-verify.yml@<core commit>`. |
| D6 | Identity with core is proven by three hashes: the caller file equals the template of that core version (sha256), the `uses` commit equals `infinito.yml` `core.commit`, and the sha256 of the job list the run stores as artefact equals the one core recomputes for the role at that core commit. |
| D7 | One registry, renamed `meta/custom_roles.yml` -> `meta/official_roles.yml`, with the fields of the Approach. `bundled: true` keeps today's behaviour (every checkout pulls it); `bundled: false` only lists it; an inventory where a host joins the group of its plain name opts in (an `applications.<role>` block alone does not, since the provision disabler writes those for every placed role) and pulls exactly the registry repository and commit, verified like a bundled role. |
| D8 | Submission is a PR on core that a skill prepares; a core CI job checks it deterministically; a maintainer merges (CODEOWNERS). A cron re-verifies listed roles after every core release; red sets `status: incompatible` and opens an issue in the role repository, never a silent removal. |
| D9 | Catalog pages: Sphinx and the README roles overview, generated from the registry, on this branch. The Store/API catalog is GUI requirement 078 (Store), implemented after IAM is merged. |
| D10 | Three skills, `i8-role-create`, `i8-role-audit`, `i8-role-submit`, each routing to a routine that calls a deterministic `cli/` command with Jinja templates. |
| D11 | The licence of a new role repository is a mandatory SPDX field without a default. |
| D12 | This round builds the tooling; the existing roles (cosmos, quality-check, store, php-landingpage) migrate later, one card per repository, after audit reports them. |
| D13 | A pulled role stays at `roles/<name>`, is recognised by its marker `.infinito-custom-role` and its registry entry, and is kept out of commits through `.git/info/exclude`, never through the tracked `.gitignore`. |
| D14 | `web-app-cst-*` keeps working with a deprecation warning; audit proposes the rename; a later card removes the special path once the last role migrated. |
| D15 | Name precedence: in-tree > registry > private inventory role. A private role whose name becomes official stops the pull with a rename hint; a new in-tree role may not take a registry name. |
| D16 | Every category of `meta/categories.yml` is allowed; create renders the mandatory files per role type of `utils/roles/mapping.py`. A bot update (only `infinito.yml` changed) is tagged `vX.Y.(Z+1)` automatically; minor and major stay human. |
| D17 | Four tiers, derived, never a field: `core` = an in-tree role without marker; `official` = an entry of `meta/official_roles.yml`; `community` = any public repository carrying the GitHub topic `infinito-nexus-role`, discovered at runtime, neither pinned nor listed in core files nor on the catalog pages; `private` = declared only in an inventory, never in core files or any API. Core's docs describe the four tiers. |

## Approach

### Registry `meta/official_roles.yml`

```yaml
web-app-quality-check:
  url: https://github.com/infinito-nexus/i8-role-quality-check.git
  version: v1.2.0
  commit: 0123456789abcdef0123456789abcdef01234567
  path: roles/web-app-quality-check
  description: Hosted static quality scan.
  infinito:
    version: v17.0.0
    commit: 89abcdef0123456789abcdef0123456789abcdef
  license: MIT
  maintainer: infinito-nexus
  status: verified
  verified:
    run: https://github.com/infinito-nexus/i8-role-quality-check/actions/runs/1 # nocheck: url -- example run, submit requires the github.com host of url
    at: 2026-12-16
    jobs_sha256: <64-hex>
  bundled: false
```

`description` is copied by `submit` from the role's `meta/main.yml` `galaxy_info.description` at `commit` and checked by the submission job. The validation of 046/129 stays and gains the new fields; `web-app-cst-*` entries keep validating with a deprecation warning (D14).

### Role repository `i8-role-<name>`

```
i8-role-<name>/
  roles/<role>/                 rendered by the 099 skeleton, per role type
  infinito.yml                  D3
  LICENSE                       SPDX text, D11
  README.md  CHANGELOG.md
  .github/workflows/
    verify.yml                  thin caller, D5/D6, push + pull_request + repository_dispatch
    update.yml                  dispatch/cron: bump infinito.yml on a new core tag, PR
    release.yml                 green bot PR: merge, patch tag, release (D16)
```

Every file is rendered from Jinja templates under `templates/roles/repository/`; the generated caller carries no logic of its own.

### Core side

| Piece | Where |
|---|---|
| Name SPOT without prefix (marker + registry + exclude, precedence D15) | `utils/roles/custom.py`, `cli/administration/roles/*` |
| Registry rename + fields + deprecation warning | `meta/official_roles.yml`, `cli/administration/roles/manifest.py`, updater |
| Reusable verify workflow + job-list artefact | `.github/workflows/call-role-verify.yml`, job list from the existing matrix code |
| Hash check (caller, uses commit, job list) | `cli/contributing/role/verify` |
| create / audit / submit CLIs | `cli/contributing/role/{repository,audit,submit}` |
| Submission check job + re-verify cron + dispatch | `.github/workflows/*`, `cli/contributing/role/{official,dispatch}` |
| Catalog pages | `cli/build/docs/readme/overview.py`, Sphinx `roles/index.rst` |
| Skills + routines | `agents/skills/i8-role-{create,audit,submit}`, `agents/routines/` |

### Audit

`python -m cli.contributing.role.audit <path>` walks a repository and reports, with exit code: roles outside an `i8-role-*` repository (for example `ansible/roles/*` next to product code), `web-app-cst-*` names (D14), missing or wrong `infinito.yml`, caller hash drift, missing licence, mapping violations, name collisions (D15). Each finding names the fix; for misplaced roles it prints the `i8-role-create --from <path>` call that moves them.

### Fork of an official role (proposal, 2026-12-24)

This part is a proposal and belongs to none of the decisions D1 to D17.
D15 keeps a private role from taking an official name by accident; this part adds the deliberate way for somebody who improves an official role in a fork and runs it until the original has the change.

```yaml
applications:
  web-app-example:
    fork:
      url: https://github.com/<account>/i8-role-example.git
      version: <release tag or full 40-hex commit>
```

- `fork` names a role the registry lists, bundled or not, and replaces only where that role comes from. Its directory stays the `path` of the registry entry.
- It is read like `source`: literal values, no credentials in the address, no branch, no unknown key, no two files that disagree. A tag that is not named like a release (`v1.2.3`) is refused as well, and a local directory needs no version. Core pins no commit for a fork: when its owner moves a release tag, the next inventory pull places the new code. A full commit as `version` rules that out.
- The marker, the pull and `infinito administration roles list` name the fork and the registry pin it replaces.
- Deleting the entry brings the pinned original back with the next inventory pull. A pull without an inventory keeps the fork, like every role an inventory placed, and warns on stderr, because it runs before every local gate, which then checks the fork. A CI checkout starts without placed roles, so CI always checks the pinned original.
- `infinito.yml` of the fork is compared with the running core release; a difference or a missing file warns and never stops the pull.
- The registry, the catalog pages and the tiers of D17 do not change: a forked role keeps the tier `official`, because the tier follows the registry entry of its name.
- A checkout holds one copy of a role, so a fork applies to every host the checkout deploys.

Not part of the proposal: pull requests from a fork, forks of roles inside core, and the store.

## Acceptance Criteria

Proof tiers: `[unit]` a unit test or lint, `[ci]` a CI run, `[host]` the operator's workstation.

### Names and placement

- [ ] A role with a normal name and a marker under `roles/` that the registry lists is pulled, deployed and tested like an in-tree role. `[unit]`
- [ ] The pull writes each placed path into `.git/info/exclude` and removes it again on clean; the tracked `.gitignore` is never changed. `[unit]`
- [ ] A committed role directory that carries a marker fails a lint. `[unit]`
- [ ] Name precedence follows D15, with messages naming the role and the fix. `[unit]`
- [ ] `web-app-cst-*` still pulls, with one deprecation warning per role. `[unit]`

### Registry

- [ ] `meta/official_roles.yml` replaces `meta/custom_roles.yml`; every reader and the updater use the new name. `[unit]`
- [ ] Missing or malformed new fields stop validation naming the role and field; `status` and `license` take only allowed values. `[unit]`
- [ ] `bundled: false` entries are listed and not pulled unless a host joins the group of the plain name; then the pull fetches the registry pin, and `custom` or `source` on that name still collides. `[unit]`

### Fork of an official role (proposal)

- [ ] `applications.<role>.fork` with `url` and `version` places a listed role, bundled or not, from the fork at the `path` of its registry entry; a role with `bundled: false` still needs a host in its group. `[unit]`
- [ ] `fork` on a role inside core or on a private role stops the run before anything is fetched, with a message that names the role and what to do instead. `[unit]`
- [ ] `custom` or `source` on a listed name stays refused and the message names `fork`; `fork` beside one of them is refused. `[unit]`
- [ ] `fork` refuses what `source` refuses, and every version that is neither a release tag nor a full 40-hex commit. `[unit]`
- [ ] The marker records the address, version and commit of the fork and the registry pin it replaces; the pull prints one line per fork with both, and `infinito administration roles list` shows the pin in a column. `[unit]`
- [ ] Pin, fork, newer fork commit and back to the pin leaves `roles/` byte for byte as in the beginning. `[unit]`
- [ ] A pull without an inventory keeps a placed fork and warns that every check of the checkout reads it. `[unit]`
- [ ] A fork whose `infinito.yml` names another core release than the running one, or none, is placed with a warning. `[unit]`
- [ ] A placed fork changes neither the registry nor the catalog row and the tier of its role. `[unit]`
- [ ] A lint fails on every `applications.<role>.fork` in a YAML file or an inventory template core ships. `[unit]`

### create

- [ ] `python -m cli.contributing.role.repository render` renders a complete `i8-role-<name>` tree for every role type from a manifest; the licence is mandatory. `[unit]`
- [ ] A rendered repository passes `audit` without findings. `[unit]`

### verify and hashes

- [ ] `call-role-verify.yml` is a `workflow_call` that checks out core at the caller's pin, places the caller's role, computes the role's job list with core's axis logic, runs every job and uploads `job-list.json`. `[ci]`
- [ ] `python -m cli.contributing.role.verify` checks the three hashes of D6 and fails on any drift. `[unit]`

### audit and submit

- [ ] `audit` reports every finding class of the Approach with exit code 1 and none on a clean repository. `[unit]`
- [ ] `submit` writes the registry entry from the role repository at a tag and opens nothing itself; the core submission job checks tag/commit, licence, audit, verify run and hashes. `[unit]` `[ci]`

### Update loop

- [ ] Core release dispatch, role-side bump/tag, core-side PR follow D4. `[ci]`
- [ ] The re-verify cron sets `status: incompatible` and opens an issue on red. `[ci]`

### Tiers

- [ ] `utils/roles/tiers.py` holds the four tiers and the topic `infinito-nexus-role` as the single source; `create` prints the `gh repo edit --add-topic infinito-nexus-role` step, `audit --online` reports a missing topic. `[unit]`
- [ ] `docs/contributing/design/role/tiers.md` describes core, official, community and private, and which surface shows which. `[unit]`

### Catalog

- [ ] README overview and Sphinx list every registry role with link, tag, core version, licence and status. `[unit]`

### Skills

- [ ] `i8-role-create`, `i8-role-audit`, `i8-role-submit` route to routines that call the CLIs above. `[unit]`

## Operator actions (outside the repository)

- Create the GitHub App "Infinito.Nexus Roles" and its secret in core (D4).
- Migration cards per existing role (D12).

## Cross-linking

[046](046-custom-roles.md), [099](099-role-skeleton.md), [129](129-custom-roles-manifest.md); GUI requirement 078 (Store catalog).
