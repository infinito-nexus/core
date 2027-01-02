# 0005: Major upgrades are proven by a migration axis of the deploy matrix 🪜

**Status:** accepted

## Context 🎯

The updater lets a
role upgrade its dependencies across major versions automatically. Every CI
deploy so far installed the tree under test on an empty stack, so a broken
migration path (a database dump format, a renamed volume, a schema step that
only runs from the previous major) stayed invisible until an operator upgraded
a live host. The existing `--full-cycle` second pass (`DEPLOY_IS_UPDATE=true`)
re-runs the deploy on the stack the first pass produced, but both passes come
from the same tree, so it proves idempotency, not an upgrade from an older
release.

An upgrade proof needs state written by an older release. That state can only
come from deploying that release with its own tooling, because the tooling
itself changes between releases (init, inventory layout, deploy scripts).

## Decision ✅

`migration` is an axis of the matrix row, next to `mode`, `tor`, `distro`,
`filesystem` and `architecture`, implemented in
[migration.py](../../../utils/github/variant/migration.py) and
[baseline.py](../../../utils/github/variant/baseline.py).

- **The baseline is an Infinito.Nexus release, chosen by the role's
  dependency versions.** A baseline is always a release tag `vX.Y.Z` of this
  repository, never the version of a single file or image. Pass 1 deploys the
  whole checkout of that tag: its role code, its image versions and its own
  init and deploy tooling. The dependency versions only decide which release
  that is:

  1. Read the role's versioned dependencies from its `meta/services.yml` at
     `HEAD`: every `image` with a `version`, every `repository` with a `ref`.
     Versions without a leading numeric major (`latest`, dates, digests,
     SHAs) are ignored.
  2. For each dependency, look up its version in every release tag and take
     the **newest** tag in which its major is lower than at `HEAD`. A
     dependency without a lower major in any tag falls back to the **oldest**
     tag with a lower minor or patch of the same major (`15.6` before
     `15.8`); an equal or unorderable version is no candidate.
  3. The role's baseline is the **oldest** of these per-dependency tags, so
     every dependency is older there than at `HEAD` and one row migrates all
     of them, across several majors if they jumped.

  Only tags from `BASELINE_FLOOR` (`v16.2.0`) on count, and only tags whose
  own tooling can deploy the row's mode, whose own CI deployed on the row's
  architecture, and in which the role declares the row's variant index. One
  role can therefore have a different baseline per mode, architecture and
  variant. The result is deterministic:
  `python -m cli.meta.ci.baseline <role>` prints it with the rule that chose
  each candidate. For example, `web-app-nextcloud` resolves to `v16.2.0` on
  amd64 (`nginx` `1.31.7-alpine` there, `1.31.10-alpine` at `HEAD`;
  `context_agent` `2.9.1` there, `2.12.0` at `HEAD`) and to `v17.0.0` on
  arm64, the first release whose CI deployed on arm64.

- **Only whether a row migrates rotates, never at random.** The run-wide
  `migration` input decides it:

  | Value | Effect |
  |---|---|
  | `auto` | rotates over the rows with a baseline, `(position // 4 + sweep // 8) % 2`; a priority row runs both states |
  | `enabled` | every row with a baseline migrates |
  | `disabled` | no row migrates and no baseline is resolved |

  The manual dispatch ([entry-manual-steer.yml](../../../.github/workflows/entry-manual-steer.yml))
  exposes this input, so `enabled` pins migration for the whole run. A row
  whose role has no baseline stays a fresh install under every value: there is
  no older release to start from.

- **A migration row deploys twice on one runner.** Pass 1 checks out the
  baseline tag as a self-contained shallow clone (a linked worktree's `.git`
  file would point into the host repository, which the deploy container does
  not mount),
  [compat.sh](../../../scripts/tests/deploy/utils/compat.sh) switches off the
  baseline's end-to-end test includes together with their `required_by`, so
  the baseline's required-role check does not demand them, and the tag's own
  `dedicated.sh` (host,
  compose) or swarm matrix (swarm) deploys the role. It deploys once: the
  baseline's recovery drill and update pass proved themselves when that release
  was tested, and they would use up the time the upgrade needs. On host and
  compose rows
  both passes share one compose project and the baseline's teardown keeps its
  volumes, so `/var/lib/infinito` and `/etc/letsencrypt` survive with the Docker
  root. Pass 2 runs the tree under test on that stack; of the inventory pass 1
  generated it keeps only the credentials and the email policy of the realm
  ([carry](../../../cli/meta/ci/carry/__main__.py)), so they stay valid while init
  rebuilds every other key against the current role contract, which rejects
  the keys of removed roles and settings. Pass 2 is the regular deploy
  including `--full-cycle`, so the existing async update pass also runs on the
  upgraded stack; the migration axis adds no second update mechanism.
  [migration.sh](../../../scripts/tests/deploy/utils/migration.sh) wires both
  passes for [one.sh](../../../scripts/tests/deploy/ci/one.sh) and the swarm
  routine.

- **Failures name their pass.** A failed pass 1 fails the job with
  `Baseline deploy failed (<tag>)`, a failed pass 2 with
  `Upgrade deploy failed (from <tag>)`; both append their outcome to the job
  summary.

- **It is part of a row's identity.** The job title carries 🪜 (upgrade) or 🆕
  (fresh), the plan table shows the baseline tag and each migrated dependency's
  version in 🛫 Origin and at `HEAD` in 🛬 Destination, and a selection token
  pins the state with `^on` or `^off` (`web-app-nextcloud#0@compose^on`); a
  pasted title pins it through its glyph.

```mermaid
flowchart TD
    I["manual dispatch / orchestrator<br/>input migration: auto · enabled · disabled"] --> M["cli.meta.ci.matrix<br/>axes per row"]
    S["meta/services.yml<br/>image+version · repository+ref"] --> B["baseline.py<br/>per dependency: newest release with a lower major<br/>role: oldest of those = baseline release vX.Y.Z"]
    T["release tags ≥ BASELINE_FLOOR<br/>mode · architecture · variant usable"] --> B
    B --> M
    M --> D{"row has a baseline<br/>and migration on?"}
    D -- "no: 🆕" --> F["dedicated.sh / swarm matrix<br/>PASS 1 sync + PASS 2 async (--full-cycle)<br/>tests run"]
    D -- "yes: 🪜" --> P1["pass 1: whole Infinito.Nexus checkout of the baseline release<br/>compat.sh disables its e2e tests, drill and update pass<br/>release's own dedicated.sh / swarm matrix"]
    P1 -- "fails" --> E1["Baseline deploy failed (tag)"]
    P1 -- "stack + credentials kept" --> P2["pass 2: tree under test on the same stack<br/>PASS 1 sync + PASS 2 async (--full-cycle)<br/>tests run"]
    P2 -- "fails" --> E2["Upgrade deploy failed (from tag)"]
    P2 -- "passes" --> OK["upgrade proven: 🪜 row green"]
    F --> OK2["fresh install proven: 🆕 row green"]
```

## Consequences 📉

- Every sweep under `auto` proves upgrades for part of the catalogue and fresh
  installs for the rest; a run with `enabled` proves every upgrade path at once.
- A migration row takes roughly two deploys of wall clock on its runner.
- A release whose tooling cannot deploy a mode or architecture is no baseline
  there, so one role can have different baselines per mode, architecture and
  variant, or none.
- Pass 1 runs old code with old images. A tag whose images vanished from their
  registry stops being a usable baseline, which surfaces as a loud pass 1
  failure naming the tag.

## Alternatives weighed 🔀

| Alternative | Why it lost |
|---|---|
| Rely on `--full-cycle` (sync, then async on the same stack) | Both passes deploy the same tree; it proves idempotency, never a migration from older state. |
| Deploy the baseline with the tree under test's tooling | The tooling changes between releases; the result would be state no real operator ever had. |
| Pick the baseline at random per run | A red row could not be reproduced; the baseline is deterministic and only the upgrade or fresh state rotates. |
| Take the newest of the per-dependency candidate tags | A dependency whose candidate is older already carries its current major in that tag, so its upgrade would never run; the oldest candidate covers every dependency in one row. |

## See also 🔗

- [0001](0001-ci-deploy-matrix-axes.md) and
  [0002](0002-ci-architecture-axis.md) for the other axes of the row.
- [README.md](../../../.github/workflows/README.md) for the token grammar and
  the per-axis rotation table.
