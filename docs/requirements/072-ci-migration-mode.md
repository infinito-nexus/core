# 072 - CI Migration Mode

## User Story

As a maintainer bumping the major version of an application's dependencies, I want the CI to deploy a role first from the last release that still carried the previous major of each of its dependencies and then from the current tree on the same stack, so that every major upgrade path that [042](042-automatic-major-upgrades.md) automates, including jumps across several majors at once, is proven to migrate before it reaches an operator.

## Acceptance Criteria

- [x] A resolver prints, for a role, its baseline release tag and every dependency that selected it with its baseline and current version, or that the role has no baseline. A dependency is an `image` with a `version`, or a `repository` with a `ref`, in the role's `meta/services.yml`.
- [x] Per dependency, the resolver finds the newest release tag `vX.Y.Z` in which that dependency's major is lower than at `HEAD`, and picks the oldest of these tags as the role's baseline, so a dependency that jumped several majors is migrated across all of them in one pass.
- [x] A dependency without a lower major in any release tag falls back to the oldest release tag in which its version has the same major as at `HEAD` but a lower minor or patch (`15.6` before `15.8`, `15.6-alpine` before `15.8-alpine`, `v2.3.0` before `v2.4.1`). An equal version or a version that cannot be ordered is no candidate. The fallback competes with the other dependencies' candidates for the oldest tag like a lower major does.
- [x] The resolver ignores dependencies without a leading numeric major (`latest`, dates, digests, SHAs), and reports no baseline for a role that has no qualifying dependency or that does not exist in the baseline tag. The baseline is deterministic; only whether a row upgrades or installs fresh rotates.
- [x] The matrix carries a `migration` axis whose value is `on` only for rows whose role has a baseline, rotated by position and sweep like the mode and network axes and never at random, and `off` for every other row. A migration row carries its baseline tag and every migrated dependency's version in that tag and at `HEAD`.
- [ ] Migration rows occur in every deploy mode: host, compose and swarm.
- [x] Priority rows expand the `migration` axis like every other axis, and a selection token can pin it.
- [x] `call-test-deploy.yml`, `call-orchestrator.yml` and the manual dispatch entry accept a `migration` input (`auto`, `enabled`, `disabled`); `disabled` yields no migration row, `enabled` turns it on for every row with a baseline.
- [ ] A migration row deploys pass 1 from a checkout of the baseline tag with that tag's own init and deploy tooling, in the row's mode, distro and variant, and runs no tests in pass 1. A row without migration runs its tests in both passes.
- [ ] No release tag older than `v16.2.0` is a baseline candidate. On an architecture only a release tag whose own CI deployed on it is a candidate, and a tag is a candidate for a row only if the role has the row's variant index in that tag.
- [ ] A migration row then deploys pass 2 from the current tree on the same stack without removing volumes, reusing the inventory credentials pass 1 generated.
- [ ] A failure in pass 1 fails the job with a message that names the baseline tag and says the baseline deploy failed, distinct from a pass 2 failure.
- [x] Every job name carries one migration glyph, 🪜 for an upgrade row and 🆕 for a fresh row, and no baseline tag; a pasted job name pins the state its glyph shows.
- [x] The plan table of each batch shows the migration glyph for every row, and for an upgrade row an Origin cell (the baseline tag, then each migrated dependency's name and version in it) and a Destination cell (`HEAD`, then the same dependencies' versions at `HEAD`), one line per dependency; both cells stay empty on a fresh row.
- [x] `utils/symbol_glossary.py`, the workflow README and the pipeline documentation describe the `migration` axis and its emojis.
- [ ] Unit tests cover the resolver (multi-major jump, oldest pick across dependencies, same-major fallback, lower major preferred over it, equal and unorderable versions ignored, no baseline) and the axis rotation, and `make test` passes.
