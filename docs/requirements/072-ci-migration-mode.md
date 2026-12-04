# 072 - CI Migration Mode

## User Story

As a maintainer bumping the major version of an application's dependencies, I want the CI to deploy a role first from the last release that still carried the previous major of each of its dependencies and then from the current tree on the same stack, so that every major upgrade path that [042](042-automatic-major-upgrades.md) automates, including jumps across several majors at once, is proven to migrate before it reaches an operator.

## Acceptance Criteria

- [x] A resolver prints, for a role, its baseline release tag and every dependency that selected it with its baseline and current version, or that the role has no baseline. A dependency is an `image` with a `version`, or a `repository` with a `ref`, in the role's `meta/services.yml`.
- [x] Per dependency, the resolver finds the newest release tag `vX.Y.Z` in which that dependency's major is lower than at `HEAD`, and picks the oldest of these tags as the role's baseline, so a dependency that jumped several majors is migrated across all of them in one pass.
- [x] The resolver ignores dependencies without a leading numeric major (`latest`, dates, digests, SHAs) and dependencies whose major never changed, and reports no baseline for a role that has no qualifying dependency or that does not exist in the baseline tag.
- [x] The matrix carries a `migration` axis (⏫) whose value is `on` only for rows whose role has a baseline, rotated by position and sweep like the mode and network axes and never at random, and `off` for every other row.
- [ ] Migration rows occur in every deploy mode: host, compose and swarm.
- [x] Priority rows expand the `migration` axis like every other axis, and a selection token can pin it.
- [x] `call-test-deploy.yml`, `call-orchestrator.yml` and the manual dispatch entry accept a `migration` input (`auto`, `enabled`, `disabled`); `disabled` yields no migration row, `enabled` turns it on for every row with a baseline.
- [ ] A migration row deploys pass 1 from a checkout of the baseline tag with that tag's own init and deploy tooling, in the row's mode, distro and variant.
- [ ] A migration row then deploys pass 2 from the current tree on the same stack without removing volumes, reusing the inventory credentials pass 1 generated.
- [ ] A failure in pass 1 fails the job with a message that names the baseline tag and says the baseline deploy failed, distinct from a pass 2 failure.
- [x] The job name and the run summary show ⏫ and the baseline tag for every migration row.
- [x] `utils/symbol_glossary.py`, the workflow README and the pipeline documentation describe the `migration` axis and its emoji.
- [ ] Unit tests cover the resolver (multi-major jump, oldest pick across dependencies, ignored versions, no baseline) and the axis rotation, and `make test` passes.
